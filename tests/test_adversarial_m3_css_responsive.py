"""
test_adversarial_m3_css_responsive.py - Adversarial Stress Suite for Milestone 3 Frontend
Challenger 2 Verification for:
1. CSS Mobile Viewport Responsiveness (@media max-width 768px, 390px iPhone viewport)
   - Desktop sidebar hidden (.sidebar { display: none !important; })
   - Mobile bottom navigation fixed at bottom (.mobile-bottom-nav)
   - Base table container horizontal scroll enforcement (.table-container { overflow-x: auto; -webkit-overflow-scrolling: touch; })
   - Content bottom padding to prevent overlap with fixed bottom bar (padding-bottom: 72px)
   - Search input expanded to 100% on mobile without fixed pixel overflow
   - Responsive KPI grid adjustments (repeat(2, 1fr)) and trend card (1fr)
2. Table Wrapper Coverage (Zero layout blowout on 390px mobile screens)
   - Every primary data table (#pareto-table, #ttn-table, #pb-table, #recap-table, dashboard, periods)
     is strictly enclosed inside a .table-container wrapper.
   - Modal tables (category modal & TTN history modal) have scroll containment.
3. Divider Banner and Badge Styles (Color contrast, font sizing, and visual hierarchy)
   - .table-divider-row, .divider-top-50, .divider-flop-50
   - .badge-top-rank, .badge-flop-rank (Contrast > 4.5:1 WCAG AA)
   - .badge-ttn-available, .badge-ttn-oos, .badge-instock, .badge-oos (Contrast > 3.0:1 UI component AA)
4. Colspan Integrity (Exact alignment between header columns and divider/empty row spans)
   - Pareto table: 10 columns in thead == 10 colspan in divider banner & initial row
   - TTN table: 12 columns in thead == 12 colspan in initial & empty rows
   - PB table: 9 columns in thead == 9 colspan in initial & empty rows
   - Health table: 10 columns in thead == 10 colspan in initial & empty/truncation rows
   - Periods table: 7 columns in thead == 7 colspan in initial row
   - TTN Modal table: 5 columns in thead == 5 colspan in initial & empty rows
5. Database Immutability Check
   - data/pareto_store.db remains untouched with SHA-256 integrity check
"""

import hashlib
import os
import re
import sqlite3
import unittest
from html.parser import HTMLParser
from pathlib import Path


BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX_HTML = os.path.join(BASE_DIR, 'frontend', 'index.html')
CSS_FILES = [
    os.path.join(BASE_DIR, 'frontend', 'css', name)
    for name in ('base.css', 'components.css', 'views.css', 'responsive.css')
]
PARETO_JS = os.path.join(BASE_DIR, 'frontend', 'js', 'pareto.js')
TTN_JS = os.path.join(BASE_DIR, 'frontend', 'js', 'ttn.js')
PB_JS = os.path.join(BASE_DIR, 'frontend', 'js', 'pb.js')
PLANOGRAM_JS = os.path.join(BASE_DIR, 'frontend', 'js', 'planogram.js')
DB_PATH = os.path.join(BASE_DIR, 'data', 'pareto_store.db')


def _db_sig_and_canon(path):
    if not os.path.exists(path):
        return None, None
    hasher = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            hasher.update(chunk)
    sig = (os.path.getsize(path), hasher.hexdigest().lower())
    conn = sqlite3.connect(f"{Path(os.path.abspath(path)).as_uri()}?mode=ro", uri=True)
    try:
        periods = conn.execute("SELECT id, period_label, year, month_no, total_items FROM periods ORDER BY id").fetchall()
        items = conn.execute("SELECT id, period_id, plu, name, qty_sold, sales_amount FROM items ORDER BY id").fetchall()
        canon = hashlib.sha256(repr((periods, items)).encode('utf-8')).hexdigest().lower()
    finally:
        conn.close()
    return sig, canon


INITIAL_DB_SIG, INITIAL_DB_CANON = _db_sig_and_canon(DB_PATH)


