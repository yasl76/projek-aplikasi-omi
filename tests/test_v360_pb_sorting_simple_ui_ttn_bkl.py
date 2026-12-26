"""
Suite Pengujian Komprehensif Pareto Studio v3.6.0:
1. Pilar 1: 5 Mode Sorting PB Fleksibel (default Pajangan Kosong Dulu dengan prioritas rak fast-moving
   Cooler/Mie/Rokok/Beverage/Chiller) di atas 1 rumus PB v3.6.0 yang konsisten & aman
   (anti-expired perishable cap, slow-item max_display guard, clamp stok minus + badge Cek Fisik/BPB,
   HPP murni di tabel/override/Excel, weighted DSV + outlier spike guard + Habis Lintas Bulan,
   LPP_QTY 10-kolom dinamis tanpa melanggar kontrak lpp_snapshots, pb_settings & pb_sku_rules, serta 2 bug fix).
2. Pilar 2: Tampilan Order PB & TTN lebih simpel ramah awam (2-baris toolbar + drawer terlipat +
   modal Pengaturan Pemilik + modal 'Kenapa segini?'), kontrak 9 kolom #pb-table & 12 kolom #ttn-table,
   0 CDN offline-first, perbaikan race condition waitForBridge(api={}), & cache init_db().
3. Pilar 3: Fitur 'Sembunyikan Barang BKL' di Tab TTN — deteksi otomatis HANYA Sari Roti (sesuai operasional
   kiriman rutin Jumat), override manual 1-klik permanen di SQLite, serta sinkronisasi KPI, pilihan, & Ekspor Excel.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser

import openpyxl
import pandas as pd
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import src.version as version_mod
from src.api import JsApi
from src.category_engine import (
    get_modis_rack_fast_priority,
    get_ttn_bkl_supplier,
    is_bkl_item,
    is_ttn_bkl_item,
)
from src.database import (
    get_connection,
    get_lpp_snapshots,
    get_pareto_multi_period_lookup,
    get_pb_session_items,
    get_pb_settings,
    get_pb_sku_rules_map,
    get_ttn_bkl_override_map,
    get_ttn_stock_tracking_data,
    init_db,
    replace_modis_data,
    save_lpp_snapshot,
    save_pb_settings,
    save_pb_sku_rule,
    save_period_data,
    save_ttn_stock_records_batch,
    set_db_path,
    set_ttn_bkl_override,
)
from src.db import connection as db_conn_mod
from src.parser import parse_excel_file
from src.pb_engine import (
    apply_pb_order_overrides,
    calculate_pb_recommendations,
    calculate_stock_health,
    export_pb_excel,
)


@pytest.fixture()
def isolated_db(tmp_path):
    """Isolasi penuh SQLite di tmp_path agar data/pareto_store.db tidak pernah tersentuh."""
    db_file = str(tmp_path / "test_v360.db")
    old_env = os.environ.get("PARETO_DB_PATH")
    set_db_path(db_file)
    init_db()
    try:
        yield db_file
    finally:
        set_db_path(old_env)


def _write_lpp_qty_layout(path: str, report_date_dmy: str, rows_data: list[dict], layout_22: bool = False) -> None:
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

    c_in_sup = 8
    c_sales = 15 if layout_22 else 14
    c_mpp = 17 if layout_22 else 16
    c_akhir = 23 if layout_22 else 22

    for idx, r in enumerate(rows_data, start=1):
        rx = 19 + idx
        ws.cell(rx, 2, idx)
        ws.cell(rx, 4, f"{r['plu']} - {r['name']}")
        ws.cell(rx, 6, r.get("awal", 10))
        ws.cell(rx, c_in_sup, r.get("in_sup", 0))
        ws.cell(rx, c_sales, r.get("sales", 0))
        ws.cell(rx, c_mpp, r.get("mpp", 0))
        ws.cell(rx, c_akhir, r.get("akhir", 0))
    wb.save(path)
    wb.close()


# ==============================================================================
# PILAR 1: 5 MODE SORTING PB + RAK FAST MOVING + RUMUS PB v3.6.0
# ==============================================================================


def test_01_modis_fast_moving_rack_priority():
    assert get_modis_rack_fast_priority(["CLB03TP02240"]) == (1, 1)
    assert get_modis_rack_fast_priority(["IFD01DO01501"]) == (1, 2)
    assert get_modis_rack_fast_priority(["R07600002"]) == (1, 3)
    assert get_modis_rack_fast_priority(["BEV01O01498"]) == (1, 4)
    assert get_modis_rack_fast_priority(["RCP01O02241"]) == (1, 5)
    assert get_modis_rack_fast_priority(["SNB08DO01546"])[0] == 2
    assert get_modis_rack_fast_priority(["R101BO01704"])[0] == 2
    assert get_modis_rack_fast_priority(["DND01O01485"])[0] == 3
    assert get_modis_rack_fast_priority([]) == (4, 99)
    # Multi-rack memilih tier terbaik (Cooler menang atas Detergent)
    assert get_modis_rack_fast_priority(["DND01O01485", "CLB03TP02240"]) == (1, 1)
    # Fallback nama rak Cooler baru tetap Tier 1
    assert get_modis_rack_fast_priority(["NEWCOOLER99"], nama_modis="COOLER MINUMAN BARU")[0] == 1


def test_02_five_pb_sort_modes_and_consistent_order_quantities():
    df = pd.DataFrame([
        {
            "plu": "0012700", "name": "AQUA AIR MIN 600 ML", "pareto_class": "A",
            "qty_stock": 0.0, "pkm": 60.0, "qty_sold": 180.0, "unit_price": 4500.0, "hpp_unit": 3200.0,
            "sales_amount": 810000.0, "kode_modis": "CLB03TP02240", "modis_racks": ["CLB03TP02240"],
            "modis_shelf": 3, "modis_urut": 2,
        },
        {
            "plu": "0060410", "name": "INDOMI GRNG SPC 80 G", "pareto_class": "B",
            "qty_stock": 0.0, "pkm": 50.0, "qty_sold": 240.0, "unit_price": 3500.0, "hpp_unit": 2900.0,
            "sales_amount": 840000.0, "kode_modis": "IFD01DO01501", "modis_racks": ["IFD01DO01501"],
            "modis_shelf": 1, "modis_urut": 1,
        },
        {
            "plu": "0357330", "name": "SAMPOERNA MILD 16'S", "pareto_class": "A",
            "qty_stock": 4.0, "pkm": 30.0, "qty_sold": 90.0, "unit_price": 36000.0, "hpp_unit": 33000.0,
            "sales_amount": 3240000.0, "kode_modis": "R07600002", "modis_racks": ["R07600002"],
            "modis_shelf": 2, "modis_urut": 5,
        },
        {
            "plu": "0190001", "name": "RINSO DETERJEN 770G", "pareto_class": "A",
            "qty_stock": 0.0, "pkm": 20.0, "qty_sold": 30.0, "unit_price": 24000.0, "hpp_unit": 20000.0,
            "sales_amount": 720000.0, "kode_modis": "DND01O01485", "modis_racks": ["DND01O01485"],
            "modis_shelf": 1, "modis_urut": 4,
        },
        {
            "plu": "0880001", "name": "TISU NON MODIS FLOOR", "pareto_class": "C",
            "qty_stock": 2.0, "pkm": 15.0, "qty_sold": 15.0, "unit_price": 12000.0, "hpp_unit": 9000.0,
            "sales_amount": 180000.0, "kode_modis": "", "modis_racks": [],
            "modis_shelf": 9999, "modis_urut": 9999,
        },
    ])

    orders_by_mode = {}
    results = {}
    for mode in ("DISPLAY_EMPTY_FIRST", "PARETO_PRIORITY", "MODIS_ROUTE", "VELOCITY_DESC", "ORDER_DESC"):
        pb_df, _ = calculate_pb_recommendations(df, include_all_lpp=True, sort_by=mode)
        results[mode] = pb_df
        orders_by_mode[mode] = {r["plu"]: int(r["rekomendasi_order"]) for _, r in pb_df.iterrows()}

    # 1. Angka rekomendasi_order HARUS 100% KONSISTEN di semua 5 mode sorting!
    baseline = orders_by_mode["DISPLAY_EMPTY_FIRST"]
    for mode, ord_map in orders_by_mode.items():
        assert ord_map == baseline, f"Order berubah pada mode {mode}: {ord_map} vs {baseline}"

    # 2. DISPLAY_EMPTY_FIRST: Habis di Cooler 3 Pintu (#1) -> Habis di Mie Instan (#2) -> Habis di Detergent (#3) -> Menipis
    disp_order = list(results["DISPLAY_EMPTY_FIRST"]["plu"])
    assert disp_order[0] == "0012700"  # Habis + Cooler 3 Pintu (Tier 1, Rank 1)
    assert disp_order[1] == "0060410"  # Habis + Instant Food (Tier 1, Rank 2)
    assert disp_order[2] == "0190001"  # Habis + Detergent (Tier 3)

    # 3. MODIS_ROUTE: urut alfabet kode rak -> shelf -> urut, Non-MODIS terakhir
    route_order = list(results["MODIS_ROUTE"]["plu"])
    assert route_order == ["0012700", "0190001", "0060410", "0357330", "0880001"]

    # 4. VELOCITY_DESC: Indomie (240/bln) -> Aqua (180/bln) -> Sampoerna (90/bln)
    vel_order = list(results["VELOCITY_DESC"]["plu"])
    assert vel_order[0] == "0060410"
    assert vel_order[1] == "0012700"

    # 5. ORDER_DESC: pesanan pcs terbesar di urutan pertama
    ord_desc = list(results["ORDER_DESC"]["rekomendasi_order"])
    assert ord_desc == sorted(ord_desc, reverse=True)


def test_03_negative_stock_clamp_and_physical_check_flag():
    df = pd.DataFrame([
        {
            "plu": "0012700", "name": "AQUA AIR MIN 600 ML", "pareto_class": "A",
            "qty_stock": -8.0, "pkm": 30.0, "qty_sold": 60.0, "unit_price": 4500.0, "hpp_unit": 3200.0,
            "sales_amount": 270000.0,
        },
        {
            "plu": "0012701", "name": "AQUA AIR MIN 600 ML NOL", "pareto_class": "A",
            "qty_stock": 0.0, "pkm": 30.0, "qty_sold": 60.0, "unit_price": 4500.0, "hpp_unit": 3200.0,
            "sales_amount": 270000.0,
        },
    ])
    pb_df, _ = calculate_pb_recommendations(df, include_all_lpp=True)
    by_plu = {r["plu"]: r for _, r in pb_df.iterrows()}

    # Stok -8 di-clamp ke 0 sehingga rekomendasi_order sama dengan stok 0 (tidak membengkak +8!)
    assert int(by_plu["0012700"]["rekomendasi_order"]) == int(by_plu["0012701"]["rekomendasi_order"])
    assert bool(by_plu["0012700"]["needs_physical_check"]) is True
    assert bool(by_plu["0012701"]["needs_physical_check"]) is False
    assert "minus" in str(by_plu["0012700"]["order_reason_text"]).lower()


def test_04_anti_expired_perishable_cap_and_slow_max_display_guard():
    # Perishable di rak Cooler Perishable RCP01O02241: dsv=2.0 -> max_stock dibatasi <= ceil(2 * 7) = 14 (bukan 30!)
    perish_row = {
        "plu": "1234567", "name": "CIMORY YOGURT 250ML", "pareto_class": "A",
        "qty_stock": 1.0, "pkm": 40.0, "effective_dsv": 2.0, "category_key": "MINUMAN",
        "modis_racks": ["RCP01O02241"], "max_display_override": 50,
    }
    _, _, max_p, _, _, _ = calculate_stock_health(perish_row)
    assert max_p <= 14, f"Perishable melebihi cap 7 hari: max_stock={max_p}"

    # Barang lambat dengan max_display_override=30 tapi dsv=0.3 (target 9 hari = 2.7 pcs): tidak dipaksa jadi 30!
    slow_row = {
        "plu": "2345678", "name": "OBAT LAMBAT", "pareto_class": "C",
        "qty_stock": 0.0, "pkm": 25.0, "effective_dsv": 0.3, "category_key": "GENERAL",
        "max_display_override": 30,
    }
    _, min_s, max_s, _, _, _ = calculate_stock_health(slow_row)
    assert max_s <= max(min_s, 6), f"Barang lambat tidak boleh dipaksa naik ke max_display=30 (dapat {max_s})"


def test_05_pure_hpp_used_in_pb_overrides_and_excel(isolated_db, tmp_path):
    df_p = pd.DataFrame([
        {
            "no": 1, "plu": "0012700", "name": "AQUA AIR MIN 600 ML",
            "qty_sold": 120.0, "unit_price": 5000.0, "sales_amount": 600000.0,
            "qty_stock": 2.0, "pkm": 40.0, "pareto_class": "A", "cum_pct": 100.0, "rank_no": 1,
        }
    ])
    save_period_data({
        "period_label": "Oktober 2026", "store_name": "TITAN EKSEKUTIF MART",
        "period_start": "01-10-2026", "period_end": "31-10-2026", "year": 2026, "month_no": 10,
        "period_type": "MONTHLY_FULL", "days_span": 31,
    }, df_p)
    # Simpan LPP snapshot dengan HPP murni Rp 3.000 (jauh di bawah harga jual Rp 5.000)
    save_lpp_snapshot(
        {"report_date": "2026-10-31", "store_name": "TITAN EKSEKUTIF MART", "source_filename": "LPP_OKT.xls"},
        [{
            "divisi_code": "102", "divisi_name": "MINUMAN", "plu": "0012700", "name": "AQUA AIR MIN 600 ML",
            "qty_awal": 50.0, "qty_sales": 100.0, "qty_akhir": 10.0,
            "rp_awal": 150000.0, "rp_sales_hpp": 300000.0, "rp_akhir": 30000.0,
        }],
    )

    api = JsApi()
    pb = api.get_pb_data(channel_tab="DC", use_session=False)
    assert pb["success"] is True
    it = pb["items"][0]
    assert it["hpp_unit"] == 3000.0
    assert it["cost_unit"] == 3000.0
    assert it["estimasi_biaya"] == pytest.approx(it["rekomendasi_order"] * 3000.0)

    # Override order tetap mengalikan dengan HPP (3.000), bukan harga jual (5.000)
    df_one = pd.DataFrame([it])
    ov_df, ov_m = apply_pb_order_overrides(df_one, pb["metrics"], {"0012700": 20})
    assert ov_df.iloc[0]["estimasi_biaya"] == pytest.approx(60000.0)
    assert ov_m["total_estimasi_budget"] == pytest.approx(60000.0)

    # Ekspor Excel menampilkan kolom HPP (Rp 3.000)
    out_xlsx = str(tmp_path / "pb_hpp.xlsx")
    export_pb_excel(ov_df, ov_m, out_xlsx, channel_tab="DC")
    wb = openpyxl.load_workbook(out_xlsx)
    ws = wb.active
    assert float(ws.cell(8, 16).value) == 3000.0
    assert float(ws.cell(8, 18).value) == 60000.0
    wb.close()


def test_06_weighted_dsv_outlier_spike_and_cross_month_oos(isolated_db):
    # 3 bulan penuh: Jun (30 hr, qty 30), Jul (31 hr, qty 31), Ags (31 hr, qty 155 -> spike 5x!)
    for lbl, s_d, e_d, m_no, q in [
        ("Juni 2026", "01-06-2026", "30-06-2026", 6, 30.0),
        ("Juli 2026", "01-07-2026", "31-07-2026", 7, 31.0),
        ("Agustus 2026", "01-08-2026", "31-08-2026", 8, 155.0),
    ]:
        save_period_data({
            "period_label": lbl, "store_name": "TITAN EKSEKUTIF MART",
            "period_start": s_d, "period_end": e_d, "year": 2026, "month_no": m_no,
            "period_type": "MONTHLY_FULL", "days_span": 30,  # Sengaja isi 30 untuk uji real calendar span!
        }, pd.DataFrame([{
            "no": 1, "plu": "0099999", "name": "MINYAK BORONGAN 1L",
            "qty_sold": q, "unit_price": 18000.0, "sales_amount": q * 18000.0,
            "qty_stock": 5.0, "pkm": 20.0, "pareto_class": "A", "cum_pct": 100.0, "rank_no": 1,
        }]))

    plu_map, _, _ = get_pareto_multi_period_lookup()
    info = plu_map["99999"]
    assert info["is_outlier_spike"] is True
    assert info["spike_ratio"] >= 4.5
    # Diredam di <= 1.5x median (~1.5 pcs/hr), bukan melonjak ke ~3.0 pcs/hr
    assert info["weighted_dsv"] <= 1.6

    # Habis Lintas Bulan: stok 0, lpp_qty_sold 0 di tgl 20 (di sesi LPP aktif yang memiliki penjualan produk lain) -> tetap dapat saran order dari Pareto!
    df_cross = pd.DataFrame([
        {
            "plu": "0099999", "name": "MINYAK BORONGAN 1L", "pareto_class": "C",
            "qty_stock": 0.0, "pkm": 10.0, "qty_sold": 0.0, "unit_price": 18000.0,
            "sales_amount": 0.0, "pareto_avg_qty": 30.0, "weighted_dsv": 1.0,
            "pareto_active_months": 3, "source_origin": "PARETO_LPP", "is_outlier_spike": True,
        },
        {
            "plu": "0012700", "name": "AQUA AIR MIN 600 ML", "pareto_class": "A",
            "qty_stock": 20.0, "pkm": 60.0, "qty_sold": 80.0, "unit_price": 4500.0,
            "sales_amount": 360000.0, "pareto_avg_qty": 120.0, "weighted_dsv": 4.0,
            "pareto_active_months": 3, "source_origin": "PARETO_LPP", "is_outlier_spike": False,
        },
    ])
    pb_df, _ = calculate_pb_recommendations(df_cross, include_all_lpp=True, report_date="2026-09-20")
    row = pb_df[pb_df["plu"] == "0099999"].iloc[0]
    assert bool(row["is_cross_month_oos"]) is True
    assert int(row["rekomendasi_order"]) > 0
    assert "lonjakan" in str(row["order_reason_text"]).lower()


def test_07_lpp_qty_10_col_dynamic_and_zero_lpp_snapshots_contract(isolated_db, tmp_path):
    for is_22, fname in [(False, "lpp_21.xlsx"), (True, "lpp_22.xlsx")]:
        fpath = str(tmp_path / fname)
        _write_lpp_qty_layout(fpath, "15-10-2026", [
            {"plu": "0012700", "name": "AQUA AIR MIN 600 ML", "awal": 50, "in_sup": 48, "sales": 60, "mpp": 2, "akhir": 36},
        ], layout_22=is_22)
        parsed = parse_excel_file(fpath, mode="stock")
        df_p = parsed["df"]
        assert len(df_p) == 1
        assert float(df_p.iloc[0]["qty_awal"]) == 50.0
        assert float(df_p.iloc[0]["qty_in_sup"]) == 48.0
        assert float(df_p.iloc[0]["qty_sold"]) == 60.0
        assert float(df_p.iloc[0]["qty_mpp"]) == 2.0
        assert float(df_p.iloc[0]["qty_stock"]) == 36.0

        api = JsApi()
        up = api.upload_pb_session_dialog(file_path=fpath)
        assert up["success"] is True
        # Kontrak test_f13 / v3.5.1: LPP_QTY TIDAK BOLEH menulis ke lpp_snapshots!
        assert len(get_lpp_snapshots()) == 0
        sess_df = get_pb_session_items(up["session_id"])
        assert float(sess_df.iloc[0]["qty_in_sup"]) == 48.0
        assert float(sess_df.iloc[0]["qty_mpp"]) == 2.0


def test_08_pb_settings_sku_rules_and_smart_pack(isolated_db):
    api = JsApi()
    default_cfg = get_pb_settings()
    assert default_cfg["default_pb_sort"] == "DISPLAY_EMPTY_FIRST"
    assert default_cfg["ttn_hide_bkl_default"] is True

    res = api.save_pb_settings({
        "default_pb_sort": "MODIS_ROUTE",
        "target_days_super_fast": 18,
        "smart_pack_rounding": True,
    })
    assert res["success"] is True
    reloaded = get_pb_settings()
    assert reloaded["default_pb_sort"] == "MODIS_ROUTE"
    assert reloaded["target_days_super_fast"] == 18.0
    assert reloaded["smart_pack_rounding"] is True

    # Override pack_size manual per PLU -> 12 pcs/dus + Smart Pack ON
    r_sku = api.save_pb_sku_rule("0012700", pack_size_override=12)
    assert r_sku["success"] is True
    rules = get_pb_sku_rules_map()
    assert rules["12700"]["pack_size_override"] == 12

    df = pd.DataFrame([{
        "plu": "0012700", "name": "PRODUK CUSTOM DUS", "pareto_class": "B",
        "qty_stock": 2.0, "pkm": 20.0, "qty_sold": 35.0, "unit_price": 5000.0, "sales_amount": 175000.0,
    }])
    pb_df, _ = calculate_pb_recommendations(
        df, include_all_lpp=True, pb_settings=reloaded, sku_rules_map=rules
    )
    assert int(pb_df.iloc[0]["pack_size"]) == 12
    assert int(pb_df.iloc[0]["rekomendasi_order"]) % 12 == 0


def test_09_legacy_bugfix_fast_moving_50_class_c_and_min_str():
    # Kelas C lambat (qty_sold=6 -> dsv=0.2 < 1.0) dengan stok 4 (<50% PKM 20) TIDAK BOLEH jadi FAST_MOVING_50!
    df = pd.DataFrame([{
        "plu": "0550001", "name": "BARANG LAMBAT KELAS C", "pareto_class": "C",
        "qty_stock": 4.0, "pkm": 20.0, "qty_sold": 6.0, "unit_price": 5000.0, "sales_amount": 30000.0,
    }])
    pb_df, _ = calculate_pb_recommendations(df, include_all_lpp=True)
    assert pb_df.iloc[0]["urgency_code"] != "FAST_MOVING_50"


# ==============================================================================
# PILAR 2: UI SIMPEL, KONTRAK DOM/OFFLINE, WAITFORBRIDGE FIX, & INIT_DB CACHE
# ==============================================================================


def test_10_simplified_ui_dom_contracts_and_zero_cdn():
    html_path = os.path.join(PROJECT_ROOT, "frontend", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # Zero CDN / external URLs
    assert not re.search(r'https?://', html), "Ditemukan URL eksternal di index.html!"

    # Semua elemen v3.6.0 hadir & unik
    ids = re.findall(r'\bid="([^"]+)"', html)
    dupes = {i for i in ids if ids.count(i) > 1}
    assert not dupes, f"Duplikasi ID ditemukan di index.html: {dupes}"

    for req_id in (
        "pb-sort-select", "pb-advanced-drawer", "btn-pb-toggle-advanced",
        "btn-open-pb-settings", "pb-settings-modal", "pb-reason-modal",
        "pb-reason-pack-input", "ttn-hide-bkl", "ttn-cnt-bkl",
        "btn-ttn-select-oos", "btn-ttn-clear-sel",
    ):
        assert req_id in ids, f"ID wajib v3.6.0 hilang: {req_id}"

    # 5 opsi sorting PB ada di dropdown & default DISPLAY_EMPTY_FIRST
    for opt_val in ("DISPLAY_EMPTY_FIRST", "PARETO_PRIORITY", "MODIS_ROUTE", "VELOCITY_DESC", "ORDER_DESC"):
        assert f'value="{opt_val}"' in html

    # Versi >= 3.6.0 & BASE_RUNTIME_VERSION tetap 3.4
    assert version_mod.parse_version_tuple(version_mod.APP_VERSION) >= (3, 6, 0)
    assert version_mod.BASE_RUNTIME_VERSION == "3.4"


def test_11_waitforbridge_handles_empty_api_race_condition_in_node():
    utils_path = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")
    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const listeners = {{}};
const intervals = [];
const sandbox = {{
  window: {{
    pywebview: {{ api: {{}} }}, // Race condition: objek api masih kosong!
    addEventListener: (ev, fn) => {{ listeners[ev] = listeners[ev] || []; listeners[ev].push(fn); }},
  }},
  document: {{ getElementById: () => null }},
  setInterval: (fn, ms) => {{ const id = intervals.length + 1; intervals.push({{ id, fn, cleared: false }}); return id; }},
  clearInterval: (id) => {{ const it = intervals.find(x => x.id === id); if (it) it.cleared = true; }},
  setTimeout: (fn) => {{ fn(); return 1; }},
  console,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(utils_path)}, 'utf8'), sandbox);

let calls = 0;
sandbox.waitForBridge(() => {{ calls++; }});
// 1. Tidak boleh langsung dipanggil saat api masih objek kosong {{}}!
if (calls !== 0) {{ console.error('PREMATURE_CALL'); process.exit(2); }}

// 2. Simulasikan pywebview selesai mengisi method lalu interval jalan
sandbox.window.pywebview.api.get_periods = async () => [];
intervals.forEach(it => {{ if (!it.cleared) it.fn(); }});
if (calls !== 1) {{ console.error('EXPECTED_1_CALL_GOT_' + calls); process.exit(3); }}

// 3. Jika event pywebviewready menyusul belakangan, callback tetap dipanggil HANYA 1x (idempoten)!
(listeners['pywebviewready'] || []).forEach(fn => fn());
if (calls !== 1) {{ console.error('DUPLICATE_CALL_' + calls); process.exit(4); }}
console.log('WAITFORBRIDGE_OK');
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "WAITFORBRIDGE_OK" in proc.stdout


def test_12_init_db_cache_and_set_db_path_invalidation(tmp_path):
    old_env = os.environ.get("PARETO_DB_PATH")
    try:
        db1 = str(tmp_path / "cache_1.db")
        db2 = str(tmp_path / "cache_2.db")
        set_db_path(db1)
        assert len(db_conn_mod._INITIALIZED_DB_PATHS) == 0
        init_db()
        assert os.path.abspath(db1) in db_conn_mod._INITIALIZED_DB_PATHS

        # Ganti path DB -> cache otomatis bersih & DB baru terinisialisasi
        set_db_path(db2)
        assert len(db_conn_mod._INITIALIZED_DB_PATHS) == 0
        db_conn_mod._call_init_db()
        assert os.path.abspath(db2) in db_conn_mod._INITIALIZED_DB_PATHS
    finally:
        set_db_path(old_env)


# ==============================================================================
# PILAR 3: FITUR "SEMBUNYIKAN BARANG BKL" DI TAB TTN (SARI ROTI + OVERRIDE 1-KLIK)
# ==============================================================================


def test_13_ttn_bkl_auto_only_sari_roti_and_manual_override(isolated_db):
    # Auto-detect TTN BKL HANYA Sari Roti (sesuai operasional rutin Jumat)
    assert is_ttn_bkl_item("7400600", "TITAN SARI ROTI TAWAR") is True
    assert get_ttn_bkl_supplier("7400600", "TITAN SARI ROTI SOBEK COKLAT") == "Sari Roti"

    # Barang TTN manual lainnya TIDAK boleh otomatis jadi BKL!
    for plu, nm in [
        ("7400020", "TITAN GREENFIELD FRESH MILK 1L"),
        ("7400340", "AQUA GALON 19L"),
        ("7401910", "PALETAS COCONUT PRESTIGE"),
        ("7402000", "TTN TEREA BLUE"),
        ("7400500", "TITAN TELUR AYAM NEGERI"),
        ("7400501", "TITAN BUAH MELON"),
    ]:
        assert is_ttn_bkl_item(plu, nm) is False, f"{nm} tidak boleh otomatis BKL!"

    # BKL DC (is_bkl_item) tetap mengembalikan False untuk item TTN 74*
    assert is_bkl_item("7400600", "TITAN SARI ROTI TAWAR") is False

    # Override manual 1-klik permanen di SQLite
    api = JsApi()
    assert api.set_ttn_bkl_override("7400340", True, "AQUA GALON 19L")["success"] is True
    assert api.set_ttn_bkl_override("7400600", False, "TITAN SARI ROTI TAWAR")["success"] is True
    ov_map = get_ttn_bkl_override_map()
    assert ov_map["7400340"] == 1
    assert ov_map["7400600"] == 0


def test_14_ttn_hide_bkl_export_excel_and_frontend_vm_sync(isolated_db, tmp_path):
    save_ttn_stock_records_batch([
        {"report_date": "2026-10-31", "plu": "7400600", "name": "TITAN SARI ROTI TAWAR", "qty_stock": 0, "qty_sold": 25, "unit_price": 15000, "sales_amount": 375000, "pkm": 10, "pareto_class": "A"},
        {"report_date": "2026-10-31", "plu": "7400601", "name": "TITAN SARI ROTI COKLAT", "qty_stock": 5, "qty_sold": 12, "unit_price": 6000, "sales_amount": 72000, "pkm": 8, "pareto_class": "B"},
        {"report_date": "2026-10-31", "plu": "7400500", "name": "TITAN TELUR AYAM 10S", "qty_stock": 0, "qty_sold": 30, "unit_price": 28000, "sales_amount": 840000, "pkm": 12, "pareto_class": "A"},
        {"report_date": "2026-10-31", "plu": "7400020", "name": "TITAN GREENFIELD 1L", "qty_stock": 3, "qty_sold": 8, "unit_price": 26000, "sales_amount": 208000, "pkm": 6, "pareto_class": "B"},
    ])

    api = JsApi()
    # Default backend tracking mengembalikan semua 4 item beserta tag is_ttn_bkl
    all_res = api.get_ttn_stock_tracking(report_date="2026-10-31")
    assert all_res["success"] is True
    assert len(all_res["items"]) == 4
    assert all_res["ttn_bkl_count"] == 2
    assert all_res["ttn_hide_bkl_default"] is True

    # Saat hide_bkl=True -> hanya 2 item Non-BKL (Telur & Greenfield) yang tampil
    non_bkl_res = api.get_ttn_stock_tracking(report_date="2026-10-31", hide_bkl=True)
    assert len(non_bkl_res["items"]) == 2
    assert {it["plu"] for it in non_bkl_res["items"]} == {"7400500", "7400020"}

    # Ekspor Excel dengan hide_bkl=True tidak membocorkan Sari Roti meski terlanjur dikirim di selected_plus
    out_xlsx = str(tmp_path / "ttn_non_bkl.xlsx")
    exp = api.export_ttn_stock_excel(
        report_date="2026-10-31",
        save_path=out_xlsx,
        selected_plus=["7400600", "7400500", "7400020"],
        hide_bkl=True,
    )
    assert exp["success"] is True
    assert exp["total_items"] == 2
    wb = openpyxl.load_workbook(out_xlsx)
    ws = wb.active
    full_txt = " ".join(str(c) for r in ws.iter_rows(values_only=True) for c in r if c)
    wb.close()
    assert "SARI ROTI" not in full_txt
    assert "TELUR AYAM" in full_txt
    assert "GREENFIELD" in full_txt
    assert "Barang BKL Disembunyikan" in full_txt

    # Uji runtime frontend/js/ttn.js di Node VM: toggle Sembunyikan BKL menyinkronkan KPI, Pilih Semua, & Ekspor
    ttn_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "ttn.js")
    utils_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")
    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const els = {{}};
const mk = (id) => {{
  els[id] = {{
    id, textContent: '', innerHTML: '', value: '', checked: false, className: '',
    style: {{}}, options: [], appendChild(o){{ this.options.push(o); }},
    querySelectorAll: () => [], addEventListener: () => {{}},
  }};
  return els[id];
}};
[
  'ttn-table-body','ttn-count-info','ttn-footer-total-sales','btn-ttn-export-label',
  'ttn-select-all-cb','ttn-date-select','ttn-kpi-total','ttn-kpi-in-stock','ttn-kpi-oos',
  'ttn-kpi-oos-rate','ttn-kpi-total-sub','ttn-kpi-in-stock-sub','ttn-kpi-oos-sub',
  'ttn-kpi-oos-rate-sub','ttn-kpi-rate-badge','ttn-pill-count-all','ttn-pill-count-available',
  'ttn-pill-count-oos','ttn-cnt-bkl','ttn-hide-bkl','ttn-table-quick-info','toast','toast-text'
].forEach(mk);

const calls = [];
const sandbox = {{
  window: {{
    pywebview: {{
      api: {{
        get_ttn_stock_tracking: async () => ({json.dumps(all_res)}),
        save_pb_settings: async (s) => {{ calls.push(['save_pb_settings', s]); return {{ success: true }}; }},
        set_ttn_bkl_override: async (p, b, n) => {{ calls.push(['set_ttn_bkl_override', p, b]); return {{ success: true }}; }},
        export_ttn_stock_excel: async (d, sp, sel, hb) => {{ calls.push(['export_ttn_stock_excel', sel, hb]); return {{ success: true, path: 'x.xlsx', total_items: sel.length }}; }},
      }},
    }},
    addEventListener: () => {{}},
  }},
  document: {{ getElementById: (id) => els[id] || null, addEventListener: () => {{}} }},
  Option: function(t, v) {{ return {{ text: t, value: v, selected: false }}; }},
  setTimeout: () => 1, clearTimeout: () => {{}}, setInterval: () => 1, clearInterval: () => {{}},
  console, Set, Array, Number, String, Boolean, Math, Object,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(utils_js_path)}, 'utf8'), sandbox);
vm.runInContext(fs.readFileSync({json.dumps(ttn_js_path)}, 'utf8'), sandbox);

(async () => {{
  await sandbox.loadTtnStockData('2026-10-31');
  // Karena ttn_hide_bkl_default=true, KPI harus hanya 2 SKU (Telur & Greenfield) dan auto-select OOS hanya 1 (Telur)!
  if (els['ttn-kpi-total'].textContent !== '2 SKU') {{ console.error('BAD_KPI_' + els['ttn-kpi-total'].textContent); process.exit(2); }}
  if (els['ttn-table-body'].innerHTML.includes('SARI ROTI')) {{ console.error('SARI_ROTI_LEAKED'); process.exit(3); }}
  if (els['btn-ttn-export-label'].textContent !== 'Ekspor Excel TTN (1)') {{ console.error('BAD_EXP_CNT_' + els['btn-ttn-export-label'].textContent); process.exit(4); }}

  // Pilih Semua saat BKL disembunyikan -> hanya pilih 2 item Non-BKL
  sandbox.toggleSelectAllTtn(true);
  await sandbox.exportTtnExcel();
  const expCall = calls.find(c => c[0] === 'export_ttn_stock_excel');
  if (!expCall || expCall[1].length !== 2 || expCall[2] !== true) {{ console.error('BAD_EXP_CALL_' + JSON.stringify(expCall)); process.exit(5); }}

  // Klik 1-klik override pada Greenfield jadi BKL -> langsung hilang dari daftar Non-BKL!
  await sandbox.toggleTtnItemBkl('7400020', true, 'TITAN GREENFIELD 1L');
  if (els['ttn-kpi-total'].textContent !== '1 SKU') {{ console.error('BAD_AFTER_OV_' + els['ttn-kpi-total'].textContent); process.exit(6); }}

  console.log('TTN_VM_OK');
}})();
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "TTN_VM_OK" in proc.stdout
