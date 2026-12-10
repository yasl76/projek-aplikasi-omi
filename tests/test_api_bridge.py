import unittest
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.api import JsApi

class TestJsApiBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import shutil
        import tempfile
        from src.database import set_db_path
        
        cls._old_db = os.environ.get('PARETO_DB_PATH')
        cls.temp_dir = tempfile.mkdtemp()
        cls.orig_db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
        cls.test_db_path = os.path.join(cls.temp_dir, 'pareto_store.db')
        if os.path.exists(cls.orig_db_path):
            shutil.copyfile(cls.orig_db_path, cls.test_db_path)
            
        set_db_path(cls.test_db_path)
        cls.api = JsApi()

    @classmethod
    def tearDownClass(cls):
        import shutil
        from src.database import set_db_path
        set_db_path(getattr(cls, '_old_db', None))
        if hasattr(cls, 'temp_dir') and os.path.exists(cls.temp_dir):
            shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_get_periods_success(self):
        res = self.api.get_periods()
        self.assertTrue(res.get("success"), f"Failed get_periods: {res}")
        self.assertIn("periods", res)
        self.assertIsInstance(res["periods"], list)
        self.assertGreater(len(res["periods"]), 0, "Periods list should not be empty")

    def test_get_period_data_valid_and_invalid(self):
        periods = self.api.get_periods()["periods"]
        valid_id = periods[0]["id"]
        
        # Valid period
        res = self.api.get_period_data(valid_id)
        self.assertTrue(res.get("success"), f"Failed get_period_data: {res}")
        self.assertIn("period", res)
        self.assertIn("kpi", res)
        self.assertIn("items", res)
        self.assertGreater(len(res["items"]), 0, "Items list should not be empty")
        
        # KPI structure
        kpi = res["kpi"]
        self.assertIn("total_sales", kpi)
        self.assertIn("total_sku", kpi)
        self.assertIn("class_a_sales", kpi)
        self.assertIn("class_b_sales", kpi)
        self.assertIn("class_c_sales", kpi)

        # Invalid period
        res_invalid = self.api.get_period_data(999999)
        self.assertFalse(res_invalid.get("success"))
        self.assertIn("error", res_invalid)

    def test_get_item_trend(self):
        periods = self.api.get_periods()["periods"]
        period_data = self.api.get_period_data(periods[0]["id"])
        sample_item = period_data["items"][0]
        plu = sample_item.get("plu", "")

        res = self.api.get_item_trend(plu, 2026)
        self.assertTrue(res.get("success"), f"Failed get_item_trend: {res}")
        self.assertIn("points", res)
        self.assertIn("recommendation", res)
        points = res["points"]
        self.assertEqual(len(points), 12, "Should return 12 months array")
        self.assertEqual(points[0]["month_name"], "Jan")
        self.assertEqual(points[11]["month_name"], "Des")

    def test_get_available_years(self):
        res = self.api.get_available_years()
        self.assertTrue(res.get("success"), f"Failed get_available_years: {res}")
        self.assertIn("years", res)
        self.assertIsInstance(res["years"], list)
        self.assertIn(2026, res["years"])

    def test_get_multi_period_recap(self):
        periods = self.api.get_periods()["periods"]
        s_id = periods[0]["id"]
        e_id = periods[-1]["id"]

        res = self.api.get_multi_period_recap(s_id, e_id)
        self.assertTrue(res.get("success"), f"Failed get_multi_period_recap: {res}")
        self.assertIn("summary", res)
        self.assertIn("periods", res)
        self.assertIn("items", res)
        self.assertGreater(len(res["items"]), 0)

        # Verify summary schema & dual-key alias contract
        summary = res["summary"]
        self.assertIn("total_sales", summary)
        self.assertIn("total_omset", summary)
        self.assertEqual(summary["total_sales"], summary["total_omset"])
        self.assertGreater(summary["total_sales"], 0)

        self.assertIn("avg_monthly_sales", summary)
        self.assertIn("avg_monthly_omset", summary)
        self.assertEqual(summary["avg_monthly_sales"], summary["avg_monthly_omset"])
        self.assertGreater(summary["avg_monthly_sales"], 0)

        self.assertIn("stable_a_sku", summary)
        self.assertIn("count_stable_a", summary)
        self.assertEqual(summary["stable_a_sku"], summary["count_stable_a"])

        self.assertIn("upgraded_sku", summary)
        self.assertIn("count_upgraded", summary)
        self.assertEqual(summary["upgraded_sku"], summary["count_upgraded"])

        self.assertIn("downgraded_sku", summary)
        self.assertIn("count_downgraded", summary)
        self.assertEqual(summary["downgraded_sku"], summary["count_downgraded"])

        # Verify recap item schema
        first_item = res["items"][0]
        self.assertIn("plu", first_item)
        self.assertIn("name", first_item)
        self.assertIn("total_sales", first_item)
        self.assertIn("pareto_class", first_item)
        self.assertIn("status_code", first_item)
        self.assertIn("status_label", first_item)
        self.assertIn(first_item["status_code"], ('STABLE_A', 'STABLE_B', 'STABLE_C', 'UP', 'DOWN', 'FLUCTUATING', 'STABLE'))
        self.assertGreater(summary["stable_a_sku"], 0)
        self.assertGreater(summary["total_sku"], 0)
        self.assertEqual(summary["num_periods"], len(res["periods"]))

        # Verify single-period recap works correctly
        res_single = self.api.get_multi_period_recap(s_id, s_id)
        self.assertTrue(res_single.get("success"), f"Single period recap failed: {res_single}")
        self.assertEqual(res_single["summary"]["num_periods"], 1)
        self.assertGreater(res_single["summary"]["total_sales"], 0)
        self.assertEqual(res_single["summary"]["avg_monthly_sales"], res_single["summary"]["total_sales"])
        self.assertGreater(res_single["summary"]["stable_a_sku"], 0)

    def test_empty_period_ids_recap(self):
        res = self.api.get_multi_period_recap(99998, 99999)
        self.assertFalse(res.get("success"))
        self.assertIn("error", res)

    def test_upload_excel_dialog_window_not_ready(self):
        api = JsApi(window=None)
        res = api.upload_excel_dialog()
        self.assertFalse(res.get("success"))
        self.assertEqual(res.get("error"), "Jendela aplikasi belum siap.")

    def test_upload_excel_dialog_cancelled(self):
        from unittest.mock import MagicMock
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = []
        api = JsApi(window=mock_window)
        res = api.upload_excel_dialog()
        self.assertFalse(res.get("success"))
        self.assertTrue(res.get("cancelled"))

    def test_upload_excel_dialog_file_not_found(self):
        from unittest.mock import MagicMock
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = ["C:\\non_existent_path_xyz123.xlsx"]
        api = JsApi(window=mock_window)
        res = api.upload_excel_dialog()
        self.assertFalse(res.get("success"))
        self.assertEqual(res.get("error"), "File tidak ditemukan.")

    def test_upload_excel_dialog_success_and_filter_validation(self):
        from unittest.mock import MagicMock
        import webview.util

        sample_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        self.assertTrue(os.path.exists(sample_path), f"Sample file not found at {sample_path}")

        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [sample_path]
        api = JsApi(window=mock_window)
        res = api.upload_excel_dialog()

        self.assertTrue(res.get("success"), f"Upload failed: {res}")
        self.assertIn("period_id", res)
        self.assertEqual(res.get("period_label"), "Agustus 2026")
        self.assertGreater(res.get("total_items"), 0)
        self.assertGreater(res.get("total_sales"), 0)

        # Verify create_file_dialog parameters and filter format
        mock_window.create_file_dialog.assert_called_once()
        args, kwargs = mock_window.create_file_dialog.call_args
        file_types = kwargs.get('file_types')
        self.assertEqual(file_types, ('Excel Files (*.xlsx;*.xls)', 'All Files (*.*)'))
        self.assertFalse(kwargs.get('allow_multiple'))

        # Verify that pywebview regex parses both filters without ValueError
        for ft in file_types:
            parsed = webview.util.parse_file_type(ft)
            self.assertIsInstance(parsed, tuple)

    def test_upload_excel_dialog_permission_locked(self):
        from unittest.mock import MagicMock, patch
        sample_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [sample_path]
        api = JsApi(window=mock_window)

        with patch('src.api.parse_excel_file', side_effect=PermissionError("File sedang dibuka")):
            res = api.upload_excel_dialog()
            self.assertFalse(res.get("success"))
            self.assertTrue(res.get("is_locked"))

    def test_export_dialogs_file_types_valid(self):
        from unittest.mock import MagicMock
        import webview.util

        periods = self.api.get_periods()["periods"]
        valid_id = periods[0]["id"]
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = None
        self.api.set_window(mock_window)

        # 1. export_pareto_excel
        res_pareto = self.api.export_pareto_excel(valid_id)
        self.assertTrue(res_pareto.get("cancelled"))
        kwargs_pareto = mock_window.create_file_dialog.call_args.kwargs
        ft_pareto = kwargs_pareto.get("file_types")
        self.assertEqual(ft_pareto, ('Excel Files (*.xlsx)', 'All Files (*.*)'))
        for ft in ft_pareto:
            self.assertIsInstance(webview.util.parse_file_type(ft), tuple)

        # 2. export_recap_excel
        mock_window.reset_mock()
        res_recap = self.api.export_recap_excel(valid_id, valid_id)
        self.assertTrue(res_recap.get("cancelled"))
        kwargs_recap = mock_window.create_file_dialog.call_args.kwargs
        ft_recap = kwargs_recap.get("file_types")
        self.assertEqual(ft_recap, ('Excel Files (*.xlsx)', 'All Files (*.*)'))
        for ft in ft_recap:
            self.assertIsInstance(webview.util.parse_file_type(ft), tuple)

        # 3. export_pb_excel
        mock_window.reset_mock()
        res_pb = self.api.export_pb_excel(valid_id)
        self.assertTrue(res_pb.get("cancelled"))
        kwargs_pb = mock_window.create_file_dialog.call_args.kwargs
        ft_pb = kwargs_pb.get("file_types")
        self.assertEqual(ft_pb, ('Excel Files (*.xlsx)', 'All Files (*.*)'))
        for ft in ft_pb:
            self.assertIsInstance(webview.util.parse_file_type(ft), tuple)

    def test_upload_excel_dialog_string_return_path(self):
        from unittest.mock import MagicMock
        sample_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'Laporan Pareto Aug.xls'))
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = sample_path
        api = JsApi(window=mock_window)
        res = api.upload_excel_dialog()
        self.assertTrue(res.get("success"), f"Upload with string return failed: {res}")
        self.assertEqual(res.get("period_label"), "Agustus 2026")

    def test_upload_semicolon_csv(self):
        import tempfile
        from unittest.mock import MagicMock
        with tempfile.NamedTemporaryFile(suffix='.csv', mode='w', delete=False, encoding='utf-8') as tmp:
            tmp.write("Kode;Nama Barang;Qty Terjual;Harga Jual;Total Omset;Sisa Stok;PKM\n")
            tmp.write("1001;Kopi Susu ABC;25;4000;100000;10;30\n")
            tmp.write("1002;Teh Kotak 200ml;50;3500;175000;15;60\n")
            tmp_path = tmp.name

        uploaded_pid = None
        try:
            mock_window = MagicMock()
            mock_window.create_file_dialog.return_value = [tmp_path]
            api = JsApi(window=mock_window)
            res = api.upload_excel_dialog()
            self.assertTrue(res.get("success"), f"Upload semicolon CSV failed: {res}")
            uploaded_pid = res.get("period_id")
            self.assertEqual(res.get("total_items"), 2)
            self.assertEqual(res.get("total_sales"), 275000.0)
        finally:
            if uploaded_pid:
                from src.database import delete_period
                delete_period(uploaded_pid)
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_upload_html_table_xls(self):
        import tempfile
        from unittest.mock import MagicMock
        html_content = (
            "<html><body><table>"
            "<tr><td>Barcode</td><td>Nama Barang</td><td>Qty Terjual</td><td>Harga</td><td>Total Omset</td></tr>"
            "<tr><td>8991</td><td>Indomie Goreng</td><td>100</td><td>3100</td><td>310000</td></tr>"
            "</table></body></html>"
        )
        with tempfile.NamedTemporaryFile(suffix='.xls', mode='w', delete=False, encoding='utf-8') as tmp:
            tmp.write(html_content)
            tmp_path = tmp.name

        uploaded_pid = None
        try:
            mock_window = MagicMock()
            mock_window.create_file_dialog.return_value = [tmp_path]
            api = JsApi(window=mock_window)
            res = api.upload_excel_dialog()
            self.assertTrue(res.get("success"), f"Upload HTML table xls failed: {res}")
            uploaded_pid = res.get("period_id")
            self.assertEqual(res.get("total_items"), 1)
            self.assertEqual(res.get("total_sales"), 310000.0)
        finally:
            if uploaded_pid:
                from src.database import delete_period
                delete_period(uploaded_pid)
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_upload_nan_handling_resilience(self):
        import tempfile
        import pandas as pd
        from unittest.mock import MagicMock
        import numpy as np

        df = pd.DataFrame({
            'no': [np.nan, 2.0],
            'plu': [np.nan, '2002'],
            'name': ['Barang A', 'Barang B'],
            'qty_sold': [10.0, np.nan],
            'unit_price': [5000.0, 10000.0],
            'sales_amount': [50000.0, 100000.0],
            'qty_stock': [np.nan, 5.0],
            'pkm': [np.nan, np.nan]
        })
        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tmp:
            tmp_path = tmp.name
        df.to_excel(tmp_path, index=False)

        uploaded_pid = None
        try:
            mock_window = MagicMock()
            mock_window.create_file_dialog.return_value = [tmp_path]
            api = JsApi(window=mock_window)
            res = api.upload_excel_dialog()
            self.assertTrue(res.get("success"), f"Upload with NaN fields failed: {res}")
            uploaded_pid = res.get("period_id")
            self.assertEqual(res.get("total_items"), 2)
        finally:
            if uploaded_pid:
                from src.database import delete_period
                delete_period(uploaded_pid)
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    def test_export_pareto_excel_success_and_store_name_header(self):
        """
        BUG-01 & BUG-03 Verification:
        Verifies api.export_pareto_excel invokes export_pareto_to_excel with store_name
        without TypeError, generates valid Excel file with store_name in cell A2,
        and releases file handle cleanly so file can be immediately read and deleted.
        """
        import tempfile
        import openpyxl
        from unittest.mock import MagicMock

        periods = self.api.get_periods()["periods"]
        self.assertGreater(len(periods), 0, "Periods list must not be empty")
        valid_id = periods[0]["id"]
        expected_store = periods[0].get("store_name", "TITAN EKSEKUTIF MART")
        expected_period_label = periods[0].get("period_label", "")

        with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as tf:
            target_path = tf.name

        try:
            mock_window = MagicMock()
            mock_window.create_file_dialog.return_value = target_path
            self.api.set_window(mock_window)

            res = self.api.export_pareto_excel(valid_id)
            self.assertTrue(res.get("success"), f"export_pareto_excel failed: {res}")
            self.assertEqual(res.get("path"), target_path)
            self.assertTrue(os.path.exists(target_path))
            self.assertGreater(os.path.getsize(target_path), 1000)

            # Validate spreadsheet content
            wb = openpyxl.load_workbook(target_path)
            try:
                self.assertIn("Analisa Pareto", wb.sheetnames)
                ws = wb["Analisa Pareto"]
                
                # Check Header A1 & A2
                self.assertIn("LAPORAN ANALISA PARETO PENJUALAN", str(ws["A1"].value))
                if expected_period_label:
                    self.assertIn(expected_period_label, str(ws["A1"].value))
                self.assertIn(expected_store, str(ws["A2"].value))
                
                # Check data rows and headers
                self.assertGreater(ws.max_row, 4)
                self.assertEqual(ws.cell(row=4, column=1).value, "Peringkat (#)")
                self.assertEqual(ws.cell(row=4, column=2).value, "Kode PLU")
                self.assertEqual(ws.cell(row=4, column=3).value, "Nama Barang")
                self.assertEqual(ws.cell(row=4, column=4).value, "Kelas Pareto")
            finally:
                wb.close()

            # Verify file lock release (BUG-03)
            os.remove(target_path)
            self.assertFalse(os.path.exists(target_path))
        finally:
            if os.path.exists(target_path):
                try:
                    os.remove(target_path)
                except Exception:
                    pass

if __name__ == '__main__':
    unittest.main()

