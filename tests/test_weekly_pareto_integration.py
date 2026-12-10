import os
import sys
import tempfile
import shutil
import datetime
import unittest
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.database import (
    init_db, set_db_path, get_connection, save_period_data, get_all_periods,
    calculate_calendar_week_no, find_matching_period_for_date,
    save_lpp_snapshot, get_lpp_snapshots,
    get_latest_lpp_snapshot, get_lpp_snapshot_items,
    get_lpp_snapshot_items_map
)
from src.pb_engine import (
    calculate_stock_health,
    evaluate_class_aware_stock_qualification,
)
from src.api import JsApi

class TestWeeklyParetoIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Isolate database completely in temporary directory so data/pareto_store.db is 100% untouched
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_weekly_pareto_test.db')
        set_db_path(cls.test_db_path)
        init_db()
        cls.api = JsApi()

        # Create 2 official periods for testing
        cls.period_aug_items = pd.DataFrame([
            {'no': 1, 'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 300.0, 'unit_price': 3500.0, 'sales_amount': 1050000.0, 'qty_stock': 4.0, 'pkm': 50.0, 'pareto_class': 'A', 'cum_pct': 40.0, 'rank_no': 1},
            {'no': 2, 'plu': '1002', 'name': 'ROKOK SAMPOERNA MILD 16', 'qty_sold': 60.0, 'unit_price': 32000.0, 'sales_amount': 1920000.0, 'qty_stock': 0.0, 'pkm': 30.0, 'pareto_class': 'A', 'cum_pct': 70.0, 'rank_no': 2},
            {'no': 3, 'plu': '2001', 'name': 'BIMOLI MINYAK GORENG 2L', 'qty_sold': 20.0, 'unit_price': 38000.0, 'sales_amount': 760000.0, 'qty_stock': 3.0, 'pkm': 15.0, 'pareto_class': 'B', 'cum_pct': 85.0, 'rank_no': 3},
            {'no': 4, 'plu': '2002', 'name': 'INDOMIE AYAM BAWANG', 'qty_sold': 100.0, 'unit_price': 3100.0, 'sales_amount': 310000.0, 'qty_stock': 25.0, 'pkm': 30.0, 'pareto_class': 'B', 'cum_pct': 92.0, 'rank_no': 4},
            {'no': 5, 'plu': '3001', 'name': 'KACANG ATOM JADUL 100G', 'qty_sold': 2.0, 'unit_price': 10000.0, 'sales_amount': 20000.0, 'qty_stock': 90.0, 'pkm': 10.0, 'pareto_class': 'C', 'cum_pct': 98.0, 'rank_no': 5},
            {'no': 6, 'plu': '3002', 'name': 'BATTERY DISCONTINUED', 'qty_sold': 0.0, 'unit_price': 15000.0, 'sales_amount': 0.0, 'qty_stock': 0.0, 'pkm': 0.0, 'pareto_class': 'C', 'cum_pct': 100.0, 'rank_no': 6},
        ])

        cls.period_aug_info = {
            'period_label': 'Agustus 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-08-2026',
            'period_end': '31-08-2026',
            'year': 2026,
            'month_no': 8
        }
        cls.period_aug_id = save_period_data(cls.period_aug_info, cls.period_aug_items)

        cls.period_sep_info = {
            'period_label': 'September 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-09-2026',
            'period_end': '30-09-2026',
            'year': 2026,
            'month_no': 9
        }
        cls.period_sep_id = save_period_data(cls.period_sep_info, cls.period_aug_items)

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # 1. Calendar Week Calculation Logic
    # --------------------------------------------------------------------------
    def test_01_calendar_week_calculation_edges(self):
        """Validasi nomor minggu kalender 1-5 berdasarkan hari dalam bulan."""
        # Edge days boundaries
        self.assertEqual(calculate_calendar_week_no(1), 1)
        self.assertEqual(calculate_calendar_week_no(7), 1)
        self.assertEqual(calculate_calendar_week_no(8), 2)
        self.assertEqual(calculate_calendar_week_no(14), 2)
        self.assertEqual(calculate_calendar_week_no(15), 3)
        self.assertEqual(calculate_calendar_week_no(21), 3)
        self.assertEqual(calculate_calendar_week_no(22), 4)
        self.assertEqual(calculate_calendar_week_no(28), 4)
        self.assertEqual(calculate_calendar_week_no(29), 5)
        self.assertEqual(calculate_calendar_week_no(31), 5)

        # datetime.date objects
        self.assertEqual(calculate_calendar_week_no(datetime.date(2026, 10, 5)), 1)
        self.assertEqual(calculate_calendar_week_no(datetime.date(2026, 10, 10)), 2)
        self.assertEqual(calculate_calendar_week_no(datetime.date(2026, 10, 18)), 3)
        self.assertEqual(calculate_calendar_week_no(datetime.date(2026, 10, 25)), 4)
        self.assertEqual(calculate_calendar_week_no(datetime.date(2026, 10, 30)), 5)

        # Date strings formats (YYYY-MM-DD and DD-MM-YYYY)
        self.assertEqual(calculate_calendar_week_no("2026-10-02"), 1)
        self.assertEqual(calculate_calendar_week_no("2026-10-12"), 2)
        self.assertEqual(calculate_calendar_week_no("2026-10-19"), 3)
        self.assertEqual(calculate_calendar_week_no("2026-10-26"), 4)
        self.assertEqual(calculate_calendar_week_no("2026-10-31"), 5)

        self.assertEqual(calculate_calendar_week_no("02-10-2026"), 1)
        self.assertEqual(calculate_calendar_week_no("12-10-2026"), 2)
        self.assertEqual(calculate_calendar_week_no("19-10-2026"), 3)
        self.assertEqual(calculate_calendar_week_no("26-10-2026"), 4)
        self.assertEqual(calculate_calendar_week_no("31-10-2026"), 5)

        # Default today
        today_expected = calculate_calendar_week_no(datetime.date.today().day)
        self.assertEqual(calculate_calendar_week_no(), today_expected)

    # --------------------------------------------------------------------------
    # 2. find_matching_period_for_date
    # --------------------------------------------------------------------------
    def test_02_find_matching_period_and_fallback(self):
        """Memastikan pencarian periode cocok dengan tahun/bulan, atau fallback ke periode terbaru."""
        # Exact match August 2026
        match_aug = find_matching_period_for_date(datetime.date(2026, 8, 15))
        self.assertIsNotNone(match_aug)
        self.assertEqual(match_aug['id'], self.period_aug_id)
        self.assertEqual(match_aug['month_no'], 8)

        # Exact match September 2026 via string
        match_sep = find_matching_period_for_date("2026-09-20")
        self.assertIsNotNone(match_sep)
        self.assertEqual(match_sep['id'], self.period_sep_id)
        self.assertEqual(match_sep['month_no'], 9)

        # Unmatched date (October 2026) -> fallback to latest (September 2026)
        match_fallback = find_matching_period_for_date(datetime.date(2026, 10, 9))
        self.assertIsNotNone(match_fallback)
        self.assertEqual(match_fallback['id'], self.period_sep_id)

    # --------------------------------------------------------------------------
    # 3. LPP Snapshot Persistence, Retrieval, Anti-Duplication & Mapping (v3)
    # --------------------------------------------------------------------------
    def test_03_snapshot_persistence_lifecycle(self):
        """Test siklus hidup lpp_snapshots v3: save, upsert anti-duplikasi per report_date, retrieval, mapping, sterilitas arsip."""
        lpp_items_1 = [
            {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'divisi_code': '104', 'divisi_name': 'BEVERAGE', 'qty_sales': 300.0, 'qty_akhir': 4.0, 'rp_akhir': 14000.0},
            {'plu': '1002', 'name': 'ROKOK SAMPOERNA MILD 16', 'divisi_code': '102', 'divisi_name': 'ROKOK', 'qty_sales': 60.0, 'qty_akhir': 0.0, 'rp_akhir': 0.0},
            {'plu': '2001', 'name': 'BIMOLI MINYAK GORENG 2L', 'divisi_code': '105', 'divisi_name': 'SEMBAKO', 'qty_sales': 20.0, 'qty_akhir': 3.0, 'rp_akhir': 114000.0},
            {'plu': '2002', 'name': 'INDOMIE AYAM BAWANG', 'divisi_code': '105', 'divisi_name': 'SEMBAKO', 'qty_sales': 100.0, 'qty_akhir': 25.0, 'rp_akhir': 77500.0},
            {'plu': '3001', 'name': 'KACANG ATOM JADUL 100G', 'divisi_code': '103', 'divisi_name': 'SNACK', 'qty_sales': 0.0, 'qty_akhir': 90.0, 'rp_akhir': 900000.0},
            {'plu': '3002', 'name': 'BATTERY DISCONTINUED', 'divisi_code': '107', 'divisi_name': 'GENERAL', 'qty_sales': 0.0, 'qty_akhir': 0.0, 'rp_akhir': 0.0},
        ]

        initial_periods_cnt = len(get_all_periods())
        snap_id_1 = save_lpp_snapshot(
            {'report_date': '2026-08-07', 'store_name': 'TITAN EKSEKUTIF MART', 'source_filename': 'LPP_W1.xls'},
            lpp_items_1,
        )
        self.assertIsInstance(snap_id_1, int)

        snap_id_2 = save_lpp_snapshot(
            {'report_date': '2026-08-14', 'store_name': 'TITAN EKSEKUTIF MART', 'source_filename': 'LPP_W2.xls'},
            lpp_items_1,
        )
        self.assertIsInstance(snap_id_2, int)

        # Re-save 2026-08-07 -> anti-duplication must upsert cleanly without creating a 3rd snapshot
        save_lpp_snapshot(
            {'report_date': '2026-08-07', 'store_name': 'TITAN EKSEKUTIF MART', 'source_filename': 'LPP_W1_REV2.xls'},
            lpp_items_1,
        )

        snapshots = get_lpp_snapshots()
        self.assertEqual(len(snapshots), 2)

        latest = get_latest_lpp_snapshot()
        self.assertIsNotNone(latest)
        self.assertEqual(latest['report_date'], '2026-08-14')

        items_df = get_lpp_snapshot_items(snap_id_2, as_dataframe=True)
        self.assertEqual(len(items_df), 6)

        items_map = get_lpp_snapshot_items_map(snap_id_2)
        self.assertIn('1001', items_map)
        self.assertEqual(items_map['1001']['plu'], '1001')

        self.assertEqual(len(get_all_periods()), initial_periods_cnt)

    # --------------------------------------------------------------------------
    # 4. Class-Aware Stock Qualification Matrix
    # --------------------------------------------------------------------------
    def test_04_class_aware_matrix_class_a(self):
        """Memverifikasi evaluasi kualifikasi stok spesifik Kelas A (OOS, Kritis, Optimal, Overload)."""
        # A1: Stock 0 -> OOS Darurat (Lost Sales Alert)
        row_oos = {'plu': '101', 'name': 'AQUA 600ML', 'pareto_class': 'A', 'qty_stock': 0, 'qty_sold': 300, 'unit_price': 3500, 'pkm': 50}
        res_oos = evaluate_class_aware_stock_qualification(row_oos)
        self.assertEqual(res_oos['qualification_status'], 'OOS')
        self.assertIn('OOS Darurat', res_oos['status_label'])
        self.assertGreater(res_oos['lost_sales_amount'], 0.0)
        self.assertEqual(res_oos['notes'], 'LOST SALES ALERT')

        # A2: Stock <= Safety Stock -> CRITICAL
        # sold = 300 -> dsv = 10 -> v3.5.1 SUPER_FAST safety_stock = ceil(10 * 5.0) = 50. Stock = 10 <= 50.
        row_crit = {'plu': '102', 'name': 'ROKOK SAMPOERNA', 'pareto_class': 'A', 'qty_stock': 10, 'qty_sold': 300, 'unit_price': 32000, 'pkm': 60}
        res_crit = evaluate_class_aware_stock_qualification(row_crit)
        self.assertEqual(res_crit['qualification_status'], 'CRITICAL')
        self.assertIn('Kritis < Safety', res_crit['status_label'])
        self.assertGreater(res_crit['lost_sales_amount'], 0.0)
        self.assertEqual(res_crit['notes'], 'LOST SALES ALERT')

        # A3: Stock > Safety Stock (50) & <= Max Stock -> OPTIMAL (Ready Vital)
        row_opt = {'plu': '103', 'name': 'MINYAK GORENG 2L', 'pareto_class': 'A', 'qty_stock': 60, 'qty_sold': 300, 'unit_price': 35000, 'pkm': 80}
        res_opt = evaluate_class_aware_stock_qualification(row_opt)
        self.assertEqual(res_opt['qualification_status'], 'OPTIMAL')
        self.assertIn('Ready Vital', res_opt['status_label'])
        self.assertEqual(res_opt['lost_sales_amount'], 0.0)

        # A4: Overload (DOH tinggi melebihi kapasitas) -> OVERLOAD
        row_ovl = {'plu': '104', 'name': 'GULA PASIR 1KG', 'pareto_class': 'A', 'qty_stock': 500, 'qty_sold': 30, 'unit_price': 16000, 'pkm': 20, 'doh_days': 500.0}
        res_ovl = evaluate_class_aware_stock_qualification(row_ovl)
        self.assertEqual(res_ovl['qualification_status'], 'OVERLOAD')
        self.assertIn('Kapasitas Berlebih', res_ovl['status_label'])

    def test_05_class_aware_matrix_class_b_and_c(self):
        """Memverifikasi evaluasi kualifikasi stok Kelas B (Reorder) dan Kelas C (Stop Order / Ignore)."""
        # B1: Stock <= Min Stock -> REORDER
        row_b_reorder = {'plu': '201', 'name': 'KECAP MANIS 600ML', 'pareto_class': 'B', 'qty_stock': 2, 'qty_sold': 15, 'unit_price': 22000, 'pkm': 10}
        res_b = evaluate_class_aware_stock_qualification(row_b_reorder)
        self.assertEqual(res_b['qualification_status'], 'REORDER')
        self.assertIn('Reorder', res_b['status_label'])
        self.assertEqual(res_b['notes'], 'RESTOCK JUMAT')

        # B2: Stock > Min Stock -> OPTIMAL
        row_b_opt = {'plu': '202', 'name': 'SUSU KENTAL MANIS', 'pareto_class': 'B', 'qty_stock': 12, 'qty_sold': 15, 'unit_price': 12000, 'pkm': 15}
        res_b_opt = evaluate_class_aware_stock_qualification(row_b_opt)
        self.assertEqual(res_b_opt['qualification_status'], 'OPTIMAL')
        self.assertIn('Sehat', res_b_opt['status_label'])

        # C1: Overload Modal Tertahan -> OVERLOAD (STOP ORDER)
        row_c_ovl = {'plu': '301', 'name': 'PEMBERSIH LANTAI JADUL', 'pareto_class': 'C', 'qty_stock': 80, 'qty_sold': 2, 'unit_price': 15000, 'pkm': 5, 'doh_days': 1200.0}
        res_c_ovl = evaluate_class_aware_stock_qualification(row_c_ovl)
        self.assertEqual(res_c_ovl['qualification_status'], 'OVERLOAD')
        self.assertIn('Overload Kas Mandek', res_c_ovl['status_label'])
        self.assertEqual(res_c_ovl['notes'], 'STOP ORDER')

        # C2: Stok 0 dan Sold 0 -> IGNORE (Slow moving alami)
        row_c_ignore = {'plu': '302', 'name': 'BATERAI RARE', 'pareto_class': 'C', 'qty_stock': 0, 'qty_sold': 0, 'unit_price': 25000, 'pkm': 0}
        res_c_ign = evaluate_class_aware_stock_qualification(row_c_ignore)
        self.assertEqual(res_c_ign['qualification_status'], 'IGNORE')
        self.assertIn('Slow Moving Alami', res_c_ign['status_label'])

        # C3: Stok 0 tapi ada penjualan -> REORDER selektif
        row_c_reorder = {'plu': '303', 'name': 'PENGHAPUS PENSIL', 'pareto_class': 'C', 'qty_stock': 0, 'qty_sold': 4, 'unit_price': 3000, 'pkm': 5}
        res_c_reorder = evaluate_class_aware_stock_qualification(row_c_reorder)
        self.assertEqual(res_c_reorder['qualification_status'], 'REORDER')
        self.assertIn('Restock Selektif', res_c_reorder['status_label'])
        self.assertEqual(res_c_reorder['notes'], 'RESTOCK JUMAT')

    # --------------------------------------------------------------------------
    # 5. Inventory Health Detection on LPP Snapshot (v3)
    # --------------------------------------------------------------------------
    def test_06_inventory_health_detection_on_lpp_snapshot(self):
        """Validasi deteksi OOS, Stok Minus, dan Dead Stock melalui get_inventory_health."""
        snap_id = save_lpp_snapshot(
            {'report_date': '2026-10-09', 'store_name': 'TITAN EKSEKUTIF MART', 'source_filename': 'LPP_HEALTH.xls'},
            [
                {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'divisi_code': '104', 'divisi_name': 'BEVERAGE', 'qty_sales': 25.0, 'qty_akhir': 0.0, 'rp_akhir': 0.0},
                {'plu': '1002', 'name': 'ROKOK SAMPOERNA MILD 16', 'divisi_code': '102', 'divisi_name': 'ROKOK', 'qty_sales': 10.0, 'qty_akhir': -2.0, 'rp_akhir': -64000.0},
                {'plu': '3001', 'name': 'KACANG ATOM JADUL 100G', 'divisi_code': '103', 'divisi_name': 'SNACK', 'qty_sales': 0.0, 'qty_akhir': 90.0, 'rp_akhir': 900000.0},
            ],
        )
        res = self.api.get_inventory_health(snapshot_id=snap_id)
        self.assertTrue(res.get('success'))
        kpi = res.get('kpi', {})
        self.assertGreaterEqual(kpi.get('oos_count', 0), 1)
        self.assertGreaterEqual(kpi.get('neg_stock_count', 0), 1)
        self.assertGreaterEqual(kpi.get('dead_stock_count', 0), 1)

    # --------------------------------------------------------------------------
    # 6. JsApi Endpoints Integration
    # --------------------------------------------------------------------------
    def test_07_jsapi_get_period_data_with_and_without_snapshot(self):
        """Memverifikasi JsApi.get_period_data mengembalikan payload R4 ramping dan lpp_snapshots tersimpan terpisah."""
        # 1. Verifikasi payload get_period_data ramping (tanpa stock_portfolio / prefixes / qualification_status)
        res_no_snap = self.api.get_period_data(self.period_sep_id)
        self.assertTrue(res_no_snap.get('success'))
        self.assertNotIn('stock_portfolio', res_no_snap)
        self.assertNotIn('prefixes', res_no_snap)
        self.assertIn('kpi', res_no_snap)
        self.assertIn('summary', res_no_snap)
        self.assertEqual(res_no_snap['kpi']['total_sku'], res_no_snap['summary']['total_sku'])

        items_no_snap = res_no_snap.get('items', [])
        self.assertGreater(len(items_no_snap), 0)
        first_item = items_no_snap[0]
        for key in (
            'rank_no', 'plu', 'name', 'pareto_class', 'qty_sold',
            'unit_price', 'sales_amount', 'cum_pct', 'qty_stock', 'pkm',
            'category_code', 'category_label', 'category_icon', 'is_custom_category'
        ):
            self.assertIn(key, first_item)
        self.assertNotIn('qualification_status', first_item)
        self.assertNotIn('target_min_max', first_item)

        # 2. Simpan snapshot LPP v3 terpisah
        save_lpp_snapshot(
            {'report_date': '2026-08-21', 'store_name': 'TITAN EKSEKUTIF MART', 'source_filename': 'Laporan_Stok_W3.xls'},
            [
                {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'divisi_code': '104', 'divisi_name': 'BEVERAGE', 'qty_sales': 100.0, 'qty_akhir': 4.0, 'rp_akhir': 14000.0},
            ],
        )

        latest_snap = get_latest_lpp_snapshot()
        self.assertIsNotNone(latest_snap)

        res_with_snap = self.api.get_period_data(self.period_aug_id)
        self.assertTrue(res_with_snap.get('success'))
        self.assertNotIn('stock_portfolio', res_with_snap)
        self.assertGreater(len(res_with_snap.get('items', [])), 0)

    def test_08_legacy_radar_whatsapp_removed_and_lpp_health_contracts_active(self):
        """Memverifikasi endpoint legacy radar/whatsapp telah dihapus dan kontrak v3 LPP/Health aktif."""
        self.assertFalse(hasattr(self.api, 'get_friday_radar_alert'))
        self.assertFalse(hasattr(self.api, 'get_whatsapp_alert_text'))
        self.assertFalse(hasattr(JsApi, 'get_friday_radar_alert'))
        self.assertFalse(hasattr(JsApi, 'get_whatsapp_alert_text'))

        snaps_res = self.api.get_lpp_snapshots()
        self.assertTrue(snaps_res.get('success'))
        self.assertGreater(len(snaps_res.get('snapshots', [])), 0)

        health_res = self.api.get_inventory_health()
        self.assertTrue(health_res.get('success'))
        self.assertIn('kpi', health_res)
        self.assertIn('items', health_res)

if __name__ == '__main__':
    unittest.main()

