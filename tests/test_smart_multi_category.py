import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.pb_engine import (
    classify_retail_category,
    calculate_pb_recommendations,
    CATEGORY_CONFIG
)

class TestSmartMultiCategory(unittest.TestCase):
    def test_classify_retail_category(self):
        self.assertEqual(classify_retail_category("AQUA AIR MINERAL 600ML", "1001"), "BEVERAGES")
        self.assertEqual(classify_retail_category("BIMOLI MINYAK GORENG 2L", "2001"), "SEMBAKO")
        self.assertEqual(classify_retail_category("CHITATO SAPI PANGGANG 68G", "3001"), "SNACK")
        self.assertEqual(classify_retail_category("BIORE SABUN MANDI 450ML", "4001"), "PERSONAL_CARE")
        self.assertEqual(classify_retail_category("SAMPOERNA A MILD 16", "5001"), "TOBACCO")
        self.assertEqual(classify_retail_category("SARI ROTI TAWAR SPESIAL", "7400010"), "FRESH_BAKERY")
        self.assertEqual(classify_retail_category("KANCING BAJU PLASTIK", "9901"), "GENERAL")

    def test_multi_category_replenishment_fairness(self):
        # Test case: Mineral water vs Cooking Oil vs Snack vs Soap
        test_df = pd.DataFrame([
            # Aqua: Stock 64, Sold 273 (DSV = 9.1/d, DOH = 7.0d) -> Must pass despite Stock 64 > 10!
            {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'pareto_class': 'A', 'qty_stock': 64, 'pkm': 60, 'qty_sold': 273, 'unit_price': 3500},
            # Bimoli: Stock 2, Sold 5 (DSV = 0.17/d, DOH = 12d, STR = 71.4%) -> Must pass via Below Facing!
            {'plu': '2001', 'name': 'BIMOLI MINYAK GORENG 2L', 'pareto_class': 'B', 'qty_stock': 2, 'pkm': 14, 'qty_sold': 5, 'unit_price': 38000},
            # Snack Chitato: Stock 2, Sold 6 (DSV = 0.2/d, DOH = 10d, STR = 75%) -> Must pass!
            {'plu': '3001', 'name': 'CHITATO RASA SAPI 68G', 'pareto_class': 'B', 'qty_stock': 2, 'pkm': 10, 'qty_sold': 6, 'unit_price': 11500},
            # Inactive Class C: Stock 1, Sold 2 (gate requires >= 3 for care) -> Must be blocked!
            {'plu': '4001', 'name': 'SABUN BATANG ANTIK', 'pareto_class': 'C', 'qty_stock': 1, 'pkm': 0, 'qty_sold': 2, 'unit_price': 4000},
            # Active Class C: Stock 1, Sold 10 -> Must pass!
            {'plu': '5001', 'name': 'SNACK VIRAL PEDAS', 'pareto_class': 'C', 'qty_stock': 1, 'pkm': 0, 'qty_sold': 10, 'unit_price': 8000},
        ])

        pb_df, metrics = calculate_pb_recommendations(test_df, threshold=10.0, category_tab='ALL')
        plu_list = pb_df['plu'].tolist()

        self.assertIn('1001', plu_list, "High-volume Aqua with DOH 7 days must pass")
        self.assertIn('2001', plu_list, "Cooking oil with low stock must pass")
        self.assertIn('3001', plu_list, "Snack with low stock must pass")
        self.assertNotIn('4001', plu_list, "Inactive Class C soap must be blocked")
        self.assertIn('5001', plu_list, "Active Class C snack must pass")

    def test_budget_capping(self):
        test_df = pd.DataFrame([
            # Item 1: OOS urgent
            {'plu': '1001', 'name': 'AQUA 600ML', 'pareto_class': 'A', 'qty_stock': 0, 'pkm': 20, 'qty_sold': 50, 'unit_price': 3000},
            # Item 2: Expensive oil
            {'plu': '2001', 'name': 'BIMOLI 2L', 'pareto_class': 'A', 'qty_stock': 1, 'pkm': 5, 'qty_sold': 10, 'unit_price': 40000},
            # Item 3: Luxury tobacco
            {'plu': '3001', 'name': 'ROKOK MARLBORO', 'pareto_class': 'B', 'qty_stock': 2, 'pkm': 10, 'qty_sold': 15, 'unit_price': 45000},
        ])

        # Test without cap
        pb_all, met_all = calculate_pb_recommendations(test_df, threshold=10.0, max_budget=0.0)
        self.assertEqual(len(pb_all), 3)

        # Test with tight budget capping (e.g. 100,000)
        pb_capped, met_capped = calculate_pb_recommendations(test_df, threshold=10.0, max_budget=100000.0)
        self.assertLessEqual(met_capped['total_estimasi_budget'], 100000.0)
        self.assertIn('1001', pb_capped['plu'].tolist(), "Tier 1 OOS item must be prioritized")

if __name__ == '__main__':
    unittest.main()
