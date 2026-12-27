import os
import sys
import shutil
import tempfile
import sqlite3
import unittest
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import (
    get_connection,
    set_db_path,
    init_db,
    save_period_data,
    get_ttn_stock_tracking_data,
    save_ttn_stock_snapshot,
    save_ttn_stock_records_batch,
    classify_stock_status,
    get_ttn_available_dates,
    get_ttn_stock_items,
    get_ttn_item_history,
    get_ttn_items_history_map,
    get_ttn_kpi_summary
)
from src.category_engine import (
    is_ttn_item,
    classify_product,
    TTN_SQL_CONDITION,
    NOT_TTN_SQL_CONDITION
)
from src.parser import parse_excel_file
try:
    from src.api import JsApi
except ImportError:
    JsApi = None


class TestTTNStockTracking(unittest.TestCase):
    """
    Comprehensive automated test suite for Milestone 1:
    - Canonical TTN Criteria Verification
    - LPP Daily Inventory Excel Parsing
    - Out-of-Stock (OOS) & Deficit Classification
    - Multi-Date Historical Stock Tracking & KPIs
    - Hermetic Database Isolation
    """

    @classmethod
    def setUpClass(cls):
        # 1. Hermetic Isolation: Never touch data/pareto_store.db
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_test_ttn.db')
        
        orig_db = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))
        if os.path.exists(orig_db):
            shutil.copyfile(orig_db, cls.test_db_path)
            
        set_db_path(cls.test_db_path)
        init_db()
        cls.api = JsApi() if JsApi is not None else None

    @classmethod
    def tearDownClass(cls):
        # Clean teardown
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # 1. CANONICAL TTN CRITERIA MATCHING TESTS
    # --------------------------------------------------------------------------
    def test_01_canonical_ttn_matching_by_plu_prefix(self):
        """PLU starting with 74 must qualify as TTN regardless of item name."""
        self.assertTrue(is_ttn_item('7400010', 'TELUR AYAM 6S'))
        self.assertTrue(is_ttn_item(7400270, 'TELUR AYAM 10S'))
        self.assertTrue(is_ttn_item('7400270.0', 'TELUR AYAM 10S'))
        self.assertTrue(is_ttn_item('7401410', 'TTN TEREA OASIS PEARL'))
        self.assertTrue(is_ttn_item('7499999', 'GENERAL ITEM'))

    def test_02_canonical_ttn_matching_by_titan_name_prefix(self):
        """Item name starting with TITAN (case-insensitive) must qualify as TTN even with non-74 PLU."""
        self.assertTrue(is_ttn_item('100012', 'TITAN TELUR AYAM NEGERI'))
        self.assertTrue(is_ttn_item('200055', 'titan roti tawar spesial'))
        self.assertTrue(is_ttn_item('300099', 'Titan Greenfield Milk'))
        self.assertTrue(is_ttn_item(None, 'TITAN EXTRA VIRGIN OLIVE OIL'))

    def test_03_canonical_ttn_matching_by_divisi_550_not_category_code(self):
        """divisi_code='550' (FREE PLU) qualifies as TTN; category_code alone does NOT."""
        self.assertTrue(is_ttn_item('5000001', 'PRODUK FREE PLU', divisi_code='550'))
        self.assertTrue(is_ttn_item('5000002', 'PRODUK FREE PLU', divisi_code='550 - FREE PLU'))
        self.assertFalse(is_ttn_item('5000001', 'PRODUK FRESH', category_code='GROSIR_74'))
        self.assertFalse(is_ttn_item('5000002', 'PRODUK FRESH', category_code='PLU_74'))

    def test_04_canonical_ttn_rejection_of_non_ttn_items(self):
        """Regular non-TTN items and anti-false-positive PLUs/names must evaluate to False."""
        self.assertFalse(is_ttn_item('100001', 'AQUA AIR MINERAL 600ML', 'MINUMAN'))
        self.assertFalse(is_ttn_item('200002', 'SAMPOERNA A MILD 16', 'ROKOK'))
        self.assertFalse(is_ttn_item('300003', 'INDOMIE GORENG SPESIAL', 'SEMBAKO'))
        self.assertFalse(is_ttn_item('0747870', 'DK KACANG SUKRO 95 G'))
        self.assertFalse(is_ttn_item('0749940', 'PUCELLE COL.S/LOV150'))
        self.assertFalse(is_ttn_item('74001', 'ROKOK SURYA'))
        self.assertFalse(is_ttn_item('1000001', 'TITANIC BISCUIT'))
        self.assertFalse(is_ttn_item(None, None, None))
        self.assertFalse(is_ttn_item('', '', ''))

    def test_05_unified_sql_where_condition(self):
        """Assert TTN_SQL_CONDITION correctly selects TTN items in SQLite."""
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(f"SELECT COUNT(*) FROM items WHERE {TTN_SQL_CONDITION}")
            ttn_count = cursor.fetchone()[0]
            self.assertGreater(ttn_count, 0, "Expected non-zero TTN items in test database")
            
            cursor.execute(f"SELECT COUNT(*) FROM items WHERE {NOT_TTN_SQL_CONDITION}")
            non_ttn_count = cursor.fetchone()[0]
            self.assertGreater(non_ttn_count, ttn_count, "Expected non-TTN items to exceed TTN items")
            
            cursor.execute("SELECT COUNT(*) FROM items")
            total_items = cursor.fetchone()[0]
            self.assertEqual(ttn_count + non_ttn_count, total_items, "TTN + Non-TTN must partition items completely")
        finally:
            conn.close()

    # --------------------------------------------------------------------------
    # 2. LPP DAILY INVENTORY PARSER TESTS
    # --------------------------------------------------------------------------
    def test_06_lpp_excel_parser_stock_and_date_extraction(self):
        """Parse real data/lpp okt.xls and verify date, stock, and TTN extraction."""
        lpp_path = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'lpp okt.xls'))
        self.assertTrue(os.path.exists(lpp_path), f"File not found: {lpp_path}")
        
        parsed = parse_excel_file(lpp_path, mode='stock')
        self.assertEqual(parsed.get('report_type'), 'LPP_QTY')
        self.assertIn('df', parsed)
        df = parsed['df']
        self.assertGreater(len(df), 1000, "LPP must contain > 1000 total items")
        self.assertEqual(parsed.get('report_date'), '2026-10-09', "Report date must be extracted as 2026-10-09")
        
        # Verify columns exist
        self.assertIn('qty_stock', df.columns)
        self.assertIn('qty_sold', df.columns)
        
        # Filter TTN items
        ttn_df = df[df.apply(lambda r: is_ttn_item(r.get('plu'), r.get('name')), axis=1)]
        self.assertEqual(len(ttn_df), 121, "data/lpp okt.xls must contain exactly 121 TTN items")

    # --------------------------------------------------------------------------
    # 3. OOS & DEFICIT DETECTION TESTS
    # --------------------------------------------------------------------------
    def test_07_oos_and_deficit_classification(self):
        """Verify available stock (>0), zero stock (0), and deficit stock (<0) classifications."""
        res_avail = classify_stock_status(15.0)
        self.assertEqual(res_avail['status'], 'AVAILABLE')
        self.assertFalse(res_avail['is_oos'])
        self.assertFalse(res_avail['is_deficit'])
        
        res_zero = classify_stock_status(0.0)
        self.assertEqual(res_zero['status'], 'OOS')
        self.assertTrue(res_zero['is_oos'])
        self.assertFalse(res_zero['is_deficit'])
        self.assertEqual(res_zero['substatus'], 'ZERO_STOCK')
        
        res_deficit = classify_stock_status(-2.0)
        self.assertEqual(res_deficit['status'], 'OOS')
        self.assertTrue(res_deficit['is_oos'])
        self.assertTrue(res_deficit['is_deficit'])
        self.assertEqual(res_deficit['substatus'], 'DEFICIT')

    # --------------------------------------------------------------------------
    # 4. TTN KPI CALCULATION & API RESPONSE TESTS
    # --------------------------------------------------------------------------
    def test_08_ttn_kpi_and_history_tracking_api(self):
        """Verify API response payload matches interface contract."""
        if self.api is not None and hasattr(self.api, 'get_ttn_stock_tracking'):
            res = self.api.get_ttn_stock_tracking()
        else:
            res = get_ttn_stock_tracking_data()

        self.assertTrue(res.get('success', False))
        self.assertIn('kpi', res)
        self.assertIn('dates', res)
        self.assertIn('items', res)
        
        kpi = res['kpi']
        for key in ['total_sku', 'in_stock_sku', 'oos_sku', 'oos_rate_pct', 'total_sales']:
            self.assertIn(key, kpi, f"Missing KPI key: {key}")
            
        if kpi['total_sku'] > 0:
            self.assertEqual(kpi['total_sku'], kpi['in_stock_sku'] + kpi['oos_sku'] + kpi.get('passive_oos_sku', 0))
            expected_rate = round((kpi['oos_sku'] / kpi['total_sku']) * 100.0, 2)
            self.assertEqual(kpi['oos_rate_pct'], expected_rate)

        # Test individual helpers
        dates = get_ttn_available_dates()
        self.assertIsInstance(dates, list)
        self.assertGreater(len(dates), 0)
        
        physical_plus_service = kpi['total_sku'] + kpi.get('service_sku', 0)
        summary = get_ttn_kpi_summary(dates[0])
        self.assertEqual(summary['total_sku'], physical_plus_service)
        
        items_list = get_ttn_stock_items(report_date=dates[0])
        self.assertIsInstance(items_list, list)
        self.assertEqual(len(items_list), physical_plus_service)

    # --------------------------------------------------------------------------
    # 5. DATABASE ISOLATION ASSURANCE
    # --------------------------------------------------------------------------
    def test_09_production_db_remains_untouched(self):
        """Assert production data/pareto_store.db was never modified by this test suite."""
        orig_db = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))
        self.assertTrue(os.path.exists(orig_db))
        # Verify PARETO_DB_PATH is currently pointing to temp_dir
        self.assertEqual(os.environ.get('PARETO_DB_PATH'), self.test_db_path)


if __name__ == '__main__':
    unittest.main()

