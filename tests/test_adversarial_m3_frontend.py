"""
tests/test_adversarial_m3_frontend.py
Comprehensive Adversarial and Empirical Verification Suite for Milestone 3:
Frontend TTN Tab, Top/Flop Controls & UI Decluttering.

Objectives Tested:
1. JavaScript Syntax and Static Integrity:
   - Validates all 9 frontend JS files with 'node --check' (zero syntax errors).
   - Validates script inclusion order in frontend/index.html (utils first, ttn before app.js).
2. Broken DOM References & Removed Element Audit:
   - Verifies absolute removal of #pareto-prefix-select, #trend-item-select, #pb-kpi-total,
     #pb-channel-pill-label, and #pb-kpi-dept-sub from both index.html and all JS files.
   - Comprehensive scan: Verifies that 100% of static document.getElementById calls in all
     frontend JS files match actual existing element IDs in frontend/index.html.
3. Empirical Headless Execution (via tests/adversarial_frontend_runner.js in Node.js):
   - TTN empty dataset [] and null payload handling.
   - TTN deficit stock (< 0), OOS stock (= 0), and available stock (> 0) classification.
   - TTN search debouncing and zero-match handling without NaN or unhandled exceptions.
   - TTN adversarial search inputs (regex / SQL metacharacters) safety.
   - TTN KPI cards boundary testing (0% optimal, 15% perhatian, 25% kritis, deficit alert).
   - TTN stock history modal: non-existent PLU handling, empty history, and chronological deltas (+restock, -drawdown, 0 steady).
   - Pareto Top 50 & Flop 50 mode switching, metric toggle (sales vs qty), and filter resetting.
   - Pareto 10-column section divider rows and Top #N / Flop #N ranking badge rendering.
   - Navigation resilience: switchNav with valid tabs, non-existent view IDs, null, and empty string.
4. Database Immutability:
   - Confirms data/pareto_store.db SHA-256 remains 100% unchanged.
"""

import glob
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

PROD_DB_PATH = os.path.join(PROJECT_ROOT, 'data', 'pareto_store.db')

INDEX_HTML_PATH = os.path.join(PROJECT_ROOT, 'frontend', 'index.html')
JS_DIR = os.path.join(PROJECT_ROOT, 'frontend', 'js')
RUNNER_JS_PATH = os.path.join(PROJECT_ROOT, 'tests', 'adversarial_frontend_runner.js')


