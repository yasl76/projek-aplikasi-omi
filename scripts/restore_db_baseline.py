"""
Deterministic Database Baseline Restoration Script for Sistem Analisa Pareto Toko
Restores data/pareto_store.db to authoritative pristine baseline:
- File Size: exactly 471,040 bytes
- SHA-256: 7ff295ef00951ad87eec0312b788f05e176d3fd67f2bf951dda0ab6c752a8e55
- Periods: 3 (Juni ID 272, Juli ID 126, Agustus ID 67)
- Items: 3,235 records
- PB Sessions: 0
"""
import os
import sys
import shutil
import sqlite3
import hashlib

EXPECTED_SHA256 = "7ff295ef00951ad87eec0312b788f05e176d3fd67f2bf951dda0ab6c752a8e55"
EXPECTED_SIZE = 471040

def compute_sha256(filepath):
    h = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()

def restore():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_db = os.path.join(repo_root, 'data', 'pareto_store.db')
    golden_db = os.path.join(repo_root, 'data', 'pareto_store_pristine_baseline.db')
    backup_src = os.path.join(repo_root, 'dist', 'Installer_Package', 'SistemParetoToko', '_internal', 'data', 'pareto_store_backup_pre_m1.db')

    os.makedirs(os.path.dirname(target_db), exist_ok=True)

    # Fast path: copy from golden baseline if already created and valid
    if os.path.exists(golden_db) and compute_sha256(golden_db) == EXPECTED_SHA256:
        shutil.copyfile(golden_db, target_db)
    else:
        # Generate baseline from pre-sanitization backup
        if not os.path.exists(backup_src):
            backup_src = os.path.join(repo_root, 'dist', 'SistemParetoToko', '_internal', 'data', 'pareto_store_backup_pre_m1.db')
        assert os.path.exists(backup_src), f"Backup source not found: {backup_src}"

        shutil.copyfile(backup_src, target_db)
        conn = sqlite3.connect(target_db)
        cur = conn.cursor()
        cur.execute('PRAGMA foreign_keys = ON;')
        cur.execute('DELETE FROM items WHERE period_id IN (453, 454);')
        cur.execute('DELETE FROM periods WHERE id IN (453, 454);')
        cur.execute('DELETE FROM pb_session_items;')
        cur.execute('DELETE FROM pb_sessions;')
        cur.execute("DELETE FROM sqlite_sequence WHERE name IN ('pb_sessions', 'pb_session_items');")
        conn.commit()
        cur.execute('VACUUM;')
        conn.close()

        # Save golden copy
        shutil.copyfile(target_db, golden_db)

    # Final assertion
    actual_size = os.path.getsize(target_db)
    actual_hash = compute_sha256(target_db)
    assert actual_size == EXPECTED_SIZE, f"Size mismatch: {actual_size} != {EXPECTED_SIZE}"
    assert actual_hash == EXPECTED_SHA256, f"Hash mismatch: {actual_hash} != {EXPECTED_SHA256}"
    print(f"[SUCCESS] data/pareto_store.db restored: {actual_size} bytes, SHA-256: {actual_hash}")

if __name__ == '__main__':
    restore()
