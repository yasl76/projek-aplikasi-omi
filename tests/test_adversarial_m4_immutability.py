"""
tests/test_adversarial_m4_immutability.py
Comprehensive Adversarial Empirical Stress Suite for Milestone 4 Challenger 2:
Database Baseline Immutability & Isolated Recovery Idempotence (v3 / R5).

Objectives:
1. Read-only validation of data/pareto_store.db (v3 schema, 3 official periods, 3,235 items, zero operational residue).
2. Continuous per-suite SHA-256 & canonical archive immutability monitoring across 6 active test suites.
3. Isolated temporary-DB stress testing (idempotent init_db 5x, isolated mutation & SQLite .backup() recovery,
   fresh empty DB schema initialization) WITHOUT ever mutating or overwriting data/pareto_store.db.
4. Clean journal mode verification (DELETE mode, zero WAL/SHM artifacts).
"""

import json
import os
import sys
import shutil
import hashlib
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.database import (
    get_db_path,
    set_db_path,
    init_db,
    save_lpp_snapshot,
    replace_modis_data,
    save_custom_product_category,
)

PROD_DB_PATH = os.path.join(PROJECT_ROOT, 'data', 'pareto_store.db')
REQUIRED_V3_TABLES = {
    'periods',
    'items',
    'pb_sessions',
    'pb_session_items',
    'custom_product_categories',
    'ttn_stock_history',
    'modis_racks',
    'modis_placements',
    'lpp_snapshots',
    'lpp_snapshot_items',
}
FORBIDDEN_LEGACY_TABLES = {'weekly_stock_snapshots', 'weekly_stock_items'}


def get_file_metadata(filepath):
    if not os.path.exists(filepath):
        return None, None
    sz = os.path.getsize(filepath)
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return sz, h.hexdigest().lower()


def _connect_ro(filepath):
    abs_path = os.path.abspath(filepath)
    return sqlite3.connect(f"{Path(abs_path).as_uri()}?mode=ro", uri=True)


def get_canonical_archive_hash(filepath):
    conn = _connect_ro(filepath)
    try:
        periods = conn.execute(
            "SELECT id, period_label, store_name, period_start, period_end, year, month_no, total_items, total_sales "
            "FROM periods ORDER BY id ASC"
        ).fetchall()
        items = conn.execute(
            "SELECT id, period_id, no, plu, name, qty_sold, unit_price, sales_amount, qty_stock, pkm, pareto_class, cum_pct, rank_no "
            "FROM items ORDER BY id ASC"
        ).fetchall()
        payload = json.dumps({'periods': periods, 'items': items}, sort_keys=True, default=str).encode('utf-8')
        return hashlib.sha256(payload).hexdigest().lower()
    finally:
        conn.close()


