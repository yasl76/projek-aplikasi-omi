"""Shared opaque-box helpers for Pareto Studio v3 E2E tests (Tiers 1-4).

All `src.*` imports are intentionally deferred inside helper functions/methods so
`unittest discover` never fails with a top-level ImportError while milestones are
under concurrent development.
"""

from __future__ import annotations

import gc
import hashlib
import inspect
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

import openpyxl
import xlrd

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

FRONTEND_DIR = os.path.join(PROJECT_ROOT, "frontend")
DATA_DIR = os.path.join(PROJECT_ROOT, "data")
PROD_DB_PATH = os.path.join(DATA_DIR, "pareto_store.db")
PRISTINE_BASELINE_DB_PATH = os.path.join(DATA_DIR, "pareto_store_pristine_baseline.db")

MASTER_MODIS_PATH = (
    r"C:\Users\Ajisu\.gemini\antigravity\brain\17fa995d-4c0e-45dc-9ef6-407cc6ba9a2a"
    r"\.user_uploaded\media_1795359472326_99163a93.xlsx"
)
LPP_DIVISI_SEP_PATH = os.path.join(PROJECT_ROOT, "LAPORAN POSISI PERSEDIAAN BY DIVISI.xls")
LPP_DIVISI_OCT_PATH = os.path.join(PROJECT_ROOT, "LAPORAN POSISI PERSEDIAAN BY DIVISI (1).xls")
PARETO_AUG_PATH = os.path.join(PROJECT_ROOT, "Laporan Pareto Aug.xls")
LPP_QTY_OCT_PATH = os.path.join(DATA_DIR, "lpp okt.xls")

W3C_XML_NAMESPACE_ALLOWLIST = frozenset({
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xhtml",
    "http://www.w3.org/1999/xlink",
})

KNOWN_CDN_PATTERNS = (
    "cdn.tailwindcss.com",
    "fonts.googleapis.com",
    "fonts.gstatic.com",
    "cdnjs.cloudflare.com",
    "unpkg.com",
    "cdn.jsdelivr.net",
    "fontawesome.com",
    "code.jquery.com",
    "ajax.googleapis.com",
    "stackpath.bootstrapcdn.com",
    "maxcdn.bootstrapcdn.com",
    "esm.sh",
    "skypack.dev",
)

LEGACY_CSS_CLASSES = (
    "pb-channel-card",
    "smart-banner",
    "radar-alert-card",
    "radar-pulse-dot",
    "portfolio-card",
    "portfolio-metrics-grid",
    "badge-qual-vital",
    "badge-qual-crit",
    "badge-qual-oos",
    "badge-qual-reorder",
    "badge-qual-overload",
    "badge-qual-ignore",
)

REQUIRED_TTN_JENIS_BARANG = (
    "Susu",
    "Roti & Bakery",
    "Buah & Fresh",
    "Minuman",
    "Sembako & Dapur",
    "Snack",
    "Personal Care & Medis",
    "Home Care",
    "Rokok",
    "ATK / Lainnya",
)


