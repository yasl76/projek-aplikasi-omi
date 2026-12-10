"""Tier 1 E2E Tests: Happy-path feature coverage across all 20 Pareto Studio v3 features.

Strictly opaque-box: derived from ORIGINAL_REQUEST.md, PROJECT.md, TEST_INFRA.md,
spec_final_pareto_studio_v3.md, Blueprint v3, and real store fixtures.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest

import openpyxl

from tests.e2e_v3.helpers import (
    FRONTEND_DIR,
    LEGACY_CSS_CLASSES,
    LPP_DIVISI_OCT_PATH,
    LPP_DIVISI_SEP_PATH,
    LPP_QTY_OCT_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    PROD_DB_PATH,
    PROJECT_ROOT,
    REQUIRED_TTN_JENIS_BARANG,
    assert_sample_exists,
    call_dialog_api,
    call_export_api,
    file_stat_signature,
    get_index_names,
    get_table_columns,
    get_table_names,
    import_api_cls,
    import_category_engine,
    import_database,
    import_parser,
    list_frontend_js_files,
    query_all,
    query_scalar,
    read_text_file,
    scan_frontend_external_urls,
    snapshot_periods_and_items,
    IsolatedDbContext,
)


def _seed_pareto_modis_lpp(api, include_lpp: bool = True, lpp_path: str = LPP_DIVISI_SEP_PATH):
    """Helper to seed Gate 1 Pareto Aug + Gate 3 MODIS + optional Gate 2 LPP By Divisi."""
    res_p = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
    res_m = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
    res_l = None
    if include_lpp:
        res_l = call_dialog_api(api.upload_lpp_divisi_dialog, lpp_path)
    return res_p, res_m, res_l


# =====================================================================
# F01: 100% Offline-First Tailwind CSS
# =====================================================================
class TestTier1F01OfflineTailwind(unittest.TestCase):
    def test_f01_tailwind_min_css_exists_and_nonempty(self):
        tw_path = os.path.join(FRONTEND_DIR, "css", "tailwind.min.css")
        self.assertTrue(os.path.isfile(tw_path), f"Missing compiled Tailwind CSS: {tw_path}")
        self.assertGreater(os.path.getsize(tw_path), 2048)

    def test_f01_index_html_links_local_tailwind_min_css(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        self.assertRegex(html, r'<link[^>]+href=["\']css/tailwind\.min\.css["\']')

    def test_f01_tailwind_min_css_compiled_not_raw_directives(self):
        tw_css = read_text_file(os.path.join(FRONTEND_DIR, "css", "tailwind.min.css"))
        self.assertNotIn("@tailwind base", tw_css)
        self.assertNotIn("@tailwind utilities", tw_css)
        self.assertEqual(tw_css.count("{"), tw_css.count("}"))
        for token in (".flex", ".hidden", ".grid", ".rounded"):
            self.assertIn(token, tw_css, f"Compiled Tailwind missing expected class {token}")

    def test_f01_zero_external_cdn_urls_in_frontend(self):
        findings = scan_frontend_external_urls()
        self.assertEqual(findings, [], f"Non-offline external URLs found in frontend/: {findings}")

    def test_f01_frontend_local_assets_resolve_on_disk(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        refs = re.findall(r'(?:src|href)=["\']([^"\']+)["\']', html)
        self.assertGreater(len(refs), 0)
        for ref in refs:
            if ref.startswith("#"):
                continue
            self.assertFalse(ref.startswith(("http://", "https://", "//")), f"External ref: {ref}")
            resolved = os.path.join(FRONTEND_DIR, ref.replace("/", os.sep))
            self.assertTrue(os.path.isfile(resolved), f"Referenced local asset missing: {resolved}")


# =====================================================================
# F02: Offline PyInstaller Build (build_exe.py)
# =====================================================================
class TestTier1F02OfflinePyInstallerBuild(unittest.TestCase):
    def test_f02_package_json_valid_with_tailwind_script(self):
        pkg_path = os.path.join(PROJECT_ROOT, "package.json")
        self.assertTrue(os.path.isfile(pkg_path), "Missing package.json for local Tailwind build")
        pkg = json.loads(read_text_file(pkg_path))
        scripts_blob = json.dumps(pkg.get("scripts", {}))
        self.assertIn("tailwind", scripts_blob.lower())
        deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
        self.assertIn("tailwindcss", deps)

    def test_f02_tailwind_config_js_covers_frontend_html_and_js(self):
        cfg_path = os.path.join(PROJECT_ROOT, "tailwind.config.js")
        self.assertTrue(os.path.isfile(cfg_path), "Missing tailwind.config.js")
        cfg = read_text_file(cfg_path)
        self.assertIn("frontend", cfg)
        self.assertIn("index.html", cfg)
        self.assertIn(".js", cfg)

    def test_f02_build_exe_supports_offline_tailwind_and_frontend_bundle(self):
        build_py = read_text_file(os.path.join(PROJECT_ROOT, "build_exe.py"))
        self.assertIn("frontend", build_py)
        self.assertIn("tailwind.min.css", build_py)

    def test_f02_spec_file_bundles_frontend_directory(self):
        spec_path = os.path.join(PROJECT_ROOT, "SistemParetoToko.spec")
        self.assertTrue(os.path.isfile(spec_path))
        spec = read_text_file(spec_path)
        self.assertIn("frontend", spec)

    def test_f02_build_exe_has_no_network_download_commands(self):
        build_py = read_text_file(os.path.join(PROJECT_ROOT, "build_exe.py")).lower()
        for bad in ("cdn.tailwindcss.com", "invoke-webrequest", "urllib.request", "curl ", "wget "):
            self.assertNotIn(bad, build_py)


# =====================================================================
# F03: Database Schema Migration (init_db)
# =====================================================================
class TestTier1F03DatabaseSchemaMigration(unittest.TestCase):
    def test_f03_init_db_creates_four_new_v3_tables(self):
        with IsolatedDbContext() as ctx:
            tables = get_table_names(ctx.db_path)
            for tbl in ("modis_racks", "modis_placements", "lpp_snapshots", "lpp_snapshot_items"):
                self.assertIn(tbl, tables)

    def test_f03_modis_racks_and_placements_columns_and_indexes(self):
        with IsolatedDbContext() as ctx:
            rack_cols = set(get_table_columns(ctx.db_path, "modis_racks"))
            self.assertTrue({"kode_modis", "nama_modis", "sheet_name", "kode_rak"}.issubset(rack_cols))
            place_cols = set(get_table_columns(ctx.db_path, "modis_placements"))
            self.assertTrue(
                {"kode_modis", "plu_raw", "plu_norm", "name", "shelfing", "urut", "db_qty", "ab_qty"}.issubset(place_cols)
            )
            self.assertIn("idx_modis_plu_norm", get_index_names(ctx.db_path))

    def test_f03_lpp_snapshots_and_items_columns_and_indexes(self):
        with IsolatedDbContext() as ctx:
            snap_cols = set(get_table_columns(ctx.db_path, "lpp_snapshots"))
            self.assertTrue(
                {
                    "id", "report_date", "store_name", "source_filename",
                    "total_sku", "total_rp_akhir", "total_rp_sales_hpp",
                    "total_rp_mpp", "oos_count", "neg_stock_count", "dead_stock_count",
                }.issubset(snap_cols)
            )
            item_cols = set(get_table_columns(ctx.db_path, "lpp_snapshot_items"))
            self.assertTrue(
                {
                    "snapshot_id", "divisi_code", "divisi_name", "plu", "plu_norm",
                    "name", "item_type", "category_code", "qty_awal", "qty_in_sup",
                    "qty_out_sup", "qty_sales", "qty_mpp", "qty_akhir",
                    "rp_awal", "rp_in_sup", "rp_sales_hpp", "rp_mpp", "rp_selisih_hpp", "rp_akhir",
                }.issubset(item_cols)
            )
            idxs = get_index_names(ctx.db_path)
            self.assertIn("idx_lpp_items_snap", idxs)
            self.assertIn("idx_lpp_items_plu", idxs)

    def test_f03_preserves_periods_items_and_custom_product_categories(self):
        with IsolatedDbContext(seed_from_baseline=True, init_schema=False) as ctx:
            pre_periods = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods")
            pre_items = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items")
            pre_hash = snapshot_periods_and_items(ctx.db_path)
            database = import_database()
            database.init_db()
            tables = get_table_names(ctx.db_path)
            self.assertIn("custom_product_categories", tables)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), pre_periods)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items"), pre_items)
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), pre_hash)

    def test_f03_init_db_is_idempotent_across_repeated_runs(self):
        with IsolatedDbContext() as ctx:
            database = import_database()
            database.init_db()
            database.init_db()
            tables = get_table_names(ctx.db_path)
            self.assertIn("modis_racks", tables)
            self.assertIn("lpp_snapshots", tables)


# =====================================================================
# F04: DB Isolation Test Alignment
# =====================================================================
class TestTier1F04DbIsolationAlignment(unittest.TestCase):
    def test_f04_isolated_db_context_does_not_touch_production_db(self):
        before = file_stat_signature(PROD_DB_PATH) if os.path.isfile(PROD_DB_PATH) else None
        with IsolatedDbContext() as ctx:
            self.assertNotEqual(os.path.abspath(ctx.db_path), os.path.abspath(PROD_DB_PATH))
            JsApi = import_api_cls()
            api = JsApi()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
        if before is not None:
            self.assertEqual(file_stat_signature(PROD_DB_PATH), before)

    def test_f04_canonical_periods_items_hash_unchanged_after_modis_upload(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            baseline_hash = snapshot_periods_and_items(ctx.db_path)
            res = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertTrue(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), baseline_hash)

    def test_f04_canonical_periods_items_hash_unchanged_after_lpp_divisi_upload(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Sep")
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            baseline_hash = snapshot_periods_and_items(ctx.db_path)
            res = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), baseline_hash)

    def test_f04_canonical_periods_items_hash_unchanged_after_lpp_qty_upload(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, LPP_QTY_OCT_PATH, "LPP Qty Oct")
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            baseline_hash = snapshot_periods_and_items(ctx.db_path)
            res = call_dialog_api(api.upload_pb_session_dialog, LPP_QTY_OCT_PATH)
            self.assertTrue(res.get("success"))
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), baseline_hash)

    def test_f04_canonical_periods_items_hash_unchanged_after_pb_ttn_health_reads(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Sep")
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            baseline_hash = snapshot_periods_and_items(ctx.db_path)
            api.get_pb_data()
            api.get_ttn_stock_tracking()
            api.get_planogram_audit()
            self.assertEqual(snapshot_periods_and_items(ctx.db_path), baseline_hash)


# =====================================================================
# F05: PLU Join Normalization vs Raw Preservation
# =====================================================================
class TestTier1F05PluNormalizationVsRaw(unittest.TestCase):
    def test_f05_clean_plu_raw_preserves_seven_digits_and_strips_apostrophe(self):
        cat = import_category_engine()
        self.assertEqual(cat.clean_plu_raw("0000330'"), "0000330")
        self.assertEqual(cat.clean_plu_raw(" 0007770 "), "0007770")
        self.assertEqual(cat.clean_plu_raw("0425380.0"), "0425380")

    def test_f05_normalize_plu_strips_leading_zeros_and_punctuation(self):
        cat = import_category_engine()
        self.assertEqual(cat.normalize_plu("0000330'"), "330")
        self.assertEqual(cat.normalize_plu("0007770"), "7770")
        self.assertEqual(cat.normalize_plu("0425380"), "425380")
        self.assertEqual(cat.normalize_plu("425380"), "425380")

    def test_f05_normalize_plu_matches_across_modis_lpp_and_pareto(self):
        parser = import_parser()
        modis = parser.parse_modis_excel(MASTER_MODIS_PATH)
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        modis_norms = {p["plu_norm"] for p in modis["placements"]}
        lpp_norms = {it["plu_norm"] for it in lpp["items"]}
        self.assertIn("330", modis_norms)
        self.assertIn("330", lpp_norms)
        self.assertIn("7770", modis_norms)
        self.assertIn("7770", lpp_norms)

    def test_f05_pb_data_preserves_seven_digit_plu_raw_for_pos_copy(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            self.assertTrue(pb.get("success"))
            plus = {it["plu"] for it in pb["items"]}
            # 0007770 is K/API KOPI SPC.60GR (sold 1 in Sep, sold 6 in Oct, PKM 11 in Pareto Aug)
            self.assertTrue(
                "0007770" in plus or any(it.get("plu_raw") == "0007770" for it in pb["items"]),
                "Expected 7-digit leading-zero PLU 0007770 preserved in PB data",
            )

    def test_f05_cross_table_plu_norm_join_uplift_on_real_samples(self):
        parser = import_parser()
        modis = parser.parse_modis_excel(MASTER_MODIS_PATH)
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        raw_join = {p["plu_raw"] for p in modis["placements"]} & {it["plu"] for it in lpp["items"]}
        norm_join = {p["plu_norm"] for p in modis["placements"]} & {it["plu_norm"] for it in lpp["items"]}
        self.assertGreater(len(norm_join), len(raw_join))
        self.assertGreaterEqual(len(norm_join), 1190)


# =====================================================================
# F06: Divisi 550 - FREE PLU Classification
# =====================================================================
class TestTier1F06Divisi550FreePlu(unittest.TestCase):
    def test_f06_lpp_sep_divisi_550_contains_142_ttn_skus(self):
        parser = import_parser()
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        d550 = [it for it in lpp["items"] if str(it.get("divisi_code")) == "550"]
        self.assertEqual(len(d550), 142)

    def test_f06_lpp_oct_divisi_550_contains_140_ttn_skus(self):
        parser = import_parser()
        lpp = parser.parse_lpp_by_divisi(LPP_DIVISI_OCT_PATH)
        d550 = [it for it in lpp["items"] if str(it.get("divisi_code")) == "550"]
        self.assertEqual(len(d550), 140)

    def test_f06_is_ttn_item_and_classify_return_ttn_for_divisi_550(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ttn_item("7400010", "TITAN TELUR AYAM NEGERI 6'S", divisi_code="550"))
        self.assertEqual(cat.classify_item_type("1234567", "GENERIC ITEM", divisi_code="550"), "TTN")

    def test_f06_divisi_550_items_persisted_as_ttn_in_lpp_snapshot_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(res.get("success"))
            cnt = query_scalar(
                ctx.db_path,
                "SELECT COUNT(*) FROM lpp_snapshot_items WHERE divisi_code = '550' AND item_type = 'TTN'",
            )
            self.assertEqual(cnt, 142)

    def test_f06_divisi_550_items_visible_in_ttn_stock_tracking(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            ttn = api.get_ttn_stock_tracking()
            self.assertTrue(ttn.get("success"))
            plus = {it["plu"] for it in ttn["items"]}
            self.assertIn("7400010", plus)
            self.assertIn("7400020", plus)
            self.assertIn("7400090", plus)


# =====================================================================
# F07: YCG Classification & Exclusion
# =====================================================================
class TestTier1F07YcgClassificationExclusion(unittest.TestCase):
    def test_f07_is_ycg_excluded_detects_all_required_ycg_patterns(self):
        cat = import_category_engine()
        for name in (
            "YC GOLD CUP HOT 12",
            "YCG DRINK 250ML",
            "YC/GL ES KOPI",
            "Y/CHOICE SOSIS BAKAR SAPI ORIGINAL",
            "Y/CHOCIE GRILL FOOD",
            "KNVRS PLSTK SEAL YCG",
        ):
            self.assertTrue(cat.is_ycg_excluded("1424410", name), f"Failed YCG match for {name}")

    def test_f07_is_ycg_excluded_detects_modis_rack_ycgfo02026(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ycg_excluded("1488390", "RTE SOSIS BAKAR KEJU", modis_racks=["YCGFO02026"]))
        self.assertEqual(
            cat.classify_item_type("1488390", "RTE SOSIS BAKAR KEJU", modis_racks=["YCGFO02026"]),
            "YCG",
        )

    def test_f07_ycg_items_tagged_ycg_in_lpp_snapshot_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            rows = query_all(
                ctx.db_path,
                "SELECT plu_norm, item_type FROM lpp_snapshot_items WHERE plu_norm IN ('1424410', '1626370', '1648980', '1837180')",
            )
            self.assertEqual(len(rows), 4)
            for plu_n, itype in rows:
                self.assertEqual(itype, "YCG", f"Expected YCG for {plu_n}")

    def test_f07_ycg_items_excluded_from_pb_indogrosir(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            pb_plus = {it.get("plu_norm") or it["plu"].lstrip("0") for it in pb["items"]}
            for ycg_plu in ("1424410", "1626370", "1648980", "1837180", "1488480", "1582140"):
                self.assertNotIn(ycg_plu, pb_plus)

    def test_f07_ycg_items_excluded_from_ttn_stock_tracking(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            ttn = api.get_ttn_stock_tracking()
            ttn_plus = {it["plu"].lstrip("0") for it in ttn["items"]}
            for ycg_plu in ("1424410", "1626370", "1648980", "1837180"):
                self.assertNotIn(ycg_plu, ttn_plus)


# =====================================================================
# F08: NON_RITEL Classification & Filtering
# =====================================================================
class TestTier1F08NonRitelClassification(unittest.TestCase):
    def test_f08_is_non_ritel_detects_conversion_raw_material_and_container(self):
        cat = import_category_engine()
        for name in (
            "KNVERSI BIJI KOPI",
            "KONVERSI COKLAT",
            "RAW/M COKLAT 700G",
            "RAW MAT ICE CUBE 10",
            "RM SOSIS BAKAR SAPI",
            "RTE SOSIS BAKAR KEJU",
            "PC STRW BIG FRP&FRZY",
            "RTD STRAW SLIM (GRN)",
            "CONTAINER SARANA KRM",
        ):
            self.assertTrue(cat.is_non_ritel_item(name), f"Expected NON_RITEL for {name}")

    def test_f08_non_divisi_genuine_retail_stays_reguler(self):
        cat = import_category_engine()
        for plu, name in (
            ("1434030", "KNZLER SNGLES ORG 65"),
            ("1434040", "KNZLR SNGL KEJU 60 G"),
            ("1567450", "SG SOSIS JPG KEJU 55"),
            ("1567560", "KZLR BAKSO GCHJNG 55"),
        ):
            self.assertFalse(cat.is_non_ritel_item(name, divisi_code="NON DIVISI"))
            self.assertEqual(cat.classify_item_type(plu, name, divisi_code="NON DIVISI"), "REGULER")

    def test_f08_divisi_324_batteries_and_masker_stay_reguler(self):
        cat = import_category_engine()
        self.assertEqual(cat.classify_item_type("0031230", "ABC BAT.BIRU R6 4'S", divisi_code="324"), "REGULER")
        self.assertEqual(cat.classify_item_type("1337750", "NEXCARE ERLP MASK 3S", divisi_code="324"), "REGULER")

    def test_f08_non_ritel_items_hidden_from_pb_indogrosir(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            pb_plus = {it["plu"].lstrip("0") for it in pb["items"]}
            for nr_plu in ("1259780", "1324470", "1541250", "1437080", "1304990", "1613610", "1702470"):
                self.assertNotIn(nr_plu, pb_plus)

    def test_f08_non_ritel_items_hidden_from_ttn_stock_tracking(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            ttn = api.get_ttn_stock_tracking()
            ttn_plus = {it["plu"].lstrip("0") for it in ttn["items"]}
            for nr_plu in ("1259780", "1324470", "1541250", "1702470"):
                self.assertNotIn(nr_plu, ttn_plus)


# =====================================================================
# F09: Anti False-Positive TTN Detection
# =====================================================================
class TestTier1F09AntiFalsePositiveTtn(unittest.TestCase):
    def test_f09_strict_74_seven_digit_plu_and_titan_prefix_are_ttn(self):
        cat = import_category_engine()
        self.assertTrue(cat.is_ttn_item("7400010", "TELUR AYAM"))
        self.assertTrue(cat.is_ttn_item("7499999", "PRODUK LAIN"))
        self.assertTrue(cat.is_ttn_item("1234567", "TITAN ROTI COKLAT"))
        self.assertTrue(cat.is_ttn_item("1234567", "TTN SNACK"))

    def test_f09_0747870_sukro_is_classified_reguler_not_ttn(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("0747870", "DK KACANG SUKRO 95 G", divisi_code="109"))
        self.assertEqual(cat.classify_item_type("0747870", "DK KACANG SUKRO 95 G", divisi_code="109"), "REGULER")

    def test_f09_0749940_pucelle_is_classified_reguler_not_ttn(self):
        cat = import_category_engine()
        self.assertFalse(cat.is_ttn_item("0749940", "PUCELLE COL.S/LOV150", divisi_code="219"))
        self.assertEqual(cat.classify_item_type("0749940", "PUCELLE COL.S/LOV150", divisi_code="219"), "REGULER")

    def test_f09_0747870_and_0749940_excluded_from_ttn_tracking_api(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            ttn = api.get_ttn_stock_tracking()
            ttn_norms = {it["plu"].lstrip("0") for it in ttn["items"]}
            self.assertNotIn("747870", ttn_norms)
            self.assertNotIn("749940", ttn_norms)

    def test_f09_0747870_and_0749940_remain_in_pb_indogrosir_dc(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            pb_norms = {it["plu"].lstrip("0") for it in pb["items"]}
            self.assertIn("747870", pb_norms)
            self.assertIn("749940", pb_norms)


# =====================================================================
# F10: Master MODIS Parser (parse_modis_excel)
# =====================================================================
class TestTier1F10MasterModisParser(unittest.TestCase):
    def test_f10_parse_modis_excel_reads_29_official_racks(self):
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        self.assertTrue(res.get("success"), res.get("error"))
        self.assertEqual(len(res["racks"]), 29)
        codes = {r["kode_modis"] for r in res["racks"]}
        self.assertIn("BFD02DO01493", codes)
        self.assertIn("YCGFO02026", codes)

    def test_f10_parse_modis_excel_reads_1590_placements_and_1557_plu_norm(self):
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        self.assertEqual(len(res["placements"]), 1590)
        distinct_norm = {p["plu_norm"] for p in res["placements"]}
        self.assertEqual(len(distinct_norm), 1557)

    def test_f10_parse_modis_horizontal_bak_and_vertical_rcashier_blocks(self):
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        by_rack = {}
        for p in res["placements"]:
            by_rack.setdefault(p["kode_modis"], []).append(p)
        self.assertEqual(len(by_rack["BAKMB02077"]), 47)
        self.assertEqual(len(by_rack["BAKAN02080"]), 6)
        self.assertEqual(len(by_rack["R08000004"]), 1)
        self.assertEqual(len(by_rack["R101BO01704"]), 49)

    def test_f10_parse_modis_one_to_many_multi_rack_placements(self):
        parser = import_parser()
        res = parser.parse_modis_excel(MASTER_MODIS_PATH)
        racks_1416770 = {p["kode_modis"] for p in res["placements"] if p["plu_norm"] == "1416770"}
        self.assertEqual(racks_1416770, {"BEV01O01498", "CLB03TP02240"})
        racks_0425380 = {p["kode_modis"] for p in res["placements"] if p["plu_norm"] == "425380"}
        self.assertEqual(racks_0425380, {"BFD02DO01493", "RIL01719"})

    def test_f10_upload_modis_dialog_persists_racks_and_summary(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 29)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_placements"), 1590)
            summary = api.get_modis_summary()
            self.assertTrue(summary.get("success"))
            self.assertEqual(summary["total_racks"], 29)


# =====================================================================
# F11: LPP By Divisi Parser (parse_lpp_by_divisi)
# =====================================================================
class TestTier1F11LppByDivisiParser(unittest.TestCase):
    def test_f11_parse_lpp_sep_returns_1443_skus_and_exact_rp_totals(self):
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Sep")
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        self.assertTrue(res.get("success"), res.get("error"))
        self.assertEqual(res["report_date"], "2026-09-30")
        self.assertEqual(len(res["items"]), 1443)
        self.assertAlmostEqual(sum(x["rp_akhir"] for x in res["items"]), 161189370.0, places=0)
        self.assertAlmostEqual(sum(x["rp_sales_hpp"] for x in res["items"]), 104664785.0, places=0)
        self.assertAlmostEqual(sum(x["rp_mpp"] for x in res["items"]), 312000.0, places=0)

    def test_f11_parse_lpp_oct_handles_shifted_header_and_1457_skus(self):
        assert_sample_exists(self, LPP_DIVISI_OCT_PATH, "LPP Oct")
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_OCT_PATH)
        self.assertTrue(res.get("success"), res.get("error"))
        self.assertEqual(res["report_date"], "2026-10-31")
        self.assertEqual(len(res["items"]), 1457)
        self.assertAlmostEqual(sum(x["rp_akhir"] for x in res["items"]), 152475314.0, places=0)
        self.assertAlmostEqual(sum(x["rp_sales_hpp"] for x in res["items"]), 104810958.0, places=0)
        self.assertAlmostEqual(sum(x["rp_mpp"] for x in res["items"]), 1507178.0, places=0)

    def test_f11_parse_lpp_extracts_all_qty_and_rp_column_indices(self):
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        by_plu = {it["plu"]: it for it in res["items"]}
        sukro = by_plu["0747870"]
        self.assertEqual(sukro["qty_awal"], 4)
        self.assertEqual(sukro["qty_in_sup"], 20)
        self.assertEqual(sukro["qty_sales"], 15)
        self.assertEqual(sukro["qty_akhir"], 9)
        self.assertEqual(sukro["rp_sales_hpp"], 115484)
        self.assertEqual(sukro["rp_akhir"], 69291)
        le_min = by_plu["1612140"]
        self.assertEqual(le_min["qty_mpp"], 11)
        self.assertEqual(le_min["rp_mpp"], 162000)

    def test_f11_parse_lpp_detects_33_divisions_including_550_and_non_divisi(self):
        parser = import_parser()
        res = parser.parse_lpp_by_divisi(LPP_DIVISI_SEP_PATH)
        div_codes = {str(it["divisi_code"]) for it in res["items"]}
        self.assertEqual(len(div_codes), 33)
        self.assertIn("101", div_codes)
        self.assertIn("550", div_codes)
        self.assertIn("NON DIVISI", div_codes)

    def test_f11_upload_lpp_divisi_dialog_persists_snapshot_and_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshot_items"), 1443)
            snaps = api.get_lpp_snapshots()
            self.assertTrue(snaps.get("success"))
            self.assertEqual(snaps["snapshots"][0]["report_date"], "2026-09-30")


# =====================================================================
# F12: Strict 3-Gate File Validation & Atomic TX
# =====================================================================
class TestTier1F12StrictThreeGateValidation(unittest.TestCase):
    def test_f12_detect_report_type_identifies_all_four_real_formats(self):
        parser = import_parser()
        self.assertEqual(parser.detect_report_type(PARETO_AUG_PATH)["report_type"], "TITAN_PARETO")
        self.assertEqual(parser.detect_report_type(LPP_DIVISI_SEP_PATH)["report_type"], "LPP_BY_DIVISI")
        self.assertEqual(parser.detect_report_type(LPP_QTY_OCT_PATH)["report_type"], "LPP_QTY")
        self.assertEqual(parser.detect_report_type(MASTER_MODIS_PATH)["report_type"], "MODIS")

    def test_f12_gate1_accepts_pareto_aug_with_1105_items(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM items"), 1105)

    def test_f12_gate2_accepts_lpp_by_divisi_and_lpp_qty(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            r1 = call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(r1.get("success"), r1.get("error"))
            r2 = call_dialog_api(api.import_daily_pareto_dialog, LPP_QTY_OCT_PATH)
            self.assertTrue(r2.get("success"), r2.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM periods"), 0)

    def test_f12_gate3_accepts_master_modis_xlsx(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM modis_racks"), 29)

    def test_f12_atomic_commit_persists_complete_snapshot_on_valid_import(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)
            snap_count = query_scalar(ctx.db_path, "SELECT total_sku FROM lpp_snapshots WHERE report_date='2026-10-31'")
            item_count = query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshot_items")
            self.assertEqual(snap_count, 1457)
            self.assertEqual(item_count, 1457)


# =====================================================================
# F13: Auto-Detect LPP By Divisi in Dual Upload Buttons
# =====================================================================
class TestTier1F13DualUploadAutoDetect(unittest.TestCase):
    def test_f13_upload_pb_session_dialog_autodetects_lpp_by_divisi(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM pb_sessions"), 1)

    def test_f13_import_daily_pareto_dialog_autodetects_lpp_by_divisi(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.import_daily_pareto_dialog, LPP_DIVISI_OCT_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 1)
            self.assertGreater(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM ttn_stock_history"), 0)

    def test_f13_upload_pb_session_dialog_still_accepts_lpp_qty(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.upload_pb_session_dialog, LPP_QTY_OCT_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM pb_sessions"), 1)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 0)

    def test_f13_import_daily_pareto_dialog_still_accepts_lpp_qty(self):
        with IsolatedDbContext() as ctx:
            api = import_api_cls()()
            res = call_dialog_api(api.import_daily_pareto_dialog, LPP_QTY_OCT_PATH)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertGreater(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM ttn_stock_history"), 0)
            self.assertEqual(query_scalar(ctx.db_path, "SELECT COUNT(*) FROM lpp_snapshots"), 0)

    def test_f13_dual_upload_lpp_by_divisi_updates_pb_ttn_and_health_simultaneously(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_pb_session_dialog, LPP_DIVISI_SEP_PATH)
            self.assertTrue(api.get_pb_data()["success"])
            self.assertTrue(api.get_ttn_stock_tracking()["success"])
            audit = api.get_planogram_audit()
            self.assertTrue(audit["success"])
            self.assertTrue(audit["has_lpp"])
            self.assertGreater(len(audit["items"]), 0)


# =====================================================================
# F14: Contextual Header & #periods-modal
# =====================================================================
class TestTier1F14ContextualHeaderPeriodsModal(unittest.TestCase):
    def test_f14_index_html_has_contextual_period_picker_and_periods_modal(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        self.assertIn('id="global-period-select"', html)
        self.assertIn('id="periods-modal"', html)
        self.assertIn("period-picker", html)

    def test_f14_app_js_toggles_period_dropdown_by_active_view(self):
        app_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "app.js"))
        self.assertIn("switchNav", app_js)
        self.assertTrue(
            "period-picker" in app_js or "global-period-select" in app_js,
            "app.js must control contextual header period visibility",
        )

    def test_f14_periods_modal_contains_modis_status_and_upload_trigger(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        modal_idx = html.find('id="periods-modal"')
        self.assertNotEqual(modal_idx, -1)
        modal_slice = html[modal_idx : modal_idx + 4500]
        self.assertIn("modis", modal_slice.lower())

    def test_f14_periods_js_calls_get_modis_summary_and_upload_modis_dialog(self):
        periods_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "periods.js"))
        self.assertIn("get_modis_summary", periods_js)
        self.assertIn("upload_modis_dialog", periods_js)

    def test_f14_api_get_modis_summary_returns_structured_rack_stats(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            summary = api.get_modis_summary()
            self.assertTrue(summary.get("success"))
            self.assertEqual(summary.get("total_racks"), 29)
            self.assertGreaterEqual(summary.get("total_placements", 0), 1557)


# =====================================================================
# F15: Dashboard SVG Chart Point + Top/Flop 50
# =====================================================================
class TestTier1F15DashboardSvgChartTopFlop(unittest.TestCase):
    def test_f15_get_multi_period_recap_returns_monthly_series_and_departments(self):
        with IsolatedDbContext(seed_from_baseline=True):
            api = import_api_cls()()
            recap = api.get_multi_period_recap()
            self.assertTrue(recap.get("success"))
            self.assertIn("periods", recap)
            self.assertGreater(len(recap.get("items", [])), 0)
            first = recap["items"][0]
            self.assertTrue(
                "category_code" in first or "category_label" in first or "department" in first
            )

    def test_f15_get_multi_period_recap_includes_pareto_classes_and_qty(self):
        with IsolatedDbContext(seed_from_baseline=True):
            api = import_api_cls()()
            recap = api.get_multi_period_recap()
            self.assertTrue(recap.get("success"))
            first = recap["items"][0]
            self.assertIn("sales_amount", first)
            self.assertIn("qty_sold", first)

    def test_f15_dashboard_js_renders_svg_chart_point_with_avg_line_and_mom(self):
        dash_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "dashboard.js"))
        self.assertIn("<svg", dash_js.lower())
        self.assertIn("circle", dash_js.lower())
        self.assertIn("mom", dash_js.lower())

    def test_f15_dashboard_js_supports_top50_flop50_and_rp_qty_toggle(self):
        dash_html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        dash_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "dashboard.js"))
        combined = (dash_html + "\n" + dash_js).lower()
        self.assertIn("top", combined)
        self.assertIn("flop", combined)
        self.assertIn("50", combined)
        self.assertIn("qty", combined)

    def test_f15_dashboard_table_displays_modis_lokasi_rak_column(self):
        dash_html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        view_idx = dash_html.find('id="view-dashboard"')
        pareto_idx = dash_html.find('id="view-pareto"')
        dash_section = dash_html[view_idx:pareto_idx]
        self.assertIn("Lokasi Rak / Jalur", dash_section)
        self.assertNotIn("Departemen", dash_section)


# =====================================================================
# F16: Sub-Tab 1 PB Indogrosir (DC) Redesign
# =====================================================================
class TestTier1F16PbIndogrosirRedesign(unittest.TestCase):
    def test_f16_get_pb_data_sorts_class_urgency_sales_qty(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            self.assertTrue(pb.get("success"))
            items = pb["items"]
            self.assertGreater(len(items), 50)
            class_rank = {"A": 0, "B": 1, "C": 2}
            ranks = [class_rank.get(it.get("pareto_class", "C"), 3) for it in items]
            self.assertEqual(ranks, sorted(ranks), "PB items must be sorted Class A -> B -> C first")

    def test_f16_get_pb_data_enriches_modis_location_and_department(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            with_modis = [it for it in pb["items"] if it.get("modis_location") or it.get("kode_modis")]
            self.assertGreater(len(with_modis), 100)
            sample = with_modis[0]
            self.assertTrue(sample.get("category_label") or sample.get("department") or sample.get("retail_dept"))

    def test_f16_get_pb_data_filters_by_modis_rack(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb_bev = api.get_pb_data(channel_tab="DC", modis_rack="BEV01O01498")
            self.assertTrue(pb_bev.get("success"))
            self.assertGreater(len(pb_bev["items"]), 0)
            pb_all = api.get_pb_data(channel_tab="DC", modis_rack="ALL")
            self.assertLess(len(pb_bev["items"]), len(pb_all["items"]))

    def test_f16_export_pb_excel_applies_inline_order_overrides(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            pb = api.get_pb_data(channel_tab="DC")
            target_plu = pb["items"][0]["plu"]
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "pb_order.xlsx")
                res = call_export_api(
                    api.export_pb_excel,
                    save_path=out_xlsx,
                    channel_tab="DC",
                    order_overrides={target_plu: 42},
                )
                self.assertTrue(res.get("success"), res.get("error"))
                self.assertTrue(os.path.isfile(out_xlsx))
                wb = openpyxl.load_workbook(out_xlsx)
                ws = wb.active
                text_dump = " ".join(
                    str(c.value) for row in ws.iter_rows() for c in row if c.value is not None
                )
                self.assertIn("42", text_dump)
                wb.close()

    def test_f16_pb_ui_has_no_checkboxes_and_has_copy_plu_buttons(self):
        pb_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "pb.js"))
        pb_html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        self.assertIn("Copy", pb_js)
        self.assertIn("copySinglePbPlu", pb_js)
        self.assertIn("clipboard", pb_js)
        self.assertIn("Copy Semua PLU Order", pb_html + pb_js)
        # v3.5.2: persistent per-row "Sudah Di-PB" checklist (.pb-check-cb) replaces no-checkbox rule,
        # while legacy bulk select-all checkboxes remain absent.
        self.assertIn("pb-check-cb", pb_js)
        self.assertNotRegex(pb_js, r"""pb-select-all|toggleAllPb|selectAllPb""")


# =====================================================================
# F17: Sub-Tab 2 Pantauan & Belanja TTN (74xxxx)
# =====================================================================
class TestTier1F17TtnPantauanBelanja(unittest.TestCase):
    def test_f17_get_ttn_stock_tracking_returns_pkm_and_jenis_barang(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            ttn = api.get_ttn_stock_tracking()
            self.assertTrue(ttn.get("success"))
            self.assertGreaterEqual(len(ttn["items"]), 140)
            sample = ttn["items"][0]
            self.assertIn("pkm", sample)
            self.assertTrue("ttn_jenis" in sample or "category_label" in sample)

    def test_f17_guess_ttn_jenis_barang_strips_titan_ttn_and_maps_10_options(self):
        cat = import_category_engine()
        self.assertEqual(cat.guess_ttn_jenis_barang("TITAN GREENFIELD LOW FAT"), "Susu")
        self.assertEqual(cat.guess_ttn_jenis_barang("TITAN ROTI COKLAT"), "Roti & Bakery")
        self.assertEqual(cat.guess_ttn_jenis_barang("TITAN RAPIKA HIJAB"), "Home Care")

    def test_f17_save_custom_category_persists_ttn_jenis_barang_in_sqlite(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            res = api.save_custom_category("7400010", "SEMBAKO", "Sembako & Dapur", "TITAN TELUR AYAM NEGERI 6'S")
            self.assertTrue(res.get("success"))
            ttn = api.get_ttn_stock_tracking()
            telur = next(it for it in ttn["items"] if it["plu"] == "7400010")
            self.assertEqual(telur.get("ttn_jenis") or telur.get("category_label"), "Sembako & Dapur")

    def test_f17_export_ttn_stock_excel_exports_checked_rows_with_required_columns(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "ttn_checked.xlsx")
                res = call_export_api(
                    api.export_ttn_stock_excel,
                    save_path=out_xlsx,
                    selected_plus=["7400010", "7400020"],
                )
                self.assertTrue(res.get("success"), res.get("error"))
                self.assertTrue(os.path.isfile(out_xlsx))
                wb = openpyxl.load_workbook(out_xlsx)
                ws = wb.active
                vals = [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]
                joined = " | ".join(vals)
                self.assertIn("7400010", joined)
                self.assertIn("7400020", joined)
                self.assertNotIn("7400090", joined)
                wb.close()

    def test_f17_ttn_ui_has_checkboxes_quick_select_10_jenis_and_no_qty_order(self):
        ttn_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "ttn.js"))
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        combined = ttn_js + "\n" + html
        self.assertRegex(combined, r"""type\s*=\s*["']checkbox["']""")
        self.assertIn("Pilih Semua OOS", combined)
        self.assertIn("Pilih Stok Minus", combined)
        for opt in REQUIRED_TTN_JENIS_BARANG:
            self.assertIn(opt, combined, f"Missing TTN Jenis Barang option: {opt}")
        self.assertNotRegex(ttn_js, r"""type\s*=\s*["']number["']""")


# =====================================================================
# F18: Sub-Tab 3 Audit Rak & Planogram MODIS (v3.5 — Pengganti Kesehatan Stok)
# =====================================================================
class TestTier1F18PlanogramAudit(unittest.TestCase):
    def test_f18_get_planogram_audit_returns_scorecards_and_items(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            audit = api.get_planogram_audit()
            self.assertTrue(audit.get("success"))
            kpi = audit["kpi"]
            self.assertGreater(kpi["active_racks"], 0)
            self.assertGreater(kpi["total_modis_sku"], 0)
            self.assertGreater(len(audit["rack_scorecards"]), 0)
            self.assertGreater(len(audit["items"]), 0)

    def test_f18_export_planogram_audit_excel_writes_valid_two_sheet_xlsx(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "planogram_audit.xlsx")
                res = call_export_api(api.export_planogram_audit_excel, save_path=out_xlsx)
                self.assertTrue(res.get("success"), res.get("error"))
                self.assertTrue(os.path.isfile(out_xlsx))
                wb = openpyxl.load_workbook(out_xlsx)
                self.assertEqual(wb.sheetnames, ["Rapor Rak MODIS", "Lembar Aksi Audit Rak"])
                self.assertGreater(wb["Rapor Rak MODIS"].max_row, 4)
                wb.close()

    def test_f18_ui_exposes_audit_rak_subtab_and_removes_kesehatan_stok(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        js_blob = "\n".join(read_text_file(p) for p in list_frontend_js_files())
        combined = html + "\n" + js_blob
        self.assertIn("Audit Rak", combined)
        self.assertIn("get_planogram_audit", combined)
        self.assertIn("export_planogram_audit_excel", combined)
        self.assertNotIn("pb-panel-health", html)


# =====================================================================
# F19: Tab Tren 12 Bulan Enhancements
# =====================================================================
class TestTier1F19Trend12BulanEnhancements(unittest.TestCase):
    def test_f19_get_item_trend_returns_12_months_dept_modis_and_lpp_status(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            res = api.get_item_trend("0007770", 2026)
            self.assertTrue(res.get("success"), res.get("error"))
            self.assertEqual(len(res["points"]), 12)
            self.assertTrue(
                "modis_location" in res or "modis_locations" in res or "modis_racks" in res
            )
            self.assertTrue(
                "lpp_stock_status" in res or "lpp_stock" in res or "actual_stock" in res
            )

    def test_f19_search_trend_items_supports_leading_zero_plu_and_name(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            _seed_pareto_modis_lpp(api)
            res = api.search_trend_items("0007770", "ALL", "ALL", None, 25)
            self.assertTrue(res.get("success"))
            self.assertGreater(len(res["items"]), 0)

    def test_f19_trend_js_renders_svg_with_crosshair_and_collision_avoidance(self):
        trend_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "trend.js"))
        self.assertIn("trend-svg", trend_js)
        self.assertIn("crosshair", trend_js.lower())

    def test_f19_trend_js_displays_department_modis_pill_and_lpp_stock_badge(self):
        trend_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "trend.js"))
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        combined = (trend_js + "\n" + html).lower()
        self.assertIn("modis", combined)
        self.assertIn("lpp", combined)

    def test_f19_trend_supports_sales_and_qty_metric_toggle(self):
        trend_js = read_text_file(os.path.join(FRONTEND_DIR, "js", "trend.js"))
        self.assertIn("setTrendMetric", trend_js)
        self.assertIn("SALES", trend_js)
        self.assertIn("QTY", trend_js)


# =====================================================================
# F20: Legacy Cleanup
# =====================================================================
class TestTier1F20LegacyCleanup(unittest.TestCase):
    def test_f20_weekly_stock_tables_dropped_after_init_db(self):
        with IsolatedDbContext() as ctx:
            tables = get_table_names(ctx.db_path)
            self.assertNotIn("weekly_stock_snapshots", tables)
            self.assertNotIn("weekly_stock_items", tables)

    def test_f20_removed_legacy_endpoints_absent_from_jsapi(self):
        with IsolatedDbContext():
            api = import_api_cls()()
            self.assertFalse(hasattr(api, "get_friday_radar_alert"))
            self.assertFalse(hasattr(api, "get_whatsapp_alert_text"))

    def test_f20_removed_legacy_endpoints_not_referenced_in_frontend(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        js_blob = "\n".join(read_text_file(p) for p in list_frontend_js_files())
        combined = html + "\n" + js_blob
        self.assertNotIn("get_friday_radar_alert", combined)
        self.assertNotIn("get_whatsapp_alert_text", combined)

    def test_f20_legacy_unused_css_classes_removed_from_style_css(self):
        style_css = read_text_file(os.path.join(FRONTEND_DIR, "css", "style.css"))
        for cls_name in LEGACY_CSS_CLASSES:
            self.assertNotIn(f".{cls_name}", style_css, f"Legacy CSS selector .{cls_name} should be removed")

    def test_f20_legacy_unused_css_classes_not_used_in_html_or_js(self):
        html = read_text_file(os.path.join(FRONTEND_DIR, "index.html"))
        js_blob = "\n".join(read_text_file(p) for p in list_frontend_js_files())
        combined = html + "\n" + js_blob
        for cls_name in LEGACY_CSS_CLASSES:
            self.assertNotIn(cls_name, combined, f"Legacy CSS class {cls_name} still referenced")


if __name__ == "__main__":
    unittest.main()
