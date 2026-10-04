import unittest
import os
import sys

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

    def test_pb_category_tab_switching(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.app._switch_view('PB')

        # Test Reguler DC Tab
        self.app._on_pb_category_changed("🏬 Reguler DC Indogrosir")
        self.assertEqual(self.app.pb_category_tab, 'REGULER_DC')

        # Test PLU 74 Tab
        self.app._on_pb_category_changed("🍞 Khusus PLU 74 (Grosir/Roti)")
        self.assertEqual(self.app.pb_category_tab, 'PLU_74')

        # Test Semua Fast Moving Tab
        self.app._on_pb_category_changed("🏢 Semua Fast Moving")
        self.assertEqual(self.app.pb_category_tab, 'ALL')

    def test_pb_slider_and_filter_controls(self):
        if not self.app:
            self.skipTest("GUI display unavailable")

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

if __name__ == '__main__':
    unittest.main()

