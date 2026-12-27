"""Automated tests for the 3-state TTN stock status (Tersedia, Menipis, Habis)."""

import json
import os
import re
import subprocess
import sys

import openpyxl
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src.api import JsApi
from src.database import (
    get_pb_settings,
    get_ttn_stock_tracking_data,
    init_db,
    save_ttn_stock_records_batch,
    set_db_path,
    sort_ttn_items,
)


@pytest.fixture
def isolated_db(tmp_path):
    db_file = str(tmp_path / "test_ttn_menipis.db")
    old_env = os.environ.get("PARETO_DB_PATH")
    set_db_path(db_file)
    init_db()
    yield db_file
    set_db_path(old_env)


def _seed_sample_ttn_items():
    save_ttn_stock_records_batch([
        {
            "report_date": "2026-10-31",
            "plu": "7400501",
            "name": "TITAN TELUR DEFISIT",
            "qty_stock": -2,
            "qty_sold": 12,
            "unit_price": 28000,
            "sales_amount": 336000,
            "pkm": 10,
            "pareto_class": "A",
        },
        {
            "report_date": "2026-10-31",
            "plu": "7400502",
            "name": "TITAN EMPING HABIS",
            "qty_stock": 0,
            "qty_sold": 25,
            "unit_price": 8000,
            "sales_amount": 200000,
            "pkm": 15,
            "pareto_class": "A",
        },
        {
            "report_date": "2026-10-31",
            "plu": "7400503",
            "name": "TITAN CIMORY MENIPIS 1",
            "qty_stock": 1,
            "qty_sold": 10,
            "unit_price": 18000,
            "sales_amount": 180000,
            "pkm": 8,
            "pareto_class": "B",
        },
        {
            "report_date": "2026-10-31",
            "plu": "7400504",
            "name": "TITAN SEMANGKA MENIPIS 3",
            "qty_stock": 3,
            "qty_sold": 14,
            "unit_price": 25000,
            "sales_amount": 350000,
            "pkm": 0,
            "pareto_class": "A",
        },
        {
            "report_date": "2026-10-31",
            "plu": "7400505",
            "name": "TITAN GALON TERSEDIA 4",
            "qty_stock": 4,
            "qty_sold": 20,
            "unit_price": 22000,
            "sales_amount": 440000,
            "pkm": 12,
            "pareto_class": "A",
        },
        {
            "report_date": "2026-10-31",
            "plu": "7400600",
            "name": "TITAN SARI ROTI TAWAR",
            "qty_stock": 2,
            "qty_sold": 30,
            "unit_price": 15000,
            "sales_amount": 450000,
            "pkm": 10,
            "pareto_class": "A",
        },
    ])


def test_01_ttn_low_stock_threshold_default_and_persistence(isolated_db):
    api = JsApi()
    cfg = get_pb_settings()
    assert cfg["ttn_low_stock_threshold"] == 3

    res = api.save_pb_settings({"ttn_low_stock_threshold": 5})
    assert res["success"] is True
    assert get_pb_settings()["ttn_low_stock_threshold"] == 5

    # Clamping batas bawah (min 1) & batas atas (max 50)
    api.save_pb_settings({"ttn_low_stock_threshold": 0})
    assert get_pb_settings()["ttn_low_stock_threshold"] == 1

    api.save_pb_settings({"ttn_low_stock_threshold": -99})
    assert get_pb_settings()["ttn_low_stock_threshold"] == 1

    api.save_pb_settings({"ttn_low_stock_threshold": 999})
    assert get_pb_settings()["ttn_low_stock_threshold"] == 50


