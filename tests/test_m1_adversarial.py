"""
Adversarial Stress Test Suite for Milestone 1:
- Complex edge-case PLUs (integers, strings, floats with .0, short PLUs, whitespace, None)
- Name variations (TITAN FRESH, titan bread, Titan-Express, NON-TITAN, TTN, TITA, etc.)
- Python is_ttn_item() vs SQLite TTN_SQL_CONDITION / NOT_TTN_SQL_CONDITION equivalence
- Stock classification boundary conditions (0.0, -0.0001, -1.0, -3.5, 0.00001, 1e-9, nulls, nan)
- KPI summary calculations under edge conditions (zero TTN, all OOS, all available, deficits)
- Strict verification that data/pareto_store.db is NEVER mutated
"""

import os
import sys
import math
import shutil
import hashlib
import tempfile
import sqlite3
import unittest
import itertools

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import (
    get_connection,
    set_db_path,
    get_db_path,
    init_db,
    classify_stock_status,
    save_ttn_stock_record,
    save_ttn_stock_records_batch,
    get_ttn_available_dates,
    get_ttn_stock_items,
    get_ttn_item_history,
    get_ttn_items_history_map,
    get_ttn_kpi_summary,
    get_ttn_stock_tracking_data,
    _normalize_iso_date
)
from src.category_engine import (
    is_ttn_item,
    classify_product,
    TTN_SQL_CONDITION,
    NOT_TTN_SQL_CONDITION
)


