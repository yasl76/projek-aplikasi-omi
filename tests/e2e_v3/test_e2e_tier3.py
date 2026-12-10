"""Tier 3 E2E Tests: Cross-Feature Pairwise Combinations (>= 20 tests).

Strictly opaque-box requirement-driven tests exercising pairwise interactions
across MODIS, LPP By Divisi, Pareto Bulanan, Business Classification, 3-Gate
Validation, PB/TTN/Health/Recap/Trend engines, and Offline Build assets.
"""

from __future__ import annotations

import inspect
import json
import os
import tempfile
import unittest

import openpyxl

from tests.e2e_v3.helpers import (
    FRONTEND_DIR,
    LPP_DIVISI_OCT_PATH,
    LPP_DIVISI_SEP_PATH,
    LPP_QTY_OCT_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    PROD_DB_PATH,
    PROJECT_ROOT,
    IsolatedDbContext,
    call_dialog_api,
    call_export_api,
    file_stat_signature,
    get_table_names,
    import_api_cls,
    import_database,
    import_parser,
    list_frontend_js_files,
    query_scalar,
    read_text_file,
    scan_frontend_external_urls,
    simulate_locked_file,
    snapshot_periods_and_items,
)


class TestTier3CrossFeaturePairwise(unittest.TestCase):
    def test_p01_pareto_lpp_modis_plu_norm_join_uplift(self):
        parser = import_parser()
        modis = parser.parse_modis_excel(MASTER_MODIS_PATH)
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        modis_raw = {p["plu_raw"] for p in modis["placements"]}
        modis_norm = {p["plu_norm"] for p in modis["placements"]}
        lpp_raw = {it["plu"] for it in lpp["items"]}
        lpp_norm = {it["plu_norm"] for it in lpp["items"]}
        self.assertGreater(len(modis_norm & lpp_norm), len(modis_raw & lpp_raw))
        self.assertGreaterEqual(len(modis_norm & lpp_norm), 1190)

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            p_data = api.get_period_data(api.get_periods()["periods"][0]["id"])
            pareto_raw = {it["plu"] for it in p_data["items"]}
            pareto_norm = {it["plu"].lstrip("0") or "0" for it in p_data["items"]}
            self.assertGreater(len(pareto_norm & modis_norm), len(pareto_raw & modis_raw))
            self.assertGreaterEqual(len(pareto_norm & modis_norm), 940)

    def test_p02_upload_pb_session_dialog_autodetects_lpp_updates_pb_ttn_health(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            res = call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertGreater(len(api.get_pb_data(channel_tab="DC")["items"]), 0)
            self.assertGreaterEqual(len(api.get_ttn_stock_tracking()["items"]), 140)
            self.assertEqual(api.get_inventory_health()["kpi"]["oos_count"], 87)

    def test_p03_import_daily_pareto_dialog_autodetects_lpp_updates_pb_ttn_health(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            res = call_dialog_api(api.import_daily_pareto_dialog, LPP_DIVISI_OCT_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertGreater(len(api.get_pb_data(channel_tab="DC")["items"]), 0)
            self.assertGreaterEqual(len(api.get_ttn_stock_tracking()["items"]), 140)
            self.assertEqual(api.get_inventory_health()["kpi"]["oos_count"], 89)

    def test_p04_modis_ycgfo02026_excludes_pb_and_ttn_keeping_periods_intact(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            base_hash = snapshot_periods_and_items(ctx.db_path)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            pb_norms = {it["plu"].lstrip("0") for it in api.get_pb_data(channel_tab="DC")["items"]}
            ttn_norms = {it["plu"].lstrip("0") for it in api.get_ttn_stock_tracking()["items"]}
            for plu in ("1488480", "1488390", "1578210", "1582140", "1567270"):
                self.assertNotIn(plu, pb_norms)
                self.assertNotIn(plu, ttn_norms)
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), base_hash)

    def test_p05_div550_plus_ttn_jenis_barang_persisted_and_exported_checked_only(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR AYAM NEGERI 6'S")
            api.save_custom_category("7400020", "MINUMAN", "Susu", "TITAN GREENFIELD LOW FAT")

            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "ttn_pair.xlsx")
                res = call_export_api(
                    api.export_ttn_stock_excel,
                    save_path=out_xlsx,
                    selected_plus=["7400010", "7400020"],
                )
                self.assertTrue(res.get("success"), res.get("error"))
                wb = openpyxl.load_workbook(out_xlsx)
                dump = " | ".join(
                    str(c.value) for row in wb.active.iter_rows() for c in row if c.value is not None
                )
                wb.close()
                self.assertIn("7400010", dump)
                self.assertIn("Sembako & Dapur", dump)
                self.assertIn("7400020", dump)
                self.assertIn("Susu", dump)
                self.assertNotIn("7400090", dump)

    def test_p06_pb_override_7digit_plu_raw_modis_filter_and_export(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            pb_all = api.get_pb_data(channel_tab="DC", modis_rack="ALL")
            pb_bre = api.get_pb_data(channel_tab="DC", modis_rack="BRE01O01489")
            self.assertTrue(pb_bre.get("success"))
            self.assertLess(len(pb_bre["items"]), len(pb_all["items"]))
            kopi = next((it for it in pb_bre["items"] if it["plu"] == "0007770"), None)
            self.assertIsNotNone(kopi, "0007770 should appear in BRE01O01489 PB filter")
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "pb_bre.xlsx")
                export_kwargs = {
                    "channel_tab": "DC",
                    "order_overrides": {"0007770": 18},
                }
                if "modis_rack" in inspect.signature(api.export_pb_excel).parameters:
                    export_kwargs["modis_rack"] = "BRE01O01489"
                res = call_export_api(
                    api.export_pb_excel,
                    save_path=out_xlsx,
                    **export_kwargs,
                )
                self.assertTrue(res.get("success"), res.get("error"))
                wb = openpyxl.load_workbook(out_xlsx)
                dump = " | ".join(
                    str(c.value) for row in wb.active.iter_rows() for c in row if c.value is not None
                )
                wb.close()
                self.assertIn("0007770", dump)
                self.assertIn("18", dump)

    def test_p07_anti_false_positive_0747870_pkm_enrichment_in_pb_not_ttn(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            pb = api.get_pb_data(channel_tab="DC", search_query="0747870")
            self.assertTrue(pb["items"], "0747870 Sukro should appear in PB Indogrosir")
            self.assertEqual(int(pb["items"][0]["pkm"]), 12)
            ttn_norms = {it["plu"].lstrip("0") for it in api.get_ttn_stock_tracking()["items"]}
            self.assertNotIn("747870", ttn_norms)

    def test_p08_non_divisi_genuine_retail_vs_non_ritel_across_pb_and_health(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            pb_norms = {it["plu"].lstrip("0") for it in api.get_pb_data(channel_tab="DC")["items"]}
            self.assertIn("1434030", pb_norms)
            self.assertNotIn("1259780", pb_norms)
            self.assertNotIn("1702470", pb_norms)

            health = api.get_inventory_health(divisi_code="540")
            self.assertTrue(health["success"])
            health_norms = {it["plu_norm"] for it in health["items"]}
            self.assertIn("1702470", health_norms)

    def test_p09_multi_period_recap_departments_and_leading_zero_grouping(self):
        with IsolatedDbContext(seed_from_baseline=True):
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            recap = api.get_multi_period_recap()
            self.assertTrue(recap.get("success"))
            self.assertGreaterEqual(len(recap["periods"]), 2)
            norms = {it["plu"].lstrip("0") for it in recap["items"]}
            self.assertIn("7770", norms)
            self.assertTrue(
                any(it.get("category_code") or it.get("category_label") for it in recap["items"])
            )

    def test_p10_trend_12_months_with_modis_and_lpp_actual_stock_enrichment(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            trend = api.get_item_trend("0007770", 2026)
            self.assertTrue(trend.get("success"))
            self.assertEqual(len(trend["points"]), 12)
            blob = str(trend)
            self.assertIn("BRE01O01489", blob)

    def test_p11_multi_rack_modis_plu_filter_in_pb_and_health(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            # 0425380 Fortune Minyak Goreng is on BOTH BFD02DO01493 and RIL01719
            pb_bfd = {it["plu"].lstrip("0") for it in api.get_pb_data(modis_rack="BFD02DO01493")["items"]}
            pb_ril = {it["plu"].lstrip("0") for it in api.get_pb_data(modis_rack="RIL01719")["items"]}
            self.assertIn("425380", pb_bfd)
            self.assertIn("425380", pb_ril)

    def test_p12_lpp_sep_to_oct_rollover_updates_health_and_pb_basis(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            h_sep = api.get_inventory_health()["kpi"]
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            h_oct = api.get_inventory_health()["kpi"]
            self.assertEqual(h_sep["oos_count"], 87)
            self.assertEqual(h_oct["oos_count"], 89)
            self.assertEqual(len(api.get_lpp_snapshots()["snapshots"]), 2)

    def test_p13_lpp_qty_after_lpp_divisi_keeps_snapshots_while_updating_pb(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            snap_before = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots")
            res = call_dialog_api(api.upload_pb_session_dialog, LPP_QTY_OCT_PATH)
            self.assertTrue(res.get("success"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), snap_before)

    def test_p14_all_three_gates_cross_rejection_and_db_sterility_invariant(self):
        with IsolatedDbContext(seed_from_baseline=True) as ctx:
            api = import_api_cls()()
            base_hash = snapshot_periods_and_items(ctx.db_path)

            self.assertFalse(call_dialog_api(api.upload_excel_dialog, LPP_DIVISI_SEP_PATH).get("success"))
            self.assertFalse(call_dialog_api(api.upload_excel_dialog, MASTER_MODIS_PATH).get("success"))
            self.assertFalse(call_dialog_api(api.upload_pb_session_dialog, PARETO_AUG_PATH).get("success"))
            self.assertFalse(call_dialog_api(api.import_daily_pareto_dialog, MASTER_MODIS_PATH).get("success"))
            self.assertFalse(call_dialog_api(api.upload_modis_dialog, LPP_DIVISI_SEP_PATH).get("success"))
            self.assertFalse(call_dialog_api(api.upload_modis_dialog, PARETO_AUG_PATH).get("success"))

            self.assertEqual(snapshot_periods_and_items(ctx.db_path), base_hash)

    def test_p15_modis_empty_template_guard_preserves_bfd_health_audit(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            h_bfd = api.get_inventory_health(modis_rack="BFD02DO01493")
            self.assertTrue(h_bfd.get("success"))
            self.assertGreater(len(h_bfd["items"]), 0)

    def test_p16_export_rack_check_excel_filtered_by_rack_and_issue_type(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "rack_oos.xlsx")
                res = call_export_api(
                    api.export_rack_check_excel,
                    save_path=out_xlsx,
                    modis_rack="ALL",
                    issue_type="OOS",
                )
                self.assertTrue(res.get("success"), res.get("error"))
                wb = openpyxl.load_workbook(out_xlsx)
                self.assertGreater(wb.active.max_row, 10)
                wb.close()

    def test_p17_batch_save_custom_categories_and_ttn_tracking(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            res = api.save_custom_categories([
                {"plu": "7400010", "name": "TITAN TELUR", "category_code": "SEMBAKO", "category_label": "Sembako & Dapur"},
                {"plu": "7400020", "name": "TITAN GREENFIELD", "category_code": "MINUMAN", "category_label": "Susu"},
            ])
            self.assertTrue(res.get("success"))
            ttn = api.get_ttn_stock_tracking()
            by_plu = {it["plu"]: it for it in ttn["items"]}
            self.assertEqual(by_plu["7400010"].get("ttn_jenis") or by_plu["7400010"].get("category_label"), "Sembako & Dapur")
            self.assertEqual(by_plu["7400020"].get("ttn_jenis") or by_plu["7400020"].get("category_label"), "Susu")

    def test_p18_pb_sort_and_zero_sales_filter_on_joined_pareto_lpp_modis(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC")
            for it in pb["items"]:
                if float(it.get("qty_sold", 0)) == 0:
                    self.assertEqual(int(it.get("rekomendasi_order", 0)), 0)

    def test_p19_init_db_over_baseline_drops_legacy_and_supports_v3_uploads(self):
        with IsolatedDbContext(seed_from_baseline=True) as ctx:
            tables = get_table_names(ctx.db_path)
            self.assertNotIn("weekly_stock_snapshots", tables)
            self.assertNotIn("weekly_stock_items", tables)
            api = import_api_cls()()
            self.assertTrue(call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH).get("success"))
            self.assertTrue(call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH).get("success"))

    def test_p20_winerror32_lock_rollback_leaves_prior_committed_state_intact(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pre_hash = snapshot_periods_and_items(ctx.db_path)
            with simulate_locked_file(LPP_DIVISI_OCT_PATH):
                res = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
                self.assertFalse(res.get("success"))
                self.assertTrue(res.get("is_locked"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), pre_hash)

    def test_p21_legacy_endpoint_removal_paired_with_offline_frontend_scan(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            self.assertFalse(hasattr(api, "get_friday_radar_alert"))
            self.assertFalse(hasattr(api, "get_whatsapp_alert_text"))
            self.assertEqual(scan_frontend_external_urls(), [])

    def test_p22_build_config_consistency_across_package_tailwind_build_exe_and_css(self):
        pkg = json.loads(read_text_file(os.path.join(PROJECT_ROOT, "package.json")))
        cfg = read_text_file(os.path.join(PROJECT_ROOT, "tailwind.config.js"))
        build_py = read_text_file(os.path.join(PROJECT_ROOT, "build_exe.py"))
        tw_css = os.path.join(FRONTEND_DIR, "css", "tailwind.min.css")
        self.assertIn("tailwindcss", {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})})
        self.assertIn("frontend", cfg)
        self.assertIn("tailwind.min.css", build_py)
        self.assertTrue(os.path.isfile(tw_css))


if __name__ == "__main__":
    unittest.main()