def test_02_ttn_backend_three_status_classification_and_filters(isolated_db):
    _seed_sample_ttn_items()
    api = JsApi()
    api.save_pb_settings({"ttn_stock_mode": "MANUAL", "ttn_low_stock_threshold": 3})

    # Default threshold = 3 (mode MANUAL), include BKL
    all_res = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=False)
    assert all_res["success"] is True
    assert all_res["ttn_low_stock_threshold"] == 3
    kpi = all_res["kpi"]
    assert kpi["total_sku"] == 6
    assert kpi["oos_sku"] == 2
    assert kpi["in_stock_sku"] == 4
    assert kpi["low_stock_sku"] == 3   # qty 1, 2 (Sari Roti), 3
    assert kpi["safe_stock_sku"] == 1  # qty 4
    # Invariant backward-compat
    assert kpi["total_sku"] == kpi["in_stock_sku"] + kpi["oos_sku"] + kpi.get("passive_oos_sku", 0)
    assert kpi["in_stock_sku"] == kpi["safe_stock_sku"] + kpi["low_stock_sku"]

    by_plu = {it["plu"]: it for it in all_res["items"]}
    assert by_plu["7400501"]["stock_status_simple"] == "DEFISIT"
    assert by_plu["7400501"]["is_oos"] is True
    assert by_plu["7400501"]["is_low_stock"] is False
    assert by_plu["7400502"]["stock_status_simple"] == "HABIS"
    assert by_plu["7400503"]["stock_status_simple"] == "MENIPIS"
    assert by_plu["7400503"]["is_low_stock"] is True
    assert by_plu["7400503"]["stock_substatus"] == "LOW_STOCK"
    assert by_plu["7400503"]["status_label"] == "Menipis"
    assert by_plu["7400504"]["stock_status_simple"] == "MENIPIS"
    assert by_plu["7400505"]["stock_status_simple"] == "TERSEDIA"
    assert by_plu["7400505"]["is_low_stock"] is False

    # Sembunyikan BKL (Sari Roti)
    non_bkl = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=True)
    assert non_bkl["kpi"]["total_sku"] == 5
    assert non_bkl["kpi"]["oos_sku"] == 2
    assert non_bkl["kpi"]["low_stock_sku"] == 2
    assert non_bkl["kpi"]["safe_stock_sku"] == 1

    # Filter MENIPIS, SAFE, AVAILABLE (v3.6.2: TERSEDIA only), OOS
    menipis_only = get_ttn_stock_tracking_data(report_date="2026-10-31", status_filter="MENIPIS", hide_bkl=True)
    assert {it["plu"] for it in menipis_only["items"]} == {"7400503", "7400504"}

    safe_only = get_ttn_stock_tracking_data(report_date="2026-10-31", status_filter="SAFE", hide_bkl=True)
    assert {it["plu"] for it in safe_only["items"]} == {"7400505"}

    avail_legacy = get_ttn_stock_tracking_data(report_date="2026-10-31", status_filter="AVAILABLE", hide_bkl=True)
    assert {it["plu"] for it in avail_legacy["items"]} == {"7400505"}

    oos_only = get_ttn_stock_tracking_data(report_date="2026-10-31", status_filter="OOS", hide_bkl=True)
    assert {it["plu"] for it in oos_only["items"]} == {"7400501", "7400502"}

    # Ubah threshold ke 5 -> stok 4 otomatis berubah jadi MENIPIS
    api.save_pb_settings({"ttn_low_stock_threshold": 5})
    updated = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=True)
    assert updated["ttn_low_stock_threshold"] == 5
    assert updated["kpi"]["low_stock_sku"] == 3
    assert updated["kpi"]["safe_stock_sku"] == 0