class TestDatabaseBaselineImmutabilityAdversarial(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._old_env_db = os.environ.get('PARETO_DB_PATH')
        cls._old_db_path = get_db_path()
        cls.prod_initial_sig = get_file_metadata(PROD_DB_PATH)
        cls.prod_initial_canon = get_canonical_archive_hash(PROD_DB_PATH) if os.path.exists(PROD_DB_PATH) else None
        cls.tmp_dir = tempfile.mkdtemp(prefix="m4_immut_iso_")
        cls.iso_db = os.path.join(cls.tmp_dir, "iso_pareto.db")
        if os.path.exists(PROD_DB_PATH):
            shutil.copy2(PROD_DB_PATH, cls.iso_db)
        set_db_path(cls.iso_db)
        init_db()

    @classmethod
    def tearDownClass(cls):
        set_db_path(cls._old_db_path)
        if cls._old_env_db is None:
            os.environ.pop('PARETO_DB_PATH', None)
        else:
            os.environ['PARETO_DB_PATH'] = cls._old_env_db
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)
        if os.path.exists(PROD_DB_PATH):
            assert get_file_metadata(PROD_DB_PATH) == cls.prod_initial_sig, "PROD_DB_PATH file metadata mutated!"
            assert get_canonical_archive_hash(PROD_DB_PATH) == cls.prod_initial_canon, "PROD_DB_PATH canonical archive mutated!"

    def setUp(self):
        set_db_path(self.iso_db)
        self.assertEqual(get_file_metadata(PROD_DB_PATH), self.prod_initial_sig)

    def tearDown(self):
        set_db_path(self.iso_db)
        self.assertEqual(get_file_metadata(PROD_DB_PATH), self.prod_initial_sig)
        if self.prod_initial_canon is not None:
            self.assertEqual(get_canonical_archive_hash(PROD_DB_PATH), self.prod_initial_canon)

    def test_01_baseline_exact_metadata_and_content_invariants(self):
        """Verifies isolated DB and read-only production DB schema & archive invariants."""
        self.assertTrue(os.path.exists(PROD_DB_PATH))
        sz, _ = get_file_metadata(PROD_DB_PATH)
        self.assertGreater(sz, 0)

        conn = _connect_ro(PROD_DB_PATH)
        try:
            cur = conn.cursor()
            tables = {r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for tbl in REQUIRED_V3_TABLES:
                self.assertIn(tbl, tables, f"Missing required v3 table: {tbl}")
            for leg in FORBIDDEN_LEGACY_TABLES:
                self.assertNotIn(leg, tables, f"Forbidden legacy table present: {leg}")

            cur.execute("SELECT id, period_label, year, month_no, total_items FROM periods ORDER BY month_no ASC")
            periods = cur.fetchall()
            expected_periods = [
                (272, 'Juni 2026', 2026, 6, 1053),
                (126, 'Juli 2026', 2026, 7, 1077),
                (67, 'Agustus 2026', 2026, 8, 1105),
            ]
            self.assertEqual(periods, expected_periods)

            expected_item_bounds = {
                272: (1053, 268217, 269269),
                126: (1077, 232806, 233882),
                67: (1105, 365655, 366759),
            }
            for pid, (exp_count, exp_min, exp_max) in expected_item_bounds.items():
                cur.execute("SELECT count(*), min(id), max(id) FROM items WHERE period_id = ?", (pid,))
                cnt, min_id, max_id = cur.fetchone()
                self.assertEqual(cnt, exp_count)
                self.assertEqual(min_id, exp_min)
                self.assertEqual(max_id, exp_max)

            self.assertEqual(cur.execute("SELECT count(*) FROM items").fetchone()[0], 3235)
            self.assertEqual(cur.execute("SELECT count(*) FROM pb_sessions").fetchone()[0], 0)
            self.assertEqual(cur.execute("SELECT count(*) FROM pb_session_items").fetchone()[0], 0)
            self.assertEqual(cur.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(len(cur.execute("PRAGMA foreign_key_check").fetchall()), 0)
            mode = cur.execute("PRAGMA journal_mode").fetchone()[0].lower()
            self.assertEqual(mode, "delete", f"Expected DELETE journal mode, got {mode}")
        finally:
            conn.close()

        self.assertEqual(get_canonical_archive_hash(self.iso_db), self.prod_initial_canon)

    def test_02_sequential_isolation_across_active_suites(self):
        """Executes active test suites sequentially and asserts prod DB stays untouched after each."""
        suites = [
            'tests/test_database_isolation_integrity.py',
            'tests/test_top_flop_metrics.py',
            'tests/test_api_bridge.py',
            'tests/test_m1_adversarial.py',
            'tests/test_adversarial_m3_frontend.py',
            'tests/test_adversarial_m3_css_responsive.py',
        ]
        child_env = os.environ.copy()
        if self._old_env_db is None:
            child_env.pop('PARETO_DB_PATH', None)
        else:
            child_env['PARETO_DB_PATH'] = self._old_env_db

        for suite in suites:
            suite_path = os.path.join(PROJECT_ROOT, suite)
            self.assertTrue(os.path.exists(suite_path), f"Suite not found: {suite_path}")

            cmd = [sys.executable, '-m', 'unittest', suite]
            result = subprocess.run(cmd, cwd=PROJECT_ROOT, env=child_env, capture_output=True, text=True)
            self.assertEqual(
                result.returncode, 0,
                f"Test suite {suite} failed!\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}",
            )

            self.assertEqual(
                get_file_metadata(PROD_DB_PATH),
                self.prod_initial_sig,
                f"Suite {suite} altered production database signature!",
            )
            self.assertEqual(
                get_canonical_archive_hash(PROD_DB_PATH),
                self.prod_initial_canon,
                f"Suite {suite} altered canonical periods/items hash!",
            )

    def test_03_isolated_init_db_and_v3_writes_idempotence_5x(self):
        """Runs init_db() + v3 operational writes 5x on isolated DB without altering canonical archive."""
        before_canon = get_canonical_archive_hash(self.iso_db)
        for i in range(1, 6):
            init_db()
            replace_modis_data(
                racks=[{'kode_modis': f'TST0{i}O01001', 'nama_modis': f'RAK {i}', 'sheet_name': 'TEST', 'kode_rak': i}],
                placements=[{'kode_modis': f'TST0{i}O01001', 'plu_raw': '0007770', 'name': 'KOPI', 'shelfing': 1, 'urut': 1}],
            )
            save_lpp_snapshot(
                {'report_date': f'2026-10-0{i}', 'store_name': 'TITAN', 'source_filename': f'lpp_{i}.xls'},
                [{'plu': '0007770', 'name': 'KOPI', 'divisi_code': '101', 'divisi_name': 'FOOD', 'qty_akhir': i, 'rp_akhir': i * 1000}],
            )
            save_custom_product_category('7400010', 'SEMBAKO', 'Sembako & Dapur', 'TITAN TELUR')
            self.assertEqual(
                get_canonical_archive_hash(self.iso_db),
                before_canon,
                f"Canonical periods/items hash drifted on iteration {i}",
            )

    def test_04_isolated_mutation_and_backup_recovery(self):
        """Simulates adversarial mutation on an isolated temp copy and verifies recovery via SQLite backup."""
        with tempfile.TemporaryDirectory(prefix="m4_mut_rec_") as tmpd:
            backup_db = os.path.join(tmpd, "backup.db")
            mut_db = os.path.join(tmpd, "mutated.db")

            src_conn = _connect_ro(self.iso_db)
            bkp_conn = sqlite3.connect(backup_db)
            try:
                src_conn.backup(bkp_conn)
            finally:
                bkp_conn.close()
                src_conn.close()

            shutil.copy2(backup_db, mut_db)
            conn = sqlite3.connect(mut_db)
            try:
                conn.execute(
                    "INSERT INTO items (period_id, plu, name, qty_sold, sales_amount, pareto_class) VALUES (?, ?, ?, ?, ?, ?)",
                    (67, '9999999', 'ADVERSARIAL MUTATION ITEM', 1, 1000, 'A'),
                )
                conn.commit()
            finally:
                conn.close()

            self.assertNotEqual(get_canonical_archive_hash(mut_db), self.prod_initial_canon)

            bkp_ro = _connect_ro(backup_db)
            rec_conn = sqlite3.connect(mut_db)
            try:
                bkp_ro.backup(rec_conn)
            finally:
                rec_conn.close()
                bkp_ro.close()

            self.assertEqual(get_canonical_archive_hash(mut_db), self.prod_initial_canon)

    def test_05_fresh_db_v3_schema_initialization(self):
        """Initializes a brand-new empty temp DB via init_db() and verifies v3 tables & pragmas."""
        with tempfile.TemporaryDirectory(prefix="m4_fresh_db_") as tmpd:
            fresh_db = os.path.join(tmpd, "fresh_v3.db")
            try:
                set_db_path(fresh_db)
                init_db()
                conn = _connect_ro(fresh_db)
                try:
                    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    for tbl in REQUIRED_V3_TABLES:
                        self.assertIn(tbl, tables)
                    for leg in FORBIDDEN_LEGACY_TABLES:
                        self.assertNotIn(leg, tables)
                    self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "delete")
                finally:
                    conn.close()
            finally:
                set_db_path(self.iso_db)

    def test_06_absence_of_sqlite_temporary_and_journal_artifacts(self):
        """Verifies that no lingering SQLite journal or WAL files exist in data/."""
        data_dir = os.path.join(PROJECT_ROOT, 'data')
        artifacts = [
            f for f in os.listdir(data_dir)
            if f.endswith('-wal') or f.endswith('-shm') or f.endswith('-journal')
        ]
        self.assertEqual(len(artifacts), 0, f"Found lingering SQLite lock/journal artifacts: {artifacts}")
        self.assertEqual(get_file_metadata(PROD_DB_PATH), self.prod_initial_sig)
        self.assertEqual(get_canonical_archive_hash(PROD_DB_PATH), self.prod_initial_canon)


if __name__ == '__main__':
    unittest.main()
