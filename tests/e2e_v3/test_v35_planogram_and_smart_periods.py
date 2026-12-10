"""
Suite Pengujian E2E Pareto Studio v3.5:
  - Aturan Pareto Smart Duration (Bulan Penuh toleransi 3 hr, Parsial auto-upgrade,
    Proteksi Bulan Penuh dari Parsial, Tolak Lintas-Bulan otomatis, & Multi-Select Batch Upload)
  - Audit Rak & Planogram MODIS (4 Status Aksi, Rapor 29 Rak, Rak Khusus, Tanpa LPP, Ekspor 2 Sheet)
  - Penghapusan Bersih Kesehatan Stok & Cek Rak + 5 Simplifikasi UI
"""

import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

import openpyxl

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.api import JsApi
from src.database import (
    get_all_periods,
    get_connection,
    get_item_yearly_trend,
    get_pareto_multi_period_lookup,
    init_db,
    set_db_path,
)
from src.parser import classify_pareto_period_range


def _write_titan_pareto_xlsx(file_path: str, period_start: str, period_end: str, rows: list):
    """Membuat file Excel format TITAN_PARETO realistis dengan header Periode : DD-MM-YYYY s/d DD-MM-YYYY."""
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = "Pareto"
        ws.cell(row=1, column=1, value="TITAN EKSEKUTIF MART")
        ws.cell(row=2, column=1, value="LAPORAN PARETO PENJUALAN")
        ws.cell(row=3, column=1, value=f"Periode : {period_start} s/d {period_end}")
        # Header baris 5 (format 30 kolom seperti POS OMI Titan)
        ws.cell(row=5, column=1, value="No")
        ws.cell(row=5, column=3, value="PLU")
        ws.cell(row=5, column=4, value="Nama Barang")
        ws.cell(row=5, column=8, value="Qty")
        ws.cell(row=5, column=15, value="Harga")
        ws.cell(row=5, column=17, value="Sales")
        ws.cell(row=5, column=25, value="PKM")
        ws.cell(row=5, column=30, value="Stok")

        for idx, rec in enumerate(rows, start=1):
            r = 5 + idx
            ws.cell(row=r, column=1, value=idx)
            ws.cell(row=r, column=3, value=rec["plu"])
            ws.cell(row=r, column=4, value=rec["name"])
            ws.cell(row=r, column=8, value=rec["qty"])
            ws.cell(row=r, column=15, value=rec["price"])
            ws.cell(row=r, column=17, value=rec["sales"])
            ws.cell(row=r, column=25, value=rec.get("pkm", 10))
            ws.cell(row=r, column=30, value=rec.get("stock", 5))
        wb.save(file_path)
    finally:
        wb.close()


