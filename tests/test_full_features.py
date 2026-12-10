import os
import sys
import unittest
import tempfile
import shutil
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import to_hex

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parser import parse_excel_file
from src.pareto_engine import calculate_pareto, get_restock_recommendations, export_restock_to_excel
from src.database import (
    init_db, save_period_data, get_all_periods, get_available_years,
    get_item_yearly_trend, get_period_items, set_db_path
)
from src.recommendation_engine import generate_trend_recommendation
from src.chart_engine import (
    render_12_month_trend, get_pareto_color, get_pareto_clean_class,
    format_rupiah, PARETO_COLORS
)

class TestFullFeatures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls._temp_dir_obj = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.temp_dir = cls._temp_dir_obj.name
        
        orig_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_full_features.db')
        if os.path.exists(orig_db):
            shutil.copyfile(orig_db, cls.test_db_path)
            
        set_db_path(cls.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        set_db_path(cls._old_db)
        if hasattr(cls, '_temp_dir_obj'):
            try:
                cls._temp_dir_obj.cleanup()
            except Exception:
                pass

    def setUp(self):
        init_db()

    def test_01_parser_metadata(self):
        """Test parsing of Laporan Pareto Aug.xls and metadata extraction."""
        file_path = "Laporan Pareto Aug.xls"
        self.assertTrue(os.path.exists(file_path), "File Laporan Pareto Aug.xls must exist")
        
        res = parse_excel_file(file_path)
        self.assertEqual(res['store_name'], "TITAN EKSEKUTIF MART")
        self.assertEqual(res['year'], 2026)
        self.assertEqual(res['month_no'], 8)
        self.assertEqual(res['period_label'], "Agustus 2026")
        self.assertEqual(len(res['df']), 1105)
        self.assertAlmostEqual(res['total_sales'], 116333150.0, delta=1.0)
        print("[OK] Test 01: Parser Metadata PASSED")

    def test_02_pareto_calculation(self):
        """Test Pareto 80/15/5 calculation."""
        res = parse_excel_file("Laporan Pareto Aug.xls")
        df_pareto = calculate_pareto(res['df'])
        
        counts = df_pareto['pareto_class'].value_counts()
        self.assertEqual(counts['A'], 423)
        self.assertEqual(counts['B'], 350)
        self.assertEqual(counts['C'], 332)
        print("[OK] Test 02: Pareto Calculation (A=423, B=350, C=332) PASSED")

    def test_03_database_and_12_month_structure(self):
        """Test database insertion and 12-month array output."""
        res = parse_excel_file("Laporan Pareto Aug.xls")
        df_pareto = calculate_pareto(res['df'])
        save_period_data(res, df_pareto)
        
        years = get_available_years()
        self.assertIn(2026, years)
        
        # Test 12-month output for an item
        trend_milk = get_item_yearly_trend("TITAN GREENFIELD FRESH MILK", 2026)
        self.assertEqual(len(trend_milk), 12, "Must return exactly 12 month slots")
        
        # Check Month 8 (Agustus, index 7) has data
        aug_slot = trend_milk[7]
        self.assertEqual(aug_slot['month_no'], 8)
        self.assertEqual(aug_slot['month_name'], 'Ags')
        self.assertTrue(aug_slot['has_data'])
        self.assertEqual(aug_slot['qty_sold'], 32.0)
        self.assertEqual(aug_slot['qty_stock'], 9.0)
        self.assertEqual(aug_slot['pareto_class'], 'A')
        
        # Check Month 1 (Januari, index 0) is empty slot ready
        jan_slot = trend_milk[0]
        self.assertEqual(jan_slot['month_no'], 1)
        self.assertFalse(jan_slot['has_data'])
        self.assertEqual(jan_slot['qty_sold'], 0.0)
        print("[OK] Test 03: 12-Month Array Structure PASSED")

    def test_04_recommendation_engine(self):
        """Test business recommendation engine across scenarios."""
        # Scenario A: Single month with Critical Stock < 10 (Greenfield Milk)
        trend_milk = get_item_yearly_trend("TITAN GREENFIELD FRESH MILK", 2026)
        rec_milk = generate_trend_recommendation(trend_milk)
        self.assertIn(rec_milk['direction'], ['SINGLE', 'DOWN', 'UP', 'STABLE'])
        self.assertTrue(len(rec_milk['action_advice']) > 0)
        self.assertIsNotNone(rec_milk['stock_coverage_days'])
        
        # Scenario B: Multi-month simulation (Uptrend)
        simulated_uptrend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        # Month 7: 100 pcs, Month 8: 150 pcs (+50% jump)
        simulated_uptrend[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 100, 'qty_stock': 20, 'pareto_class': 'A', 'pkm': 50}
        simulated_uptrend[7] = {'month_no': 8, 'month_name': 'Ags', 'has_data': True, 'qty_sold': 150, 'qty_stock': 15, 'pareto_class': 'A', 'pkm': 50}
        
        rec_up = generate_trend_recommendation(simulated_uptrend)
        self.assertEqual(rec_up['direction'], 'UP')
        self.assertIn('TREN NAIK', rec_up['badge_text'])
        self.assertEqual(rec_up['badge_color'], '#10B981')
        self.assertGreater(rec_up['growth_pct'], 15.0)

        # Scenario C: Multi-month simulation (Downtrend)
        simulated_downtrend = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        # Month 7: 100 pcs, Month 8: 60 pcs (-40% drop)
        simulated_downtrend[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 100, 'qty_stock': 120, 'pareto_class': 'B', 'pkm': 50}
        simulated_downtrend[7] = {'month_no': 8, 'month_name': 'Ags', 'has_data': True, 'qty_sold': 60, 'qty_stock': 120, 'pareto_class': 'B', 'pkm': 50}
        
        rec_down = generate_trend_recommendation(simulated_downtrend)
        self.assertEqual(rec_down['direction'], 'DOWN')
        self.assertIn('TREN MENURUN', rec_down['badge_text'])
        self.assertEqual(rec_down['badge_color'], '#EF4444')
        self.assertLess(rec_down['growth_pct'], -15.0)
        print("[OK] Test 04: Recommendation Engine (Scenarios A, B, C) PASSED")

    def test_05_restock_export(self):
        """Test restock priority filtering and Excel file export."""
        res = parse_excel_file("Laporan Pareto Aug.xls")
        df_pareto = calculate_pareto(res['df'])
        
        restock_df = get_restock_recommendations(df_pareto, threshold=10.0, class_filter='ALL')
        self.assertEqual(len(restock_df), 819)
        
        crit_a_count = len(restock_df[restock_df['pareto_class'] == 'A'])
        self.assertEqual(crit_a_count, 277)
        
        # Test class A filter specifically
        restock_a_only = get_restock_recommendations(df_pareto, threshold=10.0, class_filter='A')
        self.assertEqual(len(restock_a_only), 277)
        
        # Test Export
        export_file = "test_full_restock_export.xlsx"
        export_restock_to_excel(restock_df, export_file, res['period_label'])
        self.assertTrue(os.path.exists(export_file))
        self.assertGreater(os.path.getsize(export_file), 10000)
        os.remove(export_file)
        print("[OK] Test 05: Restock Priority & Excel Export PASSED")

    def test_06_chart_continuity_and_pareto_markers(self):
        """
        R1 & R2: Test chart continuity across months with real Pareto class transitions
        (e.g. ABC MILK COFFEE 180: Juni=B, Juli=C, Agustus=A).
        """
        # 1. Test Pareto class color mapping
        self.assertEqual(get_pareto_color('A'), '#EF4444')
        self.assertEqual(get_pareto_color('B'), '#F59E0B')
        self.assertEqual(get_pareto_color('C'), '#94A3B8')
        self.assertEqual(get_pareto_clean_class('Kelas A'), 'A')
        self.assertEqual(get_pareto_clean_class('Kelas B'), 'B')
        self.assertEqual(get_pareto_clean_class('Kelas C'), 'C')

        # 2. Test Indonesian Rupiah currency formatting
        self.assertEqual(format_rupiah(35400), '35,4 Rb')
        self.assertEqual(format_rupiah(4500), '4,5 Rb')
        self.assertEqual(format_rupiah(90000), '90 Rb')
        self.assertEqual(format_rupiah(1250000), '1,2 Jt')
        self.assertEqual(format_rupiah(2000000), '2 Jt')

        # 3. Simulate real multi-month item with class transition:
        # ABC MILK COFFEE 180 (Juni=B, Juli=C, Agustus=A)
        simulated_abc_coffee = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        # Month 6 (Juni, index 5): Class B, Sales Rp 35.400, Qty 10
        simulated_abc_coffee[5] = {
            'month_no': 6, 'month_name': 'Jun', 'has_data': True,
            'qty_sold': 10, 'sales_amount': 35400, 'qty_stock': 15, 'pareto_class': 'B', 'pkm': 20
        }
        # Month 7 (Juli, index 6): Class C, Sales Rp 4.500, Qty 2
        simulated_abc_coffee[6] = {
            'month_no': 7, 'month_name': 'Jul', 'has_data': True,
            'qty_sold': 2, 'sales_amount': 4500, 'qty_stock': 13, 'pareto_class': 'C', 'pkm': 20
        }
        # Month 8 (Agustus, index 7): Class A, Sales Rp 90.000, Qty 25
        simulated_abc_coffee[7] = {
            'month_no': 8, 'month_name': 'Ags', 'has_data': True,
            'qty_sold': 25, 'sales_amount': 90000, 'qty_stock': 5, 'pareto_class': 'A', 'pkm': 30
        }

        fig = plt.Figure(figsize=(7.5, 2.3), dpi=100)
        render_12_month_trend(fig, simulated_abc_coffee, "ABC MILK COFFEE 180", year=2026, metric_mode='DUAL')

        axes = fig.get_axes()
        self.assertGreaterEqual(len(axes), 1, "Chart must produce axes")
        ax1 = axes[0]

        # Verify line continuity: ax1 should have a continuous line through indices [5, 6, 7]
        lines = ax1.get_lines()
        # Find the main data line
        sales_lines = [l for l in lines if len(l.get_xdata()) == 3]
        self.assertTrue(len(sales_lines) >= 1, "Continuous line connecting all 3 active months must exist on ax1")
        line_data = sales_lines[0]
        self.assertEqual(list(line_data.get_xdata()), [5, 6, 7], "Line must connect indices 5, 6, 7 continuously")
        self.assertEqual(list(line_data.get_ydata()), [35400, 4500, 90000], "Line y-values must match sales amounts")

        # Verify scatter marker colors correspond to Pareto classes:
        # Jun (idx 5) = B (#F59E0B), Jul (idx 6) = C (#94A3B8), Ags (idx 7) = A (#EF4444)
        scatters = [c for c in ax1.collections if hasattr(c, 'get_facecolors')]
        self.assertTrue(len(scatters) >= 1, "Scatter markers must be rendered on ax1")
        facecolors = scatters[0].get_facecolors()
        self.assertEqual(len(facecolors), 3, "Must have exactly 3 marker points")
        
        hex_colors = [to_hex(fc).upper() for fc in facecolors]
        self.assertEqual(hex_colors[0], '#F59E0B', "Month 6 marker must be Amber (#F59E0B) for Class B")
        self.assertEqual(hex_colors[1], '#94A3B8', "Month 7 marker must be Slate (#94A3B8) for Class C")
        self.assertEqual(hex_colors[2], '#EF4444', "Month 8 marker must be Red (#EF4444) for Class A")

        # Verify annotations contain class indicator [B], [C], [A] and formatted rupiah
        annotation_texts = [t.get_text() for t in ax1.texts]
        self.assertTrue(any('[B] Rp 35,4 Rb' in txt for txt in annotation_texts), "Annotation must contain '[B] Rp 35,4 Rb'")
        self.assertTrue(any('[C] Rp 4,5 Rb' in txt for txt in annotation_texts), "Annotation must contain '[C] Rp 4,5 Rb'")
        self.assertTrue(any('[A] Rp 90 Rb' in txt for txt in annotation_texts), "Annotation must contain '[A] Rp 90 Rb'")

        # Test QTY and SALES modes as well for runtime stability
        render_12_month_trend(fig, simulated_abc_coffee, "ABC MILK COFFEE 180", year=2026, metric_mode='QTY')
        render_12_month_trend(fig, simulated_abc_coffee, "ABC MILK COFFEE 180", year=2026, metric_mode='SALES')
        print("[OK] Test 06: Chart Line Continuity & Pareto Markers PASSED")

    def test_07_class_transition_recommendations(self):
        """
        R3: Test detection of Pareto class movements (upgrade B->A, downgrade A->B, etc.)
        and proactive restock & display recommendations.
        """
        # Test Case 1: Upgrade from B to A
        trend_upgrade_b_to_a = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_upgrade_b_to_a[6] = {
            'month_no': 7, 'month_name': 'Jul', 'has_data': True,
            'qty_sold': 20, 'sales_amount': 50000, 'qty_stock': 30, 'pareto_class': 'B', 'pkm': 25
        }
        trend_upgrade_b_to_a[7] = {
            'month_no': 8, 'month_name': 'Ags', 'has_data': True,
            'qty_sold': 100, 'sales_amount': 300000, 'qty_stock': 12, 'pareto_class': 'A', 'pkm': 50
        }

        rec_up = generate_trend_recommendation(trend_upgrade_b_to_a)
        self.assertEqual(rec_up['class_transition'], 'UPGRADE')
        self.assertEqual(rec_up['direction'], 'UP')
        self.assertEqual(rec_up['badge_color'], '#10B981')
        self.assertIn('PRODUK NAIK KELAS (B -> A)', rec_up['badge_text'])
        self.assertIn('PRODUK NAIK KELAS (B -> A)', rec_up['headline'])
        
        # Verify proactive advice contains display quota and stockout prevention
        advice_str = " ".join(rec_up['action_advice']).lower()
        self.assertTrue('display' in advice_str or 'ruang pajang' in advice_str, "Must recommend display quota expansion")
        self.assertTrue('kehabisan stok' in advice_str or 'safety stock' in advice_str or 'stockout' in advice_str, "Must recommend stockout prevention")

        # Test Case 2: Downgrade from A to B
        trend_downgrade_a_to_b = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_downgrade_a_to_b[6] = {
            'month_no': 7, 'month_name': 'Jul', 'has_data': True,
            'qty_sold': 100, 'sales_amount': 300000, 'qty_stock': 50, 'pareto_class': 'A', 'pkm': 50
        }
        trend_downgrade_a_to_b[7] = {
            'month_no': 8, 'month_name': 'Ags', 'has_data': True,
            'qty_sold': 25, 'sales_amount': 60000, 'qty_stock': 80, 'pareto_class': 'B', 'pkm': 50
        }

        rec_down = generate_trend_recommendation(trend_downgrade_a_to_b)
        self.assertEqual(rec_down['class_transition'], 'DOWNGRADE')
        self.assertEqual(rec_down['direction'], 'DOWN')
        self.assertEqual(rec_down['badge_color'], '#EF4444')
        self.assertIn('PRODUK TURUN KELAS (A -> B)', rec_down['badge_text'])
        self.assertIn('PRODUK TURUN KELAS (A -> B)', rec_down['headline'])

        # Test Case 3: ABC MILK COFFEE 180 multi-month scenario (Jun=B, Jul=C, Ags=A)
        trend_multi = [
            {'month_no': m, 'month_name': f'M{m}', 'has_data': False, 'qty_sold': 0, 'sales_amount': 0, 'qty_stock': 0, 'pareto_class': '-'}
            for m in range(1, 13)
        ]
        trend_multi[5] = {'month_no': 6, 'month_name': 'Jun', 'has_data': True, 'qty_sold': 10, 'sales_amount': 35400, 'qty_stock': 15, 'pareto_class': 'B'}
        trend_multi[6] = {'month_no': 7, 'month_name': 'Jul', 'has_data': True, 'qty_sold': 2, 'sales_amount': 4500, 'qty_stock': 13, 'pareto_class': 'C'}
        trend_multi[7] = {'month_no': 8, 'month_name': 'Ags', 'has_data': True, 'qty_sold': 25, 'sales_amount': 90000, 'qty_stock': 5, 'pareto_class': 'A'}

        rec_multi = generate_trend_recommendation(trend_multi)
        self.assertEqual(rec_multi['class_transition'], 'UPGRADE')
        self.assertIn('PRODUK NAIK KELAS (C -> A)', rec_multi['badge_text'])
        self.assertIn('Jun[B]', " ".join(rec_multi['action_advice']))
        print("[OK] Test 07: Class Transition Recommendations PASSED")

    def test_08_filter_preservation_and_historical_trend(self):
        """
        R4: Verify that filtering by Pareto Class in a period does not truncate
        or damage the historical 12-month data retrieved for any item.
        """
        # Save August period
        res = parse_excel_file("Laporan Pareto Aug.xls")
        df_pareto = calculate_pareto(res['df'])
        save_period_data(res, df_pareto)

        # Pick a Class A item
        items_a = df_pareto[df_pareto['pareto_class'] == 'A']
        first_a_name = items_a.iloc[0]['name']
        first_a_plu = str(items_a.iloc[0]['plu']).strip()

        # Query yearly trend for this Class A item
        trend_a = get_item_yearly_trend(first_a_name, 2026, plu=first_a_plu)
        self.assertEqual(len(trend_a), 12, "Should return full 12 month slots")
        
        # Verify Month 8 has data
        self.assertTrue(trend_a[7]['has_data'])
        self.assertEqual(trend_a[7]['pareto_class'], 'A')
        print("[OK] Test 08: Filter Preservation & Historical Trend PASSED")

if __name__ == '__main__':
    unittest.main()
