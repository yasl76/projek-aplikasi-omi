"""
Black-box acceptance and regression test suite for Pareto Studio v3.6.2:
- R1: TTN misclassification fixes, 4 shelf-life profiles, Auto-Jasa + 1-click override,
      status classification (JASA, DEFISIT, KOSONG_PASIF, HABIS, MENIPIS, TERSEDIA),
      KPI separation, status_filter contracts, and 0 < min_stock < safety_stock invariant.
- R2: All-months 0.65^k velocity + cross-month median outlier guard, dynamic day weights,
      spike shift, OOS zero-day cap (+35%), corrupt snapshot skip, 4-level cold-start,
      pack conversion on Saran Beli only, per-SKU/global SQLite persistence, DAYS_LEFT_ASC sort.
- R3: Frontend 12-col #ttn-table, 0 CDN, Node VM modal & preview flows, direct exportTtnExcel(),
      and Python export_ttn_stock_excel v3.6.2 format & qty_overrides.
- R4: Read-only 10-month store DB backtest (pareto_store_toko_20261227.db) and strict
      SHA-256 sterility check on local data/pareto_store.db.
"""

from __future__ import annotations

import calendar
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from html.parser import HTMLParser

import openpyxl
import pandas as pd
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import src.database as db_facade
import src.db as db_pkg
from src.api import JsApi
from src.category_engine import (
    classify_ttn_shelf_profile,
    guess_ttn_jenis_barang,
    guess_ttn_pack_size,
    is_ttn_service_item,
)
from src.database import (
    classify_stock_status,
    get_pb_settings,
    get_pb_sku_rules_map,
    get_ttn_service_override_map,
    get_ttn_stock_tracking_data,
    init_db,
    save_lpp_snapshot,
    save_pb_settings,
    save_pb_sku_rule,
    save_period_data,
    save_ttn_stock_records_batch,
    set_db_path,
    set_ttn_service_override,
    sort_ttn_items,
)
from src.db import connection as db_conn_mod

PROD_DB_PATH = os.path.join(PROJECT_ROOT, "data", "pareto_store.db")
PROD_DB_SHA256_BASELINE = "e5f506b38f2ed31a918274cc37871bd7f670674b5a7de358442645cb005cfbd3"
STORE_BACKTEST_DB = (
    r"C:\Users\Ajisu\.gemini\antigravity\brain\dab2660c-41bd-40b0-b075-6409c26b978b"
    r"\scratch\pareto_store_toko_20261227.db"
)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@pytest.fixture()
def isolated_db(tmp_path, monkeypatch):
    """Isolate SQLite in tmp_path via monkeypatch + set_db_path so data/pareto_store.db stays untouched."""
    db_file = str(tmp_path / "test_v362.db")
    old_env = os.environ.get("PARETO_DB_PATH")
    monkeypatch.setattr(db_conn_mod, "DB_PATH", db_file)
    monkeypatch.setattr(db_facade, "DB_PATH", db_file, raising=False)
    monkeypatch.setattr(db_pkg, "DB_PATH", db_file, raising=False)
    set_db_path(db_file)
    init_db()
    try:
        yield db_file
    finally:
        set_db_path(old_env)


def _seed_full_month(year: int, month_no: int, label: str, rows: list[dict], period_type: str = "MONTHLY_FULL"):
    last_day = calendar.monthrange(year, month_no)[1]
    period_start = f"01-{month_no:02d}-{year}"
    period_end = f"{last_day:02d}-{month_no:02d}-{year}"
    formatted = []
    for idx, r in enumerate(rows, start=1):
        qty_sold = float(r.get("qty_sold", 0.0))
        unit_price = float(r.get("unit_price", 10000.0))
        sales_amount = float(r.get("sales_amount", qty_sold * unit_price))
        formatted.append({
            "no": idx,
            "plu": r["plu"],
            "name": r["name"],
            "qty_sold": qty_sold,
            "unit_price": unit_price,
            "sales_amount": sales_amount,
            "qty_stock": float(r.get("qty_stock", 0.0)),
            "pkm": float(r.get("pkm", 10.0)),
            "pareto_class": r.get("pareto_class", "B"),
            "cum_pct": float(r.get("cum_pct", 50.0)),
            "rank_no": idx,
        })
    save_period_data(
        {
            "period_label": label,
            "store_name": "TITAN EKSEKUTIF MART",
            "period_start": period_start,
            "period_end": period_end,
            "year": year,
            "month_no": month_no,
            "period_type": period_type,
            "days_span": last_day,
        },
        pd.DataFrame(formatted),
    )


def _seed_ttn_day(report_date: str, rows: list[dict]):
    records = []
    for r in rows:
        sold = float(r.get("qty_sold", 0.0))
        price = float(r.get("unit_price", 10000.0))
        records.append({
            "report_date": report_date,
            "plu": r["plu"],
            "name": r["name"],
            "qty_stock": float(r.get("qty_stock", 0.0)),
            "qty_sold": sold,
            "unit_price": price,
            "sales_amount": float(r.get("sales_amount", sold * price)),
            "pkm": float(r.get("pkm", 10.0)),
            "pareto_class": r.get("pareto_class", "B"),
            "divisi_code": r.get("divisi_code", ""),
        })
    save_ttn_stock_records_batch(records)


def _seed_lpp_day(report_date: str, rows: list[dict]):
    lpp_rows = []
    for r in rows:
        lpp_rows.append({
            "divisi_code": r.get("divisi_code", "550"),
            "divisi_name": "FREE PLU",
            "plu": r["plu"],
            "name": r["name"],
            "qty_awal": float(r.get("qty_awal", 0.0)),
            "qty_in_sup": float(r.get("qty_in_sup", 0.0)),
            "qty_sales": float(r.get("qty_sold", 0.0)),
            "qty_akhir": float(r.get("qty_stock", 0.0)),
            "rp_awal": 0.0,
            "rp_sales_hpp": 0.0,
            "rp_akhir": 0.0,
        })
    save_lpp_snapshot(
        {
            "report_date": report_date,
            "store_name": "TITAN EKSEKUTIF MART",
            "source_filename": f"LPP_{report_date}.xls",
        },
        lpp_rows,
    )


class _TtnTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_ttn_table = False
        self.table_depth = 0
        self.in_thead = False
        self.th_texts: list[str] = []
        self._cur_th: list[str] | None = None
        self.all_ids: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if "id" in attr_map:
            self.all_ids.append(attr_map["id"])
        if tag == "table" and attr_map.get("id") == "ttn-table":
            self.in_ttn_table = True
            self.table_depth = 1
            return
        if self.in_ttn_table:
            if tag == "table":
                self.table_depth += 1
            elif tag == "thead" and self.table_depth == 1:
                self.in_thead = True
            elif tag == "th" and self.in_thead:
                self._cur_th = []

    def handle_endtag(self, tag):
        if self.in_ttn_table:
            if tag == "th" and self._cur_th is not None:
                self.th_texts.append("".join(self._cur_th).strip())
                self._cur_th = None
            elif tag == "thead" and self.table_depth == 1:
                self.in_thead = False
            elif tag == "table":
                self.table_depth -= 1
                if self.table_depth == 0:
                    self.in_ttn_table = False

    def handle_data(self, data):
        if self._cur_th is not None:
            self._cur_th.append(data)


# ==============================================================================
# R1: MISCLASSIFICATION FIXES, SHELF PROFILES, AUTO-JASA, STATUS & INVARIANTS
# ==============================================================================


@pytest.mark.parametrize(
    "name,expected_jenis",
    [
        ("TITAN PALETAS BANANA NUTELLA", "Snack"),
        ("TITAN PALETAS WATERMELON LIME", "Snack"),
        ("TITAN PALETAS STRAWBERRY KIWI", "Snack"),
        ("TITAN PALETAS MANGO STRAWBERRY", "Snack"),
        ("TITAN PALETAS ORANGE", "Snack"),
        ("TITAN PALETAS CHOCOLATE", "Snack"),
        ("TTN AYAM NANAS SREEYA 450G", "Snack"),
        ("TITAN PROTAPE", "ATK / Lainnya"),
        ("TITAN TELUR AYAM 10S", "Buah & Fresh"),
    ],
)
def test_r1_01_misclassification_fixes(name, expected_jenis):
    assert guess_ttn_jenis_barang(name) == expected_jenis


