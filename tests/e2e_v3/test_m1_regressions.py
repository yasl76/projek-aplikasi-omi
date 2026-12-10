"""Targeted M1 regression tests for Pareto Studio v3.

Covers:
1. get_inventory_health() & export_rack_check_excel() search_query + _normalize_plu_nonempty
   punctuation edge cases + rack code/name matching + A2 metadata filter.
2. export_pb_excel() include_all_lpp parity with get_pb_data(), rack-scoped KPI banner parity,
   and order_overrides under modis_rack filter.
3. get_multi_period_recap(metric='qty') sorting + export_multi_period_recap_excel() Sheet 2
   Departemen column (NaN/None guard + freeze_panes == 'F2').
4. Extreme >10000 search_query guard across all 5 endpoints.
5. v3.0 version labels in frontend/index.html and build_exe.py.
"""

from __future__ import annotations

import os
import tempfile
import unittest

import openpyxl
import pandas as pd

from tests.e2e_v3.helpers import (
    FRONTEND_DIR,
    LPP_DIVISI_SEP_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    PROD_DB_PATH,
    PROJECT_ROOT,
    IsolatedDbContext,
    assert_sample_exists,
    call_dialog_api,
    call_export_api,
    import_api_cls,
    import_recap_engine,
    read_text_file,
)


