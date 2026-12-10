"""
Suite Pengujian Komprehensif Pareto Studio v3.5.2:
1. Zero-Break Facade exports (src.database, src.parser, src.pb_engine, src.api),
   paritas 49 method JsApi, dan sinkronisasi versi 3.5.2 / runtime 3.4.
2. Persistensi E2E checklist "Sudah Di-PB" (pb_checked_items) di DB SQLite terisolasi
   dan melalui JsApi (session_key, checked_items, upsert idempoten, uncheck, reset,
   dan isolasi bersih saat unggah sesi LPP baru).
3. Struktur frontend modular (4 CSS + planogram.js), kemurnian offline (0 CDN),
   label sidebar "Mode Offline (DB Lokal)", kontrak 9 kolom #pb-table, serta uji
   perilaku runtime di Node.js VM (planogram.js, pb.js, app.js).
4. Bukti LIVE Hot-Patch (tanpa mock) terhadap dist/Pareto_Update_v3.5.2.zip:
   upgrade 3.5.1 -> 3.5.2 via apply_patch_zip, isolasi subproses Python dengan
   main._OverrideSrcMetaFinder yang membuktikan seluruh sub-paket (src.version,
   src.db.connection, src.parsers.lpp_parser, src.pb.stock_health,
   src.api_modules.pb_api, src.api) termuat dari app_override/active/src,
   serta rollback bersih kembali ke 3.5.1.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import sqlite3
import subprocess
import sys
import zipfile
from html.parser import HTMLParser

import openpyxl
import pandas as pd
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import build_exe
import main as app_main
from build_patch import build_patch
import src.api as api_facade
import src.api_modules as api_modules_pkg
import src.database as db_facade
import src.db as db_pkg
import src.parser as parser_facade
import src.parsers as parsers_pkg
import src.pb as pb_pkg
import src.pb_engine as pb_facade
import src.version as version_mod
from src.api import JsApi
from src.database import (
    delete_pb_session,
    get_connection,
    get_pb_checked_items,
    init_db,
    reset_pb_checked_items,
    save_pb_session,
    save_period_data,
    set_db_path,
    set_pb_checked_item,
)
from src.updater import (
    PATCH_FORMAT_ID,
    apply_patch_zip,
    compute_file_sha256,
    get_pending_boot_path,
    get_update_status,
    mark_boot_healthy,
    rollback_last_patch,
    validate_patch_zip,
)

ACTUAL_PATCH_ZIP = os.path.join(PROJECT_ROOT, "dist", f"Pareto_Update_v{version_mod.APP_VERSION}.zip")

EXPECTED_JSAPI_METHODS = {
    "__init__",
    "_enrich_pareto_row",
    "_get_active_window",
    "_import_single_pareto_file",
    "_prepare_pb_dataframe_and_context",
    "_resolve_open_file_path",
    "_resolve_open_file_paths",
    "_resolve_save_file_path",
    "_sync_lpp_by_divisi_everywhere",
    "check_unclassified_items",
    "clear_pb_session",
    "delete_period_by_id",
    "export_pareto_excel",
    "export_pb_excel",
    "export_planogram_audit_excel",
    "export_recap_excel",
    "export_ttn_stock_excel",
    "get_active_pb_session_info",
    "get_app_update_info",
    "get_available_years",
    "get_custom_categories",
    "get_db_info",
    "get_item_trend",
    "get_lpp_snapshots",
    "get_modis_summary",
    "get_multi_period_recap",
    "get_pb_checked_items",
    "get_pb_data",
    "get_period_data",
    "get_periods",
    "get_planogram_audit",
    "get_standard_categories",
    "get_top_flop_pareto_data",
    "get_ttn_stock_tracking",
    "import_daily_pareto_dialog",
    "install_patch_dialog",
    "reset_pb_checked_items",
    "restart_application",
    "rollback_app_update",
    "save_custom_categories",
    "save_custom_categories_batch",
    "save_custom_category",
    "search_trend_items",
    "set_pb_checked_item",
    "set_window",
    "upload_excel_dialog",
    "upload_lpp_divisi_dialog",
    "upload_modis_dialog",
    "upload_pb_session_dialog",
}


def _write_lpp_qty_xlsx(path: str, report_date_dmy: str, rows_data: list[dict]) -> None:
    """Menulis file LPP_QTY (.xlsx) valid mengikuti layout Crystal Reports POS OMI."""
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
        ws.cell(rx, 6, r.get("awal", 10))
        ws.cell(rx, 14, r.get("sales", 0))
        ws.cell(rx, 22, r.get("akhir", 0))
    wb.save(path)
    wb.close()


@pytest.fixture()
def isolated_db(tmp_path):
    """Mengisolasi database SQLite di tmp_path agar data/pareto_store.db tidak pernah tersentuh."""
    db_file = str(tmp_path / "test_v352.db")
    old_env = os.environ.get("PARETO_DB_PATH")
    set_db_path(db_file)
    init_db()
    try:
        yield db_file
    finally:
        set_db_path(old_env)


# ==============================================================================
# 1. ZERO-BREAK FACADE EXPORTS, JSAPI 49-METHOD PARITY & VERSION SYNC
# ==============================================================================


def test_01_version_sync_and_release_notes():
    assert version_mod.parse_version_tuple(version_mod.APP_VERSION) >= (3, 5, 2)
    assert version_mod.BASE_RUNTIME_VERSION == "3.4"
    assert app_main.BASE_APP_VERSION == version_mod.APP_VERSION
    assert app_main.BASE_RUNTIME_VERSION == "3.4"
    assert "Sudah Di-PB" in version_mod.APP_RELEASE_NOTES
    assert "Mode Offline" in version_mod.APP_RELEASE_NOTES


def test_02_zero_break_facade_exports_and_jsapi_49_methods():
    # src.database -> src.db parity
    for sym in db_pkg.__all__:
        assert hasattr(db_facade, sym), f"src.database kehilangan simbol: {sym}"
        if sym != "DB_PATH":
            assert getattr(db_facade, sym) is getattr(db_pkg, sym), f"Identitas simbol berbeda: src.database.{sym}"
    for new_sym in ("get_pb_checked_items", "set_pb_checked_item", "reset_pb_checked_items"):
        assert hasattr(db_facade, new_sym)
        assert callable(getattr(db_facade, new_sym))

    # src.parser -> src.parsers parity (31 symbols)
    assert len(parser_facade.__all__) == 31
    for sym in parsers_pkg.__all__:
        assert hasattr(parser_facade, sym), f"src.parser kehilangan simbol: {sym}"
        assert getattr(parser_facade, sym) is getattr(parsers_pkg, sym)

    # src.pb_engine -> src.pb parity (25 symbols)
    assert len(pb_facade.__all__) == 25
    for sym in pb_pkg.__all__:
        assert hasattr(pb_facade, sym), f"src.pb_engine kehilangan simbol: {sym}"
        assert getattr(pb_facade, sym) is getattr(pb_pkg, sym)

    # src.api -> src.api_modules mixins & module-level patch targets
    for mixin_name in (
        "DialogsUpdaterMixin",
        "ParetoApiMixin",
        "PbApiMixin",
        "TtnApiMixin",
        "PlanogramApiMixin",
        "TrendApiMixin",
    ):
        assert hasattr(api_facade, mixin_name)
        assert issubclass(JsApi, getattr(api_modules_pkg, mixin_name))

    for legacy_sym in (
        "webview",
        "init_db",
        "get_db_path",
        "parse_excel_file",
        "calculate_pb_recommendations",
        "apply_patch_zip",
        "rollback_last_patch",
        "get_update_status",
        "db_get_pb_checked_items",
        "db_set_pb_checked_item",
        "db_reset_pb_checked_items",
    ):
        assert hasattr(api_facade, legacy_sym), f"src.api kehilangan target patch: {legacy_sym}"

    # JsApi preserves all 49 v3.5.2 methods (and allows newer additive endpoints in v3.5.3+)
    actual_methods = {name for name, _ in inspect.getmembers(JsApi, predicate=inspect.isfunction)}
    missing = EXPECTED_JSAPI_METHODS - actual_methods
    assert not missing, f"Method JsApi v3.5.2 hilang: {missing}"
    assert len(actual_methods) >= 49


# ==============================================================================
# 2. PB_CHECKED_ITEMS DB & JSAPI E2E PERSISTENCE
# ==============================================================================


def test_03_db_pb_checked_items_schema_crud_and_session_cleanup(isolated_db):
    conn = get_connection()
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        indexes = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
    finally:
        conn.close()

    assert "pb_checked_items" in tables
    assert "idx_pb_checked_session" in indexes

    # Invalid inputs safely rejected
    assert set_pb_checked_item("", "0012700", True, 10) is False
    assert set_pb_checked_item("session:1", "", True, 10) is False
    assert get_pb_checked_items("") == {}
    assert reset_pb_checked_items("") == 0

    # Upsert check + idempotent qty update + leading-zero preservation
    assert set_pb_checked_item("session:10", "0012700", True, 24) is True
    assert set_pb_checked_item("session:10", "0012700", True, 48) is True
    assert set_pb_checked_item("session:10", "1304610", True, 12) is True
    assert set_pb_checked_item("session:20", "0012700", True, 6) is True

    m10 = get_pb_checked_items("session:10")
    assert set(m10.keys()) == {"12700", "1304610"}
    assert m10["12700"]["plu_raw"] == "0012700"
    assert m10["12700"]["checked_order_qty"] == 48
    assert m10["1304610"]["checked_order_qty"] == 12

    # Uncheck removes only target PLU
    assert set_pb_checked_item("session:10", "1304610", False) is True
    assert list(get_pb_checked_items("session:10").keys()) == ["12700"]

    # Reset clears only target session_key without touching session:20
    deleted = reset_pb_checked_items("session:10")
    assert deleted == 1
    assert get_pb_checked_items("session:10") == {}
    assert set(get_pb_checked_items("session:20").keys()) == {"12700"}

    # delete_pb_session cleans up its pb_checked_items rows
    df_s = pd.DataFrame([
        {
            "no": 1, "plu": "0012700", "name": "AQUA AIR MIN 600 ML",
            "qty_sold": 10.0, "unit_price": 4500.0, "sales_amount": 45000.0,
            "qty_stock": 0.0, "pkm": 40.0, "pareto_class": "A",
        }
    ])
    sid = save_pb_session({"session_label": "Sesi Hapus", "source_filename": "del.xlsx"}, df_s)
    assert set_pb_checked_item(f"session:{sid}", "0012700", True, 20) is True
    assert len(get_pb_checked_items(f"session:{sid}")) == 1
    assert delete_pb_session(sid) is True
    assert get_pb_checked_items(f"session:{sid}") == {}


def test_04_jsapi_pb_checklist_e2e_and_new_lpp_session_isolation(isolated_db, tmp_path):
    # Seed baseline monthly Pareto period
    df_nov = pd.DataFrame([
        {
            "no": 1, "plu": "0012700", "name": "AQUA AIR MIN 600 ML",
            "qty_sold": 180.0, "unit_price": 4500.0, "sales_amount": 810000.0,
            "qty_stock": 0.0, "pkm": 78.0, "pareto_class": "A", "cum_pct": 50.0, "rank_no": 1,
        },
        {
            "no": 2, "plu": "1304610", "name": "LE MINERALE 330ML",
            "qty_sold": 120.0, "unit_price": 4200.0, "sales_amount": 504000.0,
            "qty_stock": 4.0, "pkm": 36.0, "pareto_class": "A", "cum_pct": 100.0, "rank_no": 2,
        },
    ])
    pid = save_period_data(
        {
            "period_label": "November 2026",
            "store_name": "TITAN EKSEKUTIF MART",
            "period_start": "01-11-2026",
            "period_end": "30-11-2026",
            "year": 2026,
            "month_no": 11,
            "period_type": "MONTHLY_FULL",
            "days_span": 30,
        },
        df_nov,
    )

    api = JsApi()

    # Offline DB info endpoints
    db_info = api.get_db_info()
    assert db_info == {"success": True, "db_path": isolated_db, "offline": True}
    upd_info = api.get_app_update_info()
    assert upd_info["success"] is True
    assert upd_info["current_version"] == version_mod.APP_VERSION
    assert upd_info["db_path"] == isolated_db

    # Upload LPP Session 1
    lpp1 = str(tmp_path / "LPP_2026_12_05.xlsx")
    _write_lpp_qty_xlsx(
        lpp1,
        "05-12-2026",
        [
            {"plu": "0012700", "name": "AQUA AIR MIN 600 ML", "awal": 50, "sales": 50, "akhir": 0},
            {"plu": "1304610", "name": "LE MINERALE 330ML", "awal": 40, "sales": 36, "akhir": 4},
        ],
    )
    up1 = api.upload_pb_session_dialog(file_path=lpp1)
    assert up1["success"] is True, up1
    sid1 = up1["session_id"]
    sk1 = f"session:{sid1}"

    pb1 = api.get_pb_data(channel_tab="DC", use_session=True)
    assert pb1["success"] is True
    assert pb1["session_key"] == sk1
    assert pb1["checked_items"] == {}

    # Check, idempotent qty update, check second item
    c1 = api.set_pb_checked_item(sk1, "0012700", True, 24)
    assert c1["success"] is True and c1["is_checked"] is True and c1["checked_order_qty"] == 24
    c1_upd = api.set_pb_checked_item(sk1, "0012700", True, 48)
    assert c1_upd["success"] is True and c1_upd["checked_order_qty"] == 48
    c2 = api.set_pb_checked_item(sk1, "1304610", True, 12)
    assert c2["success"] is True

    got1 = api.get_pb_checked_items(sk1)
    assert got1["success"] is True
    assert got1["session_key"] == sk1
    assert set(got1["checked_items"].keys()) == {"12700", "1304610"}
    assert got1["checked_items"]["12700"]["checked_order_qty"] == 48
    assert got1["checked_items"]["12700"]["plu_raw"] == "0012700"

    # Re-reading get_pb_data hydrates checked_items
    pb1_re = api.get_pb_data(channel_tab="DC", use_session=True)
    assert set(pb1_re["checked_items"].keys()) == {"12700", "1304610"}

    # Uncheck 1304610
    u2 = api.set_pb_checked_item(sk1, "1304610", False, 0)
    assert u2["success"] is True and u2["is_checked"] is False and u2["checked_order_qty"] == 0
    assert list(api.get_pb_checked_items(sk1)["checked_items"].keys()) == ["12700"]

    # Upload NEW LPP Session 2 -> produces a brand-new session_key starting clean at 0 checked items
    lpp2 = str(tmp_path / "LPP_2026_12_06.xlsx")
    _write_lpp_qty_xlsx(
        lpp2,
        "06-12-2026",
        [
            {"plu": "0012700", "name": "AQUA AIR MIN 600 ML", "awal": 50, "sales": 48, "akhir": 2},
            {"plu": "1304610", "name": "LE MINERALE 330ML", "awal": 40, "sales": 39, "akhir": 1},
        ],
    )
    up2 = api.upload_pb_session_dialog(file_path=lpp2)
    assert up2["success"] is True, up2
    sid2 = up2["session_id"]
    sk2 = f"session:{sid2}"
    assert sid2 != sid1
    assert sk2 != sk1

    pb2 = api.get_pb_data(channel_tab="DC", use_session=True)
    assert pb2["success"] is True
    assert pb2["session_key"] == sk2
    assert pb2["checked_items"] == {}, "Sesi LPP baru tidak boleh mewarisi centang sesi sebelumnya!"

    # Fallback period mode has its own independent session_key
    pb_period = api.get_pb_data(period_id=pid, channel_tab="DC", use_session=False)
    assert pb_period["success"] is True
    assert pb_period["session_key"] == f"period:{pid}"
    assert pb_period["checked_items"] == {}

    # Reset sk1 clears its persisted check cleanly
    rst1 = api.reset_pb_checked_items(sk1)
    assert rst1 == {"success": True, "session_key": sk1, "deleted_count": 1}
    assert api.get_pb_checked_items(sk1)["checked_items"] == {}


# ==============================================================================
# 3. FRONTEND STRUCTURE, OFFLINE PURITY & NODE.JS VM BEHAVIORAL PROOF
# ==============================================================================


class _PbAndSidebarHtmlInspector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.css_hrefs: list[str] = []
        self.js_srcs: list[str] = []
        self.ids: set[str] = set()
        self.sidebar_offline_text: list[str] = []
        self._in_offline_label = False
        self._in_pb_table = False
        self._in_pb_thead = False
        self._in_pb_th = False
        self._in_pb_tbody = False
        self.pb_th_texts: list[str] = []
        self.pb_tbody_colspans: list[int] = []
        self._cur_th_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        if "id" in ad:
            self.ids.add(ad["id"])
        if tag == "link" and ad.get("rel") == "stylesheet" and ad.get("href"):
            self.css_hrefs.append(ad["href"])
        if tag == "script" and ad.get("src"):
            self.js_srcs.append(ad["src"])
        if ad.get("id") == "sidebar-offline-label":
            self._in_offline_label = True
        if tag == "table" and ad.get("id") == "pb-table":
            self._in_pb_table = True
        elif self._in_pb_table and tag == "thead":
            self._in_pb_thead = True
        elif self._in_pb_thead and tag == "th":
            self._in_pb_th = True
            self._cur_th_buf = []
        elif self._in_pb_table and tag == "tbody":
            self._in_pb_tbody = True
        elif self._in_pb_tbody and tag == "td" and "colspan" in ad:
            self.pb_tbody_colspans.append(int(ad["colspan"]))

    def handle_data(self, data):
        if self._in_offline_label:
            self.sidebar_offline_text.append(data)
        if self._in_pb_th:
            self._cur_th_buf.append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self._in_offline_label:
            self._in_offline_label = False
        if tag == "th" and self._in_pb_th:
            self.pb_th_texts.append("".join(self._cur_th_buf).strip())
            self._in_pb_th = False
        elif tag == "thead" and self._in_pb_thead:
            self._in_pb_thead = False
        elif tag == "tbody" and self._in_pb_tbody:
            self._in_pb_tbody = False
        elif tag == "table" and self._in_pb_table:
            self._in_pb_table = False


def test_05_frontend_modular_structure_offline_purity_and_pb_table_contract():
    frontend_dir = os.path.join(PROJECT_ROOT, "frontend")
    # 1. Official build_exe offline check (all 6 CSS + 9 JS + 0 external CDN URLs)
    build_exe.verify_offline_frontend_assets(frontend_dir)

    # 2. HTML structure checks
    with open(os.path.join(frontend_dir, "index.html"), "r", encoding="utf-8") as f:
        html_text = f.read()
    insp = _PbAndSidebarHtmlInspector()
    insp.feed(html_text)

    for css_rel in (
        "css/tailwind.min.css",
        "css/base.css",
        "css/components.css",
        "css/views.css",
        "css/responsive.css",
    ):
        assert css_rel in insp.css_hrefs, f"Missing stylesheet link {css_rel} in index.html"

    # planogram.js loaded before pb.js and app.js
    assert "js/planogram.js" in insp.js_srcs
    assert "js/pb.js" in insp.js_srcs
    assert "js/app.js" in insp.js_srcs
    assert insp.js_srcs.index("js/planogram.js") < insp.js_srcs.index("js/pb.js")
    assert insp.js_srcs.index("js/pb.js") < insp.js_srcs.index("js/app.js")

    # Sidebar offline label exact text
    assert "sidebar-offline-label" in insp.ids
    assert "".join(insp.sidebar_offline_text).strip() == "Mode Offline (DB Lokal)"

    # Checklist controls exist
    for cid in ("pb-checked-progress", "pb-hide-checked", "btn-reset-pb-checked"):
        assert cid in insp.ids

    # Exact 9 columns on #pb-table with ☑ # in col 1 and colspan="9"
    assert len(insp.pb_th_texts) == 9, f"Expected 9 columns on #pb-table, got {len(insp.pb_th_texts)}: {insp.pb_th_texts}"
    assert insp.pb_th_texts[0] == "☑ #"
    assert insp.pb_tbody_colspans == [9]

    # 3. Syntax check on all 9 JS files via node --check
    js_dir = os.path.join(frontend_dir, "js")
    js_files = sorted(f for f in os.listdir(js_dir) if f.endswith(".js"))
    assert len(js_files) == 9
    for fname in js_files:
        proc = subprocess.run(
            ["node", "--check", os.path.join(js_dir, fname)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        assert proc.returncode == 0, f"node --check failed for {fname}: {proc.stderr}"


def test_06_node_vm_pb_checklist_planogram_and_sidebar_tooltip():
    frontend_js = os.path.join(PROJECT_ROOT, "frontend", "js")
    node_script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const jsDir = process.argv[1];
const utilsCode = fs.readFileSync(path.join(jsDir, 'utils.js'), 'utf8');
const planogramCode = fs.readFileSync(path.join(jsDir, 'planogram.js'), 'utf8');
const pbCode = fs.readFileSync(path.join(jsDir, 'pb.js'), 'utf8');
const appCode = fs.readFileSync(path.join(jsDir, 'app.js'), 'utf8');

class MockClassList {
  constructor(initial = []) { this._s = new Set(initial); }
  add(c) { this._s.add(c); }
  remove(c) { this._s.delete(c); }
  contains(c) { return this._s.has(c); }
  toggle(c, force) {
    if (force === undefined) {
      if (this._s.has(c)) { this._s.delete(c); return false; }
      this._s.add(c); return true;
    }
    if (force) { this._s.add(c); return true; }
    this._s.delete(c); return false;
  }
}

class MockEl {
  constructor(id, classes = []) {
    this.id = id;
    this.classList = new MockClassList(classes);
    this.style = {};
    this.disabled = false;
    this.checked = false;
    this.value = '';
    this._innerHTML = '';
    this.textContent = '';
    this.title = '';
    this.options = [];
    this.dataset = {};
    this._children = {};
  }
  get innerHTML() { return this._innerHTML; }
  set innerHTML(val) {
    this._innerHTML = String(val || '');
    if (typeof this._onInnerHtml === 'function') this._onInnerHtml(this._innerHTML);
  }
  appendChild(opt) { this.options.push(opt); }
  querySelector(sel) { return this._children[sel] || null; }
  querySelectorAll() { return []; }
}

const els = {};
function ensureEl(id, classes = []) {
  if (!els[id]) els[id] = new MockEl(id, classes);
  return els[id];
}

[
  'pb-table-body', 'pb-checked-progress', 'pb-hide-checked', 'pb-search',
  'pb-modis-select', 'pb-sort-select', 'pb-include-bkl', 'pb-cnt-bkl',
  'pb-footer-info', 'pb-footer-budget', 'pb-btn-prev', 'pb-btn-next', 'pb-page-info',
  'pb-kpi-budget', 'pb-kpi-units', 'pb-kpi-oos', 'pb-kpi-oos-sub',
  'pb-kpi-a-kritis', 'pb-kpi-reorder-sub', 'pb-kpi-overload', 'pb-kpi-overload-sub',
  'pb-cnt-restock', 'pb-cnt-oos', 'pb-cnt-menipis', 'pb-cnt-overload', 'pb-cnt-all',
  'pb-cnt-pareto-only', 'pb-search-hint-banner', 'pb-source-banner',
  'planogram-table-body', 'planogram-scorecard-body', 'planogram-modis-select',
  'planogram-kpi-eff', 'planogram-kpi-eff-sub', 'planogram-kpi-dead', 'planogram-kpi-dead-sub',
  'planogram-kpi-slow', 'planogram-kpi-star', 'planogram-scope-badge', 'planogram-source-desc',
  'planogram-footer-info', 'planogram-footer-capital', 'planogram-btn-prev',
  'planogram-btn-next', 'planogram-page-info',
  'planogram-cnt-dead', 'planogram-cnt-slow', 'planogram-cnt-star', 'planogram-cnt-all',
  'sidebar-offline-label', 'app-version-badge',
].forEach(id => ensureEl(id));

// Sync rendered #pb-row-<plu> elements into els whenever #pb-table-body.innerHTML updates
els['pb-table-body']._onInnerHtml = (html) => {
  Object.keys(els).forEach(k => { if (k.startsWith('pb-row-')) delete els[k]; });
  const trRe = /<tr\s+id="(pb-row-[^"]+)"([^>]*)>([\s\S]*?)<\/tr>/g;
  let m;
  while ((m = trRe.exec(html)) !== null) {
    const rowId = m[1];
    const attrs = m[2] || '';
    const body = m[3] || '';
    const hasCheckedCls = /class="[^"]*\bpb-row-checked\b[^"]*"/.test(attrs);
    const rowEl = new MockEl(rowId, hasCheckedCls ? ['pb-row-checked'] : []);
    const cbEl = new MockEl(rowId + '-cb', ['pb-check-cb']);
    cbEl.checked = /class="pb-check-cb"[^>]*\bchecked\b/.test(body);
    rowEl._children['.pb-check-cb'] = cbEl;
    els[rowId] = rowEl;
  }
};

const copiedTexts = [];
const apiCalls = [];
const toasts = [];
let updateInfoMode = 'with_db_path';

const ctx = vm.createContext({
  console,
  setTimeout,
  clearTimeout,
  Option: function(text, value) { return { text, value: String(value), selected: false }; },
  navigator: {
    clipboard: {
      writeText: async (txt) => { copiedTexts.push(txt); },
    },
  },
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
        get_app_update_info: async () => {
          apiCalls.push(['get_app_update_info']);
          if (updateInfoMode === 'with_db_path') {
            return {
              success: true,
              current_version: '3.5.2',
              base_version: '3.5.2',
              is_patched: false,
              db_path: 'C:\\toko\\data\\pareto_store.db',
            };
          }
          return { success: true, current_version: '3.5.2', base_version: '3.5.2', is_patched: false };
        },
        get_db_info: async () => {
          apiCalls.push(['get_db_info']);
          return { success: true, db_path: 'D:\\fallback\\pareto_store.db', offline: true };
        },
        get_planogram_audit: async () => {
          apiCalls.push(['get_planogram_audit']);
          return {
            success: true,
            has_lpp: true,
            latest_lpp_date: '2026-12-07',
            periods_used: [{ period_label: 'November 2026' }],
            kpi: { efficiency_pct: 75.0, productive_count: 3, total_modis_sku: 4, dead_count: 1, dead_with_stock_count: 1, total_dead_capital_rp: 50000, slow_c_count: 0, star_non_modis_count: 0, active_racks: 1 },
            rack_scorecards: [{ kode_modis: 'R01', nama_modis: 'RAK MINUMAN', total_sku: 4, dead_count: 1, dead_pct: 25, efficiency_pct: 75, sales_per_sku: 250000, dead_capital_rp: 50000, rack_grade: 'SEHAT' }],
            items: [{ plu: '0099999', plu_norm: '99999', name: 'DEAD SKU TEST', kode_modis: 'R01', all_racks: ['R01'], location_label: 'R01 S1-U1', pareto_history: '0', total_sales: 0, qty_stock: 5, has_lpp_row: true, dead_capital_rp: 50000, audit_status: 'REMOVE_OR_CLEAR', sub_label: 'Mati di Rak', action_suggestion: 'Obral / Keluarkan' }],
          };
        },
        get_pb_data: async () => {
          apiCalls.push(['get_pb_data']);
          return {
            success: true,
            is_daily_session: true,
            session_info: { id: 42, session_label: 'Stok PB 07-12-2026', source_filename: 'LPP.xlsx', total_items: 3 },
            session_key: 'session:42',
            checked_items: {},
            modis_racks: [],
            search_hints_index: [],
            total_bkl_count: 0,
            items: [
              { plu: '0012700', plu_raw: '0012700', plu_norm: '12700', name: 'AQUA AIR MIN 600 ML', pareto_class: 'A', status_sederhana: 'Habis', qty_stock: 0, pkm: 60, unit_price: 4500, rekomendasi_order: 24, effective_dsv: 5.0, pack_size: 24, pack_unit: 'dus' },
              { plu: '1304610', plu_raw: '1304610', plu_norm: '1304610', name: 'LE MINERALE 330ML', pareto_class: 'A', status_sederhana: 'Menipis', qty_stock: 6, pkm: 40, unit_price: 4200, rekomendasi_order: 12, effective_dsv: 2.5, pack_size: 24, pack_unit: 'dus' },
              { plu: '0357330', plu_raw: '0357330', plu_norm: '357330', name: 'SAMPOERNA MILD 16S', pareto_class: 'A', status_sederhana: 'Aman', qty_stock: 55, pkm: 28, unit_price: 36000, rekomendasi_order: 0, effective_dsv: 2.0, pack_size: 10, pack_unit: 'slop' },
            ],
          };
        },
        set_pb_checked_item: async (sk, plu, isChecked, qty) => {
          apiCalls.push(['set_pb_checked_item', sk, plu, isChecked, qty]);
          return { success: true, session_key: sk, plu, is_checked: isChecked, checked_order_qty: isChecked ? qty : 0 };
        },
        reset_pb_checked_items: async (sk) => {
          apiCalls.push(['reset_pb_checked_items', sk]);
          return { success: true, session_key: sk, deleted_count: 1 };
        },
      },
    },
  },
});

vm.runInContext(utilsCode, ctx);
// Override showToast after utils.js to capture toast messages
ctx.showToast = (msg, isErr) => toasts.push({ msg: String(msg), isErr: Boolean(isErr) });
ctx.waitForBridge = () => {};
vm.runInContext(planogramCode, ctx);
vm.runInContext(pbCode, ctx);
vm.runInContext(appCode, ctx);

(async () => {
  // 1. Sidebar DB tooltip via loadAppUpdateBadge (primary & get_db_info fallback)
  await vm.runInContext('loadAppUpdateBadge()', ctx);
  const tooltipPrimary = els['sidebar-offline-label'].title;
  const badgeVer = els['app-version-badge'].textContent;

  updateInfoMode = 'fallback_db_info';
  await vm.runInContext('loadAppUpdateBadge()', ctx);
  const tooltipFallback = els['sidebar-offline-label'].title;

  // 2. Planogram module execution
  await vm.runInContext('loadPlanogramAuditData(true)', ctx);
  const planogramRowsHtml = els['planogram-table-body'].innerHTML;

  // 3. PB Checklist flow
  await vm.runInContext('loadPbData()', ctx);
  const progressInitial = els['pb-checked-progress'].textContent;

  // 3a. copySinglePbPlu copies 7-digit PLU and auto-checks row
  const fakeBtn = { innerHTML: '📋 Copy', textContent: '📋 Copy', style: {} };
  ctx.__fakeCopyBtn = fakeBtn;
  await vm.runInContext("copySinglePbPlu('0012700', __fakeCopyBtn)", ctx);
  const afterCopy = {
    copiedPlu: copiedTexts[copiedTexts.length - 1],
    rowHasCheckedClass: Boolean(els['pb-row-0012700'] && els['pb-row-0012700'].classList.contains('pb-row-checked')),
    checkboxChecked: Boolean(els['pb-row-0012700'] && els['pb-row-0012700'].querySelector('.pb-check-cb').checked),
    progress: els['pb-checked-progress'].textContent,
  };

  // 3b. Manual uncheck removes .pb-row-checked and decrements progress
  await vm.runInContext("setPbRowChecked('0012700', false)", ctx);
  const afterUncheck = {
    rowHasCheckedClass: Boolean(els['pb-row-0012700'] && els['pb-row-0012700'].classList.contains('pb-row-checked')),
    checkboxChecked: Boolean(els['pb-row-0012700'] && els['pb-row-0012700'].querySelector('.pb-check-cb').checked),
    progress: els['pb-checked-progress'].textContent,
  };

  // 3c. Re-check 0012700 and toggle #pb-hide-checked -> hides checked row, keeps unchecked row visible
  await vm.runInContext("setPbRowChecked('0012700', true)", ctx);
  vm.runInContext("onPbHideCheckedChange(true)", ctx);
  const afterHideChecked = {
    filteredPlus: vm.runInContext("pbFilteredItems.map(it => it._pluKey)", ctx),
    hasCheckedRowInDom: Boolean(els['pb-row-0012700']),
    hasUncheckedRowInDom: Boolean(els['pb-row-1304610']),
    progress: els['pb-checked-progress'].textContent,
  };

  // 3d. resetPbCheckedItems clears checked state & progress to 0 / 2 and restores hidden row
  await vm.runInContext("resetPbCheckedItems()", ctx);
  const afterReset = {
    checkedMapKeys: vm.runInContext("Object.keys(pbCheckedMap)", ctx),
    filteredPlus: vm.runInContext("pbFilteredItems.map(it => it._pluKey)", ctx),
    row0012700Checked: Boolean(els['pb-row-0012700'] && els['pb-row-0012700'].classList.contains('pb-row-checked')),
    progress: els['pb-checked-progress'].textContent,
  };

  console.log(JSON.stringify({
    tooltipPrimary,
    tooltipFallback,
    badgeVer,
    planogramRendered: planogramRowsHtml.includes('DEAD SKU TEST'),
    progressInitial,
    afterCopy,
    afterUncheck,
    afterHideChecked,
    afterReset,
    apiCalls,
  }));
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
    proc = subprocess.run(
        ["node", "-e", node_script, frontend_js],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert proc.returncode == 0, f"Node VM behavioral test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    data = json.loads(proc.stdout.strip())

    # Sidebar tooltip + version badge
    assert data["tooltipPrimary"] == r"Database lokal: C:\toko\data\pareto_store.db"
    assert data["tooltipFallback"] == r"Database lokal: D:\fallback\pareto_store.db"
    assert data["badgeVer"] == "v3.5.2"

    # Planogram module rendered cleanly
    assert data["planogramRendered"] is True

    # PB Checklist assertions
    assert data["progressInitial"] == "✅ Sudah Di-PB: 0 / 2"

    ac = data["afterCopy"]
    assert ac["copiedPlu"] == "0012700"
    assert ac["rowHasCheckedClass"] is True
    assert ac["checkboxChecked"] is True
    assert ac["progress"] == "✅ Sudah Di-PB: 1 / 2"

    au = data["afterUncheck"]
    assert au["rowHasCheckedClass"] is False
    assert au["checkboxChecked"] is False
    assert au["progress"] == "✅ Sudah Di-PB: 0 / 2"

    ah = data["afterHideChecked"]
    assert ah["filteredPlus"] == ["1304610"]
    assert ah["hasCheckedRowInDom"] is False
    assert ah["hasUncheckedRowInDom"] is True
    assert ah["progress"] == "✅ Sudah Di-PB: 1 / 2"

    ar = data["afterReset"]
    assert ar["checkedMapKeys"] == []
    assert set(ar["filteredPlus"]) == {"0012700", "1304610"}
    assert ar["row0012700Checked"] is False
    assert ar["progress"] == "✅ Sudah Di-PB: 0 / 2"

    # Verify exact backend IPC calls were fired
    assert ["set_pb_checked_item", "session:42", "0012700", True, 24] in data["apiCalls"]
    assert ["set_pb_checked_item", "session:42", "0012700", False, 24] in data["apiCalls"]
    assert ["reset_pb_checked_items", "session:42"] in data["apiCalls"]


# ==============================================================================
# 4. MANDATORY LIVE HOT-PATCH PROOF (NOT MOCKED)
# ==============================================================================


def test_07_patch_zip_artifact_contents_and_validation():
    assert os.path.isfile(ACTUAL_PATCH_ZIP), (
        f"Patch artifact tidak ditemukan: {ACTUAL_PATCH_ZIP}. Jalankan build_patch.py terlebih dahulu."
    )
    val = validate_patch_zip(ACTUAL_PATCH_ZIP, base_runtime_version="3.4")
    assert val["valid"] is True, val.get("error")
    assert val["version"] == version_mod.APP_VERSION

    with zipfile.ZipFile(ACTUAL_PATCH_ZIP, "r") as zf:
        names = set(zf.namelist())
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))

    assert manifest["format"] == PATCH_FORMAT_ID
    assert manifest["version"] == version_mod.APP_VERSION
    assert manifest["min_base_runtime"] == "3.4"

    required_entries = [
        "manifest.json",
        # Facades & core
        "src/__init__.py",
        "src/version.py",
        "src/updater.py",
        "src/database.py",
        "src/parser.py",
        "src/pb_engine.py",
        "src/api.py",
        # src/db/*
        "src/db/__init__.py",
        "src/db/connection.py",
        "src/db/categories.py",
        "src/db/periods.py",
        "src/db/pb_sessions.py",
        "src/db/lpp_snapshots.py",
        "src/db/ttn.py",
        "src/db/modis.py",
        # src/parsers/*
        "src/parsers/__init__.py",
        "src/parsers/io_utils.py",
        "src/parsers/lpp_parser.py",
        "src/parsers/modis_parser.py",
        "src/parsers/pareto_parser.py",
        # src/pb/*
        "src/pb/__init__.py",
        "src/pb/stock_health.py",
        "src/pb/recommender.py",
        "src/pb/exporter.py",
        # src/api_modules/*
        "src/api_modules/__init__.py",
        "src/api_modules/dialogs.py",
        "src/api_modules/pareto_api.py",
        "src/api_modules/pb_api.py",
        "src/api_modules/ttn_api.py",
        "src/api_modules/planogram_api.py",
        "src/api_modules/trend_api.py",
        # Modular frontend CSS & JS
        "frontend/index.html",
        "frontend/css/tailwind.min.css",
        "frontend/css/base.css",
        "frontend/css/components.css",
        "frontend/css/views.css",
        "frontend/css/responsive.css",
        "frontend/css/style.css",
        "frontend/js/planogram.js",
        "frontend/js/pb.js",
        "frontend/js/app.js",
    ]
    for entry in required_entries:
        assert entry in names, f"Entry wajib hilang di Pareto_Update_v3.5.2.zip: {entry}"

    # Database NEVER bundled inside patch ZIP
    for entry in names:
        assert not entry.startswith("data/"), f"Folder data/ bocor ke patch ZIP: {entry}"
        assert not entry.endswith(".db"), f"File .db bocor ke patch ZIP: {entry}"


def test_08_live_hot_patch_override_subpackages_and_rollback(tmp_path):
    assert os.path.isfile(ACTUAL_PATCH_ZIP), f"Patch ZIP belum dibangun: {ACTUAL_PATCH_ZIP}"

    install_dir = tmp_path / "sim_install"
    override_root = install_dir / "app_override"
    data_dir = install_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 1. Sentinel DB to prove patch install & rollback NEVER touch user DB
    sentinel_db = str(data_dir / "pareto_store.db")
    conn = sqlite3.connect(sentinel_db)
    try:
        conn.execute("CREATE TABLE _sentinel (id INTEGER PRIMARY KEY, val TEXT)")
        conn.execute("INSERT INTO _sentinel (val) VALUES ('KEEP_SAFE_351_TO_352')")
        conn.commit()
    finally:
        conn.close()
    sentinel_sha_before = compute_file_sha256(sentinel_db)

    # 2. Pre-install a valid 3.5.1 active override so upgrade 3.5.1 -> 3.5.2 and rollback 3.5.2 -> 3.5.1 are proven
    prev_zip = str(tmp_path / "Pareto_Update_v3.5.1.zip")
    build_patch(output_path=prev_zip, version="3.5.1", release_notes="Simulated pre-existing v3.5.1")
    res_351 = apply_patch_zip(prev_zip, override_base_dir=str(override_root), base_runtime_version="3.4")
    assert res_351["success"] is True, res_351
    mark_boot_healthy(str(override_root))

    # 3. Install ACTUAL dist/Pareto_Update_v<APP_VERSION>.zip over existing 3.5.1
    res_352 = apply_patch_zip(ACTUAL_PATCH_ZIP, override_base_dir=str(override_root), base_runtime_version="3.4")
    assert res_352["success"] is True, res_352
    assert res_352["new_version"] == version_mod.APP_VERSION
    assert res_352["previous_version"] == "3.5.1"

    active_dir = os.path.abspath(str(override_root / "active"))
    active_src_dir = os.path.abspath(os.path.join(active_dir, "src"))
    repo_src_dir = os.path.abspath(os.path.join(PROJECT_ROOT, "src"))

    # 4. Spawn fresh isolated Python subprocess using main._OverrideSrcMetaFinder
    probe_db = str(tmp_path / "probe_runtime.db")
    probe_code = """
