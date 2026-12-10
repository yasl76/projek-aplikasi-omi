import os
import sys
import tempfile
import shutil
import unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.parser import parse_excel_file
from src.pareto_engine import calculate_pareto, get_restock_recommendations, export_restock_to_excel
from src.database import init_db, save_period_data, get_all_periods, get_period_items, get_item_history, set_db_path

def test_all():
    old_db = os.environ.get('PARETO_DB_PATH')
    temp_dir = tempfile.mkdtemp(prefix="test_core_isolated_")
    orig_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'pareto_store.db')
    test_db = os.path.join(temp_dir, 'pareto_store.db')
    if os.path.exists(orig_db):
        shutil.copyfile(orig_db, test_db)
    set_db_path(test_db)
    init_db()

    try:
        print("=== 1. Testing Parser ===")
        file_path = "Laporan Pareto Aug.xls"
        res = parse_excel_file(file_path)
        assert res['store_name'] == "TITAN EKSEKUTIF MART"
        assert res['period_label'] == "Agustus 2026"
        assert len(res['df']) == 1105
        assert abs(res['total_sales'] - 116333150.0) < 1.0
        print(f"Store: {res['store_name']}")
        print(f"Periode: {res['period_label']}")
        print(f"Items: {len(res['df'])}")
        print(f"Total Sales: Rp {res['total_sales']:,.0f}")

        print("\n=== 2. Testing Pareto Calculation ===")
        df_pareto = calculate_pareto(res['df'])
        count_a = len(df_pareto[df_pareto['pareto_class'] == 'A'])
        count_b = len(df_pareto[df_pareto['pareto_class'] == 'B'])
        count_c = len(df_pareto[df_pareto['pareto_class'] == 'C'])
        assert count_a == 423
        assert count_b == 350
        assert count_c == 332
        print(f"Class A: {count_a} items")
        print(f"Class B: {count_b} items")
        print(f"Class C: {count_c} items")

        print("\n=== 3. Testing Database Save & Retrieve ===")
        period_id = save_period_data(res, df_pareto)
        periods = get_all_periods()
        assert len(periods) >= 1
        print(f"Saved Period ID: {period_id}, Periods in DB: {[p['period_label'] for p in periods]}")

        hist_milk = get_item_history("TITAN GREENFIELD FRESH MILK")
        assert not hist_milk.empty
        print(f"History for GREENFIELD MILK: {len(hist_milk)} records found, Class={hist_milk.iloc[0]['pareto_class']}, Stock={hist_milk.iloc[0]['qty_stock']}")

        print("\n=== 4. Testing Restock Algorithm (Stock < 10) ===")
        restock = get_restock_recommendations(df_pareto, threshold=10.0)
        assert len(restock) == 819
        crit_a = len(restock[restock['pareto_class'] == 'A'])
        assert crit_a == 277
        print(f"Total restock items (< 10): {len(restock)}")
        print(f"Critical Class A items: {crit_a}")

        print("\n=== 5. Testing Excel Export ===")
        test_export_path = "test_export_restock.xlsx"
        export_restock_to_excel(restock, test_export_path, res['period_label'])
        assert os.path.exists(test_export_path)
        file_size = os.path.getsize(test_export_path)
        assert file_size > 5000
        print(f"Export created successfully! File size: {file_size} bytes")
        os.remove(test_export_path)

        print("\n=== 6. Testing Pareto Boundary and Edge Cases ===")
        import pandas as pd
        # 6a. Single dominant item (100% revenue -> Class A)
        df_single = pd.DataFrame([{'name': 'Dominant SKU', 'sales_amount': 500000, 'qty_sold': 10, 'qty_stock': 5, 'unit_price': 50000}])
        p_single = calculate_pareto(df_single)
        assert p_single.iloc[0]['pareto_class'] == 'A'
        assert p_single.iloc[0]['cum_pct'] == 100.0

        # 6b. Boundary crossing item (79.9% -> 80.1% -> Class A)
        # Total sales = 100,000. Item 1 = 79,900 (79.9%), Item 2 = 200 (crosses 80% at 80.1%), tail items = 100 each
        boundary_items = [
            {'name': 'Item 1', 'sales_amount': 79900, 'qty_sold': 100, 'qty_stock': 10, 'unit_price': 799},
            {'name': 'Item 2 (Crosses 80%)', 'sales_amount': 200, 'qty_sold': 2, 'qty_stock': 5, 'unit_price': 100}
        ] + [{'name': f'Tail Item {i}', 'sales_amount': 100, 'qty_sold': 1, 'qty_stock': 2, 'unit_price': 100} for i in range(3, 202)]
        df_boundary = pd.DataFrame(boundary_items)
        p_boundary = calculate_pareto(df_boundary)
        assert p_boundary.loc[p_boundary['name'] == 'Item 1', 'pareto_class'].values[0] == 'A'
        assert p_boundary.loc[p_boundary['name'] == 'Item 2 (Crosses 80%)', 'pareto_class'].values[0] == 'A'
        assert p_boundary.loc[p_boundary['name'] == 'Tail Item 3', 'pareto_class'].values[0] == 'B'

        # 6c. Zero-revenue items -> Class C
        df_zeros = pd.DataFrame([
            {'name': 'Active Item', 'sales_amount': 100000, 'qty_sold': 5, 'qty_stock': 10, 'unit_price': 20000},
            {'name': 'Zero Sales Item', 'sales_amount': 0, 'qty_sold': 0, 'qty_stock': 5, 'unit_price': 10000},
        ])
        p_zeros = calculate_pareto(df_zeros)
        assert p_zeros.loc[p_zeros['name'] == 'Active Item', 'pareto_class'].values[0] == 'A'
        assert p_zeros.loc[p_zeros['name'] == 'Zero Sales Item', 'pareto_class'].values[0] == 'C'

        # 6d. Empty DataFrame schema safety
        p_empty = calculate_pareto(pd.DataFrame())
        assert 'pareto_class' in p_empty.columns
        print("Pareto Boundary and Edge Cases verified successfully!")

        print("\nALL 6 TESTS PASSED SUCCESSFULLY! 100% ACCURACY.")
    finally:
        set_db_path(old_db)
        shutil.rmtree(temp_dir, ignore_errors=True)

class TestCore(unittest.TestCase):
    def test_core_pipeline(self):
        test_all()

if __name__ == "__main__":
    unittest.main()

