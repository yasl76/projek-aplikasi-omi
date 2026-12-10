"""
test_ui_declutter_m3.py - Comprehensive DOM contract & decluttering verification
Verifies Milestone 3 frontend deliverables:
1. Obsolete #pareto-prefix-select removal from HTML and JS
2. Dead PB spans (#pb-kpi-total, #pb-channel-pill-label, #pb-kpi-dept-sub) removal
3. Redundant #trend-item-select removal from HTML and JS
4. Dedicated TTN Stock Tracking Tab UI (#view-ttn) and KPI cards
5. TTN Stock History Modal (#ttn-history-modal)
6. frontend/js/ttn.js existence and inclusion
7. data-nav attributes on sidebar and mobile navigation
8. Semantic navigation call sites without fragile array index lookups
9. Top 50 & Flop 50 mode bar, metric pills, and divider rows in HTML & JS
10. CSS divider banners, rank badges, status badges, and mobile 390px media queries
"""

import os
import re
import unittest
from html.parser import HTMLParser

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML_PATH = os.path.join(BASE_DIR, 'frontend', 'index.html')
CSS_FILE_PATHS = [
    os.path.join(BASE_DIR, 'frontend', 'css', name)
    for name in ('base.css', 'components.css', 'views.css', 'responsive.css')
]
TTN_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'ttn.js')
PARETO_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'pareto.js')
APP_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'app.js')
PB_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'pb.js')
TREND_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'trend.js')
DASHBOARD_JS_PATH = os.path.join(BASE_DIR, 'frontend', 'js', 'dashboard.js')


class SimpleDomInspector(HTMLParser):
    """Minimal HTML parser to inspect tags, IDs, classes, and attributes."""
    def __init__(self):
        super().__init__()
        self.elements_by_id = {}
        self.nav_buttons = []
        self.mobile_nav_buttons = []
        self.script_srcs = []
        self.all_tags = []

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        self.all_tags.append((tag, attr_dict))

        if 'id' in attr_dict:
            self.elements_by_id[attr_dict['id']] = {
                'tag': tag,
                'attrs': attr_dict
            }

        classes = attr_dict.get('class', '').split()
        if 'nav-btn' in classes:
            self.nav_buttons.append(attr_dict)
        if 'mobile-nav-btn' in classes:
            self.mobile_nav_buttons.append(attr_dict)

        if tag == 'script' and 'src' in attr_dict:
            self.script_srcs.append(attr_dict['src'])


