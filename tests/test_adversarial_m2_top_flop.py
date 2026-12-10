"""
Adversarial and Empirical Stress Test Suite for Milestone 2:
Top 50 & Flop 50 Dual Metric Engine & API Bridge.

Targets:
- calculate_top_flop_pareto in src/pareto_engine.py
- API contract integration in src/api.py

Verifies:
1. Determinism on identical metrics across 200 items under randomized shuffles.
2. Boundary dataset sizes: N in {0, 1, 2, 49, 50, 51, 99, 100, 101, 10000}.
3. Strict zero-overlap guarantee: set(top['plu']) & set(flop['plu']) == set().
4. Continuous rank integrity: df['rank'] is strictly 1..len(df) with no gaps.
5. Extreme data types: formatted commas, NaN, None, scientific notation, negative sales, zero sales.
6. Robustness under input column reordering, missing columns, and index corruption.
7. Flop sort modes ('desc' and 'asc').
8. Production database immutability.
"""

import os
import sys
import unittest
import hashlib
import random
import time
import tempfile
import pandas as pd
import numpy as np

# Ensure root in sys.path
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.pareto_engine import calculate_top_flop_pareto
from src.api import JsApi
import src.database as db_module

_module_temp_dir = None
_module_old_db = None
_initial_db_hash = None
_prod_db_path = os.path.join(PROJECT_ROOT, 'data', 'pareto_store.db')


