"""
Adversarial Stress Test Suite: Milestone 4
Focus: Slicing Boundary Invariants & Windows File Lock Contention.

Targets:
1. `calculate_top_flop_pareto` in `src/pareto_engine.py`:
   - Matrix of edge dataset sizes: N in {0, 1, 2, 3, 50, 99, 100, 101, 198, 3235}
   - Matrix of target totals: {0, 1, 2, 50, 99, 100, 101, 500, -1, -100}
   - Boundary requests: top_n=0, flop_n=0, top_n > N, flop_n > N
   - Degenerate inputs: 100% identical values, 0 sales, negative qty/sales, NaNs, infinities, ties
   - Core mathematical invariant: set(top_df['plu']).isdisjoint(set(flop_df['plu']))
2. File Lock Contention Simulation:
   - `upload_excel_dialog` / `upload_pb_session_dialog`
   - `export_pareto_excel` / `export_ttn_stock_excel` / `export_recap_excel` / `export_pb_excel`
   - `parse_excel_file`
   - `_is_file_lock_exception` resilience
"""

import os
import sys
import ctypes
import hashlib
import tempfile
import shutil
import unittest
from unittest.mock import MagicMock
import numpy as np
import pandas as pd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.database import set_db_path, init_db, get_all_periods
from src.pareto_engine import calculate_top_flop_pareto
from src.parser import parse_excel_file
from src.api import JsApi, _is_file_lock_exception

PROD_DB_PATH = os.path.join(PROJECT_ROOT, 'data', 'pareto_store.db')

_module_temp_dir = None
_module_old_db = None
_initial_db_hash = None
_initial_db_size = None


