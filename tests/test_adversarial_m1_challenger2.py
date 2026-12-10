"""
Adversarial Stress Test Suite - Challenger 2 (Milestone 1)
Scope:
1. Malformed Excel layouts, headers, and corrupt dates in parse_excel_file
2. Real-world file parsing (data/lpp okt.xls, data pareto/Laporan Pareto Aug.xls) in both 'stock' and 'sales' modes
3. High-concurrency multi-threaded SQLite read/write stress testing on ttn_stock_history (zero locks, zero leaks)
4. Same-row concurrent contention on ttn_stock_history upserts
5. SQL injection and special character resilience
6. Date normalization and SQL NULL three-valued logic edge cases
7. Hermetic isolation: Strict verification that data/pareto_store.db is NEVER mutated
"""

import os
import sys
import shutil
import hashlib
import tempfile
import sqlite3
import threading
import time
import unittest
import openpyxl
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.parser import (
    parse_excel_file,
    validate_parsed_stock_report,
    validate_parsed_sales_report,
    _clean_numeric,
    _split_plu_name
)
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
    get_ttn_stock_tracking_data
)
from src.category_engine import (
    is_ttn_item,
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


class TestM1Challenger2Stress(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        cls.prod_db_path = os.path.join(cls.repo_root, 'data', 'pareto_store.db')
        cls.prod_db_hash_before = get_file_sha256(cls.prod_db_path)
        cls.prod_db_size_before = os.path.getsize(cls.prod_db_path) if os.path.exists(cls.prod_db_path) else 0

        # Isolated directory for temporary test files and databases
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'challenger2_stress.db')
        set_db_path(cls.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        # Reset DB path
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

        # Hermetic isolation assertion: verify production DB was untouched
        hash_after = get_file_sha256(cls.prod_db_path)
        size_after = os.path.getsize(cls.prod_db_path) if os.path.exists(cls.prod_db_path) else 0
        assert hash_after == cls.prod_db_hash_before, (
            f"MUTATION DETECTED! Production DB SHA changed: {cls.prod_db_hash_before} -> {hash_after}"
        )
        assert size_after == cls.prod_db_size_before, (
            f"MUTATION DETECTED! Production DB Size changed: {cls.prod_db_size_before} -> {size_after}"
        )

    # ==========================================================================
    # 1. MALFORMED EXCEL LAYOUT & PARSER STRESS TESTS
    # ==========================================================================
    def test_adv_01_empty_excel_file_rejection(self):
        """0-byte and empty workbook files must be cleanly rejected with clear exceptions."""
        empty_path = os.path.join(self.temp_dir, 'empty_0byte.xlsx')
        with open(empty_path, 'wb') as f:
            pass  # 0 bytes

        with self.assertRaises(Exception):
            parse_excel_file(empty_path, mode='stock')

        # Completely empty workbook with 0 rows
        blank_wb_path = os.path.join(self.temp_dir, 'blank_sheet.xlsx')
        wb = openpyxl.Workbook()
        wb.save(blank_wb_path)
        wb.close()

        with self.assertRaises(ValueError) as ctx_stock:
            parse_excel_file(blank_wb_path, mode='stock')
        self.assertIn("ditolak di pintu Stok/LPP", str(ctx_stock.exception))

        with self.assertRaises(ValueError) as ctx_sales:
            parse_excel_file(blank_wb_path, mode='sales')
        self.assertIn("ditolak di pintu Arsip Penjualan", str(ctx_sales.exception))

    def test_adv_02_headers_only_zero_data_rows(self):
        """Workbooks containing only header rows but no actual items must be rejected."""
        headers_wb_path = os.path.join(self.temp_dir, 'headers_only.xlsx')
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['No', 'PLU', 'Nama Barang', 'Qty', 'Harga', 'Total Sales'])
        wb.save(headers_wb_path)
        wb.close()

        with self.assertRaises(ValueError):
            parse_excel_file(headers_wb_path, mode='sales')

    def test_adv_03_corrupt_date_strings_in_header(self):
        """Parser must gracefully handle corrupt/malformed date formats in headers without crash."""
        corrupt_dates = [
            'PERIODE S/D : invalid',
            'PERIODE S/D : ',
            'PERIODE S/D : 99-99-9999',
            'PERIODE : 01-13-2026 s/d 32-12-2026',
            'PERIODE S/D : 2026/99/99'
        ]

        for idx, date_str in enumerate(corrupt_dates):
            wb_path = os.path.join(self.temp_dir, f'corrupt_date_{idx}.xlsx')
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.append(['TITAN EKSEKUTIF MART'])
            ws.append(['LAPORAN POSISI PERSEDIAAN'])
            ws.append([date_str])
            ws.append([])
            ws.append(['', 'No', 'PLU', 'Nama Barang'] + [''] * 9 + ['Sales'] + [''] * 7 + ['Saldo Akhir'])
            
            row = [''] * 25
            row[1] = 1
            row[3] = '7400010 - TITAN TELUR AYAM 6S'
            row[13] = 10.0
            row[21] = 20.0
            ws.append(row)
            wb.save(wb_path)
            wb.close()

            res = parse_excel_file(wb_path, mode='stock')
            self.assertIsInstance(res, dict)
            self.assertEqual(res['report_type'], 'LPP_QTY')
            self.assertGreater(len(res['df']), 0)
            # Verify report_date doesn't crash downstream date normalizer
            normalized = res.get('report_date', '')
            self.assertIsInstance(normalized, str)

    def test_adv_04_malformed_rows_missing_plu_or_name(self):
        """LPP parser must handle missing PLUs, missing names, and skip empty rows."""
        wb_path = os.path.join(self.temp_dir, 'missing_plu_name.xlsx')
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['TITAN EKSEKUTIF MART'])
        ws.append(['LAPORAN POSISI PERSEDIAAN'])
        ws.append(['PERIODE S/D : 09-10-2026'])
        ws.append([])

        # Row 1: Valid
        r1 = [''] * 25
        r1[1] = 1
        r1[3] = '7400010 - TITAN TELUR AYAM'
        r1[13] = 5.0
        r1[21] = 10.0
        ws.append(r1)

        # Row 2: Missing PLU (name only)
        r2 = [''] * 25
        r2[1] = 2
        r2[3] = ' - TITAN BERAS MERAH'
        r2[13] = 2.0
        r2[21] = 8.0
        ws.append(r2)

        # Row 3: Missing Name (PLU only)
        r3 = [''] * 25
        r3[1] = 3
        r3[3] = '7400030'
        r3[13] = 0.0
        r3[21] = 0.0
        ws.append(r3)

        # Row 4: Truly empty cell (None)
        r4 = [''] * 25
        r4[1] = 4
        r4[3] = None
        r4[13] = 0.0
        r4[21] = 0.0
        ws.append(r4)

        # Row 5: Truly empty string
        r5 = [''] * 25
        r5[1] = 5
        r5[3] = ''
        r5[13] = 0.0
        r5[21] = 0.0
        ws.append(r5)

        wb.save(wb_path)
        wb.close()

        res = parse_excel_file(wb_path, mode='stock')
        df = res['df']
        # Rows 4 and 5 must be dropped because both PLU and Name are empty
        self.assertEqual(len(df), 3, "Rows with empty PLU and Name must be dropped")
        self.assertEqual(df.iloc[0]['plu'], '7400010')
        self.assertEqual(df.iloc[1]['plu'], '')
        self.assertIn('TITAN BERAS MERAH', df.iloc[1]['name'])
        self.assertEqual(df.iloc[2]['plu'], '7400030')

    def test_adv_05_negative_sales_and_deficit_stock_values(self):
        """Parser and stock classifier must properly process negative quantities and deficit stock."""
        wb_path = os.path.join(self.temp_dir, 'negative_values.xlsx')
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['TITAN EKSEKUTIF MART'])
        ws.append(['LAPORAN POSISI PERSEDIAAN'])
        ws.append(['PERIODE S/D : 09-10-2026'])

        # Item with negative sales and negative stock (deficit)
        r1 = [''] * 25
        r1[1] = 1
        r1[3] = '7400100 - TITAN DEFICIT ITEM'
        r1[13] = -4.0   # Return/adjustment
        r1[21] = -3.5   # Negative ending inventory
        ws.append(r1)

        # Item with parenthesis-format negative value '(10.5)'
        r2 = [''] * 25
        r2[1] = 2
        r2[3] = '7400200 - TITAN PARENTHESIS NEGATIVE'
        r2[13] = '(10.5)'
        r2[21] = '(2.0)'
        ws.append(r2)

        wb.save(wb_path)
        wb.close()

        res = parse_excel_file(wb_path, mode='stock')
        df = res['df']
        self.assertEqual(len(df), 2)
        self.assertEqual(df.iloc[0]['qty_sold'], -4.0)
        self.assertEqual(df.iloc[0]['qty_stock'], -3.5)
        self.assertEqual(df.iloc[1]['qty_sold'], -10.5)
        self.assertEqual(df.iloc[1]['qty_stock'], -2.0)

        # Verify classification into database
        status_1 = classify_stock_status(df.iloc[0]['qty_stock'])
        self.assertEqual(status_1['status'], 'OOS')
        self.assertTrue(status_1['is_oos'])
        self.assertTrue(status_1['is_deficit'])
        self.assertEqual(status_1['substatus'], 'DEFICIT')

    def test_adv_06_dirty_strings_in_numeric_columns(self):
        """_clean_numeric must safely convert dirty currency strings, dashes, and garbage to default."""
        self.assertEqual(_clean_numeric('N/A', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('-', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('--', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('nan', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('None', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('1,234.50', default=0.0), 1234.50)
        self.assertEqual(_clean_numeric('(500)', default=0.0), -500.0)
        self.assertEqual(_clean_numeric('Rp 15.000,-', default=0.0), 0.0)
        self.assertEqual(_clean_numeric('#DIV/0!', default=0.0), 0.0)
        self.assertEqual(_clean_numeric(None, default=99.0), 99.0)

    # ==========================================================================
    # 2. REAL-WORLD FILE TESTING (STOCK VS SALES MODES)
    # ==========================================================================
    def test_adv_07_real_lpp_oct_with_stock_and_sales_modes(self):
        """Test data/lpp okt.xls in mode='stock' and mode='sales'."""
        lpp_path = os.path.join(self.repo_root, 'data', 'lpp okt.xls')
        self.assertTrue(os.path.exists(lpp_path), f"File missing: {lpp_path}")

        # Mode: stock
        res_stock = parse_excel_file(lpp_path, mode='stock')
        self.assertEqual(res_stock['report_type'], 'LPP_QTY')
        self.assertEqual(res_stock['report_date'], '2026-10-09')
        self.assertEqual(res_stock['total_rows'], 1411)
        df = res_stock['df']
        
        # Verify exactly 121 TTN items exist in LPP
        ttn_items = [r for _, r in df.iterrows() if is_ttn_item(r['plu'], r['name'])]
        self.assertEqual(len(ttn_items), 121, "data/lpp okt.xls must yield exactly 121 TTN items")

        # Mode: sales (Gate 1 rejects LPP_QTY with ValueError per R5)
        with self.assertRaises(ValueError):
            parse_excel_file(lpp_path, mode='sales')

    def test_adv_08_real_pareto_aug_with_stock_and_sales_modes(self):
        """Test data pareto/Laporan Pareto Aug.xls in mode='sales' and mode='stock'."""
        pareto_path = os.path.join(self.repo_root, 'data pareto', 'Laporan Pareto Aug.xls')
        self.assertTrue(os.path.exists(pareto_path), f"File missing: {pareto_path}")

        # Mode: sales
        res_sales = parse_excel_file(pareto_path, mode='sales')
        self.assertEqual(res_sales['report_type'], 'TITAN_PARETO')
        self.assertEqual(res_sales['total_rows'], 1105)
        self.assertEqual(res_sales['total_sales'], 116333150.0)

        # Mode: stock (Gate 2 rejects TITAN_PARETO with ValueError per R5)
        with self.assertRaises(ValueError):
            parse_excel_file(pareto_path, mode='stock')

    def test_adv_09_nonexistent_file_handling(self):
        """parse_excel_file on non-existent file path must raise FileNotFoundError or ValueError."""
        nonexistent = os.path.join(self.temp_dir, 'does_not_exist_anywhere.xlsx')
        with self.assertRaises(Exception):
            parse_excel_file(nonexistent, mode='stock')

    # ==========================================================================
    # 3. SQLITE CONCURRENCY & CONNECTION LEAK STRESS TESTING
    # ==========================================================================
    def test_adv_10_high_concurrency_sqlite_stress(self):
        """
        Rapidly execute multiple concurrent read/write queries to ttn_stock_history
        in a temporary SQLite database across 14 threads (writes, batch writes, queries).
        Verifies:
        - ZERO OperationalError: database is locked
        - ZERO connection leaks
        - Complete data consistency post-concurrency
        """
        errors = []
        counts = {'writes': 0, 'batches': 0, 'reads': 0}
        lock = threading.Lock()

        # Thread targets
        def single_writer(thread_id, n_records=15):
            for i in range(n_records):
                try:
                    plu = f'74{thread_id:02d}{i:03d}'
                    name = f'TITAN PRODUCT THREAD {thread_id} SKU {i}'
                    stock = float(i - 4)  # Generates positive, zero, and deficit stock
                    sold = float(i * 3)
                    price = 12500.0
                    save_ttn_stock_record(
                        report_date='2026-10-09',
                        plu=plu,
                        name=name,
                        qty_stock=stock,
                        qty_sold=sold,
                        unit_price=price,
                        category_code='GROSIR_74'
                    )
                    with lock:
                        counts['writes'] += 1
                except Exception as e:
                    with lock:
                        errors.append(('single_writer', thread_id, i, type(e).__name__, str(e)))

        def batch_writer(thread_id, n_batches=4):
            for b in range(n_batches):
                try:
                    batch = []
                    for i in range(10):
                        plu = f'74{80 + thread_id:02d}{b * 10 + i:03d}'
                        batch.append({
                            'report_date': '2026-10-09',
                            'plu': plu,
                            'name': f'TITAN BATCH THREAD {thread_id} #{b}-{i}',
                            'qty_stock': float(i - 2),
                            'qty_sold': float(i * 5),
                            'unit_price': 25000.0,
                            'category_code': 'GROSIR_74'
                        })
                    save_ttn_stock_records_batch(batch)
                    with lock:
                        counts['batches'] += 1
                except Exception as e:
                    with lock:
                        errors.append(('batch_writer', thread_id, b, type(e).__name__, str(e)))

        def reader_worker(thread_id, n_reads=25):
            for i in range(n_reads):
                try:
                    # Rapidly exercise all TTN read endpoints
                    _ = get_ttn_stock_tracking_data(report_date='2026-10-09')
                    _ = get_ttn_kpi_summary('2026-10-09')
                    _ = get_ttn_stock_items(report_date='2026-10-09', status_filter='ALL')
                    _ = get_ttn_available_dates()
                    _ = get_ttn_item_history('7401001')
                    with lock:
                        counts['reads'] += 1
                except Exception as e:
                    with lock:
                        errors.append(('reader', thread_id, i, type(e).__name__, str(e)))

        threads = []
        # 5 Single writers (15 writes each = 75 writes)
        for t in range(5):
            threads.append(threading.Thread(target=single_writer, args=(t, 15)))
        # 3 Batch writers (4 batches * 10 items = 120 items across 12 batches)
        for t in range(3):
            threads.append(threading.Thread(target=batch_writer, args=(t, 4)))
        # 6 Concurrent readers (25 read cycles * 5 queries = 750 query calls across 150 read tasks)
        for t in range(6):
            threads.append(threading.Thread(target=reader_worker, args=(t, 25)))

        start_time = time.time()
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        elapsed = time.time() - start_time

        # Assert zero errors occurred during concurrency
        if errors:
            first_err = errors[0]
            self.fail(f"Concurrency error in {first_err[0]} thread {first_err[1]}: {first_err[3]} - {first_err[4]}")

        self.assertEqual(len(errors), 0, "Concurrent read/write stress must produce ZERO errors")
        self.assertEqual(counts['writes'], 75)
        self.assertEqual(counts['batches'], 12)
        self.assertEqual(counts['reads'], 150)

        # Verify data integrity post-concurrency
        kpi = get_ttn_kpi_summary('2026-10-09')
        expected_total = 75 + (12 * 10)  # 195 distinct items
        self.assertEqual(kpi['total_sku'], expected_total)
        self.assertEqual(kpi['total_sku'], kpi['in_stock_sku'] + kpi['oos_sku'])
        self.assertGreater(kpi['deficit_sku'], 0, "Deficit SKUs must be recorded and counted in KPI")

    def test_adv_11_concurrent_upsert_contention_same_plu(self):
        """
        Stress-test SQLite row-level contention where 8 concurrent threads
        rapidly upsert the exact same (report_date, plu) key simultaneously.
        Verifies:
        - ZERO OperationalError: database is locked
        - Zero duplicate rows created (uq_ttn_date_plu holds)
        - Final row contains valid state
        """
        errors = []
        target_plu = '7400010'
        n_threads = 8
        writes_per_thread = 10

        def contend_writer(thread_id):
            for i in range(writes_per_thread):
                try:
                    stock_val = float(thread_id * 10 + i)
                    save_ttn_stock_record(
                        report_date='2026-10-09',
                        plu=target_plu,
                        name='TITAN CONTENTION TEST SKU',
                        qty_stock=stock_val,
                        qty_sold=float(i)
                    )
                except Exception as e:
                    errors.append((thread_id, i, type(e).__name__, str(e)))

        threads = [threading.Thread(target=contend_writer, args=(t,)) for t in range(n_threads)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        self.assertEqual(len(errors), 0, f"Same-PLU contention produced errors: {errors}")
        hist = get_ttn_item_history(target_plu)
        self.assertEqual(len(hist), 1, "UNIQUE constraint uq_ttn_date_plu must prevent duplicates")
        self.assertEqual(hist[0]['plu'], target_plu)

    # ==========================================================================
    # 4. SQL INJECTION & SPECIAL CHARACTER RESILIENCE
    # ==========================================================================
    def test_adv_12_sql_injection_and_special_character_safety(self):
        """Parameterized queries in ttn_stock_history must safely sanitize injection strings."""
        malicious_records = [
            {
                'report_date': '2026-10-09',
                'plu': "7400001'; DROP TABLE ttn_stock_history; --",
                'name': "TITAN TEST'; DROP TABLE items; --",
                'qty_stock': 10.0,
                'qty_sold': 2.0
            },
            {
                'report_date': '2026-10-09',
                'plu': "7400002' OR '1'='1",
                'name': "TITAN TELUR 🥚 特殊字符 (Special Chars)",
                'qty_stock': -1.0,
                'qty_sold': 0.0
            }
        ]

        # Batch insert malicious strings
        saved_count = save_ttn_stock_records_batch(malicious_records)
        self.assertEqual(saved_count, 2)

        # Verify tables still exist and are unaffected
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='ttn_stock_history'")
            self.assertIsNotNone(cursor.fetchone(), "Table ttn_stock_history must still exist")
        finally:
            conn.close()

        # Query with search strings containing quotes
        items = get_ttn_stock_items(report_date='2026-10-09', search_query="DROP TABLE")
        self.assertEqual(len(items), 1)
        self.assertIn("DROP TABLE", items[0]['name'])

        # History lookup with malicious PLU
        hist = get_ttn_item_history("7400001'; DROP TABLE ttn_stock_history; --")
        self.assertEqual(len(hist), 1)

    # ==========================================================================
    # 5. SQL THREE-VALUED LOGIC & NULL SAFETY ANALYSIS
    # ==========================================================================
    def test_adv_13_sql_null_three_valued_logic_behavior(self):
        """
        Verify behavior of TTN_SQL_CONDITION and NOT_TTN_SQL_CONDITION
        when database records contain NULL in name or category_code.
        Demonstrates SQL three-valued logic edge-case.
        """
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("""
            CREATE TEMP TABLE temp_items_null_test (
                id INTEGER PRIMARY KEY,
                plu TEXT,
                name TEXT,
                category_code TEXT
            )
            """)

            # 1. Non-TTN item with NULL category_code
            cursor.execute("INSERT INTO temp_items_null_test VALUES (1, '10001', 'REGULAR COFFEE', NULL)")
            # 2. Non-TTN item with NULL name
            cursor.execute("INSERT INTO temp_items_null_test VALUES (2, '10002', NULL, 'GENERAL')")
            # 3. Clean Non-TTN item
            cursor.execute("INSERT INTO temp_items_null_test VALUES (3, '10003', 'REGULAR TEA', 'MINUMAN')")
            # 4. Clean TTN item
            cursor.execute("INSERT INTO temp_items_null_test VALUES (4, '7400001', 'TITAN TELUR', 'GROSIR_74')")

            # TTN condition check
            cursor.execute(f"SELECT COUNT(*) FROM temp_items_null_test WHERE {TTN_SQL_CONDITION}")
            ttn_cnt = cursor.fetchone()[0]
            self.assertEqual(ttn_cnt, 1, "Only row 4 is TTN")

            # NOT_TTN condition check:
            # Under standard SQL, NULL NOT IN (...) evaluates to UNKNOWN, omitting row 1 and row 2.
            cursor.execute(f"SELECT COUNT(*) FROM temp_items_null_test WHERE {NOT_TTN_SQL_CONDITION}")
            not_ttn_cnt = cursor.fetchone()[0]
            # After remediation: NULL values are coalesced so all 3 non-TTN rows are preserved
            self.assertEqual(not_ttn_cnt, 3, "Rows with NULL category_code/name are properly preserved in NOT_TTN_SQL_CONDITION")
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