@pytest.mark.parametrize(
    "name,is_service,expected_profile",
    [
        ("TITAN ES BATU", False, "JASA"),
        ("TITAN AIR PANAS", False, "JASA"),
        ("TITAN TOP UP E-MONEY 20RB", False, "JASA"),
        ("TITAN TOP UP E-MONEY 50RB", False, "JASA"),
        ("TITAN TOP UP E-MONEY 100RB", False, "JASA"),
        ("TITAN TOP UP E-MONEY 200RB", False, "JASA"),
        ("TITAN PRISTINE 600 ML", True, "JASA"),
        ("TITAN MELON HIJAU (Potong)", False, "BUAH_POTONG"),
        ("TITAN PEPAYA (Potong)", False, "BUAH_POTONG"),
        ("TITAN NANAS MADU (Potong) 300gr", False, "BUAH_POTONG"),
        ("TITAN SALAD BUAH", False, "BUAH_POTONG"),
        ("TITAN PISANG CAVENDISH", False, "BUAH_UTUH"),
        ("TITAN SEMANGKA MERAH", False, "BUAH_UTUH"),
        ("TITAN BAWANG MERAH 100g", False, "BUAH_UTUH"),
        ("TITAN CABE RAWIT MERAH 100g", False, "BUAH_UTUH"),
        ("TITAN TOMAT", False, "BUAH_UTUH"),
        ("TITAN TIMUN 450g", False, "BUAH_UTUH"),
        ("TITAN PALETAS WATERMELON LIME", False, "REGULER"),
        ("TITAN PROTAPE", False, "REGULER"),
        ("TTN AYAM NANAS SREEYA 450G", False, "REGULER"),
        ("TITAN TELUR AYAM 10S", False, "REGULER"),
        ("TITAN GREENFIELD FRESH MILK", False, "REGULER"),
        ("TITAN PRISTINE 600 ML", False, "REGULER"),
        ("TTN TEREA BLUE", False, "REGULER"),
        ("TITAN BEER DRAFT", False, "REGULER"),
    ],
)
def test_r1_02_shelf_profiles(name, is_service, expected_profile):
    assert classify_ttn_shelf_profile(plu="7400001", name=name, is_service=is_service) == expected_profile


def test_r1_03_auto_jasa_and_1click_override_persistence(isolated_db):
    for jname in (
        "TITAN ES BATU",
        "TITAN AIR PANAS",
        "TITAN TOP UP E-MONEY 20RB",
        "TITAN TOP UP E-MONEY 50RB",
        "TITAN TOP UP E-MONEY 100RB",
        "TITAN TOP UP E-MONEY 200RB",
    ):
        assert is_ttn_service_item("7401000", jname) is True
    assert is_ttn_service_item("7401010", "TITAN PRISTINE 600 ML") is False

    _seed_ttn_day("2026-11-15", [
        {"plu": "7401060", "name": "TITAN ES BATU", "qty_stock": -79, "qty_sold": 26},
        {"plu": "7401000", "name": "TITAN AIR PANAS", "qty_stock": -54, "qty_sold": 24},
        {"plu": "7401140", "name": "TITAN TOP UP E-MONEY 20RB", "qty_stock": 99, "qty_sold": 0},
        {"plu": "7401010", "name": "TITAN PRISTINE 600 ML", "qty_stock": 2, "qty_sold": 20},
    ])

    res0 = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    by_plu0 = {it["plu"]: it for it in res0["items"]}
    assert by_plu0["7401060"]["is_ttn_service"] is True
    assert by_plu0["7401060"]["ttn_service_source"] == "AUTO"
    assert by_plu0["7401060"]["stock_status_simple"] == "JASA"
    assert by_plu0["7401010"]["is_ttn_service"] is False
    assert by_plu0["7401010"]["ttn_service_source"] == "NONE"

    api = JsApi()
    # Force Air Panas to Non-Jasa (0)
    r_off = api.set_ttn_service_override("7401000", False, "TITAN AIR PANAS")
    assert r_off["success"] is True
    assert r_off["is_ttn_service"] is False

    # Force Pristine to Jasa (1)
    r_on = api.set_ttn_service_override("7401010", True, "TITAN PRISTINE 600 ML")
    assert r_on["success"] is True
    assert r_on["is_ttn_service"] is True

    ov_map = get_ttn_service_override_map()
    assert ov_map["7401000"] == 0
    assert ov_map["7401010"] == 1

    res1 = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    by_plu1 = {it["plu"]: it for it in res1["items"]}
    assert by_plu1["7401000"]["is_ttn_service"] is False
    assert by_plu1["7401000"]["ttn_service_source"] == "CUSTOM"
    assert by_plu1["7401000"]["stock_status_simple"] == "DEFISIT"
    assert by_plu1["7401010"]["is_ttn_service"] is True
    assert by_plu1["7401010"]["ttn_service_source"] == "CUSTOM"
    assert by_plu1["7401010"]["stock_status_simple"] == "JASA"

    # Reset Air Panas back to AUTO (NULL)
    r_rst = set_ttn_service_override("7401000", None)
    assert r_rst is True
    res2 = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    by_plu2 = {it["plu"]: it for it in res2["items"]}
    assert by_plu2["7401000"]["is_ttn_service"] is True
    assert by_plu2["7401000"]["ttn_service_source"] == "AUTO"