def file_sha256(path: str) -> str:
    """Compute SHA-256 hex digest of a file on disk."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def file_stat_signature(path: str) -> Tuple[int, str]:
    """Return (size_bytes, sha256) for an existing file."""
    return os.path.getsize(path), file_sha256(path)


def assert_sample_exists(test_case, path: str, label: str = "sample fixture") -> str:
    """Fail cleanly if a required real sample file is missing."""
    test_case.assertTrue(
        os.path.isfile(path),
        f"Missing required {label}: {path}",
    )
    return path


def import_database():
    from src import database
    return database


def import_category_engine():
    from src import category_engine
    return category_engine


def import_parser():
    from src import parser
    return parser


def import_pb_engine():
    from src import pb_engine
    return pb_engine


def import_recap_engine():
    from src import recap_engine
    return recap_engine


def import_api_cls():
    from src.api import JsApi
    return JsApi


class IsolatedDbContext:
    """Context manager providing a fresh or baseline-copied temp SQLite DB.

    Restores PARETO_DB_PATH and database.set_db_path() cleanly on exit so
    production `data/pareto_store.db` is never touched.
    """

    def __init__(
        self,
        seed_from_baseline: bool = False,
        seed_from_prod: bool = False,
        init_schema: bool = True,
    ):
        self.seed_from_baseline = seed_from_baseline
        self.seed_from_prod = seed_from_prod
        self.init_schema = init_schema
        self._tmpdir: Optional[tempfile.TemporaryDirectory] = None
        self.db_path: str = ""
        self._orig_env: Optional[str] = None
        self._orig_db_path: Optional[str] = None
        self._database = None

    def __enter__(self) -> "IsolatedDbContext":
        database = import_database()
        self._database = database
        self._orig_env = os.environ.get("PARETO_DB_PATH")
        if hasattr(database, "get_db_path"):
            self._orig_db_path = database.get_db_path()
        else:
            self._orig_db_path = getattr(database, "DB_PATH", None)

        self._tmpdir = tempfile.TemporaryDirectory(prefix="pareto_e2e_v3_")
        self.db_path = os.path.join(self._tmpdir.name, "isolated_v3.db")

        if self.seed_from_prod and os.path.isfile(PROD_DB_PATH):
            shutil.copy2(PROD_DB_PATH, self.db_path)
        elif self.seed_from_baseline and os.path.isfile(PRISTINE_BASELINE_DB_PATH):
            shutil.copy2(PRISTINE_BASELINE_DB_PATH, self.db_path)

        os.environ["PARETO_DB_PATH"] = self.db_path
        database.set_db_path(self.db_path)
        if self.init_schema:
            database.init_db()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        try:
            gc.collect()
            if self._database is not None and self._orig_db_path:
                self._database.set_db_path(self._orig_db_path)
            if self._orig_env is None:
                os.environ.pop("PARETO_DB_PATH", None)
            else:
                os.environ["PARETO_DB_PATH"] = self._orig_env
        finally:
            if self._tmpdir is not None:
                try:
                    self._tmpdir.cleanup()
                except PermissionError:
                    gc.collect()
                    shutil.rmtree(self._tmpdir.name, ignore_errors=True)
        return False


def _connect_ro(db_path: str) -> sqlite3.Connection:
    """Open an existing SQLite DB strictly read-only (?mode=ro URI) so zero bytes or journals are touched."""
    abs_path = os.path.abspath(db_path)
    if os.path.isfile(abs_path):
        uri = f"{Path(abs_path).as_uri()}?mode=ro"
        return sqlite3.connect(uri, uri=True)
    return sqlite3.connect(abs_path)


def get_table_names(db_path: str) -> set[str]:
    """Return all table names present in sqlite_master."""
    conn = _connect_ro(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def get_table_columns(db_path: str, table_name: str) -> List[str]:
    """Return ordered column names for a SQLite table."""
    conn = _connect_ro(db_path)
    try:
        rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
        return [r[1] for r in rows]
    finally:
        conn.close()


def get_index_names(db_path: str) -> set[str]:
    """Return all index names in sqlite_master."""
    conn = _connect_ro(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
        ).fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def snapshot_periods_and_items(db_path: str) -> str:
    """Compute a canonical SHA-256 over all rows in `periods` and `items`."""
    conn = _connect_ro(db_path)
    try:
        p_cols = get_table_columns(db_path, "periods")
        i_cols = get_table_columns(db_path, "items")

        p_wanted = [
            c for c in (
                "id", "period_label", "store_name", "period_start",
                "period_end", "year", "month_no", "total_items", "total_sales"
            ) if c in p_cols
        ] or p_cols
        i_wanted = [
            c for c in (
                "id", "period_id", "no", "plu", "name", "qty_sold",
                "unit_price", "sales_amount", "qty_stock", "pkm",
                "pareto_class", "cum_pct", "rank_no"
            ) if c in i_cols
        ] or i_cols

        periods_rows = conn.execute(
            f"SELECT {', '.join(p_wanted)} FROM periods ORDER BY id"
        ).fetchall()
        items_rows = conn.execute(
            f"SELECT {', '.join(i_wanted)} FROM items ORDER BY id"
        ).fetchall()

        h = hashlib.sha256()
        h.update(repr(periods_rows).encode("utf-8"))
        h.update(b"||")
        h.update(repr(items_rows).encode("utf-8"))
        return h.hexdigest()
    finally:
        conn.close()


def query_scalar(db_path: str, sql: str, params: Tuple[Any, ...] = ()) -> Any:
    conn = _connect_ro(db_path)
    try:
        row = conn.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def query_all(db_path: str, sql: str, params: Tuple[Any, ...] = ()) -> List[Tuple[Any, ...]]:
    conn = _connect_ro(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def call_dialog_api(method, file_path: Optional[str] = None, **kwargs):
    """Invoke a JsApi dialog method cleanly whether it accepts file_path or uses webview."""
    sig = inspect.signature(method)
    params = sig.parameters
    if file_path is not None:
        if "file_path" in params:
            return method(file_path=file_path, **kwargs)
        if "save_path" in params:
            return method(save_path=file_path, **kwargs)

    # Fallback: mock pywebview window dialog if method has no file_path arg
    fake_win = mock.MagicMock()
    fake_win.create_file_dialog.return_value = [file_path] if file_path else []
    with mock.patch("webview.windows", [fake_win], create=True):
        return method(**kwargs)


def call_export_api(method, save_path: str, **kwargs):
    """Invoke a JsApi export method with save_path or mocked save dialog."""
    sig = inspect.signature(method)
    if "save_path" in sig.parameters:
        return method(save_path=save_path, **kwargs)
    fake_win = mock.MagicMock()
    fake_win.create_file_dialog.return_value = save_path
    with mock.patch("webview.windows", [fake_win], create=True):
        return method(**kwargs)


def make_random_xlsx(target_path: str, sheet_name: str = "Sheet1", rows: Optional[List[List[Any]]] = None) -> str:
    """Create a synthetic random .xlsx workbook that matches no store report."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    for row in (rows or [["ID", "Catatan", "Nilai"], [1, "Dokumen Acak", 12345]]):
        ws.append(row)
    wb.save(target_path)
    wb.close()
    return target_path


