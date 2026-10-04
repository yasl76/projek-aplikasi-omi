import unittest
import os
import sys
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.app import ParetoDesktopApp

class TestUISidebarAndPB(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Initialize app instance once for testing UI components
        try:
            cls.app = ParetoDesktopApp()
            cls.app.withdraw() # Headless/hidden window
        except Exception as e:
            cls.app = None
            print(f"Skipping GUI test if display not available: {e}")

    @classmethod
    def tearDownClass(cls):
        if cls.app:
            try:
                cls.app.destroy()
            except Exception:
                pass

    def setUp(self):
        # Ensure test isolation between methods
        if self.app:
            self.app._switch_view('PARETO')

    def test_sidebar_initial_state_and_navigation(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        # Initial view must be PARETO
        self.assertEqual(self.app.current_view, 'PARETO')
        self.assertEqual(self.app.view_pareto.winfo_manager(), 'pack')
        self.assertEqual(self.app.view_pb.winfo_manager(), '')

        # Switch to PB View
        self.app._switch_view('PB')
        self.assertEqual(self.app.current_view, 'PB')
        self.assertEqual(self.app.view_pb.winfo_manager(), 'pack')
        self.assertEqual(self.app.view_pareto.winfo_manager(), '')

        # Switch to TREND View
        self.app._switch_view('TREND')
        self.assertEqual(self.app.current_view, 'TREND')
        self.assertEqual(self.app.view_trend.winfo_manager(), 'pack')

        # Switch to SYNC View
        self.app._switch_view('SYNC')
        self.assertEqual(self.app.current_view, 'SYNC')
        self.assertEqual(self.app.view_sync.winfo_manager(), 'pack')

        # Switch back to PARETO View
        self.app._switch_view('PARETO')
        self.assertEqual(self.app.current_view, 'PARETO')
        self.assertEqual(self.app.view_pareto.winfo_manager(), 'pack')

    def test_pb_default_category_and_tab_switching(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.app._switch_view('PB')

        # Verify default PB tab is targeted at Reguler DC POS OMI
        self.assertEqual(self.app.pb_category_tab, 'REGULER_DC')

        # Test New Label: Order POS OMI (Reguler DC)
        self.app._on_pb_category_changed("🏬 Order POS OMI (Reguler DC)")
        self.assertEqual(self.app.pb_category_tab, 'REGULER_DC')

        # Test New Label: Supplier Langsung (Monitoring Retur)
        self.app._on_pb_category_changed("🍞 Supplier Langsung (Monitoring Retur)")
        self.assertEqual(self.app.pb_category_tab, 'PLU_74')

        # Test New Label: Semua Fast Moving
        self.app._on_pb_category_changed("🏢 Semua Fast Moving")
        self.assertEqual(self.app.pb_category_tab, 'ALL')

        # Test Backward-Compatible Labels
        self.app._on_pb_category_changed("🏬 Reguler DC Indogrosir")
        self.assertEqual(self.app.pb_category_tab, 'REGULER_DC')

        self.app._on_pb_category_changed("🍞 Khusus PLU 74 (Grosir/Roti)")
        self.assertEqual(self.app.pb_category_tab, 'PLU_74')

    def test_pb_slider_and_filter_controls(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.app._switch_view('PB')

        # Slider changed to 15
        self.app._on_pb_slider_changed(15.0)
        self.assertEqual(self.app.pb_threshold, 15)
        self.assertEqual(self.app.lbl_pb_slider_val.cget("text"), "15 Pcs")

        # Urgency Filter OOS
        self.app._on_pb_urgency_changed("🔴 Habis (OOS)")
        self.assertEqual(self.app.pb_urgency_filter, 'OOS')

        # Class Filter A
        self.app._on_pb_class_filter_changed("Kelas A")
        self.assertEqual(self.app.pb_class_filter, 'A')

    def test_card_row_containers_exist_and_no_legacy_treeview(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        # Verify modern card scroll containers exist
        self.assertTrue(hasattr(self.app, 'pareto_cards_scroll'), "pareto_cards_scroll must exist")
        self.assertTrue(hasattr(self.app, 'pb_cards_scroll'), "pb_cards_scroll must exist")
        self.assertTrue(hasattr(self.app, 'monthly_strip_frame'), "monthly_strip_frame must exist")
        self.assertTrue(hasattr(self.app, 'monthly_cards_container'), "monthly_cards_container must exist")

        # Verify legacy white Treeviews are completely eliminated
        self.assertIsNone(self.app.tree, "Legacy self.tree should be None (replaced by Card-Rows)")
        self.assertIsNone(self.app.pb_tree, "Legacy self.pb_tree should be None (replaced by Card-Rows)")

    def test_card_row_rendering_and_pagination(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        sample_df = pd.DataFrame([
            {
                'rank_no': 1, 'plu': '100101', 'name': 'AQUA AIR MINERAL 600ML',
                'pareto_class': 'A', 'qty_sold': 120, 'unit_price': 3500,
                'sales_amount': 420000, 'cum_pct': 30.0, 'qty_stock': 2, 'pkm': 150
            },
            {
                'rank_no': 2, 'plu': '740102', 'name': 'SARI ROTI TAWAR SPESIAL',
                'pareto_class': 'A', 'qty_sold': 45, 'unit_price': 15000,
                'sales_amount': 675000, 'cum_pct': 78.0, 'qty_stock': 0, 'pkm': 50
            },
            {
                'rank_no': 3, 'plu': '200103', 'name': 'BIMOLI MINYAK GORENG 2L',
                'pareto_class': 'B', 'qty_sold': 15, 'unit_price': 38000,
                'sales_amount': 570000, 'cum_pct': 92.0, 'qty_stock': 3, 'pkm': 20
            }
        ])

        self.app.current_df = sample_df
        self.app.display_df = sample_df

        # Test Pareto Card-Row rendering
        self.app._render_table_rows(sample_df)
        pareto_children = self.app.pareto_cards_scroll.winfo_children()
        self.assertEqual(len(pareto_children), 3, "Must render exactly 3 card rows in Pareto screen")

        # Test PB Card-Row rendering
        self.app._switch_view('PB')
        self.app._refresh_pb_data()
        pb_children = self.app.pb_cards_scroll.winfo_children()
        self.assertGreater(len(pb_children), 0, "Must render card rows for PB recommendations")

    def test_monthly_summary_strip_under_chart(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.app._switch_view('TREND')
        self.app.selected_item_name = "AQUA AIR MINERAL 600ML"
        self.app.selected_item_plu = "100101"
        self.app.filtered_items_map = {
            "[100101] AQUA AIR MINERAL 600ML (Kelas A)": {
                'plu': '100101', 'name': 'AQUA AIR MINERAL 600ML', 'pareto_class': 'A'
            }
        }
        self.app._refresh_trend_chart_and_recommendation()

        # Verify monthly summary strip container is active
        self.assertTrue(hasattr(self.app, 'monthly_cards_container'))

if __name__ == '__main__':
    unittest.main()