import json, os, sys

project_root = sys.argv[1]
active_dir = os.path.abspath(sys.argv[2])
probe_db = os.path.abspath(sys.argv[3])

# Ensure no src.* module is preloaded
assert not any(k == "src" or k.startswith("src.") for k in sys.modules), "src already loaded before finder!"

# Import main.py only to obtain _OverrideSrcMetaFinder
sys.path.insert(0, project_root)
import main as app_main

# Register _OverrideSrcMetaFinder pointing at app_override/active (which resolves active/src/**)
sys.meta_path.insert(0, app_main._OverrideSrcMetaFinder(active_dir))
os.environ["PARETO_DB_PATH"] = probe_db

import src.version
import src.db.connection
import src.parsers.lpp_parser
import src.pb.stock_health
import src.api_modules.pb_api
import src.api
import src.database
import src.parser
import src.pb_engine

modules_checked = {
    "src.version": os.path.abspath(src.version.__file__),
    "src.db.connection": os.path.abspath(src.db.connection.__file__),
    "src.parsers.lpp_parser": os.path.abspath(src.parsers.lpp_parser.__file__),
    "src.pb.stock_health": os.path.abspath(src.pb.stock_health.__file__),
    "src.api_modules.pb_api": os.path.abspath(src.api_modules.pb_api.__file__),
    "src.api": os.path.abspath(src.api.__file__),
    "src.database": os.path.abspath(src.database.__file__),
    "src.parser": os.path.abspath(src.parser.__file__),
    "src.pb_engine": os.path.abspath(src.pb_engine.__file__),
}

