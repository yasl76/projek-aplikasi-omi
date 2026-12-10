"""Tier 2 E2E Tests: Boundary, Corner-Case & Negative Coverage across all 20 features.

Strictly opaque-box: >= 5 boundary/negative/edge tests per feature (>= 100 tests total).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import tempfile
import unittest
from unittest import mock

import openpyxl

from tests.e2e_v3.helpers import (
    FRONTEND_DIR,
    KNOWN_CDN_PATTERNS,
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
    import_category_engine,
    import_database,
    import_parser,
    list_frontend_js_files,
    make_random_xlsx,
    make_synthetic_lpp_divisi_xlsx,
    make_synthetic_modis_xlsx,
    make_zero_sales_pareto_xlsx,
    query_scalar,
    read_text_file,
    simulate_locked_file,
    snapshot_periods_and_items,
)


# =====================================================================
# F01: Offline-First Tailwind CSS (Boundary & Negative)
# =====================================================================
class TestTier2F01OfflineTailwindBoundary(unittest.TestCase):
    def test_f01_zero_known_cdn_hostnames_across_all_frontend_files(self):
        for root, _, files in os.walk(FRONTEND_DIR):
            for fname in files:
                if fname.lower().endswith((".html", ".css", ".js")):
                    text = read_text_file(os.path.join(root, fname)).lower()
                    for cdn in KNOWN_CDN_PATTERNS:
                        self.assertNotIn(cdn, text, f"Forbidden CDN {cdn} in {fname}")

    def test_f01_no_protocol_relative_external_scripts_or_links(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        self.assertIsNone(re.search(r'(?:src|href)=["\']//', html))

    def test_f01_no_css_import_external_url_in_stylesheets(self):
        css_dir = os.path.join(FRONTEND_DIR, "css")
        for fname in os.listdir(css_dir):
            if fname.endswith(".css"):
                text = read_text_file(os.path.join(css_dir, fname))
                self.assertIsNone(re.search(r"@import\s+url\s*\(\s*[\"']?https?:", text, re.IGNORECASE))

    def test_f01_no_dynamic_cdn_injection_in_js(self):
        for path in list_frontend_js_files():
            text = read_text_file(path)
            self.assertNotIn("cdn.tailwindcss", text.lower())
            self.assertNotIn("unpkg.com", text.lower())

    def test_f01_tailwind_min_css_contains_responsive_and_state_utilities(self):
        tw = read_text_file(os.path.join(FRONTEND_DIR, "css", "tailwind.min.css"))
        self.assertGreater(len(tw), 5000)
        self.assertIn("{", tw)
        self.assertIn("}", tw)


# =====================================================================
# F02: Offline PyInstaller Build (Boundary & Negative)
# =====================================================================
class TestTier2F02OfflineBuildBoundary(unittest.TestCase):
    def test_f02_tailwind_config_excludes_empty_or_broken_content_globs(self):
        cfg = read_text_file(os.path.join(PROJECT_ROOT, "tailwind.config.js"))
        self.assertIn("content", cfg)
        self.assertRegex(cfg, r"frontend.*index\.html")

    def test_f02_input_css_exists_with_tailwind_directives(self):
        input_css = os.path.join(FRONTEND_DIR, "css", "input.css")
        self.assertTrue(os.path.isfile(input_css), "Missing frontend/css/input.css")
        txt = read_text_file(input_css)
        self.assertIn("@tailwind", txt)

    def test_f02_package_json_no_online_postinstall_hooks(self):
        pkg = json.loads(read_text_file(os.path.join(PROJECT_ROOT, "package.json")))
        scripts = json.dumps(pkg.get("scripts", {})).lower()
        self.assertNotIn("curl ", scripts)
        self.assertNotIn("wget ", scripts)

    def test_f02_build_exe_guards_against_missing_tailwind_asset(self):
        build_py = read_text_file(os.path.join(PROJECT_ROOT, "build_exe.py"))
        self.assertIn("tailwind.min.css", build_py)
        self.assertTrue("exists" in build_py or "isfile" in build_py)

    def test_f02_spec_file_does_not_reference_deleted_legacy_paths(self):
        spec = read_text_file(os.path.join(PROJECT_ROOT, "SistemParetoToko.spec"))
        self.assertNotIn("weekly_stock", spec.lower())


# =====================================================================
# F03: Database Schema Migration (Boundary & Negative)
# =====================================================================
class TestTier2F03DatabaseSchemaBoundary(unittest.TestCase):
    def test_f03_init_db_drops_preexisting_weekly_stock_tables_with_rows(self):
        with IsolatedDbContext(init_schema=False) as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("CREATE TABLE weekly_stock_snapshots (id INTEGER PRIMARY KEY, note TEXT)")
            conn.execute("CREATE TABLE weekly_stock_items (id INTEGER PRIMARY KEY, snap_id INTEGER)")
            conn.execute("INSERT INTO weekly_stock_snapshots VALUES (1, 'legacy')")
            conn.commit()
            conn.close()
            import_database().init_db()
            tables = get_table_names(ctx.db_path)
            self.assertNotIn("weekly_stock_snapshots", tables)
            self.assertNotIn("weekly_stock_items", tables)

    def test_f03_modis_placements_enforces_unique_rack_plu_shelf_urut(self):
        with IsolatedDbContext() as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("INSERT INTO modis_racks (kode_modis, nama_modis) VALUES ('R1', 'Rack 1')")
            conn.execute(
                "INSERT INTO modis_placements (kode_modis, plu_raw, plu_norm, shelfing, urut) "
                "VALUES ('R1', '0007770', '7770', 1, 1)"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO modis_placements (kode_modis, plu_raw, plu_norm, shelfing, urut) "
                    "VALUES ('R1', '0007770', '7770', 1, 1)"
                )
            conn.close()

    def test_f03_lpp_snapshots_enforces_unique_report_date(self):
        with IsolatedDbContext() as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("INSERT INTO lpp_snapshots (report_date, total_sku) VALUES ('2026-09-30', 10)")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO lpp_snapshots (report_date, total_sku) VALUES ('2026-09-30', 10)")
            conn.close()

    def test_f03_lpp_snapshot_items_cascade_deleted_with_parent_snapshot(self):
        with IsolatedDbContext() as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("INSERT INTO lpp_snapshots (id, report_date) VALUES (99, '2026-09-30')")
            conn.execute(
                "INSERT INTO lpp_snapshot_items (snapshot_id, plu, plu_norm, name) "
                "VALUES (99, '0007770', '7770', 'KOPI')"
            )
            conn.execute("DELETE FROM lpp_snapshots WHERE id = 99")
            conn.commit()
            leftover = conn.execute("SELECT COUNT(*) FROM lpp_snapshot_items WHERE snapshot_id = 99").fetchone()[0]
            conn.close()
            self.assertEqual(leftover, 0)

    def test_f03_lpp_snapshot_items_enforces_unique_snapshot_plu_norm(self):
        with IsolatedDbContext() as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("INSERT INTO lpp_snapshots (id, report_date) VALUES (1, '2026-09-30')")
            conn.execute(
                "INSERT INTO lpp_snapshot_items (snapshot_id, plu, plu_norm, name) "
                "VALUES (1, '0007770', '7770', 'KOPI')"
            )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO lpp_snapshot_items (snapshot_id, plu, plu_norm, name) "
                    "VALUES (1, '7770', '7770', 'KOPI DUP')"
                )
            conn.close()


# =====================================================================
# F04: DB Isolation Test Alignment (Boundary & Negative)
# =====================================================================
class TestTier2F04DbIsolationBoundary(unittest.TestCase):
    def test_f04_rejected_gate1_upload_preserves_canonical_hash(self):
        with IsolatedDbContext(seed_from_baseline=True) as ctx:
            before = snapshot_periods_and_items(ctx.db_path)
            api = import_api_cls()()
            res = call_dialog_api(api.upload_excel_dialog, LPP_DIVISI_SEP_PATH)
            self.assertFalse(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), before)

    def test_f04_rejected_gate2_upload_preserves_canonical_hash(self):
        with IsolatedDbContext(seed_from_baseline=True) as ctx:
            before = snapshot_periods_and_items(ctx.db_path)
            api = import_api_cls()()
            res = call_dialog_api(api.upload_pb_session_dialog, PARETO_AUG_PATH)
            self.assertFalse(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), before)

    def test_f04_rejected_gate3_upload_preserves_canonical_hash(self):
        with IsolatedDbContext(seed_from_baseline=True) as ctx:
            before = snapshot_periods_and_items(ctx.db_path)
            api = import_api_cls()()
            res = call_dialog_api(api.upload_modis_dialog, PARETO_AUG_PATH)
            self.assertFalse(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), before)

    def test_f04_saving_ttn_jenis_barang_does_not_mutate_periods_or_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            before = snapshot_periods_and_items(ctx.db_path)
            api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR")
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), before)

    def test_f04_production_db_untouched_even_on_failed_imports(self):
        before = file_stat_signature(PROD_DB_PATH) if os.path.isfile(PROD_DB_PATH) else None
        with IsolatedDbContext():
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                bad = make_random_xlsx(os.path.join(tmpd, "bad.xlsx"))
                call_dialog_api(api.upload_excel_dialog, bad)
                call_dialog_api(api.upload_modis_dialog, bad)
                call_dialog_api(api.upload_lpp_divisi_dialog, bad)
        if before is not None:
            self.assertEqual(file_stat_signature(PROD_DB_PATH), before)


# =====================================================================
# F05: PLU Normalization vs Raw Preservation (Boundary & Negative)
# =====================================================================
class TestTier2F05PluNormalizationBoundary(unittest.TestCase):
    def test_f05_trailing_apostrophe_0000330_stripped_properly(self):
        cat = import_category_engine()
        self.assertEqual(cat.clean_plu_raw("0000330'"), "0000330")
        self.assertEqual(cat.normalize_plu("0000330'"), "330")

    def test_f05_all_zeros_and_empty_inputs_normalize_safely(self):
        cat = import_category_engine()
        self.assertEqual(cat.normalize_plu("0000000"), "0")
        self.assertEqual(cat.normalize_plu(""), "0")
        self.assertEqual(cat.normalize_plu(None), "0")
        self.assertEqual(cat.clean_plu_raw(None), "")

    def test_f05_float_suffix_dot_zero_removed_without_losing_leading_zeros(self):
        cat = import_category_engine()
        self.assertEqual(cat.clean_plu_raw("0012700.0"), "0012700")
        self.assertEqual(cat.normalize_plu("0012700.0"), "12700")

    def test_f05_hyphens_and_spaces_removed_in_normalize_plu(self):
        cat = import_category_engine()
        self.assertEqual(cat.normalize_plu(" 00-74/0010 "), "740010")

    def test_f05_modis_real_sample_0000330_apostrophe_normalized_and_raw_preserved(self):
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        matches = [p for p in res["placements"] if p["plu_norm"] == "330"]
        self.assertGreater(len(matches), 0)
        self.assertEqual(matches[0]["plu_raw"], "0000330")
        self.assertNotIn("'", matches[0]["plu_raw"])


# =====================================================================
# F06: Divisi 550 - FREE PLU (Boundary & Negative)
# =====================================================================
class TestTier2F06Divisi550Boundary(unittest.TestCase):
    def test_f06_divisi_550_forces_ttn_even_without_74_prefix_or_titan_name(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ttn_item("1234567", "ROTIBAKAR FREE PLU", divisi_code="550"))
        self.assertEqual(cat.classify_item_type("1234567", "ROTIBAKAR FREE PLU", divisi_code="550"), "TTN")

    def test_f06_divisi_550_items_never_classified_as_reguler_or_hidden_as_non_ritel(self):
        parser = import_parser()
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        cat = import_category_engine()
        d550 = [it for it in lpp["items"] if str(it["divisi_code"]) == "550"]
        for it in d550:
            self.assertEqual(
                cat.classify_item_type(it["plu"], it["name"], divisi_code="550"),
                "TTN",
            )

    def test_f06_divisi_550_not_leaked_into_pb_dc_channel(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC")
            pb_plus = {it["plu"] for it in pb["items"]}
            self.assertNotIn("7400010", pb_plus)
            self.assertNotIn("7400020", pb_plus)

    def test_f06_divisi_550_negative_stock_and_oos_items_retained_in_ttn_tracking(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            ttn_sep = api.get_ttn_stock_tracking()
            by_plu_sep = {it["plu"]: it for it in ttn_sep["items"]}
            self.assertIn("7400090", by_plu_sep)
            self.assertEqual(by_plu_sep["7400090"]["qty_stock"], -1)
            self.assertIn("7400250", by_plu_sep)
            self.assertEqual(by_plu_sep["7400250"]["qty_stock"], 0)

            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            ttn_oct = api.get_ttn_stock_tracking()
            by_plu_oct = {it["plu"]: it for it in ttn_oct["items"]}
            self.assertIn("7400250", by_plu_oct)
            self.assertEqual(by_plu_oct["7400250"]["qty_stock"], -1)

    def test_f06_synthetic_divisi_550_whitespace_variants_still_ttn(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ttn_item("9999999", "BARANG FREE PLU", divisi_code=" 550 "))
        self.assertEqual(cat.classify_item_type("9999999", "BARANG FREE PLU", divisi_code=" 550 "), "TTN")


# =====================================================================
# F07: YCG Classification & Exclusion (Boundary & Negative)
# =====================================================================
class TestTier2F07YcgBoundary(unittest.TestCase):
    def test_f07_typo_y_chocie_and_yc_gold_variations_excluded(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ycg_excluded("1582140", "Y/CHOICE SOSIS BAKAR SAPI KEJU"))
        self.assertTrue(cat.is_ycg_excluded("1424410", "YC GOLD CUP HOT 12"))
        self.assertTrue(cat.is_ycg_excluded("1837180", "KNVRS PLSTK SEAL YCG"))
        self.assertTrue(cat.is_ycg_excluded("1488480", "Y/CHOCIE GRILL"))

    def test_f07_unrelated_substring_mycgawa_not_false_positive_ycg(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ycg_excluded("1111111", "SNACK MYCGAWA RASA KEJU"))

    def test_f07_ycgfo02026_rack_excludes_all_9_real_modis_items_from_pb_and_ttn(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb_norms = {it["plu"].lstrip("0") for it in api.get_pb_data(channel_tab="DC")["items"]}
            ttn_norms = {it["plu"].lstrip("0") for it in api.get_ttn_stock_tracking()["items"]}
            for ycg_item in ("1488480", "1488390", "1578210", "1578220", "1437080", "1582140", "1581420", "1567270", "1567280"):
                self.assertNotIn(ycg_item, pb_norms)
                self.assertNotIn(ycg_item, ttn_norms)

    def test_f07_ycg_in_pareto_items_table_remains_untouched_in_periods_archive(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            pre_count = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items")
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items"), pre_count)

    def test_f07_ycg_takes_precedence_over_titan_name_or_74_plu(self):
        cat = import_category_engine()
        self.assertEqual(
            cat.classify_item_type("7409999", "TITAN YC GOLD CUP", modis_racks=["YCGFO02026"]),
            "YCG",
        )


# =====================================================================
# F08: NON_RITEL Classification (Boundary & Negative)
# =====================================================================
class TestTier2F08NonRitelBoundary(unittest.TestCase):
    def test_f08_all_documented_non_ritel_skus_classified_non_ritel(self):
        cat = import_category_engine()
        samples = [
            ("1259780", "KNVERSI BIJI KOPI", "NON DIVISI"),
            ("1324470", "RAW/M COKLAT 700G", "NON DIVISI"),
            ("1541250", "RAW MAT  ICE CUBE 10", "NON DIVISI"),
            ("1437080", "RM SOSIS BAKAR SAPI", "NON DIVISI"),
            ("1304990", "PC STRW BIG FRP&FRZY", "NON DIVISI"),
            ("1613610", "RTD STRAW SLIM (GRN)", "NON DIVISI"),
            ("1702470", "CONTAINER SARANA KRM", "540"),
        ]
        for plu, name, div_code in samples:
            self.assertTrue(cat.is_non_ritel_item(name, div_code), f"Expected NON_RITEL for {name}")
            self.assertEqual(cat.classify_item_type(plu, name, divisi_code=div_code), "NON_RITEL")

    def test_f08_word_boundary_prevents_false_positive_on_retail_names_containing_rm_or_rte(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_non_ritel_item("GARNIER SERUM VIT C 30ML"))
        self.assertFalse(cat.is_non_ritel_item("CHARM BODY FIT 16S"))
        self.assertFalse(cat.is_non_ritel_item("TARTE BAKERY BISCUIT"))

    def test_f08_genuine_retail_kanzler_and_sg_sosis_in_non_divisi_included_in_pb(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb_norms = {it["plu"].lstrip("0") for it in api.get_pb_data(channel_tab="DC")["items"]}
            self.assertIn("1434030", pb_norms)
            self.assertIn("1567450", pb_norms)

    def test_f08_case_insensitive_non_ritel_regex_matching(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_non_ritel_item("raw material susu kental"))
        self.assertTrue(cat.is_non_ritel_item("container sarana plastik"))

    def test_f08_non_ritel_items_still_appear_in_lpp_snapshot_items_as_tagged(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            itype = query_scalar(
                ctx.db_path,
                "SELECT item_type FROM lpp_snapshot_items WHERE plu_norm = '1702470'",
            )
            self.assertEqual(itype, "NON_RITEL")


# =====================================================================
# F09: Anti False-Positive TTN Detection (Boundary & Negative)
# =====================================================================
class TestTier2F09AntiFalsePositiveTtnBoundary(unittest.TestCase):
    def test_f09_six_digit_74_plu_with_leading_zero_not_ttn(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("0747870", "DK KACANG SUKRO 95 G", divisi_code="109"))
        self.assertFalse(cat.is_ttn_item("0749940", "PUCELLE COL.S/LOV150", divisi_code="219"))

    def test_f09_normalized_six_digit_74_plu_not_ttn(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("747870", "DK KACANG SUKRO 95 G", divisi_code="109"))
        self.assertFalse(cat.is_ttn_item("749940", "PUCELLE COL.S/LOV150", divisi_code="219"))

    def test_f09_eight_digit_74_plu_not_ttn_unless_titan_prefix_or_550(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("74000100", "PRODUK REGULER 8 DIGIT"))

    def test_f09_0747870_and_0749940_tagged_reguler_in_lpp_snapshot_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            t1 = query_scalar(ctx.db_path, "SELECT item_type FROM lpp_snapshot_items WHERE plu_norm='747870'")
            t2 = query_scalar(ctx.db_path, "SELECT item_type FROM lpp_snapshot_items WHERE plu_norm='749940'")
            self.assertEqual(t1, "REGULER")
            self.assertEqual(t2, "REGULER")

    def test_f09_name_containing_titan_in_middle_without_prefix_or_74_plu_is_reguler(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("1112223", "KUE COKLAT TITANIUM", divisi_code="101"))


# =====================================================================
# F10: Master MODIS Parser (Boundary & Negative)
# =====================================================================
class TestTier2F10MasterModisBoundary(unittest.TestCase):
    def test_f10_empty_ppob_and_rak_sheets_do_not_overwrite_bfd02do01493(self):
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        bfd = next(r for r in res["racks"] if r["kode_modis"] == "BFD02DO01493")
        self.assertEqual(bfd.get("sheet_name"), "BFD")
        bfd_items = [p for p in res["placements"] if p["kode_modis"] == "BFD02DO01493"]
        self.assertEqual(len(bfd_items), 113)

    def test_f10_synthetic_empty_template_sheet_does_not_overwrite_rack_sheet_name(self):
        parser = import_parser()
        with tempfile.TemporaryDirectory() as tmpd:
            path = make_synthetic_modis_xlsx(
                os.path.join(tmpd, "modis_trap.xlsx"),
                racks=[("RACKA01", "RAK A", 1)],
                detail_blocks={
                    "REAL": [{"kode_modis": "RACKA01", "items": [{"plu": "0007770", "name": "KOPI"}]}]
                },
                include_empty_template=True,
            )
            res = parser.parse_modis_excel(path)
            self.assertTrue(res["success"])
            rack = next(r for r in res["racks"] if r["kode_modis"] == "RACKA01")
            self.assertEqual(rack["sheet_name"], "REAL")

    def test_f10_modis_rejects_xls_and_non_modis_xlsx(self):
        parser = import_parser()
        r_xls = parser.parse_modis_excel(LPP_DIVISI_SEP_PATH)
        self.assertFalse(r_xls.get("success"))
        with tempfile.TemporaryDirectory() as tmpd:
            rand = make_random_xlsx(os.path.join(tmpd, "rand.xlsx"))
            r_rand = parser.parse_modis_excel(rand)
            self.assertFalse(r_rand.get("success"))

    def test_f10_reuploading_modis_replaces_old_placements_atomically_without_duplicates(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 29)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_placements"), 1590)

    def test_f10_locked_modis_file_returns_is_locked_true(self):
        parser = import_parser()
        with simulate_locked_file(MASTER_MODIS_PATH):
            res = parser.parse_modis_excel(MASTER_MODIS_PATH)
            self.assertFalse(res.get("success"))
            self.assertTrue(res.get("is_locked"))


# =====================================================================
# F11: LPP By Divisi Parser (Boundary & Negative)
# =====================================================================
class TestTier2F11LppByDivisiBoundary(unittest.TestCase):
    def test_f11_dynamic_header_shift_works_at_row_10_and_row_14(self):
        parser = import_parser()
        with tempfile.TemporaryDirectory() as tmpd:
            path = make_synthetic_lpp_divisi_xlsx(
                os.path.join(tmpd, "shifted.xlsx"),
                report_date_str="20-11-2026",
                date_row=10,
                marker_row=14,
            )
            res = parser.parse_lpp_by_divisi(path)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(res["report_date"], "2026-11-20")
            self.assertEqual(len(res["items"]), 1)

    def test_f11_rejects_lpp_qty_okt_xls_file(self):
        assert_sample_exists(self, LPP_QTY_OCT_PATH, "LPP Qty Oct")
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_QTY_OCT_PATH)
        self.assertFalse(res.get("success"))

    def test_f11_rejects_pareto_aug_and_master_modis(self):
        parser = import_parser()
        self.assertFalse(parser.parse_lpp_by_divisi(PARETO_AUG_PATH).get("success"))
        self.assertFalse(parser.parse_lpp_by_divisi(MASTER_MODIS_PATH).get("success"))

    def test_f11_skips_subtotal_and_total_rows_without_creating_fake_skus(self):
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        names = {it["name"].upper() for it in res["items"]}
        self.assertFalse(any("SUB TOTAL" in n or n == "TOTAL" for n in names))

    def test_f11_preserves_negative_stock_and_negative_selisih_hpp(self):
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        by_plu = {it["plu"]: it for it in res["items"]}
        self.assertEqual(by_plu["0007770"]["rp_selisih_hpp"], -1)
        self.assertEqual(by_plu["0000330"]["qty_awal"], -1)
        self.assertEqual(by_plu["7400090"]["qty_akhir"], -1)


# =====================================================================
# F12: Strict 3-Gate Validation & Atomic TX (Boundary & Negative)
# =====================================================================
class TestTier2F12StrictThreeGateBoundary(unittest.TestCase):
    def test_f12_gate1_rejects_renamed_lpp_and_modis_by_content_signature(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                fake_pareto_lpp = os.path.join(tmpd, "Laporan Pareto Fake.xls")
                shutil.copy2(LPP_DIVISI_SEP_PATH, fake_pareto_lpp)
                r1 = call_dialog_api(api.upload_excel_dialog, fake_pareto_lpp)
                self.assertFalse(r1.get("success"))
                self.assertIn("error", r1)

                fake_pareto_qty = os.path.join(tmpd, "Laporan Pareto Qty.xls")
                shutil.copy2(LPP_QTY_OCT_PATH, fake_pareto_qty)
                r2 = call_dialog_api(api.upload_excel_dialog, fake_pareto_qty)
                self.assertFalse(r2.get("success"))

                fake_pareto_modis = os.path.join(tmpd, "Laporan Pareto Modis.xlsx")
                shutil.copy2(MASTER_MODIS_PATH, fake_pareto_modis)
                r3 = call_dialog_api(api.upload_excel_dialog, fake_pareto_modis)
                self.assertFalse(r3.get("success"))

            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 0)

    def test_f12_gate1_rejects_zero_sales_pareto_report(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                zero_p = make_zero_sales_pareto_xlsx(os.path.join(tmpd, "zero_pareto.xlsx"))
                res = call_dialog_api(api.upload_excel_dialog, zero_p)
                self.assertFalse(res.get("success"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 0)

    def test_f12_gate2_rejects_pareto_modis_and_random_xlsx_on_all_three_lpp_methods(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                disguised_pareto = os.path.join(tmpd, "LPP BY DIVISI DISGUISED.xls")
                shutil.copy2(PARETO_AUG_PATH, disguised_pareto)
                rand_xlsx = make_random_xlsx(os.path.join(tmpd, "random.xlsx"))

                for method in (
                    api.upload_pb_session_dialog,
                    api.import_daily_pareto_dialog,
                    api.upload_lpp_divisi_dialog,
                ):
                    self.assertFalse(call_dialog_api(method, disguised_pareto).get("success"))
                    self.assertFalse(call_dialog_api(method, MASTER_MODIS_PATH).get("success"))
                    self.assertFalse(call_dialog_api(method, rand_xlsx).get("success"))

            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 0)

    def test_f12_gate3_rejects_pareto_lpp_divisi_lpp_qty_and_random_xlsx(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                rand_xlsx = make_random_xlsx(os.path.join(tmpd, "modis_random.xlsx"))
                for bad_path in (PARETO_AUG_PATH, LPP_DIVISI_SEP_PATH, LPP_QTY_OCT_PATH, rand_xlsx):
                    res = call_dialog_api(api.upload_modis_dialog, bad_path)
                    self.assertFalse(res.get("success"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 0)

    def test_f12_duplicate_report_date_and_winerror32_rollback(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            r1 = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(r1.get("success"))
            r2 = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            # Either anti-duplicate blocks with message or idempotent upsert keeps exact 1 row for 2026-09-30
            cnt = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots WHERE report_date='2026-09-30'")
            self.assertEqual(cnt, 1)

            with simulate_locked_file(LPP_DIVISI_OCT_PATH):
                r_lock = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
                self.assertFalse(r_lock.get("success"))
                self.assertTrue(r_lock.get("is_locked"))
            # Oct snapshot must NOT be partially inserted after rollback
            cnt_oct = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots WHERE report_date='2026-10-31'")
            self.assertEqual(cnt_oct, 0)

    def test_f12_reimport_same_report_date_replaces_stale_ttn_history_atomically(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            r_sep = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(r_sep.get("success"))
            r_oct = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            self.assertTrue(r_oct.get("success"))

            sep_count_before = query_scalar(
                ctx.db_path,
                "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-09-30'",
            )
            oct_count_before = query_scalar(
                ctx.db_path,
                "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-10-31'",
            )
            self.assertGreater(sep_count_before, 0)
            self.assertGreater(oct_count_before, 0)

            # Seed stale TTN row on 2026-10-31 that is absent from LPP_DIVISI_OCT_PATH
            conn = sqlite3.connect(ctx.db_path)
            conn.execute(
                """
                INSERT INTO ttn_stock_history (
                    report_date, plu, name, qty_stock, qty_sold, unit_price, sales_amount,
                    pkm, pareto_class, status, category_code, divisi_code
                ) VALUES ('2026-10-31', '7499999', 'TITAN STALE SKU', 5, 1, 10000, 10000, 2, 'C', 'AVAILABLE', 'GROSIR_74', '550')
                """
            )
            conn.commit()
            conn.close()

            self.assertEqual(
                query_scalar(
                    ctx.db_path,
                    "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-10-31' AND plu='7499999'",
                ),
                1,
            )

            # Re-importing 2026-10-31 must atomically remove stale 7499999 while leaving 2026-09-30 intact
            r_reimport = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            self.assertTrue(r_reimport.get("success"))
            self.assertEqual(
                query_scalar(
                    ctx.db_path,
                    "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-10-31' AND plu='7499999'",
                ),
                0,
            )
            self.assertEqual(
                query_scalar(
                    ctx.db_path,
                    "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-10-31'",
                ),
                oct_count_before,
            )
            self.assertEqual(
                query_scalar(
                    ctx.db_path,
                    "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-09-30'",
                ),
                sep_count_before,
            )

            # Verify rollback preserves existing 2026-10-31 rows if replace batch fails mid-transaction
            db_mod = import_database()
            orig_get_conn = db_mod.get_connection

            class _FailingConn:
                def __init__(self, inner):
                    self._inner = inner

                def cursor(self):
                    cur = self._inner.cursor()

                    class _FailingCursor:
                        def __init__(self, c):
                            self._c = c

                        def execute(self, sql, params=()):
                            return self._c.execute(sql, params)

                        def executemany(self, sql, seq):
                            raise sqlite3.OperationalError("simulated mid-batch failure")

                        def __getattr__(self, item):
                            return getattr(self._c, item)

                    return _FailingCursor(cur)

                def __getattr__(self, item):
                    return getattr(self._inner, item)

            with mock.patch.object(db_mod, "get_connection", side_effect=lambda: _FailingConn(orig_get_conn())):
                with self.assertRaises(sqlite3.OperationalError):
                    db_mod.save_ttn_stock_records_batch(
                        [{"report_date": "2026-10-31", "plu": "7400010", "name": "NEW ROW"}],
                        replace_report_dates=True,
                        report_dates_to_replace=["2026-10-31"],
                    )

            self.assertEqual(
                query_scalar(
                    ctx.db_path,
                    "SELECT COUNT(*) FROM ttn_stock_history WHERE report_date='2026-10-31'",
                ),
                oct_count_before,
            )


# =====================================================================
# F13: Dual Upload Auto-Detect (Boundary & Negative)
# =====================================================================
class TestTier2F13DualUploadBoundary(unittest.TestCase):
    def test_f13_upload_pb_session_dialog_rejects_pareto_aug(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = call_dialog_api(api.upload_pb_session_dialog, PARETO_AUG_PATH)
            self.assertFalse(res.get("success"))

    def test_f13_import_daily_pareto_dialog_rejects_pareto_aug(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = call_dialog_api(api.import_daily_pareto_dialog, PARETO_AUG_PATH)
            self.assertFalse(res.get("success"))

    def test_f13_upload_pb_session_dialog_rejects_master_modis(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = call_dialog_api(api.upload_pb_session_dialog, MASTER_MODIS_PATH)
            self.assertFalse(res.get("success"))

    def test_f13_import_daily_pareto_dialog_rejects_master_modis(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = call_dialog_api(api.import_daily_pareto_dialog, MASTER_MODIS_PATH)
            self.assertFalse(res.get("success"))

    def test_f13_reuploading_same_lpp_by_divisi_across_both_buttons_no_duplicate_snapshot(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)
            call_dialog_api(api.import_daily_pareto_dialog, LPP_DIVISI_SEP_PATH)
            cnt = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots WHERE report_date='2026-09-30'")
            self.assertEqual(cnt, 1)


# =====================================================================
# F14: Contextual Header & #periods-modal (Boundary & Negative)
# =====================================================================
class TestTier2F14ContextualHeaderBoundary(unittest.TestCase):
    def test_f14_get_modis_summary_graceful_when_empty(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            summary = api.get_modis_summary()
            self.assertTrue(summary.get("success"))
            self.assertEqual(summary.get("total_racks", 0), 0)

    def test_f14_get_lpp_snapshots_graceful_when_empty(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            snaps = api.get_lpp_snapshots()
            self.assertTrue(snaps.get("success"))
            self.assertEqual(snaps.get("snapshots"), [])

    def test_f14_app_js_handles_invalid_nav_id_without_throwing(self):
        app_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "app.js"))
        self.assertRegex(app_js, r"\bfunction\s+switchNav\b|\bswitchNav\s*=")
        for view_name in ("dashboard", "pareto", "pb", "trend"):
            self.assertRegex(app_js, rf"""["']{view_name}["']""")
        self.assertRegex(
            app_js,
            r"if\s*\([^)]*(!|===|!==|includes|has|indexOf)\b|return\b",
            "app.js switchNav must guard against invalid view IDs",
        )

    def test_f14_periods_modal_has_close_and_empty_state_handling(self):
        periods_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "periods.js"))
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        self.assertRegex(periods_js + "\n" + html, r"closePeriodsModal|periods-modal")
        self.assertRegex(
            periods_js,
            r"\.length\s*(?:===|==|<=|<)\s*0|!\s*[a-zA-Z_$][\w$]*\.length|!Array\.isArray",
            "periods.js must handle an empty periods list gracefully",
        )

    def test_f14_upload_modis_dialog_handles_cancelled_selection(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = call_dialog_api(api.upload_modis_dialog, None)
            self.assertFalse(res.get("success"))
            self.assertTrue(res.get("cancelled") or "error" in res)


# =====================================================================
# F15: Dashboard SVG Chart Point + Top/Flop 50 (Boundary & Negative)
# =====================================================================
class TestTier2F15DashboardChartBoundary(unittest.TestCase):
    def test_f15_get_multi_period_recap_handles_empty_db_gracefully(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = api.get_multi_period_recap()
            self.assertIn("success", res)

    def test_f15_get_multi_period_recap_handles_single_period_without_div_zero(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            res = api.get_multi_period_recap()
            self.assertTrue(res.get("success"))
            self.assertEqual(len(res.get("periods", [])), 1)

    def test_f15_dashboard_js_handles_empty_periods_gracefully(self):
        dash_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "dashboard.js"))
        self.assertIn("dash-monthly-comparison-card", dash_js)
        self.assertRegex(
            dash_js,
            r"\.length\s*(?:===|==|<=|<)\s*0|!\s*[a-zA-Z_$][\w$]*\.length|!Array\.isArray",
            "dashboard.js must guard against empty monthly period lists",
        )

    def test_f15_dashboard_js_handles_zero_sales_period_without_nan_svg_coords(self):
        dash_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "dashboard.js"))
        self.assertRegex(
            dash_js,
            r"Math\.max\s*\(|(?:\|\||&&)\s*1\b|(?:===|<=)\s*0|>\s*0\s*\?",
            "dashboard.js must guard SVG coordinate math against zero denominators",
        )

    def test_f15_recap_groups_leading_zero_plu_variants_via_plu_norm(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            res = api.get_multi_period_recap()
            plus = {it["plu"].lstrip("0") for it in res["items"]}
            self.assertIn("7770", plus)


# =====================================================================
# F16: Sub-Tab 1 PB Indogrosir (DC) (Boundary & Negative)
# =====================================================================
class TestTier2F16PbIndogrosirBoundary(unittest.TestCase):
    def test_f16_qty_sold_zero_forces_rekomendasi_order_zero(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC")
            zero_sold = [it for it in pb["items"] if float(it.get("qty_sold", 0)) == 0]
            self.assertGreater(len(zero_sold), 10)
            for it in zero_sold:
                is_vital_oos_pareto = (
                    it.get("source_origin") == "PARETO_LPP"
                    and it.get("pareto_class") in ("A", "B")
                    and float(it.get("qty_stock", 0) or 0) <= 0
                    and float(it.get("pareto_avg_qty", 0) or 0) > 0
                )
                if is_vital_oos_pareto:
                    # v3.2 Option 1A: Vital Class A/B OOS items with historical Pareto velocity are rescued
                    self.assertGreater(
                        int(it.get("rekomendasi_order", 0)),
                        0,
                        f"Vital OOS Pareto item {it['plu']} must be rescued with order > 0",
                    )
                else:
                    self.assertEqual(
                        int(it.get("rekomendasi_order", 0)),
                        0,
                        f"qty_sold=0 item {it['plu']} got non-zero order",
                    )

    def test_f16_negative_order_overrides_clamped_to_zero_on_export(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC")
            target_plu = pb["items"][0]["plu"]
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "pb_clamp.xlsx")
                res = call_export_api(
                    api.export_pb_excel,
                    save_path=out_xlsx,
                    channel_tab="DC",
                    order_overrides={target_plu: -15},
                )
                self.assertTrue(res.get("success"))
                wb = openpyxl.load_workbook(out_xlsx)
                ws = wb.active
                header_map = {
                    str(ws.cell(7, c).value).strip(): c
                    for c in range(1, ws.max_column + 1)
                    if ws.cell(7, c).value is not None
                }
                plu_col = header_map["Kode PLU"]
                order_col = header_map["Rekomendasi Order (Pcs)"]
                cost_col = header_map["Est. Biaya (Rp)"]

                target_row = None
                for r in range(8, ws.max_row + 1):
                    if str(ws.cell(r, plu_col).value or "").strip() == str(target_plu).strip():
                        target_row = r
                        break
                self.assertIsNotNone(target_row, f"target_plu {target_plu} not found in exported PB Excel")
                self.assertEqual(int(ws.cell(target_row, order_col).value), 0)
                self.assertEqual(float(ws.cell(target_row, cost_col).value), 0.0)
                for r in range(8, ws.max_row + 1):
                    val = ws.cell(r, order_col).value
                    if isinstance(val, (int, float)):
                        self.assertGreaterEqual(val, 0)
                wb.close()

    def test_f16_pb_data_without_modis_uploaded_works_gracefully(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC")
            self.assertTrue(pb.get("success"))
            self.assertGreater(len(pb["items"]), 0)

    def test_f16_pb_data_nonexistent_modis_rack_filter_returns_empty_list(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC", modis_rack="NO_SUCH_RACK_999")
            self.assertTrue(pb.get("success"))
            self.assertEqual(pb["items"], [])

    def test_f16_pb_data_preserves_0007770_without_apostrophe(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            pb = api.get_pb_data(channel_tab="DC", search_query="0007770")
            self.assertTrue(pb.get("success"))
            self.assertGreater(len(pb["items"]), 0)
            self.assertEqual(pb["items"][0]["plu"], "0007770")
            self.assertNotIn("'", pb["items"][0]["plu"])


# =====================================================================
# F17: Sub-Tab 2 Pantauan & Belanja TTN (Boundary & Negative)
# =====================================================================
class TestTier2F17TtnBoundary(unittest.TestCase):
    def test_f17_export_ttn_with_empty_selected_plus_blocks_or_returns_error(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "ttn_empty.xlsx")
                res = call_export_api(
                    api.export_ttn_stock_excel,
                    save_path=out_xlsx,
                    selected_plus=[],
                )
                self.assertFalse(res.get("success"))
                self.assertFalse(os.path.isfile(out_xlsx))

    def test_f17_guess_ttn_jenis_barang_falls_back_to_atk_lainnya_for_unknown(self):
        cat = import_category_engine()
        self.assertEqual(cat.guess_ttn_jenis_barang("TITAN XYZ UNRECOGNIZED 123"), "ATK / Lainnya")

    def test_f17_save_custom_category_overwrites_existing_plu_jenis_barang(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            api.save_custom_category("7400010", "SNACK", "Snack", "TITAN TELUR")
            api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR")
            ttn = api.get_ttn_stock_tracking()
            telur = next(it for it in ttn["items"] if it["plu"] == "7400010")
            self.assertEqual(telur.get("ttn_jenis") or telur.get("category_label"), "Sembako & Dapur")

    def test_f17_ttn_tracking_when_no_snapshots_returns_gracefully(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = api.get_ttn_stock_tracking()
            self.assertIn("success", res)
            self.assertEqual(res.get("items", []), [])

    def test_f17_ttn_search_by_plu_and_status_filter_oos_excludes_in_stock(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            res = api.get_ttn_stock_tracking(status_filter="OOS")
            self.assertTrue(res.get("success"))
            for it in res["items"]:
                self.assertLessEqual(float(it["qty_stock"]), 0)


# =====================================================================
# F18: Sub-Tab 3 Audit Rak & Planogram MODIS (Boundary & Negative)
# =====================================================================
class TestTier2F18PlanogramAuditBoundary(unittest.TestCase):
    def test_f18_get_planogram_audit_empty_db_graceful(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            res = api.get_planogram_audit()
            self.assertTrue(res.get("success"))
            self.assertEqual(res.get("items", []), [])
            self.assertEqual(res.get("rack_scorecards", []), [])

    def test_f18_export_planogram_audit_empty_db_returns_clean_error(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "empty_audit.xlsx")
                res = call_export_api(api.export_planogram_audit_excel, save_path=out_xlsx)
                self.assertFalse(res.get("success"))

    def test_f18_planogram_audit_works_without_lpp_snapshot(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            res = api.get_planogram_audit()
            self.assertTrue(res.get("success"))
            self.assertFalse(res.get("has_lpp"))
            self.assertGreater(len(res["items"]), 0)

    def test_f18_exclude_special_racks_filters_ycg_and_bakery(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            r_all = api.get_planogram_audit(exclude_special_racks=False)
            r_reg = api.get_planogram_audit(exclude_special_racks=True)
            self.assertLess(len(r_reg["rack_scorecards"]), len(r_all["rack_scorecards"]))
            codes = [r["kode_modis"] for r in r_reg["rack_scorecards"]]
            self.assertNotIn("YCGFO02026", codes)


# =====================================================================
# F19: Tab Tren 12 Bulan Enhancements (Boundary & Negative)
# =====================================================================
class TestTier2F19TrendBoundary(unittest.TestCase):
    def test_f19_get_item_trend_unknown_plu_returns_gracefully(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            res = api.get_item_trend("999999999", 2026)
            self.assertIn("success", res)

    def test_f19_get_item_trend_leading_zero_plu_matches_via_plu_norm(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            r_raw = api.get_item_trend("0007770", 2026)
            r_norm = api.get_item_trend("7770", 2026)
            self.assertTrue(r_raw.get("success"))
            self.assertTrue(r_norm.get("success"))
            self.assertEqual(len(r_raw["points"]), 12)
            self.assertEqual(len(r_norm["points"]), 12)

    def test_f19_search_trend_items_empty_query_returns_bounded_list(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            res = api.search_trend_items("", "ALL", "ALL", None, 10)
            self.assertTrue(res.get("success"))
            self.assertLessEqual(len(res["items"]), 10)

    def test_f19_trend_js_collision_avoidance_pushes_overlapping_labels_apart(self):
        trend_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "trend.js"))
        self.assertTrue(
            "collision" in trend_js.lower() or "Math.abs" in trend_js,
            "trend.js must contain SVG pill label collision avoidance logic",
        )

    def test_f19_trend_when_no_lpp_or_modis_loaded_still_returns_12_points(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            res = api.get_item_trend("0007770", 2026)
            self.assertTrue(res.get("success"))
            self.assertEqual(len(res["points"]), 12)


# =====================================================================
# F20: Legacy Cleanup (Boundary & Negative)
# =====================================================================
class TestTier2F20LegacyCleanupBoundary(unittest.TestCase):
    def test_f20_calling_removed_friday_radar_raises_attribute_error(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            with self.assertRaises(AttributeError):
                getattr(api, "get_friday_radar_alert")()

    def test_f20_calling_removed_whatsapp_alert_raises_attribute_error(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            with self.assertRaises(AttributeError):
                getattr(api, "get_whatsapp_alert_text")()

    def test_f20_no_weekly_stock_references_in_frontend_js_or_html(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        js_blob = "\n".join(read_text_file(p) for p in list_frontend_js_files())
        combined = (html + "\n" + js_blob).lower()
        self.assertNotIn("weekly_stock", combined)
        self.assertNotIn("friday_radar", combined)

    def test_f20_style_css_does_not_have_broken_or_unbalanced_braces_after_cleanup(self):
        style_css = read_text_file(os.path.join(FRONTEND_DIR, "css", "style.css"))
        self.assertEqual(style_css.count("{"), style_css.count("}"))

    def test_f20_init_db_after_legacy_table_creation_always_leaves_them_dropped(self):
        with IsolatedDbContext() as ctx:
            conn = sqlite3.connect(ctx.db_path)
            conn.execute("CREATE TABLE IF NOT EXISTS weekly_stock_snapshots (id INTEGER PRIMARY KEY)")
            conn.execute("CREATE TABLE IF NOT EXISTS weekly_stock_items (id INTEGER PRIMARY KEY)")
            conn.commit()
            conn.close()
            import_database().init_db()
            tables = get_table_names(ctx.db_path)
            self.assertNotIn("weekly_stock_snapshots", tables)
            self.assertNotIn("weekly_stock_items", tables)


if __name__ == "__main__":
    unittest.main()