def test_03_ttn_excel_export_shows_menipis_status_and_kpi(isolated_db, tmp_path):
    _seed_sample_ttn_items()
    api = JsApi()
    api.save_pb_settings({"ttn_stock_mode": "MANUAL", "ttn_low_stock_threshold": 3})
    out_xlsx = str(tmp_path / "ttn_3status.xlsx")
    exp = api.export_ttn_stock_excel(
        report_date="2026-10-31",
        save_path=out_xlsx,
        hide_bkl=True,
    )
    assert exp["success"] is True
    assert exp["total_items"] == 5

    wb = openpyxl.load_workbook(out_xlsx)
    ws = wb.active
    try:
        kpi_headers = [ws.cell(row=4, column=c).value for c in range(1, 6)]
        kpi_vals = [ws.cell(row=5, column=c).value for c in range(1, 6)]
        assert kpi_headers == ["TOTAL SKU TTN", "STOK TERSEDIA", "STOK HABIS (OOS)", "STOK MENIPIS", "TOTAL OMSET TTN"]
        assert kpi_vals[0] == "5 SKU"
        assert kpi_vals[1] == "1 SKU"
        assert kpi_vals[2] == "2 SKU"
        assert kpi_vals[3] == "2 SKU"

        table_headers = [ws.cell(row=7, column=c).value for c in range(1, 12)]
        assert "Min Stok" in table_headers
        assert "Safety Stock" in table_headers
        assert "Saran Beli (Pcs)" in table_headers

        status_by_plu = {}
        fill_by_plu = {}
        for row_idx in range(8, 13):
            plu = str(ws.cell(row=row_idx, column=2).value)
            st_cell = ws.cell(row=row_idx, column=6)
            status_by_plu[plu] = st_cell.value
            fill_by_plu[plu] = str(st_cell.fill.start_color.rgb or "")

        assert status_by_plu["7400501"] == "CEK BPB"
        assert status_by_plu["7400502"] == "HABIS (OOS)"
        assert status_by_plu["7400503"] == "MENIPIS"
        assert status_by_plu["7400504"] == "MENIPIS"
        assert status_by_plu["7400505"] == "TERSEDIA"
        assert fill_by_plu["7400503"].endswith("FEF3C7")
        assert fill_by_plu["7400504"].endswith("FEF3C7")
        assert fill_by_plu["7400505"].endswith("DCFCE7")
        assert fill_by_plu["7400501"].endswith("FEE2E2")
        assert fill_by_plu["7400502"].endswith("FEE2E2")
    finally:
        wb.close()


def test_04_ttn_frontend_vm_three_statuses_threshold_and_quick_select(isolated_db):
    _seed_sample_ttn_items()
    JsApi().save_pb_settings({"ttn_stock_mode": "MANUAL", "ttn_low_stock_threshold": 3})
    html_path = os.path.join(PROJECT_ROOT, "frontend", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert not re.search(r"https?://", html), "URL eksternal terlarang di index.html"
    ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), "Duplikasi ID ditemukan di index.html"
    for req_id in (
        "ttn-kpi-menipis",
        "ttn-kpi-menipis-sub",
        "ttn-pill-menipis",
        "ttn-pill-count-menipis",
        "ttn-low-threshold-input",
        "btn-ttn-select-menipis",
    ):
        assert req_id in ids, f"ID wajib hilang di index.html: {req_id}"

    all_res = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=False)
    ttn_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "ttn.js")
    utils_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")

    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const els = {{}};
const mk = (id) => {{
  const cls = new Set();
  els[id] = {{
    id, textContent: '', innerHTML: '', value: '', checked: false, className: '',
    style: {{}}, options: [], appendChild(o){{ this.options.push(o); }},
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    querySelectorAll: () => ['ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos'].map(k => els[k]).filter(Boolean),
    addEventListener: () => {{}},
  }};
  return els[id];
}};
[
  'ttn-table-body','ttn-count-info','ttn-footer-total-sales','btn-ttn-export-label',
  'ttn-select-all-cb','ttn-date-select','ttn-kpi-total','ttn-kpi-in-stock','ttn-kpi-menipis',
  'ttn-kpi-oos','ttn-kpi-oos-rate','ttn-kpi-total-sub','ttn-kpi-in-stock-sub','ttn-kpi-menipis-sub',
  'ttn-kpi-oos-sub','ttn-kpi-oos-rate-sub','ttn-kpi-rate-badge','ttn-status-pills',
  'ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos',
  'ttn-pill-count-all','ttn-pill-count-available','ttn-pill-count-menipis','ttn-pill-count-oos',
  'ttn-low-threshold-input','ttn-cnt-bkl','ttn-hide-bkl','ttn-table-quick-info','toast','toast-text'
].forEach(mk);