def test_r1_04_status_classification_kpis_filters_modes_and_invariants(isolated_db):
    # Seed 2 full months (Sep, Oct 2026) so historical velocities & DEAD detection are populated
    pareto_rows = [
        {"plu": "7400101", "name": "TITAN TELUR DEFISIT", "qty_sold": 60},          # 2/day -> REGULER min=6, safe=14
        {"plu": "7400102", "name": "TITAN PRISTINE 600 ML", "qty_sold": 90},        # 3/day -> REGULER min=9, safe=21
        {"plu": "7400103", "name": "TITAN GREENFIELD FRESH MILK", "qty_sold": 60},  # 2/day -> REGULER min=6, safe=14
        {"plu": "7400104", "name": "TITAN SHIN RAMYUN", "qty_sold": 30},            # 1/day -> REGULER min=3, safe=7
        {"plu": "7400105", "name": "TITAN PISANG CAVENDISH", "qty_sold": 60},       # 2/day -> BUAH_UTUH min=4, safe=10
        {"plu": "7400106", "name": "TITAN MELON HIJAU (Potong)", "qty_sold": 60},   # 2/day -> BUAH_POTONG min=2, safe=4
        {"plu": "7400107", "name": "TITAN LAMBAT ITEM", "qty_sold": 3},             # 3/mo -> SLOW: min=1, safe=2
        {"plu": "7400108", "name": "TITAN MATI PASIF", "qty_sold": 0},              # 0/mo -> DEAD: 0/0
    ]
    _seed_full_month(2026, 9, "September 2026", pareto_rows)
    _seed_full_month(2026, 10, "Oktober 2026", pareto_rows)

    _seed_ttn_day("2026-11-15", [
        {"plu": "7401060", "name": "TITAN ES BATU", "qty_stock": -10, "qty_sold": 20},
        {"plu": "7400101", "name": "TITAN TELUR DEFISIT", "qty_stock": -2, "qty_sold": 30},
        {"plu": "7400102", "name": "TITAN PRISTINE 600 ML", "qty_stock": 0, "qty_sold": 45},
        {"plu": "7400103", "name": "TITAN GREENFIELD FRESH MILK", "qty_stock": 2, "qty_sold": 30},
        {"plu": "7400104", "name": "TITAN SHIN RAMYUN", "qty_stock": 50, "qty_sold": 15},
        {"plu": "7400105", "name": "TITAN PISANG CAVENDISH", "qty_stock": 3, "qty_sold": 30},
        {"plu": "7400106", "name": "TITAN MELON HIJAU (Potong)", "qty_stock": 1, "qty_sold": 30},
        {"plu": "7400107", "name": "TITAN LAMBAT ITEM", "qty_stock": 1, "qty_sold": 1},
        {"plu": "7400108", "name": "TITAN MATI PASIF", "qty_stock": 0, "qty_sold": 0},
    ])

    res = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    assert res["success"] is True
    assert res["ttn_stock_mode"] == "AUTO"
    by_plu = {it["plu"]: it for it in res["items"]}

    # Status contracts
    assert by_plu["7401060"]["stock_status_simple"] == "JASA"
    assert by_plu["7400101"]["stock_status_simple"] == "DEFISIT"
    assert by_plu["7400101"]["is_oos"] is True
    assert by_plu["7400101"]["is_deficit"] is True
    assert by_plu["7400102"]["stock_status_simple"] == "HABIS"
    assert by_plu["7400102"]["is_oos"] is True
    assert by_plu["7400103"]["stock_status_simple"] == "MENIPIS"
    assert by_plu["7400103"]["is_low_stock"] is True
    assert by_plu["7400104"]["stock_status_simple"] == "TERSEDIA"
    assert by_plu["7400105"]["shelf_profile"] == "BUAH_UTUH"
    assert by_plu["7400106"]["shelf_profile"] == "BUAH_POTONG"
    assert by_plu["7400107"]["velocity_tier"] == "SLOW"
    assert by_plu["7400107"]["min_stock"] == 1
    assert by_plu["7400107"]["safety_stock"] == 2
    assert by_plu["7400108"]["velocity_tier"] == "DEAD"
    assert by_plu["7400108"]["stock_status_simple"] == "KOSONG_PASIF"
    assert by_plu["7400108"]["is_passive_empty"] is True
    assert by_plu["7400108"]["is_oos"] is False
    assert by_plu["7400108"]["min_stock"] == 0
    assert by_plu["7400108"]["safety_stock"] == 0

    # Hard invariant 0 < min_stock < safety_stock for all non-JASA non-DEAD physical SKUs
    for it in res["items"]:
        if not it["is_ttn_service"] and it["velocity_tier"] != "DEAD":
            assert 0 < it["min_stock"] < it["safety_stock"], f"Invariant failed for {it['plu']}: {it}"

    # KPI physical vs Jasa & Kosong Pasif separation
    kpi = res["kpi"]
    assert kpi["service_sku"] == 1
    assert kpi["passive_oos_sku"] == 1
    assert kpi["deficit_sku"] == 1
    assert kpi["oos_sku"] == 2          # HABIS (7400102) + DEFISIT (7400101)
    assert kpi["low_stock_sku"] == 4     # 7400103, 7400105, 7400106, 7400107
    assert kpi["safe_stock_sku"] == 1    # 7400104
    assert kpi["in_stock_sku"] == 5
    assert kpi["total_sku"] == 8         # Physical only (excludes JASA)
    assert kpi["oos_rate_pct"] == pytest.approx(round(2 / 8 * 100.0, 2))

    # status_filter contracts
    f_avail = get_ttn_stock_tracking_data(report_date="2026-11-15", status_filter="AVAILABLE", hide_service=False)
    assert {it["plu"] for it in f_avail["items"]} == {"7400104"}

    f_menipis = get_ttn_stock_tracking_data(report_date="2026-11-15", status_filter="MENIPIS", hide_service=False)
    assert {it["plu"] for it in f_menipis["items"]} == {"7400103", "7400105", "7400106", "7400107"}

    f_oos = get_ttn_stock_tracking_data(report_date="2026-11-15", status_filter="OOS", hide_service=False)
    assert {it["plu"] for it in f_oos["items"]} == {"7400101", "7400102"}

    f_hide_svc = get_ttn_stock_tracking_data(report_date="2026-11-15", status_filter="ALL", hide_service=True)
    assert "7401060" not in {it["plu"] for it in f_hide_svc["items"]}

    # Partial and full pb_sku_rules overrides preserve 0 < min_stock < safety_stock
    save_pb_sku_rule("7400104", min_display_override=5)
    save_pb_sku_rule("7400103", max_display_override=12)
    save_pb_sku_rule("7400105", min_display_override=8, max_display_override=8)
    res_ov = {
        it["plu"]: it
        for it in get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)["items"]
    }
    assert res_ov["7400104"]["min_stock"] == 5 and res_ov["7400104"]["safety_stock"] >= 6
    assert res_ov["7400103"]["safety_stock"] == 12 and 1 <= res_ov["7400103"]["min_stock"] <= 11
    assert res_ov["7400105"]["min_stock"] == 8 and res_ov["7400105"]["safety_stock"] == 9
    assert res_ov["7400104"]["has_custom_stock_rule"] is True

    # MANUAL mode uses ttn_low_stock_threshold for min_stock while preserving 0 < min < safety
    save_pb_settings({"ttn_stock_mode": "MANUAL", "ttn_low_stock_threshold": 4})
    res_man = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    assert res_man["ttn_stock_mode"] == "MANUAL"
    for it in res_man["items"]:
        if it["is_ttn_service"]:
            assert it["stock_status_simple"] == "JASA"
            assert it["min_stock"] == 0 and it["safety_stock"] == 0
        else:
            assert it["min_stock"] == 4
            assert it["safety_stock"] > 4

    # Legacy classify_stock_status signature/output untouched
    assert classify_stock_status(5)["status"] == "AVAILABLE"
    assert classify_stock_status(0)["substatus"] == "ZERO_STOCK"
    assert classify_stock_status(-2)["substatus"] == "DEFICIT"


def test_r1_05_manual_mode_enforces_low_thresh_over_sku_override(isolated_db):
    """Regression: MANUAL mode enforces min_stock == low_thresh and 0 < min < safety even with pb_sku_rules."""
    _seed_full_month(2026, 10, "Oktober 2026", [
        {"plu": "7400201", "name": "TITAN MANUAL OVR HIGH", "qty_sold": 60},
        {"plu": "7400202", "name": "TITAN MANUAL OVR LOW", "qty_sold": 60},
    ])
    _seed_ttn_day("2026-11-15", [
        {"plu": "7400201", "name": "TITAN MANUAL OVR HIGH", "qty_stock": 3, "qty_sold": 30},
        {"plu": "7400202", "name": "TITAN MANUAL OVR LOW", "qty_stock": 2, "qty_sold": 30},
    ])
    save_pb_sku_rule("7400201", min_display_override=10, max_display_override=12)
    save_pb_sku_rule("7400202", min_display_override=9, max_display_override=3)
    save_pb_settings({"ttn_stock_mode": "MANUAL", "ttn_low_stock_threshold": 4})

    res = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    assert res["ttn_stock_mode"] == "MANUAL"
    by_plu = {it["plu"]: it for it in res["items"]}
    for plu in ("7400201", "7400202"):
        it = by_plu[plu]
        assert it["min_stock"] == 4, f"{plu} min_stock={it['min_stock']} != 4 in MANUAL mode"
        assert 0 < it["min_stock"] < it["safety_stock"]


# ==============================================================================
# R2: ALL-MONTHS 0.65^k VELOCITY, OUTLIER GUARD, DAY WEIGHTS, OOS CAP, COLD-START
# ==============================================================================


def test_r2_01_all_months_decay_and_median_outlier_guard(isolated_db):
    # 5 full months (Jul..Nov 2026): Sep spikes to 10/day while other 4 months are 1/day.
    # Median active DSV = 1.0 -> Sep (>2.5x) clamped to 2.0x median = 2.0.
    months = [
        (2026, 7, "Juli 2026", 31.0),
        (2026, 8, "Agustus 2026", 31.0),
        (2026, 9, "September 2026", 300.0),  # 10/day spike
        (2026, 10, "Oktober 2026", 31.0),
        (2026, 11, "November 2026", 30.0),
    ]
    for y, m, lbl, q in months:
        rows = [{"plu": "7402001", "name": "TITAN REGULER SPIKE", "qty_sold": q}]
        # Also test item absent from Sep-Nov (present only in Jul & Aug at 2.0/day)
        if m in (7, 8):
            rows.append({"plu": "7402002", "name": "TITAN ABSEN LAMA", "qty_sold": 62.0})
        _seed_full_month(y, m, lbl, rows)

    # Target date 2026-12-01 (day 1) with qty_sold=0, qty_stock=10 -> check hist_velocity_daily
    _seed_ttn_day("2026-12-01", [
        {"plu": "7402001", "name": "TITAN REGULER SPIKE", "qty_stock": 10, "qty_sold": 0},
        {"plu": "7402002", "name": "TITAN ABSEN LAMA", "qty_stock": 0, "qty_sold": 0},
    ])

    res = get_ttn_stock_tracking_data(report_date="2026-12-01", hide_service=False)
    by_plu = {it["plu"]: it for it in res["items"]}

    # Newest-to-oldest clamped DSVs: [1.0 (Nov), 1.0 (Oct), 2.0 (Sep clamped), 1.0 (Aug), 1.0 (Jul)]
    clamped = [1.0, 1.0, 2.0, 1.0, 1.0]
    weights = [0.65 ** k for k in range(5)]
    expected_hist = sum(w * v for w, v in zip(weights, clamped)) / sum(weights)
    assert by_plu["7402001"]["hist_velocity_daily"] == pytest.approx(expected_hist, abs=0.01)

    # Item absent in Sep-Nov retains ~2.0/day from its recorded months starting k=0 at Aug
    assert by_plu["7402002"]["hist_velocity_daily"] == pytest.approx(2.0, abs=0.01)
    assert by_plu["7402002"]["velocity_daily"] == pytest.approx(2.0, abs=0.01)