def get_file_sha256(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def _canonical_archive_digest(path):
    conn = sqlite3.connect(f"{Path(os.path.abspath(path)).as_uri()}?mode=ro", uri=True)
    try:
        periods = conn.execute("SELECT id, period_label, year, month_no, total_items FROM periods ORDER BY id").fetchall()
        items = conn.execute("SELECT id, period_id, plu, name, qty_sold, sales_amount FROM items ORDER BY id").fetchall()
        return hashlib.sha256(repr((periods, items)).encode('utf-8')).hexdigest().lower()
    finally:
        conn.close()


INITIAL_PROD_DB_SIG = (os.path.getsize(PROD_DB_PATH), get_file_sha256(PROD_DB_PATH)) if os.path.exists(PROD_DB_PATH) else None
INITIAL_PROD_CANON = _canonical_archive_digest(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else None


class TestM3StaticDomAndSyntaxIntegrity(unittest.TestCase):
    """Static checks for syntax integrity, script tags, and DOM references."""

    @classmethod
    def setUpClass(cls):
        with open(INDEX_HTML_PATH, 'r', encoding='utf-8') as f:
            cls.html_content = f.read()

        # Extract all element IDs defined in index.html
        cls.html_ids = set(re.findall(r'id=["\']([^"\']+)["\']', cls.html_content))

        # Find all .js files in frontend/js/ (8 files after removing obsolete recap.js)
        cls.js_files = glob.glob(os.path.join(JS_DIR, '*.js'))
        cls.assertTrue(len(cls.js_files) >= 8, f"Expected at least 8 JS files, found {len(cls.js_files)}")

    def test_node_check_all_frontend_js_syntax(self):
        """All JavaScript files in frontend/js/ must pass 'node --check' with zero syntax errors."""
        for js_file in self.js_files:
            file_name = os.path.basename(js_file)
            result = subprocess.run(
                ['node', '--check', js_file],
                capture_output=True,
                text=True
            )
            self.assertEqual(
                result.returncode, 0,
                f"Syntax error detected in {file_name}:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}"
            )

    def test_script_tags_exist_and_ordered_in_html(self):
        """All scripts referenced in index.html must exist on disk and follow proper dependency order."""
        script_srcs = re.findall(r'<script\s+src=["\']([^"\']+)["\']', self.html_content)
        self.assertIn('js/utils.js', script_srcs)
        self.assertIn('js/ttn.js', script_srcs)
        self.assertIn('js/pareto.js', script_srcs)
        self.assertIn('js/app.js', script_srcs)

        # utils.js must load first
        self.assertEqual(script_srcs[0], 'js/utils.js', "js/utils.js must be loaded first")

        # ttn.js must load before app.js
        ttn_idx = script_srcs.index('js/ttn.js')
        app_idx = script_srcs.index('js/app.js')
        self.assertLess(ttn_idx, app_idx, "js/ttn.js must be loaded before js/app.js")

        # Each referenced file must physically exist
        for src in script_srcs:
            full_path = os.path.normpath(os.path.join(PROJECT_ROOT, 'frontend', src))
            self.assertTrue(os.path.isfile(full_path), f"Referenced script does not exist: {src} -> {full_path}")

    def test_obsolete_and_dead_dom_elements_strictly_absent(self):
        """Removed elements from Feature 9 must NOT exist in index.html."""
        removed_ids = [
            'pareto-prefix-select',
            'trend-item-select',
            'pb-kpi-total',
            'pb-channel-pill-label',
            'pb-kpi-dept-sub'
        ]
        for rem_id in removed_ids:
            self.assertNotIn(rem_id, self.html_ids, f"Obsolete ID #{rem_id} still exists in index.html")
            self.assertNotIn(f'id="{rem_id}"', self.html_content)
            self.assertNotIn(f"id='{rem_id}'", self.html_content)

    def test_no_js_file_calls_get_element_by_id_with_removed_elements(self):
        """No JavaScript file should call document.getElementById() with removed element IDs."""
        removed_ids = [
            'pareto-prefix-select',
            'trend-item-select',
            'pb-kpi-total',
            'pb-channel-pill-label',
            'pb-kpi-dept-sub'
        ]
        for js_file in self.js_files:
            file_name = os.path.basename(js_file)
            with open(js_file, 'r', encoding='utf-8') as f:
                content = f.read()

            for rem_id in removed_ids:
                # Match getElementById('rem_id') or getElementById("rem_id")
                pattern = rf'getElementById\([\'"]{re.escape(rem_id)}[\'"]\)'
                matches = re.findall(pattern, content)
                self.assertEqual(
                    len(matches), 0,
                    f"File {file_name} still contains active call to getElementById('{rem_id}')"
                )

    def test_no_broken_get_element_by_id_in_any_js(self):
        """All static document.getElementById calls in all frontend JS files must target existing HTML elements."""
        broken_references = []

        for js_file in self.js_files:
            file_name = os.path.basename(js_file)
            with open(js_file, 'r', encoding='utf-8') as f:
                content = f.read()

            # Find all getElementById calls
            calls = re.findall(r'getElementById\([\'"]([^\'"]+)[\'"]\)', content)
            for target_id in set(calls):
                # Ignore dynamically created element prefixes
                if target_id.startswith('unclass-sel-'):
                    continue
                # Ignore view container targets that are resolved dynamically (e.g. view- + viewId)
                if target_id.startswith('view-'):
                    continue

                if target_id not in self.html_ids:
                    broken_references.append((file_name, target_id))

        self.assertEqual(
            broken_references, [],
            f"Found broken DOM getElementById calls: {broken_references}"
        )


class TestM3EmpiricalFrontendAdversarialExecution(unittest.TestCase):
    """Empirical adversarial execution in Node.js with synthetic DOM."""

    @classmethod
    def setUpClass(cls):
        cls.assertTrue(os.path.exists(RUNNER_JS_PATH), "tests/adversarial_frontend_runner.js not found")
        # Run node runner and capture JSON output
        result = subprocess.run(
            ['node', RUNNER_JS_PATH],
            capture_output=True,
            text=True
        )
        cls.runner_returncode = result.returncode
        cls.runner_stdout = result.stdout
        cls.runner_stderr = result.stderr

        try:
            cls.report = json.loads(cls.runner_stdout)
        except Exception as e:
            cls.report = None
            cls.parse_error = f"Failed to parse JSON output: {e}\nSTDOUT:\n{cls.runner_stdout}\nSTDERR:\n{cls.runner_stderr}"

    def test_headless_runner_executed_and_returned_valid_json(self):
        """The adversarial Node.js runner must execute successfully and return structured JSON."""
        self.assertIsNotNone(self.report, getattr(self, 'parse_error', 'Report was None'))
        self.assertIn('total', self.report)
        self.assertIn('passed', self.report)
        self.assertIn('failed', self.report)
        self.assertIn('results', self.report)

    def test_all_adversarial_frontend_cases_passed(self):
        """All empirical frontend test cases must pass with 0 failures."""
        self.assertEqual(self.runner_returncode, 0, f"Runner failed with code {self.runner_returncode}")
        self.assertTrue(self.report.get('success', False), f"Runner reported failure: {self.report}")
        self.assertEqual(self.report.get('failed', -1), 0, f"Failures detected: {self.report.get('results')}")
        self.assertGreaterEqual(self.report.get('total', 0), 18, "Expected at least 18 adversarial cases")

    def test_ttn_empty_and_deficit_item_handling_verified(self):
        """Verify TTN empty and deficit handling results explicitly."""
        results_map = {r['name']: r['status'] for r in self.report.get('results', [])}
        self.assertEqual(results_map.get('TTN: renderTtnTable handles empty items array []'), 'PASS')
        self.assertEqual(results_map.get('TTN: renderTtnTable correctly classifies deficit, OOS, and in-stock items'), 'PASS')
        self.assertEqual(results_map.get('TTN: openTtnHistoryModal handles non-existent PLU gracefully without crashing'), 'PASS')
        self.assertEqual(results_map.get('TTN: openTtnHistoryModal renders stock progression deltas accurately'), 'PASS')

    def test_pareto_top_flop_dividers_and_controls_verified(self):
        """Verify Pareto Top 50 & Flop 50 divider rows and rank badges explicitly."""
        results_map = {r['name']: r['status'] for r in self.report.get('results', [])}
        self.assertEqual(results_map.get('Pareto: setParetoMode toggles between ALL and TOP_FLOP and resets filters'), 'PASS')
        self.assertEqual(results_map.get('Pareto: setTopFlopMetric toggles sales and qty metrics'), 'PASS')
        self.assertEqual(results_map.get('Pareto: renderParetoTablePage creates 10-column section divider banners for Top and Flop cohorts'), 'PASS')

    def test_navigation_switch_nav_resilience_verified(self):
        """Verify switchNav handles invalid view IDs and null safely."""
        results_map = {r['name']: r['status'] for r in self.report.get('results', [])}
        self.assertEqual(results_map.get('Navigation: switchNav gracefully handles non-existent view IDs without throwing'), 'PASS')
        self.assertEqual(results_map.get('Navigation: switchNav handles null and empty string safely'), 'PASS')
        self.assertEqual(results_map.get('Navigation: switchNav activates view-pb and syncs sidebar & mobile data-nav buttons'), 'PASS')


class TestM3DatabaseImmutability(unittest.TestCase):
    """Enforce strict 100% database immutability during Milestone 3 tests."""

    def test_production_database_remains_strictly_untouched(self):
        """data/pareto_store.db must remain strictly unmutated with identical size, SHA-256, and v3 archive."""
        self.assertTrue(os.path.exists(PROD_DB_PATH), f"Database file not found at {PROD_DB_PATH}")
        current_sig = (os.path.getsize(PROD_DB_PATH), get_file_sha256(PROD_DB_PATH))
        self.assertEqual(
            current_sig, INITIAL_PROD_DB_SIG,
            f"Production database mutated!\nExpected: {INITIAL_PROD_DB_SIG}\nActual:   {current_sig}"
        )
        self.assertEqual(_canonical_archive_digest(PROD_DB_PATH), INITIAL_PROD_CANON)
        conn = sqlite3.connect(f"{Path(os.path.abspath(PROD_DB_PATH)).as_uri()}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for req in ('modis_racks', 'modis_placements', 'lpp_snapshots', 'lpp_snapshot_items', 'periods', 'items'):
                self.assertIn(req, tables)
            self.assertNotIn('weekly_stock_snapshots', tables)
            self.assertNotIn('weekly_stock_items', tables)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM periods").fetchone()[0], 3)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 3235)
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