class TestUiDeclutterM3(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(INDEX_HTML_PATH, 'r', encoding='utf-8') as f:
            cls.html_content = f.read()

        css_parts = []
        for css_path in CSS_FILE_PATHS:
            with open(css_path, 'r', encoding='utf-8') as f:
                css_parts.append(f.read())
        cls.css_content = "\n".join(css_parts)

        with open(PARETO_JS_PATH, 'r', encoding='utf-8') as f:
            cls.pareto_js_content = f.read()

        with open(APP_JS_PATH, 'r', encoding='utf-8') as f:
            cls.app_js_content = f.read()

        with open(PB_JS_PATH, 'r', encoding='utf-8') as f:
            cls.pb_js_content = f.read()

        with open(TREND_JS_PATH, 'r', encoding='utf-8') as f:
            cls.trend_js_content = f.read()

        with open(DASHBOARD_JS_PATH, 'r', encoding='utf-8') as f:
            cls.dashboard_js_content = f.read()

        cls.dom = SimpleDomInspector()
        cls.dom.feed(cls.html_content)

    def test_pareto_prefix_select_completely_removed(self):
        """Feature 9: #pareto-prefix-select must not exist in index.html and pareto.js must not read/write it."""
        self.assertNotIn('id="pareto-prefix-select"', self.html_content)
        self.assertNotIn('pareto-prefix-select', self.dom.elements_by_id)
        # Verify pareto.js does not query or mutate pareto-prefix-select
        self.assertNotIn("document.getElementById('pareto-prefix-select')", self.pareto_js_content)
        self.assertNotIn('paretoPrefixFilter', self.pareto_js_content)

    def test_dead_pb_spans_completely_removed(self):
        """Feature 9: Dead hidden spans #pb-kpi-total, #pb-channel-pill-label, #pb-kpi-dept-sub must be removed."""
        self.assertNotIn('pb-kpi-total', self.dom.elements_by_id)
        self.assertNotIn('pb-channel-pill-label', self.dom.elements_by_id)
        self.assertNotIn('pb-kpi-dept-sub', self.dom.elements_by_id)

        # Verify pb.js does not update these dead elements
        self.assertNotIn("pb-kpi-total", self.pb_js_content)
        self.assertNotIn("pb-channel-pill-label", self.pb_js_content)
        self.assertNotIn("pb-kpi-dept-sub", self.pb_js_content)

    def test_trend_item_select_completely_removed(self):
        """Feature 9: Redundant #trend-item-select dropdown must be removed from HTML and JS."""
        self.assertNotIn('trend-item-select', self.dom.elements_by_id)
        self.assertNotIn('id="trend-item-select"', self.html_content)

        # Verify trend.js does not reference trend-item-select
        self.assertNotIn("trend-item-select", self.trend_js_content)

    def test_view_ttn_structure_and_kpis(self):
        """Feature 7: #pb-panel-ttn must exist inside #view-pb with all 4 KPI summary cards, filter toolbar, and table."""
        self.assertIn('pb-panel-ttn', self.dom.elements_by_id)
        self.assertNotIn('view-ttn', self.dom.elements_by_id)

        # 4 KPI Summary Cards
        self.assertIn('ttn-kpi-total', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-in-stock', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-oos', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-oos-rate', self.dom.elements_by_id)

        # Subtext and badges
        self.assertIn('ttn-kpi-total-sub', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-in-stock-sub', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-oos-sub', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-oos-rate-sub', self.dom.elements_by_id)
        self.assertIn('ttn-kpi-rate-badge', self.dom.elements_by_id)

        # Toolbar controls
        self.assertIn('ttn-search-input', self.dom.elements_by_id)
        self.assertIn('ttn-date-select', self.dom.elements_by_id)
        self.assertIn('ttn-status-pills', self.dom.elements_by_id)
        self.assertIn('ttn-pill-all', self.dom.elements_by_id)
        self.assertIn('ttn-pill-available', self.dom.elements_by_id)
        self.assertIn('ttn-pill-oos', self.dom.elements_by_id)

        # Table & Footer
        self.assertIn('ttn-table', self.dom.elements_by_id)
        self.assertIn('ttn-table-body', self.dom.elements_by_id)
        self.assertIn('ttn-count-info', self.dom.elements_by_id)
        self.assertIn('ttn-footer-total-sales', self.dom.elements_by_id)

        # Action buttons (unified Gate 2 LPP/TTN upload button in #view-pb header)
        self.assertTrue('btn-ttn-export' in self.dom.elements_by_id or 'btn-export-ttn' in self.dom.elements_by_id)
        self.assertTrue(
            'btn-upload-daily-pb' in self.dom.elements_by_id
            or 'btn-ttn-import' in self.dom.elements_by_id
            or 'btn-import-ttn' in self.dom.elements_by_id
        )

    def test_ttn_history_modal_exists(self):
        """Feature 7: SKU stock history modal must exist with table body and stat elements."""
        self.assertIn('ttn-history-modal', self.dom.elements_by_id)
        self.assertIn('ttn-modal-title', self.dom.elements_by_id)
        self.assertIn('ttn-modal-sub', self.dom.elements_by_id)
        self.assertIn('ttn-modal-stat-snapshots', self.dom.elements_by_id)
        self.assertIn('ttn-modal-stat-stock', self.dom.elements_by_id)
        self.assertIn('ttn-modal-stat-status', self.dom.elements_by_id)
        self.assertIn('ttn-modal-history-body', self.dom.elements_by_id)

    def test_ttn_js_exists_and_included(self):
        """Feature 7: frontend/js/ttn.js must exist and be included in index.html before app.js."""
        self.assertTrue(os.path.exists(TTN_JS_PATH), "frontend/js/ttn.js does not exist")
        with open(TTN_JS_PATH, 'r', encoding='utf-8') as f:
            ttn_js = f.read()

        # Check script inclusion
        self.assertIn('js/ttn.js', self.dom.script_srcs)
        ttn_idx = self.dom.script_srcs.index('js/ttn.js')
        app_idx = self.dom.script_srcs.index('js/app.js')
        self.assertLess(ttn_idx, app_idx, "js/ttn.js must be loaded before js/app.js")

        # Check core functions in ttn.js
        self.assertIn('function loadTtnStockData', ttn_js)
        self.assertIn('function renderTtnTable', ttn_js)
        self.assertIn('function renderTtnKpis', ttn_js)
        self.assertIn('function setTtnStatusFilter', ttn_js)
        self.assertIn('function importDailyTtnDialog', ttn_js)
        self.assertIn('function exportTtnExcel', ttn_js)
        self.assertIn('function openTtnHistoryModal', ttn_js)
        self.assertIn('function closeTtnHistoryModal', ttn_js)

    def test_data_nav_attributes_present(self):
        """Feature 10: All sidebar and mobile navigation buttons must specify data-nav attributes (4 core tabs)."""
        expected_sidebar_navs = ['dashboard', 'pareto', 'pb', 'trend']
        actual_sidebar_navs = [btn.get('data-nav') for btn in self.dom.nav_buttons]

        self.assertEqual(actual_sidebar_navs, expected_sidebar_navs)

        expected_mobile_navs = ['dashboard', 'pareto', 'pb', 'trend']
        actual_mobile_navs = [btn.get('data-nav') for btn in self.dom.mobile_nav_buttons]

        self.assertEqual(actual_mobile_navs, expected_mobile_navs)

    def test_navigation_call_sites_semantic_without_numeric_indices(self):
        """Feature 10: Cross-module navigation call sites must use semantic view IDs, not numeric indices."""
        # 1. index.html top 10 table
        self.assertNotIn("document.querySelectorAll('.nav-btn')[1]", self.html_content)
        self.assertIn("switchNav('pareto')", self.html_content)

        # 2. dashboard.js
        self.assertNotIn("navBtns[4]", self.dashboard_js_content)
        self.assertNotIn("navBtns[1]", self.dashboard_js_content)

        # 3. trend.js
        self.assertNotIn("document.querySelectorAll('.nav-btn')[2]", self.trend_js_content)
        self.assertIn("switchNav('trend')", self.trend_js_content)

    def test_top_flop_mode_and_metric_controls(self):
        """Feature 8: Pareto Top 50 & Flop 50 mode bar, metric pills, and divider logic."""
        # HTML DOM
        self.assertIn('pareto-mode-bar', self.dom.elements_by_id)
        self.assertIn('pareto-mode-pills', self.dom.elements_by_id)
        self.assertIn('btn-mode-all', self.dom.elements_by_id)
        self.assertIn('btn-mode-topflop', self.dom.elements_by_id)
        self.assertIn('pareto-metric-container', self.dom.elements_by_id)
        self.assertIn('btn-metric-sales', self.dom.elements_by_id)
        self.assertIn('btn-metric-qty', self.dom.elements_by_id)

        # JS State & Functions in pareto.js
        self.assertIn('paretoMode', self.pareto_js_content)
        self.assertIn('topFlopMetric', self.pareto_js_content)
        self.assertIn('function setParetoMode', self.pareto_js_content)
        self.assertIn('function setTopFlopMetric', self.pareto_js_content)
        self.assertIn('function fetchTopFlopItems', self.pareto_js_content)
        self.assertIn('function createDividerBannerRow', self.pareto_js_content)
        self.assertIn('TOP 50 - BARANG DENGAN PENJUALAN TERTINGGI', self.pareto_js_content)
        self.assertIn('FLOP 50 - BARANG DENGAN PENJUALAN TERENDAH', self.pareto_js_content)

    def test_css_classes_and_responsive_mobile_styles(self):
        """Feature 8 & 10: CSS must define dividers, rank badges, status badges, and mobile 390px media queries."""
        # Top 50 & Flop 50 divider classes
        self.assertIn('.divider-top-50', self.css_content)
        self.assertIn('.divider-flop-50', self.css_content)
        self.assertIn('.badge-top-rank', self.css_content)
        self.assertIn('.badge-flop-rank', self.css_content)

        # Status badges
        self.assertTrue('.badge-oos' in self.css_content or '.badge-ttn-oos' in self.css_content)
        self.assertTrue('.badge-instock' in self.css_content or '.badge-ttn-available' in self.css_content)

        # Responsive table container
        table_container_match = re.search(r'\.table-container\s*\{[^}]*overflow-x:\s*auto', self.css_content)
        self.assertIsNotNone(table_container_match, ".table-container must have overflow-x: auto")

        # Media query for mobile <= 768px (covers 390px)
        self.assertIn('@media (max-width: 768px)', self.css_content)
        self.assertIn('.mobile-bottom-nav', self.css_content)
        self.assertIn('.mobile-nav-btn', self.css_content)


if __name__ == '__main__':
    unittest.main()