def test_r2_02_dynamic_day_weights_spike_shift_oos_cap_and_corrupt_skip(isolated_db):
    # Hist velocity = 2.0/day
    _seed_full_month(2026, 9, "September 2026", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_sold": 60.0}])
    _seed_full_month(2026, 10, "Oktober 2026", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_sold": 62.0}])

    # 1. Early month (day 3): 0.20 * mtd + 0.80 * hist
    _seed_ttn_day("2026-11-03", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 10, "qty_sold": 12}])
    # mtd = 12 / 3 = 4.0, hist = 2.0 -> 0.20*4 + 0.80*2 = 2.40 (spike shift requires day >= 7)
    r_d3 = {it["plu"]: it for it in get_ttn_stock_tracking_data(report_date="2026-11-03")["items"]}["7403001"]
    assert r_d3["velocity_daily"] == pytest.approx(2.4, abs=0.02)

    # 2. Corrupt all-zero snapshot on 2026-11-08 (>20 rows, all qty_stock==0) must be skipped!
    corrupt_rows = [
        {"plu": f"7408{i:03d}", "name": f"TITAN CORRUPT {i}", "qty_stock": 0, "qty_sold": 0}
        for i in range(25)
    ]
    _seed_ttn_day("2026-11-08", corrupt_rows)

    # 3. Mid month (day 10): normal (mtd=2.5 <= 1.5*2) -> 0.40 * mtd + 0.60 * hist
    _seed_ttn_day("2026-11-10", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 10, "qty_sold": 25}])
    r_d10_norm = {it["plu"]: it for it in get_ttn_stock_tracking_data(report_date="2026-11-10")["items"]}["7403001"]
    assert r_d10_norm["velocity_daily"] == pytest.approx(0.40 * 2.5 + 0.60 * 2.0, abs=0.02)
    assert r_d10_norm["oos_snap_count"] == 0  # Corrupt 2026-11-08 was ignored

    # 4. Mid month spike (day 10, mtd=6.0 > 1.5*2.0) -> 0.75 * mtd + 0.25 * hist
    _seed_ttn_day("2026-11-10", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 10, "qty_sold": 60}])
    r_d10_spk = {it["plu"]: it for it in get_ttn_stock_tracking_data(report_date="2026-11-10")["items"]}["7403001"]
    assert r_d10_spk["velocity_daily"] == pytest.approx(0.75 * 6.0 + 0.25 * 2.0, abs=0.02)

    # 5. Late month (day 20): 2 out of 4 valid snapshots OOS (qty_stock <= 0) -> oos_adj_factor capped at 1.35!
    # Reset 2026-11-10 to normal so no spike shift: sold=20 on day 20 -> raw mtd=1.0, adj mtd=1.35
    _seed_ttn_day("2026-11-03", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 0, "qty_sold": 5}])
    _seed_ttn_day("2026-11-10", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 0, "qty_sold": 10}])
    _seed_ttn_day("2026-11-15", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 8, "qty_sold": 15}])
    _seed_ttn_day("2026-11-20", [{"plu": "7403001", "name": "TITAN WEIGHT TEST", "qty_stock": 5, "qty_sold": 20}])
    r_d20 = {it["plu"]: it for it in get_ttn_stock_tracking_data(report_date="2026-11-20")["items"]}["7403001"]
    assert r_d20["snap_count"] == 4
    assert r_d20["oos_snap_count"] == 2
    assert r_d20["oos_adj_factor"] == pytest.approx(1.35, abs=0.01)
    assert r_d20["mtd_velocity_daily"] == pytest.approx(1.35, abs=0.02)
    assert r_d20["velocity_daily"] == pytest.approx(0.60 * 1.35 + 0.40 * 2.0, abs=0.02)


def test_r2_03_cold_start_4_levels_and_existing_dead_guard(isolated_db):
    # Prior month (Oct 2026) has existing dead SKU 7409901 (qty_sold=0)
    _seed_full_month(2026, 10, "Oktober 2026", [
        {"plu": "7409901", "name": "TITAN PARETO MATI", "qty_sold": 0.0},
    ])

    # Month snapshots in Nov 2026: 10, 15, 20
    _seed_ttn_day("2026-11-10", [
        {"plu": "7409911", "name": "TITAN BARU LVL1", "qty_stock": 8, "qty_sold": 10},
        {"plu": "7409914", "name": "TITAN BARU LVL3", "qty_stock": 10, "qty_sold": 5},
        {"plu": "7409901", "name": "TITAN PARETO MATI", "qty_stock": 0, "qty_sold": 0},
    ])
    _seed_ttn_day("2026-11-15", [
        {"plu": "7409911", "name": "TITAN BARU LVL1", "qty_stock": 6, "qty_sold": 15},
        {"plu": "7409912", "name": "TITAN BARU LVL2 SOLD", "qty_stock": 5, "qty_sold": 6},
        {"plu": "7409913", "name": "TITAN BARU LVL2 ZERO", "qty_stock": 10, "qty_sold": 0},
        {"plu": "7409914", "name": "TITAN BARU LVL3", "qty_stock": 8, "qty_sold": 8},
        {"plu": "7409915", "name": "TITAN BARU LVL4", "qty_stock": 4, "qty_sold": 0},
        {"plu": "7409901", "name": "TITAN PARETO MATI", "qty_stock": 0, "qty_sold": 0},
    ])
    _seed_ttn_day("2026-11-20", [
        {"plu": "7409911", "name": "TITAN BARU LVL1", "qty_stock": 5, "qty_sold": 20},
        {"plu": "7409912", "name": "TITAN BARU LVL2 SOLD", "qty_stock": 4, "qty_sold": 12},
        {"plu": "7409913", "name": "TITAN BARU LVL2 ZERO", "qty_stock": 7, "qty_sold": 7},
        {"plu": "7409914", "name": "TITAN BARU LVL3", "qty_stock": 6, "qty_sold": 10},
        {"plu": "7409915", "name": "TITAN BARU LVL4", "qty_stock": 4, "qty_sold": 0},
        {"plu": "7409901", "name": "TITAN PARETO MATI", "qty_stock": 0, "qty_sold": 0},
    ])
    # LPP snapshot on 2026-11-20 giving qty_awal > 0 ONLY for 7409911 (Level 1)
    _seed_lpp_day("2026-11-20", [
        {"plu": "7409911", "name": "TITAN BARU LVL1", "qty_awal": 10, "qty_stock": 5, "qty_sold": 20},
        {"plu": "7409912", "name": "TITAN BARU LVL2 SOLD", "qty_awal": 0, "qty_stock": 4, "qty_sold": 12},
        {"plu": "7409913", "name": "TITAN BARU LVL2 ZERO", "qty_awal": 0, "qty_stock": 7, "qty_sold": 7},
        {"plu": "7409914", "name": "TITAN BARU LVL3", "qty_awal": 0, "qty_stock": 6, "qty_sold": 10},
        {"plu": "7409915", "name": "TITAN BARU LVL4", "qty_awal": 0, "qty_stock": 4, "qty_sold": 0},
        {"plu": "7409901", "name": "TITAN PARETO MATI", "qty_awal": 0, "qty_stock": 0, "qty_sold": 0},
    ])

    res = get_ttn_stock_tracking_data(report_date="2026-11-20", hide_service=False)
    by_plu = {it["plu"]: it for it in res["items"]}

    # Level 1: qty_awal > 0 -> full d_cal = 20 days
    assert by_plu["7409911"]["cold_start_level"] == 1
    assert by_plu["7409911"]["active_days"] == pytest.approx(20.0)
    assert by_plu["7409911"]["is_new_estimate"] is False

    # Level 2 (first_seen_sold > 0): prev_snap=Nov 10 (age_max=10), first_seen=Nov 15 (age_min=6) -> midpoint 8.0
    assert by_plu["7409912"]["cold_start_level"] == 2
    assert by_plu["7409912"]["active_days"] == pytest.approx(8.0)
    assert by_plu["7409912"]["is_new_estimate"] is False

    # Level 2 (first_seen_sold == 0): age_min=6 -> first_seen+1 = 7.0
    assert by_plu["7409913"]["cold_start_level"] == 2
    assert by_plu["7409913"]["active_days"] == pytest.approx(7.0)

    # Level 3 (no prev_snap before Nov 10): half-month estimate d_cal / 2 = 10.0
    assert by_plu["7409914"]["cold_start_level"] == 3
    assert by_plu["7409914"]["active_days"] == pytest.approx(10.0)
    assert by_plu["7409914"]["is_new_item"] is True
    assert by_plu["7409914"]["is_new_estimate"] is True

    # Level 4 (sold == 0 & active_days <= 14): NOT dead, min=1, safety=2 -> stock 4 is TERSEDIA
    assert by_plu["7409915"]["cold_start_level"] == 4
    assert by_plu["7409915"]["velocity_tier"] == "NEW"
    assert by_plu["7409915"]["min_stock"] == 1
    assert by_plu["7409915"]["safety_stock"] == 2
    assert by_plu["7409915"]["stock_status_simple"] == "TERSEDIA"

    # Existing Pareto zero-sales SKU must NOT be treated as new
    assert by_plu["7409901"]["cold_start_level"] == 0
    assert by_plu["7409901"]["is_new_item"] is False
    assert by_plu["7409901"]["velocity_tier"] == "DEAD"
    assert by_plu["7409901"]["stock_status_simple"] == "KOSONG_PASIF"


