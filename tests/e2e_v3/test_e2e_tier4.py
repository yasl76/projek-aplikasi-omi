"""Tier 4 E2E Tests: Real-World Store Operational Scenarios (>= 10 workflows).

Exercises end-to-end store operations using real store sample files in isolated
temporary databases plus Node.js offline UI/DOM verification (`verify_ui_offline.js`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest

import openpyxl

from tests.e2e_v3.helpers import (
    LPP_DIVISI_OCT_PATH,
    LPP_DIVISI_SEP_PATH,
    LPP_QTY_OCT_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    PROD_DB_PATH,
    PROJECT_ROOT,
    IsolatedDbContext,
    assert_sample_exists,
    call_dialog_api,
    call_export_api,
    file_stat_signature,
    get_table_names,
    import_api_cls,
    make_random_xlsx,
    query_scalar,
    simulate_locked_file,
    snapshot_periods_and_items,
)


class TestTier4RealWorldScenarios(unittest.TestCase):
    def test_s01_full_store_onboarding_pareto_modis_lpp_sep(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Sep")

        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            r1 = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            self.assertTrue(r1.get("success"), r1.get("error"))
            r2 = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertTrue(r2.get("success"), r2.get("error"))
            r3 = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(r3.get("success"), r3.get("error"))

            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items"), 1105)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 29)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_placements"), 1590)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshot_items"), 1443)

    def test_s02_monthly_lpp_rollover_sep_to_oct_header_shift_and_health_delta(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            h_sep = api.get_inventory_health()["kpi"]
            self.assertEqual(h_sep["oos_count"], 87)
            self.assertEqual(h_sep["neg_stock_count"], 9)

            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            h_oct = api.get_inventory_health()["kpi"]
            self.assertEqual(h_oct["oos_count"], 89)
            self.assertEqual(h_oct["neg_stock_count"], 8)
            self.assertEqual(h_oct["dead_stock_count"], 264)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 2)

    def test_s03_pb_indogrosir_daily_ordering_cycle(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)

            pb = api.get_pb_data(channel_tab="DC")
            self.assertTrue(pb.get("success"))
            for it in pb["items"]:
                if float(it.get("qty_sold", 0)) == 0:
                    self.assertEqual(int(it.get("rekomendasi_order", 0)), 0)

            kopi = next((it for it in pb["items"] if it["plu"] == "0007770"), None)
            self.assertIsNotNone(kopi)
            self.assertEqual(kopi["plu"], "0007770")
            self.assertIn("BRE01O01489", str(kopi.get("kode_modis", "")) + str(kopi.get("modis_location", "")))

            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "pb_daily_order.xlsx")
                exp = call_export_api(
                    api.export_pb_excel,
                    save_path=out_xlsx,
                    channel_tab="DC",
                    order_overrides={"0007770": 15},
                )
                self.assertTrue(exp.get("success"), exp.get("error"))
                wb = openpyxl.load_workbook(out_xlsx)
                dump = " | ".join(
                    str(c.value) for row in wb.active.iter_rows() for c in row if c.value is not None
                )
                wb.close()
                self.assertIn("0007770", dump)
                self.assertIn("15", dump)

    def test_s04_ttn_market_shopping_cycle(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.import_daily_pareto_dialog, LPP_DIVISI_SEP_PATH)

            ttn = api.get_ttn_stock_tracking()
            self.assertTrue(ttn.get("success"))
            norms = {it["plu"].lstrip("0") for it in ttn["items"]}
            self.assertIn("7400010", norms)
            self.assertNotIn("747870", norms)
            self.assertNotIn("749940", norms)

            api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR AYAM NEGERI 6'S")
            ttn_after = api.get_ttn_stock_tracking()
            telur = next(it for it in ttn_after["items"] if it["plu"] == "7400010")
            self.assertEqual(telur.get("ttn_jenis") or telur.get("category_label"), "Sembako & Dapur")

            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "ttn_shopping.xlsx")
                exp = call_export_api(
                    api.export_ttn_stock_excel,
                    save_path=out_xlsx,
                    selected_plus=["7400010", "7400090"],
                )
                self.assertTrue(exp.get("success"), exp.get("error"))
                wb = openpyxl.load_workbook(out_xlsx)
                dump = " | ".join(
                    str(c.value) for row in wb.active.iter_rows() for c in row if c.value is not None
                )
                wb.close()
                self.assertIn("7400010", dump)
                self.assertIn("7400090", dump)
                self.assertNotIn("7400020", dump)

    def test_s05_physical_rack_audit_kesehatan_stok_cek_rak(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)

            health = api.get_inventory_health()
            self.assertTrue(health.get("success"))
            self.assertEqual(health["kpi"]["oos_count"], 89)
            self.assertEqual(health["kpi"]["neg_stock_count"], 8)
            self.assertEqual(health["kpi"]["dead_stock_count"], 264)

            health_bev = api.get_inventory_health(modis_rack="BEV01O01498")
            self.assertTrue(health_bev.get("success"))
            self.assertGreater(len(health_bev["items"]), 0)

            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "rack_audit.xlsx")
                exp = call_export_api(
                    api.export_rack_check_excel,
                    save_path=out_xlsx,
                    modis_rack="BEV01O01498",
                )
                self.assertTrue(exp.get("success"), exp.get("error"))
                self.assertTrue(os.path.isfile(out_xlsx))

    def test_s06_multi_period_recap_and_top_flop_analysis(self):
        with IsolatedDbContext(seed_from_baseline=True):
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            recap = api.get_multi_period_recap()
            self.assertTrue(recap.get("success"))
            self.assertGreaterEqual(len(recap["periods"]), 2)
            self.assertGreater(len(recap["items"]), 0)
            self.assertTrue(any(it.get("category_code") or it.get("category_label") for it in recap["items"]))

    def test_s07_12_month_item_trend_lookup_leading_zero_modis_lpp(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)

            trend = api.get_item_trend("0007770", 2026)
            self.assertTrue(trend.get("success"))
            self.assertEqual(len(trend["points"]), 12)
            blob = str(trend)
            self.assertIn("BRE01O01489", blob)

    def test_s08_adversarial_wrong_file_defense_across_all_three_gates(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                fake_pareto = os.path.join(tmpd, "Laporan Pareto Renamed.xls")
                shutil.copy2(LPP_DIVISI_SEP_PATH, fake_pareto)
                fake_lpp = os.path.join(tmpd, "LPP By Divisi Renamed.xls")
                shutil.copy2(PARETO_AUG_PATH, fake_lpp)
                fake_modis = os.path.join(tmpd, "Master MODIS Renamed.xls")
                shutil.copy2(LPP_QTY_OCT_PATH, fake_modis)
                rand_xlsx = make_random_xlsx(os.path.join(tmpd, "random.xlsx"))

                # Gate 1 rejections
                self.assertFalse(call_dialog_api(api.upload_excel_dialog, fake_pareto).get("success"))
                self.assertFalse(call_dialog_api(api.upload_excel_dialog, MASTER_MODIS_PATH).get("success"))
                # Gate 2 rejections
                self.assertFalse(call_dialog_api(api.upload_pb_session_dialog, fake_lpp).get("success"))
                self.assertFalse(call_dialog_api(api.import_daily_pareto_dialog, MASTER_MODIS_PATH).get("success"))
                self.assertFalse(call_dialog_api(api.upload_lpp_divisi_dialog, rand_xlsx).get("success"))
                # Gate 3 rejections
                self.assertFalse(call_dialog_api(api.upload_modis_dialog, fake_modis).get("success"))
                self.assertFalse(call_dialog_api(api.upload_modis_dialog, LPP_DIVISI_SEP_PATH).get("success"))
                # WinError 32 lock
                with simulate_locked_file(LPP_DIVISI_SEP_PATH):
                    locked = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
                    self.assertFalse(locked.get("success"))
                    self.assertTrue(locked.get("is_locked"))

            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 0)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 0)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 0)

    def test_s09_full_database_sterility_canonical_hash_and_prod_db_untouched(self):
        has_prod = os.path.isfile(PROD_DB_PATH)
        prod_before = file_stat_signature(PROD_DB_PATH) if has_prod else None
        prod_canon_before = snapshot_periods_and_items(PROD_DB_PATH) if has_prod else None
        if has_prod:
            prod_tables = get_table_names(PROD_DB_PATH)
            for req_tbl in ("modis_racks", "modis_placements", "lpp_snapshots", "lpp_snapshot_items", "periods", "items"):
                self.assertIn(req_tbl, prod_tables)
            self.assertNotIn("weekly_stock_snapshots", prod_tables)
            self.assertNotIn("weekly_stock_items", prod_tables)

        with IsolatedDbContext(seed_from_prod=has_prod) as ctx:
            tables = get_table_names(ctx.db_path)
            self.assertNotIn("weekly_stock_snapshots", tables)
            self.assertNotIn("weekly_stock_items", tables)
            for req_tbl in ("modis_racks", "modis_placements", "lpp_snapshots", "lpp_snapshot_items"):
                self.assertIn(req_tbl, tables)

            api = import_api_cls()()
            self.assertFalse(hasattr(api, "get_friday_radar_alert"))
            self.assertFalse(hasattr(api, "get_whatsapp_alert_text"))

            if not has_prod:
                call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)

            baseline_hash = snapshot_periods_and_items(ctx.db_path)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_OCT_PATH)
            call_dialog_api(api.import_daily_pareto_dialog, LPP_QTY_OCT_PATH)
            api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR")
            api.get_pb_data()
            api.get_ttn_stock_tracking()
            api.get_inventory_health()

            self.assertEqual(snapshot_periods_and_items(ctx.db_path), baseline_hash)

        if has_prod:
            self.assertEqual(file_stat_signature(PROD_DB_PATH), prod_before)
            self.assertEqual(snapshot_periods_and_items(PROD_DB_PATH), prod_canon_before)

    def test_s10_offline_assets_local_tailwind_and_node_ui_dom_verification(self):
        script_path = os.path.join(PROJECT_ROOT, "tests", "e2e_v3", "verify_ui_offline.js")
        self.assertTrue(os.path.isfile(script_path))
        proc = subprocess.run(
            ["node", script_path],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"verify_ui_offline.js failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
        )
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(payload.get("status"), "PASS")
        self.assertEqual(payload.get("runtimeErrors"), 0)
        self.assertEqual(payload.get("consoleErrors"), 0)


if __name__ == "__main__":
    unittest.main()