def make_zero_sales_pareto_xlsx(target_path: str) -> str:
    """Create a synthetic TITAN_PARETO-shaped workbook with total_sales == 0."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws["B2"] = "TITAN EKSEKUTIF MART"
    ws["A4"] = "LAPORAN PARETO\n( SALES per TANGGAL)\nPeriode : 01-11-2026 s/d 30-11-2026"
    # Header row at 14 (1-indexed)
    ws.cell(14, 1, "No.")
    ws.cell(14, 3, "PLU")
    ws.cell(14, 4, "NAMA BARANG")
    ws.cell(14, 8, "QTY")
    ws.cell(14, 17, "PENJUALAN")
    ws.cell(14, 25, "PKM")
    # Item with 0 sales
    ws.cell(15, 1, 1)
    ws.cell(15, 3, "0007770")
    ws.cell(15, 4, "K/API KOPI SPC.60GR")
    ws.cell(15, 8, 0)
    ws.cell(15, 17, 0)
    ws.cell(15, 25, 10)
    ws.cell(16, 1, "TOTAL S/D JUMLAH ")
    ws.cell(16, 16, 0)
    wb.save(target_path)
    wb.close()
    return target_path


def make_synthetic_modis_xlsx(
    target_path: str,
    racks: Optional[List[Tuple[str, str, int]]] = None,
    detail_blocks: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    include_empty_template: bool = False,
) -> str:
    """Build a synthetic Master MODIS .xlsx workbook for boundary tests."""
    wb = openpyxl.Workbook()
    ws_modis = wb.active
    ws_modis.title = "MODIS"
    ws_modis.cell(2, 2, "Model Display Barang")
    ws_modis.cell(3, 2, "Kode Modis")
    ws_modis.cell(3, 3, "Nama Modis")
    ws_modis.cell(3, 4, "Kode Rak")

    rack_list = racks or [("TST01", "TEST RAK 1", 1)]
    for idx, (k_modis, n_modis, k_rak) in enumerate(rack_list, start=4):
        ws_modis.cell(idx, 2, k_modis)
        ws_modis.cell(idx, 3, n_modis)
        ws_modis.cell(idx, 4, k_rak)

    for sheet_title, blocks in (detail_blocks or {}).items():
        ws = wb.create_sheet(sheet_title)
        for blk in blocks:
            r0 = blk.get("row", 2)
            c0 = blk.get("col", 2)
            ws.cell(r0, c0, f"Detail Modis : {blk['kode_modis']}")
            headers = ["PLU", "Nama Barang", "Shelfing", "Urut", "DB", "AB"]
            for h_idx, h_text in enumerate(headers):
                ws.cell(r0 + 1, c0 + h_idx, h_text)
            for p_idx, item in enumerate(blk.get("items", []), start=r0 + 2):
                ws.cell(p_idx, c0, item["plu"])
                ws.cell(p_idx, c0 + 1, item["name"])
                ws.cell(p_idx, c0 + 2, item.get("shelfing", 1))
                ws.cell(p_idx, c0 + 3, item.get("urut", 1))
                ws.cell(p_idx, c0 + 4, item.get("db_qty", 1))
                ws.cell(p_idx, c0 + 5, item.get("ab_qty", 1))

    if include_empty_template:
        ws_empty = wb.create_sheet("PPOB")
        ws_empty.cell(2, 2, f"Detail Modis : {rack_list[0][0]}")
        ws_empty.cell(3, 2, "PLU")
        ws_empty.cell(3, 3, "Nama Barang")

    wb.save(target_path)
    wb.close()
    return target_path


def make_synthetic_lpp_divisi_xlsx(
    target_path: str,
    report_date_str: str = "15-11-2026",
    date_row: int = 4,
    marker_row: int = 8,
    divisions: Optional[List[Tuple[str, List[Dict[str, Any]]]]] = None,
) -> str:
    """Create a synthetic LPP By Divisi (.xlsx) for dynamic header/division edge tests."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.cell(1, 2, "TITAN EKSEKUTIF MART")
    ws.cell(3, 1, "LAPORAN POSISI PERSEDIAAN")
    ws.cell(date_row, 1, f"PERIODE S/D : {report_date_str}")
    ws.cell(marker_row, 1, "(Dalam Qty. & Rupiah)")
    hdr_row = max(marker_row + 5, 16)
    ws.cell(hdr_row, 4, "DIVISI")

    cur_row = hdr_row + 3
    divs = divisions or [
        ("101 - BREAKFAST FOOD", [
            {"plu": "0007770", "name": "K/API KOPI SPC.60GR", "qty_awal": 5, "qty_in_sup": 5,
             "qty_sales": 6, "qty_mpp": 0, "qty_akhir": 4, "rp_awal": 40000, "rp_in_sup": 40000,
             "rp_sales_hpp": 48000, "rp_mpp": 0, "rp_selisih_hpp": 0, "rp_akhir": 32000}
        ])
    ]

    grand_rp_sales = 0.0
    grand_rp_akhir = 0.0
    for div_header, skus in divs:
        ws.cell(cur_row, 1, div_header)
        cur_row += 1
        sub_rp_sales = 0.0
        sub_rp_akhir = 0.0
        for idx, sku in enumerate(skus, start=1):
            ws.cell(cur_row, 2, idx)
            ws.cell(cur_row, 4, f"{sku['plu']} - {sku['name']}")
            ws.cell(cur_row, 6, sku.get("qty_awal", 0))
            ws.cell(cur_row, 8, sku.get("qty_in_sup", 0))
            ws.cell(cur_row, 9, sku.get("qty_refund", 0))
            ws.cell(cur_row, 12, sku.get("qty_in_lain", 0))
            ws.cell(cur_row, 14, sku.get("qty_out_sup", 0))
            ws.cell(cur_row, 15, sku.get("qty_sales", 0))
            ws.cell(cur_row, 16, sku.get("qty_out_lain", 0))
            ws.cell(cur_row, 17, sku.get("qty_mpp", 0))
            ws.cell(cur_row, 23, sku.get("qty_akhir", 0))

            rp_row = cur_row + 1
            ws.cell(rp_row, 6, sku.get("rp_awal", 0))
            ws.cell(rp_row, 8, sku.get("rp_in_sup", 0))
            ws.cell(rp_row, 9, sku.get("rp_refund", 0))
            ws.cell(rp_row, 12, sku.get("rp_in_lain", 0))
            ws.cell(rp_row, 14, sku.get("rp_out_sup", 0))
            ws.cell(rp_row, 15, sku.get("rp_sales_hpp", 0))
            ws.cell(rp_row, 16, sku.get("rp_out_lain", 0))
            ws.cell(rp_row, 17, sku.get("rp_mpp", 0))
            ws.cell(rp_row, 19, sku.get("rp_selisih_hpp", 0))
            ws.cell(rp_row, 23, sku.get("rp_akhir", 0))

            sub_rp_sales += float(sku.get("rp_sales_hpp", 0))
            sub_rp_akhir += float(sku.get("rp_akhir", 0))
            cur_row += 2

        ws.cell(cur_row, 1, "Sub Total")
        ws.cell(cur_row, 15, sub_rp_sales)
        ws.cell(cur_row, 23, sub_rp_akhir)
        grand_rp_sales += sub_rp_sales
        grand_rp_akhir += sub_rp_akhir
        cur_row += 1

    ws.cell(cur_row, 1, "Total")
    ws.cell(cur_row, 15, grand_rp_sales)
    ws.cell(cur_row, 23, grand_rp_akhir)
    wb.save(target_path)
    wb.close()
    return target_path