@pytest.mark.parametrize(
    "name,expected_pack",
    [
        ("TITAN SPRITE ZERO 250ML", (12, "dus")),
        ("TITAN PRISTINE 600 ML", (24, "dus")),
        ("TITAN COLA ZERO 250ML", (24, "dus")),
        ("TITAN GREENFIELD FRESH MILK", (12, "dus")),
        ("TITAN GREENFIELD JERSEY MILK", (12, "dus")),
        ("TTN TEREA OASIS PEARL", (5, "pack")),
        ("TTN TEREA BLUE", (10, "slop")),
        ("TTN TEREA PURPLE WAVE", (10, "slop")),
        ("TITAN PALETAS CHOCOLATE", (13, "box")),
        ("TITAN SHIN RAMYUN", (5, "pack")),
        ("TITAN HAPPY DENT", (15, "box")),
        ("TITAN AQUA GALON 19L", (1, "pcs")),
        ("TITAN PISANG CAVENDISH", (1, "pcs")),
    ],
)
def test_r2_04_guess_ttn_pack_size(name, expected_pack):
    assert guess_ttn_pack_size(name) == expected_pack


def test_r2_05_pack_conversion_settings_and_days_left_sort(isolated_db):
    _seed_full_month(2026, 10, "Oktober 2026", [
        {"plu": "7401010", "name": "TITAN PRISTINE 600 ML", "qty_sold": 120.0},          # 4/day -> min 12, safety 28
        {"plu": "7401360", "name": "TTN TEREA BLUE", "qty_sold": 30.0},                   # 1/day -> min 3, safety 7
        {"plu": "7401900", "name": "TITAN PALETAS CHOCOLATE", "qty_sold": 60.0},          # 2/day -> min 6, safety 14
    ])
    _seed_ttn_day("2026-11-15", [
        {"plu": "7401010", "name": "TITAN PRISTINE 600 ML", "qty_stock": 2, "qty_sold": 60},      # MENIPIS, days_left=0.5
        {"plu": "7401360", "name": "TTN TEREA BLUE", "qty_stock": 5, "qty_sold": 15},             # TERSEDIA (<safety 7), days_left=5.0
        {"plu": "7401900", "name": "TITAN PALETAS CHOCOLATE", "qty_stock": 0, "qty_sold": 30},    # HABIS, days_left=0
        {"plu": "7401060", "name": "TITAN ES BATU", "qty_stock": -5, "qty_sold": 10},             # JASA
    ])

    res = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)
    by_plu = {it["plu"]: it for it in res["items"]}

    # Pristine: Min & Safety in pcs, Saran Beli converted to dus (24 pcs/dus)
    pristine = by_plu["7401010"]
    assert pristine["min_stock"] >= 10
    assert pristine["safety_stock"] > pristine["min_stock"]
    assert pristine["pack_size"] == 24
    assert pristine["pack_unit"] == "dus"
    assert pristine["saran_beli_pcs"] == pristine["safety_stock"] - 2
    assert pristine["saran_beli_packs"] >= 1
    assert "dus" in pristine["saran_beli_label"]

    # Terea Blue is TERSEDIA (> min_stock) but below safety_stock: saran_beli_pcs == 0, gap_to_safety_pcs > 0
    terea = by_plu["7401360"]
    assert terea["stock_status_simple"] == "TERSEDIA"
    assert terea["saran_beli_pcs"] == 0
    assert terea["saran_beli_packs"] == 0
    assert terea["gap_to_safety_pcs"] == terea["safety_stock"] - 5

    # Per-SKU pack override (e.g. 6 pcs/pack)
    save_pb_sku_rule("7401010", pack_size_override=6)
    res_ov = {it["plu"]: it for it in get_ttn_stock_tracking_data(report_date="2026-11-15")["items"]}
    assert res_ov["7401010"]["pack_size"] == 6
    assert res_ov["7401010"]["pack_size_override"] == 6

    # Global pb_settings persistence
    api = JsApi()
    s_res = api.save_pb_settings({
        "ttn_stock_mode": "AUTO",
        "ttn_safety_days": 9,
        "ttn_lead_days": 3,
        "ttn_fruit_safety_days": 6,
        "ttn_hide_service_default": False,
        "ttn_default_sort": "DAYS_LEFT_ASC",
    })
    assert s_res["success"] is True
    cfg = get_pb_settings()
    assert cfg["ttn_safety_days"] == 9.0
    assert cfg["ttn_lead_days"] == 3.0
    assert cfg["ttn_fruit_safety_days"] == 6.0
    assert cfg["ttn_hide_service_default"] is False
    assert cfg["ttn_default_sort"] == "DAYS_LEFT_ASC"

    # DAYS_LEFT_ASC sorting: HABIS (7401900) -> MENIPIS (7401010, ~0.5d) -> TERSEDIA (7401360, ~5.0d) -> JASA (7401060)
    sorted_plus = [it["plu"] for it in sort_ttn_items(res["items"], "DAYS_LEFT_ASC", stock_mode="AUTO")]
    assert sorted_plus == ["7401900", "7401010", "7401360", "7401060"]


# ==============================================================================
# R3: FRONTEND 12-COL TABLE, 0 CDN, NODE VM MODALS & EXCEL EXPORT
# ==============================================================================


