"""
tests/test_v351_pb_formula_bkl_and_bugs.py

Test suite komprehensif untuk Pareto Studio v3.5.1:
1. Rumus PB Dual-Axis (Omzet Pareto x Kecepatan Qty/Hari) untuk Air Mineral, Mie Instan, & Snack fast-moving
2. Perbaikan pembagi MTD awal bulan pada LPP_QTY (tidak lagi salah dibagi 30 hari)
3. Pemisahan barang BKL supplier langsung (Mr. Bread, Wall's, Yakult, Arnon) + toggle Sertakan BKL + anti false-positive SWALLOW
4. Bug 1A: Parser LPP By Divisi kolom dinamis (mendukung col 21 non-divisi & col 22 standar)
5. Bug 1B: Sinkronisasi stok live lintas tab + self-healing snapshot LPP korup 100%-nol (menjaga kontrak lpp_snapshots==0 untuk LPP_QTY)
6. Bug 2: Fallback harga jual unit_price = sales_amount / qty_sold (tanpa memutasi tabel items di init_db)
"""

import json
import os
import re
import subprocess
import sys
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from unittest.mock import MagicMock

import openpyxl
import pandas as pd

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.category_engine import is_bkl_item, get_bkl_brand, detect_pack_size
from src.pb_engine import classify_velocity_tier, calculate_stock_health, calculate_pb_recommendations
from src.parser import parse_lpp_by_divisi, parse_excel_file
from src.database import (
    set_db_path, init_db, get_connection,
    save_period_data, save_lpp_snapshot, save_pb_session,
    is_lpp_snapshot_corrupt, get_effective_live_stock_map,
    get_lpp_snapshots, get_period_items,
)
from src.api import JsApi


def _write_lpp_qty_real_layout(path: str, report_date_dmy: str, rows_data):
    """Menulis file LPP_QTY (.xlsx) mengikuti layout Crystal Reports POS OMI (saldo akhir di col 21, sales di col 13)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 2, "TITAN EKSEKUTIF MART")
    ws.cell(3, 1, "LAPORAN POSISI PERSEDIAAN")
    ws.cell(4, 1, f"PERIODE S/D : {report_date_dmy}")
    ws.cell(10, 1, "(Dalam Qty.)")
    ws.cell(15, 2, "NO.")
    ws.cell(15, 6, "SALDO AWAL")
    ws.cell(15, 23, "SALDO AKHIR")
    ws.cell(16, 4, "BARANG")
    ws.cell(18, 14, "SALES")

    for idx, r in enumerate(rows_data, start=1):
        rx = 19 + idx
        ws.cell(rx, 2, idx)
        ws.cell(rx, 4, f"{r['plu']} - {r['name']}")
        ws.cell(rx, 6, r.get('awal', 10))
        ws.cell(rx, 14, r.get('sales', 0))
        ws.cell(rx, 22, r.get('akhir', 0))  # 1-indexed col 22 == 0-indexed col 21
    wb.save(path)
    wb.close()


def _write_lpp_qty_rupiah_shifted_col21(path: str, report_date_dmy: str, rows_data):
    """Menulis file LPP (Dalam Qty. & Rupiah) non-divisi dengan nilai saldo akhir bergeser di col 21 (col 22 kosong)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 2, "TITAN EKSEKUTIF MART")
    ws.cell(3, 1, "LAPORAN POSISI PERSEDIAAN")
    ws.cell(4, 1, f"PERIODE S/D : {report_date_dmy}")
    ws.cell(9, 1, "(Dalam Qty. & Rupiah)")
    ws.cell(11, 2, "NO.")
    ws.cell(11, 4, "BARANG")
    ws.cell(11, 23, "SALDO AKHIR")

    cur = 13
    for idx, r in enumerate(rows_data, start=1):
        ws.cell(cur, 2, idx)
        ws.cell(cur, 4, f"{r['plu']} - {r['name']}")
        ws.cell(cur, 6, r.get('awal', 10))
        ws.cell(cur, 14, r.get('sales', 0))   # 0-indexed col 13
        ws.cell(cur, 16, r.get('mpp', 0))     # 0-indexed col 15
        ws.cell(cur, 22, r.get('akhir', 0))   # 0-indexed col 21 (col 22 dibiarkan kosong!)
        # Baris rupiah tepat di bawahnya
        ws.cell(cur + 1, 6, r.get('rp_awal', 100000))
        ws.cell(cur + 1, 14, r.get('rp_sales', 50000))
        ws.cell(cur + 1, 22, r.get('rp_akhir', 80000))
        cur += 2
    wb.save(path)
    wb.close()


