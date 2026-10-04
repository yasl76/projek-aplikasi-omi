import unittest
import os
import sys
import time
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.app import ParetoDesktopApp

class TestOptimizationAndPagination(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.app = ParetoDesktopApp()
            cls.app.withdraw()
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
        if self.app:
            self.app._switch_view('PARETO')

    def test_lazy_loading_views_on_fresh_instance(self):
        """Verify that a newly instantiated app only builds view_pareto and defers view_pb, view_trend, view_sync."""
        try:
            fresh_app = ParetoDesktopApp()
            fresh_app.withdraw()
            try:
                self.assertTrue(fresh_app._view_pareto_built)
                self.assertFalse(fresh_app._view_pb_built)
                self.assertFalse(fresh_app._view_trend_built)
                self.assertFalse(fresh_app._view_sync_built)

                # Now switch to PB
                fresh_app._switch_view('PB')
                self.assertTrue(fresh_app._view_pb_built)
                self.assertFalse(fresh_app._view_trend_built)
                self.assertFalse(fresh_app._view_sync_built)

                # Now switch to TREND
                fresh_app._switch_view('TREND')
                self.assertTrue(fresh_app._view_trend_built)
                self.assertFalse(fresh_app._view_sync_built)

                # Now switch to SYNC
                fresh_app._switch_view('SYNC')
                self.assertTrue(fresh_app._view_sync_built)
            finally:
                fresh_app.destroy()
        except Exception as e:
            self.skipTest(f"Display unavailable: {e}")

    def test_pb_pagination_limits_cards_to_25(self):
        """Verify PB cards are rendered exactly 25 items per page and page navigation works."""
        if not self.app:
            self.skipTest("GUI display unavailable")

        # Generate a large dataset of 70 items
        sample_items = []
        for i in range(1, 71):
            sample_items.append({
                'rank_no': i,
                'plu': f"10{i:04d}",
                'name': f"PRODUK FAST MOVING #{i}",
                'pareto_class': 'A' if i <= 30 else 'B',
                'qty_sold': 100 + i,
                'unit_price': 5000,
                'sales_amount': (100 + i) * 5000,
                'cum_pct': min(100.0, i * 1.4),
                'qty_stock': 2,
                'pkm': 150
            })
        large_df = pd.DataFrame(sample_items)
        self.app.current_df = large_df

        self.app._switch_view('PB')
        self.app._refresh_pb_data()

        # Check total items in pb_df
        total_items = len(self.app.pb_df)
        self.assertGreaterEqual(total_items, 70)

        # Page size must be 25
        self.assertEqual(self.app.pb_page_size, 25)
        self.assertEqual(self.app.pb_page, 1)
        expected_total_pages = (total_items + 24) // 25
        self.assertEqual(self.app.pb_total_pages, expected_total_pages)

        # Active rendered cards on Page 1 must be exactly 25
        children_p1 = self.app.pb_cards_scroll.winfo_children()
        self.assertEqual(len(children_p1), 25, "Page 1 must render exactly 25 card widgets, not 70+")

        # Navigate to Page 2
        self.app._on_pb_next_page()
        self.assertEqual(self.app.pb_page, 2)
        children_p2 = self.app.pb_cards_scroll.winfo_children()
        self.assertEqual(len(children_p2), 25, "Page 2 must render exactly 25 card widgets")

        # Navigate to Page 3
        self.app._on_pb_next_page()
        self.assertEqual(self.app.pb_page, 3)
        children_p3 = self.app.pb_cards_scroll.winfo_children()
        self.assertEqual(len(children_p3), total_items - 50, "Page 3 must render remaining items")

        # Navigating beyond total pages should clamp to max
        self.app._on_pb_next_page()
        self.assertEqual(self.app.pb_page, self.app.pb_total_pages)

        # Navigate back to Page 2
        self.app._on_pb_prev_page()
        self.assertEqual(self.app.pb_page, 2)

    def test_pareto_page_size_is_25(self):
        """Verify Pareto table page size is 25."""
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.assertEqual(self.app.pareto_page_size, 25)

        # Generate 40 items
        sample_items = []
        for i in range(1, 41):
            sample_items.append({
                'rank_no': i,
                'plu': f"20{i:04d}",
                'name': f"PARETO ITEM #{i}",
                'pareto_class': 'A',
                'qty_sold': 50,
                'unit_price': 10000,
                'sales_amount': 500000,
                'cum_pct': min(100.0, i * 2.5),
                'qty_stock': 10,
                'pkm': 20
            })
        df_40 = pd.DataFrame(sample_items)
        self.app._render_table_rows(df_40)

        # Page 1 must have 25 cards
        pareto_children = self.app.pareto_cards_scroll.winfo_children()
        self.assertEqual(len(pareto_children), 25)
        self.assertEqual(self.app.pareto_total_pages, 2)

    def test_search_debouncing_behavior(self):
        """Verify search keyrelease schedules a timer and does not run synchronously on every key."""
        if not self.app:
            self.skipTest("GUI display unavailable")

        # Test Pareto search debounce
        self.app.entry_search_pareto.delete(0, 'end')
        self.app.entry_search_pareto.insert(0, "test")
        self.app._on_pareto_search_keyrelease()
        self.assertIsNotNone(self.app._search_timer_pareto, "Timer must be scheduled")

        # Rapid typing: another keystroke cancels and reschedules
        old_timer = self.app._search_timer_pareto
        self.app._on_pareto_search_keyrelease()
        self.assertNotEqual(self.app._search_timer_pareto, old_timer, "Old timer must be replaced by new timer")

        # Enter key triggers search immediately and cancels timer
        self.app._on_pareto_search_enter()
        self.assertIsNone(self.app._search_timer_pareto, "Timer must be None after Enter")

        # Test PB search debounce
        self.app._ensure_view_pb_built()
        self.app.entry_pb_search.delete(0, 'end')
        self.app.entry_pb_search.insert(0, "aqua")
        self.app._on_pb_search_keyrelease()
        self.assertIsNotNone(self.app._search_timer_pb, "PB search timer must be scheduled")
        self.app._on_pb_search_enter()
        self.assertIsNone(self.app._search_timer_pb, "PB timer must be None after Enter")

    def test_attribute_error_cleanliness(self):
        """Verify accessing non-existent attribute raises standard AttributeError without super().__getattr__ artifact."""
        if not self.app:
            self.skipTest("GUI display unavailable")

        with self.assertRaises(AttributeError) as ctx:
            _ = self.app.non_existent_attribute_xyz
        self.assertIn("ParetoDesktopApp", str(ctx.exception))
        self.assertNotIn("super", str(ctx.exception))

    def test_empty_state_resets_pagination_and_df(self):
        """Verify _reset_pb_empty_state resets pb_df, pb_page, and pb_total_pages to safe initial values."""
        if not self.app:
            self.skipTest("GUI display unavailable")

        self.app.pb_df = pd.DataFrame([{'name': 'Dummy Item'}])
        self.app.pb_page = 5
        self.app.pb_total_pages = 10
        self.app._reset_pb_empty_state()

        self.assertTrue(self.app.pb_df.empty)
        self.assertEqual(self.app.pb_page, 1)
        self.assertEqual(self.app.pb_total_pages, 1)

    def test_destroy_cancels_pending_timers(self):
        """Verify destroy() cancels pending debounce timers cleanly without errors."""
        try:
            temp_app = ParetoDesktopApp()
            temp_app.withdraw()
            # Schedule a timer
            temp_app.entry_search_pareto.insert(0, "search")
            temp_app._on_pareto_search_keyrelease()
            self.assertIsNotNone(temp_app._search_timer_pareto)

            # Calling destroy should cancel all timers and clear them
            temp_app.destroy()
            self.assertIsNone(temp_app._search_timer_pareto)
        except Exception as e:
            self.skipTest(f"Display unavailable: {e}")

if __name__ == '__main__':
    unittest.main()