def test_r3_01_frontend_12col_0cdn_and_node_vm_modals(isolated_db):
    html_path = os.path.join(PROJECT_ROOT, "frontend", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # 0 external CDN URLs (only www.w3.org SVG namespaces allowed if any)
    urls = re.findall(r"https?://[^\s'\"<>]+", html)
    assert all("w3.org" in u for u in urls), f"External URLs found in index.html: {urls}"
    for js_file in os.listdir(os.path.join(PROJECT_ROOT, "frontend", "js")):
        if js_file.endswith(".js"):
            with open(os.path.join(PROJECT_ROOT, "frontend", "js", js_file), "r", encoding="utf-8") as jf:
                js_urls = re.findall(r"https?://[^\s'\"<>]+", jf.read())
            assert all("w3.org" in u for u in js_urls), f"External URLs found in {js_file}: {js_urls}"

    parser = _TtnTableParser()
    parser.feed(html)
    assert len(parser.th_texts) == 12, f"#ttn-table must stay 12 columns, got {len(parser.th_texts)}: {parser.th_texts}"
    assert len(parser.all_ids) == len(set(parser.all_ids)), "Duplicate DOM IDs found in index.html"

    for req_id in (
        "ttn-stock-mode-select",
        "ttn-hide-service",
        "ttn-cnt-service",
        "ttn-stock-rule-modal",
        "ttn-rule-min-input",
        "ttn-rule-safety-input",
        "ttn-rule-pack-input",
        "ttn-global-safety-days-input",
        "ttn-global-lead-days-input",
        "ttn-global-fruit-safety-days-input",
        "ttn-export-preview-modal",
        "btn-ttn-export",
    ):
        assert req_id in parser.all_ids, f"Missing required v3.6.2 DOM ID: {req_id}"
    assert 'value="DAYS_LEFT_ASC"' in html
    assert re.search(r'id="btn-ttn-export"[^>]*onclick="openTtnExportPreviewModal\(\)"', html)

    # Seed representative data for Node VM
    _seed_full_month(2026, 10, "Oktober 2026", [
        {"plu": "7401010", "name": "TITAN PRISTINE 600 ML", "qty_sold": 120.0},
        {"plu": "7401360", "name": "TTN TEREA BLUE", "qty_sold": 30.0},
        {"plu": "7401900", "name": "TITAN PALETAS CHOCOLATE", "qty_sold": 60.0},
    ])
    _seed_ttn_day("2026-11-15", [
        {"plu": "7401060", "name": "TITAN ES BATU", "qty_stock": -5, "qty_sold": 10},
        {"plu": "7401900", "name": "TITAN PALETAS CHOCOLATE", "qty_stock": 0, "qty_sold": 30},
        {"plu": "7401010", "name": "TITAN PRISTINE 600 ML", "qty_stock": 2, "qty_sold": 60},
        {"plu": "7401360", "name": "TTN TEREA BLUE", "qty_stock": 5, "qty_sold": 15},
    ])
    payload = get_ttn_stock_tracking_data(report_date="2026-11-15", hide_service=False)

    utils_js = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")
    ttn_js = os.path.join(PROJECT_ROOT, "frontend", "js", "ttn.js")

    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const els = {{}};
const mk = (id) => {{
  const cls = new Set();
  els[id] = {{
    id, textContent: '', innerHTML: '', value: '', checked: false, disabled: false, className: '',
    style: {{}}, options: [], appendChild(o){{ this.options.push(o); }},
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    querySelectorAll: () => ['ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos'].map(k => els[k]).filter(Boolean),
    addEventListener: () => {{}},
  }};
  return els[id];
}};
[
  'ttn-table-body','ttn-count-info','ttn-footer-total-sales','btn-ttn-export-label','btn-ttn-export',
  'ttn-select-all-cb','ttn-date-select','ttn-kpi-total','ttn-kpi-in-stock','ttn-kpi-menipis',
  'ttn-kpi-oos','ttn-kpi-oos-rate','ttn-kpi-total-sub','ttn-kpi-in-stock-sub','ttn-kpi-menipis-sub',
  'ttn-kpi-oos-sub','ttn-kpi-oos-rate-sub','ttn-kpi-rate-badge','ttn-status-pills',
  'ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos',
  'ttn-pill-count-all','ttn-pill-count-available','ttn-pill-count-menipis','ttn-pill-count-oos',
  'ttn-low-threshold-input','ttn-sort-select','ttn-stock-mode-select','ttn-hide-service','ttn-cnt-service',
  'ttn-cnt-bkl','ttn-hide-bkl','ttn-table-quick-info','toast','toast-text',
  'ttn-stock-rule-modal','ttn-rule-modal-title','ttn-rule-modal-sub','ttn-rule-profile-badge','ttn-rule-reason-text',
  'ttn-rule-stats-grid','ttn-rule-pack-hint','ttn-rule-min-input','ttn-rule-safety-input','ttn-rule-pack-input',
  'ttn-global-safety-days-input','ttn-global-lead-days-input','ttn-global-fruit-safety-days-input',
  'ttn-export-preview-modal','ttn-preview-sub','ttn-preview-summary','ttn-preview-table-body'
].forEach(mk);

const rowCheckboxes = new Map();
const calls = [];
const sandbox = {{
  window: {{
    pywebview: {{
      api: {{
        get_ttn_stock_tracking: async () => ({json.dumps(payload)}),
        save_pb_settings: async (s) => {{ calls.push(['save_pb_settings', s]); return {{ success: true }}; }},
        save_pb_sku_rule: async (plu, pack, minD, maxD) => {{ calls.push(['save_pb_sku_rule', plu, pack, minD, maxD]); return {{ success: true }}; }},
        set_ttn_service_override: async (plu, isSvc, nm) => {{ calls.push(['set_ttn_service_override', plu, isSvc, nm]); return {{ success: true, plu, is_ttn_service: isSvc }}; }},
        export_ttn_stock_excel: async (d, sp, sel, hb, sb, hs, qov) => {{ calls.push(['export_ttn_stock_excel', sel, hb, sb, hs, qov]); return {{ success: true, path: 'x.xlsx', total_items: sel.length }}; }},
      }},
    }},
    addEventListener: () => {{}},
  }},
  document: {{
    getElementById: (id) => els[id] || null,
    querySelectorAll: (sel) => {{
      if (sel === '.ttn-row-cb' || sel === '#ttn-table .ttn-row-cb') return Array.from(rowCheckboxes.values());
      return [];
    }},
    addEventListener: () => {{}},
  }},
  Option: function(t, v) {{ return {{ text: t, value: v, selected: false }}; }},
  setTimeout: () => 1, clearTimeout: () => {{}}, setInterval: () => 1, clearInterval: () => {{}},
  console, Set, Array, Number, String, Boolean, Math, Object,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(utils_js)}, 'utf8'), sandbox);
vm.runInContext(fs.readFileSync({json.dumps(ttn_js)}, 'utf8'), sandbox);

const syncMockCheckboxes = () => {{
  rowCheckboxes.clear();
  const reCb = /data-plu="([^"]+)"/g;
  let m;
  while ((m = reCb.exec(els['ttn-table-body'].innerHTML)) !== null) {{
    const plu = m[1];
    rowCheckboxes.set(plu, {{ dataset: {{ plu }}, getAttribute: (k) => k === 'data-plu' ? plu : null, checked: true }});
  }}
}};