const calls = [];
const sandbox = {{
  window: {{
    pywebview: {{
      api: {{
        get_ttn_stock_tracking: async () => ({json.dumps(all_res)}),
        save_pb_settings: async (s) => {{ calls.push(['save_pb_settings', s]); return {{ success: true }}; }},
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

  // Default hide_bkl=true, threshold=3 -> 5 SKU Non-BKL: 2 Habis, 2 Menipis, 1 Tersedia
  if (els['ttn-kpi-total'].textContent !== '5 SKU') throw new Error('KPI total: ' + els['ttn-kpi-total'].textContent);
  if (els['ttn-kpi-in-stock'].textContent !== '1 SKU') throw new Error('KPI tersedia: ' + els['ttn-kpi-in-stock'].textContent);
  if (els['ttn-kpi-menipis'].textContent !== '2 SKU') throw new Error('KPI menipis: ' + els['ttn-kpi-menipis'].textContent);
  if (els['ttn-kpi-oos'].textContent !== '2 SKU') throw new Error('KPI oos: ' + els['ttn-kpi-oos'].textContent);
  if (els['ttn-pill-count-menipis'].textContent !== '2') throw new Error('Pill menipis: ' + els['ttn-pill-count-menipis'].textContent);
  if (els['ttn-low-threshold-input'].value !== '3') throw new Error('Threshold input: ' + els['ttn-low-threshold-input'].value);

  const htmlAll = els['ttn-table-body'].innerHTML;
  if (htmlAll.includes('type="number"')) throw new Error('NUMBER_INPUT_IN_TTN_TBODY');
  if (!htmlAll.includes('DEFISIT (-2) · Cek BPB') || !htmlAll.includes('HABIS (OOS)') || !htmlAll.includes('MENIPIS') || !htmlAll.includes('TERSEDIA')) {{
    throw new Error('MISSING_STATUS_BADGE');
  }}
  // Cek urutan: HABIS -> MENIPIS (stok 1 sebelum stok 3) -> TERSEDIA
  const idxOos = htmlAll.indexOf('7400502');
  const idxMenipis1 = htmlAll.indexOf('7400503');
  const idxMenipis3 = htmlAll.indexOf('7400504');
  const idxAvail = htmlAll.indexOf('7400505');
  if (!(idxOos < idxMenipis1 && idxMenipis1 < idxMenipis3 && idxMenipis3 < idxAvail)) {{
    throw new Error('BAD_SORT_ORDER: ' + [idxOos, idxMenipis1, idxMenipis3, idxAvail].join(','));
  }}

  // Filter pill MENIPIS -> hanya 2 baris Menipis
  sandbox.setTtnStatusFilter('MENIPIS');
  const htmlMenipis = els['ttn-table-body'].innerHTML;
  if (!htmlMenipis.includes('7400503') || !htmlMenipis.includes('7400504')) throw new Error('MENIPIS_FILTER_MISSING');
  if (htmlMenipis.includes('7400502') || htmlMenipis.includes('7400505')) throw new Error('MENIPIS_FILTER_LEAK');

  // Quick-select Pilih Menipis -> pilih tepat 2 item Menipis
  sandbox.selectAllMenipisTtn();
  if (els['btn-ttn-export-label'].textContent !== 'Ekspor Excel TTN (2)') {{
    throw new Error('SELECT_MENIPIS_COUNT: ' + els['btn-ttn-export-label'].textContent);
  }}

  // Ubah batas Menipis jadi 5 -> stok 4 pindah ke Menipis & tersimpan ke backend
  sandbox.onTtnLowThresholdChange('5');
  if (els['ttn-kpi-menipis'].textContent !== '3 SKU') throw new Error('AFTER_TH5_MENIPIS: ' + els['ttn-kpi-menipis'].textContent);
  if (els['ttn-kpi-in-stock'].textContent !== '0 SKU') throw new Error('AFTER_TH5_AVAIL: ' + els['ttn-kpi-in-stock'].textContent);
  const saveCall = calls.find(c => c[0] === 'save_pb_settings' && c[1].ttn_low_stock_threshold === 5);
  if (!saveCall) throw new Error('SAVE_THRESHOLD_NOT_CALLED');

  // Ubah batas Menipis jadi 2 -> stok 3 & 4 jadi Tersedia, hanya stok 1 Menipis
  sandbox.onTtnLowThresholdChange('2');
  if (els['ttn-kpi-menipis'].textContent !== '1 SKU') throw new Error('AFTER_TH2_MENIPIS: ' + els['ttn-kpi-menipis'].textContent);
  if (els['ttn-kpi-in-stock'].textContent !== '2 SKU') throw new Error('AFTER_TH2_AVAIL: ' + els['ttn-kpi-in-stock'].textContent);

  sandbox.setTtnStatusFilter('AVAILABLE');
  const htmlAvail = els['ttn-table-body'].innerHTML;
  if (!htmlAvail.includes('7400504') || !htmlAvail.includes('7400505') || htmlAvail.includes('7400503')) {{
    throw new Error('AVAIL_FILTER_MISMATCH');
  }}

  console.log('TTN_MENIPIS_VM_OK');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "TTN_MENIPIS_VM_OK" in proc.stdout


def test_05_ttn_default_sort_persistence_and_backend_sort_modes(isolated_db, tmp_path):
    _seed_sample_ttn_items()
    api = JsApi()

    assert get_pb_settings()["ttn_default_sort"] == "STATUS_URGENCY"
    assert api.save_pb_settings({"ttn_default_sort": "SALES_DESC"})["success"] is True
    assert get_pb_settings()["ttn_default_sort"] == "SALES_DESC"

    # Nilai tidak valid otomatis fallback ke STATUS_URGENCY
    api.save_pb_settings({"ttn_default_sort": "DROP_TABLE_INVALID"})
    assert get_pb_settings()["ttn_default_sort"] == "STATUS_URGENCY"

    non_bkl = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=True)
    assert non_bkl["ttn_default_sort"] == "STATUS_URGENCY"
    items = non_bkl["items"]

    # Verifikasi semua mode sort_ttn_items
    by_sales_desc = [it["plu"] for it in sort_ttn_items(items, "SALES_DESC", low_thresh=3)]
    assert by_sales_desc == ["7400505", "7400504", "7400501", "7400502", "7400503"]

    by_sales_asc = [it["plu"] for it in sort_ttn_items(items, "SALES_ASC", low_thresh=3)]
    assert by_sales_asc == ["7400503", "7400502", "7400501", "7400504", "7400505"]

    by_stock_asc = [it["plu"] for it in sort_ttn_items(items, "STOCK_ASC", low_thresh=3)]
    assert by_stock_asc == ["7400501", "7400502", "7400503", "7400504", "7400505"]

    by_stock_desc = [it["plu"] for it in sort_ttn_items(items, "STOCK_DESC", low_thresh=3)]
    assert by_stock_desc == ["7400505", "7400504", "7400503", "7400502", "7400501"]

    by_sold_desc = [it["plu"] for it in sort_ttn_items(items, "SOLD_DESC", low_thresh=3)]
    assert by_sold_desc == ["7400502", "7400505", "7400504", "7400501", "7400503"]

    by_sold_asc = [it["plu"] for it in sort_ttn_items(items, "SOLD_ASC", low_thresh=3)]
    assert by_sold_asc == ["7400503", "7400501", "7400504", "7400505", "7400502"]

    by_pareto = [it["plu"] for it in sort_ttn_items(items, "PARETO_ASC", low_thresh=3)]
    # 4 item Kelas A (omzet desc), lalu 1 item Kelas B (7400503) di akhir
    assert by_pareto == ["7400505", "7400504", "7400501", "7400502", "7400503"]

    by_name_asc = [it["plu"] for it in sort_ttn_items(items, "NAME_ASC", low_thresh=3)]
    assert by_name_asc == ["7400503", "7400502", "7400505", "7400504", "7400501"]

    by_name_desc = [it["plu"] for it in sort_ttn_items(items, "NAME_DESC", low_thresh=3)]
    assert by_name_desc == ["7400501", "7400504", "7400505", "7400502", "7400503"]

    by_jenis = sort_ttn_items(items, "JENIS_ASC", low_thresh=3)
    jenis_seq = [str(it["ttn_jenis"]).lower() for it in by_jenis]
    assert jenis_seq == sorted(jenis_seq)

    # Ekspor Excel mengikuti sort_by='SALES_DESC' & 'STOCK_DESC'
    out_sales = str(tmp_path / "ttn_sorted_sales.xlsx")
    exp_s = api.export_ttn_stock_excel(
        report_date="2026-10-31",
        save_path=out_sales,
        hide_bkl=True,
        sort_by="SALES_DESC",
    )
    assert exp_s["success"] is True
    wb = openpyxl.load_workbook(out_sales)
    ws = wb.active
    try:
        excel_plus_sales = [str(ws.cell(row=r, column=2).value) for r in range(8, 13)]
        assert excel_plus_sales == ["7400505", "7400504", "7400501", "7400502", "7400503"]
    finally:
        wb.close()

    out_stock = str(tmp_path / "ttn_sorted_stock.xlsx")
    exp_k = api.export_ttn_stock_excel(
        report_date="2026-10-31",
        save_path=out_stock,
        hide_bkl=True,
        sort_by="STOCK_DESC",
    )
    assert exp_k["success"] is True
    wb2 = openpyxl.load_workbook(out_stock)
    ws2 = wb2.active
    try:
        excel_plus_stock = [str(ws2.cell(row=r, column=2).value) for r in range(8, 13)]
        assert excel_plus_stock == ["7400505", "7400504", "7400503", "7400502", "7400501"]
    finally:
        wb2.close()


def test_06_ttn_frontend_vm_sort_dropdown_and_clickable_headers(isolated_db):
    _seed_sample_ttn_items()
    html_path = os.path.join(PROJECT_ROOT, "frontend", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert 'id="ttn-sort-select"' in html
    for opt in (
        "STATUS_URGENCY", "SALES_DESC", "SALES_ASC", "STOCK_ASC", "STOCK_DESC",
        "SOLD_DESC", "SOLD_ASC", "JENIS_ASC", "PARETO_ASC", "NAME_ASC", "NAME_DESC",
    ):
        assert f'value="{opt}"' in html, f"Opsi sort hilang di index.html: {opt}"
    for col in ("NAME", "JENIS", "PARETO", "STOCK", "SOLD", "SALES", "STATUS"):
        assert f'data-sort-col="{col}"' in html, f"Header sortable hilang: {col}"

    all_res = get_ttn_stock_tracking_data(report_date="2026-10-31", hide_bkl=False)
    ttn_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "ttn.js")
    utils_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "utils.js")

    node_script = f"""
const fs = require('fs');
const vm = require('vm');
const els = {{}};
const mk = (id) => {{
  const cls = new Set();
  els[id] = {{
    id, textContent: '', innerHTML: '', value: '', checked: false, className: '',
    style: {{}}, options: [], appendChild(o){{ this.options.push(o); }},
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    querySelectorAll: () => ['ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos'].map(k => els[k]).filter(Boolean),
    addEventListener: () => {{}},
  }};
  return els[id];
}};
[
  'ttn-table-body','ttn-count-info','ttn-footer-total-sales','btn-ttn-export-label',
  'ttn-select-all-cb','ttn-date-select','ttn-kpi-total','ttn-kpi-in-stock','ttn-kpi-menipis',
  'ttn-kpi-oos','ttn-kpi-oos-rate','ttn-kpi-total-sub','ttn-kpi-in-stock-sub','ttn-kpi-menipis-sub',
  'ttn-kpi-oos-sub','ttn-kpi-oos-rate-sub','ttn-kpi-rate-badge','ttn-status-pills',
  'ttn-pill-all','ttn-pill-available','ttn-pill-menipis','ttn-pill-oos',
  'ttn-pill-count-all','ttn-pill-count-available','ttn-pill-count-menipis','ttn-pill-count-oos',
  'ttn-low-threshold-input','ttn-sort-select','ttn-cnt-bkl','ttn-hide-bkl','ttn-table-quick-info','toast','toast-text'
].forEach(mk);

const thCols = ['NAME','JENIS','PARETO','STOCK','SOLD','SALES','STATUS'].map(col => {{
  const cls = new Set();
  const arrow = {{ textContent: '↕' }};
  return {{
    col,
    arrow,
    cls,
    getAttribute: (k) => (k === 'data-sort-col' ? col : null),
    classList: {{ add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) }},
    querySelector: (s) => (s === '.ttn-sort-arrow' ? arrow : null),
  }};
}});

const calls = [];
const sandbox = {{
  window: {{
    pywebview: {{
      api: {{
        get_ttn_stock_tracking: async () => ({json.dumps(all_res)}),
        save_pb_settings: async (s) => {{ calls.push(['save_pb_settings', s]); return {{ success: true }}; }},
        export_ttn_stock_excel: async (d, sp, sel, hb, sb) => {{ calls.push(['export_ttn_stock_excel', sel, hb, sb]); return {{ success: true, path: 'x.xlsx', total_items: sel.length }}; }},
      }},
    }},
    addEventListener: () => {{}},
  }},
  document: {{
    getElementById: (id) => els[id] || null,
    querySelectorAll: (sel) => (sel === '#ttn-table thead th[data-sort-col]' ? thCols : []),
    addEventListener: () => {{}},
  }},
  Option: function(t, v) {{ return {{ text: t, value: v, selected: false }}; }},
  setTimeout: () => 1, clearTimeout: () => {{}}, setInterval: () => 1, clearInterval: () => {{}},
  console, Set, Array, Number, String, Boolean, Math, Object,
}};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(utils_js_path)}, 'utf8'), sandbox);
vm.runInContext(fs.readFileSync({json.dumps(ttn_js_path)}, 'utf8'), sandbox);

const extractOrder = () => {{
  const matches = [...els['ttn-table-body'].innerHTML.matchAll(/data-plu="([^"]+)"/g)];
  return matches.map(m => m[1]);
}};

(async () => {{
  await sandbox.loadTtnStockData('2026-10-31');
  if (els['ttn-sort-select'].value !== 'STATUS_URGENCY') throw new Error('DEFAULT_SORT_MISMATCH');

  // 1. Sort via dropdown: Omzet Terbesar (SALES_DESC)
  sandbox.onTtnSortChange('SALES_DESC');
  const orderSalesDesc = extractOrder();
  if (orderSalesDesc.join(',') !== '7400505,7400504,7400501,7400502,7400503') {{
    throw new Error('SALES_DESC_ORDER: ' + orderSalesDesc.join(','));
  }}
  const salesTh = thCols.find(t => t.col === 'SALES');
  if (!salesTh.classList.contains('ttn-sort-active') || salesTh.arrow.textContent !== '↓') {{
    throw new Error('SALES_DESC_ARROW');
  }}
  if (!calls.some(c => c[0] === 'save_pb_settings' && c[1].ttn_default_sort === 'SALES_DESC')) {{
    throw new Error('SAVE_SORT_NOT_CALLED');
  }}

  // 2. Klik ulang header Omzet -> toggle jadi SALES_ASC (panah ↑)
  sandbox.toggleTtnColumnSort('SALES');
  if (els['ttn-sort-select'].value !== 'SALES_ASC') throw new Error('TOGGLE_SALES_ASC');
  if (extractOrder().join(',') !== '7400503,7400502,7400501,7400504,7400505') throw new Error('SALES_ASC_ORDER');
  if (salesTh.arrow.textContent !== '↑') throw new Error('SALES_ASC_ARROW');

  // 3. Klik header Sisa Stok 2x -> STOCK_ASC lalu STOCK_DESC
  sandbox.toggleTtnColumnSort('STOCK');
  if (extractOrder().join(',') !== '7400501,7400502,7400503,7400504,7400505') throw new Error('STOCK_ASC_ORDER');
  sandbox.toggleTtnColumnSort('STOCK');
  if (extractOrder().join(',') !== '7400505,7400504,7400503,7400502,7400501') throw new Error('STOCK_DESC_ORDER');

  // 4. Klik header Terjual -> SOLD_DESC
  sandbox.toggleTtnColumnSort('SOLD');
  if (extractOrder().join(',') !== '7400502,7400505,7400504,7400501,7400503') throw new Error('SOLD_DESC_ORDER');

  // 5. Klik header Nama 2x -> NAME_ASC lalu NAME_DESC
  sandbox.toggleTtnColumnSort('NAME');
  if (extractOrder().join(',') !== '7400503,7400502,7400505,7400504,7400501') throw new Error('NAME_ASC_ORDER');
  sandbox.toggleTtnColumnSort('NAME');
  if (extractOrder().join(',') !== '7400501,7400504,7400505,7400502,7400503') throw new Error('NAME_DESC_ORDER');

  // 6. Ekspor Excel membawa parameter sort_by aktif (NAME_DESC)
  await sandbox.exportTtnExcel();
  const expCall = calls.find(c => c[0] === 'export_ttn_stock_excel');
  if (!expCall || expCall[3] !== 'NAME_DESC') throw new Error('EXPORT_SORT_MISSING: ' + JSON.stringify(expCall));

  console.log('TTN_SORT_VM_OK');
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr or proc.stdout
    assert "TTN_SORT_VM_OK" in proc.stdout
