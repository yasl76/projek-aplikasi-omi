import os
import sys
import unittest
import tempfile
import shutil
import sqlite3
import openpyxl
import pandas as pd
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parser import parse_excel_file, validate_parsed_sales_report, validate_parsed_stock_report
from src.database import get_db_path, init_db, set_db_path, _is_dir_writable
from src.api import JsApi

class TestInstallerAndUploadFixes(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.temp_files = []
        self._old_db = os.environ.get('PARETO_DB_PATH')
        self.test_db_path = os.path.join(self.temp_dir, 'isolated_installer.db')
        set_db_path(self.test_db_path)
        init_db()

    def tearDown(self):
        for f in self.temp_files:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass
        set_db_path(self._old_db)
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_mode_sales_rejects_zero_sales_stock_file(self):
        """Mode sales harus menolak file stok (LPP/generic) maupun Pareto dengan sales=0 & qty_sold=0."""
        lpp_path = os.path.join(self.temp_dir, 'laporan_stok_harian.xlsx')
        self._write_lpp_qty_xlsx(lpp_path, [
            [1, '1001', 'Gula Pasir 1kg', 0, 0, 0, 15, 30],
            [2, '1002', 'Minyak Goreng 2L', 0, 0, 0, 20, 40],
        ])
        self.temp_files.append(lpp_path)

        with self.assertRaises(ValueError) as ctx_lpp:
            parse_excel_file(lpp_path, mode='sales')
        self.assertIn("ditolak di pintu Arsip Penjualan", str(ctx_lpp.exception))

        # Juga verifikasi TITAN_PARETO bersales 0 ditolak oleh Gate 1
        zero_pareto = os.path.join(self.temp_dir, 'zero_sales_pareto.xlsx')
        wb = openpyxl.Workbook()
        try:
            ws = wb.active
            ws.append(['TITAN EKSEKUTIF MART'])
            ws.append(['LAPORAN PARETO (SALES per TANGGAL)'])
            ws.append(['Periode : 01-10-2026 s/d 31-10-2026'])
            ws.append(['No', 'PLU', 'Nama Barang', 'Qty', 'Penjualan', 'Stok', 'PKM'])
            ws.append([1, '1001', 'Gula Pasir 1kg', 0, 0, 15, 30])
            wb.save(zero_pareto)
        finally:
            wb.close()
        self.temp_files.append(zero_pareto)

        with self.assertRaises(ValueError) as ctx_pareto:
            parse_excel_file(zero_pareto, mode='sales')
        self.assertIn("Total nilai penjualan (omset) bernilai Rp 0", str(ctx_pareto.exception))

    def _write_lpp_qty_xlsx(self, path, rows, date_str='09-10-2026'):
        wb = openpyxl.Workbook()
        try:
            ws = wb.active
            ws.append(['TITAN EKSEKUTIF MART'])
            ws.append(['LAPORAN POSISI PERSEDIAAN'])
            ws.append([f'PERIODE S/D : {date_str}'])
            ws.append([])
            ws.append(['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Penjualan', 'Stok', 'PKM'])
            for row in rows:
                ws.append(row)
            wb.save(path)
        finally:
            wb.close()

    def test_mode_stock_accepts_zero_sales_stock_file(self):
        """Mode stock harus menerima LPP_QTY meskipun omset & qty_sold=0, dan menolak file non-LPP tanpa signature."""
        file_path = os.path.join(self.temp_dir, 'laporan_stok_harian.xlsx')
        self._write_lpp_qty_xlsx(file_path, [
            [1, '1001', 'Gula Pasir 1kg', 0, 0, 0, 15, 30],
            [2, '1002', 'Minyak Goreng 2L', 0, 0, 0, 20, 40],
        ])
        self.temp_files.append(file_path)

        res = parse_excel_file(file_path, mode='stock')
        self.assertEqual(res.get('report_type'), 'LPP_QTY')
        self.assertIn('df', res)
        self.assertEqual(len(res['df']), 2)
        self.assertEqual(res['df'].iloc[0]['name'], 'Gula Pasir 1kg')
        self.assertEqual(res['df'].iloc[0]['qty_stock'], 15.0)

        # File generik tanpa signature LAPORAN POSISI PERSEDIAAN harus ditolak Gate 2
        generic_path = os.path.join(self.temp_dir, 'generic_zero_sales.xlsx')
        pd.DataFrame({
            'No': [1], 'PLU': ['1001'], 'Nama Barang': ['Gula Pasir 1kg'],
            'Qty': [0], 'Penjualan': [0], 'Stok': [15], 'PKM': [30],
        }).to_excel(generic_path, index=False)
        self.temp_files.append(generic_path)
        with self.assertRaises(ValueError):
            parse_excel_file(generic_path, mode='stock')

    def test_validate_parsed_stock_report_rejects_invalid_data(self):
        """validate_parsed_stock_report harus menolak file tanpa kolom barang atau baris kosong."""
        # Empty DataFrame
        with self.assertRaises(ValueError):
            validate_parsed_stock_report({'df': pd.DataFrame()}, 'empty.xlsx')

        # No name or plu
        df_invalid = pd.DataFrame({'Nilai': [100, 200]})
        with self.assertRaises(ValueError):
            validate_parsed_stock_report({'df': df_invalid}, 'invalid.xlsx')

    def test_get_db_path_prioritizes_pareto_db_path_env(self):
        """get_db_path harus memprioritaskan PARETO_DB_PATH jika diset."""
        custom_db = os.path.join(self.temp_dir, 'custom_pareto.db')
        set_db_path(custom_db)
        self.assertEqual(get_db_path(), custom_db)
        set_db_path(self.test_db_path)

    def test_get_db_path_frozen_writable_local(self):
        """Dalam mode frozen jika local ./data writable, gunakan local ./data/pareto_store.db."""
        mock_exe = os.path.join(self.temp_dir, "SistemParetoToko.exe")
        with patch('sys.frozen', True, create=True), \
             patch('sys.executable', mock_exe), \
             patch.dict(os.environ, {}, clear=True):
            
            # Ensure local data is writable
            local_data_dir = os.path.join(self.temp_dir, "data")
            os.makedirs(local_data_dir, exist_ok=True)
            
            chosen_path = get_db_path()
            expected_path = os.path.join(local_data_dir, "pareto_store.db")
            self.assertEqual(chosen_path, expected_path)

    def test_get_db_path_frozen_readonly_fallback_to_appdata(self):
        """Dalam mode frozen jika local ./data tidak writable, fallback ke %APPDATA%."""
        mock_exe = os.path.join(self.temp_dir, "SistemParetoToko.exe")
        fake_appdata = os.path.join(self.temp_dir, "FakeAppData")
        
        with patch('sys.frozen', True, create=True), \
             patch('sys.executable', mock_exe), \
             patch.dict(os.environ, {'APPDATA': fake_appdata}, clear=True), \
             patch('src.database._is_dir_writable', return_value=False):
            
            chosen_path = get_db_path()
            expected_path = os.path.join(fake_appdata, "SistemParetoToko", "data", "pareto_store.db")
            self.assertEqual(chosen_path, expected_path)

    def test_init_db_copies_template_if_missing(self):
        """init_db menyalin template database jika file di tujuan belum ada."""
        fake_appdata = os.path.join(self.temp_dir, "AppDataDir")
        mock_exe_dir = os.path.join(self.temp_dir, "AppDir")
        mock_exe = os.path.join(mock_exe_dir, "SistemParetoToko.exe")
        internal_data = os.path.join(mock_exe_dir, "_internal", "data")
        os.makedirs(internal_data, exist_ok=True)

        # Buat database template di _internal/data
        template_db = os.path.join(internal_data, "pareto_store.db")
        conn_tpl = sqlite3.connect(template_db)
        conn_tpl.execute("CREATE TABLE tpl_flag (id INT);")
        conn_tpl.commit()
        conn_tpl.close()

        with patch('sys.frozen', True, create=True), \
             patch('sys.executable', mock_exe), \
             patch.dict(os.environ, {'APPDATA': fake_appdata}, clear=True), \
             patch('src.database._is_dir_writable', return_value=False):
            
            dest_db = get_db_path()
            self.assertFalse(os.path.exists(dest_db))
            
            init_db()
            
            self.assertTrue(os.path.exists(dest_db))
            # Verify template table exists in newly copied database
            conn_dest = sqlite3.connect(dest_db)
            cur = conn_dest.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='tpl_flag';")
            self.assertIsNotNone(cur.fetchone())
            conn_dest.close()

    def test_file_dialog_includes_directory_parameter(self):
        """Memverifikasi bahwa create_file_dialog menyertakan parameter directory."""
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = []
        api = JsApi(window=mock_window)

        # 1. upload_excel_dialog
        api.upload_excel_dialog()
        args, kwargs = mock_window.create_file_dialog.call_args
        self.assertIn('directory', kwargs)
        self.assertTrue(len(kwargs['directory']) > 0)

        # 2. upload_pb_session_dialog
        mock_window.reset_mock()
        api.upload_pb_session_dialog()
        args, kwargs = mock_window.create_file_dialog.call_args
        self.assertIn('directory', kwargs)
        self.assertTrue(len(kwargs['directory']) > 0)

    def test_error_separation_database_vs_excel_locked(self):
        """Memverifikasi bahwa error database SQLite tidak menyamar sebagai is_locked (Excel dibuka)."""
        sample_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [sample_path]
        api = JsApi(window=mock_window)

        with patch('src.api.save_period_data', side_effect=sqlite3.OperationalError("unable to open database file: Permission denied")):
            res = api.upload_excel_dialog()
            self.assertFalse(res.get("success"))
            self.assertFalse(res.get("is_locked", False), "Database permission error must NOT be flagged as is_locked!")
            self.assertIn("Kesalahan Database SQLite", res.get("error"))

    def test_upload_pb_session_uses_mode_stock(self):
        """upload_pb_session_dialog harus menerima LPP_QTY via mode='stock' dan menolak TITAN_PARETO."""
        file_path = os.path.join(self.temp_dir, 'pb_stock_test.xlsx')
        self._write_lpp_qty_xlsx(file_path, [
            [1, '1001', 'Item A', 0, 0, 0, 5, 15],
            [2, '1002', 'Item B', 0, 0, 0, 10, 20],
        ])
        self.temp_files.append(file_path)

        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [file_path]
        api = JsApi(window=mock_window)

        res = api.upload_pb_session_dialog()
        self.assertTrue(res.get("success"), f"Upload PB stock should succeed: {res}")
        self.assertEqual(res.get("total_items"), 2)

        # Deep verification: get_pb_data must NOT return 0 items for stock session!
        pb_res = api.get_pb_data(use_session=True)
        self.assertTrue(pb_res.get("success"))
        self.assertEqual(len(pb_res.get("items")), 2, "Items with stock < pkm must be recommended!")
        # Item A: stock 5, PKM 15 -> order 10
        item_a = next(i for i in pb_res["items"] if i["plu"] == "1001")
        self.assertEqual(item_a["rekomendasi_order"], 10)
        # Item B: stock 10, PKM 20 -> order 10
        item_b = next(i for i in pb_res["items"] if i["plu"] == "1002")
        self.assertEqual(item_b["rekomendasi_order"], 10)

        # Gate 2 rejection: TITAN_PARETO file must be rejected
        pareto_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        if os.path.exists(pareto_path):
            mock_window.create_file_dialog.return_value = [pareto_path]
            rej = api.upload_pb_session_dialog()
            self.assertFalse(rej.get("success"))
            self.assertIn("ditolak", rej.get("error", "").lower())

    def test_get_db_path_frozen_readonly_db_file_fallback_to_appdata(self):
        """Jika folder lokal writable namun file pareto_store.db readonly, fallback ke %APPDATA%."""
        mock_exe = os.path.join(self.temp_dir, "SistemParetoToko.exe")
        fake_appdata = os.path.join(self.temp_dir, "FakeAppData")
        local_data = os.path.join(self.temp_dir, "data")
        os.makedirs(local_data, exist_ok=True)
        local_db = os.path.join(local_data, "pareto_store.db")
        with open(local_db, 'w') as f:
            f.write("test")

        with patch('sys.frozen', True, create=True), \
             patch('sys.executable', mock_exe), \
             patch.dict(os.environ, {'APPDATA': fake_appdata}, clear=True), \
             patch('src.database._is_dir_writable', return_value=True), \
             patch('src.database._is_file_writable', return_value=False):

            chosen_path = get_db_path()
            expected_path = os.path.join(fake_appdata, "SistemParetoToko", "data", "pareto_store.db")
            self.assertEqual(chosen_path, expected_path)

    def test_pb_stock_session_enriches_from_previous_period_if_available(self):
        """Upload stok harian dengan sales=0 diperkaya kelas Pareto & harga dari periode resmi toko."""
        # 1. Simpan periode resmi dengan 1 item Kelas A
        from src.database import save_period_data
        period_info = {
            'period_label': 'Januari 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'year': 2026,
            'month_no': 1
        }
        df_monthly = pd.DataFrame([{
            'no': 1, 'plu': '7400001', 'name': 'SARI ROTI TAWAR',
            'qty_sold': 100.0, 'unit_price': 15000.0, 'sales_amount': 1500000.0,
            'qty_stock': 5.0, 'pkm': 40.0, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1
        }])
        save_period_data(period_info, df_monthly)

        # 2. Upload file stok PB harian baru dengan omset=0 dan unit_price=0
        file_path = os.path.join(self.temp_dir, 'daily_stock_enrich.xlsx')
        self._write_lpp_qty_xlsx(file_path, [
            [1, '7400001', 'SARI ROTI TAWAR', 0, 0, 0, 2, 40],
        ])
        self.temp_files.append(file_path)

        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [file_path]
        api = JsApi(window=mock_window)

        res = api.upload_pb_session_dialog()
        self.assertTrue(res.get("success"))

        pb_res = api.get_pb_data(use_session=True)
        self.assertTrue(pb_res.get("success"))
        self.assertEqual(len(pb_res["items"]), 1)
        item = pb_res["items"][0]
        # Harus diperkaya menjadi Kelas A dan harga Rp 15.000
        self.assertEqual(item["pareto_class"], "A")
        self.assertEqual(item["unit_price"], 15000.0)
        # v3.6.0 Anti-Expired Perishable Cap (max 7 hari untuk Roti/Fresh): 100 pcs / 31 hr = 3.226/hr -> ceil(22.58)=23 - stk 2 = 21
        self.assertEqual(item["rekomendasi_order"], 21)

if __name__ == '__main__':
    unittest.main()

