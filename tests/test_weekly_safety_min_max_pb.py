import unittest
import os
import sys
import tempfile
import shutil
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import init_db, set_db_path, save_period_data
from src.pb_engine import (
    calculate_pb_recommendations,
    calculate_stock_health,
    export_pb_excel
)
from src.api import JsApi

class TestWeeklySafetyMinMaxPB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_test_pb_safety.db')
        set_db_path(cls.test_db_path)
        init_db()

        sample_df = pd.DataFrame([
            {'no': 1, 'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 180.0, 'unit_price': 3500.0, 'sales_amount': 630000.0, 'qty_stock': 5.0, 'pkm': 200.0, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
            {'no': 2, 'plu': '2002', 'name': 'BIMOLI MINYAK GORENG 2L', 'qty_sold': 12.0, 'unit_price': 38000.0, 'sales_amount': 456000.0, 'qty_stock': 2.0, 'pkm': 15.0, 'pareto_class': 'B', 'cum_pct': 85.0, 'rank_no': 2},
        ])
        p_info = {
            'period_label': 'Agustus 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-08-2026',
            'period_end': '31-08-2026',
            'year': 2026,
            'month_no': 8
        }
        cls.period_id = save_period_data(p_info, sample_df)

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        # Sample dataset imitating OMI POS items with varied velocity and stock levels
        self.data = pd.DataFrame([
            # 1. Aqua: Fast-moving Class A (Sold 180 pcs/mo -> DSV 6.0/day), Stock 5 pcs, PKM 200
            # v3.5.1 Dual-Axis SUPER_FAST: Safety Stock = ceil(6.0 * 5.0) = 30. Stock 5 <= 30 -> KRITIS
            {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'pareto_class': 'A', 'qty_stock': 5, 'pkm': 200, 'qty_sold': 180, 'unit_price': 3500},
            
            # 2. Minyak Goreng: Class B (Sold 12 pcs/mo -> DSV 0.4/day), Stock 3 pcs, PKM 15
            # v3.5.1 Dual-Axis FAST_QTY: Safety Stock = ceil(0.4 * 3.0) = 2. Min Stock = max(2, 3, ceil(0.4 * 6)) = 3 (or PKM 15 < target 12d).
            # Stock 3 > SS(2) and <= Min(3) -> REORDER (< Min Stock)
            {'plu': '2002', 'name': 'BIMOLI MINYAK GORENG 2L', 'pareto_class': 'B', 'qty_stock': 3, 'pkm': 15, 'qty_sold': 12, 'unit_price': 38000},
            
            # 3. OOS Item: Class A (Sold 90 pcs/mo), Stock 0 pcs, PKM 50 -> OOS
            {'plu': '1002', 'name': 'INDOMIE GORENG SPESIAL', 'pareto_class': 'A', 'qty_stock': 0, 'pkm': 50, 'qty_sold': 90, 'unit_price': 3100},
            
            # 4. Overload Item: Class C (Sold 2 pcs/mo -> DSV 0.067/day), Stock 80 pcs, PKM 10, Unit Price 10.000
            # DOH = 80 / 0.067 = 1200 days! Max Stock = ~10. Stock 80 >> Max Stock -> OVERLOAD
            {'plu': '5001', 'name': 'KACANG ATOM JADUL 100G', 'pareto_class': 'C', 'qty_stock': 80, 'pkm': 10, 'qty_sold': 2, 'unit_price': 10000},

            # 5. Rokok Sampoerna: Class A (Sold 20 pcs/mo -> DSV 0.67), Stock 50 pcs, PKM 60, Unit Price 32.000
            # DOH = 50 / 0.67 = 75 days. Stock 50 >> DOH 45 days -> OVERLOAD
            {'plu': '6006', 'name': 'ROKOK SAMPOERNA MILD', 'pareto_class': 'A', 'qty_stock': 50, 'pkm': 60, 'qty_sold': 20, 'unit_price': 32000},

            # 6. Fresh Roti (PLU 74): Sold 45, Stock 3, PKM 50 -> KRITIS
            {'plu': '7400010', 'name': 'SARI ROTI TAWAR SPESIAL', 'pareto_class': 'A', 'qty_stock': 3, 'pkm': 50, 'qty_sold': 45, 'unit_price': 15000},
            
            # 7. Dead stock item: Stock 0, Sold 0
            {'plu': '3003', 'name': 'BATTERY DISCONTINUED', 'pareto_class': 'C', 'qty_stock': 0, 'pkm': 0, 'qty_sold': 0, 'unit_price': 15000},
        ])

    def test_01_stock_health_formula_and_zones(self):
        """Test Safety Stock, Min Stock, Max Stock formulas and zone assignments."""
        # 1. Aqua: Class A with high velocity (v3.5.1 Dual-Axis SUPER_FAST: SS 5d, Target 15d)
        aqua_row = self.data[self.data['plu'] == '1001'].iloc[0]
        ss, min_s, max_s, zone, label, desc = calculate_stock_health(aqua_row)
        self.assertEqual(ss, 30, "Aqua safety stock should be 30 (6.0 DSV * 5.0 days)")
        self.assertGreaterEqual(min_s, ss, "Min stock must be >= safety stock")
        self.assertEqual(max_s, 90, "Max stock should be 15-day target (90) when PKM 200 exceeds 2x target")
        self.assertEqual(zone, "KRITIS", "Aqua stock 5 <= safety stock 30 should be KRITIS")
        self.assertIn("KRITIS", label)

        # 2. Minyak: Class B (v3.5.1 Dual-Axis FAST_QTY: SS 3d, Min max(SS, facing, LT+SS))
        minyak_row = self.data[self.data['plu'] == '2002'].iloc[0]
        ss_m, min_m, max_m, zone_m, label_m, desc_m = calculate_stock_health(minyak_row)
        self.assertEqual(ss_m, 2, "Minyak safety stock should be ceil(0.4 * 3.0) = 2")
        self.assertEqual(min_m, 3, "Minyak min stock should be max(2, 3, ceil(0.4 * 6)) = 3")
        self.assertEqual(zone_m, "REORDER", "Minyak stock 3 (above SS=2 and <= Min=3) should be REORDER")
        self.assertIn("REORDER", label_m)

        # 3. Indomie: OOS
        indomie_row = self.data[self.data['plu'] == '1002'].iloc[0]
        _, _, _, zone_i, label_i, _ = calculate_stock_health(indomie_row)
        self.assertEqual(zone_i, "OOS", "Indomie stock 0 must be OOS")

        # 4. Kacang Atom: Overload
        kacang_row = self.data[self.data['plu'] == '5001'].iloc[0]
        _, _, _, zone_k, label_k, _ = calculate_stock_health(kacang_row)
        self.assertEqual(zone_k, "OVERLOAD", "Kacang stock 80 with DOH 1200 days must be OVERLOAD")
        self.assertIn("OVERLOAD", label_k)

    def test_02_default_pb_excludes_overload_and_dead_stock(self):
        """Default Friday PB list must focus on restock (OOS, KRITIS, REORDER) and exclude OVERLOAD & DEAD STOCK."""
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='ALL')
        plus = pb_df['plu'].tolist()

        # Must include restock candidates
        self.assertIn('1001', plus, "Aqua must be in restock list")
        self.assertIn('2002', plus, "Minyak must be in restock list")
        self.assertIn('1002', plus, "Indomie (OOS) must be in restock list")
        self.assertIn('7400010', plus, "Sari Roti must be in restock list")

        # Must exclude dead stock and overload items from default restock list
        self.assertNotIn('3003', plus, "Dead stock item must not be in restock list")
        self.assertNotIn('5001', plus, "Overload item must not be in restock list")
        self.assertNotIn('6006', plus, "Overload item must not be in restock list")

        # Verify new metrics are populated in default run
        self.assertIn('total_overload', metrics)
        self.assertIn('total_overload_capital', metrics)
        self.assertIn('total_safety_kritis', metrics)
        self.assertIn('total_reorder', metrics)
        self.assertGreater(metrics['total_overload'], 0, "Metrics must detect presence of overload items in store")
        self.assertGreater(metrics['total_overload_capital'], 0.0, "Metrics must calculate stuck capital value")

    def test_03_overload_filter_and_stop_order(self):
        """When user selects OVERLOAD filter, engine returns overload items with order=0 (STOP ORDER)."""
        pb_overload, met_overload = calculate_pb_recommendations(
            self.data, threshold=10.0, stock_filter='OVERLOAD', category_tab='ALL'
        )
        plus = pb_overload['plu'].tolist()

        # Both overload items must be present
        self.assertIn('5001', plus, "Kacang Atom must appear in OVERLOAD filter")
        self.assertIn('6006', plus, "Sampoerna Mild must appear in OVERLOAD filter")
        self.assertNotIn('1001', plus, "Aqua must not appear in OVERLOAD filter")

        # Crucial check: Order recommendation for all overload items MUST BE 0!
        for _, row in pb_overload.iterrows():
            self.assertEqual(row['rekomendasi_order'], 0, f"Overload item {row['plu']} must have order_qty = 0")
            self.assertEqual(row['estimasi_biaya'], 0.0, f"Overload item {row['plu']} must have estimasi_biaya = 0")
            self.assertEqual(row['stock_zone'], 'OVERLOAD')
            self.assertIn('OVERLOAD', row['status_urgensi'])

    def test_04_kritis_and_reorder_filters(self):
        """Testing KRITIS and REORDER stock sensitivity filters."""
        # KRITIS filter: should only return OOS and KRITIS
        pb_kritis, _ = calculate_pb_recommendations(self.data, stock_filter='KRITIS')
        kritis_plus = pb_kritis['plu'].tolist()
        self.assertIn('1001', kritis_plus) # Aqua (KRITIS)
        self.assertIn('1002', kritis_plus) # Indomie (OOS)
        self.assertNotIn('2002', kritis_plus) # Minyak is REORDER, not KRITIS

        # REORDER filter: returns OOS, KRITIS, and REORDER
        pb_reorder, _ = calculate_pb_recommendations(self.data, stock_filter='REORDER')
        reorder_plus = pb_reorder['plu'].tolist()
        self.assertIn('1001', reorder_plus)
        self.assertIn('1002', reorder_plus)
        self.assertIn('2002', reorder_plus) # Minyak (REORDER) included

    def test_05_api_bridge_serialization(self):
        """Testing that api.get_pb_data serializes all min-max and zone properties cleanly."""
        api = JsApi()
        periods = api.get_periods().get("periods", [])
        if not periods:
            self.skipTest("No periods in DB to test API")

        pid = periods[-1]["id"]
        res = api.get_pb_data(pid, stock_filter='ALL')
        self.assertTrue(res.get("success"))
        metrics = res.get("metrics", {})
        self.assertIn('total_overload', metrics)
        self.assertIn('total_overload_capital', metrics)
        self.assertIn('total_safety_kritis', metrics)
        self.assertIn('total_reorder', metrics)

        items = res.get("items", [])
        if items:
            sample = items[0]
            self.assertIn('safety_stock', sample)
            self.assertIn('min_stock', sample)
            self.assertIn('max_stock', sample)
            self.assertIn('stock_zone', sample)
            self.assertIn('stock_zone_label', sample)
            self.assertIn('stock_zone_desc', sample)
            self.assertGreaterEqual(sample['min_stock'], sample['safety_stock'])
            self.assertGreaterEqual(sample['max_stock'], sample['min_stock'])

    def test_06_excel_export_contains_min_max_columns(self):
        """Testing that exported Excel file has valid headers and content with new min-max data."""
        import openpyxl
        pb_df, metrics = calculate_pb_recommendations(self.data, threshold=10.0, category_tab='ALL')
        out_file = "test_weekly_safety_output.xlsx"
        try:
            res_path = export_pb_excel(pb_df, metrics, out_file, "Minggu I Oktober 2026")
            self.assertTrue(os.path.exists(res_path))
            wb = openpyxl.load_workbook(res_path)
            ws = wb.active
            headers = [cell.value for cell in ws[7]]
            self.assertIn("Safety Stock", headers)
            self.assertIn("Min Stock", headers)
            self.assertIn("Max Stock", headers)
            self.assertIn("Status & Zona Stok", headers)
            wb.close()
        finally:
            if os.path.exists(out_file):
                os.remove(out_file)

if __name__ == '__main__':
    unittest.main()

