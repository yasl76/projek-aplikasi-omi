import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.pb_engine import (
    calculate_pb_recommendations,
    generate_whatsapp_summary,
    export_pb_excel
)

class TestPBEngine(unittest.TestCase):
    def setUp(self):
        # Sample dataset imitating OMI POS items
        self.data = pd.DataFrame([
            # 1. Aqua 600ml: Class A, Sold 180, Stock 5 -> STR = 180 / 185 = 97.3% (PASS: Fast Moving A)
            {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'pareto_class': 'A', 'qty_stock': 5, 'pkm': 200, 'qty_sold': 180, 'unit_price': 3500},
            # 2. Minyak Goreng 2L: Class B, Sold 12, Stock 2 -> STR = 12 / 14 = 85.7% (PASS: Fast Moving B)
            {'plu': '2002', 'name': 'BIMOLI MINYAK GORENG 2L', 'pareto_class': 'B', 'qty_stock': 2, 'pkm': 15, 'qty_sold': 12, 'unit_price': 38000},
            # 3. Dead stock item: Stock 0, Sold 0 -> (BLOCKED: qty_sold == 0)
            {'plu': '3003', 'name': 'BATTERY DISCONTINUED', 'pareto_class': 'C', 'qty_stock': 0, 'pkm': 0, 'qty_sold': 0, 'unit_price': 15000},
            # 4. Slow moving Class C: Stock 1, Sold 2 -> STR = 2/3 = 66.7% (BLOCKED: STR < 75% & C sold < 5)
            {'plu': '4004', 'name': 'SABUN BATANG ANTIK', 'pareto_class': 'C', 'qty_stock': 1, 'pkm': 0, 'qty_sold': 2, 'unit_price': 4000},
            # 5. Trending Class C: Stock 1, Sold 10 -> STR = 10/11 = 90.9% (PASS: C surge sold >= 5)
            {'plu': '5005', 'name': 'SNACK VIRAL PEDAS', 'pareto_class': 'C', 'qty_stock': 1, 'pkm': 0, 'qty_sold': 10, 'unit_price': 10000},
            # 6. Fresh / Sari Roti (PLU 74): Sold 45, Stock 3 -> STR = 45/48 = 93.8% (PASS: PLU_74)
            {'plu': '7400010', 'name': 'SARI ROTI TAWAR SPESIAL', 'pareto_class': 'A', 'qty_stock': 3, 'pkm': 50, 'qty_sold': 45, 'unit_price': 15000},
            # 7. Slow Class A with big stock: Stock 50, Sold 20 -> STR = 20/70 = 28.6% (BLOCKED: Stock > threshold 10 and STR < 75%)
            {'plu': '6006', 'name': 'ROKOK SAMPOERNA MILD', 'pareto_class': 'A', 'qty_stock': 50, 'pkm': 60, 'qty_sold': 20, 'unit_price': 32000},
        ])

    def test_str_and_dead_stock_elimination(self):
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='ALL')
        
        plu_list = pb_df['plu'].tolist()
        # Verify Aqua, Minyak, Snack Viral, and Sari Roti are included
        self.assertIn('1001', plu_list)
        self.assertIn('2002', plu_list)
        self.assertIn('5005', plu_list)
        self.assertIn('7400010', plu_list)
        
        # Verify dead stock and slow items are excluded
        self.assertNotIn('3003', plu_list, "Dead stock with 0 sold must never appear")
        self.assertNotIn('4004', plu_list, "Slow moving C with low STR must not appear")
        self.assertNotIn('6006', plu_list, "High stock items must not appear")

    def test_category_segregation_plu_74(self):
        # 1. Reguler DC only
        pb_reg, met_reg = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='REGULER_DC')
        reg_plus = pb_reg['plu'].tolist()
        self.assertIn('1001', reg_plus)
        self.assertIn('2002', reg_plus)
        self.assertNotIn('7400010', reg_plus, "PLU 74 must not appear in REGULER_DC tab")

        # 2. PLU 74 only
        pb_74, met_74 = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='PLU_74')
        plus_74 = pb_74['plu'].tolist()
        self.assertEqual(len(plus_74), 1)
        self.assertIn('7400010', plus_74)
        self.assertNotIn('1001', plus_74)

    def test_order_recommendation_and_metrics(self):
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='ALL')
        
        # Aqua: sold 180/mo (dsv=6.0) -> v3.5.1 Dual-Axis 15-day target = 90 (PKM 200 exceeds 2x target), stock 5 -> order = 85
        aqua = pb_df[pb_df['plu'] == '1001'].iloc[0]
        self.assertEqual(aqua['rekomendasi_order'], 85)
        
        # Minyak: sold 12/mo (dsv=0.4), Cls B FAST_QTY -> 12-day target = 5 (PKM 15 = 37.5d exceeds 2x guard), stock 2 -> order = 3
        minyak = pb_df[pb_df['plu'] == '2002'].iloc[0]
        self.assertEqual(minyak['rekomendasi_order'], 3)

        self.assertGreater(metrics['total_kritis'], 0)
        self.assertGreater(metrics['total_order_units'], 0)
        self.assertGreater(metrics['total_estimasi_budget'], 0.0)

    def test_whatsapp_summary_formatting(self):
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='REGULER_DC')
        summary = generate_whatsapp_summary(pb_df, metrics, "04-10-2026", "OMI TITAN", "Reguler DC")
        
        self.assertIn("PURCHASE BOOKING (PB) HARI JUMAT", summary)
        self.assertIn("OMI TITAN", summary)
        self.assertIn("AQUA", summary)

    def test_excel_export(self):
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='ALL')
        test_file = "test_pb_output.xlsx"
        try:
            res_path = export_pb_excel(pb_df, metrics, test_file, "04-10-2026")
            self.assertTrue(os.path.exists(res_path))
            self.assertGreater(os.path.getsize(res_path), 1000)
        finally:
            if os.path.exists(test_file):
                os.remove(test_file)

if __name__ == '__main__':
    unittest.main()