@contextmanager
def simulate_locked_file(file_path: str):
    """Simulate Windows WinError 32 file lock when opening `file_path`."""
    target_abs = os.path.abspath(file_path).lower()
    real_open = open
    real_xlrd_open = xlrd.open_workbook
    real_openpyxl_load = openpyxl.load_workbook

    def guarded_open(f, *args, **kwargs):
        if isinstance(f, (str, os.PathLike)) and os.path.abspath(f).lower() == target_abs:
            err = PermissionError(13, "The process cannot access the file because it is being used by another process")
            err.winerror = 32
            raise err
        return real_open(f, *args, **kwargs)

    def guarded_xlrd(filename=None, *args, **kwargs):
        if filename and os.path.abspath(filename).lower() == target_abs:
            err = PermissionError(13, "File locked by Excel")
            err.winerror = 32
            raise err
        return real_xlrd_open(filename, *args, **kwargs)

    def guarded_openpyxl(filename, *args, **kwargs):
        if isinstance(filename, (str, os.PathLike)) and os.path.abspath(filename).lower() == target_abs:
            err = PermissionError(13, "File locked by Excel")
            err.winerror = 32
            raise err
        return real_openpyxl_load(filename, *args, **kwargs)

    with mock.patch("builtins.open", side_effect=guarded_open), \
         mock.patch("xlrd.open_workbook", side_effect=guarded_xlrd), \
         mock.patch("openpyxl.load_workbook", side_effect=guarded_openpyxl):
        yield


