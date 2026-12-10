import os
import sys
import time
import tempfile
import shutil
import unittest
import msvcrt
import pandas as pd
import numpy as np
import openpyxl

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.pareto_engine import export_pareto_to_excel, export_restock_to_excel
from src.recap_engine import export_multi_period_recap_excel
from src.pb_engine import export_pb_excel
from src.api import JsApi
from src.database import set_db_path, get_connection

class TestEmpiricalExportAndConcurrencyStress(unittest.TestCase):
    """
    Adversarial empirical stress-test harness for Excel export engines
    and Windows file locking ([WinError 32]) mitigations.
    """

    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp(prefix="stress_export_test_")
        cls.orig_db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
        cls.test_db = os.path.join(cls.temp_dir, "isolated_stress.db")
        if os.path.exists(cls.orig_db_path):
            shutil.copyfile(cls.orig_db_path, cls.test_db)
        set_db_path(cls.test_db)

    @classmethod
    def tearDownClass(cls):
        set_db_path(getattr(cls, '_old_db', None))
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def _sample_pareto_df(self, count=10):
        data = []
        for i in range(1, count + 1):
            data.append({
                'rank_no': i,
                'plu': f"PLU{i:04d}",
                'name': f"Barang Uji {i}",
                'pareto_class': 'A' if i <= count * 0.2 else ('B' if i <= count * 0.5 else 'C'),
                'qty_sold': float(100 * (count - i + 1)),
                'unit_price': 15000.0,
                'sales_amount': float(100 * (count - i + 1) * 15000),
                'cum_pct': float(min(100.0, (i / count) * 100))
            })
        return pd.DataFrame(data)

    def _sample_recap_data(self, count=10):
        periods = [
            {'id': 1, 'period_label': 'Juni 2026'},
            {'id': 2, 'period_label': 'Juli 2026'},
            {'id': 3, 'period_label': 'Agustus 2026'}
        ]
        items = []
        for i in range(1, count + 1):
            items.append({
                'rank_no': i,
                'plu': f"PLU{i:04d}",
                'prefix_label': '74 - FRESH FOOD',
                'name': f"Produk Konsolidasi {i}",
                'pareto_class': 'A' if i <= 3 else ('B' if i <= 7 else 'C'),
                'total_sales': 5000000.0,
                'avg_monthly_sales': 1666666.6,
                'total_qty': 300.0,
                'avg_monthly_qty': 100.0,
                'latest_unit_price': 16500.0,
                'active_months': 3,
                'history_classes': ['A', 'A', 'B'],
                'status_label': 'STABIL',
                'status_code': 'STABLE'
            })
        summary = {
            'total_sales': 50000000.0,
            'avg_monthly_sales': 16666666.0,
            'total_qty': 3000.0,
            'avg_monthly_qty': 1000.0,
            'total_sku': count,
            'stable_a_sku': 3,
            'upgraded_sku': 1,
            'class_a_sales': 40000000.0,
            'class_a_pct': 80.0,
            'class_a_sku': 3,
            'class_a_sku_pct': 30.0,
            'class_b_sales': 7500000.0,
            'class_b_pct': 15.0,
            'class_b_sku': 4,
            'class_b_sku_pct': 40.0,
            'class_c_sales': 2500000.0,
            'class_c_pct': 5.0,
            'class_c_sku': 3,
            'class_c_sku_pct': 30.0
        }
        return {
            'periods': periods,
            'summary': summary,
            'items_df': pd.DataFrame(items)
        }

    def _sample_pb_df(self, count=10):
        items = []
        for i in range(1, count + 1):
            items.append({
                'plu': f"PLU{i:04d}",
                'name': f"Item PB {i}",
                'retail_dept': 'FOOD',
                'pareto_class': 'A' if i <= 3 else 'B',
                'category_type': 'DC' if i % 2 == 1 else 'PLU_74',
                'qty_stock': 2.0 if i <= 2 else 15.0,
                'pkm': 20.0,
                'qty_sold': 35.0,
                'stock_pkm_ratio': 10.0 if i <= 2 else 75.0,
                'doh_days': 1.7,
                'str_pct': 94.5,
                'unit_price': 12500.0,
                'rekomendasi_order': 18,
                'estimasi_biaya': 225000.0,
                'status_urgensi': 'KRITIS - HABIS' if i <= 2 else 'AMAN'
            })
        metrics = {
            'total_kritis': 2,
            'total_oos': 1,
            'total_class_a_kritis': 2,
            'total_order_units': 150,
            'total_estimasi_budget': 1875000.0
        }
        return pd.DataFrame(items), metrics

    # =========================================================================
    # SUITE 1: RAPID SEQUENTIAL EXPORT & FILE DESCRIPTOR RELEASE (WinError 32)
    # =========================================================================

    def test_01_rapid_sequential_pareto_export_and_immediate_deletion(self):
        """Stress-tests Pareto export 30 times in tight loop with immediate deletion."""
        target_path = os.path.join(self.temp_dir, "churn_pareto.xlsx")
        df = self._sample_pareto_df(20)
        
        t0 = time.time()
        iterations = 30
        for i in range(iterations):
            out = export_pareto_to_excel(df, target_path, period_label=f"Iterasi-{i}", store_name=f"TOKO CHURN {i}")
            self.assertEqual(out, target_path)
            self.assertTrue(os.path.exists(target_path))
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Analisa Pareto", wb.sheetnames)
            wb.close()
            os.remove(target_path)
            self.assertFalse(os.path.exists(target_path))
        elapsed = time.time() - t0
        print(f"\n[STRESS 01] Pareto Rapid Churn: {iterations} cycles in {elapsed:.2f}s ({elapsed/iterations*1000:.1f}ms/op) - PASSED")

    def test_02_rapid_sequential_recap_export_and_immediate_deletion(self):
        """Stress-tests Multi-Period Recap export 30 times in tight loop with immediate deletion."""
        target_path = os.path.join(self.temp_dir, "churn_recap.xlsx")
        recap_data = self._sample_recap_data(20)
        
        t0 = time.time()
        iterations = 30
        for i in range(iterations):
            out = export_multi_period_recap_excel(recap_data, target_path)
            self.assertEqual(out, target_path)
            self.assertTrue(os.path.exists(target_path))
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Ringkasan Konsolidasi", wb.sheetnames)
            self.assertIn("Detail Peringkat Konsolidasi", wb.sheetnames)
            wb.close()
            os.remove(target_path)
            self.assertFalse(os.path.exists(target_path))
        elapsed = time.time() - t0
        print(f"[STRESS 02] Recap Rapid Churn: {iterations} cycles in {elapsed:.2f}s ({elapsed/iterations*1000:.1f}ms/op) - PASSED")

    def test_03_rapid_sequential_pb_export_and_immediate_deletion(self):
        """Stress-tests PB export 30 times in tight loop with immediate deletion."""
        target_path = os.path.join(self.temp_dir, "churn_pb.xlsx")
        pb_df, metrics = self._sample_pb_df(20)
        
        t0 = time.time()
        iterations = 30
        for i in range(iterations):
            out = export_pb_excel(pb_df, metrics, target_path, period_label="Agustus 2026",
                                  store_info={'storeName': f'OMI CHURN {i}', 'storeCode': 'O8BM'})
            self.assertEqual(out, target_path)
            self.assertTrue(os.path.exists(target_path))
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Formulir PB Toko", wb.sheetnames)
            wb.close()
            os.remove(target_path)
            self.assertFalse(os.path.exists(target_path))
        elapsed = time.time() - t0
        print(f"[STRESS 03] PB Rapid Churn: {iterations} cycles in {elapsed:.2f}s ({elapsed/iterations*1000:.1f}ms/op) - PASSED")

    def test_03b_rapid_cross_engine_interleaved_export(self):
        """Stress-tests interleaved sequential exports between all engines to identical path."""
        target_path = os.path.join(self.temp_dir, "churn_interleaved.xlsx")
        df_p = self._sample_pareto_df(10)
        recap_data = self._sample_recap_data(10)
        pb_df, metrics = self._sample_pb_df(10)
        
        t0 = time.time()
        cycles = 10
        for c in range(cycles):
            # 1. Pareto
            export_pareto_to_excel(df_p, target_path)
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Analisa Pareto", wb.sheetnames)
            wb.close()
            # 2. Recap overwrite
            export_multi_period_recap_excel(recap_data, target_path)
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Ringkasan Konsolidasi", wb.sheetnames)
            wb.close()
            # 3. PB overwrite
            export_pb_excel(pb_df, metrics, target_path)
            wb = openpyxl.load_workbook(target_path, read_only=True)
            self.assertIn("Formulir PB Toko", wb.sheetnames)
            wb.close()
            # Delete
            os.remove(target_path)
        elapsed = time.time() - t0
        print(f"[STRESS 03b] Interleaved Churn: {cycles * 3} overwrites in {elapsed:.2f}s - PASSED")

    # =========================================================================
    # SUITE 2: DIRECTORY AUTO-CREATION & PATH ANOMALIES
    # =========================================================================

    def test_04_directory_auto_creation_deep_nested_paths(self):
        """Verifies multi-level non-existent directory paths are recursively auto-created."""
        deep_dir = os.path.join(self.temp_dir, "lvl1", "lvl2", "lvl3", "lvl4")
        self.assertFalse(os.path.exists(deep_dir))
        
        target_p = os.path.join(deep_dir, "pareto.xlsx")
        target_r = os.path.join(deep_dir, "recap.xlsx")
        target_b = os.path.join(deep_dir, "pb.xlsx")
        
        export_pareto_to_excel(self._sample_pareto_df(5), target_p)
        export_multi_period_recap_excel(self._sample_recap_data(5), target_r)
        pb_df, metrics = self._sample_pb_df(5)
        export_pb_excel(pb_df, metrics, target_b)
        
        self.assertTrue(os.path.exists(target_p))
        self.assertTrue(os.path.exists(target_r))
        self.assertTrue(os.path.exists(target_b))

    def test_05_bare_filename_without_directory_path(self):
        """Verifies exporting to bare filename in current directory succeeds without WinError 3."""
        bare_p = "test_bare_pareto_temp.xlsx"
        bare_r = "test_bare_recap_temp.xlsx"
        bare_b = "test_bare_pb_temp.xlsx"
        try:
            export_pareto_to_excel(self._sample_pareto_df(3), bare_p)
            export_multi_period_recap_excel(self._sample_recap_data(3), bare_r)
            pb_df, metrics = self._sample_pb_df(3)
            export_pb_excel(pb_df, metrics, bare_b)
            
            self.assertTrue(os.path.exists(bare_p))
            self.assertTrue(os.path.exists(bare_r))
            self.assertTrue(os.path.exists(bare_b))
        finally:
            for b in [bare_p, bare_r, bare_b]:
                if os.path.exists(b):
                    try:
                        os.remove(b)
                    except Exception:
                        pass

    def test_06_paths_with_spaces_and_special_directory_characters(self):
        """Verifies paths containing spaces, brackets, and Indonesian accent marks."""
        special_dir = os.path.join(self.temp_dir, "Toko OMI [Cabang #01] & Gudang Utama")
        target_file = os.path.join(special_dir, "Laporan_Pareto (Agustus 2026).xlsx")
        
        export_pareto_to_excel(self._sample_pareto_df(5), target_file, store_name="Cabang #01")
        self.assertTrue(os.path.exists(target_file))

    # =========================================================================
    # SUITE 3: BOUNDARY & EXTREME INPUT VALUES
    # =========================================================================

    def test_07_empty_dataframe_and_minimal_dictionaries(self):
        """Verifies graceful export when DataFrames are empty (0 rows)."""
        empty_pareto_path = os.path.join(self.temp_dir, "empty_pareto.xlsx")
        empty_recap_path = os.path.join(self.temp_dir, "empty_recap.xlsx")
        empty_pb_path = os.path.join(self.temp_dir, "empty_pb.xlsx")
        
        # 1. Pareto with 0 rows
        empty_pareto_df = pd.DataFrame(columns=['rank_no', 'plu', 'name', 'pareto_class', 'qty_sold', 'unit_price', 'sales_amount', 'cum_pct'])
        export_pareto_to_excel(empty_pareto_df, empty_pareto_path)
        self.assertTrue(os.path.exists(empty_pareto_path))
        wb_p = openpyxl.load_workbook(empty_pareto_path)
        self.assertEqual(wb_p.active["A1"].value, "LAPORAN ANALISA PARETO PENJUALAN")
        wb_p.close()
        
        # 2. Recap with empty items and minimal summary
        empty_recap_data = {'periods': [], 'summary': {}, 'items_df': pd.DataFrame()}
        export_multi_period_recap_excel(empty_recap_data, empty_recap_path)
        self.assertTrue(os.path.exists(empty_recap_path))
        wb_r = openpyxl.load_workbook(empty_recap_path)
        self.assertIn("Ringkasan Konsolidasi", wb_r.sheetnames)
        wb_r.close()
        
        # 3. PB with 0 rows and empty metrics
        empty_pb_df = pd.DataFrame(columns=['plu', 'name', 'retail_dept', 'pareto_class', 'category_type', 'qty_stock', 'pkm', 'qty_sold', 'stock_pkm_ratio', 'doh_days', 'str_pct', 'unit_price', 'rekomendasi_order', 'estimasi_biaya', 'status_urgensi'])
        export_pb_excel(empty_pb_df, {}, empty_pb_path)
        self.assertTrue(os.path.exists(empty_pb_path))
        wb_b = openpyxl.load_workbook(empty_pb_path)
        self.assertIn("Formulir PB Toko", wb_b.sheetnames)
        wb_b.close()

    def test_08_adversarial_store_names_and_period_labels(self):
        """Verifies special characters, unicode emoji, and extreme lengths in store names."""
        adversarial_cases = [
            ("None_store", None, ""),
            ("Empty_store", "", None),
            ("Emoji_store", "🛒 Supermarket OMI Berkah 🌟 & Grosir", "Juni 2026 📅"),
            ("Special_chars", 'Toko "Maju Lancar" <100%> & (DC-O8BM) / Pusat', "Periode [Q3-2026]"),
            ("Very_long_string", "A" * 300, "B" * 200)
        ]
        for name, s_name, p_label in adversarial_cases:
            target = os.path.join(self.temp_dir, f"adv_{name}.xlsx")
            export_pareto_to_excel(self._sample_pareto_df(3), target, period_label=p_label or "", store_name=s_name or "")
            self.assertTrue(os.path.exists(target))
            wb = openpyxl.load_workbook(target)
            ws = wb.active
            if s_name:
                self.assertIn(s_name[:20], ws["A2"].value)
            wb.close()

    def test_09_channel_segregation_in_pb_export(self):
        """Verifies PLU_74 vs DC channel tabs yield proper workbook titles and headers."""
        pb_df, metrics = self._sample_pb_df(5)
        
        path_plu74 = os.path.join(self.temp_dir, "pb_plu74.xlsx")
        export_pb_excel(pb_df, metrics, path_plu74, channel_tab='PLU_74')
        wb_74 = openpyxl.load_workbook(path_plu74)
        self.assertIn("Belanja Manual PLU 74", wb_74.sheetnames)
        self.assertIn("CHECKLIST BELANJA MANUAL", wb_74["Belanja Manual PLU 74"]["A1"].value)
        wb_74.close()
        
        path_dc = os.path.join(self.temp_dir, "pb_dc.xlsx")
        export_pb_excel(pb_df, metrics, path_dc, channel_tab='DC')
        wb_dc = openpyxl.load_workbook(path_dc)
        self.assertIn("Formulir PB Indogrosir", wb_dc.sheetnames)
        self.assertIn("DC INDOGROSIR", wb_dc["Formulir PB Indogrosir"]["A1"].value)
        wb_dc.close()

    # =========================================================================
    # SUITE 4: LOCKED FILE SCENARIOS & API BRIDGE PERMISSIONERROR
    # =========================================================================

    def test_10_locked_file_raises_permission_error_and_closes_workbook(self):
        """Tests that attempting to export to an exclusive Windows locked file raises PermissionError."""
        locked_path = os.path.join(self.temp_dir, "file_locked_by_excel.xlsx")
        with open(locked_path, 'wb') as f:
            f.write(b'1234')

        f_lock = open(locked_path, 'r+b')
        msvcrt.locking(f_lock.fileno(), msvcrt.LK_NBLCK, 4)
        try:
            with self.assertRaises(PermissionError):
                export_pareto_to_excel(self._sample_pareto_df(5), locked_path)
            with self.assertRaises(PermissionError):
                export_multi_period_recap_excel(self._sample_recap_data(5), locked_path)
            pb_df, metrics = self._sample_pb_df(5)
            with self.assertRaises(PermissionError):
                export_pb_excel(pb_df, metrics, locked_path)
        finally:
            try:
                msvcrt.locking(f_lock.fileno(), msvcrt.LK_UNLCK, 4)
            except Exception:
                pass
            f_lock.close()
            if os.path.exists(locked_path):
                os.remove(locked_path)

    def test_11_api_bridge_catches_locked_file_and_returns_clean_toast(self):
        """Tests that JsApi export endpoints catch PermissionError and return is_locked=True."""
        class MockWindow:
            def __init__(self, target):
                self.target = target
            def create_file_dialog(self, *args, **kwargs):
                return self.target

        locked_path = os.path.join(self.temp_dir, "api_locked_target.xlsx")
        with open(locked_path, 'wb') as f:
            f.write(b'1234')

        f_lock = open(locked_path, 'r+b')
        msvcrt.locking(f_lock.fileno(), msvcrt.LK_NBLCK, 4)

        try:
            api = JsApi()
            api._window = MockWindow(locked_path)

            # Fetch valid period
            periods_res = api.get_periods()
            periods = periods_res.get("periods", [])
            valid_pid = periods[0]["id"] if periods else 67

            # 1. Pareto API
            res_p = api.export_pareto_excel(period_id=valid_pid)
            self.assertFalse(res_p.get("success"))
            self.assertTrue(res_p.get("is_locked"))
            self.assertIn("Microsoft Excel", res_p.get("error", ""))

            # 2. Recap API
            res_r = api.export_recap_excel(start_period_id=valid_pid, end_period_id=valid_pid)
            self.assertFalse(res_r.get("success"))
            self.assertTrue(res_r.get("is_locked"))
            self.assertIn("Microsoft Excel", res_r.get("error", ""))

            # 3. PB API
            res_b = api.export_pb_excel(period_id=valid_pid)
            self.assertFalse(res_b.get("success"))
            self.assertTrue(res_b.get("is_locked"))
            self.assertIn("Microsoft Excel", res_b.get("error", ""))
        finally:
            try:
                msvcrt.locking(f_lock.fileno(), msvcrt.LK_UNLCK, 4)
            except Exception:
                pass
            f_lock.close()
            if os.path.exists(locked_path):
                os.remove(locked_path)

    # =========================================================================
    # SUITE 5: LARGE VOLUME REALISTIC STRESS (3,000 - 5,000 SKUs)
    # =========================================================================

    def test_12_large_volume_5000_skus_pareto_export(self):
        """Stress-tests Pareto export with 5,000 SKUs (exceeding full store catalog)."""
        target = os.path.join(self.temp_dir, "pareto_5000_skus.xlsx")
        df_5000 = self._sample_pareto_df(5000)
        
        t0 = time.time()
        out = export_pareto_to_excel(df_5000, target, period_label="Skala Besar 5000 SKU")
        elapsed = time.time() - t0
        
        self.assertEqual(out, target)
        self.assertTrue(os.path.exists(target))
        file_size_kb = os.path.getsize(target) / 1024
        print(f"\n[VOLUME STRESS] 5,000 SKUs Pareto exported in {elapsed:.2f}s ({file_size_kb:.1f} KB) - PASSED")
        self.assertLess(elapsed, 25.0, f"5,000 SKUs export too slow: {elapsed:.2f}s")

    def test_13_large_volume_3000_skus_pb_export(self):
        """Stress-tests PB export with 3,000 SKUs (60,000 styled cells)."""
        target = os.path.join(self.temp_dir, "pb_3000_skus.xlsx")
        pb_df_3000, metrics = self._sample_pb_df(3000)
        
        t0 = time.time()
        out = export_pb_excel(pb_df_3000, metrics, target, period_label="Skala Besar 3000 SKU")
        elapsed = time.time() - t0
        
        self.assertEqual(out, target)
        self.assertTrue(os.path.exists(target))
        file_size_kb = os.path.getsize(target) / 1024
        print(f"[VOLUME STRESS] 3,000 SKUs PB exported in {elapsed:.2f}s ({file_size_kb:.1f} KB) - PASSED")
        self.assertLess(elapsed, 25.0, f"3,000 SKUs export too slow: {elapsed:.2f}s")

    def test_14_large_volume_3000_skus_recap_export(self):
        """Stress-tests Recap export with 3,000 consolidated SKUs."""
        target = os.path.join(self.temp_dir, "recap_3000_skus.xlsx")
        recap_3000 = self._sample_recap_data(3000)
        
        t0 = time.time()
        out = export_multi_period_recap_excel(recap_3000, target)
        elapsed = time.time() - t0
        
        self.assertEqual(out, target)
        self.assertTrue(os.path.exists(target))
        file_size_kb = os.path.getsize(target) / 1024
        print(f"[VOLUME STRESS] 3,000 SKUs Recap exported in {elapsed:.2f}s ({file_size_kb:.1f} KB) - PASSED")
        self.assertLess(elapsed, 25.0, f"3,000 SKUs export too slow: {elapsed:.2f}s")

if __name__ == '__main__':
    unittest.main()
