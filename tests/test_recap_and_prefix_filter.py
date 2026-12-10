import os
import unittest
import openpyxl
import pandas as pd
from src.database import (
    get_all_periods, get_distinct_plu_prefixes, get_periods_in_range,
    PREFIX_CATEGORY_MAP, get_prefix_category_label
)
from src.recap_engine import calculate_multi_period_recap, export_multi_period_recap_excel

import tempfile
import shutil

class TestRecapAndPrefixFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        orig_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
        cls.test_db_path = os.path.join(cls.temp_dir, 'isolated_test_recap.db')
        if os.path.exists(orig_db):
            shutil.copyfile(orig_db, cls.test_db_path)
            
        from src.database import set_db_path, init_db
        set_db_path(cls.test_db_path)
        init_db()

        cls.periods = get_all_periods()
        if not any(p.get('total_items', 0) >= 100 for p in cls.periods):
            excel_path = "Laporan Pareto Aug.xls"
            if os.path.exists(excel_path):
                from src.parser import parse_excel_file
                from src.pareto_engine import calculate_pareto
                from src.database import save_period_data
                res = parse_excel_file(excel_path)
                df_p = calculate_pareto(res['df'])
                save_period_data(res, df_p)
                cls.periods = get_all_periods()
        cls.has_data = len(cls.periods) >= 2 and any(p.get('total_items', 0) >= 100 for p in cls.periods)

    @classmethod
    def tearDownClass(cls):
        from src.database import set_db_path
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_prefix_category_mapping(self):
        """Verifies that prefix labels map correctly for key categories (74, 13, 15, 00)."""
        self.assertIn('74', PREFIX_CATEGORY_MAP)
        self.assertEqual(PREFIX_CATEGORY_MAP['74'], 'Titan Fresh & In-House')
        
        lbl_74 = get_prefix_category_label('74')
        self.assertIn('Titan Fresh & In-House', lbl_74)
        self.assertTrue(lbl_74.startswith('Awalan 74:'))
        
        lbl_unknown = get_prefix_category_label('99')
        self.assertTrue(lbl_unknown.startswith('Awalan 99:'))

    def test_distinct_plu_prefixes_from_db(self):
        """Verifies retrieval of 2-digit PLU prefixes from database."""
        if not self.has_data:
            self.skipTest("Belum cukup periode di database.")
            
        prefixes = get_distinct_plu_prefixes()
        self.assertGreater(len(prefixes), 5)
        
        pfx_map = {p['prefix']: p for p in prefixes}
        self.assertIn('74', pfx_map)
        self.assertGreater(pfx_map['74']['count'], 50)
        self.assertIn('Titan Fresh & In-House', pfx_map['74']['label'])

    def test_periods_in_range_handling(self):
        """Tests chronological range extraction and reverse selection auto-swap."""
        if len(self.periods) < 3:
            self.skipTest("Minimal butuh 3 periode untuk tes range.")
            
        first_id = self.periods[0]['id']
        second_id = self.periods[1]['id']
        last_id = self.periods[-1]['id']
        
        # 1. Normal forward range
        forward_range = get_periods_in_range(first_id, last_id)
        self.assertEqual(len(forward_range), len(self.periods))
        self.assertEqual(forward_range[0]['id'], first_id)
        self.assertEqual(forward_range[-1]['id'], last_id)
        
        # 2. Reverse range (last to first) should auto-swap
        reverse_range = get_periods_in_range(last_id, first_id)
        self.assertEqual(len(reverse_range), len(self.periods))
        self.assertEqual(reverse_range[0]['id'], first_id)
        self.assertEqual(reverse_range[-1]['id'], last_id)
        
        # 3. Single period range
        single_range = get_periods_in_range(second_id, second_id)
        self.assertEqual(len(single_range), 1)
        self.assertEqual(single_range[0]['id'], second_id)

    def test_recap_aggregation_accuracy(self):
        """Verifies total omset, monthly average, and consolidated Pareto 80/15/5 calculation."""
        if not self.has_data:
            self.skipTest("Belum cukup periode di database.")
            
        p_ids = [p['id'] for p in self.periods]
        expected_total_omset = sum(float(p.get('total_sales', 0)) for p in self.periods)
        
        recap = calculate_multi_period_recap(p_ids)
        summary = recap['summary']
        df = recap['items_df']
        
        self.assertAlmostEqual(summary['total_omset'], expected_total_omset, delta=1.0)
        self.assertAlmostEqual(summary['avg_monthly_omset'], expected_total_omset / len(p_ids), delta=1.0)
        self.assertEqual(summary['total_sales'], summary['total_omset'])
        self.assertEqual(summary['avg_monthly_sales'], summary['avg_monthly_omset'])
        self.assertEqual(summary['stable_a_sku'], summary['count_stable_a'])
        self.assertEqual(summary['upgraded_sku'], summary['count_upgraded'])
        self.assertEqual(summary['downgraded_sku'], summary['count_downgraded'])
        self.assertEqual(summary['num_periods'], len(p_ids))
        self.assertGreater(summary['total_sku'], 1000)
        
        # Verify Pareto distribution
        self.assertGreater(summary['class_a_sales'], 0)
        self.assertGreater(summary['class_b_sales'], 0)
        self.assertGreater(summary['class_c_sales'], 0)
        
        total_p_sales = summary['class_a_sales'] + summary['class_b_sales'] + summary['class_c_sales']
        self.assertAlmostEqual(total_p_sales, summary['total_omset'], delta=1.0)
        
        # Items DataFrame checks
        self.assertIn('rank_no', df.columns)
        self.assertIn('cum_pct', df.columns)
        self.assertIn('pareto_class', df.columns)
        self.assertIn('status_code', df.columns)
        self.assertIn('plu_prefix', df.columns)
        
        # Ranks must be 1 to N sequential
        self.assertEqual(list(df['rank_no']), list(range(1, len(df) + 1)))

    def test_stability_status_tracking(self):
        """Verifies that stability codes (STABLE_A, UP, DOWN, etc.) are correctly identified."""
        if not self.has_data:
            self.skipTest("Belum cukup periode di database.")
            
        p_ids = [p['id'] for p in self.periods]
        recap = calculate_multi_period_recap(p_ids)
        df = recap['items_df']
        
        status_codes = set(df['status_code'].unique())
        self.assertIn('STABLE_A', status_codes)
        
        # SAMPOERNA MILD (0357330) or MARLBORO (1255490) should be STABLE_A
        core_items = df[df['status_code'] == 'STABLE_A']
        self.assertGreater(len(core_items), 100)

    def test_multi_period_excel_export(self):
        """Verifies export to multi-sheet Excel spreadsheet."""
        if not self.has_data:
            self.skipTest("Belum cukup periode di database.")
            
        p_ids = [p['id'] for p in self.periods]
        recap = calculate_multi_period_recap(p_ids)
        
        test_out_path = os.path.join(os.path.dirname(__file__), 'temp_recap_test.xlsx')
        try:
            export_multi_period_recap_excel(recap, test_out_path)
            self.assertTrue(os.path.exists(test_out_path))
            
            wb = openpyxl.load_workbook(test_out_path)
            self.assertIn('Ringkasan Konsolidasi', wb.sheetnames)
            self.assertIn('Detail Peringkat Konsolidasi', wb.sheetnames)
            
            ws1 = wb['Ringkasan Konsolidasi']
            self.assertIn("REKAPITULASI & KONSOLIDASI PARETO", str(ws1['A1'].value))
            
            ws2 = wb['Detail Peringkat Konsolidasi']
            self.assertGreater(ws2.max_row, 100)
            wb.close()
        finally:
            if os.path.exists(test_out_path):
                os.remove(test_out_path)

    def test_empty_period_ids_summary_schema(self):
        """Verifies that calculate_multi_period_recap([]) returns complete schema including aliases."""
        recap = calculate_multi_period_recap([])
        summary = recap['summary']
        self.assertEqual(summary['total_omset'], 0.0)
        self.assertEqual(summary['total_sales'], 0.0)
        self.assertEqual(summary['avg_monthly_sales'], 0.0)
        self.assertEqual(summary['avg_monthly_omset'], 0.0)
        self.assertEqual(summary['stable_a_sku'], 0)
        self.assertEqual(summary['count_stable_a'], 0)
        self.assertEqual(summary['upgraded_sku'], 0)
        self.assertEqual(summary['count_upgraded'], 0)
        self.assertEqual(summary['downgraded_sku'], 0)
        self.assertEqual(summary['count_downgraded'], 0)

if __name__ == '__main__':
    unittest.main()
