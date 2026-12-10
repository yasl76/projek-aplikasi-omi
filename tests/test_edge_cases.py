import os
import sys
import unittest
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.chart_engine import render_12_month_trend, get_pareto_color, get_pareto_clean_class, format_rupiah
from src.recommendation_engine import generate_trend_recommendation

class TestEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        from src.database import set_db_path, init_db
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_edge.db')
        set_db_path(cls.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        import shutil
        from src.database import set_db_path
        set_db_path(cls._old_db)
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_empty_yearly_trend(self):
        fig = plt.Figure()
        res_fig = render_12_month_trend(fig, [], "Item Test")
        self.assertIsNotNone(res_fig)
        
        rec = generate_trend_recommendation([])
        self.assertEqual(rec['direction'], 'EMPTY')
        self.assertIn('BELUM ADA DATA', rec['badge_text'])

    def test_single_month_and_zero_stock(self):
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 50, 'sales_amount': 100000, 'qty_stock': 0, 'pareto_class': 'A'}
        
        rec = generate_trend_recommendation(trend)
        self.assertEqual(rec['direction'], 'SINGLE')
        self.assertIn('STOK HABIS TOTAL', rec['headline'])
        self.assertEqual(rec['badge_color'], '#EF4444')

        fig = plt.Figure()
        render_12_month_trend(fig, trend, "Single Month Item", year=2026, metric_mode='SALES')
        ax = fig.get_axes()[0]
        # Data line with label 'Nilai Penjualan (Rp)' should not exist when only 1 active point
        sales_data_lines = [l for l in ax.get_lines() if l.get_label() == 'Nilai Penjualan (Rp)']
        self.assertEqual(len(sales_data_lines), 0, "No data line when only 1 active point")
        self.assertEqual(len(ax.collections[0].get_facecolors()), 1, "Exactly 1 scatter point")

    def test_gap_continuity(self):
        # Month 1 (Jan, idx 0) and Month 12 (Des, idx 11) have data
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 10, 'sales_amount': 50000, 'qty_stock': 10, 'pareto_class': 'B'}
        trend[11] = {'month_no': 12, 'month_name': 'Des', 'has_data': True, 'qty_sold': 30, 'sales_amount': 150000, 'qty_stock': 20, 'pareto_class': 'A'}
        
        fig = plt.Figure()
        render_12_month_trend(fig, trend, "Gap Item", year=2026, metric_mode='DUAL')
        ax = fig.get_axes()[0]
        # Verify data line connects idx 0 and 11
        sales_lines = [l for l in ax.get_lines() if l.get_label() == 'Penjualan (Rp)']
        self.assertEqual(len(sales_lines), 1)
        self.assertEqual(list(sales_lines[0].get_xdata()), [0, 11])

    def test_class_normalization_and_formatting(self):
        self.assertEqual(get_pareto_clean_class('a'), 'A')
        self.assertEqual(get_pareto_clean_class('b'), 'B')
        self.assertEqual(get_pareto_clean_class('c'), 'C')
        self.assertEqual(get_pareto_clean_class('unknown'), 'C')
        self.assertEqual(get_pareto_clean_class(None), 'C')

        self.assertEqual(format_rupiah(0), '0')
        self.assertEqual(format_rupiah(500), '500')
        self.assertEqual(format_rupiah(1500), '1,5 Rb')
        self.assertEqual(format_rupiah(5000000000), '5 M')

    def test_format_rupiah_robustness(self):
        """Verify format_rupiah never crashes on None, NaN, inf, or bad types."""
        import numpy as np
        self.assertEqual(format_rupiah(None), '0')
        self.assertEqual(format_rupiah(float('nan')), '0')
        self.assertEqual(format_rupiah(np.nan), '0')
        self.assertEqual(format_rupiah(float('inf')), '0')
        self.assertEqual(format_rupiah("not_a_number"), '0')
        self.assertEqual(format_rupiah(-50000), '-50 Rb')

    def test_chart_with_null_and_none_fields(self):
        """Verify chart renders without error when sales or qty fields are None."""
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': None, 'sales_amount': None, 'qty_stock': None, 'pareto_class': 'A'}
        trend[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 20, 'sales_amount': 50000, 'qty_stock': 5, 'pareto_class': 'B'}
        
        fig = plt.Figure()
        for mode in ['DUAL', 'QTY', 'SALES']:
            res = render_12_month_trend(fig, trend, "Item Null Test", year=2026, metric_mode=mode)
            self.assertIsNotNone(res)

    def test_negative_and_zero_stock_recommendation(self):
        """Verify negative stock never causes negative coverage days or misleading advice."""
        # 1. Single month with negative stock (-5)
        trend_neg = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_neg[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 30, 'sales_amount': 30000, 'qty_stock': -5, 'pareto_class': 'A'}
        rec1 = generate_trend_recommendation(trend_neg)
        self.assertEqual(rec1['stock_coverage_days'], 0.0, "Coverage days must not be negative")
        self.assertIn('STOK HABIS TOTAL', rec1['headline'])

        # 2. Downgrade with zero/negative stock
        trend_down = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_down[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 100, 'sales_amount': 200000, 'qty_stock': 50, 'pareto_class': 'A'}
        trend_down[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 10, 'sales_amount': 20000, 'qty_stock': 0, 'pareto_class': 'B'}
        rec2 = generate_trend_recommendation(trend_down)
        self.assertEqual(rec2['stock_coverage_days'], 0.0)
        advice2_str = " ".join(rec2['action_advice'])
        self.assertIn('OUT-OF-STOCK', advice2_str)

        # 3. Stable with negative stock
        trend_stable = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_stable[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 30, 'sales_amount': 30000, 'qty_stock': 10, 'pareto_class': 'B'}
        trend_stable[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 30, 'sales_amount': 30000, 'qty_stock': -3, 'pareto_class': 'B'}
        rec3 = generate_trend_recommendation(trend_stable)
        self.assertEqual(rec3['stock_coverage_days'], 0.0)
        advice3_str = " ".join(rec3['action_advice'])
        self.assertIn('KOSONG', advice3_str)

    def test_case_insensitive_database_queries(self):
        """Verify database queries work regardless of casing differences."""
        from src.database import init_db, save_period_data, get_item_yearly_trend, get_item_history, delete_period
        import pandas as pd
        init_db()
        
        sample_df = pd.DataFrame([{
            'no': 1, 'plu': 'TEST999', 'name': 'Kopi ABC Special',
            'qty_sold': 15, 'unit_price': 5000, 'sales_amount': 75000,
            'qty_stock': 20, 'pkm': 25, 'pareto_class': 'A', 'cum_pct': 0.1, 'rank_no': 1
        }])
        period_info = {
            'period_label': 'Maret 2026', 'store_name': 'Test Store',
            'period_start': '2026-03-01', 'period_end': '2026-03-31',
            'year': 2026, 'month_no': 3
        }
        p_id = save_period_data(period_info, sample_df)
        
        try:
            # Test lowercase query
            trend_lower = get_item_yearly_trend('kopi abc special', 2026)
            self.assertTrue(trend_lower[2]['has_data'], "Should match lower case")
            
            # Test uppercase query
            trend_upper = get_item_yearly_trend('KOPI ABC SPECIAL', 2026)
            self.assertTrue(trend_upper[2]['has_data'], "Should match upper case")
            
            # Test PLU lowercase
            trend_plu = get_item_yearly_trend('test999', 2026)
            self.assertTrue(trend_plu[2]['has_data'], "Should match PLU case-insensitively")
            
            hist = get_item_history('kopi abc special')
            self.assertFalse(hist.empty, "History query must be case-insensitive")
        finally:
            if p_id:
                delete_period(p_id)

    def test_current_item_data_does_not_corrupt_class_transition(self):
        """R3: Verify current_item_data from an older period doesn't corrupt class transition."""
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 10, 'sales_amount': 35400, 'qty_stock': 15, 'pareto_class': 'B'}
        trend[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 2, 'sales_amount': 4500, 'qty_stock': 13, 'pareto_class': 'C'}
        trend[7] = {'month_no': 8, 'month_name': 'Ags', 'has_data': True, 'qty_sold': 25, 'sales_amount': 90000, 'qty_stock': 5, 'pareto_class': 'A'}

        # Suppose user is currently viewing July in dashboard, so current_item_data has class C
        item_data_july = {'name': 'ABC MILK COFFEE 180', 'pareto_class': 'C', 'qty_stock': 13}
        rec = generate_trend_recommendation(trend, current_item_data=item_data_july)
        
        self.assertEqual(rec['class_transition'], 'UPGRADE', "Must detect upgrade from C to A even when viewing July")
        self.assertEqual(rec['curr_class'], 'A')
        self.assertEqual(rec['prev_class'], 'C')
        self.assertIn('PRODUK NAIK KELAS (C -> A)', rec['badge_text'])

    def test_dead_stock_zero_sales_advice(self):
        """Verify items with 0 sales and positive stock never display awkward '999 Hari' sentinel."""
        # 1. Single month zero sales
        trend_single = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_single[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 50, 'pareto_class': 'C'}
        rec1 = generate_trend_recommendation(trend_single)
        self.assertNotIn('999', rec1['headline'])
        self.assertIn('DEAD STOCK', rec1['headline'])
        advice_str1 = " ".join(rec1['action_advice'])
        self.assertNotIn('999', advice_str1)

        # 2. Multi-month downgrade to zero sales
        trend_down = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_down[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 20, 'sales_amount': 50000, 'qty_stock': 30, 'pareto_class': 'B'}
        trend_down[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 40, 'pareto_class': 'C'}
        rec2 = generate_trend_recommendation(trend_down)
        advice_str2 = " ".join(rec2['action_advice'])
        self.assertNotIn('999', advice_str2)
        self.assertIn('DEAD STOCK', advice_str2)

        # 3. Multi-month stable with zero sales
        trend_stable = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_stable[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 20, 'pareto_class': 'C'}
        trend_stable[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 20, 'pareto_class': 'C'}
        rec3 = generate_trend_recommendation(trend_stable)
        advice_str3 = " ".join(rec3['action_advice'])
        self.assertNotIn('999', advice_str3)

    def test_chart_non_negative_baseline_and_no_minus_zero(self):
        """R1 & R2: Verify chart y-axis limits never go negative, and format_rupiah avoids '-0'."""
        self.assertEqual(format_rupiah(-0.08), '0')
        self.assertEqual(format_rupiah(-0.001), '0')
        self.assertEqual(format_rupiah(-0.49), '0')
        self.assertEqual(format_rupiah(0.0), '0')

        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 10, 'sales_amount': 35400, 'qty_stock': 15, 'pareto_class': 'B'}
        trend[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 2, 'sales_amount': 4500, 'qty_stock': 13, 'pareto_class': 'C'}
        trend[7] = {'month_no': 8, 'month_name': 'Ags', 'has_data': True, 'qty_sold': 25, 'sales_amount': 90000, 'qty_stock': 5, 'pareto_class': 'A'}

        fig = plt.Figure()
        render_12_month_trend(fig, trend, "ABC MILK COFFEE 180", metric_mode='DUAL')
        ax1, ax2 = fig.get_axes()
        self.assertGreaterEqual(ax1.get_ylim()[0], 0.0, "ax1 sales y-axis baseline must be non-negative")
        self.assertGreaterEqual(ax2.get_ylim()[0], 0.0, "ax2 qty y-axis baseline must be non-negative")

    def test_zero_active_months_chart_clean_render(self):
        """Verify chart renders a clean single-axis placeholder when all 12 months have no data."""
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        fig = plt.Figure()
        render_12_month_trend(fig, trend, "Unreported Item", year=2026, metric_mode='DUAL')
        axes = fig.get_axes()
        self.assertEqual(len(axes), 1, "Must have exactly 1 axis when no active data exists")
        ax = axes[0]
        self.assertEqual(len(ax.get_yticks()), 0, "Y-ticks should be cleared for empty data")
        self.assertIn("Belum Ada Data", ax.get_title())

    def test_database_empty_name_and_plu(self):
        """Verify get_item_yearly_trend handles None or empty string gracefully."""
        from src.database import get_item_yearly_trend
        trend_none = get_item_yearly_trend(None, 2026, plu=None)
        self.assertEqual(len(trend_none), 12)
        self.assertFalse(any(m['has_data'] for m in trend_none))

        trend_empty = get_item_yearly_trend("", 2026, plu="")
        self.assertEqual(len(trend_empty), 12)
        self.assertFalse(any(m['has_data'] for m in trend_empty))

    def test_multi_period_end_to_end_real_data(self):
        """Full end-to-end integration test: Insert 3 real periods, query trend, check chart & rec."""
        from src.database import init_db, save_period_data, get_item_yearly_trend
        from matplotlib.colors import to_hex
        from src.database import get_connection
        import pandas as pd
        init_db()

        test_plu = '9991710520'
        test_name = 'TEST ABC MILK COFFEE 180'

        # Insert 3 consecutive months for TEST ABC MILK COFFEE 180
        p_jun = {'period_label': 'Juni 2026 (Test)', 'store_name': 'TITAN EKSEKUTIF MART', 'year': 2026, 'month_no': 6}
        df_jun = pd.DataFrame([{'no': 1, 'plu': test_plu, 'name': test_name, 'qty_sold': 10, 'unit_price': 3540, 'sales_amount': 35400, 'qty_stock': 15, 'pkm': 20, 'pareto_class': 'B', 'cum_pct': 85.0, 'rank_no': 500}])

        p_jul = {'period_label': 'Juli 2026 (Test)', 'store_name': 'TITAN EKSEKUTIF MART', 'year': 2026, 'month_no': 7}
        df_jul = pd.DataFrame([{'no': 1, 'plu': test_plu, 'name': test_name, 'qty_sold': 2, 'unit_price': 2250, 'sales_amount': 4500, 'qty_stock': 13, 'pkm': 20, 'pareto_class': 'C', 'cum_pct': 97.0, 'rank_no': 900}])

        p_ags = {'period_label': 'Agustus 2026 (Test)', 'store_name': 'TITAN EKSEKUTIF MART', 'year': 2026, 'month_no': 8}
        df_ags = pd.DataFrame([{'no': 1, 'plu': test_plu, 'name': test_name, 'qty_sold': 25, 'unit_price': 3600, 'sales_amount': 90000, 'qty_stock': 5, 'pkm': 30, 'pareto_class': 'A', 'cum_pct': 40.0, 'rank_no': 116}])

        id_jun, id_jul, id_ags = None, None, None
        try:
            id_jun = save_period_data(p_jun, df_jun)
            id_jul = save_period_data(p_jul, df_jul)
            id_ags = save_period_data(p_ags, df_ags)

            # 1. Fetch yearly trend from database
            trend = get_item_yearly_trend(test_name, 2026, plu=test_plu)
            self.assertEqual(len(trend), 12)
            self.assertTrue(trend[5]['has_data'])  # Jun
            self.assertTrue(trend[6]['has_data'])  # Jul
            self.assertTrue(trend[7]['has_data'])  # Ags
            self.assertEqual(trend[5]['pareto_class'], 'B')
            self.assertEqual(trend[6]['pareto_class'], 'C')
            self.assertEqual(trend[7]['pareto_class'], 'A')

            # 2. Recommendation engine
            rec = generate_trend_recommendation(trend)
            self.assertEqual(rec['class_transition'], 'UPGRADE')
            self.assertIn('PRODUK NAIK KELAS (C -> A)', rec['badge_text'])

            # 3. Chart rendering
            fig = plt.Figure()
            render_12_month_trend(fig, trend, test_name, year=2026, metric_mode='DUAL')
            ax1, ax2 = fig.get_axes()

            # Continuity: line connects indices [5, 6, 7]
            lines = [l for l in ax1.get_lines() if len(l.get_xdata()) == 3]
            self.assertEqual(len(lines), 1)
            self.assertEqual(list(lines[0].get_xdata()), [5, 6, 7])

            # Colors: B=Amber, C=Slate, A=Red
            scatters = [c for c in ax1.collections if hasattr(c, 'get_facecolors')]
            colors = [to_hex(fc).upper() for fc in scatters[0].get_facecolors()]
            self.assertEqual(colors[0], '#F59E0B')
            self.assertEqual(colors[1], '#94A3B8')
            self.assertEqual(colors[2], '#EF4444')
        finally:
            from src.database import delete_period
            if id_jun:
                delete_period(id_jun)
            if id_jul:
                delete_period(id_jul)
            if id_ags:
                delete_period(id_ags)

    def test_integer_quantity_ticks_and_no_fractions(self):
        """Verify quantity axis never produces fractional piece units (e.g. 0.2, 0.4, 0.25)."""
        trend_small = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_small[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 1, 'sales_amount': 5000, 'qty_stock': 10, 'pareto_class': 'C'}
        trend_small[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 2, 'sales_amount': 10000, 'qty_stock': 10, 'pareto_class': 'C'}

        # 1. DUAL mode
        fig1 = plt.Figure()
        render_12_month_trend(fig1, trend_small, "Small Qty Item", metric_mode='DUAL')
        fig1.canvas.draw()
        ax1, ax2 = fig1.get_axes()
        qty_ticks_dual = [t.get_text() for t in ax2.get_yticklabels() if t.get_text()]
        for tk_str in qty_ticks_dual:
            self.assertFalse('.' in tk_str, f"Quantity tick '{tk_str}' must be integer, not decimal fraction")

        # 2. QTY mode
        fig2 = plt.Figure()
        render_12_month_trend(fig2, trend_small, "Small Qty Item", metric_mode='QTY')
        fig2.canvas.draw()
        ax_qty = fig2.get_axes()[0]
        qty_ticks_qty_mode = [t.get_text() for t in ax_qty.get_yticklabels() if t.get_text()]
        for tk_str in qty_ticks_qty_mode:
            self.assertFalse('.' in tk_str, f"QTY mode tick '{tk_str}' must be integer, not decimal fraction")

    def test_zero_sales_and_qty_ticks_distinct_non_zero(self):
        """Verify items with 0 sales do not display all-identical duplicate '0' ticks on the Y-axis."""
        trend_zero = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 10, 'pareto_class': 'C'}
            for m in range(1, 13)
        ]
        trend_zero[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 10, 'pareto_class': 'C'}
        trend_zero[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 10, 'pareto_class': 'C'}

        fig = plt.Figure()
        render_12_month_trend(fig, trend_zero, "Zero Sales Item", metric_mode='DUAL')
        fig.canvas.draw()
        ax1, ax2 = fig.get_axes()
        sales_ticks = [t.get_text() for t in ax1.get_yticklabels() if t.get_text()]
        # Verify not all ticks are '0'
        non_zero_ticks = [t for t in sales_ticks if t != '0']
        self.assertGreater(len(non_zero_ticks), 0, "Y-axis ticks must have distinct non-zero values even on 0 sales")

    def test_zero_qty_annotation_no_x_axis_label_collision(self):
        """Verify that when qty_sold <= 0 in DUAL mode, annotation is placed above rather than colliding with X-axis month."""
        trend_zero = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 10, 'pareto_class': 'C'}
            for m in range(1, 13)
        ]
        trend_zero[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 10, 'pareto_class': 'C'}
        trend_zero[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 15, 'sales_amount': 50000, 'qty_stock': 10, 'pareto_class': 'C'}

        fig = plt.Figure(figsize=(7.5, 2.3), dpi=100)
        render_12_month_trend(fig, trend_zero, "Zero Qty Item", metric_mode='DUAL')
        ax1, ax2 = fig.get_axes()
        
        # Point 0 (qty=0) must have positive offset to avoid X-axis collision
        ann_0 = ax2.texts[0]
        self.assertGreater(ann_0.xyann[1], 0, "When qty_sold <= 0, annotation must be offset upward (y > 0) to avoid X-axis label collision")
        
        # Point 1 (qty=15) can have negative offset below point
        ann_1 = ax2.texts[1]
        self.assertLess(ann_1.xyann[1], 0, "When qty_sold > 0, annotation is offset downward below the point")

    def test_class_upgrade_with_volume_contraction(self):
        """Verify phrasing when class upgrades (e.g. C -> B) but MoM quantity drops."""
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 20, 'sales_amount': 50000, 'qty_stock': 30, 'pareto_class': 'C'}
        trend[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 18, 'sales_amount': 60000, 'qty_stock': 25, 'pareto_class': 'B'}

        rec = generate_trend_recommendation(trend)
        self.assertEqual(rec['class_transition'], 'UPGRADE')
        advice_str = " ".join(rec['action_advice'])
        self.assertNotIn("bertumbuh -", advice_str, "Must not state 'bertumbuh -X%' when volume contracted")
        self.assertIn("perubahan -10.0%", advice_str)

    def test_stable_trend_zero_growth_sign(self):
        """Verify 0.0% stable growth displays '(0.0%)' rather than '(+0.0%)'."""
        trend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend[0] = {'month_no': 1, 'month_name': 'Jan', 'has_data': True, 'qty_sold': 10, 'sales_amount': 50000, 'qty_stock': 20, 'pareto_class': 'B'}
        trend[1] = {'month_no': 2, 'month_name': 'Feb', 'has_data': True, 'qty_sold': 10, 'sales_amount': 50000, 'qty_stock': 20, 'pareto_class': 'B'}

        rec = generate_trend_recommendation(trend)
        self.assertEqual(rec['direction'], 'STABLE')
        self.assertEqual(rec['growth_pct'], 0.0)
        self.assertIn("(0.0%)", rec['badge_text'])
        self.assertNotIn("(+0.0%)", rec['badge_text'])

if __name__ == '__main__':
    unittest.main()