(async () => {{
  await sandbox.loadTtnStockData('2026-11-15');
  syncMockCheckboxes();

  // Check rendered rows have 12 <td> cells each
  const rows = els['ttn-table-body'].innerHTML.match(/<tr[\\s\\S]*?<\\/tr>/g) || [];
  if (rows.length !== 3) throw new Error('HIDE_SERVICE_DEFAULT_ROWS: ' + rows.length);
  for (const r of rows) {{
    const tdCount = (r.match(/<td\\b/g) || []).length;
    if (tdCount !== 12) throw new Error('TD_COUNT_NOT_12: ' + tdCount);
  }}
  if (els['ttn-table-body'].innerHTML.includes('7401060')) throw new Error('JASA_NOT_HIDDEN_BY_DEFAULT');

  // Toggle hide_service off -> Jasa row appears with Jasa (Unlimited)
  sandbox.onTtnHideServiceChange(false);
  if (!els['ttn-table-body'].innerHTML.includes('7401060')) throw new Error('JASA_NOT_SHOWN');
  if (!els['ttn-table-body'].innerHTML.includes('Jasa (Unlimited)')) throw new Error('JASA_SUBROW_MISSING');
  sandbox.onTtnHideServiceChange(true);

  // Switch mode AUTO -> MANUAL -> AUTO
  await sandbox.onTtnStockModeChange('MANUAL');
  if (els['ttn-low-threshold-input'].disabled !== false) throw new Error('MANUAL_SHOULD_ENABLE_THRESHOLD');
  await sandbox.onTtnStockModeChange('AUTO');
  if (els['ttn-low-threshold-input'].disabled !== true) throw new Error('AUTO_SHOULD_DISABLE_THRESHOLD');

  // Open Stock Rule Modal, save 3 overrides, reset to auto, save global settings
  sandbox.openTtnStockRuleModal('7401010');
  const ruleModalOpen = els['ttn-stock-rule-modal'].style.display === 'flex' || els['ttn-stock-rule-modal'].classList.contains('show');
  if (!ruleModalOpen) throw new Error('RULE_MODAL_NOT_OPEN');
  els['ttn-rule-min-input'].value = '10';
  els['ttn-rule-safety-input'].value = '25';
  els['ttn-rule-pack-input'].value = '12';
  await sandbox.saveTtnStockRuleOverride();
  const skuCall = calls.find(c => c[0] === 'save_pb_sku_rule');
  if (!skuCall || skuCall[1] !== '7401010' || skuCall[2] !== 12 || skuCall[3] !== 10 || skuCall[4] !== 25) {{
    throw new Error('SAVE_SKU_RULE_ARGS: ' + JSON.stringify(skuCall));
  }}
  // Re-open modal before reset since saveTtnStockRuleOverride() closes it and clears active PLU
  sandbox.openTtnStockRuleModal('7401010');
  await sandbox.resetTtnStockRuleOverride();
  const rstCall = calls.find(c => c[0] === 'save_pb_sku_rule' && c[2] === null && c[3] === null && c[4] === null);
  if (!rstCall) throw new Error('RESET_SKU_RULE_NOT_CALLED');

  els['ttn-global-safety-days-input'].value = '8';
  els['ttn-global-lead-days-input'].value = '2';
  els['ttn-global-fruit-safety-days-input'].value = '5';
  await sandbox.saveTtnGlobalSettings();
  const glbCall = calls.find(c => c[0] === 'save_pb_settings' && c[1].ttn_safety_days === 8);
  if (!glbCall) throw new Error('SAVE_GLOBAL_TTN_NOT_CALLED');

  // Select 2 items (7401900 & 7401010), open export preview modal, edit Qty Belanja on 7401010,
  // remove 7401900 via X -> verify 7401010 qty edit survives AND 7401900 checkbox is unchecked!
  sandbox.selectAllMenipisTtn(); // selects 7401010
  sandbox.toggleTtnRowCheckbox('7401900', true);
  syncMockCheckboxes();
  sandbox.openTtnExportPreviewModal();
  const previewModalOpen = els['ttn-export-preview-modal'].style.display === 'flex' || els['ttn-export-preview-modal'].classList.contains('show');
  if (!previewModalOpen) throw new Error('PREVIEW_MODAL_NOT_OPEN');

  sandbox.onTtnPreviewQtyInput('7401010', '48');
  sandbox.removeTtnPreviewItem('7401900');
  if (!els['ttn-preview-table-body'].innerHTML.includes('value="48"')) throw new Error('QTY_DRAFT_LOST_ON_REMOVE');
  if (rowCheckboxes.get('7401900').checked !== false) throw new Error('ROW_CB_NOT_UNCHECKED_ON_REMOVE');

  await sandbox.confirmTtnExportExcel();
  const confirmExp = calls.find(c => c[0] === 'export_ttn_stock_excel');
  if (!confirmExp) throw new Error('CONFIRM_EXPORT_NOT_CALLED');
  if (confirmExp[4] !== true) throw new Error('HIDE_SERVICE_FLAG_MISMATCH: ' + confirmExp[4]);
  if (!confirmExp[5] || String(confirmExp[5]['7401010']) !== '48') {{
    throw new Error('QTY_OVERRIDES_MISMATCH: ' + JSON.stringify(confirmExp[5]));
  }}

  // Direct call to exportTtnExcel() still works without modal
  calls.length = 0;
  await sandbox.exportTtnExcel();
  const directExp = calls.find(c => c[0] === 'export_ttn_stock_excel');
  if (!directExp) throw new Error('DIRECT_EXPORT_FAILED');

  console.log('V362_NODE_VM_OK');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "V362_NODE_VM_OK" in proc.stdout


def test_r3_02_excel_export_v362_columns_hide_service_and_qty_overrides(isolated_db, tmp_path):
    _seed_full_month(2026, 10, "Oktober 2026", [
        {"plu": "7400501", "name": "TITAN TELUR DEFISIT", "qty_sold": 60.0},
        {"plu": "7400502", "name": "TITAN PRISTINE 600 ML", "qty_sold": 90.0},
        {"plu": "7400503", "name": "TITAN GREENFIELD FRESH MILK", "qty_sold": 60.0},
        {"plu": "7400504", "name": "TITAN SHIN RAMYUN", "qty_sold": 30.0},
        {"plu": "7400505", "name": "TITAN MATI PASIF", "qty_sold": 0.0},
    ])
    _seed_ttn_day("2026-11-15", [
        {"plu": "7401060", "name": "TITAN ES BATU", "qty_stock": -10, "qty_sold": 20},
        {"plu": "7400501", "name": "TITAN TELUR DEFISIT", "qty_stock": -2, "qty_sold": 30},
        {"plu": "7400502", "name": "TITAN PRISTINE 600 ML", "qty_stock": 0, "qty_sold": 45},
        {"plu": "7400503", "name": "TITAN GREENFIELD FRESH MILK", "qty_stock": 2, "qty_sold": 30},
        {"plu": "7400504", "name": "TITAN SHIN RAMYUN", "qty_stock": 50, "qty_sold": 15},
        {"plu": "7400505", "name": "TITAN MATI PASIF", "qty_stock": 0, "qty_sold": 0},
    ])

    api = JsApi()
    out_hidden = str(tmp_path / "ttn_v362_hide_svc.xlsx")
    exp = api.export_ttn_stock_excel(
        report_date="2026-11-15",
        save_path=out_hidden,
        hide_bkl=True,
        hide_service=True,
        qty_overrides={"7400503": "12"},
    )
    assert exp["success"] is True
    assert exp["total_items"] == 5  # Excludes JASA

    wb = openpyxl.load_workbook(out_hidden)
    ws = wb.active
    try:
        headers = [ws.cell(row=7, column=c).value for c in range(1, 18)]
        assert headers == [
            "No", "Kode PLU", "Nama Barang TTN", "Jenis Barang", "Kelas",
            "Status Stok", "Sisa Stok", "Min Stok", "Safety Stock",
            "Saran Beli (Pcs)", "Saran Beli (Kemasan)", "Qty Terjual", "PKM",
            "Harga Satuan (Rp)", "Total Omset (Rp)", "Qty Belanja (Isian)", "Realisasi / Catatan",
        ]
        rows_by_plu = {}
        for r in range(8, 13):
            plu = str(ws.cell(row=r, column=2).value)
            rows_by_plu[plu] = {
                "status": ws.cell(row=r, column=6).value,
                "min_stok": ws.cell(row=r, column=8).value,
                "safety": ws.cell(row=r, column=9).value,
                "saran_pcs": ws.cell(row=r, column=10).value,
                "saran_pack": ws.cell(row=r, column=11).value,
                "qty_beli": ws.cell(row=r, column=16).value,
            }
        assert "7401060" not in rows_by_plu
        assert rows_by_plu["7400501"]["status"] == "CEK BPB"
        assert rows_by_plu["7400502"]["status"] == "HABIS (OOS)"
        assert rows_by_plu["7400503"]["status"] == "MENIPIS"
        assert rows_by_plu["7400504"]["status"] == "TERSEDIA"
        assert rows_by_plu["7400505"]["status"] == "KOSONG PASIF"
        assert int(rows_by_plu["7400503"]["qty_beli"]) == 12
        assert rows_by_plu["7400502"]["qty_beli"] in (None, "")
        assert int(rows_by_plu["7400502"]["min_stok"]) > 0
        assert int(rows_by_plu["7400502"]["safety"]) > int(rows_by_plu["7400502"]["min_stok"])
        assert int(rows_by_plu["7400502"]["saran_pcs"]) > 0
        assert "dus" in str(rows_by_plu["7400502"]["saran_pack"])
    finally:
        wb.close()

    # Legacy direct call with hide_service=False, qty_overrides=None includes JASA and leaves Qty Belanja blank
    out_all = str(tmp_path / "ttn_v362_with_svc.xlsx")
    exp2 = api.export_ttn_stock_excel(
        report_date="2026-11-15",
        save_path=out_all,
        hide_bkl=True,
        hide_service=False,
        qty_overrides=None,
    )
    assert exp2["success"] is True
    assert exp2["total_items"] == 6
    wb2 = openpyxl.load_workbook(out_all)
    ws2 = wb2.active
    try:
        statuses = {str(ws2.cell(row=r, column=2).value): ws2.cell(row=r, column=6).value for r in range(8, 14)}
        assert statuses["7401060"] == "JASA (UNLIMITED)"
        assert all(ws2.cell(row=r, column=16).value in (None, "") for r in range(8, 14))
    finally:
        wb2.close()


def test_r3_03_plu_attribute_escaping_and_manual_mode_preview_refresh(isolated_db):
    """Regression: double-quote/ampersand/quote PLU escaping & AUTO->MANUAL preview Saran Beli/Qty Belanja refresh."""
    utils_js = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")
    ttn_js = os.path.join(PROJECT_ROOT, "frontend", "js", "ttn.js")

    payload = {
        "success": True,
        "dates": ["2026-11-15"],
        "selected_date": "2026-11-15",
        "ttn_hide_bkl_default": False,
        "ttn_hide_service_default": True,
        "ttn_stock_mode": "AUTO",
        "ttn_low_stock_threshold": 5,
        "ttn_default_sort": "STATUS_URGENCY",
        "ttn_safety_days": 7,
        "ttn_lead_days": 2,
        "ttn_fruit_safety_days": 5,
        "items": [
            {
                "plu": "74'01\"A&B",
                "name": "TITAN \"SPECIAL\" & <SKU>",
                "qty_stock": 3,
                "qty_sold": 2,
                "unit_price": 10000,
                "sales_amount": 20000,
                "pkm": 5,
                "pareto_class": "B",
                "ttn_jenis": "Snack",
                "is_ttn_bkl": False,
                "is_ttn_service": False,
                "velocity_tier": "SLOW",
                "velocity_daily": 0.1,
                "min_stock": 1,
                "safety_stock": 2,
                "saran_beli_pcs": 0,
                "gap_to_safety_pcs": 0,
                "pack_size": 1,
                "pack_unit": "pcs",
                "stock_status_simple": "TERSEDIA",
                "status": "AVAILABLE",
                "is_oos": False,
                "is_low_stock": False,
                "history": [],
            }
        ],
    }

    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const els = {{}};
const mk = (id) => {{
  const cls = new Set();
  els[id] = {{
    id, textContent: '', innerHTML: '', value: '', checked: false, disabled: false, className: '',
    style: {{}}, options: [], appendChild(o){{ this.options.push(o); }},
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    querySelectorAll: () => [], addEventListener: () => {{}},
  }};
  return els[id];
}};
[
  'ttn-table-body','ttn-count-info','ttn-footer-total-sales','btn-ttn-export-label','btn-ttn-export',
  'ttn-select-all-cb','ttn-date-select','ttn-kpi-total','ttn-kpi-in-stock','ttn-kpi-menipis',
  'ttn-kpi-oos','ttn-kpi-oos-rate','ttn-kpi-total-sub','ttn-kpi-in-stock-sub','ttn-kpi-menipis-sub',
  'ttn-kpi-oos-sub','ttn-kpi-oos-rate-sub','ttn-kpi-rate-badge','ttn-status-pills',
  'ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos',
  'ttn-pill-count-all','ttn-pill-count-available','ttn-pill-count-menipis','ttn-pill-count-oos',
  'ttn-low-threshold-input','ttn-sort-select','ttn-stock-mode-select','ttn-hide-service','ttn-cnt-service',
  'ttn-cnt-bkl','ttn-hide-bkl','ttn-table-quick-info','toast','toast-text',
  'ttn-export-preview-modal','ttn-preview-sub','ttn-preview-summary','ttn-preview-table-body'
].forEach(mk);

const sandbox = {{
  window: {{
    pywebview: {{
      api: {{
        get_ttn_stock_tracking: async () => ({json.dumps(payload)}),
        save_pb_settings: async () => ({{ success: true }}),
      }},
    }},
    addEventListener: () => {{}},
  }},
  document: {{ getElementById: (id) => els[id] || null, querySelectorAll: () => [], addEventListener: () => {{}} }},
  Option: function(t, v) {{ return {{ text: t, value: v, selected: false }}; }},
  setTimeout: () => 1, clearTimeout: () => {{}}, setInterval: () => 1, clearInterval: () => {{}},
  console, Set, Array, Number, String, Boolean, Math, Object,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(utils_js)}, 'utf8'), sandbox);
vm.runInContext(fs.readFileSync({json.dumps(ttn_js)}, 'utf8'), sandbox);

(async () => {{
  await sandbox.loadTtnStockData('2026-11-15');
  const tbodyHtml = els['ttn-table-body'].innerHTML;

  // 1. PLU with quotes/ampersand must NOT break out of HTML attribute delimiters
  const badAttr = tbodyHtml.match(/(?:onclick|onchange)="[^"]*74\\\\?'01"A/);
  if (badAttr) throw new Error('UNESCAPED_DOUBLE_QUOTE_IN_ATTR: ' + badAttr[0]);
  if (!tbodyHtml.includes('74&#39;01&quot;A&amp;B') && !tbodyHtml.includes("74'01&quot;A&amp;B")) {{
    throw new Error('ESCAPED_PLU_TEXT_MISSING: ' + tbodyHtml);
  }}
  if (!tbodyHtml.includes('&lt;SKU&gt;')) throw new Error('ESCAPED_NAME_HTML_MISSING');

  // 2. Switch AUTO -> MANUAL (threshold=5): stock 3 becomes MENIPIS with safety >= 6 -> Saran Beli >= 3
  sandbox.onTtnLowThresholdChange('5');
  sandbox.onTtnStockModeChange('MANUAL');
  sandbox.selectAllMenipisTtn();
  sandbox.openTtnExportPreviewModal();
  const prevHtml = els['ttn-preview-table-body'].innerHTML;
  const qtyMatch = prevHtml.match(/class="ttn-preview-qty-input"[^>]*value="(\\d+)"/);
  if (!qtyMatch || Number(qtyMatch[1]) < 3) {{
    throw new Error('MANUAL_PREVIEW_QTY_NOT_UPDATED: ' + prevHtml);
  }}
  if (!prevHtml.includes('pcs</div>') && !prevHtml.includes('pcs</span>')) {{
    throw new Error('MANUAL_PREVIEW_SARAN_MISSING: ' + prevHtml);
  }}

  console.log('R3_03_REGRESSION_OK');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "R3_03_REGRESSION_OK" in proc.stdout


# ==============================================================================
# R4: READ-ONLY 10-MONTH STORE DB BACKTEST & STERILITY VERIFICATION
# ==============================================================================


def test_r4_01_readonly_10month_store_backtest(tmp_path, monkeypatch):
    if not os.path.exists(STORE_BACKTEST_DB):
        pytest.skip(f"Store backtest DB not available: {STORE_BACKTEST_DB}")

    store_sha_before = _sha256_file(STORE_BACKTEST_DB)
    prod_sha_before = _sha256_file(PROD_DB_PATH)
    assert prod_sha_before == PROD_DB_SHA256_BASELINE

    # 1. Strictly read-only URI inspection directly on pareto_store_toko_20261227.db
    ro_conn = sqlite3.connect(f"file:{STORE_BACKTEST_DB}?mode=ro", uri=True)
    try:
        cur = ro_conn.cursor()
        cur.execute("SELECT COUNT(*) FROM periods WHERE period_type = 'MONTHLY_FULL'")
        full_months = cur.fetchone()[0]
        assert full_months >= 10
        cur.execute("SELECT MAX(report_date) FROM ttn_stock_history")
        latest_date = cur.fetchone()[0]
        assert latest_date == "2026-12-26"
    finally:
        ro_conn.close()

    # 2. Run full v3.6.2 tracking engine against an isolated tmp_path copy (never mutating source DB)
    copy_db = str(tmp_path / "ro_store_copy.db")
    shutil.copy2(STORE_BACKTEST_DB, copy_db)
    old_env = os.environ.get("PARETO_DB_PATH")
    monkeypatch.setattr(db_conn_mod, "DB_PATH", copy_db)
    monkeypatch.setattr(db_facade, "DB_PATH", copy_db, raising=False)
    monkeypatch.setattr(db_pkg, "DB_PATH", copy_db, raising=False)
    set_db_path(copy_db)
    init_db()
    try:
        res = get_ttn_stock_tracking_data(report_date="2026-12-26", hide_bkl=False, hide_service=False)
        assert res["success"] is True
        items = res["items"]
        by_name = {it["name"]: it for it in items}

        # 6 Jasa SKUs auto-detected and excluded from OOS / Menipis
        jasa_items = [it for it in items if it["is_ttn_service"]]
        assert len(jasa_items) == 6
        assert {it["stock_status_simple"] for it in jasa_items} == {"JASA"}
        assert res["kpi"]["service_sku"] == 6

        # Misclassification fixes verified on real store SKUs
        assert by_name["TITAN PROTAPE"]["ttn_jenis"] == "ATK / Lainnya"
        assert by_name["TITAN PROTAPE"]["shelf_profile"] == "REGULER"
        assert by_name["TTN AYAM NANAS SREEYA 450G"]["ttn_jenis"] == "Snack"
        assert by_name["TTN AYAM NANAS SREEYA 450G"]["shelf_profile"] == "REGULER"
        paletas = [it for it in items if "PALETAS" in it["name"].upper()]
        assert len(paletas) == 10
        assert all(it["ttn_jenis"] == "Snack" and it["shelf_profile"] == "REGULER" for it in paletas)

        # Invariant 0 < min_stock < safety_stock holds for 100% of active/slow/new physical SKUs
        for it in items:
            if not it["is_ttn_service"] and it["velocity_tier"] != "DEAD":
                assert 0 < it["min_stock"] < it["safety_stock"], (
                    f"Store backtest invariant failed for {it['plu']} {it['name']}: "
                    f"min={it['min_stock']} safety={it['safety_stock']} tier={it['velocity_tier']}"
                )

        # December cold-start SKUs (qty_awal == 0) must NOT be misclassified as DEAD
        for dec_name in (
            "TITAN BEER DRAFT",
            "TITAN BAWANG MERAH 100g",
            "TITAN CABE RAWIT MERAH 100g",
            "TITAN TOMAT",
            "TITAN TIMUN 450g",
        ):
            assert dec_name in by_name
            assert by_name[dec_name]["velocity_tier"] != "DEAD", f"{dec_name} misclassified as DEAD"
            assert by_name[dec_name]["cold_start_level"] > 0

        # TITAN MINYAK KITA 2L (7401660) has qty_awal=30.0 in Dec LPP & 0 sales over 26 days -> Level 1 DEAD
        mk2l = by_name["TITAN MINYAK KITA 2L"]
        assert mk2l["cold_start_level"] == 1
        assert mk2l["velocity_tier"] == "DEAD"
        assert mk2l["min_stock"] == 0 and mk2l["safety_stock"] == 0

        # Pack conversion checks on real store SKUs
        assert by_name["TITAN PRISTINE 600 ML"]["pack_size"] == 24
        assert by_name["TITAN GREENFIELD FRESH MILK"]["pack_size"] == 12
        assert by_name["TTN TEREA BLUE"]["pack_size"] == 10
        assert by_name["TTN TEREA OASIS PEARL"]["pack_size"] == 5
        assert by_name["TITAN PALETAS CHOCOLATE"]["pack_size"] == 13
        assert by_name["TITAN SHIN RAMYUN"]["pack_size"] == 5
        assert by_name["TITAN HAPPY DENT"]["pack_size"] == 15
    finally:
        set_db_path(old_env)

    assert _sha256_file(STORE_BACKTEST_DB) == store_sha_before
    assert _sha256_file(PROD_DB_PATH) == PROD_DB_SHA256_BASELINE


def test_r4_02_local_pareto_store_db_sha256_untouched():
    assert os.path.exists(PROD_DB_PATH)
    assert _sha256_file(PROD_DB_PATH) == PROD_DB_SHA256_BASELINE
