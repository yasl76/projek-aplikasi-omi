import unittest
import os
import sys
import tempfile
import sqlite3
import pandas as pd

# Add project root to sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.category_engine import (
    STANDARD_CATEGORIES,
    CATEGORY_MAP,
    classify_product,
    classify_product_code,
    classify_dataframe,
    check_unclassified_items,
    get_standard_categories,
    get_category_label,
    get_category_icon
)
from src.database import (
    init_db,
    set_db_path,
    get_db_path,
    save_period_data,
    get_period_items,
    save_pb_session,
    get_pb_session_items,
    get_custom_product_categories,
    get_custom_product_categories_map,
    save_custom_product_category,
    save_custom_product_categories_batch,
    get_product_category,
    get_distinct_product_categories,
    search_trend_products
)
from src.api import JsApi
from src.pb_engine import calculate_pb_recommendations

class TestRetailTaxonomy(unittest.TestCase):
    def setUp(self):
        self._old_db = os.environ.get('PARETO_DB_PATH')
        # Create an isolated temporary SQLite database for every test
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_db_path = os.path.join(self.temp_dir.name, 'test_taxonomy.db')
        set_db_path(self.temp_db_path)
        init_db()

    def tearDown(self):
        set_db_path(getattr(self, '_old_db', None))
        try:
            self.temp_dir.cleanup()
        except Exception:
            pass

    def test_standard_categories_structure(self):
        """Verify the 8 standard FMCG departments are properly defined."""
        cats = get_standard_categories()
        self.assertEqual(len(cats), 8)
        codes = [c['code'] for c in cats]
        expected_codes = [
            'GROSIR_74', 'ROKOK', 'MINUMAN', 'SEMBAKO',
            'SNACK', 'PERSONAL_CARE', 'HOME_CARE', 'GENERAL'
        ]
        self.assertEqual(codes, expected_codes)
        for cat in cats:
            self.assertIn('label', cat)
            self.assertIn('icon', cat)
            self.assertIn('description', cat)

    def test_absolute_plu_74_and_titan_rule(self):
        """Rule 1: Exact 7-digit PLU 74xxxxx, TITAN/TTN name prefix, or divisi 550 must be GROSIR_74; 074xxxx & 5-digit 74xxx must NOT."""
        # 7-digit 74xxxxx prefix with tobacco-like name
        res1 = classify_product('7400001', 'ROKOK SAMPOERNA SURYA')
        self.assertEqual(res1['category_code'], 'GROSIR_74')
        self.assertEqual(res1['rule_source'], 'ABSOLUTE_PLU_74')

        # TITAN name prefix
        res2 = classify_product('10001', 'TITAN BERAS MERAH ORGANIK')
        self.assertEqual(res2['category_code'], 'GROSIR_74')
        self.assertEqual(res2['rule_source'], 'ABSOLUTE_PLU_74')

        # 7-digit 74xxxxx with fresh items
        res3 = classify_product('7400999', 'SARI ROTI TAWAR SPESIAL')
        self.assertEqual(res3['category_code'], 'GROSIR_74')

        # Divisi 550 - FREE PLU
        res4 = classify_product('1234567', 'ITEM GRATIS', divisi_code='550')
        self.assertEqual(res4['category_code'], 'GROSIR_74')

        # Anti false-positive: 074xxxx & 5-digit 74xxx are NOT GROSIR_74
        self.assertEqual(classify_product('0747870', 'DK KACANG SUKRO 95 G')['category_code'], 'SNACK')
        self.assertEqual(classify_product('0749940', 'PUCELLE COL.S/LOV150')['category_code'], 'PERSONAL_CARE')
        self.assertEqual(classify_product('74001', 'ROKOK SAMPOERNA SURYA')['category_code'], 'ROKOK')

    def test_fmcg_dictionary_accuracy_8_departments(self):
        """Test accuracy of the retail FMCG dictionary across typical minimarket items."""
        test_cases = [
            # ROKOK
            ('1001', 'SAMPOERNA A MILD 16', 'ROKOK'),
            ('1002', 'GUDANG GARAM SURYA 16', 'ROKOK'),
            ('1003', 'MARLBORO FILTER BLACK', 'ROKOK'),
            ('1004', 'DJI SAM SOE MAGNUM 12', 'ROKOK'),
            ('1005', 'KOREK GAS CRICKET HITAM', 'ROKOK'),
            # MINUMAN
            ('2001', 'AQUA AIR MINERAL 600ML', 'MINUMAN'),
            ('2002', 'LE MINERALE 1500ML', 'MINUMAN'),
            ('2003', 'TEH PUCUK HARUM 350ML', 'MINUMAN'),
            ('2004', 'KOPI GOOD DAY MOCHACINO', 'MINUMAN'),
            ('2005', 'ULTRA MILK COKELAT 250ML', 'MINUMAN'),
            ('2006', 'BEAR BRAND STERIL 189ML', 'MINUMAN'),
            # SEMBAKO
            ('3001', 'BIMOLI MINYAK GORENG 2L', 'SEMBAKO'),
            ('3002', 'INDOMIE GORENG SPESIAL 85G', 'SEMBAKO'),
            ('3003', 'SEGITIGA BIRU TEPUNG TERIGU 1KG', 'SEMBAKO'),
            ('3004', 'GULAKU GULA PASIR PUTIH 1KG', 'SEMBAKO'),
            ('3005', 'KECAP BANGO MANIS 550ML', 'SEMBAKO'),
            ('3006', 'SASA SANTAN BUBUK 50G', 'SEMBAKO'),
            # SNACK
            ('4001', 'CHITATO RASA SAPI PANGGANG 68G', 'SNACK'),
            ('4002', 'OREO BISKUIT VANILA 133G', 'SNACK'),
            ('4003', 'TANGO WAFER COKELAT 130G', 'SNACK'),
            ('4004', 'KACANG GARUDA ROASTED 100G', 'SNACK'),
            ('4005', 'SILVERQUEEN CHUNKY BAR 95G', 'SNACK'),
            ('4006', 'KANZLER SOSIS SINGLES SAPI', 'SNACK'),
            # PERSONAL_CARE
            ('5001', 'BIORE SABUN MANDI POUCH 450ML', 'PERSONAL_CARE'),
            ('5002', 'PANTENE SHAMPOO ANTI DANDRUFF', 'PERSONAL_CARE'),
            ('5003', 'PEPSODENT PASTA GIGI 190G', 'PERSONAL_CARE'),
            ('5004', 'REXONA DEODORANT ROLL ON 50ML', 'PERSONAL_CARE'),
            ('5005', 'MAMY POKO PANTS STANDAR L', 'PERSONAL_CARE'),
            ('5006', 'TOLAK ANGIN SIDO MUNCUL CAIR', 'PERSONAL_CARE'),
            ('5007', 'MINYAK KAYU PUTIH CAP LANG 60ML', 'PERSONAL_CARE'),
            # HOME_CARE
            ('6001', 'RINSO ANTI NODA DETERJEN 770G', 'HOME_CARE'),
            ('6002', 'SUNLIGHT PENCUCI PIRING 700ML', 'HOME_CARE'),
            ('6003', 'SO KLIN LANTAI FLORAL 780ML', 'HOME_CARE'),
            ('6004', 'MOLTO PEWANGI PAKAIAN BLUE', 'HOME_CARE'),
            ('6005', 'BAYGON OBAT NYAMUK SPRAY 600ML', 'HOME_CARE'),
            ('6006', 'PASEO FACIAL TISSUE 250S', 'HOME_CARE'),
            # GENERAL
            ('7001', 'BATERAI ALKALINE ABC AA 2S', 'GENERAL'),
            ('7002', 'PULPEN FASTER BLACK 0.5', 'GENERAL'),
            ('7003', 'LAKBAN HITAM DAIMARU 2 INCH', 'GENERAL'),
            ('7004', 'V-ELC PULSA 50RB', 'GENERAL'),
        ]

        for plu, name, expected_cat in test_cases:
            res = classify_product(plu, name)
            self.assertEqual(
                res['category_code'], expected_cat,
                f"Failed for PLU={plu}, Name='{name}'. Expected {expected_cat}, got {res['category_code']}"
            )
            self.assertFalse(res['is_unclassified'])

    def test_custom_product_categories_crud(self):
        """Verify custom mapping getter, setter, and batch save in SQLite."""
        # 1. Initially empty
        cats = get_custom_product_categories()
        self.assertEqual(len(cats), 0)

        # 2. Save single mapping
        save_custom_product_category('99991', 'ROKOK', name='CUSTOM CIGAR', barcode='8991234')
        cat_map = get_custom_product_categories_map()
        self.assertIn('99991', cat_map)
        self.assertEqual(cat_map['99991']['category_code'], 'ROKOK')

        # 3. Batch save
        batch_data = [
            {'plu': '99992', 'name': 'ANEKA MINUMAN HERBAL', 'category_code': 'MINUMAN'},
            {'plu': '99993', 'name': 'SOUVENIR TOKO OMI', 'category_code': 'GENERAL'}
        ]
        saved_count = save_custom_product_categories_batch(batch_data)
        self.assertEqual(saved_count, 2)

        # Verify all are persisted
        cats_all = get_custom_product_categories()
        self.assertEqual(len(cats_all), 3)

        # 4. Verify custom mapping overrides default classification
        # An item with a non-descriptive name that falls to GENERAL
        res_default = classify_product('99999', 'BARANG MISTERI X')
        self.assertEqual(res_default['category_code'], 'GENERAL')
        self.assertTrue(res_default['is_unclassified'])

        # Now map it to SEMBAKO
        save_custom_product_category('99999', 'SEMBAKO', name='BARANG MISTERI X')
        updated_map = get_custom_product_categories_map()
        res_custom = classify_product('99999', 'BARANG MISTERI X', updated_map)
        self.assertEqual(res_custom['category_code'], 'SEMBAKO')
        self.assertFalse(res_custom['is_unclassified'])
        self.assertEqual(res_custom['rule_source'], 'CUSTOM_USER_MAP')

    def test_unclassified_items_filtering(self):
        """Items that match no specific dictionary regex fall to GENERAL and flag is_unclassified."""
        raw_items = [
            {'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML'},
            {'plu': '8881', 'name': 'XYZ_UNKNOWN_BARANG_999'},
            {'plu': '8882', 'name': 'ABC_MYSTERIOUS_SKU_123'},
            {'plu': '7400001', 'name': 'SARI ROTI'}
        ]
        unclass = check_unclassified_items(raw_items)
        self.assertEqual(len(unclass), 2)
        plus = [it['plu'] for it in unclass]
        self.assertIn('8881', plus)
        self.assertIn('8882', plus)
        self.assertNotIn('1001', plus)
        self.assertNotIn('7400001', plus)

    def test_database_period_and_pb_integration(self):
        """Ensure period and PB sessions save category_code and category_label."""
        period_info = {
            'period_label': 'Oktober 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-10-2026',
            'period_end': '31-10-2026',
            'year': 2026,
            'month_no': 10
        }
        df_items = pd.DataFrame([
            {'no': 1, 'plu': '1001', 'name': 'AQUA AIR MINERAL 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 20, 'pkm': 50, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
            {'no': 2, 'plu': '2001', 'name': 'SAMPOERNA MILD 16', 'qty_sold': 50, 'unit_price': 32000, 'sales_amount': 1600000, 'qty_stock': 10, 'pkm': 30, 'pareto_class': 'A', 'cum_pct': 85.0, 'rank_no': 2},
            {'no': 3, 'plu': '7400001', 'name': 'SARI ROTI TAWAR', 'qty_sold': 20, 'unit_price': 15000, 'sales_amount': 300000, 'qty_stock': 5, 'pkm': 15, 'pareto_class': 'B', 'cum_pct': 95.0, 'rank_no': 3},
        ])

        pid = save_period_data(period_info, df_items)
        self.assertIsNotNone(pid)

        # Retrieve period items
        retrieved_df = get_period_items(pid)
        self.assertEqual(len(retrieved_df), 3)
        self.assertIn('category_code', retrieved_df.columns)
        self.assertIn('category_label', retrieved_df.columns)
        self.assertIn('category_icon', retrieved_df.columns)

        aqua_row = retrieved_df[retrieved_df['plu'] == '1001'].iloc[0]
        self.assertEqual(aqua_row['category_code'], 'MINUMAN')

        rokok_row = retrieved_df[retrieved_df['plu'] == '2001'].iloc[0]
        self.assertEqual(rokok_row['category_code'], 'ROKOK')

        roti_row = retrieved_df[retrieved_df['plu'] == '7400001'].iloc[0]
        self.assertEqual(roti_row['category_code'], 'GROSIR_74')

        # Test get_distinct_product_categories
        cat_stats = get_distinct_product_categories(pid)
        self.assertEqual(len(cat_stats), 8)
        minuman_stat = next(c for c in cat_stats if c['code'] == 'MINUMAN')
        self.assertEqual(minuman_stat['sku_count'], 1)
        self.assertEqual(minuman_stat['sales_amount'], 350000.0)

        # Test search_trend_products with department category
        search_res = search_trend_products(query='Aqua', category='MINUMAN', period_id=pid)
        self.assertEqual(len(search_res), 1)
        self.assertEqual(search_res[0]['plu'], '1001')
        self.assertEqual(search_res[0]['category_code'], 'MINUMAN')

    def test_api_bridge_category_endpoints(self):
        """Test the JsApi bridge endpoints for categories."""
        api = JsApi()

        # 1. get_standard_categories
        std_res = api.get_standard_categories()
        self.assertTrue(std_res['success'])
        self.assertEqual(len(std_res['categories']), 8)

        # 2. check_unclassified_items
        check_res = api.check_unclassified_items([
            {'plu': '111', 'name': 'AQUA 600ML'},
            {'plu': '222', 'name': 'BARANG_TIDAK_DIKENAL'}
        ])
        self.assertTrue(check_res['success'])
        self.assertTrue(check_res['has_unclassified'])
        self.assertEqual(len(check_res['unclassified_items']), 1)
        self.assertEqual(check_res['unclassified_items'][0]['plu'], '222')

        # 3. save_custom_categories & get_custom_categories
        save_res = api.save_custom_categories([
            {'plu': '222', 'name': 'BARANG_TIDAK_DIKENAL', 'category_code': 'SEMBAKO', 'category_label': 'Makanan Pokok & Dapur'}
        ])
        self.assertTrue(save_res['success'])
        self.assertEqual(save_res['saved_count'], 1)

        custom_res = api.get_custom_categories()
        self.assertTrue(custom_res['success'])
        self.assertEqual(len(custom_res['custom_categories']), 1)
        self.assertEqual(custom_res['custom_categories'][0]['plu'], '222')

    def test_save_custom_product_category_signatures(self):
        """Test that save_custom_product_category supports both positional signatures."""
        # Signature A: (plu, name, category_code, category_label) - Per PRD requirement 3
        save_custom_product_category('5551', 'CUSTOM BISKUIT OMI', 'SNACK', 'Makanan Ringan & Biskuit')
        cat_map = get_custom_product_categories_map()
        self.assertIn('5551', cat_map)
        self.assertEqual(cat_map['5551']['category_code'], 'SNACK')
        self.assertEqual(cat_map['5551']['name'], 'CUSTOM BISKUIT OMI')

        # Signature B: (plu, category_code, category_label, name)
        save_custom_product_category('5552', 'ROKOK', 'Rokok & Tembakau', name='KRETEK LOKAL')
        cat_map = get_custom_product_categories_map()
        self.assertIn('5552', cat_map)
        self.assertEqual(cat_map['5552']['category_code'], 'ROKOK')
        self.assertEqual(cat_map['5552']['name'], 'KRETEK LOKAL')

    def test_get_product_category_database_lookup(self):
        """Verify get_product_category(plu) without name looks up existing name and category in database."""
        period_info = {
            'period_label': 'November 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-11-2026',
            'period_end': '30-11-2026',
            'year': 2026,
            'month_no': 11
        }
        df_items = pd.DataFrame([
            {'no': 1, 'plu': '77701', 'name': 'LE MINERALE 600ML', 'qty_sold': 80, 'unit_price': 3000, 'sales_amount': 240000, 'qty_stock': 15, 'pkm': 40, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
        ])
        save_period_data(period_info, df_items)

        # Call get_product_category with ONLY plu (name=None)
        res = get_product_category('77701')
        self.assertEqual(res['category_code'], 'MINUMAN')
        self.assertFalse(res['is_unclassified'])

    def test_init_db_auto_backfill_existing_database(self):
        """Verify init_db automatically backfills items that were previously unclassified or default GENERAL."""
        conn = sqlite3.connect(self.temp_db_path)
        cur = conn.cursor()
        # Insert a period and item with default GENERAL
        cur.execute("INSERT INTO periods (period_label, year, month_no) VALUES ('Desember 2026', 2026, 12)")
        pid = cur.lastrowid
        cur.execute(
            "INSERT INTO items (period_id, plu, name, qty_sold, unit_price, sales_amount, category_code, category_label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (pid, '9910', 'INDOMIE AYAM BAWANG', 50, 3100, 155000, 'GENERAL', 'Perlengkapan Lainnya / ATK')
        )
        conn.commit()
        conn.close()

        # Run init_db to trigger auto-backfill
        init_db()

        conn = sqlite3.connect(self.temp_db_path)
        cur = conn.cursor()
        cur.execute("SELECT category_code, category_label FROM items WHERE plu = '9910'")
        row = cur.fetchone()
        conn.close()

        self.assertEqual(row[0], 'SEMBAKO')
        self.assertEqual(row[1], 'Makanan Pokok & Dapur')

    def test_pb_category_tab_personal_care_no_home_care_leakage(self):
        """Verify selecting PERSONAL_CARE in PB does not leak HOME_CARE items."""
        df_sample = pd.DataFrame([
            {'plu': '301', 'name': 'PEPSODENT PASTA GIGI', 'qty_stock': 2, 'pkm': 10, 'qty_sold': 15, 'unit_price': 12000, 'sales_amount': 180000, 'pareto_class': 'A', 'category_code': 'PERSONAL_CARE'},
            {'plu': '302', 'name': 'RINSO ANTI NODA DETERJEN', 'qty_stock': 2, 'pkm': 10, 'qty_sold': 15, 'unit_price': 20000, 'sales_amount': 300000, 'pareto_class': 'A', 'category_code': 'HOME_CARE'},
        ])
        pb_df, metrics = calculate_pb_recommendations(df_sample, category_tab='PERSONAL_CARE')
        self.assertFalse(pb_df.empty)
        # All items in pb_df must be PERSONAL_CARE, none should be HOME_CARE
        for _, row in pb_df.iterrows():
            self.assertEqual(row['category_code'], 'PERSONAL_CARE')
            self.assertNotEqual(row['category_code'], 'HOME_CARE')

    def test_search_trend_products_alias_normalization(self):
        """Verify search_trend_products normalizes aliases like BEVERAGES and TOBACCO."""
        period_info = {
            'period_label': 'September 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-09-2026',
            'period_end': '30-09-2026',
            'year': 2026,
            'month_no': 9
        }
        df_items = pd.DataFrame([
            {'no': 1, 'plu': '4401', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 20, 'pkm': 50, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
            {'no': 2, 'plu': '4402', 'name': 'SAMPOERNA MILD', 'qty_sold': 50, 'unit_price': 32000, 'sales_amount': 1600000, 'qty_stock': 10, 'pkm': 30, 'pareto_class': 'A', 'cum_pct': 85.0, 'rank_no': 2},
        ])
        pid = save_period_data(period_info, df_items)

        res_bev = search_trend_products(category='BEVERAGES', period_id=pid)
        self.assertEqual(len(res_bev), 1)
        self.assertEqual(res_bev[0]['plu'], '4401')

        res_tob = search_trend_products(category='TOBACCO', period_id=pid)
        self.assertEqual(len(res_tob), 1)
        self.assertEqual(res_tob[0]['plu'], '4402')

    def test_export_pareto_excel_with_category_filter(self):
        """Verify export_pareto_excel filters rows by category_filter."""
        from unittest.mock import MagicMock
        period_info = {
            'period_label': 'Desember 2026',
            'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-12-2026',
            'period_end': '31-12-2026',
            'year': 2026,
            'month_no': 12
        }
        df_items = pd.DataFrame([
            {'no': 1, 'plu': '601', 'name': 'AQUA 600ML', 'qty_sold': 100, 'unit_price': 3500, 'sales_amount': 350000, 'qty_stock': 20, 'pkm': 50, 'pareto_class': 'A', 'cum_pct': 50.0, 'rank_no': 1},
            {'no': 2, 'plu': '602', 'name': 'SAMPOERNA MILD', 'qty_sold': 50, 'unit_price': 32000, 'sales_amount': 1600000, 'qty_stock': 10, 'pkm': 30, 'pareto_class': 'A', 'cum_pct': 85.0, 'rank_no': 2},
        ])
        pid = save_period_data(period_info, df_items)

        out_file = os.path.join(self.temp_dir.name, 'export_filtered.xlsx')
        api = JsApi()
        mock_win = MagicMock()
        mock_win.create_file_dialog.return_value = out_file
        api.set_window(mock_win)

        res = api.export_pareto_excel(pid, category_filter='ROKOK')
        self.assertTrue(res['success'])
        self.assertTrue(os.path.exists(out_file))

        import openpyxl
        wb = openpyxl.load_workbook(out_file)
        ws = wb["Analisa Pareto"]
        # Only SAMPOERNA MILD should be exported (row 5)
        self.assertEqual(ws.max_row, 5)
        self.assertEqual(ws.cell(row=5, column=2).value, "602")
        self.assertEqual(ws.cell(row=5, column=9).value, "Rokok & Tembakau")
        wb.close()

    def test_la_fonte_and_lifebuoy_disambiguation(self):
        """Verify LA FONTE is classified as SEMBAKO (not ROKOK) and LFEBUOY as PERSONAL_CARE."""
        res_fonte = classify_product('0057690', 'LA FONTE SPGTH 225G')
        self.assertEqual(res_fonte['category_code'], 'SEMBAKO')
        self.assertEqual(res_fonte['category_label'], 'Makanan Pokok & Bumbu Dapur')

        # Real cigarettes should still be ROKOK
        res_la_ice = classify_product('1274950', "LA ICE 16'S BKS")
        self.assertEqual(res_la_ice['category_code'], 'ROKOK')

        res_la_bold = classify_product('1443770', "LA BOLD BKS 20'S")
        self.assertEqual(res_la_bold['category_code'], 'ROKOK')

        res_lifebuoy = classify_product('1529420', 'LFEBUOY MLD CARE 100')
        self.assertEqual(res_lifebuoy['category_code'], 'PERSONAL_CARE')

if __name__ == '__main__':
    unittest.main()