def _write_pareto_zero_price(path: str):
    """Menulis file Pareto bulanan generik dengan HRG JUAL = 0 padahal Qty > 0 & Omset > 0."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.cell(1, 1, "TITAN EKSEKUTIF MART")
    ws.cell(2, 1, "LAPORAN PARETO")
    ws.cell(3, 1, "Periode : 01-11-2026 s/d 30-11-2026")
    headers = ["PLU", "Nama Barang", "Qty", "Harga Jual", "Penjualan", "PKM", "Sisa Stok"]
    for c, h in enumerate(headers, start=1):
        ws.cell(5, c, h)
    ws.append(["9161674", "P/KOKI BRS ORANGE5KG", 9, 0, 900000, 7, 0])
    ws.append(["0012700", "AQUA AIR MIN 600 ML", 180, 4500, 810000, 78, 67])
    wb.save(path)
    wb.close()


class TestV351PbFormulaBklAndBugs(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="v351_test_")
        self.db_path = os.path.join(self.temp_dir, "test_v351.db")
        self._old_db = os.environ.get("PARETO_DB_PATH")
        set_db_path(self.db_path)
        init_db()

    def tearDown(self):
        set_db_path(self._old_db)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 1. DUAL-AXIS VELOCITY TIER & KEMASAN KARTON
    # ------------------------------------------------------------------
    def test_01_dual_axis_promotes_fast_qty_class_b_and_c(self):
        # Class C tapi laku 51 pcs/bln (dsv=1.7) -> naik ke FAST_QTY (SS 3 hari, bukan 1 hari!)
        tier, _, ss_days, tgt_days, _ = classify_velocity_tier(1.7, 'C')
        self.assertEqual(tier, 'FAST_QTY')
        self.assertEqual(ss_days, 3.0)
        self.assertEqual(tgt_days, 12.0)

        oreo_row = {
            'plu': '1207650', 'name': 'OREO SOFT CAKE 16G', 'pareto_class': 'C',
            'qty_stock': 5, 'pkm': 26, 'effective_dsv': 1.68, 'category_key': 'SNACK'
        }
        ss, min_s, max_s, zone, _, _ = calculate_stock_health(oreo_row)
        self.assertEqual(ss, 6)       # ceil(1.68 * 3.0) = 6 (dulu cuma 2!)
        self.assertEqual(min_s, 11)   # ceil(1.68 * 6.0) = 11
        self.assertEqual(zone, 'KRITIS')

        # Class B sangat cepat (>= 3 pcs/hr) -> naik ke SUPER_FAST (SS 5 hari, target 15 hari)
        tier_sf, _, ss_sf, tgt_sf, _ = classify_velocity_tier(4.0, 'B')
        self.assertEqual(tier_sf, 'SUPER_FAST')
        self.assertEqual(ss_sf, 5.0)
        self.assertEqual(tgt_sf, 15.0)

    def test_02_anti_false_overload_and_pack_size_detection(self):
        self.assertEqual(detect_pack_size('INDOMI GRNG SPC 80 G', 'SEMBAKO'), (40, 'dus'))
        self.assertEqual(detect_pack_size('SEDAAP MIE GORENG 91', 'SEMBAKO'), (40, 'dus'))
        self.assertEqual(detect_pack_size('POP MIE AYAM 75G', 'SEMBAKO'), (24, 'dus'))
        self.assertEqual(detect_pack_size('AQUA AIR MIN 600 ML', 'MINUMAN'), (24, 'dus'))
        self.assertEqual(detect_pack_size('CLEO AIR MNRL BTL220', 'MINUMAN'), (24, 'dus'))
        self.assertEqual(detect_pack_size('AQUA AIR MINE 1.5 L', 'MINUMAN'), (12, 'dus'))
        self.assertEqual(detect_pack_size("SAMPOERNA MILD 16'S", 'ROKOK'), (10, 'slop'))
        self.assertEqual(detect_pack_size('SARIWANGI TEH CELUP 25S', 'MINUMAN'), (1, 'pcs'))

        # Indomie Ayam Spesial: stok 35 (< 1 dus 40 pcs), avg 26/bln -> HARUS Aman (bukan Berlebih!)
        indomie_spl = {
            'plu': '0003760', 'name': 'INDOMI AYAM SPL 68 G', 'pareto_class': 'B',
            'qty_stock': 35, 'pkm': 46, 'effective_dsv': 0.87, 'category_key': 'SEMBAKO'
        }
        _, _, _, zone_spl, _, _ = calculate_stock_health(indomie_spl)
        self.assertEqual(zone_spl, 'OPTIMAL')

        # Club 600ml: stok 36 (1.5 dus), avg 34.5/bln -> HARUS Aman (bukan Berlebih!)
        club = {
            'plu': '1062730', 'name': 'CLUB AIR MIN 600 ML', 'pareto_class': 'B',
            'qty_stock': 36, 'pkm': 30, 'effective_dsv': 1.15, 'category_key': 'MINUMAN'
        }
        _, _, _, zone_club, _, _ = calculate_stock_health(club)
        self.assertEqual(zone_club, 'OPTIMAL')

        # Indomie Goreng: stok 176 (4.4 dus, DOH 30 hari, > 1.4*max) -> HARUS Berlebih!
        indomie_grg = {
            'plu': '0060410', 'name': 'INDOMI GRNG SPC 80 G', 'pareto_class': 'A',
            'qty_stock': 176, 'pkm': 60, 'effective_dsv': 5.86, 'category_key': 'SEMBAKO'
        }
        _, _, _, zone_grg, _, _ = calculate_stock_health(indomie_grg)
        self.assertEqual(zone_grg, 'OVERLOAD')

    # ------------------------------------------------------------------
    # 2. EARLY-MONTH LPP_QTY CALIBRATION + ZERO LPP_SNAPSHOTS CONTRACT
    # ------------------------------------------------------------------
    def test_03_lpp_qty_early_month_passes_report_date_and_syncs_ttn(self):
        # Simpan Pareto bulan penuh November 2026
        df_nov = pd.DataFrame([
            {'no': 1, 'plu': '1304610', 'name': 'LE MINERALE 330ML', 'qty_sold': 115.0, 'unit_price': 4200.0, 'sales_amount': 483000.0, 'qty_stock': 40.0, 'pkm': 34.0, 'pareto_class': 'A', 'cum_pct': 30.0, 'rank_no': 1},
            {'no': 2, 'plu': '0012700', 'name': 'AQUA AIR MIN 600 ML', 'qty_sold': 190.0, 'unit_price': 4500.0, 'sales_amount': 855000.0, 'qty_stock': 50.0, 'pkm': 78.0, 'pareto_class': 'A', 'cum_pct': 60.0, 'rank_no': 2},
            {'no': 3, 'plu': '0357330', 'name': "SAMPOERNA MILD 16'S", 'qty_sold': 72.0, 'unit_price': 36000.0, 'sales_amount': 2592000.0, 'qty_stock': 30.0, 'pkm': 28.0, 'pareto_class': 'A', 'cum_pct': 90.0, 'rank_no': 3},
            {'no': 4, 'plu': '7400101', 'name': 'TITAN TELUR AYAM', 'qty_sold': 40.0, 'unit_price': 28000.0, 'sales_amount': 1120000.0, 'qty_stock': 5.0, 'pkm': 15.0, 'pareto_class': 'B', 'cum_pct': 100.0, 'rank_no': 4},
        ])
        save_period_data({
            'period_label': 'November 2026', 'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-11-2026', 'period_end': '30-11-2026', 'year': 2026, 'month_no': 11,
            'period_type': 'MONTHLY_FULL', 'days_span': 30,
        }, df_nov)

        # Unggah LPP_QTY tgl 07-12-2026 (7 hari pertama Desember)
        lpp_path = os.path.join(self.temp_dir, "TEST_07.xlsx")
        _write_lpp_qty_real_layout(lpp_path, "07-12-2026", [
            {'plu': '1304610', 'name': 'LE MINERALE 330ML', 'awal': 100, 'sales': 123, 'akhir': 95},
            {'plu': '0012700', 'name': 'AQUA AIR MIN 600 ML', 'awal': 80, 'sales': 72, 'akhir': 67},
            {'plu': '0357330', 'name': "SAMPOERNA MILD 16'S", 'awal': 60, 'sales': 21, 'akhir': 55},
            {'plu': '7400101', 'name': 'TITAN TELUR AYAM', 'awal': 20, 'sales': 8, 'akhir': 12},
        ])

        api = JsApi()
        up = api.upload_pb_session_dialog(file_path=lpp_path)
        self.assertTrue(up.get('success'), up)

        # Kontrak test_f13: LPP_QTY tidak boleh menulis ke lpp_snapshots!
        self.assertEqual(len(get_lpp_snapshots()), 0)

        # TTN harus tersinkron pada tanggal laporan 2026-12-07
        ttn = api.get_ttn_stock_tracking(report_date='2026-12-07')
        self.assertTrue(ttn.get('success'))
        self.assertTrue(any(it['plu'] == '7400101' and it['qty_stock'] == 12.0 for it in ttn['items']))

        # Order PB harus memakai mtd_days = 7 (bukan 30!)
        pb = api.get_pb_data(channel_tab='DC', use_session=True)
        self.assertTrue(pb.get('success'))
        self.assertEqual(pb['metrics']['mtd_days'], 7)
        self.assertTrue(pb['metrics']['is_early_month'])

        by_plu = {it['plu']: it for it in pb['items']}
        lem = by_plu['1304610']
        self.assertGreater(lem['effective_dsv'], 10.0)     # ~12.76/hr, bukan 3.94!
        self.assertEqual(lem['status_sederhana'], 'Menipis')
        self.assertGreaterEqual(lem['rekomendasi_order'], 80)
        self.assertEqual(lem['pack_size'], 24)

        aqua = by_plu['0012700']
        self.assertGreater(aqua['effective_dsv'], 8.0)     # ~8.91/hr, bukan 4.78!
        self.assertEqual(aqua['status_sederhana'], 'Menipis')
        self.assertGreaterEqual(aqua['rekomendasi_order'], 60)

        samp = by_plu['0357330']
        self.assertEqual(samp['status_sederhana'], 'Aman') # Tidak lagi dicap Berlebih palsu!
        self.assertEqual(samp['rekomendasi_order'], 0)

    # ------------------------------------------------------------------
    # 3. PEMISAHAN BARANG BKL + ANTI FALSE-POSITIVE SWALLOW
    # ------------------------------------------------------------------
    def test_04_bkl_detection_default_hidden_and_toggle(self):
        self.assertTrue(is_bkl_item('1154500', 'MR.BRD TWR GANDUM MS'))
        self.assertEqual(get_bkl_brand('1154500', 'MR.BRD TWR GANDUM MS'), 'Mr. Bread')
        self.assertTrue(is_bkl_item('0450800', "WALL'S FEAST VNILA65"))
        self.assertTrue(is_bkl_item('1638470', 'MAGNUM MNGO YOGHRT80', modis_racks=['RWS04O01922']))
        self.assertTrue(is_bkl_item('5810061', 'YAKULT FRMNTASI 5X65'))
        self.assertTrue(is_bkl_item('9990001', 'ARNON ROTI COKLAT'))
        # Anti false-positive: SWALLOW kamper/sandal & TTN 74xxxx BUKAN BKL!
        self.assertFalse(is_bkl_item('0463810', 'SWALLOW FLORL S10133'))
        self.assertFalse(is_bkl_item('0113760', 'SWALLOW BALL JMB 114'))
        self.assertFalse(is_bkl_item('7400010', 'TITAN MR.BREAD TEST'))

        df_p = pd.DataFrame([
            {'no': 1, 'plu': '0012700', 'name': 'AQUA AIR MIN 600 ML', 'qty_sold': 150.0, 'unit_price': 4500.0, 'sales_amount': 675000.0, 'qty_stock': 5.0, 'pkm': 60.0, 'pareto_class': 'A', 'cum_pct': 40.0, 'rank_no': 1},
            {'no': 2, 'plu': '1154500', 'name': 'MR.BRD TWR GANDUM MS', 'qty_sold': 40.0, 'unit_price': 15000.0, 'sales_amount': 600000.0, 'qty_stock': 0.0, 'pkm': 10.0, 'pareto_class': 'A', 'cum_pct': 70.0, 'rank_no': 2},
            {'no': 3, 'plu': '0450800', 'name': "WALL'S FEAST VNILA65", 'qty_sold': 50.0, 'unit_price': 6000.0, 'sales_amount': 300000.0, 'qty_stock': 0.0, 'pkm': 20.0, 'pareto_class': 'B', 'cum_pct': 85.0, 'rank_no': 3},
            {'no': 4, 'plu': '5810061', 'name': 'YAKULT FRMNTASI 5X65', 'qty_sold': 35.0, 'unit_price': 11000.0, 'sales_amount': 385000.0, 'qty_stock': 2.0, 'pkm': 15.0, 'pareto_class': 'B', 'cum_pct': 95.0, 'rank_no': 4},
            {'no': 5, 'plu': '0463810', 'name': 'SWALLOW FLORL S10133', 'qty_sold': 15.0, 'unit_price': 18000.0, 'sales_amount': 270000.0, 'qty_stock': 1.0, 'pkm': 10.0, 'pareto_class': 'C', 'cum_pct': 100.0, 'rank_no': 5},
        ])
        save_period_data({
            'period_label': 'November 2026', 'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-11-2026', 'period_end': '30-11-2026', 'year': 2026, 'month_no': 11,
            'period_type': 'MONTHLY_FULL', 'days_span': 30,
        }, df_p)

        api = JsApi()
        # Default: include_bkl=False -> 3 BKL disembunyikan, SWALLOW & AQUA tetap tampil!
        pb_off = api.get_pb_data(channel_tab='DC', use_session=False)
        plus_off = {it['plu'] for it in pb_off['items']}
        self.assertIn('0012700', plus_off)
        self.assertIn('0463810', plus_off)
        self.assertNotIn('1154500', plus_off)
        self.assertNotIn('0450800', plus_off)
        self.assertNotIn('5810061', plus_off)
        self.assertEqual(pb_off['total_bkl_count'], 3)
        self.assertEqual(pb_off['excluded_bkl_count'], 3)
        self.assertTrue(any(h.get('reason') == 'BKL' and h.get('plu') == '1154500' for h in pb_off['search_hints_index']))

        # Toggle ON: include_bkl=True -> 3 BKL tampil dengan badge brand!
        pb_on = api.get_pb_data(channel_tab='DC', use_session=False, include_bkl=True)
        by_plu_on = {it['plu']: it for it in pb_on['items']}
        self.assertIn('1154500', by_plu_on)
        self.assertTrue(by_plu_on['1154500']['is_bkl'])
        self.assertEqual(by_plu_on['1154500']['bkl_brand'], 'Mr. Bread')
        self.assertFalse(any(h.get('reason') == 'BKL' for h in pb_on['search_hints_index']))

        # Export Excel mengikuti status include_bkl
        out_off = os.path.join(self.temp_dir, 'pb_no_bkl.xlsx')
        out_on = os.path.join(self.temp_dir, 'pb_with_bkl.xlsx')
        self.assertTrue(api.export_pb_excel(channel_tab='DC', use_session=False, save_path=out_off, include_bkl=False)['success'])
        self.assertTrue(api.export_pb_excel(channel_tab='DC', use_session=False, save_path=out_on, include_bkl=True)['success'])
        wb_off = openpyxl.load_workbook(out_off)
        txt_off = " ".join(str(c) for r in wb_off.active.iter_rows(values_only=True) for c in r if c)
        wb_off.close()
        self.assertNotIn('MR.BRD', txt_off)
        wb_on = openpyxl.load_workbook(out_on)
        txt_on = " ".join(str(c) for r in wb_on.active.iter_rows(values_only=True) for c in r if c)
        wb_on.close()
        self.assertIn('MR.BRD', txt_on)

    # ------------------------------------------------------------------
    # 4. BUG 1A: PARSER LPP KOLOM DINAMIS (COL 21 vs COL 22)
    # ------------------------------------------------------------------
    def test_05_bug1a_parse_lpp_by_divisi_handles_shifted_col21(self):
        shifted_path = os.path.join(self.temp_dir, "lpp_non_divisi_qty_rp.xlsx")
        _write_lpp_qty_rupiah_shifted_col21(shifted_path, "07-12-2026", [
            {'plu': '0357330', 'name': "SAMPOERNA MILD 16'S", 'awal': 60, 'sales': 21, 'akhir': 55, 'rp_akhir': 1760000},
            {'plu': '0012700', 'name': 'AQUA AIR MIN 600 ML', 'awal': 80, 'sales': 72, 'akhir': 67, 'rp_akhir': 201000},
        ])
        res = parse_lpp_by_divisi(shifted_path)
        self.assertTrue(res['success'], res)
        self.assertEqual(res['report_date'], '2026-12-07')
        by_plu = {it['plu']: it for it in res['items']}
        self.assertEqual(by_plu['0357330']['qty_akhir'], 55.0)
        self.assertEqual(by_plu['0357330']['qty_sales'], 21.0)
        self.assertEqual(by_plu['0357330']['rp_akhir'], 1760000.0)
        self.assertEqual(by_plu['0012700']['qty_akhir'], 67.0)

    # ------------------------------------------------------------------
    # 5. BUG 1B: SELF-HEALING SNAPSHOT LPP KORUP + SINKRON LINTAS TAB
    # ------------------------------------------------------------------
    def test_06_bug1b_self_healing_corrupt_lpp_and_cross_tab_sync(self):
        # Simpan periode Pareto dengan SAMPOERNA MILD
        df_p = pd.DataFrame([
            {'no': 1, 'plu': '0357330', 'name': "SAMPOERNA MILD 16'S", 'qty_sold': 72.0, 'unit_price': 36000.0, 'sales_amount': 2592000.0, 'qty_stock': 0.0, 'pkm': 28.0, 'pareto_class': 'A', 'cum_pct': 100.0, 'rank_no': 1},
        ])
        pid = save_period_data({
            'period_label': 'November 2026', 'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-11-2026', 'period_end': '30-11-2026', 'year': 2026, 'month_no': 11,
        }, df_p)

        # Simulasikan snapshot LPP korup di DB toko (> 20 SKU tapi 100% qty_akhir == 0!)
        corrupt_items = [
            {'plu': '0357330', 'plu_norm': '357330', 'name': "SAMPOERNA MILD 16'S", 'qty_akhir': 0.0, 'qty_sales': 21.0}
        ] + [
            {'plu': f'00010{i:02d}', 'plu_norm': f'10{i:02d}', 'name': f'ITEM {i}', 'qty_akhir': 0.0, 'qty_sales': 1.0}
            for i in range(25)
        ]
        corrupt_snap_id = save_lpp_snapshot(
            {'report_date': '2026-12-07', 'store_name': 'TITAN', 'source_filename': 'corrupt.xls', 'total_sku': len(corrupt_items)},
            corrupt_items
        )
        self.assertTrue(is_lpp_snapshot_corrupt(corrupt_snap_id))

        # Simpan sesi PB aktif dari LPP_QTY yang valid (SAMPOERNA MILD = 55)
        save_pb_session(
            {'session_label': 'Stok PB (07-12-2026)', 'source_filename': 'TEST 07.xls', 'store_name': 'TITAN', 'session_date': '2026-12-07'},
            pd.DataFrame([{'no': 1, 'plu': '0357330', 'name': "SAMPOERNA MILD 16'S", 'qty_sold': 21.0, 'unit_price': 36000.0, 'sales_amount': 756000.0, 'qty_stock': 55.0, 'pkm': 28.0, 'pareto_class': 'A'}])
        )

        live_map, meta = get_effective_live_stock_map()
        self.assertTrue(meta['corrupt_lpp_ignored'])
        self.assertEqual(meta['source'], 'PB_SESSION')
        self.assertEqual(live_map['357330']['qty_akhir'], 55.0)

        api = JsApi()
        # Analisis Pareto tidak lagi OOS palsu!
        p_res = api.get_period_data(pid)
        self.assertTrue(p_res['success'])
        samp = p_res['items'][0]
        self.assertEqual(samp['lpp_qty_akhir'], 55.0)
        self.assertEqual(samp['lpp_status'], 'AVAILABLE')

        # Top-Flop & Tren 12 Bulan juga konsisten 55!
        tf_res = api.get_top_flop_pareto_data(pid, metric='sales')
        self.assertEqual(tf_res['items'][0]['lpp_qty_akhir'], 55.0)
        tr_res = api.get_item_trend('0357330', year=2026)
        self.assertEqual(tr_res['lpp_qty_akhir'], 55.0)

    # ------------------------------------------------------------------
    # 6. BUG 2: FALLBACK HARGA Rp 0 (PARSING + DB READ-TIME TANPA MUTASI)
    # ------------------------------------------------------------------
    def test_07_bug2_zero_unit_price_fallback_on_parse_and_db_read(self):
        # 1) Jalur parser file baru
        pareto_path = os.path.join(self.temp_dir, "pareto_zero_price.xlsx")
        _write_pareto_zero_price(pareto_path)
        parsed = parse_excel_file(pareto_path, mode='sales')
        row_pkoki = parsed['df'][parsed['df']['plu'] == '9161674'].iloc[0]
        self.assertEqual(float(row_pkoki['unit_price']), 100000.0)

        # 2) Jalur self-healing read-time untuk baris lama di DB yang sudah terlanjur unit_price=0
        df_old = pd.DataFrame([
            {'no': 1, 'plu': '9161674', 'name': 'P/KOKI BRS ORANGE5KG', 'qty_sold': 9.0, 'unit_price': 0.0, 'sales_amount': 900000.0, 'qty_stock': 0.0, 'pkm': 7.0, 'pareto_class': 'A', 'cum_pct': 100.0, 'rank_no': 1},
        ])
        pid = save_period_data({
            'period_label': 'November 2026', 'store_name': 'TITAN EKSEKUTIF MART',
            'period_start': '01-11-2026', 'period_end': '30-11-2026', 'year': 2026, 'month_no': 11,
        }, df_old)

        # Pastikan init_db tidak memutasi tabel items (sterilitas DB tetap terjaga)
        init_db()
        conn = get_connection()
        raw_db_price = conn.execute("SELECT unit_price FROM items WHERE plu = '9161674'").fetchone()[0]
        conn.close()
        self.assertEqual(float(raw_db_price), 0.0)

        # Tapi pembacaan get_period_items, Analisis Pareto, & Order PB langsung menampilkan Rp 100.000!
        df_read = get_period_items(pid)
        self.assertEqual(float(df_read.iloc[0]['unit_price']), 100000.0)

        api = JsApi()
        p_res = api.get_period_data(pid)
        self.assertEqual(p_res['items'][0]['unit_price'], 100000.0)

        pb_res = api.get_pb_data(period_id=pid, channel_tab='DC', use_session=False)
        it_pb = pb_res['items'][0]
        self.assertEqual(it_pb['unit_price'], 100000.0)
        self.assertGreater(it_pb['rekomendasi_order'], 0)
        self.assertEqual(it_pb['estimasi_biaya'], it_pb['rekomendasi_order'] * 100000.0)
        self.assertGreater(it_pb['est_lost_sales_daily'], 0.0)

    # ------------------------------------------------------------------
    # 7. GLOBAL OFFLINE-FIRST REFRESH BUTTON (#btn-refresh-app)
    # ------------------------------------------------------------------
    def test_08_global_refresh_button_markup_and_js_behavior(self):
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        index_html_path = os.path.join(project_root, 'frontend', 'index.html')
        css_paths = [
            os.path.join(project_root, 'frontend', 'css', name)
            for name in ('base.css', 'components.css', 'views.css', 'responsive.css')
        ]
        app_js_path = os.path.join(project_root, 'frontend', 'js', 'app.js')

        with open(index_html_path, 'r', encoding='utf-8') as f:
            html_text = f.read()
        css_parts = []
        for css_p in css_paths:
            with open(css_p, 'r', encoding='utf-8') as f:
                css_parts.append(f.read())
        css_text = "\n".join(css_parts)
        with open(app_js_path, 'r', encoding='utf-8') as f:
            app_js_text = f.read()

        # 1) Markup check: #btn-refresh-app inside <header class="header">, outside .period-picker
        class RefreshBtnParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []
                self.matches = []
                self._inside_refresh_btn = False
                self.has_inline_svg = False

            def handle_starttag(self, tag, attrs):
                tag_l = tag.lower()
                ad = {k.lower(): (v or '') for k, v in attrs}
                classes = ad.get('class', '').split()
                if ad.get('id') == 'btn-refresh-app':
                    in_header = any(
                        t == 'header' and 'header' in a.get('class', '').split()
                        for t, a in self.stack
                    )
                    in_period_picker = any(
                        'period-picker' in a.get('class', '').split()
                        for _, a in self.stack
                    )
                    self.matches.append({
                        'tag': tag_l,
                        'attrs': ad,
                        'classes': classes,
                        'in_header': in_header,
                        'in_period_picker': in_period_picker,
                    })
                    self._inside_refresh_btn = True
                if self._inside_refresh_btn and tag_l == 'svg':
                    self.has_inline_svg = True
                self.stack.append((tag_l, ad))

            def handle_endtag(self, tag):
                tag_l = tag.lower()
                for idx in range(len(self.stack) - 1, -1, -1):
                    t, ad = self.stack[idx]
                    if t == tag_l:
                        if ad.get('id') == 'btn-refresh-app':
                            self._inside_refresh_btn = False
                        del self.stack[idx:]
                        break

        parser = RefreshBtnParser()
        parser.feed(html_text)
        self.assertEqual(len(parser.matches), 1, 'Exactly one #btn-refresh-app button must exist')
        btn_info = parser.matches[0]
        self.assertEqual(btn_info['tag'], 'button')
        self.assertTrue(btn_info['in_header'], '#btn-refresh-app must be inside <header class="header">')
        self.assertFalse(btn_info['in_period_picker'], '#btn-refresh-app must be outside .period-picker')
        self.assertEqual(btn_info['attrs'].get('onclick'), 'refreshActiveView()')
        self.assertTrue(parser.has_inline_svg, '#btn-refresh-app must contain an offline inline SVG icon')
        for forbidden_cls in ('nav-btn', 'mobile-nav-btn', 'view-container'):
            self.assertNotIn(forbidden_cls, btn_info['classes'])

        # 2) CSS animation & header-right styles
        self.assertIn('@keyframes spin-refresh', css_text)
        self.assertIn('.btn-refresh-spinning svg', css_text)
        self.assertIn('.header-right', css_text)

        # 3) Zero external CDN references in app.js & index.html
        cdn_pattern = re.compile(r'https?://|//cdn\.|unpkg\.com|jsdelivr\.net|cdnjs\.cloudflare|googleapis\.com|fontawesome', re.I)
        self.assertIsNone(cdn_pattern.search(app_js_text), 'frontend/js/app.js must contain 0 external CDN URLs')
        self.assertIsNone(cdn_pattern.search(html_text), 'frontend/index.html must contain 0 external CDN URLs')

        # 4) Syntax check with node --check
        syntax_res = subprocess.run(
            ['node', '--check', app_js_path],
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax_res.returncode, 0, f'node --check failed: {syntax_res.stderr}')

        # 5) Static contract checks on app.js
        self.assertIn('async function refreshActiveView()', app_js_text)
        self.assertIn('_isRefreshingView', app_js_text)
        self.assertIn('clearTopFlopCache', app_js_text)
        self.assertIn('cachedPlanogramData', app_js_text)
        self.assertIn('pbFullItemsCache', app_js_text)
        self.assertIn('loadPlanogramAuditData(true)', app_js_text)

        # 6) Empirical runtime verification in isolated Node VM across all views, re-entrancy & error path
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const appCode = fs.readFileSync(process.argv[1], 'utf8');

class MockClassList {
  constructor(initial = []) { this._s = new Set(initial); }
  add(c) { this._s.add(c); }
  remove(c) { this._s.delete(c); }
  contains(c) { return this._s.has(c); }
  toggle(c, force) { force ? this._s.add(c) : this._s.delete(c); }
}
class MockEl {
  constructor(id, classes = []) {
    this.id = id;
    this.classList = new MockClassList(classes);
    this.style = {};
    this.disabled = false;
    this.value = '';
    this.innerHTML = '';
    this.textContent = '';
    this.options = [];
  }
  appendChild(opt) { this.options.push(opt); }
}

const els = {
  'btn-refresh-app': new MockEl('btn-refresh-app'),
  'global-period-select': new MockEl('global-period-select'),
  'store-label': new MockEl('store-label'),
  'page-title-text': new MockEl('page-title-text'),
  'view-dashboard': new MockEl('view-dashboard', ['view-container', 'active']),
  'view-pareto': new MockEl('view-pareto', ['view-container']),
  'view-pb': new MockEl('view-pb', ['view-container']),
  'view-trend': new MockEl('view-trend', ['view-container']),
  'trend-year-select': new MockEl('trend-year-select'),
  'trend-autocomplete-dropdown': new MockEl('trend-autocomplete-dropdown'),
};
els['trend-year-select'].value = '2025';
els['trend-year-select'].options = [{ value: '2025' }, { value: '2026' }];
els['trend-autocomplete-dropdown'].style.display = 'none';

let calls = [];
let toasts = [];
let periodsResolver = null;
let failPeriods = false;

const ctx = vm.createContext({
  console,
  Option: function(text, value) { return { text, value: String(value) }; },
  document: {
    getElementById: (id) => els[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {},
  },
  window: {
    addEventListener: () => {},
    pywebview: {
      api: {
        get_periods: () => {
          calls.push('get_periods');
          if (failPeriods) return Promise.reject(new Error('DB busy'));
          if (periodsResolver) {
            return new Promise((resolve) => {
              periodsResolver = () => resolve({
                success: true,
                periods: [
                  { id: 10, period_label: 'Okt 2026', store_name: 'TITAN', total_items: 50, year: 2026 },
                  { id: 11, period_label: 'Nov 2026', store_name: 'TITAN', total_items: 60, year: 2026 },
                ],
              });
            });
          }
          return Promise.resolve({
            success: true,
            periods: [
              { id: 10, period_label: 'Okt 2026', store_name: 'TITAN', total_items: 50, year: 2026 },
              { id: 11, period_label: 'Nov 2026', store_name: 'TITAN', total_items: 60, year: 2026 },
            ],
          });
        },
        get_period_data: (pid) => {
          calls.push('get_period_data:' + pid);
          return Promise.resolve({ success: true, items: [{ plu: '0012700', name: 'AQUA' }], modis_racks: [], rack_summary: [], has_modis: false });
        },
        get_app_update_info: () => {
          calls.push('get_app_update_info');
          return Promise.resolve({ success: true, current_version: '3.5.1' });
        },
      },
    },
  },
  waitForBridge: () => {},
  showToast: (msg, isErr) => toasts.push({ msg, isErr: Boolean(isErr) }),
  renderPeriodManagementTable: () => calls.push('renderPeriodManagementTable'),
  clearTopFlopCache: () => calls.push('clearTopFlopCache'),
  loadDashboardOverview: async () => calls.push('loadDashboardOverview'),
  applyParetoFilters: async () => calls.push('applyParetoFilters'),
  checkPbSessionStatus: async () => calls.push('checkPbSessionStatus'),
  loadPbData: async () => calls.push('loadPbData'),
  loadTtnStockData: async () => calls.push('loadTtnStockData'),
  loadPlanogramAuditData: async (force) => calls.push('loadPlanogramAuditData:' + Boolean(force)),
  loadTrendYears: async () => calls.push('loadTrendYears'),
  executeTrendSearch: async () => {
    calls.push('executeTrendSearch');
    els['trend-autocomplete-dropdown'].style.display = 'block';
  },
  loadTrendForItem: async (plu, yr) => calls.push('loadTrendForItem:' + plu + ':' + yr),
  dashboardCurrentSummary: { stale: true },
  dashboardCurrentItems: [{ plu: 'OLD' }],
  dashboardSelectedPeriodRange: { startId: 1, endId: 2, count: 2 },
  currentPbData: { stale: true },
  pbFullItemsCache: [{ plu: 'OLD' }],
  pbFilteredItems: [{ plu: 'OLD' }],
  pbSearchHintsIndex: [{ plu: 'OLD' }],
  cachedTtnData: { stale: true },
  cachedPlanogramData: { stale: true },
  planogramFilteredItems: [{ plu: 'OLD' }],
  lastTrendData: { stale: true },
  currentPbSubTab: 'indogrosir',
  currentTrendPlu: '0012700',
});

vm.runInContext(appCode, ctx);

(async () => {
  // Test 1: Re-entrancy guard + button disabled/spinning + preserving currentPeriodId=10 on Dashboard
  vm.runInContext('currentPeriodId = 10;', ctx);
  periodsResolver = true;
  const p1 = vm.runInContext('refreshActiveView()', ctx);
  const midDisabled = els['btn-refresh-app'].disabled;
  const midSpinning = els['btn-refresh-app'].classList.contains('btn-refresh-spinning');
  const p2 = vm.runInContext('refreshActiveView()', ctx); // must be ignored!
  periodsResolver();
  periodsResolver = null;
  await Promise.all([p1, p2]);

  const after1 = {
    midDisabled,
    midSpinning,
    endDisabled: els['btn-refresh-app'].disabled,
    endSpinning: els['btn-refresh-app'].classList.contains('btn-refresh-spinning'),
    preservedPeriodId: vm.runInContext('currentPeriodId', ctx),
    planogramCleared: ctx.cachedPlanogramData === null,
    pbCacheCleared: Array.isArray(ctx.pbFullItemsCache) && ctx.pbFullItemsCache.length === 0,
    dashCleared: ctx.dashboardCurrentSummary === null,
    trendCleared: ctx.lastTrendData === null,
    calls: calls.slice(),
    lastToast: toasts[toasts.length - 1],
  };

  // Test 2: PB Planogram sub-tab calls loadPlanogramAuditData(true)
  calls = [];
  els['view-dashboard'].classList.remove('active');
  els['view-pb'].classList.add('active');
  ctx.currentPbSubTab = 'planogram';
  await vm.runInContext('refreshActiveView()', ctx);
  const planoCalls = calls.slice();

  // Test 3: PB Indogrosir sub-tab calls checkPbSessionStatus + loadPbData
  calls = [];
  ctx.currentPbSubTab = 'indogrosir';
  await vm.runInContext('refreshActiveView()', ctx);
  const indoCalls = calls.slice();

  // Test 4: PB TTN sub-tab calls loadTtnStockData
  calls = [];
  ctx.currentPbSubTab = 'ttn';
  await vm.runInContext('refreshActiveView()', ctx);
  const ttnCalls = calls.slice();

  // Test 5: Pareto tab calls applyParetoFilters
  calls = [];
  els['view-pb'].classList.remove('active');
  els['view-pareto'].classList.add('active');
  await vm.runInContext('refreshActiveView()', ctx);
  const paretoCalls = calls.slice();

  // Test 6: Trend tab calls loadTrendYears + executeTrendSearch (dropdown stays closed) + loadTrendForItem
  calls = [];
  els['view-pareto'].classList.remove('active');
  els['view-trend'].classList.add('active');
  els['trend-autocomplete-dropdown'].style.display = 'none';
  await vm.runInContext('refreshActiveView()', ctx);
  const trendCalls = calls.slice();
  const trendDropdownAfter = els['trend-autocomplete-dropdown'].style.display;

  // Test 7: Error path restores button and shows error toast
  failPeriods = true;
  await vm.runInContext('refreshActiveView()', ctx);
  const errState = {
    disabled: els['btn-refresh-app'].disabled,
    spinning: els['btn-refresh-app'].classList.contains('btn-refresh-spinning'),
    toast: toasts[toasts.length - 1],
  };

  console.log(JSON.stringify({ after1, planoCalls, indoCalls, ttnCalls, paretoCalls, trendCalls, trendDropdownAfter, errState }));
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        vm_res = subprocess.run(
            ['node', '-e', node_script, app_js_path],
            capture_output=True,
            text=True,
        )
        self.assertEqual(vm_res.returncode, 0, f'Node VM test failed:\nSTDOUT:{vm_res.stdout}\nSTDERR:{vm_res.stderr}')
        data = json.loads(vm_res.stdout.strip())

        a1 = data['after1']
        self.assertTrue(a1['midDisabled'])
        self.assertTrue(a1['midSpinning'])
        self.assertFalse(a1['endDisabled'])
        self.assertFalse(a1['endSpinning'])
        self.assertEqual(a1['preservedPeriodId'], 10)
        self.assertTrue(a1['planogramCleared'])
        self.assertTrue(a1['pbCacheCleared'])
        self.assertTrue(a1['dashCleared'])
        self.assertTrue(a1['trendCleared'])
        self.assertEqual(a1['calls'].count('get_periods'), 1, 'Re-entrancy guard must prevent duplicate get_periods calls')
        self.assertIn('clearTopFlopCache', a1['calls'])
        self.assertIn('get_period_data:10', a1['calls'])
        self.assertIn('loadDashboardOverview', a1['calls'])
        self.assertEqual(a1['calls'].count('loadDashboardOverview'), 1)
        self.assertIn('get_app_update_info', a1['calls'])
        self.assertEqual(a1['lastToast'], {'msg': 'Data berhasil diperbarui!', 'isErr': False})

        self.assertIn('loadPlanogramAuditData:true', data['planoCalls'])
        self.assertIn('checkPbSessionStatus', data['indoCalls'])
        self.assertIn('loadPbData', data['indoCalls'])
        self.assertIn('loadTtnStockData', data['ttnCalls'])
        self.assertIn('applyParetoFilters', data['paretoCalls'])
        self.assertIn('loadTrendYears', data['trendCalls'])
        self.assertIn('executeTrendSearch', data['trendCalls'])
        self.assertIn('loadTrendForItem:0012700:2025', data['trendCalls'])
        self.assertEqual(data['trendDropdownAfter'], 'none')

        self.assertFalse(data['errState']['disabled'])
        self.assertFalse(data['errState']['spinning'])
        self.assertTrue(data['errState']['toast']['isErr'])
        self.assertIn('Gagal memperbarui data:', data['errState']['toast']['msg'])


if __name__ == '__main__':
    unittest.main()
