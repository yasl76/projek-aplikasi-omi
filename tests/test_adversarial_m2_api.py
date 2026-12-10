"""
Adversarial Stress Test Suite for Milestone 2 API Bridge Methods (Challenger 2)

Target file: src/api.py
Methods tested under adversarial and empirical challenge:
1. JsApi.get_top_flop_pareto_data(period_id, metric)
2. JsApi.get_ttn_stock_tracking(report_date, status_filter, search_query, period_id)
3. JsApi.import_daily_pareto_dialog(file_path)
4. JsApi.export_ttn_stock_excel(report_date, save_path)

Airtight isolation:
All database interactions use an isolated temporary SQLite database via PARETO_DB_PATH.
Production database data/pareto_store.db is monitored with SHA-256 checks before and after.
"""

import os
import sys
import json
import shutil
import hashlib
import tempfile
import unittest
from unittest.mock import patch, MagicMock
import openpyxl
import pandas as pd
import numpy as np

# Ensure project root is in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import (
    set_db_path,
    init_db,
    get_connection,
    get_all_periods,
    save_ttn_stock_records_batch
)
from src.api import JsApi

_module_temp_dir = None
_module_old_db = None
_module_test_db_path = None
_initial_prod_db_hash = None
_prod_db_path = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))


def _compute_sha256(filepath):
    if not os.path.exists(filepath):
        return None
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().upper()


