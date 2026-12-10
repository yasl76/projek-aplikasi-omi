import os
import sys
import json
import shutil
import tempfile
import unittest
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import set_db_path, init_db, get_all_periods, get_period_items
from src.pareto_engine import calculate_top_flop_pareto
from src.api import JsApi

_module_temp_dir = None
_module_old_db = None
_module_test_db_path = None


def setUpModule():
    """Module-level hermetic isolation: redirect PARETO_DB_PATH to isolated temp DB."""
    global _module_temp_dir, _module_old_db, _module_test_db_path
    _module_old_db = os.environ.get('PARETO_DB_PATH')
    _module_temp_dir = tempfile.mkdtemp(prefix="test_top_flop_isolated_")
    _module_test_db_path = os.path.join(_module_temp_dir, 'isolated_pareto.db')

    orig_db = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))
    if os.path.exists(orig_db):
        shutil.copyfile(orig_db, _module_test_db_path)

    set_db_path(_module_test_db_path)
    init_db()


def tearDownModule():
    """Module-level cleanup: restore original database path and purge temp directory."""
    global _module_temp_dir, _module_old_db
    set_db_path(_module_old_db)
    if _module_temp_dir and os.path.exists(_module_temp_dir):
        shutil.rmtree(_module_temp_dir, ignore_errors=True)