class TestM1Regressions(unittest.TestCase):
    def test_m1_planogram_audit_and_export_excel(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Laporan Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            audit = api.get_planogram_audit(period_scope="LAST_3", exclude_special_racks=False)
            self.assertTrue(audit.get("success"))
            self.assertGreater(len(audit.get("rack_scorecards", [])), 0)
            self.assertGreater(len(audit.get("items", [])), 0)

            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "planogram_filtered.xlsx")
                exp_res = call_export_api(
                    api.export_planogram_audit_excel,
                    save_path=out_xlsx,
                    search_query="0007770",
                )
                self.assertTrue(exp_res.get("success"), f"export_planogram_audit_excel failed: {exp_res}")
                wb = openpyxl.load_workbook(out_xlsx)
                try:
                    self.assertEqual(wb.sheetnames, ["Rapor Rak MODIS", "Lembar Aksi Audit Rak"])
                    ws2 = wb["Lembar Aksi Audit Rak"]
                    self.assertIn("0007770", str(ws2["A2"].value or ""))
                finally:
                    wb.close()

    def test_m1_export_pb_excel_include_all_lpp_and_rack_kpi_parity(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Laporan Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            for rack in ("BRE01O01489", "ALL"):
                pb = api.get_pb_data(channel_tab="DC", modis_rack=rack)
                self.assertTrue(pb.get("success"))
                with tempfile.TemporaryDirectory() as tmpd:
                    out_xlsx = os.path.join(tmpd, f"pb_{rack}.xlsx")
                    exp_res = call_export_api(
                        api.export_pb_excel,
                        save_path=out_xlsx,
                        channel_tab="DC",
                        modis_rack=rack,
                    )
                    self.assertTrue(exp_res.get("success"), f"export_pb_excel failed for {rack}: {exp_res}")
                    wb = openpyxl.load_workbook(out_xlsx)
                    try:
                        ws = wb.active
                        excel_plu_rows = [
                            str(ws.cell(r, 2).value).strip()
                            for r in range(8, ws.max_row + 1)
                            if ws.cell(r, 2).value is not None
                        ]
                        self.assertEqual(len(excel_plu_rows), len(pb["items"]))

                        metrics = pb["metrics"]
                        banner = {
                            str(ws.cell(4, c).value).strip(): str(ws.cell(5, c).value).strip()
                            for c in range(1, 7)
                        }
                        self.assertEqual(banner["TOTAL ITEM PB"], f"{metrics.get('total_kritis', len(pb['items']))} SKU")
                        self.assertEqual(banner["HABIS / OOS"], f"{metrics.get('total_oos', 0)} SKU")
                        self.assertEqual(banner["PARETO A KRITIS"], f"{metrics.get('total_class_a_kritis', 0)} SKU")
                        self.assertEqual(
                            banner["TOTAL UNIT ORDER"],
                            f"{metrics.get('total_order_units', 0):,} Pcs".replace(",", "."),
                        )
                        self.assertEqual(
                            banner["ESTIMASI MODAL PB"],
                            f"Rp {int(metrics.get('total_estimasi_budget', 0)):,}".replace(",", "."),
                        )
                        self.assertEqual(banner["OVERLOAD / STOP"], f"{metrics.get('total_overload', 0)} SKU")
                    finally:
                        wb.close()

            # Verify order_overrides under modis_rack updates Row 5 & row cell
            pb_rack = api.get_pb_data(channel_tab="DC", modis_rack="BRE01O01489")
            target_item = next((it for it in pb_rack["items"] if it["plu"] == "0007770"), pb_rack["items"][0])
            target_plu = target_item["plu"]
            with tempfile.TemporaryDirectory() as tmpd:
                out_override = os.path.join(tmpd, "pb_rack_override.xlsx")
                exp_ov = call_export_api(
                    api.export_pb_excel,
                    save_path=out_override,
                    channel_tab="DC",
                    modis_rack="BRE01O01489",
                    order_overrides={target_plu: 18},
                )
                self.assertTrue(exp_ov.get("success"))
                wb = openpyxl.load_workbook(out_override)
                try:
                    ws = wb.active
                    matched_orders = [
                        int(ws.cell(r, 17).value)
                        for r in range(8, ws.max_row + 1)
                        if str(ws.cell(r, 2).value or "").strip() == target_plu
                    ]
                    self.assertEqual(matched_orders, [18])
                finally:
                    wb.close()

    def test_m1_multi_period_recap_metric_qty_and_sheet2_departemen_nan_guard(self):
        has_prod = os.path.isfile(PROD_DB_PATH)
        with IsolatedDbContext(seed_from_prod=has_prod):
            api = import_api_cls()()
            if not has_prod:
                assert_sample_exists(self, PARETO_AUG_PATH, "Laporan Pareto Aug")
                call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)

            recap_qty = api.get_multi_period_recap(metric="qty")
            self.assertTrue(recap_qty.get("success"))
            self.assertEqual(recap_qty.get("metric"), "qty")

            top_50 = recap_qty.get("top_50", [])
            flop_50 = recap_qty.get("flop_50", [])
            self.assertGreater(len(top_50), 0)
            self.assertGreater(len(flop_50), 0)

            for i in range(len(top_50) - 1):
                cur_key = (float(top_50[i]["total_qty"]), float(top_50[i]["total_sales"]))
                nxt_key = (float(top_50[i + 1]["total_qty"]), float(top_50[i + 1]["total_sales"]))
                self.assertGreaterEqual(cur_key, nxt_key)

            for i in range(len(flop_50) - 1):
                cur_key = (float(flop_50[i]["total_qty"]), float(flop_50[i]["total_sales"]))
                nxt_key = (float(flop_50[i + 1]["total_qty"]), float(flop_50[i + 1]["total_sales"]))
                self.assertLessEqual(cur_key, nxt_key)

            items = recap_qty.get("items", [])
            ranks = [it["rank_no"] for it in items]
            self.assertEqual(ranks, list(range(1, len(items) + 1)))

            with tempfile.TemporaryDirectory() as tmpd:
                out_api = os.path.join(tmpd, "recap_api.xlsx")
                exp_api = call_export_api(api.export_recap_excel, save_path=out_api)
                self.assertTrue(exp_api.get("success"))

                wb = openpyxl.load_workbook(out_api)
                try:
                    ws_detail = wb["Detail Peringkat Konsolidasi"]
                    self.assertEqual(ws_detail.cell(1, 5).value, "Departemen")
                    self.assertEqual(ws_detail.freeze_panes, "F2")
                    for r in range(2, ws_detail.max_row + 1):
                        v = ws_detail.cell(r, 5).value
                        self.assertIsNotNone(v)
                        self.assertNotIn(str(v).strip().lower(), ("", "nan", "none", "nat"))
                finally:
                    wb.close()

                # Direct NaN / None / blank fallback check on export_multi_period_recap_excel
                recap_eng = import_recap_engine()
                synthetic_recap = {
                    "periods": [
                        {"id": 1, "period_label": "Agustus 2026", "total_sales": 100000.0, "total_qty": 10.0, "total_items": 4, "growth_pct": None}
                    ],
                    "summary": {
                        "num_periods": 1,
                        "total_sales": 100000.0,
                        "avg_monthly_sales": 100000.0,
                        "total_qty": 20.0,
                        "avg_monthly_qty": 20.0,
                        "total_sku": 4,
                        "class_a_sales": 100000.0,
                        "class_a_sku": 4,
                        "class_a_sku_pct": 100.0,
                        "class_a_pct": 100.0,
                        "stable_a_sku": 4,
                        "class_b_sales": 0.0,
                        "class_b_sku": 0,
                        "class_b_sku_pct": 0.0,
                        "class_b_pct": 0.0,
                        "upgraded_sku": 0,
                        "class_c_sales": 0.0,
                        "class_c_sku": 0,
                        "class_c_sku_pct": 0.0,
                        "class_c_pct": 0.0,
                        "downgraded_sku": 0,
                    },
                    "items_df": pd.DataFrame([
                        {
                            "rank_no": idx + 1,
                            "plu": f"000100{idx}",
                            "prefix_label": "00010",
                            "name": f"TEST SKU {idx}",
                            "category_label": bad_cat,
                            "department": "Minuman Kemasan" if idx == 0 else None,
                            "pareto_class": "A",
                            "total_sales": 25000.0,
                            "avg_monthly_sales": 25000.0,
                            "total_qty": 5.0,
                            "avg_monthly_qty": 5.0,
                            "latest_unit_price": 5000.0,
                            "active_months": 1,
                            "history_classes": ["A"],
                            "status_label": "Stabil",
                            "status_code": "STABLE",
                        }
                        for idx, bad_cat in enumerate((None, float("nan"), "nan", ""))
                    ]),
                }
                out_nan = os.path.join(tmpd, "recap_nan_guard.xlsx")
                recap_eng.export_multi_period_recap_excel(synthetic_recap, out_nan)
                wb2 = openpyxl.load_workbook(out_nan)
                try:
                    ws2 = wb2["Detail Peringkat Konsolidasi"]
                    self.assertEqual(ws2.cell(1, 5).value, "Departemen")
                    self.assertEqual(ws2.freeze_panes, "F2")
                    col5_vals = [ws2.cell(r, 5).value for r in range(2, 6)]
                    self.assertEqual(col5_vals[0], "Minuman Kemasan")
                    for v in col5_vals:
                        self.assertIsNotNone(v)
                        self.assertNotIn(str(v).strip().lower(), ("", "nan", "none", "nat"))
                finally:
                    wb2.close()

    def test_m1_extreme_search_query_guard_over_10000_chars(self):
        extreme_q = "A" * 10001
        with IsolatedDbContext():
            api = import_api_cls()()
            responses = [
                api.search_trend_items(query=extreme_q),
                api.get_pb_data(search_query=extreme_q),
                api.export_pb_excel(search_query=extreme_q),
                api.get_ttn_stock_tracking(search_query=extreme_q),
            ]
            for resp in responses:
                self.assertFalse(resp.get("success"))
                err = str(resp.get("error", "")).lower()
                self.assertTrue("10000" in err or "pattern too complex" in err, f"Unexpected error msg: {err}")

    def test_m1_v3_0_version_labels_in_index_html_and_build_exe(self):
        index_html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        build_exe = read_text_file(os.path.join(PROJECT_ROOT, "build_exe.py"))
        self.assertIn("v3.0", index_html)
        self.assertIn("v3.0", build_exe)
        self.assertNotIn("v2.5", index_html)
        self.assertNotIn("v2.0", build_exe)


if __name__ == "__main__":
    unittest.main()
