import os
import sys
import tempfile
import shutil
import unittest
from unittest.mock import MagicMock
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.database import (
    init_db, set_db_path, get_connection, get_all_periods, get_period_items,
    save_period_data, save_pb_session, get_active_pb_session, get_pb_session_items,
    deactivate_pb_session, delete_pb_session, search_trend_products
)
from src.api import JsApi

class TestPbSessionAndTrendSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Gunakan database terisolasi di folder temporer agar data/pareto_store.db 100% steril
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_test_pareto.db')
        set_db_path(cls.test_db_path)
        init_db()
        cls.api = JsApi()

        # Siapkan sample data bulanan resmi untuk pengujian fallback
        cls.sample_monthly_df = pd.DataFrame([
            {'no': 1, 'plu': '15001', 'name': 'BERAS PREMIUM 5KG', 'qty_sold': 120.0, 'unit_price': 65000.0, 'sales_amount': 7800000.0, 'qty_stock': 15.0, 'pkm': 30.0, 'pareto_class': 'A', 'cum_pct': 55.0, 'rank_no': 1},
            {'no': 2, 'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 500.0, 'unit_price': 3500.0, 'sales_amount': 1750000.0, 'qty_stock': 8.0, 'pkm': 48.0, 'pareto_class': 'A', 'cum_pct': 72.0, 'rank_no': 2},
            {'no': 3, 'plu': '7400001', 'name': 'ROTI TAWAR TITAN FRESH', 'qty_sold': 80.0, 'unit_price': 15000.0, 'sales_amount': 1200000.0, 'qty_stock': 2.0, 'pkm': 10.0, 'pareto_class': 'A', 'cum_pct': 80.0, 'rank_no': 3},
            {'no': 4, 'plu': '7400002', 'name': 'TELUR AYAM NEGERI 1KG', 'qty_sold': 60.0, 'unit_price': 28000.0, 'sales_amount': 1680000.0, 'qty_stock': 4.0, 'pkm': 12.0, 'pareto_class': 'B', 'cum_pct': 90.0, 'rank_no': 4},
            {'no': 5, 'plu': '07005', 'name': 'INDOMIE GORENG SPESIAL', 'qty_sold': 250.0, 'unit_price': 3100.0, 'sales_amount': 775000.0, 'qty_stock': 20.0, 'pkm': 50.0, 'pareto_class': 'B', 'cum_pct': 95.0, 'rank_no': 5},
            {'no': 6, 'plu': '16010', 'name': 'SABUN CUCI PIRING LIME', 'qty_sold': 30.0, 'unit_price': 12000.0, 'sales_amount': 360000.0, 'qty_stock': 1.0, 'pkm': 8.0, 'pareto_class': 'C', 'cum_pct': 100.0, 'rank_no': 6},
        ])

        cls.monthly_period_info = {
            'period_label': 'Agustus 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-08-2026',
            'period_end': '31-08-2026',
            'year': 2026,
            'month_no': 8
        }
        cls.monthly_period_id = save_period_data(cls.monthly_period_info, cls.sample_monthly_df)

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_01_pb_session_isolation_preserves_monthly_tables(self):
        """Memastikan tabel periods dan items bulanan tetap 100% steril saat sesi PB harian diunggah."""
        initial_periods = get_all_periods()
        initial_period_count = len(initial_periods)
        initial_items = get_period_items(self.monthly_period_id)
        initial_item_count = len(initial_items)

        # Siapkan data stok harian staff
        daily_items_df = pd.DataFrame([
            {'no': 1, 'plu': '13002', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 520.0, 'unit_price': 3500.0, 'sales_amount': 1820000.0, 'qty_stock': 0.0, 'pkm': 48.0, 'pareto_class': 'A', 'cum_pct': 45.0, 'rank_no': 1},
            {'no': 2, 'plu': '7400001', 'name': 'ROTI TAWAR TITAN FRESH', 'qty_sold': 90.0, 'unit_price': 15000.0, 'sales_amount': 1350000.0, 'qty_stock': 1.0, 'pkm': 10.0, 'pareto_class': 'A', 'cum_pct': 75.0, 'rank_no': 2},
            {'no': 3, 'plu': '7400099', 'name': 'SUSU MURNI TITAN 500ML', 'qty_sold': 40.0, 'unit_price': 12000.0, 'sales_amount': 480000.0, 'qty_stock': 0.0, 'pkm': 8.0, 'pareto_class': 'B', 'cum_pct': 90.0, 'rank_no': 3},
            {'no': 4, 'plu': '07005', 'name': 'INDOMIE GORENG SPESIAL', 'qty_sold': 280.0, 'unit_price': 3100.0, 'sales_amount': 868000.0, 'qty_stock': 5.0, 'pkm': 50.0, 'pareto_class': 'B', 'cum_pct': 100.0, 'rank_no': 4},
        ])

        session_info = {
            'session_label': 'Stok Harian 06-10-2026',
            'source_filename': 'Stok_Jumat_06Okt.xlsx',
            'store_name': 'TITAN EKSEKUTIF MART',
            'session_date': '06-10-2026'
        }

        # Simpan sesi harian
        session_id = save_pb_session(session_info, daily_items_df)
        self.assertIsNotNone(session_id)
        self.assertGreater(session_id, 0)

        # Validasi Sterilitas Mutlak: Tabel periods dan items bulanan TIDAK BERUBAH sama sekali
        after_periods = get_all_periods()
        self.assertEqual(len(after_periods), initial_period_count, "Tabel periods bulanan tidak boleh bertambah!")
        after_items = get_period_items(self.monthly_period_id)
        self.assertEqual(len(after_items), initial_item_count, "Tabel items bulanan tidak boleh bertambah!")

        # Validasi bahwa data sesi harian tersimpan rapi di tabel terisolasi
        active_sess = get_active_pb_session()
        self.assertIsNotNone(active_sess)
        self.assertEqual(active_sess['id'], session_id)
        self.assertEqual(active_sess['source_filename'], 'Stok_Jumat_06Okt.xlsx')
        self.assertEqual(active_sess['total_items'], 4)

        session_items = get_pb_session_items(session_id)
        self.assertEqual(len(session_items), 4)
        self.assertIn('AQUA AIR MINERAL 600ML', session_items['name'].values)

    def test_02_pb_data_switch_session_and_fallback(self):
        """Memvalidasi pengambilan data PB dengan mode sesi harian terisolasi vs mode fallback bulanan."""
        # 1. Mode Sesi Harian Terisolasi
        res_session = self.api.get_pb_data(use_session=True)
        self.assertTrue(res_session.get("success"))
        self.assertTrue(res_session.get("is_daily_session"))
        self.assertIsNotNone(res_session.get("session_info"))
        self.assertEqual(res_session["session_info"]["source_filename"], 'Stok_Jumat_06Okt.xlsx')
        
        # Cek barang baru di sesi harian (SUSU MURNI TITAN 500ML)
        plu_list_session = [it['plu'] for it in res_session['items']]
        self.assertIn('7400099', plu_list_session)

        # 2. Mode Fallback Bulanan Resmi (use_session=False)
        res_fallback = self.api.get_pb_data(period_id=self.monthly_period_id, use_session=False)
        self.assertTrue(res_fallback.get("success"))
        self.assertFalse(res_fallback.get("is_daily_session"))
        self.assertIsNone(res_fallback.get("session_info"))
        self.assertEqual(res_fallback["period_label"], 'Agustus 2026')
        
        # Barang 7400099 tidak ada di laporan bulanan Agustus
        plu_list_fallback = [it['plu'] for it in res_fallback['items']]
        self.assertNotIn('7400099', plu_list_fallback)

    def test_03_channel_segregation_on_daily_session(self):
        """Memvalidasi pemisahan dua jalur pengadaan (DC Indogrosir vs Belanja Manual PLU 74) pada sesi harian."""
        # Tab 1: DC Indogrosir (Reguler DC)
        res_dc = self.api.get_pb_data(channel_tab='DC', use_session=True)
        self.assertTrue(res_dc.get("success"))
        for item in res_dc['items']:
            self.assertEqual(item['category_type'], 'REGULER_DC')
            self.assertFalse(item['plu'].startswith('74'), f"Item {item['plu']} tidak boleh berawalan 74 di DC Indogrosir")

        # Tab 2: Belanja Manual PLU 74
        res_74 = self.api.get_pb_data(channel_tab='PLU_74', use_session=True)
        self.assertTrue(res_74.get("success"))
        for item in res_74['items']:
            self.assertEqual(item['category_type'], 'PLU_74')
            self.assertTrue(item['plu'].startswith('74'), f"Item {item['plu']} wajib berawalan 74 di Belanja Manual")

    def test_04_trend_smart_search_autocomplete_and_filters(self):
        """Memvalidasi pencarian produk untuk modul Tren 12 Bulan dengan autocomplete cepat dan filter."""
        # 1. Pencarian teks nama barang
        res_aqua = self.api.search_trend_items(query='Aqua')
        self.assertTrue(res_aqua.get("success"))
        self.assertGreater(len(res_aqua['items']), 0)
        self.assertTrue(any('AQUA' in it['name'].upper() for it in res_aqua['items']))

        # 2. Pencarian kode PLU
        res_plu = self.api.search_trend_items(query='15001')
        self.assertTrue(res_plu.get("success"))
        self.assertEqual(len(res_plu['items']), 1)
        self.assertEqual(res_plu['items'][0]['plu'], '15001')

        # 3. Filter Kelas Pareto A
        res_class_a = self.api.search_trend_items(pareto_class='A')
        self.assertTrue(res_class_a.get("success"))
        self.assertGreater(len(res_class_a['items']), 0)
        for it in res_class_a['items']:
            self.assertEqual(it['pareto_class'], 'A')

        # 4. Filter Kategori Awalan 74 (Fresh Titan)
        res_cat_74 = self.api.search_trend_items(category='PLU_74')
        self.assertTrue(res_cat_74.get("success"))
        self.assertGreater(len(res_cat_74['items']), 0)
        for it in res_cat_74['items']:
            self.assertTrue(it['plu'].startswith('74'))
            self.assertEqual(it['category_type'], 'PLU_74')

        # 5. Filter Kategori Reguler Indogrosir
        res_reg = self.api.search_trend_items(category='REGULER')
        self.assertTrue(res_reg.get("success"))
        self.assertGreater(len(res_reg['items']), 0)
        for it in res_reg['items']:
            self.assertFalse(it['plu'].startswith('74'))
            self.assertEqual(it['category_type'], 'REGULER_DC')

        # 6. Kombinasi Kelas B dan Kategori Fresh Titan 74
        res_combo = self.api.search_trend_items(pareto_class='B', category='PLU_74')
        self.assertTrue(res_combo.get("success"))
        for it in res_combo['items']:
            self.assertEqual(it['pareto_class'], 'B')
            self.assertTrue(it['plu'].startswith('74'))

    def test_05_get_item_trend_canonical_metadata_and_recommendations(self):
        """Memvalidasi get_item_trend mengembalikan data lengkap, nama barang resmi, dan rekomendasi aksi."""
        res = self.api.get_item_trend('13002', year=2026)
        self.assertTrue(res.get("success"))
        self.assertEqual(res.get("plu"), '13002')
        self.assertEqual(res.get("item_name"), 'AQUA AIR MINERAL 600ML')
        self.assertIn("points", res)
        self.assertIn("recommendation", res)

        rec = res["recommendation"]
        self.assertIsNotNone(rec)
        self.assertIn("action", rec)
        self.assertIn("trend_type", rec)
        self.assertIn("headline", rec)
        self.assertGreater(len(rec["action"]), 0)

    def test_06_session_deactivation_and_cleanup(self):
        """Memvalidasi deaktivasi sesi harian dan penghapusan sesi PB."""
        active = get_active_pb_session()
        self.assertIsNotNone(active)
        sess_id = active['id']

        # Deaktivasi via bridge API
        clear_res = self.api.clear_pb_session()
        self.assertTrue(clear_res.get("success"))
        self.assertIsNone(get_active_pb_session(), "Setelah clear_pb_session, get_active_pb_session harus None")

        # Hapus sesi
        delete_pb_session(sess_id)
        # Pastikan item di pb_session_items juga terhapus
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) as cnt FROM pb_session_items WHERE session_id = ?", (sess_id,))
        count = cursor.fetchone()['cnt']
        conn.close()
        self.assertEqual(count, 0, "Item sesi harus bersih setelah delete_pb_session")

    def test_07_upload_pb_session_dialog_with_mock_window(self):
        """Memvalidasi Gate 2: upload_pb_session_dialog menolak TITAN_PARETO dan menerima LPP_QTY tanpa mencemari periods."""
        pareto_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        lpp_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'data', 'lpp okt.xls'))
        self.assertTrue(os.path.exists(pareto_path), f"File {pareto_path} harus ada")
        self.assertTrue(os.path.exists(lpp_path), f"File {lpp_path} harus ada")

        initial_periods = len(get_all_periods())

        mock_window = MagicMock()
        api_with_window = JsApi(window=mock_window)

        # 1. Gate 2 MUST reject TITAN_PARETO
        mock_window.create_file_dialog.return_value = [pareto_path]
        res_reject = api_with_window.upload_pb_session_dialog()
        self.assertFalse(res_reject.get("success"))
        err_msg = res_reject.get("error", "").lower()
        self.assertTrue("ditolak" in err_msg or "pareto" in err_msg, f"Expected Gate 2 rejection message, got: {res_reject}")

        # 2. Gate 2 MUST accept LPP_QTY without touching periods
        mock_window.create_file_dialog.return_value = [lpp_path]
        res = api_with_window.upload_pb_session_dialog()
        self.assertTrue(res.get("success"), f"Upload failed: {res}")
        self.assertIn("session_id", res)
        self.assertGreater(res.get("total_items"), 0)

        # Pastikan tabel bulanan TETAP STERIL
        after_periods = len(get_all_periods())
        self.assertEqual(after_periods, initial_periods, "Upload sesi harian TIDAK BOLEH menambah tabel periods bulanan!")

        # Pastikan sesi aktif baru terdaftar
        active = get_active_pb_session()
        self.assertIsNotNone(active)
        self.assertEqual(active['id'], res['session_id'])

if __name__ == '__main__':
    unittest.main()
