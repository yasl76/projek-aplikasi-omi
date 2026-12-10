import os
import sys
import unittest
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parser import parse_excel_file, validate_parsed_sales_report
from src.database import init_db, save_period_data, delete_period, cleanup_corrupted_periods, get_connection, get_all_periods

class TestValidationAndDeletion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        from src.database import set_db_path, init_db
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_validation.db')
        set_db_path(cls.test_db_path)
        init_db()

    @classmethod
    def tearDownClass(cls):
        import shutil
        from src.database import set_db_path
        set_db_path(cls._old_db)
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def setUp(self):
        self.temp_files = []

    def tearDown(self):
        for f in self.temp_files:
            if os.path.exists(f):
                try:
                    os.remove(f)
                except Exception:
                    pass

    def test_reject_payroll_sheet_non_sales(self):
        """Verify that non-sales Excel files (like employee salary/payroll) are strictly rejected."""
        df_payroll = pd.DataFrame({
            'No': [1, 2, 3],
            'Nama Karyawan': ['Budi Santoso', 'Siti Rahma', 'Ahmad Fauzi'],
            'Jabatan': ['Kasir', 'Pramuniaga', 'Kepala Toko'],
            'Gaji Pokok': [3500000, 3200000, 4800000],
            'Tunjangan': [500000, 400000, 800000]
        })
        temp_path = "temp_test_gaji_karyawan.xlsx"
        df_payroll.to_excel(temp_path, index=False)
        self.temp_files.append(temp_path)

        with self.assertRaises(ValueError) as ctx:
            parse_excel_file(temp_path)
        self.assertIn("ditolak", str(ctx.exception).lower())

    def test_reject_empty_excel_sheet(self):
        """Verify that completely empty Excel files are rejected."""
        df_empty = pd.DataFrame()
        temp_path = "temp_test_empty.xlsx"
        df_empty.to_excel(temp_path, index=False)
        self.temp_files.append(temp_path)

        with self.assertRaises(ValueError) as ctx:
            parse_excel_file(temp_path)
        self.assertIn("ditolak", str(ctx.exception).lower())

    def test_accept_valid_pareto_excel(self):
        """Verify that genuine Pareto reports (Laporan Pareto Aug.xls) pass validation with 100% integrity."""
        valid_path = "Laporan Pareto Aug.xls"
        if os.path.exists(valid_path):
            res = parse_excel_file(valid_path)
            self.assertEqual(res['store_name'], "TITAN EKSEKUTIF MART")
            self.assertEqual(res['month_no'], 8)
            self.assertEqual(len(res['df']), 1105)
            self.assertGreater(res['total_sales'], 0)

    def test_delete_period_and_cascade_items(self):
        """Verify delete_period deletes both the period and all related items from SQLite."""
        p_info = {'period_label': 'Test Delete Period', 'store_name': 'Test Mart', 'year': 2026, 'month_no': 11}
        df_items = pd.DataFrame([
            {'no': 1, 'plu': 'TEST01', 'name': 'Barang Test 1', 'qty_sold': 10, 'unit_price': 5000, 'sales_amount': 50000, 'qty_stock': 20, 'pkm': 25, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
            {'no': 2, 'plu': 'TEST02', 'name': 'Barang Test 2', 'qty_sold': 5, 'unit_price': 10000, 'sales_amount': 50000, 'qty_stock': 15, 'pkm': 20, 'pareto_class': 'A', 'cum_pct': 100.0, 'rank_no': 2}
        ])
        
        p_id = save_period_data(p_info, df_items)
        self.assertIsNotNone(p_id)
        
        # Verify items exist
        conn = get_connection()
        cur = conn.cursor()
        cur.execute('SELECT count(*) FROM items WHERE period_id = ?', (p_id,))
        self.assertEqual(cur.fetchone()[0], 2)
        conn.close()
        
        # Now delete period
        res = delete_period(p_id)
        self.assertTrue(res)
        
        # Verify period and items are deleted
        conn = get_connection()
        cur = conn.cursor()
        cur.execute('SELECT count(*) FROM periods WHERE id = ?', (p_id,))
        self.assertEqual(cur.fetchone()[0], 0)
        cur.execute('SELECT count(*) FROM items WHERE period_id = ?', (p_id,))
        self.assertEqual(cur.fetchone()[0], 0)
        conn.close()

    def test_cleanup_corrupted_periods(self):
        """Verify cleanup_corrupted_periods removes periods with 0 items or 0 sales."""
        conn = get_connection()
        cur = conn.cursor()
        cur.execute('INSERT INTO periods (period_label, store_name, total_items, total_sales, year, month_no) VALUES (?, ?, ?, ?, ?, ?)',
                    ('Corrupted Period', 'Test Store', 0, 0, 2026, 1))
        bogus_id = cur.lastrowid
        conn.commit()
        conn.close()
        
        cleanup_corrupted_periods()
        
        conn = get_connection()
        cur = conn.cursor()
        cur.execute('SELECT count(*) FROM periods WHERE id = ?', (bogus_id,))
        self.assertEqual(cur.fetchone()[0], 0)
        conn.close()

if __name__ == '__main__':
    unittest.main()