def calc_relative_luminance(hex_str: str) -> float:
    """Calculates relative luminance according to W3C WCAG 2.1 specifications."""
    hex_clean = hex_str.lstrip('#')
    if len(hex_clean) == 3:
        hex_clean = ''.join([c * 2 for c in hex_clean])
    r, g, b = [int(hex_clean[i:i+2], 16) / 255.0 for i in (0, 2, 4)]
    rgb_lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * rgb_lin[0] + 0.7152 * rgb_lin[1] + 0.0722 * rgb_lin[2]


def calc_contrast_ratio(hex1: str, hex2: str) -> float:
    """Calculates contrast ratio (L1 + 0.05) / (L2 + 0.05) between two hex colors."""
    l1 = calc_relative_luminance(hex1)
    l2 = calc_relative_luminance(hex2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


class HTMLTableStructureParser(HTMLParser):
    """Parses HTML document to extract all table structures, columns, and their hierarchical ancestry."""
    def __init__(self):
        super().__init__()
        self.tag_stack = []
        self.tables = []
        self.current_table = None

    def handle_starttag(self, tag, attrs):
        attr_dict = dict(attrs)
        self.tag_stack.append((tag, attr_dict))

        if tag == 'table':
            ancestors = list(self.tag_stack[:-1])
            has_table_container = False
            container_attrs = None
            view_id = None

            for a_tag, a_attrs in reversed(ancestors):
                classes = a_attrs.get('class', '').split()
                if 'table-container' in classes and not has_table_container:
                    has_table_container = True
                    container_attrs = a_attrs
                a_id = a_attrs.get('id', '')
                if (a_id.startswith('view-') or 'modal' in a_id) and view_id is None:
                    view_id = a_id

            self.current_table = {
                'table_attrs': attr_dict,
                'view_id': view_id,
                'has_table_container': has_table_container,
                'container_attrs': container_attrs,
                'parent_tag': ancestors[-1][0] if ancestors else None,
                'parent_attrs': ancestors[-1][1] if ancestors else {},
                'theads': [],
                'tbodies': [],
                'th_count': 0,
                'initial_colspans': []
            }
            self.tables.append(self.current_table)

        elif tag == 'th' and self.current_table:
            self.current_table['th_count'] += 1

        elif tag == 'td' and self.current_table:
            if 'colspan' in attr_dict:
                try:
                    self.current_table['initial_colspans'].append(int(attr_dict['colspan']))
                except ValueError:
                    pass

        elif tag == 'thead' and self.current_table:
            self.current_table['theads'].append(attr_dict)

        elif tag == 'tbody' and self.current_table:
            self.current_table['tbodies'].append(attr_dict)

    def handle_endtag(self, tag):
        if self.tag_stack and self.tag_stack[-1][0] == tag:
            self.tag_stack.pop()
        if tag == 'table':
            self.current_table = None


class TestAdversarialResponsiveM3(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with open(INDEX_HTML, 'r', encoding='utf-8') as f:
            cls.html_content = f.read()

        css_parts = []
        for css_path in CSS_FILES:
            with open(css_path, 'r', encoding='utf-8') as f:
                css_parts.append(f.read())
        cls.css_content = "\n".join(css_parts)

        with open(PARETO_JS, 'r', encoding='utf-8') as f:
            cls.pareto_js_content = f.read()

        with open(TTN_JS, 'r', encoding='utf-8') as f:
            cls.ttn_js_content = f.read()

        with open(PB_JS, 'r', encoding='utf-8') as f:
            cls.pb_js_content = f.read()

        with open(PLANOGRAM_JS, 'r', encoding='utf-8') as f:
            cls.planogram_js_content = f.read()

        cls.parser = HTMLTableStructureParser()
        cls.parser.feed(cls.html_content)

    # =========================================================================
    # 1. CSS Mobile Viewport Responsiveness (@media max-width: 768px & 390px)
    # =========================================================================

    def test_media_query_768px_exists_and_enclosing_rules(self):
        """Verify @media (max-width: 768px) block exists and contains essential mobile rules."""
        media_match = re.search(r'@media\s*\(\s*max-width\s*:\s*768px\s*\)\s*\{([\s\S]+?)\}\s*$', self.css_content)
        self.assertIsNotNone(media_match, "CSS must define @media (max-width: 768px)")
        media_body = media_match.group(1)

        # 1. Desktop sidebar hidden with !important to prevent blowout
        sidebar_rule = re.search(r'\.sidebar\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(sidebar_rule, ".sidebar rule must exist in @media (max-width: 768px)")
        self.assertIsNotNone(re.search(r'display:\s*none\s*!important', sidebar_rule.group(1)), "Sidebar must be display: none !important")

        # 2. Mobile bottom nav fixed at bottom
        bottom_nav_rule = re.search(r'\.mobile-bottom-nav\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(bottom_nav_rule, ".mobile-bottom-nav rule must exist in @media")
        bnav_content = bottom_nav_rule.group(1)
        self.assertIn("position: fixed", bnav_content)
        self.assertIn("bottom: 0", bnav_content)
        self.assertIn("display: flex", bnav_content)
        self.assertIn("z-index:", bnav_content)

        # 3. Desktop mobile-bottom-nav must be hidden outside media query
        pre_media = self.css_content[:media_match.start()]
        desktop_bnav = re.search(r'\.mobile-bottom-nav\s*\{([^}]+)\}', pre_media)
        self.assertIsNotNone(desktop_bnav, ".mobile-bottom-nav must be declared in desktop styles")
        self.assertIn("display: none", desktop_bnav.group(1))

        # 4. View container padding and max-width on mobile to prevent 390px viewport blowout
        view_cont_rule = re.search(r'\.view-container\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(view_cont_rule, ".view-container rule must exist in @media")
        vcont_content = view_cont_rule.group(1)
        self.assertTrue("max-width: 100vw" in vcont_content or "overflow-x: hidden" in vcont_content or "min-width: 0" in vcont_content)

        # 5. Main content padding-bottom gives clearance for the 60px bottom bar
        main_content_rule = re.search(r'\.main-content\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(main_content_rule, ".main-content rule must exist in @media")
        self.assertIn("padding-bottom:", main_content_rule.group(1))

        # 6. Search input expands to 100% on mobile without fixed desktop width blowout
        search_input_rule = re.search(r'\.search-input\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(search_input_rule, ".search-input rule must exist in @media")
        self.assertIn("width: 100%", search_input_rule.group(1))

        # 7. KPI Grid adjusted to 2 columns for 390px screens
        kpi_grid_rule = re.search(r'\.kpi-grid\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(kpi_grid_rule, ".kpi-grid rule must exist in @media")
        self.assertIn("repeat(2, 1fr)", kpi_grid_rule.group(1))

        # 8. Single-column trend chart layout
        trend_card_rule = re.search(r'\.trend-card\s*\{([^}]+)\}', media_body)
        self.assertIsNotNone(trend_card_rule, ".trend-card rule must exist in @media")
        self.assertIn("1fr", trend_card_rule.group(1))

    def test_table_container_base_and_mobile_scroll_enforcement(self):
        """Verify .table-container enforces horizontal scroll and touch physics."""
        # Find base .table-container rule
        base_match = re.search(r'\.table-container\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(base_match, ".table-container rule must be present in base CSS")
        base_body = base_match.group(1)

        self.assertIn("overflow-x: auto", base_body)
        self.assertIn("-webkit-overflow-scrolling: touch", base_body)
        self.assertIn("width: 100%", base_body)
        self.assertIn("max-width: 100%", base_body)

        # In media query, verify table-container doesn't disable overflow
        media_match = re.search(r'@media\s*\(\s*max-width\s*:\s*768px\s*\)\s*\{([\s\S]+?)\}\s*$', self.css_content)
        if media_match:
            media_body = media_match.group(1)
            tbl_media = re.search(r'\.table-container\s*\{([^}]+)\}', media_body)
            if tbl_media:
                self.assertNotIn("overflow-x: visible", tbl_media.group(1))
                self.assertNotIn("overflow-x: hidden", tbl_media.group(1))

    # =========================================================================
    # 2. Table Wrapper Coverage (Zero Layout Blowout on 390px)
    # =========================================================================

    def test_all_primary_data_tables_wrapped_in_table_container(self):
        """Adversarial check: every single primary data table in index.html must be inside a .table-container."""
        self.assertGreaterEqual(len(self.parser.tables), 5, "Expected at least 5 data tables in index.html")

        # Map tables by view or tbody id
        tables_by_tbody = {}
        for tbl in self.parser.tables:
            for tb in tbl['tbodies']:
                tbid = tb.get('id')
                if tbid:
                    tables_by_tbody[tbid] = tbl

        # Key required tables
        required_tbody_ids = [
            'pareto-table-body',  # Analisis Pareto
            'ttn-table-body',     # Stok TTN (in #pb-panel-ttn)
            'pb-table-body',      # Rekomendasi PB (in #pb-panel-indogrosir)
            'planogram-table-body',  # Audit Rak & Planogram (in #pb-panel-planogram)
            'period-mgmt-body',   # Kelola Periode (in #periods-modal)
        ]

        for req_id in required_tbody_ids:
            self.assertIn(req_id, tables_by_tbody, f"Missing tbody id='{req_id}' in index.html")
            tbl_info = tables_by_tbody[req_id]
            self.assertTrue(
                tbl_info['has_table_container'],
                f"Blowout vulnerability: Table with tbody #{req_id} in view {tbl_info['view_id']} "
                f"is NOT enclosed inside a .table-container!"
            )

        # Check dashboard top 10 table
        dash_table = [t for t in self.parser.tables if t.get('view_id') == 'view-dashboard']
        self.assertTrue(len(dash_table) > 0, "Dashboard table must exist")
        self.assertTrue(
            dash_table[0]['has_table_container'],
            "Dashboard top 10 table is NOT enclosed in .table-container!"
        )

        # Check periods management modal table
        period_table = [t for t in self.parser.tables if t.get('view_id') == 'periods-modal']
        self.assertTrue(len(period_table) > 0, "Periods modal table must exist")
        self.assertTrue(
            period_table[0]['has_table_container'],
            "Periods modal table is NOT enclosed in .table-container!"
        )

    def test_modal_tables_have_scroll_containment(self):
        """Verify modal tables (Category modal and TTN history modal) have overflow containment."""
        modal_tables = [t for t in self.parser.tables if t.get('view_id') and 'modal' in t.get('view_id')]
        self.assertGreaterEqual(len(modal_tables), 2, "Expected at least 2 modal tables (category & ttn history)")

        for mt in modal_tables:
            parent_attrs = mt['parent_attrs']
            parent_style = parent_attrs.get('style', '')
            self.assertTrue(
                'overflow-y: auto' in parent_style or 'overflow: auto' in parent_style or mt['has_table_container'],
                f"Modal table in {mt['view_id']} lacks scroll containment in parent: {parent_attrs}"
            )

    # =========================================================================
    # 3. Divider Banner and Badge Styles (Feature 8 & Feature 7)
    # =========================================================================

    def test_table_divider_row_and_section_banner_styles(self):
        """Verify .table-divider-row, .divider-top-50, and .divider-flop-50 styling definitions."""
        # 1. Base divider row td padding
        self.assertIn('.table-divider-row td', self.css_content)

        # 2. Top 50 divider styling
        top_divider = re.search(r'\.divider-top-50\s+td\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(top_divider, ".divider-top-50 td rule must exist")
        top_body = top_divider.group(1)
        self.assertIn("linear-gradient", top_body)
        self.assertIn("#FEF3C7", top_body)  # Gold/amber soft gradient
        self.assertIn("border-top:", top_body)
        self.assertIn("#F59E0B", top_body)  # Amber-500 border accent

        # 3. Flop 50 divider styling
        flop_divider = re.search(r'\.divider-flop-50\s+td\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(flop_divider, ".divider-flop-50 td rule must exist")
        flop_body = flop_divider.group(1)
        self.assertIn("linear-gradient", flop_body)
        self.assertIn("#FEE2E2", flop_body)  # Rose soft gradient
        self.assertIn("border-top:", flop_body)
        self.assertIn("#EF4444", flop_body)  # Red-500 border accent

        # 4. Banner titles and subtitles
        self.assertIn('.divider-title-top', self.css_content)
        self.assertIn('.divider-title-flop', self.css_content)
        self.assertIn('.divider-subtitle-top', self.css_content)
        self.assertIn('.divider-subtitle-flop', self.css_content)
        self.assertIn('.divider-pill-top', self.css_content)
        self.assertIn('.divider-pill-flop', self.css_content)

    def test_rank_badges_styles_and_contrast(self):
        """Verify .badge-top-rank and .badge-flop-rank styles, font, and WCAG AA color contrast."""
        top_badge = re.search(r'\.badge-top-rank\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(top_badge, ".badge-top-rank rule must exist")
        top_body = top_badge.group(1)
        self.assertIn("background: #FEF3C7", top_body)
        self.assertIn("color: #92400E", top_body)
        self.assertIn("font-weight: 700", top_body)
        self.assertIn("monospace", top_body)

        # WCAG AA contrast check for text: required >= 4.5:1
        top_cr = calc_contrast_ratio('#92400E', '#FEF3C7')
        self.assertGreaterEqual(top_cr, 4.5, f"Top rank badge contrast {top_cr:.2f} failed WCAG AA threshold 4.5")

        flop_badge = re.search(r'\.badge-flop-rank\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(flop_badge, ".badge-flop-rank rule must exist")
        flop_body = flop_badge.group(1)
        self.assertIn("background: #FEE2E2", flop_body)
        self.assertIn("color: #991B1B", flop_body)
        self.assertIn("font-weight: 700", flop_body)
        self.assertIn("monospace", flop_body)

        flop_cr = calc_contrast_ratio('#991B1B', '#FEE2E2')
        self.assertGreaterEqual(flop_cr, 4.5, f"Flop rank badge contrast {flop_cr:.2f} failed WCAG AA threshold 4.5")

    def test_ttn_status_badges_styles_and_contrast(self):
        """Verify .badge-ttn-available, .badge-ttn-oos, .badge-instock, and .badge-oos styles and contrast."""
        # Available / InStock badge
        avail_badge = re.search(r'(\.badge-instock[\s,]+)?\.badge-ttn-available\s*\{([^}]+)\}', self.css_content)
        if not avail_badge:
            avail_badge = re.search(r'\.badge-instock\s*,\s*\.badge-ttn-available\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(avail_badge, "Available/In-stock badge rule must exist")
        avail_body = avail_badge.group(2) if avail_badge.lastindex == 2 else avail_badge.group(1)
        self.assertIn("#ECFDF5", avail_body)  # Soft emerald background
        self.assertIn("#059669", avail_body)  # Deep emerald text

        # UI Component contrast for badges: required >= 3.0:1
        avail_cr = calc_contrast_ratio('#059669', '#ECFDF5')
        self.assertGreaterEqual(avail_cr, 3.0, f"Available badge contrast {avail_cr:.2f} failed UI component threshold 3.0")

        # OOS badge
        oos_badge = re.search(r'(\.badge-oos[\s,]+)?\.badge-ttn-oos\s*\{([^}]+)\}', self.css_content)
        if not oos_badge:
            oos_badge = re.search(r'\.badge-oos\s*,\s*\.badge-ttn-oos\s*\{([^}]+)\}', self.css_content)
        self.assertIsNotNone(oos_badge, "OOS badge rule must exist")
        oos_body = oos_badge.group(2) if oos_badge.lastindex == 2 else oos_badge.group(1)
        self.assertIn("#FEF2F2", oos_body)  # Soft red background
        self.assertIn("#DC2626", oos_body)  # Deep red text

        oos_cr = calc_contrast_ratio('#DC2626', '#FEF2F2')
        self.assertGreaterEqual(oos_cr, 3.0, f"OOS badge contrast {oos_cr:.2f} failed UI component threshold 3.0")

    # =========================================================================
    # 4. Colspan Integrity (All Tables Column Alignment Check)
    # =========================================================================

    def test_pareto_table_thead_column_count_equals_10(self):
        """Verify Pareto table thead contains exactly 10 <th> elements."""
        pareto_table = None
        for tbl in self.parser.tables:
            for tb in tbl['tbodies']:
                if tb.get('id') == 'pareto-table-body':
                    pareto_table = tbl
                    break
            if pareto_table:
                break

        self.assertIsNotNone(pareto_table, "Pareto table with tbody #pareto-table-body must exist")
        self.assertEqual(
            pareto_table['th_count'], 10,
            f"Adversarial Colspan Mismatch: Pareto table has {pareto_table['th_count']} <th> columns, expected 10!"
        )

    def test_pareto_divider_banner_colspan_integrity(self):
        """Verify createDividerBannerRow() in pareto.js uses colspan='10' matching the 10 columns."""
        func_match = re.search(r'function\s+createDividerBannerRow\s*\([^)]*\)\s*\{([\s\S]+?)\n\}', self.pareto_js_content)
        self.assertIsNotNone(func_match, "function createDividerBannerRow must exist in pareto.js")
        func_body = func_match.group(1)

        colspans = re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', func_body)
        self.assertGreaterEqual(len(colspans), 2, "Expected at least 2 colspan declarations (Top 50 and Flop 50)")

        for cs in colspans:
            self.assertEqual(
                cs, "10",
                f"Adversarial Colspan Mismatch in createDividerBannerRow(): found colspan='{cs}', expected '10'!"
            )

    def test_pareto_all_empty_and_loading_colspans_equal_10(self):
        """Verify initial loading and empty search rows for Pareto table span exactly 10 columns."""
        # Initial HTML
        tbody_match = re.search(r'<tbody\s+id=[\x22\x27]pareto-table-body[\x22\x27][^>]*>([\s\S]+?)</tbody>', self.html_content)
        self.assertIsNotNone(tbody_match, "#pareto-table-body must exist in index.html")
        for cs in re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', tbody_match.group(1)):
            self.assertEqual(cs, "10", f"Initial loading row in index.html has colspan='{cs}', expected '10'")

        # JS empty state
        js_empty_colspans = re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', self.pareto_js_content)
        for cs in js_empty_colspans:
            self.assertEqual(cs, "10", f"Empty state in pareto.js has colspan='{cs}', expected '10'")

    def test_ttn_table_columns_and_colspan_integrity(self):
        """Verify TTN table thead has 12 columns and all empty/loading states span 12 columns, and modal table spans 5 columns."""
        ttn_table = None
        modal_table = None
        for tbl in self.parser.tables:
            for tb in tbl['tbodies']:
                if tb.get('id') == 'ttn-table-body':
                    ttn_table = tbl
                elif tb.get('id') == 'ttn-modal-history-body':
                    modal_table = tbl

        self.assertIsNotNone(ttn_table, "TTN table with tbody #ttn-table-body must exist")
        self.assertEqual(ttn_table['th_count'], 12, f"TTN table header has {ttn_table['th_count']} columns, expected 12")

        # HTML initial state for main TTN table
        for cs in ttn_table['initial_colspans']:
            self.assertEqual(cs, 12, f"Initial TTN table row has colspan={cs}, expected 12")

        # JS main table empty states in ttn.js: verify renderTtnTable uses colspan=12
        render_table_match = re.search(r'function\s+renderTtnTable\s*\([^)]*\)\s*\{([\s\S]+?)\nfunction', self.ttn_js_content)
        self.assertIsNotNone(render_table_match)
        main_table_colspans = re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', render_table_match.group(1))
        self.assertGreater(len(main_table_colspans), 0)
        for cs in main_table_colspans:
            self.assertEqual(cs, "12", f"Main TTN table in renderTtnTable has colspan='{cs}', expected '12'")

        # Modal history table check: 5 columns
        self.assertIsNotNone(modal_table, "TTN modal table #ttn-modal-history-body must exist")
        self.assertEqual(modal_table['th_count'], 5, f"TTN modal table header has {modal_table['th_count']} columns, expected 5")
        for cs in modal_table['initial_colspans']:
            self.assertEqual(cs, 5, f"Initial modal table row has colspan={cs}, expected 5")

        # Modal history table in JS: openTtnHistoryModal uses colspan=5 for empty state
        modal_func_match = re.search(r'function\s+openTtnHistoryModal\s*\([^)]*\)\s*\{([\s\S]+?)\nfunction', self.ttn_js_content)
        self.assertIsNotNone(modal_func_match)
        modal_colspans = re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', modal_func_match.group(1))
        self.assertGreater(len(modal_colspans), 0)
        for cs in modal_colspans:
            self.assertEqual(cs, "5", f"Modal history table in openTtnHistoryModal has colspan='{cs}', expected '5'")

    def test_pb_and_periods_tables_colspan_integrity(self):
        """Verify PB table (9 columns) and Periods modal table (7 columns) colspans match headers."""
        # PB Table (9 columns)
        pb_table = None
        periods_table = None
        for tbl in self.parser.tables:
            for tb in tbl['tbodies']:
                if tb.get('id') == 'pb-table-body':
                    pb_table = tbl
                elif tb.get('id') == 'period-mgmt-body':
                    periods_table = tbl
        self.assertIsNotNone(pb_table, "PB table must exist")
        self.assertEqual(pb_table['th_count'], 9, f"PB table has {pb_table['th_count']} columns, expected 9")
        for cs in pb_table['initial_colspans']:
            self.assertEqual(cs, 9)
        pb_render_match = re.search(r'function\s+renderPbTable\s*\([^)]*\)\s*\{([\s\S]+?)\n\}', self.pb_js_content)
        self.assertIsNotNone(pb_render_match, "function renderPbTable must exist in pb.js")
        for cs in re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', pb_render_match.group(1)):
            self.assertEqual(cs, "9", f"renderPbTable in pb.js has colspan='{cs}', expected '9'")

        # Periods Table (7 columns)
        self.assertIsNotNone(periods_table, "Periods table #period-mgmt-body must exist")
        self.assertEqual(periods_table['th_count'], 7, f"Periods table has {periods_table['th_count']} columns, expected 7")
        for cs in periods_table['initial_colspans']:
            self.assertEqual(cs, 7)

    def test_planogram_table_columns_and_colspan_integrity(self):
        """Verify Planogram Audit table (#planogram-table-body) has 7 columns and colspan='7'."""
        planogram_table = None
        for tbl in self.parser.tables:
            for tb in tbl['tbodies']:
                if tb.get('id') == 'planogram-table-body':
                    planogram_table = tbl
                    break
            if planogram_table:
                break
        self.assertIsNotNone(planogram_table, "Planogram Audit table with tbody #planogram-table-body must exist")
        self.assertEqual(planogram_table['th_count'], 7, f"Planogram table has {planogram_table['th_count']} columns, expected 7")
        for cs in planogram_table['initial_colspans']:
            self.assertEqual(cs, 7)
        planogram_render_match = re.search(
            r'function\s+renderPlanogramTablePage\s*\([^)]*\)\s*\{([\s\S]+?)\n(?:async\s+)?function',
            self.planogram_js_content,
        )
        self.assertIsNotNone(planogram_render_match, "function renderPlanogramTablePage must exist in planogram.js")
        planogram_colspans = re.findall(r'colspan=[\x22\x27](\d+)[\x22\x27]', planogram_render_match.group(1))
        self.assertGreaterEqual(len(planogram_colspans), 1)
        for cs in planogram_colspans:
            self.assertEqual(cs, "7", f"renderPlanogramTablePage in planogram.js has colspan='{cs}', expected '7'")

    # =========================================================================
    # 5. Database Immutability Verification
    # =========================================================================

    def test_production_database_untouched(self):
        """Confirm data/pareto_store.db remains 100% untouched and unmodified."""
        self.assertTrue(os.path.exists(DB_PATH), f"Database file not found at {DB_PATH}")
        actual_sig, actual_canon = _db_sig_and_canon(DB_PATH)
        self.assertEqual(
            actual_sig, INITIAL_DB_SIG,
            f"Adversarial DB Corruption Detected! Signature mismatch.\n"
            f"Expected: {INITIAL_DB_SIG}\n"
            f"Actual:   {actual_sig}"
        )
        self.assertEqual(actual_canon, INITIAL_DB_CANON)


if __name__ == '__main__':
    unittest.main()