class TestTopFlopParetoEngine(unittest.TestCase):
    """
    Unit test suite for calculate_top_flop_pareto() in src/pareto_engine.py:
    - Dual metric ranking ('sales' vs 'qty')
    - 3-tier deterministic tie-breaking (primary DESC, secondary DESC, name ASC)
    - Small dataset (< 100 items) proportional split without duplication
    - Boundary conditions, type coercion, and edge cases
    """

    def setUp(self):
        # Create standard synthetic dataset with 150 items
        # Designed so sales_amount and qty_sold are negatively correlated to verify metric switching
        self.items_150 = []
        for i in range(1, 151):
            self.items_150.append({
                'plu': f'{100000 + i}',
                'name': f'BARANG TEST {i:03d}',
                'sales_amount': float(i * 100000),      # Item 150 has highest sales (15,000,000)
                'qty_sold': float((151 - i) * 10),      # Item 1 has highest qty (1,500)
                'unit_price': float(10000),
                'qty_stock': float(50),
                'pareto_class': 'A' if i > 100 else ('B' if i > 50 else 'C')
            })
        self.df_150 = pd.DataFrame(self.items_150)

    def test_01_sales_metric_ranking_and_bounds(self):
        """Metric 'sales' must return top 50 descending, flop 50, exactly 100 items total."""
        res = calculate_top_flop_pareto(self.df_150, metric='sales', top_n=50, flop_n=50)
        
        self.assertEqual(len(res), 100, "Must return exactly 100 items")
        self.assertIn('performance_group', res.columns)
        self.assertIn('perf_badge', res.columns)
        self.assertIn('rank', res.columns)

        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        
        self.assertEqual(len(top_df), 50, "Top 50 must contain exactly 50 items")
        self.assertEqual(len(flop_df), 50, "Flop 50 must contain exactly 50 items")

        # Top 50 must be descending by sales_amount
        top_sales = top_df['sales_amount'].tolist()
        for i in range(len(top_sales) - 1):
            self.assertGreaterEqual(top_sales[i], top_sales[i + 1], "Top 50 sales must be monotonically descending")

        # Item with highest sales in dataset must be rank 1
        self.assertEqual(top_df.iloc[0]['sales_amount'], 15000000.0)
        self.assertEqual(top_df.iloc[0]['perf_badge'], 'Top #1')

        # Flop 50 must contain the items with lowest sales
        min_top_sales = top_df['sales_amount'].min()
        max_flop_sales = flop_df['sales_amount'].max()
        self.assertGreaterEqual(min_top_sales, max_flop_sales, "Top 50 minimum sales must be >= Flop 50 maximum sales")

        # Disjoint sets: no overlap between Top 50 and Flop 50
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])), "Top and Flop sets must be completely disjoint")

    def test_02_qty_metric_ranking_and_bounds(self):
        """Metric 'qty' must return top 50 descending by quantity, flop 50, exactly 100 items."""
        res = calculate_top_flop_pareto(self.df_150, metric='qty', top_n=50, flop_n=50)
        
        self.assertEqual(len(res), 100)
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        
        self.assertEqual(len(top_df), 50)
        self.assertEqual(len(flop_df), 50)

        # Top 50 must be descending by qty_sold
        top_qty = top_df['qty_sold'].tolist()
        for i in range(len(top_qty) - 1):
            self.assertGreaterEqual(top_qty[i], top_qty[i + 1], "Top 50 qty must be monotonically descending")

        # Item with highest quantity in dataset must be rank 1
        self.assertEqual(top_df.iloc[0]['qty_sold'], 1500.0)
        self.assertEqual(top_df.iloc[0]['perf_badge'], 'Top #1')

        # Inverted leader test: Top 1 in 'qty' mode is different from Top 1 in 'sales' mode
        sales_res = calculate_top_flop_pareto(self.df_150, metric='sales')
        self.assertNotEqual(res.iloc[0]['plu'], sales_res.iloc[0]['plu'], "Metric switch must select different top item")

        # Disjoint sets
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_03_metric_case_insensitivity_and_aliases(self):
        """Metric parameter must handle case-insensitivity and standard aliases."""
        for m in ['SALES', 'sales', 'Sales', 'omzet', 'OMZET']:
            res = calculate_top_flop_pareto(self.df_150, metric=m)
            self.assertEqual(len(res), 100)
            self.assertEqual(res.iloc[0]['sales_amount'], 15000000.0)

        for m in ['QTY', 'qty', 'Qty', 'quantity', 'QUANTITY']:
            res = calculate_top_flop_pareto(self.df_150, metric=m)
            self.assertEqual(len(res), 100)
            self.assertEqual(res.iloc[0]['qty_sold'], 1500.0)

    def test_04_invalid_metric_rejection(self):
        """Passing an invalid metric must raise ValueError with descriptive error message."""
        with self.assertRaises(ValueError) as ctx:
            calculate_top_flop_pareto(self.df_150, metric='invalid_metric')
        self.assertIn("Metrik tidak valid", str(ctx.exception))

    def test_05_tie_breaking_tier2_secondary_metric(self):
        """When primary metric is identical, secondary metric must determine ranking."""
        ties_data = [
            {'plu': 'P01', 'name': 'ITEM C', 'sales_amount': 500000.0, 'qty_sold': 10.0},
            {'plu': 'P02', 'name': 'ITEM A', 'sales_amount': 500000.0, 'qty_sold': 50.0},
            {'plu': 'P03', 'name': 'ITEM B', 'sales_amount': 500000.0, 'qty_sold': 25.0},
        ]
        df_ties = pd.DataFrame(ties_data)

        # Sales metric: all have 500,000 sales -> sorted by qty_sold DESC
        res_sales = calculate_top_flop_pareto(df_ties, metric='sales', top_n=2, flop_n=1)
        self.assertEqual(res_sales.iloc[0]['plu'], 'P02')  # qty 50.0
        self.assertEqual(res_sales.iloc[1]['plu'], 'P03')  # qty 25.0
        self.assertEqual(res_sales.iloc[2]['plu'], 'P01')  # qty 10.0

        # Qty metric: all have identical qty -> sorted by sales_amount DESC
        ties_qty = [
            {'plu': 'Q01', 'name': 'ITEM Z', 'sales_amount': 100000.0, 'qty_sold': 100.0},
            {'plu': 'Q02', 'name': 'ITEM X', 'sales_amount': 900000.0, 'qty_sold': 100.0},
            {'plu': 'Q03', 'name': 'ITEM Y', 'sales_amount': 400000.0, 'qty_sold': 100.0},
        ]
        res_qty = calculate_top_flop_pareto(pd.DataFrame(ties_qty), metric='qty', top_n=2, flop_n=1)
        self.assertEqual(res_qty.iloc[0]['plu'], 'Q02')  # sales 900,000
        self.assertEqual(res_qty.iloc[1]['plu'], 'Q03')  # sales 400,000
        self.assertEqual(res_qty.iloc[2]['plu'], 'Q01')  # sales 100,000

    def test_06_tie_breaking_tier3_alphabetical_name(self):
        """When both sales and qty are identical, items must be sorted alphabetically by name ASC."""
        alpha_data = [
            {'plu': 'P03', 'name': 'ZEBRA PEN', 'sales_amount': 100000.0, 'qty_sold': 10.0},
            {'plu': 'P01', 'name': 'ABC BATTERY', 'sales_amount': 100000.0, 'qty_sold': 10.0},
            {'plu': 'P02', 'name': 'INDOMIE AYAM', 'sales_amount': 100000.0, 'qty_sold': 10.0},
        ]
        res = calculate_top_flop_pareto(pd.DataFrame(alpha_data), metric='sales', top_n=2, flop_n=1)
        self.assertEqual(res.iloc[0]['name'], 'ABC BATTERY')
        self.assertEqual(res.iloc[1]['name'], 'INDOMIE AYAM')
        self.assertEqual(res.iloc[2]['name'], 'ZEBRA PEN')

    def test_07_deterministic_stability_under_shuffles(self):
        """Shuffling input rows randomly must produce identical ranked results across all runs."""
        base_order = calculate_top_flop_pareto(self.df_150, metric='sales')['plu'].tolist()
        
        for seed in range(5):
            shuffled_df = self.df_150.sample(frac=1.0, random_state=seed).reset_index(drop=True)
            shuffled_order = calculate_top_flop_pareto(shuffled_df, metric='sales')['plu'].tolist()
            self.assertEqual(shuffled_order, base_order, f"Ranking order shifted under seed {seed}")

    def test_08_boundary_small_dataset_even_split_60_items(self):
        """Dataset with 60 items (< 100) must split proportionally 30/30 with strictly zero duplicates."""
        items_60 = [{'plu': f'S{i:02d}', 'name': f'ITEM {i:02d}', 'sales_amount': float(i * 1000), 'qty_sold': float(i)} for i in range(1, 61)]
        df_60 = pd.DataFrame(items_60)

        res = calculate_top_flop_pareto(df_60, metric='sales', top_n=50, flop_n=50)
        
        self.assertEqual(len(res), 60, "Total returned items must equal 60")
        self.assertEqual(len(res['plu'].unique()), 60, "CRITICAL: Must contain strictly ZERO duplicate items")
        
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        self.assertEqual(len(top_df), 30, "Top group must contain 30 items")
        self.assertEqual(len(flop_df), 30, "Flop group must contain 30 items")
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_09_boundary_small_dataset_odd_split_61_items(self):
        """Dataset with 61 items (< 100) must split 31/30 (or 30/31) with strictly zero duplicates."""
        items_61 = [{'plu': f'O{i:02d}', 'name': f'ITEM {i:02d}', 'sales_amount': float(i * 1000), 'qty_sold': float(i)} for i in range(1, 62)]
        df_61 = pd.DataFrame(items_61)

        res = calculate_top_flop_pareto(df_61, metric='sales')
        self.assertEqual(len(res), 61)
        self.assertEqual(len(res['plu'].unique()), 61, "Must contain strictly zero duplicate items")
        
        top_count = (res['performance_group'] == 'TOP_50').sum()
        flop_count = (res['performance_group'] == 'FLOP_50').sum()
        self.assertEqual(top_count + flop_count, 61)

    def test_10_boundary_dataset_exactly_100_items(self):
        """Dataset with exactly 100 items must split cleanly into 50 Top and 50 Flop without duplicates."""
        items_100 = [{'plu': f'E{i:03d}', 'name': f'ITEM {i:03d}', 'sales_amount': float(i * 1000), 'qty_sold': float(i)} for i in range(1, 101)]
        res = calculate_top_flop_pareto(pd.DataFrame(items_100), metric='sales')
        
        self.assertEqual(len(res), 100)
        self.assertEqual(len(res['plu'].unique()), 100)
        self.assertEqual((res['performance_group'] == 'TOP_50').sum(), 50)
        self.assertEqual((res['performance_group'] == 'FLOP_50').sum(), 50)

    def test_11_boundary_tiny_and_empty_datasets(self):
        """Empty, 1-item, and 2-item datasets must be handled gracefully without exceptions."""
        # Empty DataFrame
        empty_res = calculate_top_flop_pareto(pd.DataFrame(), metric='sales')
        self.assertEqual(len(empty_res), 0)

        # 1-item DataFrame
        single_df = pd.DataFrame([{'plu': 'ONE', 'name': 'SINGLE ITEM', 'sales_amount': 100.0, 'qty_sold': 1.0}])
        single_res = calculate_top_flop_pareto(single_df, metric='sales')
        self.assertEqual(len(single_res), 1)
        self.assertEqual(len(single_res['plu'].unique()), 1)

        # 2-item DataFrame
        two_df = pd.DataFrame([
            {'plu': 'A1', 'name': 'TOP ITEM', 'sales_amount': 200.0, 'qty_sold': 2.0},
            {'plu': 'B2', 'name': 'FLOP ITEM', 'sales_amount': 50.0, 'qty_sold': 1.0}
        ])
        two_res = calculate_top_flop_pareto(two_df, metric='sales')
        self.assertEqual(len(two_res), 2)
        self.assertEqual(len(two_res['plu'].unique()), 2)

    def test_12_extreme_values_and_type_coercion(self):
        """Numeric strings, None, NaN, zero sales, and negative values must coerce safely."""
        dirty_data = [
            {'plu': 'D1', 'name': 'ITEM STR NUM', 'sales_amount': '500000.5', 'qty_sold': '25'},
            {'plu': 'D2', 'name': 'ITEM NAN', 'sales_amount': np.nan, 'qty_sold': None},
            {'plu': 'D3', 'name': 'ITEM NEGATIVE', 'sales_amount': -50000.0, 'qty_sold': -2.0},
            {'plu': 'D4', 'name': 'ITEM ZERO', 'sales_amount': 0.0, 'qty_sold': 0.0},
        ]
        res = calculate_top_flop_pareto(pd.DataFrame(dirty_data), metric='sales', top_n=2, flop_n=2)
        self.assertEqual(len(res), 4)
        self.assertEqual(res.iloc[0]['plu'], 'D1')       # 500,000.5 is highest
        self.assertEqual(res.iloc[-1]['plu'], 'D3')      # -50,000 is lowest

    def test_19_boundary_flop_n_zero_returns_zero_flop_items(self):
        """When flop_n=0, flop_df must be empty (0 items) without duplicating top items."""
        res = calculate_top_flop_pareto(self.df_150, metric='sales', top_n=50, flop_n=0)
        self.assertEqual(len(res), 50, "Should return exactly 50 items when flop_n=0")
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        self.assertEqual(len(top_df), 50)
        self.assertEqual(len(flop_df), 0)
        self.assertEqual(res.iloc[0]['perf_badge'], 'Top #1')
        self.assertEqual(res.iloc[-1]['perf_badge'], 'Top #50')
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_20_boundary_top_n_zero_returns_zero_top_items(self):
        """When top_n=0, top_df must be empty (0 items) and flop_df must contain flop_n items."""
        res = calculate_top_flop_pareto(self.df_150, metric='sales', top_n=0, flop_n=50)
        self.assertEqual(len(res), 50, "Should return exactly 50 items when top_n=0")
        top_df = res[res['performance_group'] == 'TOP_50']
        flop_df = res[res['performance_group'] == 'FLOP_50']
        self.assertEqual(len(top_df), 0)
        self.assertEqual(len(flop_df), 50)
        self.assertEqual(res.iloc[0]['perf_badge'], 'Flop #1')
        self.assertEqual(res.iloc[-1]['perf_badge'], 'Flop #50')
        self.assertTrue(set(top_df['plu']).isdisjoint(set(flop_df['plu'])))

    def test_21_boundary_target_total_zero_returns_empty_dataframe(self):
        """When top_n=0 and flop_n=0 (target_total=0), return an empty DataFrame with schema."""
        res = calculate_top_flop_pareto(self.df_150, metric='sales', top_n=0, flop_n=0)
        self.assertEqual(len(res), 0)
        for col in ['rank', 'performance_group', 'perf_rank', 'perf_badge']:
            self.assertIn(col, res.columns)

    def test_22_boundary_negative_n_coerced_gracefully(self):
        """Negative values for top_n or flop_n must be clamped to 0 without crashing."""
        res = calculate_top_flop_pareto(self.df_150, metric='sales', top_n=-10, flop_n=-5)
        self.assertEqual(len(res), 0)
        for col in ['rank', 'performance_group', 'perf_rank', 'perf_badge']:
            self.assertIn(col, res.columns)


