import os
import sys
import unittest
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import to_hex

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parser import parse_excel_file
from src.pareto_engine import calculate_pareto, get_restock_recommendations, export_restock_to_excel
from src.database import (
    init_db, save_period_data, get_all_periods, get_available_years,
    get_item_yearly_trend, get_period_items
)
from src.recommendation_engine import generate_trend_recommendation
from src.chart_engine import (
    render_12_month_trend, get_pareto_color, get_pareto_clean_class,
    format_rupiah, PARETO_COLORS
)

class TestFullFeatures(unittest.TestCase):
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

    def test_09_pareto_boundary_and_dominant_item_classification(self):
        """
        R4: Test Pareto ABC boundary crossing preservation, dominant item guard,
        zero-revenue classification, and empty input handling.
        """
        # 1. Single dominant item (100% of sales -> Class A)
        df_single = pd.DataFrame([
            {'plu': '111', 'name': 'Solo Star', 'sales_amount': 1000000, 'qty_sold': 10, 'qty_stock': 5, 'unit_price': 100000}
        ])
        res_single = calculate_pareto(df_single)
        self.assertEqual(res_single.iloc[0]['pareto_class'], 'A')
        self.assertEqual(res_single.iloc[0]['cum_pct'], 100.0)

        # 2. Dominant item (85% sales -> Class A, second item 15% -> Class B)
        df_dominant = pd.DataFrame([
            {'plu': '001', 'name': 'Dominant Item', 'sales_amount': 850000, 'qty_sold': 85, 'qty_stock': 10, 'unit_price': 10000},
            {'plu': '002', 'name': 'Runner Up', 'sales_amount': 150000, 'qty_sold': 15, 'qty_stock': 20, 'unit_price': 10000}
        ])
        res_dominant = calculate_pareto(df_dominant)
        self.assertEqual(res_dominant.iloc[0]['pareto_class'], 'A')
        self.assertEqual(res_dominant.iloc[1]['pareto_class'], 'B')

        # 3. Boundary crossing item (79.9% -> 80.1% -> Class A)
        # Total sales = 100,000. Top Seller = 79,900 (79.9%), Boundary Crosser = 200 (crosses 80% to 80.1%), tail items = 100 each
        boundary_items = [
            {'plu': 'A01', 'name': 'Top Seller', 'sales_amount': 79900, 'qty_sold': 100, 'qty_stock': 20, 'unit_price': 799},
            {'plu': 'A02', 'name': 'Boundary Crosser', 'sales_amount': 200, 'qty_sold': 2, 'qty_stock': 5, 'unit_price': 100}
        ] + [{'plu': f'T{i:03d}', 'name': f'Tail Item {i}', 'sales_amount': 100, 'qty_sold': 1, 'qty_stock': 2, 'unit_price': 100} for i in range(3, 202)]
        df_boundary = pd.DataFrame(boundary_items)
        res_boundary = calculate_pareto(df_boundary)
        self.assertEqual(res_boundary.loc[res_boundary['plu'] == 'A01', 'pareto_class'].values[0], 'A')
        self.assertEqual(res_boundary.loc[res_boundary['plu'] == 'A02', 'pareto_class'].values[0], 'A',
                         "Boundary crossing item must be preserved in Class A")
        self.assertEqual(res_boundary.loc[res_boundary['plu'] == 'T003', 'pareto_class'].values[0], 'B')

        # 4. 95% boundary crossing item (Class B preservation)
        # Total sales = 1,000,000. Core A = 750,000 (75%), Core B = 150,000 (cum 90% -> Class A boundary crosser),
        # Boundary Crosser 95 = 60,000 (cum 96% -> Class B boundary crosser), Remainder C = 40,000 (cum 100% -> Class C)
        df_b_boundary = pd.DataFrame([
            {'plu': 'A01', 'name': 'Core A', 'sales_amount': 750000, 'qty_sold': 75, 'qty_stock': 10, 'unit_price': 10000},
            {'plu': 'A02', 'name': 'Core B', 'sales_amount': 150000, 'qty_sold': 15, 'qty_stock': 10, 'unit_price': 10000},
            {'plu': 'B01', 'name': 'Boundary Crosser 95', 'sales_amount': 60000, 'qty_sold': 6, 'qty_stock': 5, 'unit_price': 10000},
            {'plu': 'C01', 'name': 'Remainder C', 'sales_amount': 40000, 'qty_sold': 4, 'qty_stock': 10, 'unit_price': 10000}
        ])
        res_b_boundary = calculate_pareto(df_b_boundary)
        self.assertEqual(res_b_boundary.loc[res_b_boundary['plu'] == 'A02', 'pareto_class'].values[0], 'A',
                         "Boundary crossing item at 80% must be Class A")
        self.assertEqual(res_b_boundary.loc[res_b_boundary['plu'] == 'B01', 'pareto_class'].values[0], 'B',
                         "Boundary crossing item at 95% threshold must be preserved in Class B")
        self.assertEqual(res_b_boundary.loc[res_b_boundary['plu'] == 'C01', 'pareto_class'].values[0], 'C')

        # 5. Zero-revenue items -> strictly Class C
        df_zeros = pd.DataFrame([
            {'plu': 'A01', 'name': 'Active Product', 'sales_amount': 100000, 'qty_sold': 10, 'qty_stock': 5, 'unit_price': 10000},
            {'plu': 'Z01', 'name': 'Zero Sales High Stock', 'sales_amount': 0, 'qty_sold': 0, 'qty_stock': 100, 'unit_price': 5000},
            {'plu': 'Z02', 'name': 'Zero Sales Zero Stock', 'sales_amount': 0, 'qty_sold': 0, 'qty_stock': 0, 'unit_price': 5000}
        ])
        res_zeros = calculate_pareto(df_zeros)
        self.assertEqual(res_zeros.loc[res_zeros['plu'] == 'A01', 'pareto_class'].values[0], 'A')
        self.assertEqual(res_zeros.loc[res_zeros['plu'] == 'Z01', 'pareto_class'].values[0], 'C')
        self.assertEqual(res_zeros.loc[res_zeros['plu'] == 'Z02', 'pareto_class'].values[0], 'C')

        # 6. Entire store with zero sales
        df_all_zeros = pd.DataFrame([
            {'plu': 'Z01', 'name': 'Dead 1', 'sales_amount': 0, 'qty_sold': 0, 'qty_stock': 10, 'unit_price': 5000},
            {'plu': 'Z02', 'name': 'Dead 2', 'sales_amount': 0, 'qty_sold': 0, 'qty_stock': 10, 'unit_price': 5000}
        ])
        res_all_zeros = calculate_pareto(df_all_zeros)
        self.assertTrue(all(res_all_zeros['pareto_class'] == 'C'))

        # 7. Empty DataFrame schema safety
        res_empty = calculate_pareto(pd.DataFrame())
        for col in ['rank_no', 'cum_sales', 'cum_pct', 'pareto_class']:
            self.assertIn(col, res_empty.columns)
        print("[OK] Test 09: Pareto Boundary & Dominant Item Classification PASSED")

if __name__ == '__main__':
    unittest.main()