def _calc_file_hash(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def setUpModule():
    """Module-level hermetic isolation."""
    global _module_temp_dir, _module_old_db, _initial_db_hash, _initial_db_size
    _initial_db_hash = _calc_file_hash(PROD_DB_PATH)
    _initial_db_size = os.path.getsize(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else 0
    _module_old_db = os.environ.get('PARETO_DB_PATH')
    _module_temp_dir = tempfile.mkdtemp(prefix="test_adv_m4_lock_")
    isolated_db = os.path.join(_module_temp_dir, 'isolated_test.db')
    
    if os.path.exists(PROD_DB_PATH):
        shutil.copyfile(PROD_DB_PATH, isolated_db)
        
    set_db_path(isolated_db)
    init_db()


def tearDownModule():
    """Module-level cleanup and immutability verification."""
    global _module_temp_dir, _module_old_db, _initial_db_hash, _initial_db_size
    set_db_path(_module_old_db)
    if _module_temp_dir and os.path.exists(_module_temp_dir):
        shutil.rmtree(_module_temp_dir, ignore_errors=True)

    if _initial_db_hash is not None:
        final_hash = _calc_file_hash(PROD_DB_PATH)
        final_size = os.path.getsize(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else 0
        if final_hash != _initial_db_hash or final_size != _initial_db_size:
            raise AssertionError(
                f"CRITICAL: data/pareto_store.db integrity violated during test run! "
                f"Expected: {_initial_db_hash} ({_initial_db_size}b), Actual: {final_hash} ({final_size}b)"
            )


class TestAdversarialSlicingMatrix(unittest.TestCase):
    """
    Stress-testing the slicing engine across full matrix of dataset sizes and target totals.
    """

    def _generate_dataset(self, n, seed=42):
        """Generates a clean synthetic dataset with n items having distinct PLUs."""
        if n == 0:
            return pd.DataFrame(columns=['plu', 'name', 'sales_amount', 'qty_sold', 'unit_price', 'qty_stock', 'pareto_class'])
        rng = np.random.RandomState(seed)
        sales = rng.uniform(100.0, 5000000.0, size=n)
        sales[::-1].sort()
        items = []
        for i in range(n):
            items.append({
                'plu': f'{1000000 + i}',
                'name': f'BARANG_TEST_{i:04d}',
                'sales_amount': float(sales[i]),
                'qty_sold': float(rng.randint(1, 100)),
                'unit_price': float(rng.choice([5000, 10000, 25000])),
                'qty_stock': float(rng.randint(0, 50)),
                'pareto_class': 'A' if i < int(n * 0.2) else ('B' if i < int(n * 0.5) else 'C')
            })
        return pd.DataFrame(items)

    def test_adv_01_matrix_dataset_sizes_and_target_totals(self):
        """
        Matrix stress test for N in {0, 1, 2, 3, 50, 99, 100, 101, 198, 3235}
        against target totals {0, 1, 2, 50, 99, 100, 101, 500, -1, -100}.
        In ALL cases:
        1. set(top['plu']).isdisjoint(set(flop['plu'])) MUST be True.
        2. rank is strictly continuous 1..len(res).
        3. No negative slicing crashes or index out of range.
        """
        n_sizes = [0, 1, 2, 3, 50, 99, 100, 101, 198, 3235]
        target_pairs = [
            (0, 0),    # target 0
            (1, 0),    # target 1 (top only)
            (0, 1),    # target 1 (flop only)
            (1, 1),    # target 2
            (25, 25),  # target 50
            (50, 49),  # target 99
            (50, 50),  # target 100 (standard Top 50 / Flop 50)
            (50, 51),  # target 101
            (250, 250),# target 500
            (-1, -1),  # target -2 (negative)
            (-100, -100), # target -200 (negative)
            (0, -1),   # target -1
            (-1, 0),   # target -1
        ]

        for n in n_sizes:
            df = self._generate_dataset(n, seed=n + 17)
            for top_n, flop_n in target_pairs:
                with self.subTest(n=n, top_n=top_n, flop_n=flop_n):
                    res = calculate_top_flop_pareto(df, metric='sales', top_n=top_n, flop_n=flop_n)
                    
                    eff_top = max(0, int(top_n))
                    eff_flop = max(0, int(flop_n))
                    target_total = eff_top + eff_flop

                    # Invariant: schema integrity
                    for col in ['rank', 'performance_group', 'perf_rank', 'perf_badge']:
                        self.assertIn(col, res.columns, f"Missing {col} in N={n}, top={top_n}, flop={flop_n}")

                    top_df = res[res['performance_group'] == 'TOP_50']
                    flop_df = res[res['performance_group'] == 'FLOP_50']

                    # Invariant 1: Mathematical Disjointness
                    self.assertTrue(
                        set(top_df['plu']).isdisjoint(set(flop_df['plu'])),
                        f"Disjoint invariant violated for N={n}, top_n={top_n}, flop_n={flop_n}!"
                    )

                    # Invariant 2: Total count checks
                    if target_total == 0 or n == 0:
                        self.assertEqual(len(res), 0)
                        self.assertEqual(len(top_df), 0)
                        self.assertEqual(len(flop_df), 0)
                    elif n <= target_total:
                        # Proportional split partitions all items
                        self.assertEqual(len(res), n, f"Expected exactly {n} items for N={n} <= target={target_total}")
                        self.assertEqual(len(top_df) + len(flop_df), n)
                    else:
                        # Full dataset with enough items for both slices
                        self.assertEqual(len(top_df), eff_top)
                        self.assertEqual(len(flop_df), eff_flop)
                        self.assertEqual(len(res), eff_top + eff_flop)

                    # Invariant 3: Rank continuity
                    if len(res) > 0:
                        self.assertEqual(res['rank'].tolist(), list(range(1, len(res) + 1)))
                        if len(top_df) > 0:
                            self.assertEqual(top_df['perf_rank'].tolist(), list(range(1, len(top_df) + 1)))
                        if len(flop_df) > 0:
                            self.assertEqual(flop_df['perf_rank'].tolist(), list(range(1, len(flop_df) + 1)))

    def test_adv_02_oversized_requests_top_greater_than_n(self):
        """When top_n > N and flop_n > N (e.g. top_n=50, flop_n=50 on N=3)."""
        df3 = self._generate_dataset(3)
        res = calculate_top_flop_pareto(df3, metric='sales', top_n=50, flop_n=50)
        
        self.assertEqual(len(res), 3, "Must return exactly all 3 items without duplication")
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        
        self.assertEqual(len(top_df), 2, "Proportional split 3 * 50 / 100 + 0.5 = 2")
        self.assertEqual(len(flop_df), 1, "Remaining 3 - 2 = 1")
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_adv_03_zero_requests_and_negative_parameters(self):
        """Top_n=0, flop_n=0, negative values."""
        df = self._generate_dataset(100)
        
        # top_n=0, flop_n=50
        res1 = calculate_top_flop_pareto(df, top_n=0, flop_n=50)
        self.assertEqual(len(res1), 50)
        self.assertEqual(len(res1[res1['performance_group'] == 'TOP_50']), 0)
        self.assertEqual(len(res1[res1['performance_group'] == 'FLOP_50']), 50)
        self.assertEqual(res1.iloc[0]['perf_badge'], 'Flop #1')

        # top_n=50, flop_n=0
        res2 = calculate_top_flop_pareto(df, top_n=50, flop_n=0)
        self.assertEqual(len(res2), 50)
        self.assertEqual(len(res2[res2['performance_group'] == 'TOP_50']), 50)
        self.assertEqual(len(res2[res2['performance_group'] == 'FLOP_50']), 0)
        self.assertEqual(res2.iloc[0]['perf_badge'], 'Top #1')

        # top_n=0, flop_n=0
        res3 = calculate_top_flop_pareto(df, top_n=0, flop_n=0)
        self.assertEqual(len(res3), 0)

        # negative top_n and flop_n
        res4 = calculate_top_flop_pareto(df, top_n=-50, flop_n=-50)
        self.assertEqual(len(res4), 0)


class TestAdversarialDataDistributions(unittest.TestCase):
    """
    Stress-testing degenerate numerical edge cases:
    - 100% identical values
    - 0 sales values everywhere
    - Negative quantities / returns
    - NaNs and Infinities
    - Ties in sales, qty, and name
    """

    def test_adv_04_identical_values_deterministic_tie_breaker(self):
        """100 items with 100% identical sales, qty, price, stock, and name."""
        items = []
        for i in range(100):
            items.append({
                'plu': f'{200000 + i}',
                'name': 'IDENTICAL PRODUCT NAME',
                'sales_amount': 50000.0,
                'qty_sold': 10.0,
                'unit_price': 5000.0,
                'qty_stock': 20.0,
                'pareto_class': 'A'
            })
        df = pd.DataFrame(items)

        res = calculate_top_flop_pareto(df, metric='sales', top_n=50, flop_n=50)
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']

        self.assertEqual(len(res), 100)
        self.assertEqual(len(top_df), 50)
        self.assertEqual(len(flop_df), 50)
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

        # Tie-breaker cascade must sort deterministically by plu ASC when sales, qty, and name are identical
        top_plus = top_df['plu'].tolist()
        expected_top_plus = [f'{200000 + i}' for i in range(50)]
        self.assertEqual(top_plus, expected_top_plus)

    def test_adv_05_all_zero_sales(self):
        """150 items all having 0.0 sales."""
        items = []
        for i in range(150):
            items.append({
                'plu': f'{300000 + i}',
                'name': f'ZERO SALES ITEM {i:03d}',
                'sales_amount': 0.0,
                'qty_sold': float(i),
                'pareto_class': 'C'
            })
        df = pd.DataFrame(items)
        res = calculate_top_flop_pareto(df, metric='sales', top_n=50, flop_n=50)

        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']

        self.assertEqual(len(top_df), 50)
        self.assertEqual(len(flop_df), 50)
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_adv_06_negative_sales_and_quantities(self):
        """Negative sales and quantities representing returns / chargebacks."""
        items = []
        for i in range(120):
            sales = 100000.0 - (i * 2000.0)  # Goes from +100k down to -138k
            qty = 100.0 - (i * 2.0)           # Goes from +100 down to -138
            items.append({
                'plu': f'{400000 + i}',
                'name': f'ITEM {i:03d}',
                'sales_amount': sales,
                'qty_sold': qty,
                'pareto_class': 'C'
            })
        df = pd.DataFrame(items)
        res = calculate_top_flop_pareto(df, metric='sales', top_n=50, flop_n=50)

        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']

        self.assertEqual(len(top_df), 50)
        self.assertEqual(len(flop_df), 50)
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

        # All negative items must end up in FLOP_50
        min_top_sales = top_df['sales_amount'].min()
        max_flop_sales = flop_df['sales_amount'].max()
        self.assertGreaterEqual(min_top_sales, max_flop_sales)
        self.assertLess(flop_df.iloc[-1]['sales_amount'], 0.0)

    def test_adv_07_nans_infinities_and_type_coercion(self):
        """Adversarial values: NaNs, +inf, -inf, string formatted numbers, None values."""
        df = pd.DataFrame([
            {'plu': 'PLU_INF', 'name': 'Item Pos Inf', 'sales_amount': np.inf, 'qty_sold': 100.0},
            {'plu': 'PLU_NAN', 'name': 'Item NaN', 'sales_amount': np.nan, 'qty_sold': np.nan},
            {'plu': 'PLU_NEG_INF', 'name': 'Item Neg Inf', 'sales_amount': -np.inf, 'qty_sold': 5.0},
            {'plu': 'PLU_STR', 'name': 'Item Comma String', 'sales_amount': '1,250,000.00', 'qty_sold': '50'},
            {'plu': 'PLU_NONE', 'name': None, 'sales_amount': None, 'qty_sold': None},
            {'plu': 12345.0, 'name': 'Item Float PLU', 'sales_amount': 50000.0, 'qty_sold': 10.0},
        ])

        res = calculate_top_flop_pareto(df, metric='sales', top_n=3, flop_n=3)
        self.assertEqual(len(res), 6)
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']

        self.assertEqual(len(top_df), 3)
        self.assertEqual(len(flop_df), 3)
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

        # PLU float must be sanitized from '12345.0' to '12345'
        self.assertIn('12345', res['plu'].tolist())
        self.assertNotIn('12345.0', res['plu'].tolist())

        # Pos Inf must be at the very top (Top #1)
        self.assertEqual(res.iloc[0]['plu'], 'PLU_INF')
        self.assertEqual(res.iloc[0]['perf_badge'], 'Top #1')

        # Neg Inf must be in FLOP_50
        self.assertIn('PLU_NEG_INF', flop_df['plu'].tolist())


class TestAdversarialFileLockContention(unittest.TestCase):
    """
    Empirically test Windows file lock contention handling across all API dialogs and endpoints.
    Uses kernel32 CreateFileW to lock file handles, asserting that _is_file_lock_exception
    catches the lock and returns a graceful JSON response without crashing.
    """

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_adv_lock_contention_")
        self.mock_window = MagicMock()
        self.api = JsApi(window=self.mock_window)

    def tearDown(self):
        if os.path.exists(self.temp_dir):
            shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _create_locked_file(self, suffix='.xlsx', content=b'excel mock content'):
        """Creates a file on disk and locks it exclusively via Windows kernel32."""
        path = os.path.join(self.temp_dir, f'locked_file_{os.getpid()}_{id(self)}{suffix}')
        with open(path, 'wb') as f:
            f.write(content)

        GENERIC_READ = 0x80000000
        GENERIC_WRITE = 0x40000000
        FILE_SHARE_NONE = 0
        OPEN_EXISTING = 3
        FILE_ATTRIBUTE_NORMAL = 0x80

        handle = ctypes.windll.kernel32.CreateFileW(
            path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_NONE,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None
        )
        if handle == -1 or handle == 0xFFFFFFFFFFFFFFFF:
            err = ctypes.GetLastError()
            raise OSError(f"Failed to acquire exclusive Windows lock on {path}: error {err}")

        return path, handle

    def _unlock_file(self, handle):
        """Releases the Windows kernel32 file lock."""
        ctypes.windll.kernel32.CloseHandle(handle)

    def test_adv_08_upload_excel_dialog_under_file_lock(self):
        """Simulate upload_excel_dialog when the user selected an Excel file currently open in Excel."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            self.mock_window.create_file_dialog.return_value = locked_path
            res = self.api.upload_excel_dialog()

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_09_upload_pb_session_dialog_under_file_lock(self):
        """Simulate upload_pb_session_dialog when the stock report file is currently open in Excel."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            self.mock_window.create_file_dialog.return_value = locked_path
            res = self.api.upload_pb_session_dialog()

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_10_export_pareto_excel_under_destination_lock(self):
        """Simulate export_pareto_excel when the target destination file is currently open in Excel."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            self.mock_window.create_file_dialog.return_value = locked_path
            periods = get_all_periods()
            pid = periods[0]['id'] if periods else 1

            res = self.api.export_pareto_excel(period_id=pid)

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_11_export_ttn_stock_excel_under_destination_lock(self):
        """Simulate export_ttn_stock_excel when the target destination file is currently open in Excel."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            # Test direct save_path argument
            res = self.api.export_ttn_stock_excel(save_path=locked_path)

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_12_export_recap_excel_under_destination_lock(self):
        """Simulate export_recap_excel when the target destination file is locked."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            self.mock_window.create_file_dialog.return_value = locked_path
            periods = get_all_periods()
            s_id = periods[0]['id'] if len(periods) > 0 else 1
            e_id = periods[-1]['id'] if len(periods) > 1 else s_id

            res = self.api.export_recap_excel(start_period_id=s_id, end_period_id=e_id)

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_13_export_pb_excel_under_destination_lock(self):
        """Simulate export_pb_excel when the target destination file is locked."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            self.mock_window.create_file_dialog.return_value = locked_path
            res = self.api.export_pb_excel()

            self.assertFalse(res.get('success'))
            self.assertTrue(res.get('is_locked'), f"Expected is_locked=True, got: {res}")
            self.assertIn("sedang dibuka di Microsoft Excel", res.get('error', ''))
        finally:
            self._unlock_file(handle)

    def test_adv_14_parser_excel_file_direct_under_file_lock(self):
        """Directly call parse_excel_file on a locked file; must raise user-friendly PermissionError."""
        locked_path, handle = self._create_locked_file('.xlsx')
        try:
            with self.assertRaises(PermissionError) as ctx:
                parse_excel_file(locked_path, mode='stock')
            self.assertIn("sedang dibuka di Microsoft Excel", str(ctx.exception))
        finally:
            self._unlock_file(handle)

    def test_adv_15_is_file_lock_exception_helper_coverage(self):
        """Assert _is_file_lock_exception correctly matches various OS and Windows locking exceptions."""
        self.assertTrue(_is_file_lock_exception(PermissionError("Permission denied: 'test.xlsx'")))
        self.assertTrue(_is_file_lock_exception(OSError("[WinError 32] The process cannot access the file because it is being used by another process")))
        self.assertTrue(_is_file_lock_exception(Exception("Sharing violation on test.xlsx")))
        self.assertTrue(_is_file_lock_exception(RuntimeError("File used by another process")))
        self.assertFalse(_is_file_lock_exception(ValueError("Invalid Excel file structure")))
        self.assertFalse(_is_file_lock_exception(FileNotFoundError("No such file or directory")))


if __name__ == '__main__':
    unittest.main()