def get_file_sha256(filepath):
    """Calculates SHA-256 hash of a file if it exists."""
    if not os.path.exists(filepath):
        return None
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class TestM1AdversarialStress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        cls.prod_db_path = os.path.join(cls.repo_root, 'data', 'pareto_store.db')
        cls.prod_db_hash_before = get_file_sha256(cls.prod_db_path)
        cls.prod_db_size_before = os.path.getsize(cls.prod_db_path) if os.path.exists(cls.prod_db_path) else 0

        # Create isolated temp DB for all database operations
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'adversarial_test.db')
        set_db_path(cls.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        # Reset DB path
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

        # Verify production DB baseline did not change
        hash_after = get_file_sha256(cls.prod_db_path)
        size_after = os.path.getsize(cls.prod_db_path) if os.path.exists(cls.prod_db_path) else 0
        assert hash_after == cls.prod_db_hash_before, (
            f"MUTATION DETECTED! Production DB SHA changed: {cls.prod_db_hash_before} -> {hash_after}"
        )
        assert size_after == cls.prod_db_size_before, (
            f"MUTATION DETECTED! Production DB Size changed: {cls.prod_db_size_before} -> {size_after}"
        )

    # ==========================================================================
    # 1. ADVERSARIAL PLU EDGE CASES
    # ==========================================================================
    def test_adv_01_plu_variations(self):
        """Test complex PLU types and formats with strict v3 ^74\\d{5}$ rule."""
        # Valid 7-digit TTN PLUs
        self.assertTrue(is_ttn_item('7400010'))
        self.assertTrue(is_ttn_item(7400010))
        self.assertTrue(is_ttn_item('7400010.0'))
        self.assertTrue(is_ttn_item(7400010.0))
        self.assertTrue(is_ttn_item(' 7400010 '))
        self.assertTrue(is_ttn_item("7400010'"))

        # Non-TTN PLUs (short/non-7-digit & anti-false-positive leading zero 074xxxx)
        self.assertFalse(is_ttn_item('74'))
        self.assertFalse(is_ttn_item(74))
        self.assertFalse(is_ttn_item('  74  '))
        self.assertFalse(is_ttn_item('74-ABC'))
        self.assertFalse(is_ttn_item('74_SPECIAL'))
        self.assertFalse(is_ttn_item('740001'))
        self.assertFalse(is_ttn_item('74001'))
        self.assertFalse(is_ttn_item('0747870'))
        self.assertFalse(is_ttn_item('0749940'))
        self.assertFalse(is_ttn_item('07400010'))  # leading zero
        self.assertFalse(is_ttn_item('4700010'))   # inverted prefix
        self.assertFalse(is_ttn_item('100074'))    # 74 at end
        self.assertFalse(is_ttn_item('7'))         # single digit 7
        self.assertFalse(is_ttn_item(7))
        self.assertFalse(is_ttn_item(''))
        self.assertFalse(is_ttn_item('   '))
        self.assertFalse(is_ttn_item(None))

    # ==========================================================================
    # 2. ADVERSARIAL PRODUCT NAME VARIATIONS
    # ==========================================================================
    def test_adv_02_name_variations(self):
        """Test case sensitivity, word-boundary TITAN/TTN prefix matches, and anti-false-positives."""
        # Positive TTN names (^(?:TITAN|TTN)\b)
        self.assertTrue(is_ttn_item(None, 'TITAN FRESH'))
        self.assertTrue(is_ttn_item(None, 'titan bread'))
        self.assertTrue(is_ttn_item(None, 'Titan-Express'))
        self.assertTrue(is_ttn_item(None, 'tItAn MiLk'))
        self.assertTrue(is_ttn_item(None, ' TITAN PADDED '))
        self.assertTrue(is_ttn_item(None, 'TITAN'))    # exact match
        self.assertTrue(is_ttn_item(None, 'TTN'))
        self.assertTrue(is_ttn_item(None, 'TTN FRESH'))

        # Negative TTN names (word boundary excludes TITANIC)
        self.assertFalse(is_ttn_item(None, 'TITANIC'))
        self.assertFalse(is_ttn_item(None, 'NON-TITAN'))
        self.assertFalse(is_ttn_item(None, 'TITA'))
        self.assertFalse(is_ttn_item(None, 'MINYAK TITAN'))  # TITAN in middle
        self.assertFalse(is_ttn_item(None, 'AQUA AIR MINERAL'))
        self.assertFalse(is_ttn_item(None, ''))
        self.assertFalse(is_ttn_item(None, '   '))
        self.assertFalse(is_ttn_item(None, None))

    # ==========================================================================
    # 3. PYTHON is_ttn_item() VS SQL TTN_SQL_CONDITION EQUIVALENCE
    # ==========================================================================
    def test_adv_03_python_vs_sql_matrix_equivalence(self):
        """
        Adversarially test full combinatorial space across PLUs, names, and category codes
        to verify whether Python is_ttn_item() and SQL TTN_SQL_CONDITION yield identical results.
        Also tests NOT_TTN_SQL_CONDITION for complete partitioning.
        """
        plus = [
            '7400001', '7400002.0', 7400003, ' 7400004 ', '74', '740001',
            '0747870', '0749940', '1000001', '4700001', '', None
        ]
        names = [
            'TITAN FRESH', 'titan bread', 'Titan-Express', 'TITANIC',
            'NON-TITAN', 'TTN', 'TITA', 'ROTI TITAN', 'AQUA', '', None
        ]
        categories = [
            'GROSIR_74', 'PLU_74', 'grosir_74', 'SEMBAKO', 'GENERAL', '', None
        ]

        conn = sqlite3.connect(':memory:')
        cursor = conn.cursor()
        cursor.execute("""
        CREATE TABLE test_matrix (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plu TEXT,
            name TEXT,
            category_code TEXT
        )
        """)

        # Insert combinatorial test rows
        rows_data = []
        for p, n, c in itertools.product(plus, names, categories):
            p_val = str(p) if p is not None else None
            n_val = str(n) if n is not None else None
            c_val = str(c) if c is not None else None
            rows_data.append((p_val, n_val, c_val))

        cursor.executemany("INSERT INTO test_matrix (plu, name, category_code) VALUES (?, ?, ?)", rows_data)
        conn.commit()

        # Query all rows
        cursor.execute("SELECT id, plu, name, category_code FROM test_matrix")
        all_rows = cursor.fetchall()
        total_rows = len(all_rows)
        self.assertEqual(total_rows, len(plus) * len(names) * len(categories))

        discrepancies = []
        partition_failures = []

        for row_id, p_db, n_db, c_db in all_rows:
            py_res = is_ttn_item(p_db, n_db, c_db)

            # Test SQL TTN condition on this specific row
            cursor.execute(f"SELECT COUNT(*) FROM test_matrix WHERE id = ? AND {TTN_SQL_CONDITION}", (row_id,))
            sql_ttn = cursor.fetchone()[0] == 1

            # Test SQL NOT_TTN condition on this specific row
            cursor.execute(f"SELECT COUNT(*) FROM test_matrix WHERE id = ? AND {NOT_TTN_SQL_CONDITION}", (row_id,))
            sql_not_ttn = cursor.fetchone()[0] == 1

            if py_res != sql_ttn:
                discrepancies.append({
                    'id': row_id, 'plu': p_db, 'name': n_db, 'category': c_db,
                    'python_is_ttn': py_res, 'sql_ttn': sql_ttn
                })

            # Check if TTN and NOT_TTN form a strict boolean partition (exactly one is True)
            if (sql_ttn and sql_not_ttn) or (not sql_ttn and not sql_not_ttn):
                partition_failures.append({
                    'id': row_id, 'plu': p_db, 'name': n_db, 'category': c_db,
                    'sql_ttn': sql_ttn, 'sql_not_ttn': sql_not_ttn
                })

        conn.close()

        print(f"\n[Matrix Stress Test] Evaluated {total_rows} combinations.")
        print(f"[Matrix Stress Test] Discrepancies between Python & SQL TTN: {len(discrepancies)}")
        print(f"[Matrix Stress Test] SQL Partitioning Failures: {len(partition_failures)}")

        if discrepancies:
            print("Sample Discrepancies (first 5):")
            for d in discrepancies[:5]:
                print("  ", d)

        if partition_failures:
            print("Sample Partition Failures (first 5):")
            for pf in partition_failures[:5]:
                print("  ", pf)

        # Record findings for Challenger report
        self._discrepancies = discrepancies
        self._partition_failures = partition_failures
        self.assertEqual(len(discrepancies), 0, f"Found {len(discrepancies)} discrepancies between Python is_ttn_item and SQL TTN_SQL_CONDITION")
        self.assertEqual(len(partition_failures), 0, f"Found {len(partition_failures)} partition failures between TTN_SQL_CONDITION and NOT_TTN_SQL_CONDITION")

    # ==========================================================================
    # 4. STOCK STATUS CLASSIFICATION BOUNDARIES
    # ==========================================================================
    def test_adv_04_classify_stock_status_boundaries(self):
        """Stress-test classify_stock_status across numerical limits, zero boundaries, and odd inputs."""
        # 1. Zero boundary
        res_zero = classify_stock_status(0.0)
        self.assertEqual(res_zero['status'], 'OOS')
        self.assertTrue(res_zero['is_oos'])
        self.assertFalse(res_zero['is_deficit'])
        self.assertEqual(res_zero['substatus'], 'ZERO_STOCK')
        self.assertEqual(res_zero['badge_variant'], 'danger')

        res_zero_str = classify_stock_status('0')
        self.assertEqual(res_zero_str['status'], 'OOS')

        res_neg_zero = classify_stock_status(-0.0)
        self.assertEqual(res_neg_zero['status'], 'OOS')
        self.assertFalse(res_neg_zero['is_deficit'])

        # 2. Deficit boundaries (negative floats)
        for neg_val in [-0.0001, -1.0, -3.5, -1e-9, -999999.0]:
            res = classify_stock_status(neg_val)
            self.assertEqual(res['status'], 'OOS', f"Failed for {neg_val}")
            self.assertTrue(res['is_oos'], f"Failed for {neg_val}")
            self.assertTrue(res['is_deficit'], f"Failed for {neg_val}")
            self.assertEqual(res['substatus'], 'DEFICIT', f"Failed for {neg_val}")
            self.assertEqual(res['badge_variant'], 'critical')
            self.assertIn(f"{neg_val:g}", res['status_label'])

        # 3. Available boundaries (positive floats)
        for pos_val in [0.00001, 1e-9, 0.5, 1.0, 15.0, 1e7]:
            res = classify_stock_status(pos_val)
            self.assertEqual(res['status'], 'AVAILABLE', f"Failed for {pos_val}")
            self.assertFalse(res['is_oos'], f"Failed for {pos_val}")
            self.assertFalse(res['is_deficit'], f"Failed for {pos_val}")
            self.assertEqual(res['substatus'], 'NORMAL', f"Failed for {pos_val}")
            self.assertEqual(res['badge_variant'], 'success')

        # 4. None / Missing
        res_none = classify_stock_status(None)
        self.assertEqual(res_none['status'], 'OOS')
        self.assertEqual(res_none['substatus'], 'ZERO_STOCK')

        # 5. NaN Behavior Check
        nan_val = float('nan')
        res_nan = classify_stock_status(nan_val)
        print(f"\n[Stock Status NaN Test] classify_stock_status(nan) => {res_nan}")
        self.assertEqual(res_nan['status'], 'OOS')
        self.assertTrue(res_nan['is_oos'])
        self.assertFalse(res_nan['is_deficit'])
        self.assertEqual(res_nan['substatus'], 'ZERO_STOCK')
        self.assertEqual(res_nan['badge_variant'], 'danger')
        self.assertEqual(res_nan['status_label'], 'Habis (0)')
        self.assertNotIn('nan', res_nan['status_label'])

    # ==========================================================================
    # 5. KPI SUMMARY CALCULATIONS UNDER EDGE CONDITIONS
    # ==========================================================================
    def test_adv_05_kpi_summary_edge_conditions(self):
        """Stress-test KPI calculations under empty, all-OOS, all-available, and deficit scenarios."""
        test_conn = get_connection()
        cursor = test_conn.cursor()

        # Clean table before test
        cursor.execute("DELETE FROM ttn_stock_history")
        test_conn.commit()
        test_conn.close()

        # Case A: Zero items in database
        kpi_empty = get_ttn_kpi_summary('2026-99-99')
        self.assertEqual(kpi_empty['total_sku'], 0)
        self.assertEqual(kpi_empty['in_stock_sku'], 0)
        self.assertEqual(kpi_empty['oos_sku'], 0)
        self.assertEqual(kpi_empty['deficit_sku'], 0)
        self.assertEqual(kpi_empty['oos_rate_pct'], 0.0)
        self.assertEqual(kpi_empty['total_sales'], 0.0)

        # Case B: All OOS items (100% OOS rate)
        date_b = '2026-11-01'
        records_b = [
            {'report_date': date_b, 'plu': f'74000{i:02d}', 'name': f'TTN OOS {i}', 'qty_stock': 0.0, 'qty_sold': 5.0, 'sales_amount': 50000.0}
            for i in range(1, 11)
        ]
        save_ttn_stock_records_batch(records_b)

        kpi_b = get_ttn_kpi_summary(date_b)
        self.assertEqual(kpi_b['total_sku'], 10)
        self.assertEqual(kpi_b['in_stock_sku'], 0)
        self.assertEqual(kpi_b['oos_sku'], 10)
        self.assertEqual(kpi_b['deficit_sku'], 0)
        self.assertEqual(kpi_b['oos_rate_pct'], 100.0)
        self.assertEqual(kpi_b['total_sales'], 500000.0)

        # Case C: All Available items (0% OOS rate)
        date_c = '2026-11-02'
        records_c = [
            {'report_date': date_c, 'plu': f'74001{i:02d}', 'name': f'TTN AVAIL {i}', 'qty_stock': 20.0, 'qty_sold': 10.0, 'sales_amount': 100000.0}
            for i in range(1, 11)
        ]
        save_ttn_stock_records_batch(records_c)

        kpi_c = get_ttn_kpi_summary(date_c)
        self.assertEqual(kpi_c['total_sku'], 10)
        self.assertEqual(kpi_c['in_stock_sku'], 10)
        self.assertEqual(kpi_c['oos_sku'], 0)
        self.assertEqual(kpi_c['deficit_sku'], 0)
        self.assertEqual(kpi_c['oos_rate_pct'], 0.0)
        self.assertEqual(kpi_c['total_sales'], 1000000.0)

        # Case D: Mixed with Deficit stocks (negative quantities)
        date_d = '2026-11-03'
        records_d = [
            # 3 available
            {'report_date': date_d, 'plu': '7400201', 'name': 'TTN D1', 'qty_stock': 15.0, 'sales_amount': 10000.0},
            {'report_date': date_d, 'plu': '7400202', 'name': 'TTN D2', 'qty_stock': 8.0, 'sales_amount': 20000.0},
            {'report_date': date_d, 'plu': '7400203', 'name': 'TTN D3', 'qty_stock': 5.0, 'sales_amount': 30000.0},
            # 2 zero stock
            {'report_date': date_d, 'plu': '7400204', 'name': 'TTN D4', 'qty_stock': 0.0, 'sales_amount': 40000.0},
            {'report_date': date_d, 'plu': '7400205', 'name': 'TTN D5', 'qty_stock': 0.0, 'sales_amount': 50000.0},
            # 3 deficit stock
            {'report_date': date_d, 'plu': '7400206', 'name': 'TTN D6', 'qty_stock': -1.0, 'sales_amount': 60000.0},
            {'report_date': date_d, 'plu': '7400207', 'name': 'TTN D7', 'qty_stock': -2.5, 'sales_amount': 70000.0},
            {'report_date': date_d, 'plu': '7400208', 'name': 'TTN D8', 'qty_stock': -0.5, 'sales_amount': 80000.0},
        ]
        save_ttn_stock_records_batch(records_d)

        kpi_d = get_ttn_kpi_summary(date_d)
        self.assertEqual(kpi_d['total_sku'], 8)
        self.assertEqual(kpi_d['in_stock_sku'], 3)
        self.assertEqual(kpi_d['oos_sku'], 5)       # 2 zero + 3 deficit
        self.assertEqual(kpi_d['deficit_sku'], 3)   # 3 negative
        self.assertEqual(kpi_d['oos_rate_pct'], round(5 / 8 * 100.0, 2))
        self.assertAlmostEqual(kpi_d['total_stock_qty'], (15.0 + 8.0 + 5.0 - 1.0 - 2.5 - 0.5))

    # ==========================================================================
    # 6. STATUS OVERRIDE & DISCREPANCY COMPARISON
    # ==========================================================================
    def test_adv_06_kpi_status_override_discrepancy(self):
        """
        Check if get_ttn_stock_tracking_data() and get_ttn_kpi_summary() agree
        when status column disagrees with qty_stock sign (e.g. status='OOS', qty_stock=10).
        """
        date_e = '2026-11-04'
        save_ttn_stock_record(
            report_date=date_e,
            plu='7499991',
            name='TTN MANUAL OOS WITH POSITIVE STOCK',
            qty_stock=10.0,
            status='OOS'  # Explicit OOS override
        )

        kpi_summary = get_ttn_kpi_summary(date_e)
        tracking_data = get_ttn_stock_tracking_data(report_date=date_e)

        print(f"\n[Discrepancy Test] Item with qty_stock=10.0, status='OOS':")
        print(f"  get_ttn_kpi_summary: in_stock={kpi_summary['in_stock_sku']}, oos={kpi_summary['oos_sku']}")
        print(f"  get_ttn_stock_tracking_data: in_stock={tracking_data['kpi']['in_stock_sku']}, oos={tracking_data['kpi']['oos_sku']}")

        # Report if there is an inconsistency between the two API helpers
        has_kpi_divergence = (
            kpi_summary['in_stock_sku'] != tracking_data['kpi']['in_stock_sku'] or
            kpi_summary['oos_sku'] != tracking_data['kpi']['oos_sku']
        )
        self._has_kpi_divergence = has_kpi_divergence
        print(f"  KPI Divergence Detected: {has_kpi_divergence}")
        self.assertFalse(has_kpi_divergence, "get_ttn_kpi_summary and get_ttn_stock_tracking_data diverged on status override")
        self.assertEqual(kpi_summary['in_stock_sku'], tracking_data['kpi']['in_stock_sku'])
        self.assertEqual(kpi_summary['oos_sku'], tracking_data['kpi']['oos_sku'])
        self.assertEqual(tracking_data['items'][0]['status'], 'OOS')
        self.assertTrue(tracking_data['items'][0]['is_oos'])

    # ==========================================================================
    # 7. PRODUCTION DATABASE ITEMS TTN CRITERIA CONSISTENCY CHECK
    # ==========================================================================
    def test_adv_07_prod_db_items_consistency(self):
        """
        Verify across all 3,235 production items in data/pareto_store.db (read-only):
        Does Python is_ttn_item() match SQL TTN_SQL_CONDITION on every single real record?
        """
        conn = sqlite3.connect(f"file:{self.prod_db_path}?mode=ro", uri=True)
        try:
            cursor = conn.cursor()
            cursor.execute("PRAGMA table_info(items)")
            item_cols = [r[1] for r in cursor.fetchall()]
            has_cat_col = 'category_code' in item_cols
            if has_cat_col:
                cursor.execute("SELECT id, plu, name, category_code FROM items")
            else:
                cursor.execute("SELECT id, plu, name, 'GENERAL' FROM items")
            prod_rows = cursor.fetchall()
            self.assertGreater(len(prod_rows), 0, "DB must contain items")

            ttn_sql = TTN_SQL_CONDITION if has_cat_col else TTN_SQL_CONDITION.replace('category_code', "'GENERAL'")
            not_ttn_sql = NOT_TTN_SQL_CONDITION if has_cat_col else NOT_TTN_SQL_CONDITION.replace('category_code', "'GENERAL'")

            prod_discrepancies = []
            ttn_count_python = 0
            ttn_count_sql = 0

            for r_id, plu, name, cat_code in prod_rows:
                py_ttn = is_ttn_item(plu, name, cat_code)
                if py_ttn:
                    ttn_count_python += 1

                cursor.execute(f"SELECT 1 FROM items WHERE id = ? AND {ttn_sql}", (r_id,))
                sql_ttn = (cursor.fetchone() is not None)
                if sql_ttn:
                    ttn_count_sql += 1

                if py_ttn != sql_ttn:
                    prod_discrepancies.append((r_id, plu, name, cat_code, py_ttn, sql_ttn))

            cursor.execute(f"SELECT COUNT(*) FROM items WHERE {not_ttn_sql}")
            not_ttn_count = cursor.fetchone()[0]
        finally:
            conn.close()

        print(f"\n[Production DB Audit] Scanned {len(prod_rows)} items:")
        print(f"  TTN by Python is_ttn_item: {ttn_count_python}")
        print(f"  TTN by SQL TTN_SQL_CONDITION: {ttn_count_sql}")
        print(f"  NOT-TTN by SQL NOT_TTN_SQL_CONDITION: {not_ttn_count}")
        print(f"  Discrepancies on Production DB: {len(prod_discrepancies)}")
        self.assertEqual(ttn_count_python, ttn_count_sql)
        self.assertEqual(len(prod_discrepancies), 0)
        self.assertEqual(ttn_count_sql + not_ttn_count, len(prod_rows))

    # ==========================================================================
    # 8. DATE NORMALIZATION WITH TIMESTAMPS AND DATETIMES
    # ==========================================================================
    def test_adv_08_normalize_iso_date_timestamps_and_datetimes(self):
        """Verifies _normalize_iso_date parses varied strings, timestamps, and datetime objects without fallback corruption."""
        import datetime
        self.assertEqual(_normalize_iso_date('2026-08-31'), '2026-08-31')
        self.assertEqual(_normalize_iso_date('2026-08-31 00:00:00'), '2026-08-31')
        self.assertEqual(_normalize_iso_date('2026-08-31 23:59:59.123'), '2026-08-31')
        self.assertEqual(_normalize_iso_date('31-08-2026'), '2026-08-31')
        self.assertEqual(_normalize_iso_date('31-08-2026 12:00:00'), '2026-08-31')
        self.assertEqual(_normalize_iso_date('31/08/2026'), '2026-08-31')
        self.assertEqual(_normalize_iso_date(datetime.date(2026, 8, 31)), '2026-08-31')
        self.assertEqual(_normalize_iso_date(datetime.datetime(2026, 10, 9, 8, 30)), '2026-10-09')
        # Fallback test with missing date
        self.assertEqual(_normalize_iso_date('', fallback_year=2026, fallback_month=8), '2026-08-31')

    # ==========================================================================
    # 9. PERIOD ID TARGET DATE RESOLUTION IN TRACKING DATA
    # ==========================================================================
    def test_adv_09_period_id_target_date_resolution(self):
        """Verifies get_ttn_stock_tracking_data resolves target_date using period_id when report_date is omitted."""
        date_jul = '2026-07-31'
        date_aug = '2026-08-31'
        save_ttn_stock_record(report_date=date_jul, plu='7400701', name='TTN JUL ITEM', period_id=126, qty_stock=10.0)
        save_ttn_stock_record(report_date=date_aug, plu='7400801', name='TTN AUG ITEM', period_id=507, qty_stock=15.0)

        # Call with period_id=126
        res_jul = get_ttn_stock_tracking_data(period_id=126)
        self.assertTrue(res_jul['success'])
        self.assertEqual(res_jul['selected_date'], date_jul)
        self.assertTrue(any(it['plu'] == '7400701' for it in res_jul['items']))

    # ==========================================================================
    # 10. GET TTN ITEM HISTORY EMPTY SKU GUARD
    # ==========================================================================
    def test_adv_10_get_ttn_item_history_empty_sku(self):
        """Verifies get_ttn_item_history safely returns empty list for empty/None SKU queries."""
        self.assertEqual(get_ttn_item_history(''), [])
        self.assertEqual(get_ttn_item_history(None), [])
        self.assertEqual(get_ttn_item_history('   '), [])




if __name__ == '__main__':
    unittest.main()
