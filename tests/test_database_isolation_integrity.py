import os
import sys
import json
import shutil
import sqlite3
import hashlib
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.database import (
    get_db_path,
    set_db_path,
    init_db,
    save_lpp_snapshot,
    replace_modis_data,
    save_custom_product_category,
)

# ==============================================================================
# AUTHORITATIVE OFFICIAL ARCHIVE CONSTANTS (v3)
# ==============================================================================
OFFICIAL_PERIOD_SPECS = [
    {'id': 272, 'label': 'Juni 2026', 'month_no': 6, 'items': 1053, 'min_item_id': 268217, 'max_item_id': 269269},
    {'id': 126, 'label': 'Juli 2026', 'month_no': 7, 'items': 1077, 'min_item_id': 232806, 'max_item_id': 233882},
    {'id': 67,  'label': 'Agustus 2026', 'month_no': 8, 'items': 1105, 'min_item_id': 365655, 'max_item_id': 366759},
]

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


def _connect_ro(db_path):
    abs_path = os.path.abspath(db_path)
    return sqlite3.connect(f"{Path(abs_path).as_uri()}?mode=ro", uri=True)


def _file_sig(db_path):
    h = hashlib.sha256()
    with open(db_path, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return os.path.getsize(db_path), h.hexdigest().lower()


def _canonical_archive_digest(db_path):
    conn = _connect_ro(db_path)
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


class TestDatabaseIsolationIntegrity(unittest.TestCase):
    """
    Verifies that data/pareto_store.db maintains strictly the sterile official archive
    (3 periods: Juni, Juli, Agustus 2026; 3,235 items; 0 operational test residue),
    v3 schema integrity, and that operational writes in an isolated copy never alter
    canonical periods/items or mutate data/pareto_store.db.
    """

    @classmethod
    def setUpClass(cls):
        cls.db_path = os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data', 'pareto_store.db'))
        if os.path.exists(cls.db_path):
            cls.initial_size, cls.initial_hash = _file_sig(cls.db_path)
            cls.initial_canonical = _canonical_archive_digest(cls.db_path)
        else:
            cls.initial_size = None
            cls.initial_hash = None
            cls.initial_canonical = None

    def test_01_production_database_exists_and_v3_schema_valid(self):
        self.assertTrue(os.path.exists(self.db_path), f"Database file not found: {self.db_path}")
        file_size = os.path.getsize(self.db_path)
        self.assertGreater(file_size, 0, "Database file must be non-empty")

        conn = _connect_ro(self.db_path)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        finally:
            conn.close()

        for tbl in REQUIRED_V3_TABLES:
            self.assertIn(tbl, tables, f"Missing required v3 table '{tbl}' in {self.db_path}")
        for leg_tbl in FORBIDDEN_LEGACY_TABLES:
            self.assertNotIn(leg_tbl, tables, f"Legacy table '{leg_tbl}' must not exist in v3 schema")

    def test_02_strictly_three_official_periods(self):
        """Verifies exactly 3 official periods exist: Juni, Juli, Agustus 2026 with exact IDs."""
        conn = _connect_ro(self.db_path)
        try:
            cur = conn.cursor()
            cur.execute("SELECT id, period_label, year, month_no, total_items FROM periods ORDER BY month_no ASC")
            rows = cur.fetchall()
        finally:
            conn.close()

        self.assertEqual(len(rows), 3, f"Expected strictly 3 official periods, found {len(rows)}: {rows}")
        for row, spec in zip(rows, OFFICIAL_PERIOD_SPECS):
            self.assertEqual(row[0], spec['id'], f"Period ID mismatch: expected {spec['id']}, got {row[0]}")
            self.assertEqual(row[1], spec['label'], f"Period label mismatch: expected {spec['label']}, got {row[1]}")
            self.assertEqual(row[3], spec['month_no'], f"Month mismatch: expected {spec['month_no']}, got {row[3]}")
            self.assertEqual(row[4], spec['items'], f"Items count mismatch: expected {spec['items']}, got {row[4]}")

    def test_03_total_items_count_and_id_bounds_strictly_preserved(self):
        """Verifies total SKU count is 3,235 and item ID ranges are unmutated."""
        conn = _connect_ro(self.db_path)
        try:
            cur = conn.cursor()
            cur.execute("SELECT count(*) FROM items")
            total_count = cur.fetchone()[0]
            self.assertEqual(total_count, 3235, f"Expected strictly 3,235 items in items table, found {total_count}")

            for spec in OFFICIAL_PERIOD_SPECS:
                cur.execute("SELECT min(id), max(id), count(*) FROM items WHERE period_id = ?", (spec['id'],))
                min_id, max_id, count = cur.fetchone()
                self.assertEqual(count, spec['items'], f"Item count for period {spec['id']} altered: {count} != {spec['items']}")
                self.assertEqual(min_id, spec['min_item_id'], f"Item min ID for period {spec['id']} altered: {min_id} != {spec['min_item_id']}")
                self.assertEqual(max_id, spec['max_item_id'], f"Item max ID for period {spec['id']} altered: {max_id} != {spec['max_item_id']}")
        finally:
            conn.close()

    def test_04_zero_pb_lpp_and_modis_test_residue(self):
        """Verifies pb_sessions, lpp_snapshots, and modis_racks contain zero synthetic/test residue in prod DB."""
        conn = _connect_ro(self.db_path)
        try:
            cur = conn.cursor()
            bad_pb = cur.execute(
                "SELECT session_label, source_filename FROM pb_sessions "
                "WHERE LOWER(COALESCE(session_label, '')) LIKE '%test%' "
                "OR LOWER(COALESCE(source_filename, '')) LIKE '%test%' "
                "OR LOWER(COALESCE(source_filename, '')) LIKE '%dummy%'"
            ).fetchall()
            self.assertEqual(len(bad_pb), 0, f"Found test residue in pb_sessions: {bad_pb}")

            bad_lpp = cur.execute(
                "SELECT report_date, source_filename FROM lpp_snapshots "
                "WHERE LOWER(COALESCE(source_filename, '')) LIKE '%test%' "
                "OR LOWER(COALESCE(source_filename, '')) LIKE '%dummy%' "
                "OR LOWER(COALESCE(source_filename, '')) LIKE '%synthetic%'"
            ).fetchall()
            self.assertEqual(len(bad_lpp), 0, f"Found test residue in lpp_snapshots: {bad_lpp}")

            bad_modis = cur.execute(
                "SELECT kode_modis, nama_modis FROM modis_racks "
                "WHERE LOWER(COALESCE(kode_modis, '')) LIKE '%test%' "
                "OR LOWER(COALESCE(nama_modis, '')) LIKE '%dummy%'"
            ).fetchall()
            self.assertEqual(len(bad_modis), 0, f"Found test residue in modis_racks: {bad_modis}")
        finally:
            conn.close()

    def test_05_no_orphaned_or_test_labeled_periods(self):
        """Verifies no periods contain '(Test)', 'Januari', or bogus test labels."""
        conn = _connect_ro(self.db_path)
        try:
            cur = conn.cursor()
            cur.execute("SELECT period_label FROM periods WHERE period_label LIKE '%Test%' OR period_label LIKE '%Jan%'")
            bogus = cur.fetchall()
        finally:
            conn.close()

        self.assertEqual(len(bogus), 0, f"Found bogus/test periods in production DB: {bogus}")

    def test_06_database_integrity_and_foreign_keys_ok(self):
        """Verifies SQLite PRAGMA integrity_check and foreign_key_check return cleanly."""
        conn = _connect_ro(self.db_path)
        try:
            cur = conn.cursor()
            cur.execute("PRAGMA integrity_check")
            status = cur.fetchone()[0]
            self.assertEqual(status, 'ok', f"PRAGMA integrity_check failed: {status}")

            cur.execute("PRAGMA foreign_key_check")
            fk_violations = cur.fetchall()
            self.assertEqual(len(fk_violations), 0, f"PRAGMA foreign_key_check found violations: {fk_violations}")
        finally:
            conn.close()

    def test_07_isolated_canonical_checksum_and_prod_immutability(self):
        """
        Verifies:
        1. Operational writes (init_db, replace_modis_data, save_lpp_snapshot, save_custom_product_category)
           on an isolated copy preserve the exact canonical periods/items SHA-256 digest (R5).
        2. data/pareto_store.db remains byte-for-byte untouched throughout this suite.
        """
        self.assertTrue(os.path.exists(self.db_path), f"Database file not found: {self.db_path}")
        self.assertIsNotNone(self.initial_hash, "Initial hash was not captured in setUpClass")

        old_env = os.environ.get('PARETO_DB_PATH')
        old_db = get_db_path()
        tmp_dir = tempfile.mkdtemp(prefix='test_db_iso_')
        iso_db = os.path.join(tmp_dir, 'isolated_copy.db')
        try:
            shutil.copy2(self.db_path, iso_db)
            set_db_path(iso_db)
            init_db()

            iso_before_canon = _canonical_archive_digest(iso_db)
            self.assertEqual(iso_before_canon, self.initial_canonical)

            replace_modis_data(
                racks=[{'kode_modis': 'TST01O01001', 'nama_modis': 'TEST RAK', 'sheet_name': 'TEST', 'kode_rak': 1}],
                placements=[{'kode_modis': 'TST01O01001', 'plu_raw': '0007770', 'name': 'KOPI', 'shelfing': 1, 'urut': 1}],
            )
            save_lpp_snapshot(
                {'report_date': '2026-10-31', 'store_name': 'TITAN', 'source_filename': 'test.xls'},
                [{'plu': '0007770', 'name': 'KOPI', 'divisi_code': '101', 'divisi_name': 'FOOD', 'qty_akhir': 5, 'rp_akhir': 25000}],
            )
            save_custom_product_category('7400010', 'SEMBAKO', 'Sembako & Dapur', 'TITAN TELUR')

            iso_after_canon = _canonical_archive_digest(iso_db)
            self.assertEqual(
                iso_after_canon,
                iso_before_canon,
                "Operational v3 writes mutated canonical periods/items archive in isolated DB!",
            )
        finally:
            set_db_path(old_db)
            if old_env is None:
                os.environ.pop('PARETO_DB_PATH', None)
            else:
                os.environ['PARETO_DB_PATH'] = old_env
            shutil.rmtree(tmp_dir, ignore_errors=True)

        current_size, current_hash = _file_sig(self.db_path)
        current_canon = _canonical_archive_digest(self.db_path)
        self.assertEqual((current_size, current_hash), (self.initial_size, self.initial_hash))
        self.assertEqual(current_canon, self.initial_canonical)


if __name__ == '__main__':
    unittest.main()