def _mask_preserving_newlines(text: str) -> str:
    """Replace all non-newline characters with spaces so line numbers remain exact."""
    return "".join(ch if ch in ("\r", "\n") else " " for ch in text)


def _strip_comments_preserving_strings(content: str, ext: str) -> str:
    """Strip CSS/JS/HTML comments without touching string literals or line numbers."""
    ext = ext.lower()
    if ext == ".css":
        css_re = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|(/\*[\s\S]*?\*/)')
        return css_re.sub(
            lambda m: _mask_preserving_newlines(m.group(1)) if m.group(1) is not None else m.group(0),
            content,
        )
    if ext == ".js":
        js_re = re.compile(
            r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|(/\*[\s\S]*?\*/)|(//[^\r\n]*)'
        )
        return js_re.sub(
            lambda m: (
                _mask_preserving_newlines(m.group(1) or m.group(2))
                if (m.group(1) is not None or m.group(2) is not None)
                else m.group(0)
            ),
            content,
        )
    if ext == ".html":
        html_comment_re = re.compile(r"<!--[\s\S]*?-->")
        cleaned = html_comment_re.sub(lambda m: _mask_preserving_newlines(m.group(0)), content)
        cleaned = re.sub(
            r"(<style\b[^>]*>)([\s\S]*?)(</style>)",
            lambda m: m.group(1) + _strip_comments_preserving_strings(m.group(2), ".css") + m.group(3),
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = re.sub(
            r"(<script\b[^>]*>)([\s\S]*?)(</script>)",
            lambda m: m.group(1) + _strip_comments_preserving_strings(m.group(2), ".js") + m.group(3),
            cleaned,
            flags=re.IGNORECASE,
        )
        return cleaned
    return content


def scan_frontend_external_urls(frontend_dir: Optional[str] = None) -> List[Tuple[str, int, str]]:
    """Return list of (rel_path, line_no, url) for any non-allowlisted http(s) URL or CDN in frontend/."""
    target_dir = frontend_dir or FRONTEND_DIR
    findings: List[Tuple[str, int, str]] = []
    url_re = re.compile(r"""https?://[^\s"'`<>)\]]+""", re.IGNORECASE)
    for root, _, files in os.walk(target_dir):
        for fname in sorted(files):
            ext = os.path.splitext(fname)[1].lower()
            if ext not in (".html", ".css", ".js"):
                continue
            fpath = os.path.join(root, fname)
            rel_path = os.path.relpath(fpath, PROJECT_ROOT if frontend_dir is None else target_dir)
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                raw_content = f.read()

            # Check known CDN hostnames even inside comments
            for line_no, raw_line in enumerate(raw_content.splitlines(), start=1):
                lower_line = raw_line.lower()
                for cdn in KNOWN_CDN_PATTERNS:
                    if cdn in lower_line:
                        findings.append((rel_path, line_no, cdn))

            # Strip CSS/JS/HTML comments (preserving strings) before scanning http(s) URLs
            stripped = _strip_comments_preserving_strings(raw_content, ext)
            for line_no, line in enumerate(stripped.splitlines(), start=1):
                for m in url_re.finditer(line):
                    url = m.group(0).rstrip(".,;:")
                    if url not in W3C_XML_NAMESPACE_ALLOWLIST:
                        findings.append((rel_path, line_no, url))
    return findings


def read_text_file(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def list_frontend_js_files() -> List[str]:
    js_dir = os.path.join(FRONTEND_DIR, "js")
    if not os.path.isdir(js_dir):
        return []
    return sorted(
        os.path.join(js_dir, f) for f in os.listdir(js_dir) if f.lower().endswith(".js")
    )
