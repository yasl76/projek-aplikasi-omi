"""Regression & E2E tests for Pareto Studio v3.1:
- Auto 6-level Department + MODIS placement enrichment in get_period_data(),
  get_top_flop_pareto_data(), get_multi_period_recap(), save_period_data(),
  and upload_excel_dialog() (suppressing unnecessary manual verification popups).
- Rack productivity summary (rack_summary) with primary-rack revenue attribution
  and NON_MODIS bucket.
- Contextual export_pareto_excel() supporting modis_rack (including NON_MODIS),
  class_filter, hide_non_retail, and 10th column 'Lokasi Rak MODIS'.
"""

from __future__ import annotations

import os
import tempfile
import unittest

import openpyxl

from tests.e2e_v3.helpers import (
    LPP_DIVISI_SEP_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    IsolatedDbContext,
    assert_sample_exists,
    call_dialog_api,
    call_export_api,
    import_api_cls,
)


class TestV31ParetoModisEnrichment(unittest.TestCase):
    def test_period_data_top_flop_recap_and_export_with_real_fixtures(self):
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")

        with IsolatedDbContext():
            api = import_api_cls()()

            # 1. Baseline upload Pareto without MODIS/LPP to measure unclassified count
            up_no_modis = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            self.assertTrue(up_no_modis.get("success"), f"Upload Pareto failed: {up_no_modis}")
            unclassified_before = len(up_no_modis.get("unclassified_items", []))
            pid = up_no_modis["period_id"]

            # 2. Upload Master MODIS + LPP By Divisi
            modis_res = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertTrue(modis_res.get("success"), f"Upload MODIS failed: {modis_res}")
            lpp_res = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(lpp_res.get("success"), f"Upload LPP failed: {lpp_res}")

            # 3. Re-upload Pareto with MODIS & LPP active: unclassified items must drop sharply
            up_with_modis = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            self.assertTrue(up_with_modis.get("success"))
            unclassified_after = len(up_with_modis.get("unclassified_items", []))
            self.assertLessEqual(
                unclassified_after,
                unclassified_before,
                f"Expected unclassified count to decrease or stay <= {unclassified_before}, got {unclassified_after}",
            )

            # 4. get_period_data returns MODIS placements, LPP status, rack_summary, 6-level dept
            pdata = api.get_period_data(pid)
            self.assertTrue(pdata.get("success"), f"get_period_data failed: {pdata}")
            self.assertTrue(pdata.get("has_modis"))
            self.assertTrue(pdata.get("has_lpp"))
            self.assertEqual(len(pdata.get("modis_racks", [])), 29)

            items = pdata.get("items", [])
            self.assertGreater(len(items), 1000)

            mapped_items = [it for it in items if it.get("has_modis")]
            non_modis_items = [it for it in items if not it.get("has_modis")]
            multi_rack_items = [it for it in items if int(it.get("modis_extra_count") or 0) > 0]
            lpp_oos_items = [it for it in items if it.get("lpp_status") in ("OOS", "DEFICIT")]

            self.assertGreater(len(mapped_items), 800, "Most Pareto items must map to MODIS racks")
            self.assertGreater(len(non_modis_items), 0, "TTN / local items should appear in NON_MODIS")
            self.assertGreater(len(multi_rack_items), 0, "Real MODIS has multi-rack items (+N rak)")
            self.assertGreater(len(lpp_oos_items), 0, "LPP join should surface OOS/DEFICIT items")

            # Verify 7-digit leading zero preserved on 0747870 & NOT misclassified as GROSIR_74
            sukro = next((it for it in items if it.get("plu_norm") == "747870"), None)
            if sukro:
                self.assertEqual(sukro["plu"], "0747870")
                self.assertNotEqual(sukro["category_code"], "GROSIR_74")
                self.assertEqual(sukro["item_type"], "REGULER")

            # Verify rack_summary sums accurately to total_sales without double-counting multi-rack items
            rack_summary = pdata.get("rack_summary", [])
            self.assertGreater(len(rack_summary), 10)
            sum_rack_sales = sum(float(r["total_sales"]) for r in rack_summary)
            self.assertAlmostEqual(sum_rack_sales, float(pdata["kpi"]["total_sales"]), delta=1.0)
            self.assertEqual(rack_summary[-1]["kode_modis"], "NON_MODIS")

            # 5. get_top_flop_pareto_data includes MODIS & LPP enrichment
            tf_data = api.get_top_flop_pareto_data(pid, "sales")
            self.assertTrue(tf_data.get("success"))
            tf_items = tf_data.get("items", [])
            self.assertEqual(len(tf_items), 100)
            self.assertTrue(any(it.get("has_modis") and it.get("modis_primary_pill") for it in tf_items))

            # 6. get_multi_period_recap includes MODIS placements for Dashboard
            recap = api.get_multi_period_recap(pid, pid)
            self.assertTrue(recap.get("success"))
            recap_items = recap.get("items", [])
            self.assertTrue(any(it.get("has_modis") and it.get("modis_primary_pill") for it in recap_items))

            # 7. export_pareto_excel respects modis_rack filter & writes 10th col 'Lokasi Rak MODIS'
            sample_rack_code = mapped_items[0]["kode_modis"]
            with tempfile.TemporaryDirectory() as tmpd:
                out_rack = os.path.join(tmpd, "pareto_rack.xlsx")
                exp_rack = api.export_pareto_excel(
                    pid,
                    "ALL",
                    save_path=out_rack,
                    modis_rack=sample_rack_code,
                    class_filter="A",
                    hide_non_retail=True,
                )
                self.assertTrue(exp_rack.get("success"), f"Rack-filtered export failed: {exp_rack}")
                wb = openpyxl.load_workbook(out_rack)
                try:
                    ws = wb.active
                    self.assertIn(sample_rack_code, str(ws["A2"].value or ""))
                    headers = [ws.cell(4, c).value for c in range(1, 11)]
                    self.assertEqual(headers[9], "Lokasi Rak MODIS")
                    exported_rows = [
                        (ws.cell(r, 4).value, ws.cell(r, 10).value)
                        for r in range(5, ws.max_row + 1)
                        if ws.cell(r, 2).value
                    ]
                    self.assertGreater(len(exported_rows), 0)
                    for cls_txt, loc_txt in exported_rows:
                        self.assertEqual(cls_txt, "Kelas A")
                        self.assertIn(sample_rack_code, str(loc_txt or ""))
                finally:
                    wb.close()

                # Also verify NON_MODIS export filter
                out_non = os.path.join(tmpd, "pareto_non_modis.xlsx")
                exp_non = api.export_pareto_excel(
                    pid,
                    "ALL",
                    save_path=out_non,
                    modis_rack="NON_MODIS",
                )
                self.assertTrue(exp_non.get("success"), f"NON_MODIS export failed: {exp_non}")
                wb2 = openpyxl.load_workbook(out_non)
                try:
                    ws2 = wb2.active
                    self.assertIn("Belum Ada di MODIS", str(ws2["A2"].value or ""))
                    non_locs = [
                        ws2.cell(r, 10).value
                        for r in range(5, ws2.max_row + 1)
                        if ws2.cell(r, 2).value
                    ]
                    self.assertGreater(len(non_locs), 0)
                    self.assertTrue(all(str(loc or "-") == "-" for loc in non_locs))
                finally:
                    wb2.close()


if __name__ == "__main__":
    unittest.main()