def setUpModule():
    """Module-level hermetic isolation."""
    global _module_temp_dir, _module_old_db, _module_test_db_path, _initial_prod_db_hash

    # Record initial SHA-256 of production database
    _initial_prod_db_hash = _compute_sha256(_prod_db_path)

    _module_old_db = os.environ.get('PARETO_DB_PATH')
    _module_temp_dir = tempfile.mkdtemp(prefix="test_adv_m2_api_")
    _module_test_db_path = os.path.join(_module_temp_dir, 'isolated_pareto.db')

    # Copy production DB to isolated path if exists, otherwise initialize fresh schema
    if os.path.exists(_prod_db_path):
        shutil.copyfile(_prod_db_path, _module_test_db_path)

    set_db_path(_module_test_db_path)
    init_db()

    # Seed specialized test fixtures in isolated database:
    # 1. Period with 0 items
    # 2. Period with 30 items
    # 3. Known TTN stock history entries for tracking tests
    conn = get_connection()
    try:
        cur = conn.cursor()
        
        # Period 0 items
        cur.execute("""
            INSERT INTO periods (period_label, store_name, period_start, period_end, year, month_no, total_items, total_sales)
            VALUES ('EMPTY_TEST_PERIOD', 'TITAN EKSEKUTIF MART', '01-01-2026', '31-01-2026', 2026, 1, 0, 0.0)
        """)
        empty_pid = cur.lastrowid

        # Period 30 items
        cur.execute("""
            INSERT INTO periods (period_label, store_name, period_start, period_end, year, month_no, total_items, total_sales)
            VALUES ('PERIOD_30_TEST', 'TITAN EKSEKUTIF MART', '01-02-2026', '28-02-2026', 2026, 2, 30, 3000000.0)
        """)
        small_pid = cur.lastrowid

        # Insert 30 items into items table
        for i in range(1, 31):
            cur.execute("""
                INSERT INTO items (
                    period_id, no, plu, name, qty_sold, unit_price, sales_amount,
                    qty_stock, pkm, pareto_class, cum_pct, rank_no, category_code, category_label
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                small_pid, i, f"PLU30_{i:02d}", f"BARANG 30 ITEM {i:02d}",
                float(i * 10), 10000.0, float(i * 100000),
                float(50), 20.0, 'A' if i > 20 else ('B' if i > 10 else 'C'),
                float(i * 3.33), i, 'GROSIR_74' if i <= 5 else 'GENERAL', 'Grosir 74' if i <= 5 else 'General'
            ))

        # Seed TTN stock history snapshot for '2026-08-31'
        sample_ttn = [
            {
                'report_date': '2026-08-31',
                'period_id': small_pid,
                'plu': '7400001',
                'name': 'TITAN TELUR AYAM 1KG',
                'qty_stock': 120.0,
                'qty_sold': 50.0,
                'unit_price': 28000.0,
                'sales_amount': 1400000.0,
                'pkm': 30.0,
                'pareto_class': 'A',
                'status': 'AVAILABLE',
                'category_code': 'GROSIR_74'
            },
            {
                'report_date': '2026-08-31',
                'period_id': small_pid,
                'plu': '7400002',
                'name': 'TITAN MINYAK GORENG 2L',
                'qty_stock': 0.0,  # OOS item
                'qty_sold': 80.0,
                'unit_price': 34000.0,
                'sales_amount': 2720000.0,
                'pkm': 50.0,
                'pareto_class': 'A',
                'status': 'OUT_OF_STOCK',
                'category_code': 'GROSIR_74'
            },
            {
                'report_date': '2026-08-31',
                'period_id': small_pid,
                'plu': '7400003',
                'name': 'TITAN BERAS PREMIUM 5KG',
                'qty_stock': -5.0,  # Deficit item
                'qty_sold': 20.0,
                'unit_price': 72000.0,
                'sales_amount': 1440000.0,
                'pkm': 25.0,
                'pareto_class': 'B',
                'status': 'OUT_OF_STOCK',
                'category_code': 'GROSIR_74'
            }
        ]
        conn.commit()
    finally:
        conn.close()

    save_ttn_stock_records_batch(sample_ttn)


def tearDownModule():
    """Module-level cleanup: restore original database path and verify production DB SHA-256."""
    global _module_temp_dir, _module_old_db
    set_db_path(_module_old_db)
    if _module_temp_dir and os.path.exists(_module_temp_dir):
        shutil.rmtree(_module_temp_dir, ignore_errors=True)


class TestAdversarialGetTopFlopParetoData(unittest.TestCase):
    """
    Adversarial verification of JsApi.get_top_flop_pareto_data(period_id, metric).
    Stress conditions:
    - invalid, negative, string, float, boolean, None period_id
    - period with 0 items
    - period with 30 items (proportional split, no duplicates)
    - invalid metric strings and whitespace
    - uppercase/lowercase aliases ('SALES', 'Qty', 'omzet', 'kuantitas')
    - JSON serializability
    """

    @classmethod
    def setUpClass(cls):
        cls.api = JsApi()
        all_p = cls.api.get_periods().get('periods', [])
        cls.empty_period = next((p for p in all_p if p['period_label'] == 'EMPTY_TEST_PERIOD'), None)
        cls.small_period = next((p for p in all_p if p['period_label'] == 'PERIOD_30_TEST'), None)
        cls.valid_period = next((p for p in all_p if p['id'] not in (cls.empty_period['id'], cls.small_period['id'])), cls.small_period)

    def test_01_invalid_period_id_none(self):
        """period_id=None must return success=False with clear error message."""
        res = self.api.get_top_flop_pareto_data(None)
        self.assertFalse(res.get('success'))
        self.assertIn('error', res)
        self.assertIn('tidak valid', res['error'].lower())

    def test_02_invalid_period_id_negative(self):
        """Negative period_id (e.g. -1, -999) must return success=False gracefully without throwing exception."""
        for neg_id in [-1, -999, "-5"]:
            res = self.api.get_top_flop_pareto_data(neg_id)
            self.assertFalse(res.get('success'))
            self.assertIn('error', res)

    def test_03_invalid_period_id_non_digit_strings(self):
        """Non-digit strings, floats, booleans, and SQL injection payloads must return success=False."""
        adversarial_pids = [
            "abc",
            "1; DROP TABLE items; --",
            "1.5",
            "NaN",
            "",
            "   ",
            True,
            False,
            {"id": 1},
            [1, 2, 3]
        ]
        for bad_id in adversarial_pids:
            res = self.api.get_top_flop_pareto_data(bad_id)
            self.assertFalse(res.get('success'), f"Expected failure for bad period_id: {bad_id}")
            self.assertIn('error', res)

    def test_04_valid_digit_string_period_id(self):
        """A valid period ID passed as a numeric string (e.g. '1') must be coerced to int and succeed."""
        pid_int = self.valid_period['id']
        pid_str = str(pid_int)

        res_str = self.api.get_top_flop_pareto_data(pid_str)
        res_int = self.api.get_top_flop_pareto_data(pid_int)

        self.assertTrue(res_str.get('success'))
        self.assertEqual(res_str.get('total_count'), res_int.get('total_count'))
        self.assertEqual(res_str.get('metric'), res_int.get('metric'))

    def test_05_nonexistent_period_id(self):
        """A non-existent numeric period ID (e.g. 999999) must return clean 404-style error."""
        res = self.api.get_top_flop_pareto_data(999999)
        self.assertFalse(res.get('success'))
        self.assertIn('tidak ditemukan', res.get('error', '').lower())

    def test_06_period_with_zero_items(self):
        """A period with 0 items in database must return success=True with empty items array and 0 counts."""
        self.assertIsNotNone(self.empty_period)
        res = self.api.get_top_flop_pareto_data(self.empty_period['id'])
        self.assertTrue(res.get('success'))
        self.assertEqual(res.get('total_count'), 0)
        self.assertEqual(res.get('top_count'), 0)
        self.assertEqual(res.get('flop_count'), 0)
        self.assertEqual(res.get('items'), [])

    def test_07_period_with_30_items_proportional_split(self):
        """
        A period with 30 items (< 100) must split proportionally into 15 Top and 15 Flop.
        Must satisfy:
        - total_count == 30, top_count == 15, flop_count == 15
        - continuous ranks 1..30 with no gaps
        - perf_rank is 1..15 for Top 50, and 1..15 for Flop 50
        - perf_badge is 'Top #1'..'Top #15' and 'Flop #1'..'Flop #15'
        - strictly zero duplicate PLUs between Top and Flop sets
        """
        self.assertIsNotNone(self.small_period)
        res = self.api.get_top_flop_pareto_data(self.small_period['id'], metric='sales')
        self.assertTrue(res.get('success'))
        self.assertEqual(res.get('total_count'), 30)
        self.assertEqual(res.get('top_count'), 15)
        self.assertEqual(res.get('flop_count'), 15)

        items = res.get('items', [])
        self.assertEqual(len(items), 30)

        # Check continuous rank 1..30
        ranks = [it['rank'] for it in items]
        self.assertEqual(ranks, list(range(1, 31)))

        top_items = [it for it in items if it['performance_group'] == 'TOP_50']
        flop_items = [it for it in items if it['performance_group'] == 'FLOP_50']
        self.assertEqual(len(top_items), 15)
        self.assertEqual(len(flop_items), 15)

        # Verify perf_rank and badges
        for idx, it in enumerate(top_items, 1):
            self.assertEqual(it['perf_rank'], idx)
            self.assertEqual(it['perf_badge'], f"Top #{idx}")

        for idx, it in enumerate(flop_items, 1):
            self.assertEqual(it['perf_rank'], idx)
            self.assertEqual(it['perf_badge'], f"Flop #{idx}")

        # Strict zero-overlap guarantee
        top_plus = {it['plu'] for it in top_items}
        flop_plus = {it['plu'] for it in flop_items}
        self.assertTrue(top_plus.isdisjoint(flop_plus), "Top and Flop groups must have ZERO overlapping PLUs")

    def test_08_invalid_metric_strings_graceful_fallback(self):
        """Invalid or unexpected metric strings must gracefully default to 'sales' without raising exceptions."""
        weird_metrics = ['profit', 'margin', 'unknown_metric', '', None, 12345, '   ']
        for m in weird_metrics:
            res = self.api.get_top_flop_pareto_data(self.valid_period['id'], metric=m)
            self.assertTrue(res.get('success'), f"Failed on weird metric: {m}")
            self.assertEqual(res.get('metric'), 'sales', f"Expected fallback to 'sales' for metric: {m}")

    def test_09_metric_case_insensitivity_and_aliases(self):
        """Case-insensitivity and aliases for both 'sales' and 'qty' must resolve correctly."""
        pid = self.valid_period['id']

        # Sales aliases
        sales_aliases = ['SALES', 'sales', 'Sales', 'omzet', 'OMZET', 'Omzet', 'value', 'rupiah', 'sales_amount', '  sales  ']
        for sa in sales_aliases:
            res = self.api.get_top_flop_pareto_data(pid, metric=sa)
            self.assertTrue(res.get('success'))
            self.assertEqual(res.get('metric'), 'sales')

        # Qty aliases
        qty_aliases = ['QTY', 'qty', 'Qty', 'quantity', 'QUANTITY', 'kuantitas', 'KUANTITAS', 'terjual', 'qty_sold', '  qty  ']
        for qa in qty_aliases:
            res = self.api.get_top_flop_pareto_data(pid, metric=qa)
            self.assertTrue(res.get('success'))
            self.assertEqual(res.get('metric'), 'qty')

    def test_10_json_serialization_of_all_payloads(self):
        """All returned response payloads must be strictly valid JSON without non-serializable objects."""
        res_sales = self.api.get_top_flop_pareto_data(self.valid_period['id'], metric='sales')
        res_qty = self.api.get_top_flop_pareto_data(self.valid_period['id'], metric='qty')

        for r in [res_sales, res_qty]:
            serialized = json.dumps(r)
            self.assertIsInstance(serialized, str)
            parsed = json.loads(serialized)
            self.assertEqual(parsed['success'], True)


class TestAdversarialGetTtnStockTracking(unittest.TestCase):
    """
    Adversarial verification of JsApi.get_ttn_stock_tracking(report_date, status_filter, search_query, period_id).
    Stress conditions:
    - report_date formats (ISO, slash, None, empty, future)
    - SQL injection attack vectors in search_query
    - extreme search_query sizes, unicode, null bytes
    - status_filter variants ('ALL', 'IN_STOCK', 'OUT_OF_STOCK', 'INVALID_FILTER', lowercase, mixed)
    - empty database handling
    """

    @classmethod
    def setUpClass(cls):
        cls.api = JsApi()

    def test_11_report_date_various_formats_and_fallbacks(self):
        """report_date must accept ISO, and gracefully fall back to latest available for slash/invalid dates."""
        # 1. Exact ISO date present in DB
        res_iso = self.api.get_ttn_stock_tracking(report_date='2026-08-31')
        self.assertTrue(res_iso.get('success'))
        self.assertEqual(res_iso.get('selected_date'), '2026-08-31')
        self.assertGreaterEqual(len(res_iso.get('items', [])), 1)

        # 2. Slash format or invalid date string: must fallback to latest available date without crashing
        res_slash = self.api.get_ttn_stock_tracking(report_date='31/08/2026')
        self.assertTrue(res_slash.get('success'))
        self.assertIsNotNone(res_slash.get('selected_date'))

        # 3. None, empty, 'ALL', 'null', 'undefined'
        for pseudo_null in [None, '', '   ', 'ALL', 'null', 'undefined']:
            res_null = self.api.get_ttn_stock_tracking(report_date=pseudo_null)
            self.assertTrue(res_null.get('success'))
            self.assertIsNotNone(res_null.get('selected_date'))

        # 4. Future non-existent date
        res_future = self.api.get_ttn_stock_tracking(report_date='2099-12-31')
        self.assertTrue(res_future.get('success'))
        self.assertIsNotNone(res_future.get('selected_date'))

    def test_12_sqli_resilience_in_search_query(self):
        """
        Adversarial SQL injection attempts in search_query must be safely parameterized.
        Attacks must not leak unauthorized records, produce SQLite syntax errors, or alter tables.
        """
        injection_vectors = [
            "' OR '1'='1",
            "'; DROP TABLE ttn_stock_history; --",
            "' UNION SELECT 1, 'hacked', 0, 0, 0, 0, 0, 'A', 'STATUS', 'CAT' --",
            '" OR ""="',
            "1' ORDER BY 1--",
            "admin' --",
            "test' OR 1=1/*",
            "'; VACUUM; --"
        ]

        for vector in injection_vectors:
            res = self.api.get_ttn_stock_tracking(search_query=vector)
            self.assertTrue(res.get('success'), f"Query failed on vector: {vector}")
            # Ensure table ttn_stock_history is not dropped
            conn = get_connection()
            try:
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) FROM ttn_stock_history")
                count = cur.fetchone()[0]
                self.assertGreater(count, 0, "ttn_stock_history table must remain intact after injection attempt")
            finally:
                conn.close()

            # Vector shouldn't match any legitimate item unless item name literally contains vector
            items = res.get('items', [])
            for it in items:
                self.assertTrue(
                    vector.lower() in it['name'].lower() or vector.lower() in it['plu'].lower(),
                    f"SQL injection leaked unrelated record: {it['name']}"
                )

    def test_13_extreme_limit_and_malformed_search_queries(self):
        """Extreme lengths, unicode, emojis, and special symbols in search_query."""
        standard_extreme_queries = [
            "A" * 1000,                                  # Large search string (1K chars)
            "🛒✨🔥 Indomie Telur Titan 🌟🎉",            # Emojis and multi-byte UTF-8
            "!@#$%^&*()_+=-`~[]{};':\",./<>?\\|",        # Special symbols
            "   \t\n   ",                                # Whitespace only
            "%_.*+?^$()[]{}|"                            # Regex & SQL LIKE metacharacters
        ]
        for q in standard_extreme_queries:
            res = self.api.get_ttn_stock_tracking(search_query=q)
            self.assertTrue(res.get('success'), f"Failed on extreme query: {q[:30]}...")

        # Extreme buffer stress (50K chars): SQLite triggers 'LIKE or GLOB pattern too complex'.
        # The API bridge must catch this and return clean structured JSON without crashing the process.
        res_overflow = self.api.get_ttn_stock_tracking(search_query="A" * 50000)
        self.assertFalse(res_overflow.get('success'))
        self.assertIn('pattern too complex', res_overflow.get('error', '').lower())
        self.assertIn('kpi', res_overflow)
        self.assertIn('items', res_overflow)

    def test_14_status_filter_stress(self):
        """Verify strict filtering for IN_STOCK, OUT_OF_STOCK, ALL, and invalid filter fallback."""
        # 1. IN_STOCK
        for f in ['IN_STOCK', 'AVAILABLE', 'TERSEDIA', 'in_stock', 'available']:
            res = self.api.get_ttn_stock_tracking(report_date='2026-08-31', status_filter=f)
            self.assertTrue(res.get('success'))
            items = res.get('items', [])
            for itm in items:
                self.assertFalse(itm['is_oos'], f"Item {itm['plu']} should not be OOS under {f}")
                self.assertGreater(itm['qty_stock'], 0.0)

        # 2. OUT_OF_STOCK
        for f in ['OUT_OF_STOCK', 'OOS', 'HABIS', 'KOSONG', 'oos', 'out_of_stock']:
            res = self.api.get_ttn_stock_tracking(report_date='2026-08-31', status_filter=f)
            self.assertTrue(res.get('success'))
            items = res.get('items', [])
            for itm in items:
                self.assertTrue(itm['is_oos'], f"Item {itm['plu']} should be marked is_oos under {f}")

        # 3. Invalid filter values: must fall back to returning data without throwing
        for bad_f in ['INVALID_FILTER', 'HACK_FILTER', 12345, None, '   ']:
            res = self.api.get_ttn_stock_tracking(report_date='2026-08-31', status_filter=bad_f)
            self.assertTrue(res.get('success'), f"Failed on bad status_filter: {bad_f}")


class TestAdversarialImportDailyParetoDialog(unittest.TestCase):
    """
    Adversarial verification of JsApi.import_daily_pareto_dialog(file_path).
    Stress conditions:
    - Non-existent file
    - Corrupted / 0-byte file
    - Locked file (WinError 32 simulation)
    - Excel file without TTN items
    - Headless environment without window
    """

    @classmethod
    def setUpClass(cls):
        cls.api = JsApi()
        cls.test_dir = tempfile.mkdtemp(prefix="test_adv_import_")

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir, ignore_errors=True)

    def test_15_import_non_existent_file(self):
        """Importing a non-existent file path must return clean error without crashing."""
        fake_path = os.path.join(self.test_dir, "non_existent_file_98765.xlsx")
        res = self.api.import_daily_pareto_dialog(file_path=fake_path)
        self.assertFalse(res.get('success'))
        self.assertIn("File tidak ditemukan", res.get('error', ''))

    def test_16_import_corrupted_zero_byte_file(self):
        """Importing a 0-byte file must be caught by pre-read or parser and return clean error."""
        zero_file = os.path.join(self.test_dir, "zero_bytes.xlsx")
        with open(zero_file, 'wb') as f:
            pass  # 0 bytes

        res = self.api.import_daily_pareto_dialog(file_path=zero_file)
        self.assertFalse(res.get('success'))
        self.assertIn('error', res)

    def test_17_import_corrupted_garbage_bytes_file(self):
        """Importing a file with random non-Excel binary junk must return clean error."""
        junk_file = os.path.join(self.test_dir, "garbage_data.xlsx")
        with open(junk_file, 'wb') as f:
            f.write(os.urandom(2048))

        res = self.api.import_daily_pareto_dialog(file_path=junk_file)
        self.assertFalse(res.get('success'))
        self.assertIn('error', res)

    def test_18_import_locked_file_winerror32_simulation(self):
        """
        Simulate WinError 32 (file currently locked in exclusive mode by Microsoft Excel).
        import_daily_pareto_dialog must catch PermissionError and return is_locked=True.
        """
        test_file = os.path.join(self.test_dir, "locked_excel.xlsx")
        with open(test_file, 'wb') as f:
            f.write(b"PK\x03\x04test_content")

        # Mock open() on test_file to simulate Windows sharing violation (WinError 32)
        real_open = open

        def mocked_open(path, mode='r', *args, **kwargs):
            if os.path.abspath(str(path)) == os.path.abspath(test_file):
                raise PermissionError(13, "The process cannot access the file because it is being used by another process", test_file, 32)
            return real_open(path, mode, *args, **kwargs)

        with patch('builtins.open', side_effect=mocked_open):
            res = self.api.import_daily_pareto_dialog(file_path=test_file)
            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True on WinError 32 simulation, got: {res}")
            self.assertIn("sedang dibuka di microsoft excel", res.get('error', '').lower())

    def test_19_import_excel_without_ttn_items(self):
        """
        Importing a valid daily stock Excel file containing items, but NONE matching TTN criteria (no '74*', no 'TITAN*').
        Must return success=True, ttn_count=0, saved_count=0 without error.
        """
        non_ttn_file = os.path.join(self.test_dir, "non_ttn_daily_stock.xlsx")
        
        # Build valid LPP stock report with openpyxl (Gate 2 LPP signature)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Sheet1"
        ws.append(["TITAN EKSEKUTIF MART"])
        ws.append(["LAPORAN POSISI PERSEDIAAN"])
        ws.append(["PERIODE S/D : 15-09-2026"])
        ws.append([])
        ws.append(['', 'No', 'PLU', 'Nama Barang'] + [''] * 9 + ['Sales'] + [''] * 7 + ['Saldo Akhir'])

        # Add 5 regular supermarket items (non-TTN)
        for i in range(1, 6):
            row = [''] * 25
            row[1] = i
            row[3] = f"10000{i}0 - SABUN MANDI WANGI {i}"
            row[13] = float(10 * i)
            row[21] = float(20 * i)
            ws.append(row)
        wb.save(non_ttn_file)
        wb.close()

        res = self.api.import_daily_pareto_dialog(file_path=non_ttn_file)
        self.assertTrue(res.get('success'), f"Import failed: {res}")
        self.assertEqual(res.get('ttn_count'), 0, "Expected exactly 0 TTN items")
        self.assertEqual(res.get('saved_count'), 0, "Expected exactly 0 saved TTN items")
        self.assertGreater(res.get('total_items', 0), 0)

    def test_20_import_headless_without_window_and_no_path(self):
        """Calling import_daily_pareto_dialog() with no file_path and no _window must return clean error."""
        headless_api = JsApi()
        headless_api._window = None

        res = headless_api.import_daily_pareto_dialog(file_path=None)
        self.assertFalse(res.get('success'))
        self.assertIn("belum siap", res.get('error', '').lower())


class TestAdversarialExportTtnStockExcel(unittest.TestCase):
    """
    Adversarial verification of JsApi.export_ttn_stock_excel(report_date, save_path).
    Stress conditions:
    - Successful export: workbook valid, columns and KPI cards present
    - Export to invalid / read-only path
    - Deterministic wb.close() execution in finally block
    - Locked export target file (WinError 32)
    - Export when no TTN data exists
    """

    @classmethod
    def setUpClass(cls):
        cls.api = JsApi()
        cls.test_dir = tempfile.mkdtemp(prefix="test_adv_export_")

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(cls.test_dir):
            shutil.rmtree(cls.test_dir, ignore_errors=True)

    def test_21_export_valid_excel_content_and_styling(self):
        """Exporting TTN stock to a valid destination creates a properly formatted .xlsx workbook."""
        out_path = os.path.join(self.test_dir, "export_ttn_test.xlsx")
        res = self.api.export_ttn_stock_excel(report_date='2026-08-31', save_path=out_path)
        
        self.assertTrue(res.get('success'), f"Export failed: {res}")
        self.assertTrue(os.path.exists(out_path))
        self.assertGreater(os.path.getsize(out_path), 1000)

        # Inspect generated workbook with openpyxl
        wb = openpyxl.load_workbook(out_path)
        self.assertIn("Stok TTN", wb.sheetnames)
        ws = wb["Stok TTN"]

        # Check title and KPI card headers
        self.assertIn("LAPORAN PELACAKAN STOK BARANG TTN", str(ws["A1"].value))
        self.assertEqual(ws["A4"].value, "TOTAL SKU TTN")
        self.assertEqual(ws["B4"].value, "STOK TERSEDIA")
        self.assertEqual(ws["C4"].value, "STOK HABIS (OOS)")

        # Check table headers on row 7
        headers = [ws.cell(row=7, column=col).value for col in range(1, 12)]
        self.assertIn("Kode PLU", headers)
        self.assertIn("Nama Barang TTN", headers)
        self.assertIn("Status Stok", headers)
        self.assertIn("Sisa Stok", headers)

        wb.close()

    def test_22_export_to_invalid_path(self):
        """Exporting to an invalid system path (e.g. non-existent drive or illegal characters) returns clean error."""
        # Non-existent drive Z: or illegal null-char path
        invalid_path = "Z:\\non_existent_mount_99999\\ttn_export.xlsx"
        res = self.api.export_ttn_stock_excel(report_date='2026-08-31', save_path=invalid_path)
        self.assertFalse(res.get('success'))
        self.assertIn('error', res)

    def test_23_export_file_handle_cleanly_closed_on_failure(self):
        """
        Verify that even if an exception occurs during wb.save(), wb.close() is deterministically
        called in the try...finally block.
        """
        out_path = os.path.join(self.test_dir, "fail_export.xlsx")
        
        # Patch openpyxl.Workbook.save to raise an OSError
        with patch.object(openpyxl.Workbook, 'save', side_effect=OSError("Disk write error")):
            with patch.object(openpyxl.Workbook, 'close') as mock_close:
                res = self.api.export_ttn_stock_excel(report_date='2026-08-31', save_path=out_path)
                self.assertFalse(res.get('success'))
                self.assertIn("Disk write error", res.get('error', ''))
                # Assert wb.close() was executed in finally block
                self.assertTrue(mock_close.called, "wb.close() MUST be called in finally block on failure")

    def test_24_export_locked_file_winerror32(self):
        """If destination Excel file is open/locked in another process, return is_locked=True."""
        locked_path = os.path.join(self.test_dir, "locked_target.xlsx")
        
        with patch.object(openpyxl.Workbook, 'save', side_effect=PermissionError(13, "Permission denied", locked_path, 32)):
            res = self.api.export_ttn_stock_excel(report_date='2026-08-31', save_path=locked_path)
            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di microsoft excel", res.get('error', '').lower())

    def test_25_export_no_ttn_data_handling(self):
        """Exporting with a report_date that yields 0 items returns clean error."""
        # Query with non-existent report_date when DB has no items for that date
        with patch.object(JsApi, 'get_ttn_stock_tracking', return_value={'success': True, 'items': []}):
            res = self.api.export_ttn_stock_excel(report_date='2010-01-01', save_path=os.path.join(self.test_dir, "empty.xlsx"))
            self.assertFalse(res.get('success'))
            self.assertIn("Tidak ada data barang TTN untuk diekspor", res.get('error', ''))


class TestAdversarialProductionDbImmutability(unittest.TestCase):
    """
    CRITICAL INVARIANT TEST:
    Verifies that the production database `data/pareto_store.db` remained 100% untouched
    across all adversarial attacks and stress operations.
    """

    def test_26_production_db_sha256_invariant(self):
        """Assert production database SHA-256 is strictly identical to initial hash."""
        current_hash = _compute_sha256(_prod_db_path)
        self.assertIsNotNone(current_hash)
        self.assertEqual(
            current_hash,
            _initial_prod_db_hash,
            f"MUTATION DETECTED: Production DB hash changed from {_initial_prod_db_hash} to {current_hash}!"
        )


if __name__ == '__main__':
    unittest.main()