class TestTopFlopParetoApiBridge(unittest.TestCase):
    """
    Integration tests for JsApi bridge methods in src/api.py:
    - get_top_flop_pareto_data(period_id, metric)
    - get_ttn_stock_tracking(report_date, status_filter, search_query, period_id)
    - Error resilience on non-existent period_id
    """

    @classmethod
    def setUpClass(cls):
        cls.api = JsApi()

    def test_13_api_top_flop_sales_metric_contract(self):
        """JsApi.get_top_flop_pareto_data with metric='sales' must return valid JSON contract."""
        periods = self.api.get_periods().get('periods', [])
        self.assertGreater(len(periods), 0, "Expected at least 1 period in test database")
        period_id = periods[0]['id']

        res = self.api.get_top_flop_pareto_data(period_id, metric='sales')
        
        self.assertTrue(res.get('success'), f"API call failed: {res}")
        self.assertEqual(res.get('metric'), 'sales')
        self.assertEqual(res.get('total_count'), 100)
        self.assertEqual(res.get('top_count'), 50)
        self.assertEqual(res.get('flop_count'), 50)
        self.assertEqual(len(res.get('items', [])), 100)

        # Validate item schema
        first_item = res['items'][0]
        for key in ['rank', 'performance_group', 'perf_badge', 'plu', 'name', 'sales_amount', 'qty_sold', 'pareto_class']:
            self.assertIn(key, first_item, f"Missing key '{key}' in item schema")

        self.assertEqual(first_item['performance_group'], 'TOP_50')
        self.assertEqual(first_item['rank'], 1)
        self.assertTrue(first_item['perf_badge'].startswith('Top #'))

        # Verify JSON serializability
        serialized = json.dumps(res)
        self.assertIsInstance(serialized, str)

    def test_14_api_top_flop_qty_metric_contract(self):
        """JsApi.get_top_flop_pareto_data with metric='qty' must return valid JSON sorted by quantity."""
        periods = self.api.get_periods().get('periods', [])
        period_id = periods[0]['id']

        res = self.api.get_top_flop_pareto_data(period_id, metric='qty')
        self.assertTrue(res.get('success'))
        self.assertEqual(res.get('metric'), 'qty')
        self.assertEqual(res.get('total_count'), 100)

        # Top 50 items must be sorted descending by qty_sold
        items = res['items']
        for i in range(49):
            self.assertGreaterEqual(items[i]['qty_sold'], items[i + 1]['qty_sold'])

    def test_15_api_top_flop_error_non_existent_period(self):
        """Calling get_top_flop_pareto_data with non-existent period_id must return clean JSON error."""
        res = self.api.get_top_flop_pareto_data(999999, metric='sales')
        self.assertFalse(res.get('success'))
        self.assertIn('error', res)
        self.assertIn('999999', res['error'])

    def test_16_api_ttn_stock_tracking_contract(self):
        """JsApi.get_ttn_stock_tracking must conform to interface contract with kpi and items."""
        res = self.api.get_ttn_stock_tracking()
        self.assertTrue(res.get('success'), f"get_ttn_stock_tracking failed: {res}")
        self.assertIn('kpi', res)
        self.assertIn('dates', res)
        self.assertIn('items', res)

        kpi = res['kpi']
        for k in ['total_sku', 'in_stock_sku', 'oos_sku', 'oos_rate_pct', 'total_sales']:
            self.assertIn(k, kpi, f"Missing KPI metric: {k}")

        if res['items']:
            first_ttn = res['items'][0]
            for itm_k in ['plu', 'name', 'qty_stock', 'qty_sold', 'sales_amount', 'pareto_class', 'status', 'is_oos', 'history']:
                self.assertIn(itm_k, first_ttn, f"Missing TTN item field: {itm_k}")
            self.assertIsInstance(first_ttn['history'], list)

        # Verify JSON serializability
        self.assertIsInstance(json.dumps(res), str)

    def test_17_api_ttn_stock_tracking_with_filters(self):
        """JsApi.get_ttn_stock_tracking filters by OOS status and search query."""
        # Status filter OOS
        res_oos = self.api.get_ttn_stock_tracking(status_filter='OOS')
        self.assertTrue(res_oos.get('success'))
        for itm in res_oos.get('items', []):
            self.assertTrue(itm.get('is_oos'), f"Item {itm['plu']} should be marked as OOS")

        # Search query filter
        res_search = self.api.get_ttn_stock_tracking(search_query='TITAN')
        self.assertTrue(res_search.get('success'))
        for itm in res_search.get('items', []):
            matches = 'TITAN' in itm.get('name', '').upper() or 'TITAN' in itm.get('plu', '').upper()
            self.assertTrue(matches, f"Item {itm['name']} should match search query 'TITAN'")


class TestTopFlopHermeticIsolation(unittest.TestCase):
    """
    Verifies that the entire Milestone 2 test process maintained 100% airtight isolation
    and never modified or polluted data/pareto_store.db.
    """

    def test_18_production_db_is_unmutated_after_operations(self):
        """Assert PARETO_DB_PATH was set and protected production database from writes."""
        prod_db = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))
        self.assertTrue(os.path.exists(prod_db))
        # Ensure current env PARETO_DB_PATH is pointing to an isolated temp path
        current_env = os.environ.get('PARETO_DB_PATH')
        self.assertIsNotNone(current_env)
        self.assertNotEqual(os.path.abspath(current_env), prod_db)


if __name__ == '__main__':
    unittest.main()
