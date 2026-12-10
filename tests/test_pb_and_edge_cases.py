import unittest
import os
import sys
import tempfile
import shutil
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import init_db, set_db_path
from src.category_engine import is_ttn_item
from src.api import JsApi
from src.parser import parse_excel_file, validate_parsed_sales_report
from src.pb_engine import calculate_pb_recommendations

class TestPbAndEdgeCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        orig_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_test_pb_and_edge_cases.db')
        if os.path.exists(orig_db):
            shutil.copyfile(orig_db, cls.test_db_path)
            
        set_db_path(cls.test_db_path)
        init_db()
        cls.api = JsApi()
        periods_res = cls.api.get_periods()
        cls.periods = periods_res.get("periods", [])
        cls.valid_period_id = cls.periods[0]["id"] if cls.periods else None

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_get_pb_data_all_categories(self):
        if not self.valid_period_id:
            self.skipTest("No periods in database")

        res = self.api.get_pb_data(self.valid_period_id, category_tab='ALL')
        self.assertTrue(res.get("success"), f"Failed get_pb_data: {res}")
        self.assertIn("metrics", res)
        self.assertIn("items", res)
        self.assertIn("period_label", res)

        metrics = res["metrics"]
        self.assertIn("total_kritis", metrics)
        self.assertIn("total_oos", metrics)
        self.assertIn("total_estimasi_budget", metrics)
        self.assertIn("total_order_units", metrics)

    def test_get_pb_data_filtered_categories(self):
        if not self.valid_period_id:
            self.skipTest("No periods in database")

        # Test Fresh Titan PLU 74 / TTN filter
        res_74 = self.api.get_pb_data(self.valid_period_id, category_tab='PLU_74')
        self.assertTrue(res_74.get("success"))
        for item in res_74["items"]:
            self.assertTrue(
                is_ttn_item(item.get("plu"), item.get("name"), divisi_code=item.get("divisi_code")),
                f"Item {item['plu']} ({item['name']}) is not a valid v3 TTN item",
            )

        # Test Reguler DC filter
        res_reg = self.api.get_pb_data(self.valid_period_id, category_tab='REGULER')
        self.assertTrue(res_reg.get("success"))
        for item in res_reg["items"]:
            self.assertEqual(item["category_type"], "REGULER_DC")

    def test_get_pb_data_urgency_filters(self):
        if not self.valid_period_id:
            self.skipTest("No periods in database")

        # Test KRITIS urgency
        res_kritis = self.api.get_pb_data(self.valid_period_id, urgency_filter='KRITIS')
        self.assertTrue(res_kritis.get("success"))
        for item in res_kritis["items"]:
            self.assertEqual(item["urgency_level"], "KRITIS")

    def test_channel_segregation_dc_vs_plu74(self):
        # Pick the rich period with full item portfolio
        rich_pid = max(self.periods, key=lambda x: x.get('total_items', 0))['id'] if self.periods else self.valid_period_id
        if not rich_pid:
            self.skipTest("No periods in database")

        # Tab 1: DC Indogrosir (Reguler DC)
        res_dc = self.api.get_pb_data(rich_pid, channel_tab='DC')
        self.assertTrue(res_dc.get("success"))
        dc_items = res_dc["items"]
        self.assertGreater(len(dc_items), 0, "DC Indogrosir should have PB items")
        for item in dc_items:
            self.assertEqual(item["category_type"], "REGULER_DC")

        # Tab 2: Belanja Manual PLU 74 (Fresh Titan / In-House)
        res_74 = self.api.get_pb_data(rich_pid, channel_tab='PLU_74')
        self.assertTrue(res_74.get("success"))
        items_74 = res_74["items"]
        self.assertGreater(len(items_74), 0, "PLU 74 should have items in rich dataset")
        for item in items_74:
            self.assertTrue(
                is_ttn_item(item.get("plu"), item.get("name"), divisi_code=item.get("divisi_code")),
                f"Item {item['plu']} ({item['name']}) must be a valid v3 TTN item",
            )
            self.assertEqual(item["category_type"], "PLU_74")

    def test_stock_sensitivity_filters(self):
        rich_pid = max(self.periods, key=lambda x: x.get('total_items', 0))['id'] if self.periods else self.valid_period_id
        if not rich_pid:
            self.skipTest("No periods in database")

        # 1. OOS filter
        res_oos = self.api.get_pb_data(rich_pid, stock_filter='OOS')
        self.assertTrue(res_oos.get("success"))
        for item in res_oos["items"]:
            self.assertLessEqual(item["qty_stock"], 0, f"OOS item {item['plu']} must have stock <= 0")

        # 2. Fast Moving Kritis (<50% PKM)
        res_fm = self.api.get_pb_data(rich_pid, stock_filter='FAST_MOVING_50')
        self.assertTrue(res_fm.get("success"))
        for item in res_fm["items"]:
            self.assertIn(item["urgency_rank"], [1, 2], f"Item {item['plu']} must be Tier 1 or Tier 2")

        # 3. Stock Menipis (<75% PKM)
        res_low = self.api.get_pb_data(rich_pid, stock_filter='LOW_STOCK_75')
        self.assertTrue(res_low.get("success"))
        for item in res_low["items"]:
            self.assertIn(item["urgency_rank"], [1, 2, 3])

    def test_stock_pkm_ratio_and_kpi_metrics(self):
        rich_pid = max(self.periods, key=lambda x: x.get('total_items', 0))['id'] if self.periods else self.valid_period_id
        if not rich_pid:
            self.skipTest("No periods in database")

        res = self.api.get_pb_data(rich_pid, channel_tab='DC')
        self.assertTrue(res.get("success"))
        metrics = res["metrics"]
        self.assertIn("total_fast_moving_kritis", metrics)
        self.assertIn("total_stok_menipis", metrics)
        self.assertIn("total_reguler_dc", metrics)
        self.assertIn("total_plu_74", metrics)
        self.assertGreater(metrics["total_reguler_dc"], 0)

        # Check stock_pkm_ratio calculation
        for item in res["items"][:15]:
            if item["pkm"] > 0:
                expected_ratio = round((item["qty_stock"] / item["pkm"]) * 100.0, 1)
                self.assertEqual(item["stock_pkm_ratio"], expected_ratio)

    def test_excel_export_custom_headers_for_channels(self):
        import openpyxl
        rich_pid = max(self.periods, key=lambda x: x.get('total_items', 0))['id'] if self.periods else self.valid_period_id
        if not rich_pid:
            self.skipTest("No periods in database")

        from src.database import get_period_items
        from src.pb_engine import calculate_pb_recommendations, export_pb_excel

        df = get_period_items(rich_pid)
        pb_dc, met_dc = calculate_pb_recommendations(df, channel_tab='DC')
        pb_74, met_74 = calculate_pb_recommendations(df, channel_tab='PLU_74')

        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tf_dc:
            path_dc = tf_dc.name
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tf_74:
            path_74 = tf_74.name

        try:
            export_pb_excel(pb_dc, met_dc, path_dc, "Agustus 2026", channel_tab='DC')
            wb_dc = openpyxl.load_workbook(path_dc)
            self.assertEqual(wb_dc.active.title, "Formulir PB Indogrosir")
            self.assertIn("INDOGROSIR", wb_dc.active["A1"].value)
            wb_dc.close()

            export_pb_excel(pb_74, met_74, path_74, "Agustus 2026", channel_tab='PLU_74')
            wb_74 = openpyxl.load_workbook(path_74)
            self.assertEqual(wb_74.active.title, "Belanja Manual PLU 74")
            self.assertIn("BELANJA MANUAL", wb_74.active["A1"].value)
            wb_74.close()
        finally:
            if os.path.exists(path_dc):
                os.remove(path_dc)
            if os.path.exists(path_74):
                os.remove(path_74)

    def test_get_pb_data_invalid_period_id(self):
        res = self.api.get_pb_data(999999)
        self.assertFalse(res.get("success"))
        self.assertIn("error", res)

    def test_invalid_excel_file_rejection(self):
        # Create a dummy non-sales excel file
        dummy_df = pd.DataFrame({
            'Employee_Name': ['Budi', 'Siti', 'Agus'],
            'Salary': [5000000, 4500000, 6000000],
            'Department': ['HR', 'Finance', 'IT']
        })
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tf:
            temp_path = tf.name

        try:
            dummy_df.to_excel(temp_path, index=False)
            with self.assertRaises(ValueError) as ctx:
                parse_excel_file(temp_path)
            self.assertIn("ditolak", str(ctx.exception))
        finally:
            if os.path.exists(temp_path):
                os.remove(temp_path)

if __name__ == '__main__':
    unittest.main()