def _get_file_hash(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def setUpModule():
    """Module-level hermetic isolation: redirect DB to temp file so production DB is untouched."""
    global _module_temp_dir, _module_old_db, _initial_db_hash
    _initial_db_hash = _get_file_hash(_prod_db_path)
    _module_old_db = os.environ.get('PARETO_DB_PATH')
    _module_temp_dir = tempfile.mkdtemp(prefix="test_adv_m2_tf_")
    isolated_db = os.path.join(_module_temp_dir, 'isolated_test.db')
    db_module.set_db_path(isolated_db)


def tearDownModule():
    """Module-level cleanup: restore DB path and verify production DB remained 100% untouched."""
    global _module_temp_dir, _module_old_db, _initial_db_hash
    db_module.set_db_path(_module_old_db)
    if _module_temp_dir and os.path.exists(_module_temp_dir):
        import shutil
        shutil.rmtree(_module_temp_dir, ignore_errors=True)

    final_hash = _get_file_hash(_prod_db_path)
    if _initial_db_hash is not None and final_hash != _initial_db_hash:
        raise AssertionError(
            f"CRITICAL: data/pareto_store.db was modified during test run! "
            f"Before: {_initial_db_hash}, After: {final_hash}"
        )


class TestAdversarialM2TopFlop(unittest.TestCase):

    # =========================================================================
    # 1. IDENTICAL METRICS & SHUFFLE STABILITY (DETERMINISM STRESS)
    # =========================================================================

    def test_01_identical_metrics_200_items_50_shuffles_deterministic(self):
        """
        Stress test: 200 items with identical primary and secondary metrics.
        Randomize input row ordering 50 times with random seeds.
        Verify: Every single run produces 100% bit-for-bit identical PLU ordering.
        """
        items = []
        for i in range(200):
            items.append({
                'plu': f'PLU_{i:04d}',
                'name': f'PRODUCT {chr(65 + (i % 26))} {i:03d}',
                'sales_amount': 5000000.0,
                'qty_sold': 100.0,
                'pareto_class': 'B'
            })
        base_df = pd.DataFrame(items)

        # Baseline run
        baseline_res = calculate_top_flop_pareto(base_df, metric='sales')
        baseline_plus = baseline_res['plu'].tolist()
        baseline_ranks = baseline_res['rank'].tolist()

        self.assertEqual(len(baseline_res), 100)
        self.assertEqual(baseline_ranks, list(range(1, 101)))

        # 50 random permutations
        rng = random.Random(42)
        for trial in range(50):
            shuffled_indices = list(range(200))
            rng.shuffle(shuffled_indices)
            shuffled_df = base_df.iloc[shuffled_indices].copy()

            trial_res = calculate_top_flop_pareto(shuffled_df, metric='sales')
            trial_plus = trial_res['plu'].tolist()

            self.assertEqual(
                trial_plus, baseline_plus,
                f"Determinism failed at trial {trial}! Primary/secondary/name tie-breaker was unstable."
            )

    def test_02_identical_metrics_and_identical_names_plu_fallback_stability(self):
        """
        Stress test: 200 items with identical sales, identical qty, AND identical product name.
        Tie-breaking must fall back to PLU ASC. Shuffling 50 times must be 100% deterministic.
        """
        items = []
        for i in range(200):
            items.append({
                'plu': f'{1000 + i}',
                'name': 'SAME ITEM NAME ALL AROUND',
                'sales_amount': 1000.0,
                'qty_sold': 10.0,
                'pareto_class': 'C'
            })
        base_df = pd.DataFrame(items)

        baseline_res = calculate_top_flop_pareto(base_df, metric='qty')
        baseline_plus = baseline_res['plu'].tolist()

        rng = random.Random(1337)
        for trial in range(50):
            shuffled_indices = list(range(200))
            rng.shuffle(shuffled_indices)
            shuffled_df = base_df.iloc[shuffled_indices].copy()

            trial_res = calculate_top_flop_pareto(shuffled_df, metric='qty')
            self.assertEqual(
                trial_res['plu'].tolist(), baseline_plus,
                f"PLU fallback tie-break failed determinism at trial {trial}!"
            )

    def test_03_zero_sales_and_zero_qty_200_items_stability(self):
        """
        Stress test: All 200 items have exactly 0 sales and 0 qty.
        Verify deterministic partition and valid rank assignment.
        """
        items = [{'plu': f'Z_{i:03d}', 'name': f'DEAD_STOCK_{i:03d}', 'sales_amount': 0.0, 'qty_sold': 0.0} for i in range(200)]
        base_df = pd.DataFrame(items)

        res_sales = calculate_top_flop_pareto(base_df, metric='sales')
        res_qty = calculate_top_flop_pareto(base_df, metric='qty')

        self.assertEqual(len(res_sales), 100)
        self.assertEqual(len(res_qty), 100)
        self.assertEqual(res_sales['rank'].tolist(), list(range(1, 101)))
        self.assertEqual(res_qty['rank'].tolist(), list(range(1, 101)))

        top_plus = set(res_sales[res_sales['performance_group'] == 'TOP_50']['plu'])
        flop_plus = set(res_sales[res_sales['performance_group'] == 'FLOP_50']['plu'])
        self.assertEqual(top_plus & flop_plus, set(), "Zero overlap violated on dead stock items!")

    # =========================================================================
    # 2. BOUNDARY DATASET SIZES (0, 1, 2, 49, 50, 51, 99, 100, 101, 10,000)
    # =========================================================================

    def _generate_dataset(self, n):
        items = []
        for i in range(n):
            items.append({
                'plu': f'SKU_{i+1:05d}',
                'name': f'Product Item {i+1}',
                'sales_amount': float((n - i) * 1000),
                'qty_sold': float((n - i) * 2),
                'pareto_class': 'A' if i < n * 0.2 else ('B' if i < n * 0.5 else 'C')
            })
        return pd.DataFrame(items)

    def test_04_boundary_dataset_sizes_and_zero_overlap(self):
        """
        Test exact boundary dataset sizes:
        N in [0, 1, 2, 49, 50, 51, 99, 100, 101, 10000].
        Verify:
        - Output row count
        - Continuous rank integrity (strictly 1..len(df))
        - Zero overlap: set(top['plu']) & set(flop['plu']) == set()
        - Monotonic rank numbers
        """
        boundary_sizes = [0, 1, 2, 49, 50, 51, 99, 100, 101, 10000]

        for n in boundary_sizes:
            for metric in ['sales', 'qty']:
                with self.subTest(n=n, metric=metric):
                    df = self._generate_dataset(n)
                    start_time = time.time()
                    res = calculate_top_flop_pareto(df, metric=metric)
                    elapsed = time.time() - start_time

                    if n == 0:
                        self.assertEqual(len(res), 0)
                        self.assertIn('rank', res.columns)
                        self.assertIn('performance_group', res.columns)
                        continue

                    # Performance check: 10,000 items should take < 1.0s
                    if n == 10000:
                        self.assertLess(elapsed, 1.0, f"Performance issue: N=10000 took {elapsed:.2f}s")

                    # Expected row count
                    expected_rows = n if n <= 100 else 100
                    self.assertEqual(len(res), expected_rows, f"Failed row count for N={n}")

                    # Continuous rank integrity
                    self.assertEqual(
                        res['rank'].tolist(), list(range(1, expected_rows + 1)),
                        f"Rank integrity gap for N={n}: got {res['rank'].tolist()[:5]}..."
                    )

                    # Performance groups and Zero Overlap
                    top_df = res[res['performance_group'] == 'TOP_50']
                    flop_df = res[res['performance_group'] == 'FLOP_50']

                    top_plus = set(top_df['plu'])
                    flop_plus = set(flop_df['plu'])

                    # Disjoint set verification
                    overlap = top_plus & flop_plus
                    self.assertEqual(
                        overlap, set(),
                        f"Overlap detected for N={n}! Overlapping PLUs: {overlap}"
                    )

                    # Group count verification
                    self.assertEqual(len(top_df) + len(flop_df), expected_rows)

                    # Verify perf_rank monotonicity within each group
                    if len(top_df) > 0:
                        self.assertEqual(top_df['perf_rank'].tolist(), list(range(1, len(top_df) + 1)))
                        self.assertEqual(top_df['perf_badge'].iloc[0], 'Top #1')
                        self.assertEqual(top_df['perf_badge'].iloc[-1], f'Top #{len(top_df)}')

                    if len(flop_df) > 0:
                        self.assertEqual(flop_df['perf_rank'].tolist(), list(range(1, len(flop_df) + 1)))
                        self.assertEqual(flop_df['perf_badge'].iloc[0], 'Flop #1')
                        self.assertEqual(flop_df['perf_badge'].iloc[-1], f'Flop #{len(flop_df)}')

    def test_05_boundary_subsets_correctness_n_101_and_n_10000(self):
        """
        Verify that for N > 100, the top 50 rows really are the top 50 items,
        and the flop 50 rows really are the lowest 50 items.
        """
        for n in [101, 10000]:
            df = self._generate_dataset(n)
            res = calculate_top_flop_pareto(df, metric='sales', flop_sort='desc')

            top_df = res[res['performance_group'] == 'TOP_50']
            flop_df = res[res['performance_group'] == 'FLOP_50']

            self.assertEqual(len(top_df), 50)
            self.assertEqual(len(flop_df), 50)

            # In our generator, SKU_00001 has highest sales, SKU_n has lowest sales
            self.assertEqual(top_df.iloc[0]['plu'], 'SKU_00001')
            self.assertEqual(top_df.iloc[49]['plu'], 'SKU_00050')

            # Flop in desc order:
            # item at index (n-50) down to (n-1)
            # In descending order, SKU_(n-49) down to SKU_n
            expected_flop_first = f'SKU_{n - 49:05d}'
            expected_flop_last = f'SKU_{n:05d}'
            self.assertEqual(flop_df.iloc[0]['plu'], expected_flop_first)
            self.assertEqual(flop_df.iloc[-1]['plu'], expected_flop_last)

    # =========================================================================
    # 3. EXTREME DATA TYPES & DIRTY NUMERICS
    # =========================================================================

    def test_06_dirty_formatted_numbers_and_null_coercion(self):
        """
        Stress test:
        - Numbers formatted with commas: '1,234,567.89', ' 5,000,000 '
        - NaN values: np.nan, float('nan')
        - None values
        - Scientific notation: '1e5', 1e6
        - Negative sales: -50000.0, '-1,500.00'
        - Bogus string inputs: 'N/A', 'INVALID', '#VALUE!'
        """
        dirty_data = [
            {'plu': '101', 'name': 'Item Normal High', 'sales_amount': '1,500,000.50', 'qty_sold': '500'},
            {'plu': '102', 'name': 'Item Comma Thousands', 'sales_amount': ' 2,500,000 ', 'qty_sold': ' 1,000 '},
            {'plu': '103', 'name': 'Item Scientific', 'sales_amount': '1e6', 'qty_sold': '200'},
            {'plu': '104', 'name': 'Item NaN Sales', 'sales_amount': np.nan, 'qty_sold': 50.0},
            {'plu': '105', 'name': 'Item None Qty', 'sales_amount': 300000.0, 'qty_sold': None},
            {'plu': '106', 'name': 'Item Negative Sales', 'sales_amount': -150000.0, 'qty_sold': -10.0},
            {'plu': '107', 'name': 'Item String Negative Comma', 'sales_amount': '-50,000.00', 'qty_sold': '5'},
            {'plu': '108', 'name': 'Item Bogus String', 'sales_amount': '#VALUE!', 'qty_sold': 'CORRUPT'},
            {'plu': '109', 'name': 'Item Zero', 'sales_amount': 0.0, 'qty_sold': 0.0},
            {'plu': '110', 'name': 'Item Giant Number', 'sales_amount': '99,999,999.99', 'qty_sold': '10,000'}
        ]
        df = pd.DataFrame(dirty_data)

        res = calculate_top_flop_pareto(df, metric='sales')

        # Giant number (99,999,999.99) should be Top #1
        self.assertEqual(res.iloc[0]['plu'], '110')
        self.assertEqual(res.iloc[0]['perf_badge'], 'Top #1')

        # Item Comma Thousands (2,500,000) should be Top #2
        self.assertEqual(res.iloc[1]['plu'], '102')

        # Negative sales items should be at the bottom (in Flop)
        flop_items = res[res['performance_group'] == 'FLOP_50']
        flop_sales = flop_items['sales_amount'].tolist()

        # Check negative values preserved as floats and sorted to the bottom
        self.assertIn(-150000.0, flop_sales)
        self.assertIn(-50000.0, flop_sales)
        self.assertEqual(res.iloc[-1]['sales_amount'], -150000.0)

        # Bogus string coerced to 0.0 without crash
        bogus_row = res[res['plu'] == '108'].iloc[0]
        self.assertEqual(bogus_row['sales_amount'], 0.0)
        self.assertEqual(bogus_row['qty_sold'], 0.0)

    # =========================================================================
    # 4. STRUCTURAL PERMUTATIONS & INDEX CORRUPTION
    # =========================================================================

    def test_07_scrambled_column_orders_and_extra_columns(self):
        """
        Stress test:
        - Columns in completely non-standard order
        - Extra arbitrary user metadata columns
        - Missing optional columns (e.g. no unit_price, no pkm)
        """
        items = []
        for i in range(120):
            items.append({
                'extra_meta_1': f'CUSTOM_METADATA_{i}',
                'qty_sold': float((120 - i) * 5),
                'random_flag': (i % 2 == 0),
                'sales_amount': float((120 - i) * 10000),
                'pareto_class': 'A' if i < 30 else 'C',
                'name': f'SCRAMBLED_ITEM_{i}',
                'plu': f'74{i:05d}',
                'extra_meta_2': {'sub': i}
            })
        df = pd.DataFrame(items)

        # Scramble columns
        cols = list(df.columns)
        random.Random(99).shuffle(cols)
        df_scrambled = df[cols].copy()

        res = calculate_top_flop_pareto(df_scrambled, metric='sales')

        self.assertEqual(len(res), 100)
        self.assertEqual(res.iloc[0]['plu'], '7400000')
        self.assertEqual(res.iloc[0]['sales_amount'], 1200000.0)
        self.assertIn('extra_meta_1', res.columns)
        self.assertIn('random_flag', res.columns)

    def test_08_corrupted_indexes_and_missing_essential_columns(self):
        """
        Stress test:
        - Non-unique duplicate indexes: df.index = [999, 999, ...]
        - Negative indexes
        - String indexes
        - Missing 'name' column
        - Missing 'plu' column
        """
        # Duplicate index test
        df_dup = pd.DataFrame({
            'plu': ['A1', 'A2', 'A3', 'A4'],
            'name': ['N1', 'N2', 'N3', 'N4'],
            'sales_amount': [400.0, 300.0, 200.0, 100.0],
            'qty_sold': [4, 3, 2, 1]
        }, index=[999, 999, -5, -5])

        res_dup = calculate_top_flop_pareto(df_dup, metric='sales')
        self.assertEqual(len(res_dup), 4)
        self.assertEqual(res_dup['rank'].tolist(), [1, 2, 3, 4])
        self.assertEqual(res_dup.index.tolist(), [0, 1, 2, 3])

        # Missing 'name' and 'plu' columns completely
        df_minimal = pd.DataFrame({
            'sales_amount': [1000.0, 2000.0, 500.0],
            'qty_sold': [10, 20, 5]
        })
        res_min = calculate_top_flop_pareto(df_minimal, metric='sales')
        self.assertEqual(len(res_min), 3)
        self.assertIn('name', res_min.columns)
        self.assertIn('plu', res_min.columns)
        self.assertEqual(res_min.iloc[0]['sales_amount'], 2000.0)
        self.assertEqual(res_min['rank'].tolist(), [1, 2, 3])

    def test_09_plu_float_coercion_and_trailing_zeros(self):
        """
        Stress test: Excel sometimes parses PLUs as float: 7400123.0
        Verify trailing .0 is stripped cleanly.
        """
        df = pd.DataFrame({
            'plu': [7400123.0, '7400124.0', 7400125, '7400126'],
            'name': ['P1', 'P2', 'P3', 'P4'],
            'sales_amount': [40.0, 30.0, 20.0, 10.0],
            'qty_sold': [4, 3, 2, 1]
        })
        res = calculate_top_flop_pareto(df, metric='sales')
        self.assertEqual(res['plu'].tolist(), ['7400123', '7400124', '7400125', '7400126'])

    # =========================================================================
    # 5. FLOP SORT MODES ('desc' vs 'asc')
    # =========================================================================

    def test_10_flop_sort_asc_vs_desc(self):
        """
        Stress test:
        - flop_sort='desc': Monotonic descending order throughout
        - flop_sort='asc': Flop group sorted ascending (lowest/worst sales first)
        """
        items = [{'plu': f'P{i:02d}', 'name': f'Item {i}', 'sales_amount': float((10 - i) * 100), 'qty_sold': float(10 - i)} for i in range(10)]
        df = pd.DataFrame(items)

        # 10 items split into 5 top and 5 flop
        res_desc = calculate_top_flop_pareto(df, metric='sales', flop_sort='desc')
        flop_desc = res_desc[res_desc['performance_group'] == 'FLOP_50']
        # In desc mode: highest of flop (P05: 500) down to lowest (P09: 100)
        self.assertEqual(flop_desc.iloc[0]['plu'], 'P05')
        self.assertEqual(flop_desc.iloc[-1]['plu'], 'P09')
        self.assertEqual(flop_desc.iloc[0]['perf_badge'], 'Flop #1')

        # In asc mode: lowest of flop (P09: 100) up to highest (P05: 500)
        res_asc = calculate_top_flop_pareto(df, metric='sales', flop_sort='asc')
        flop_asc = res_asc[res_asc['performance_group'] == 'FLOP_50']
        self.assertEqual(flop_asc.iloc[0]['plu'], 'P09')
        self.assertEqual(flop_asc.iloc[-1]['plu'], 'P05')
        self.assertEqual(flop_asc.iloc[0]['perf_badge'], 'Flop #1')

    # =========================================================================
    # 6. INVALID METRIC AND EDGE ARGUMENTS
    # =========================================================================

    def test_11_invalid_metric_and_extreme_top_flop_n(self):
        """
        Stress test:
        - Invalid metric string raises ValueError
        - None or empty df handling
        - top_n=0, flop_n=1 returns 1 flop item
        - Case insensitivity and whitespace stripping on metric aliases
        """
        df = pd.DataFrame({'plu': ['1', '2'], 'sales_amount': [100.0, 50.0], 'qty_sold': [10, 5]})

        with self.assertRaises(ValueError):
            calculate_top_flop_pareto(df, metric='profit_margin')

        with self.assertRaises(ValueError):
            calculate_top_flop_pareto(df, metric='invalid_xyz')

        # None df
        res_none = calculate_top_flop_pareto(None)
        self.assertTrue(res_none.empty)
        self.assertIn('rank', res_none.columns)

        # top_n=0, flop_n=1 returns 1 flop item
        res_zero_top = calculate_top_flop_pareto(df, top_n=0, flop_n=1)
        self.assertEqual(len(res_zero_top), 1)
        self.assertEqual(res_zero_top.iloc[0]['performance_group'], 'FLOP_50')

        # Metric case-insensitivity and aliases
        for m in [' SALES ', 'omzet', 'VALUE', 'rupiah', 'sales_amount']:
            res_alias = calculate_top_flop_pareto(df, metric=m)
            self.assertEqual(len(res_alias), 2)
            self.assertEqual(res_alias.iloc[0]['plu'], '1')

        for m in [' QTY ', 'quantity', 'KUANTITAS', 'terjual', 'qty_sold', 'volume']:
            res_alias = calculate_top_flop_pareto(df, metric=m)
            self.assertEqual(len(res_alias), 2)
            self.assertEqual(res_alias.iloc[0]['plu'], '1')

    def test_13_adversarial_vulnerability_flop_n_zero_slicing_anomaly(self):
        """
        Adversarial Finding Reproduction:
        In src/pareto_engine.py line 160:
            flop_df = df_sorted.iloc[-flop_n:].copy()
        When flop_n == 0:
        In Python, -0 == 0, so df.iloc[-0:] is evaluated as df.iloc[0:],
        which slices from row 0 to the end (returning ALL rows in the dataset),
        instead of an empty slice.

        If a caller invokes calculate_top_flop_pareto(df, top_n=1, flop_n=0) on 3 items:
        - Expected behavior: exactly 1 item in TOP_50, 0 items in FLOP_50.
        - Actual behavior: 1 item in TOP_50, PLUS 3 items in FLOP_50 (total 4 rows),
          causing the top item to be duplicated into both TOP_50 and FLOP_50.
        
        This test documents the empirical vulnerability for Milestone 2 handoff.
        """
        df = pd.DataFrame({
            'plu': ['A', 'B', 'C'],
            'name': ['Item A', 'Item B', 'Item C'],
            'sales_amount': [300.0, 200.0, 100.0],
            'qty_sold': [30, 20, 10]
        })

        res = calculate_top_flop_pareto(df, top_n=1, flop_n=0)
        
        # Verify that the flop_n == 0 slicing anomaly is resolved (M4 fix):
        top_plus = res[res['performance_group'] == 'TOP_50']['plu'].tolist()
        flop_plus = res[res['performance_group'] == 'FLOP_50']['plu'].tolist()

        is_bug_present = ('A' in top_plus and 'A' in flop_plus)
        self.assertFalse(
            is_bug_present,
            "Python [-0:] slicing anomaly must be prevented when flop_n=0"
        )
        self.assertEqual(top_plus, ['A'])
        self.assertEqual(flop_plus, [])
        self.assertEqual(len(res), 1, "When top_n=1 and flop_n=0, result must have exactly 1 row")

    # =========================================================================
    # 7. API BRIDGE ADVERSARIAL INTEGRATION (PURE IN-MEMORY HERMETIC)
    # =========================================================================

    def test_12_api_bridge_hermetic_stress_and_db_immutability(self):
        """
        Hermetically test get_top_flop_pareto_data through JsApi using pure in-memory mocks.
        Zero disk IO, zero SQLite connections, absolute hermetic isolation.
        Verify API response contract and zero mutation to production DB.
        """
        from unittest.mock import patch

        mock_periods = [{'id': 777, 'period_label': 'MOCK PERIOD 2026-09', 'year': 2026, 'month_no': 9}]
        mock_items = []
        for i in range(150):
            mock_items.append({
                'period_id': 777,
                'plu': f'ITEM_{i:04d}',
                'name': f'Mock Item {i:04d}',
                'sales_amount': float((150 - i) * 5000),
                'qty_sold': float((150 - i) * 2),
                'unit_price': 2500.0,
                'category_code': 'GROSIR_74' if i % 10 == 0 else 'GENERAL',
                'pareto_class': 'A' if i < 30 else 'C',
                'cum_pct': round((i + 1) / 150.0 * 100, 2)
            })
        mock_df = pd.DataFrame(mock_items)

        with patch('src.api.get_all_periods', return_value=mock_periods), \
             patch('src.api.get_period_items', return_value=mock_df):

            api = JsApi()

            # Test sales metric
            res_sales = api.get_top_flop_pareto_data(period_id=777, metric='sales')
            self.assertTrue(res_sales['success'])
            self.assertEqual(res_sales['total_count'], 100)
            self.assertEqual(res_sales['top_count'], 50)
            self.assertEqual(res_sales['flop_count'], 50)
            self.assertEqual(len(res_sales['items']), 100)

            # Verify first item (Top #1) and 51st item (Flop #1)
            self.assertEqual(res_sales['items'][0]['perf_badge'], 'Top #1')
            self.assertEqual(res_sales['items'][0]['performance_group'], 'TOP_50')
            self.assertEqual(res_sales['items'][50]['perf_badge'], 'Flop #1')
            self.assertEqual(res_sales['items'][50]['performance_group'], 'FLOP_50')

            # Verify zero overlap in API items
            top_items_plus = set(item['plu'] for item in res_sales['items'] if item['performance_group'] == 'TOP_50')
            flop_items_plus = set(item['plu'] for item in res_sales['items'] if item['performance_group'] == 'FLOP_50')
            self.assertEqual(top_items_plus & flop_items_plus, set())

            # Test qty metric
            res_qty = api.get_top_flop_pareto_data(period_id=777, metric='qty')
            self.assertTrue(res_qty['success'])
            self.assertEqual(res_qty['metric'], 'qty')

            # Test invalid period ID (not in mock_periods)
            res_bad_id = api.get_top_flop_pareto_data(period_id=999999)
            self.assertFalse(res_bad_id['success'])
            self.assertIn("tidak ditemukan", res_bad_id['error'])

            # Test None period ID
            res_none_id = api.get_top_flop_pareto_data(period_id=None)
            self.assertFalse(res_none_id['success'])

            # Test empty DataFrame period
            with patch('src.api.get_period_items', return_value=pd.DataFrame()):
                res_empty = api.get_top_flop_pareto_data(period_id=777, metric='sales')
                self.assertTrue(res_empty['success'])
                self.assertEqual(res_empty['total_count'], 0)
                self.assertEqual(len(res_empty['items']), 0)


if __name__ == '__main__':
    unittest.main()