class TestV35PlanogramAndSmartPeriods(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="pareto_v35_")
        self.db_path = os.path.join(self.tmp_dir, "pareto_test_v35.db")
        self._orig_db = os.environ.get("PARETO_DB_PATH")
        set_db_path(self.db_path)
        init_db()
        self.api = JsApi()

    def tearDown(self):
        set_db_path(self._orig_db)
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_pareto_smart_duration_classification_full_partial_and_cross_month_rejected(self):
        # 1. Bulan penuh 31/31 hari
        m_full = classify_pareto_period_range("01-10-2026", "31-10-2026", 2026, 10, "Oktober 2026")
        self.assertEqual(m_full["period_type"], "MONTHLY_FULL")
        self.assertEqual(m_full["days_span"], 31)
        self.assertEqual(m_full["period_label"], "Oktober 2026")

        # 2. Toleransi libur 2-3 hari (29/31 hari tetap MONTHLY_FULL)
        m_tol = classify_pareto_period_range("01-10-2026", "29-10-2026", 2026, 10, "Oktober 2026")
        self.assertEqual(m_tol["period_type"], "MONTHLY_FULL")
        self.assertEqual(m_tol["days_span"], 29)
        self.assertEqual(m_tol["period_label"], "Oktober 2026")

        # 3. Parsial 7 hari
        m_part = classify_pareto_period_range("01-10-2026", "07-10-2026", 2026, 10, "Oktober 2026")
        self.assertEqual(m_part["period_type"], "PARTIAL_MONTH")
        self.assertEqual(m_part["days_span"], 7)
        self.assertIn("01–07 Okt", m_part["period_label"])

        # 4. Lintas-bulan (Feb-Jun 150 hari) -> DITOLAK OTOMATIS saat upload!
        cross_path = os.path.join(self.tmp_dir, "pareto_feb_jun.xlsx")
        _write_titan_pareto_xlsx(
            cross_path,
            "01-02-2026",
            "30-06-2026",
            [{"plu": "0007770", "name": "AQUA 600ML", "qty": 500, "price": 4000, "sales": 2000000}],
        )
        res_cross = self.api.upload_excel_dialog(cross_path)
        self.assertFalse(res_cross["success"])
        self.assertIn("lintas bulan", res_cross["error"].lower())
        self.assertEqual(len(get_all_periods()), 0)

    def test_02_partial_auto_upgrade_and_full_month_protection(self):
        sample_rows = [
            {"plu": "0007770", "name": "AQUA 600ML", "qty": 50, "price": 4000, "sales": 200000},
            {"plu": "0011220", "name": "INDOMIE GORENG", "qty": 30, "price": 3500, "sales": 105000},
        ]
        p_w1 = os.path.join(self.tmp_dir, "okt_w1.xlsx")
        p_w2 = os.path.join(self.tmp_dir, "okt_w2.xlsx")
        p_full = os.path.join(self.tmp_dir, "okt_full.xlsx")
        _write_titan_pareto_xlsx(p_w1, "01-10-2026", "07-10-2026", sample_rows)
        _write_titan_pareto_xlsx(p_w2, "01-10-2026", "14-10-2026", sample_rows)
        _write_titan_pareto_xlsx(p_full, "01-10-2026", "31-10-2026", sample_rows)

        # Upload 1-7 Okt -> tersimpan sebagai parsial
        r1 = self.api.upload_excel_dialog(p_w1)
        self.assertTrue(r1["success"], r1.get("error"))
        self.assertEqual(r1["period_type"], "PARTIAL_MONTH")
        self.assertEqual(r1["days_span"], 7)
        self.assertEqual(len(get_all_periods()), 1)

        # Upload 1-14 Okt -> OTOMATIS mengganti 1-7 Okt (tetap 1 periode di DB!)
        r2 = self.api.upload_excel_dialog(p_w2)
        self.assertTrue(r2["success"], r2.get("error"))
        self.assertEqual(r2["period_type"], "PARTIAL_MONTH")
        self.assertEqual(r2["days_span"], 14)
        self.assertEqual(len(r2["replaced_partials"]), 1)
        periods_now = get_all_periods()
        self.assertEqual(len(periods_now), 1)
        self.assertIn("01–14 Okt", periods_now[0]["period_label"])

        # Upload 1-31 Okt Penuh -> AUTO-UPGRADE mengganti parsial 1-14 Okt!
        r3 = self.api.upload_excel_dialog(p_full)
        self.assertTrue(r3["success"], r3.get("error"))
        self.assertEqual(r3["period_type"], "MONTHLY_FULL")
        self.assertEqual(r3["period_label"], "Oktober 2026")
        self.assertEqual(len(r3["replaced_partials"]), 1)
        periods_full = get_all_periods()
        self.assertEqual(len(periods_full), 1)
        self.assertEqual(periods_full[0]["period_label"], "Oktober 2026")

        # Coba salah upload parsial 1-7 Okt setelah Oktober penuh ada -> DITOLAK OTOMATIS!
        r4 = self.api.upload_excel_dialog(p_w1)
        self.assertFalse(r4["success"])
        self.assertIn("sudah tersimpan", r4["error"].lower())
        self.assertEqual(len(get_all_periods()), 1)
        self.assertEqual(get_all_periods()[0]["period_type"], "MONTHLY_FULL")

    def test_03_partial_excluded_from_pb_velocity_mom_and_yearly_trend(self):
        aug_file = os.path.join(self.tmp_dir, "aug.xlsx")
        sep_part = os.path.join(self.tmp_dir, "sep_7d.xlsx")
        _write_titan_pareto_xlsx(
            aug_file,
            "01-08-2026",
            "31-08-2026",
            [{"plu": "0007770", "name": "AQUA 600ML", "qty": 310, "price": 4000, "sales": 1240000}],
        )
        _write_titan_pareto_xlsx(
            sep_part,
            "01-09-2026",
            "07-09-2026",
            [{"plu": "0007770", "name": "AQUA 600ML", "qty": 20, "price": 4000, "sales": 80000}],
        )
        ra = self.api.upload_excel_dialog(aug_file)
        rs = self.api.upload_excel_dialog(sep_part)
        self.assertTrue(ra["success"] and rs["success"])

        # 1. Order PB velocity lookup hanya memakai MONTHLY_FULL (310 pcs / 31 hr * 30 = 300.0 pcs/bln)
        plu_map, _, _ = get_pareto_multi_period_lookup()
        aqua = plu_map.get("7770")
        self.assertIsNotNone(aqua)
        self.assertAlmostEqual(aqua["avg_monthly_qty"], 300.0, places=1)

        # 2. Tren 12 Bulan hanya memuat Agustus penuh (Sep parsial tidak membuat titik jatuh palsu!)
        trend_pts = get_item_yearly_trend("AQUA 600ML", 2026, plu="0007770")
        aug_pt = next(p for p in trend_pts if p["month_no"] == 8)
        sep_pt = next(p for p in trend_pts if p["month_no"] == 9)
        self.assertTrue(aug_pt["has_data"])
        self.assertFalse(sep_pt["has_data"])

        # 3. Dashboard multi-month recap mengecualikan parsial; single-period masih bisa dibuka
        recap_all = self.api.get_multi_period_recap()
        self.assertTrue(recap_all["success"])
        self.assertEqual(len(recap_all["periods"]), 1)
        self.assertEqual(recap_all["periods"][0]["period_label"], "Agustus 2026")

        recap_single_partial = self.api.get_multi_period_recap(rs["period_id"], rs["period_id"])
        self.assertTrue(recap_single_partial["success"])
        self.assertEqual(len(recap_single_partial["periods"]), 1)

    def test_04_multi_select_batch_upload_imports_multiple_months_and_rejects_cross_month(self):
        rows = [{"plu": "0007770", "name": "AQUA 600ML", "qty": 100, "price": 4000, "sales": 400000}]
        f_sep = os.path.join(self.tmp_dir, "sep.xlsx")
        f_okt = os.path.join(self.tmp_dir, "okt.xlsx")
        f_cross = os.path.join(self.tmp_dir, "cross.xlsx")
        _write_titan_pareto_xlsx(f_sep, "01-09-2026", "30-09-2026", rows)
        _write_titan_pareto_xlsx(f_okt, "01-10-2026", "31-10-2026", rows)
        _write_titan_pareto_xlsx(f_cross, "01-02-2026", "30-06-2026", rows)

        res = self.api.upload_excel_dialog([f_sep, f_okt, f_cross])
        self.assertTrue(res["success"])
        self.assertTrue(res["batch"])
        self.assertEqual(res["uploaded_count"], 2)
        self.assertEqual(res["failed_count"], 1)
        labels = [p["period_label"] for p in get_all_periods()]
        self.assertEqual(labels, ["September 2026", "Oktober 2026"])

    def test_05_planogram_audit_4_statuses_special_racks_no_lpp_and_excel_export(self):
        # Isi Master MODIS sintetis (1 rak reguler + 1 rak khusus YCG)
        conn = get_connection()
        try:
            conn.execute("INSERT INTO modis_racks (kode_modis, nama_modis, kode_rak) VALUES ('BEV01O01498', 'OMI BEVERAGE', '3')")
            conn.execute("INSERT INTO modis_racks (kode_modis, nama_modis, kode_rak) VALUES ('YCGFO02026', 'Y/CHOCIE GRILL FOOD', '29')")
            conn.executemany(
                "INSERT INTO modis_placements (kode_modis, plu_raw, plu_norm, name, shelfing, urut, db_qty, ab_qty) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("BEV01O01498", "0007770", "7770", "AQUA 600ML", 2, 1, 1, 1),          # PRODUCTIVE (Kelas A)
                    ("BEV01O01498", "0001110", "1110", "SIRUP LAMBAT", 4, 2, 1, 1),        # SLOW_C (Kelas C)
                    ("BEV01O01498", "0002220", "2220", "MINUMAN MATI STOK", 3, 5, 1, 1),   # DEAD_WITH_STOCK
                    ("BEV01O01498", "0003330", "3330", "SLOT HANTU KOSONG", 5, 1, 1, 1),   # GHOST_SLOT
                    ("YCGFO02026", "1567270", "1567270", "YCG SOSIS BAKAR", 1, 1, 1, 1),   # Special rack
                ],
            )
            conn.commit()
        finally:
            conn.close()

        # Upload 2 bulan Pareto penuh (menyertakan 1 Bintang Non-MODIS, 1 TTN 74 & 1 Non-Ritel yg HARUS dikecualikan!)
        p_rows = [
            {"plu": "0007770", "name": "AQUA 600ML", "qty": 200, "price": 5000, "sales": 1000000},
            {"plu": "9005861", "name": "TESSA TISSUE NON MODIS", "qty": 100, "price": 8000, "sales": 800000},  # ADD_TO_RACK
            {"plu": "7401001", "name": "TITAN BERAS 5KG", "qty": 80, "price": 70000, "sales": 5600000},        # TTN -> BUKAN ADD_TO_RACK
            {"plu": "0099999", "name": "RAW MAT KONVERSI", "qty": 50, "price": 20000, "sales": 1000000},       # Non-Ritel -> BUKAN ADD_TO_RACK
            {"plu": "0001110", "name": "SIRUP LAMBAT", "qty": 1, "price": 10000, "sales": 10000},              # SLOW_C
        ]
        f1 = os.path.join(self.tmp_dir, "jul.xlsx")
        f2 = os.path.join(self.tmp_dir, "agu.xlsx")
        _write_titan_pareto_xlsx(f1, "01-07-2026", "31-07-2026", p_rows)
        _write_titan_pareto_xlsx(f2, "01-08-2026", "31-08-2026", p_rows)
        self.assertTrue(self.api.upload_excel_dialog(f1)["success"])
        self.assertTrue(self.api.upload_excel_dialog(f2)["success"])

        # 1. Audit TANPA LPP harus tetap berjalan mulus!
        audit_no_lpp = self.api.get_planogram_audit("LAST_3", False)
        self.assertTrue(audit_no_lpp["success"], audit_no_lpp.get("error"))
        self.assertFalse(audit_no_lpp["has_lpp"])
        by_plu = {it["plu_norm"]: it for it in audit_no_lpp["items"]}
        self.assertEqual(by_plu["7770"]["audit_status"], "PRODUCTIVE")
        self.assertEqual(by_plu["1110"]["audit_status"], "SLOW_C")
        self.assertEqual(by_plu["2220"]["audit_status"], "REMOVE_OR_CLEAR")
        self.assertEqual(by_plu["3330"]["audit_status"], "REMOVE_OR_CLEAR")
        self.assertEqual(by_plu["9005861"]["audit_status"], "ADD_TO_RACK")
        # TTN 74 & Non-Ritel TIDAK BOLEH masuk ADD_TO_RACK!
        self.assertNotIn("7401001", by_plu)
        self.assertNotIn("99999", by_plu)

        # 2. Tambah LPP snapshot -> 2220 jadi DEAD_WITH_STOCK dengan modal Rp 250.000!
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("INSERT INTO lpp_snapshots (report_date, source_filename, total_sku) VALUES ('2026-10-31', 'lpp.xls', 2)")
            sid = cur.lastrowid
            cur.execute(
                "INSERT INTO lpp_snapshot_items (snapshot_id, divisi_code, divisi_name, plu, plu_norm, name, qty_akhir, rp_akhir) VALUES (?, '100', 'BEVERAGE', '0002220', '2220', 'MINUMAN MATI STOK', 25, 250000)",
                (sid,),
            )
            cur.execute(
                "INSERT INTO lpp_snapshot_items (snapshot_id, divisi_code, divisi_name, plu, plu_norm, name, qty_akhir, rp_akhir) VALUES (?, '100', 'BEVERAGE', '0003330', '3330', 'SLOT HANTU KOSONG', 0, 0)",
                (sid,),
            )
            conn.commit()
        finally:
            conn.close()

        audit_lpp = self.api.get_planogram_audit("LAST_3", False)
        self.assertTrue(audit_lpp["has_lpp"])
        by_plu2 = {it["plu_norm"]: it for it in audit_lpp["items"]}
        self.assertEqual(by_plu2["2220"]["sub_status"], "DEAD_WITH_STOCK")
        self.assertEqual(by_plu2["2220"]["dead_capital_rp"], 250000.0)
        self.assertEqual(by_plu2["3330"]["sub_status"], "GHOST_SLOT")
        self.assertEqual(audit_lpp["kpi"]["total_dead_capital_rp"], 250000.0)

        # 3. exclude_special_racks=True menyembunyikan YCGFO02026
        audit_reg = self.api.get_planogram_audit("LAST_3", True)
        rack_codes = [r["kode_modis"] for r in audit_reg["rack_scorecards"]]
        self.assertIn("BEV01O01498", rack_codes)
        self.assertNotIn("YCGFO02026", rack_codes)

        # 4. Ekspor Excel 2-sheet valid
        xlsx_out = os.path.join(self.tmp_dir, "audit_out.xlsx")
        exp = self.api.export_planogram_audit_excel(
            period_scope="LAST_3",
            modis_rack="ALL",
            audit_tab="REMOVE_OR_CLEAR",
            save_path=xlsx_out,
        )
        self.assertTrue(exp["success"], exp.get("error"))
        self.assertTrue(os.path.isfile(xlsx_out))
        wb = openpyxl.load_workbook(xlsx_out)
        try:
            self.assertEqual(wb.sheetnames, ["Rapor Rak MODIS", "Lembar Aksi Audit Rak"])
            self.assertGreaterEqual(wb["Lembar Aksi Audit Rak"].max_row, 6)
        finally:
            wb.close()

    def test_06_removed_health_and_five_ui_simplifications_verified(self):
        # Backend: Kesehatan Stok benar-benar dihapus
        self.assertFalse(hasattr(JsApi, "get_inventory_health"))
        self.assertFalse(hasattr(JsApi, "export_rack_check_excel"))
        self.assertTrue(hasattr(JsApi, "get_planogram_audit"))
        self.assertTrue(hasattr(JsApi, "export_planogram_audit_excel"))

        with open(os.path.join(PROJECT_ROOT, "frontend", "index.html"), "r", encoding="utf-8") as f:
            html = f.read()

        # Kesehatan Stok dihapus total, diganti Audit Rak & Planogram
        self.assertNotIn("pb-panel-health", html)
        self.assertNotIn("btn-pb-subtab-health", html)
        self.assertIn("pb-panel-planogram", html)
        self.assertIn("btn-pb-subtab-planogram", html)

        # 5 Simplifikasi UI terverifikasi
        self.assertNotIn("btn-ttn-import", html)               # 1. Unified 1 tombol LPP
        self.assertIn("+ Unggah LPP Terbaru", html)
        self.assertNotIn("quick-edit-category-modal", html)    # 2. 2 modal & sisa Departemen dihapus
        self.assertNotIn("category-verification-modal", html)
        self.assertNotIn("trend-dept-badge", html)
        self.assertNotIn('value="NON_MODIS"', html)            # 3. Opsi ganda dropdown Pareto dihapus
        self.assertNotIn("btn-dash-filter-top50", html)        # 4. Duplikasi Top/Flop 50 di Dashboard dihapus
        self.assertNotIn("btn-dash-filter-flop50", html)
        self.assertNotIn("btn-ttn-select-oos", html)           # 5. 3 tombol seleksi ganda TTN & kotak YCG dihapus
        self.assertNotIn("Produk YCG dikecualikan otomatis dari kalkulasi PB", html)

        # Audit Rak pada salinan terisolasi database nyata toko
        prod_db = os.path.join(PROJECT_ROOT, "data", "pareto_store.db")
        if os.path.isfile(prod_db):
            copy_db = os.path.join(self.tmp_dir, "prod_copy.db")
            shutil.copy2(prod_db, copy_db)
            set_db_path(copy_db)
            init_db()
            api_real = JsApi()
            real_audit = api_real.get_planogram_audit("LAST_3", False)
            self.assertTrue(real_audit["success"])
            self.assertGreaterEqual(real_audit["kpi"]["active_racks"], 20)
            self.assertGreater(real_audit["kpi"]["dead_count"], 100)
            self.assertGreater(real_audit["kpi"]["total_dead_capital_rp"], 1000000)
            self.assertGreater(real_audit["kpi"]["star_non_modis_count"], 10)


if __name__ == "__main__":
    unittest.main()