JsApi = src.api.JsApi
api = JsApi()
set_res = api.set_pb_checked_item("session:777", "0012700", True, 36)
get_res = api.get_pb_checked_items("session:777")
db_info = api.get_db_info()

print(json.dumps({
    "modules": modules_checked,
    "app_version": src.version.APP_VERSION,
    "base_runtime": src.version.BASE_RUNTIME_VERSION,
    "has_set_pb_checked_item": hasattr(JsApi, "set_pb_checked_item"),
    "has_get_pb_checked_items": hasattr(JsApi, "get_pb_checked_items"),
    "has_reset_pb_checked_items": hasattr(JsApi, "reset_pb_checked_items"),
    "has_get_db_info": hasattr(JsApi, "get_db_info"),
    "set_res": set_res,
    "get_res": get_res,
    "db_info": db_info,
}))
"""
    sub_env = dict(os.environ)
    sub_env.pop("PYTHONPATH", None)
    sub_env["PARETO_OVERRIDE_DIR"] = str(override_root)
    sub_env["PARETO_DB_PATH"] = probe_db

    proc = subprocess.run(
        [sys.executable, "-c", probe_code, PROJECT_ROOT, active_dir, probe_db],
        cwd=str(tmp_path),
        env=sub_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"Isolated hot-patch subprocess failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    payload = json.loads(proc.stdout.strip())

    # Every single module MUST have loaded from app_override/active/src, NOT repo src/
    for mod_name, loaded_file in payload["modules"].items():
        norm_loaded = os.path.normcase(os.path.abspath(loaded_file))
        norm_active_src = os.path.normcase(active_src_dir)
        norm_repo_src = os.path.normcase(repo_src_dir)
        assert norm_loaded.startswith(norm_active_src + os.sep), (
            f"Module {mod_name} did NOT load from override! Loaded: {loaded_file} (expected under {active_src_dir})"
        )
        assert not norm_loaded.startswith(norm_repo_src + os.sep), (
            f"Module {mod_name} leaked from repo src/: {loaded_file}"
        )

    assert payload["app_version"] == version_mod.APP_VERSION
    assert payload["base_runtime"] == "3.4"
    assert payload["has_set_pb_checked_item"] is True
    assert payload["has_get_pb_checked_items"] is True
    assert payload["has_reset_pb_checked_items"] is True
    assert payload["has_get_db_info"] is True
    assert payload["set_res"]["success"] is True
    assert payload["get_res"]["checked_items"]["12700"]["checked_order_qty"] == 36
    assert payload["db_info"]["offline"] is True

    # 5. Also verify main.py --print-version-json end-to-end launcher bootstrap
    boot_env = dict(os.environ)
    boot_env["PARETO_OVERRIDE_DIR"] = str(override_root)
    boot_env["PARETO_DB_PATH"] = probe_db
    boot_proc = subprocess.run(
        [sys.executable, os.path.join(PROJECT_ROOT, "main.py"), "--print-version-json"],
        cwd=PROJECT_ROOT,
        env=boot_env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert boot_proc.returncode == 0, boot_proc.stderr
    boot_data = json.loads(boot_proc.stdout.strip())
    assert boot_data["app_version"] == version_mod.APP_VERSION
    assert boot_data["update_status"]["is_patched"] is True
    assert os.path.normcase(boot_data["html_file"]).startswith(os.path.normcase(active_dir) + os.sep)
    assert not os.path.isfile(get_pending_boot_path(str(override_root)))

    # 6. Rollback 3.5.2 -> 3.5.1 cleanly
    rb = rollback_last_patch(str(override_root))
    assert rb["success"] is True, rb
    assert rb["mode"] == "previous_patch"
    assert rb["rolled_back_to"] == "3.5.1"

    st_after_rb = get_update_status(str(override_root))
    assert st_after_rb["active_patch_version"] == "3.5.1"
    with open(os.path.join(active_dir, "manifest.json"), "r", encoding="utf-8") as mf:
        rb_manifest = json.load(mf)
    assert rb_manifest["version"] == "3.5.1"

    # 7. Confirm sentinel DB SHA-256 is 100% untouched across full upgrade + boot + rollback
    assert compute_file_sha256(sentinel_db) == sentinel_sha_before
