"""E2E & Regression tests for Pareto Studio v3.2:
Pareto-Powered Hybrid Order PB Engine, LPP Tanggal 3 (Early-Month Protection),
Single Source of Truth Status Filters, FULL OUTER MERGE (PARETO_ONLY),
Cross-Tab Search Hints, and Client-Side Instant Search + 50-Row Pagination.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest

import openpyxl
import pandas as pd

from tests.e2e_v3.helpers import (
    LPP_DIVISI_OCT_PATH,
    LPP_DIVISI_SEP_PATH,
    MASTER_MODIS_PATH,
    PARETO_AUG_PATH,
    PROJECT_ROOT,
    IsolatedDbContext,
    assert_sample_exists,
    call_dialog_api,
    call_export_api,
    import_api_cls,
)
from src.pb_engine import calculate_pb_recommendations


class TestV32PbParetoHybrid(unittest.TestCase):
    def test_01_status_filter_bijection_and_zero_contradictions(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            r_all = api.get_pb_data(channel_tab="DC", stock_filter="ALL")
            r_restock = api.get_pb_data(channel_tab="DC", stock_filter="RESTOCK")
            r_oos = api.get_pb_data(channel_tab="DC", stock_filter="OOS")
            r_menipis = api.get_pb_data(channel_tab="DC", stock_filter="MENIPIS")
            r_safety = api.get_pb_data(channel_tab="DC", stock_filter="SAFETY")
            r_overload = api.get_pb_data(channel_tab="DC", stock_filter="OVERLOAD")
            r_pareto_only = api.get_pb_data(channel_tab="DC", stock_filter="PARETO_ONLY")

            for res in (r_all, r_restock, r_oos, r_menipis, r_safety, r_overload, r_pareto_only):
                self.assertTrue(res.get("success"), res)

            # 100% status purity per pill
            self.assertTrue(all(it["status_sederhana"] in ("Habis", "Menipis") for it in r_restock["items"]))
            self.assertTrue(all(it["status_sederhana"] == "Habis" for it in r_oos["items"]))
            self.assertTrue(all(it["status_sederhana"] == "Menipis" for it in r_menipis["items"]))
            self.assertEqual(len(r_menipis["items"]), len(r_safety["items"]))
            self.assertTrue(all(it["status_sederhana"] == "Berlebih" for it in r_overload["items"]))
            self.assertTrue(
                all(it["source_origin"] == "PARETO_ONLY" and it["status_sederhana"] == "Cek LPP" and it["rekomendasi_order"] == 0
                    for it in r_pareto_only["items"])
            )

            # Anti-contradiction invariant: every OVERLOAD item must strictly be status='Berlebih' & stock_zone='OVERLOAD' (0 Menipis, 0 Aman)
            for it in r_overload["items"]:
                self.assertEqual(it["status_sederhana"], "Berlebih")
                self.assertEqual(it["stock_zone"], "OVERLOAD")
                self.assertEqual(int(it["rekomendasi_order"]), 0)
                self.assertGreater(float(it["qty_stock"]), 0.0)

            # Exact partition: OOS + MENIPIS == RESTOCK, and all 5 buckets sum to ALL
            self.assertEqual(len(r_oos["items"]) + len(r_menipis["items"]), len(r_restock["items"]))
            aman_cnt = sum(1 for it in r_all["items"] if it["status_sederhana"] == "Aman")
            self.assertEqual(
                len(r_oos["items"]) + len(r_menipis["items"]) + len(r_overload["items"]) + len(r_pareto_only["items"]) + aman_cnt,
                len(r_all["items"]),
            )

    def test_02_early_month_lpp_tanggal_3_option_1a_vs_end_of_month(self):
        """
        Opsi 1A:
        - LPP awal bulan (tanggal 3): barang Pareto Kelas A/B yang lpp_qty_sales=0 tetap mendapat
          rekomendasi order berbasis rata-rata Pareto dan TIDAK salah dicap OVERLOAD.
        - LPP_ONLY dengan lpp_qty_sales=0 tetap Order=0 (anti dead-stock).
        - PARETO_ONLY default Order=0 & status='Cek LPP' (Opsi 2A).
        - LPP akhir bulan (tanggal 28): barang stok > 0 yang sebulan penuh lpp_qty_sales=0 -> Order=0,
          kecuali barang vital Kelas A/B yang OOS (stok=0) -> tetap Order > 0!
        """
        df = pd.DataFrame([
            {
                "plu": "0815100", "name": "HIT SPRAY 600ML", "pareto_class": "A",
                "qty_stock": 3.0, "pkm": 10.0, "qty_sold": 0.0, "unit_price": 35000.0, "sales_amount": 0.0,
                "pareto_avg_qty": 24.0, "pareto_avg_sales": 840000.0, "pareto_active_months": 3,
                "source_origin": "PARETO_LPP", "category_code": "HOME_CARE", "item_type": "REGULER",
            },
            {
                "plu": "0007770", "name": "K/API KOPI SPC.60GR", "pareto_class": "A",
                "qty_stock": 0.0, "pkm": 12.0, "qty_sold": 0.0, "unit_price": 8500.0, "sales_amount": 0.0,
                "pareto_avg_qty": 30.0, "pareto_avg_sales": 255000.0, "pareto_active_months": 3,
                "source_origin": "PARETO_LPP", "category_code": "MINUMAN", "item_type": "REGULER",
            },
            {
                "plu": "9990001", "name": "ITEM BARU LPP ONLY DEAD", "pareto_class": "C",
                "qty_stock": 2.0, "pkm": 8.0, "qty_sold": 0.0, "unit_price": 10000.0, "sales_amount": 0.0,
                "pareto_avg_qty": 0.0, "pareto_avg_sales": 0.0, "pareto_active_months": 0,
                "source_origin": "LPP_ONLY", "category_code": "GENERAL", "item_type": "REGULER",
            },
            {
                "plu": "9990002", "name": "ITEM BARU LPP ONLY LAKU", "pareto_class": "C",
                "qty_stock": 1.0, "pkm": 10.0, "qty_sold": 5.0, "unit_price": 12000.0, "sales_amount": 60000.0,
                "pareto_avg_qty": 0.0, "pareto_avg_sales": 0.0, "pareto_active_months": 0,
                "source_origin": "LPP_ONLY", "category_code": "SNACK", "item_type": "REGULER",
            },
            {
                "plu": "0049860", "name": "VIXAL KMR MD KUAT720", "pareto_class": "A",
                "qty_stock": 0.0, "pkm": 6.0, "qty_sold": 0.0, "unit_price": 19700.0, "sales_amount": 98500.0,
                "pareto_avg_qty": 5.0, "pareto_avg_sales": 98500.0, "pareto_active_months": 3,
                "source_origin": "PARETO_ONLY", "category_code": "HOME_CARE", "item_type": "REGULER",
            },
        ])

        # 1. Simulasi LPP Tanggal 3 (2026-12-03)
        pb_early, met_early = calculate_pb_recommendations(
            df, channel_tab="DC", stock_filter="ALL", include_all_lpp=True, report_date="2026-12-03"
        )
        self.assertTrue(met_early["is_early_month"])
        self.assertEqual(met_early["mtd_days"], 3)
        by_plu_early = {r["plu"]: r for r in pb_early.to_dict("records")}

        self.assertGreater(by_plu_early["0815100"]["rekomendasi_order"], 0, "Kelas A on LPP tgl 3 must get Pareto order")
        self.assertEqual(by_plu_early["0815100"]["status_sederhana"], "Menipis")
        self.assertGreater(by_plu_early["0007770"]["rekomendasi_order"], 0)
        self.assertEqual(by_plu_early["0007770"]["status_sederhana"], "Habis")
        self.assertEqual(by_plu_early["9990001"]["rekomendasi_order"], 0, "LPP_ONLY with 0 sales must remain Order=0")
        self.assertGreater(by_plu_early["9990002"]["rekomendasi_order"], 0, "LPP_ONLY with active sales must get Order>0")
        self.assertEqual(by_plu_early["0049860"]["status_sederhana"], "Cek LPP")
        self.assertEqual(by_plu_early["0049860"]["rekomendasi_order"], 0)

        # 2. Simulasi LPP Akhir Bulan (2026-12-28)
        pb_late, met_late = calculate_pb_recommendations(
            df, channel_tab="DC", stock_filter="ALL", include_all_lpp=True, report_date="2026-12-28"
        )
        self.assertFalse(met_late["is_early_month"])
        by_plu_late = {r["plu"]: r for r in pb_late.to_dict("records")}

        # Stok > 0 dan sebulan penuh 0 jual -> tahan Order=0 (anti dead-stock)
        self.assertEqual(by_plu_late["0815100"]["rekomendasi_order"], 0)
        # Stok == 0 (OOS) Kelas A -> tetap rescue via Pareto
        self.assertGreater(by_plu_late["0007770"]["rekomendasi_order"], 0)
        self.assertEqual(by_plu_late["9990001"]["rekomendasi_order"], 0)

    def test_03_full_outer_merge_pareto_only_and_search_hints_index(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_OCT_PATH, "LPP Divisi Oct")

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_OCT_PATH)

            # Previously-missing Pareto Class A DC items must now be found via FULL OUTER MERGE
            res_vixal = api.get_pb_data(channel_tab="DC", stock_filter="ALL", search_query="vixal")
            self.assertTrue(res_vixal.get("success"))
            self.assertTrue(
                any(it["plu"] == "0049860" and it["source_origin"] == "PARETO_ONLY" and it["rekomendasi_order"] == 0
                    for it in res_vixal["items"]),
                f"Expected PARETO_ONLY Vixal 0049860, got: {res_vixal['items']}",
            )

            # Multi-word non-adjacent search ("sania 5kg")
            res_sania = api.get_pb_data(channel_tab="DC", stock_filter="ALL", search_query="sania 5kg")
            self.assertTrue(res_sania.get("success"))
            self.assertTrue(
                any(it["plu"] == "1667280" and it["source_origin"] == "PARETO_ONLY" for it in res_sania["items"]),
                f"Expected PARETO_ONLY Sania 5kg via multi-word search, got: {res_sania['items']}",
            )

            # Cross-channel search hints index contains TTN & YCG while keeping DC strictly clean
            r_all = api.get_pb_data(channel_tab="DC", stock_filter="ALL")
            hints = r_all.get("search_hints_index", [])
            self.assertGreater(len(hints), 50)
            self.assertTrue(any(h["reason"] == "TTN" for h in hints))
            self.assertTrue(any(h["reason"] == "YCG" for h in hints))
            dc_plus = {it["plu_norm"] for it in r_all["items"]}
            self.assertNotIn("7400010", dc_plus)
            self.assertNotIn("1424410", dc_plus)

    def test_04_tokenized_search_leading_zero_plu_sort_modes_and_export_parity(self):
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")

        with IsolatedDbContext():
            api = import_api_cls()()
            call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            # Leading-zero exact PLU query "0007770" must match 0007770 first (not 1597770!)
            r_exact = api.get_pb_data(channel_tab="DC", stock_filter="ALL", search_query="0007770")
            self.assertEqual(len(r_exact["items"]), 1)
            self.assertEqual(r_exact["items"][0]["plu"], "0007770")

            # Multi-word search "sukro 95"
            r_multi = api.get_pb_data(channel_tab="DC", stock_filter="ALL", search_query="sukro 95")
            self.assertTrue(any(it["plu"] == "0747870" for it in r_multi["items"]))

            # NON_MODIS filter + sort modes
            r_non_modis = api.get_pb_data(channel_tab="DC", stock_filter="ALL", modis_rack="NON_MODIS")
            self.assertTrue(r_non_modis.get("success"))
            self.assertGreater(len(r_non_modis["items"]), 0)
            self.assertTrue(all(len(it.get("modis_racks", [])) == 0 for it in r_non_modis["items"]))

            r_sales_sort = api.get_pb_data(channel_tab="DC", stock_filter="RESTOCK", sort_by="SALES_DESC")
            self.assertTrue(r_sales_sort.get("success"))
            sales_vals = [max(it["pareto_avg_sales"], it["sales_amount"]) for it in r_sales_sort["items"]]
            self.assertEqual(sales_vals, sorted(sales_vals, reverse=True))

            # Export parity for RESTOCK + NON_MODIS
            with tempfile.TemporaryDirectory() as tmpd:
                out_xlsx = os.path.join(tmpd, "pb_v32_non_modis.xlsx")
                exp = call_export_api(
                    api.export_pb_excel,
                    save_path=out_xlsx,
                    channel_tab="DC",
                    stock_filter="RESTOCK",
                    modis_rack="NON_MODIS",
                    sort_by="SALES_DESC",
                )
                self.assertTrue(exp.get("success"), exp)
                r_expected = api.get_pb_data(
                    channel_tab="DC", stock_filter="RESTOCK", modis_rack="NON_MODIS", sort_by="SALES_DESC"
                )
                wb = openpyxl.load_workbook(out_xlsx)
                try:
                    ws = wb.active
                    rows_xlsx = [
                        ws.cell(r, 2).value
                        for r in range(8, ws.max_row + 1)
                        if ws.cell(r, 2).value is not None
                    ]
                    self.assertEqual(len(rows_xlsx), len(r_expected["items"]))
                finally:
                    wb.close()

    def test_05_frontend_zero_ipc_client_side_search_pagination_and_hints(self):
        """
        Verifies via Node VM against real frontend/js/pb.js + frontend/index.html:
        - loadPbData() calls get_pb_data ONCE
        - typing search, switching all 5 status pills, class pills, sort, and pagination make ZERO extra backend calls
        - pagination limits rendered DOM rows to 50 per page (out of 120 items) & preserves overrides across pages
        - Option 3A Cross-Tab Search Hint Banner appears when searching Aman/TTN items while on Perlu Order tab
        """
        node_script = r"""
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const root = process.argv[1];
const pbJs = fs.readFileSync(path.join(root, 'frontend', 'js', 'pb.js'), 'utf8');
const utilsJs = fs.readFileSync(path.join(root, 'frontend', 'js', 'utils.js'), 'utf8');

function makeEl(id) {
  const classes = new Set();
  const attrs = {};
  return {
    id, value: '', innerHTML: '', textContent: '', style: {}, disabled: false, options: [],
    classList: {
      add: (c) => classes.add(c),
      remove: (c) => classes.delete(c),
      toggle: (c, f) => (f ? classes.add(c) : classes.delete(c)),
      contains: (c) => classes.has(c),
    },
    setAttribute: (k, v) => { attrs[k] = String(v); },
    getAttribute: (k) => attrs[k] || '',
    appendChild: (o) => { if (o && o._isOpt) o._owner.options.push(o); },
    querySelectorAll: () => [],
  };
}

const elIds = [
  'pb-table-body', 'pb-search', 'pb-modis-select', 'pb-category-select', 'pb-sort-select',
  'pb-stock-pills', 'pb-class-pills', 'pb-search-hint-banner',
  'pb-cnt-restock', 'pb-cnt-oos', 'pb-cnt-menipis', 'pb-cnt-overload', 'pb-cnt-all', 'pb-cnt-pareto-only',
  'pb-footer-info', 'pb-footer-budget', 'pb-btn-prev', 'pb-btn-next', 'pb-page-info',
  'pb-kpi-budget', 'pb-kpi-units', 'pb-kpi-oos', 'pb-kpi-oos-sub', 'pb-kpi-a-kritis',
  'pb-kpi-reorder-sub', 'pb-kpi-overload', 'pb-kpi-overload-sub',
  'pb-source-title', 'pb-source-badge', 'pb-source-desc', 'pb-source-icon', 'pb-source-banner', 'btn-pb-fallback-label',
  'ttn-search-input', 'pb-panel-indogrosir', 'pb-panel-ttn', 'pb-panel-planogram',
  'btn-pb-subtab-indogrosir', 'btn-pb-subtab-ttn', 'btn-pb-subtab-planogram', 'toast', 'toast-text'
];
const elements = {};
elIds.forEach(id => { elements[id] = makeEl(id); });

// Build 120 realistic items: 60 Menipis, 20 Habis, 20 Aman, 15 Berlebih, 5 PARETO_ONLY
const mockItems = [];
for (let i = 1; i <= 120; i++) {
  let status = 'Menipis', origin = 'PARETO_LPP', cls = 'A', stk = 2, pkm = 10, ord = 8;
  if (i <= 20) { status = 'Habis'; stk = 0; ord = 10; }
  else if (i <= 80) { status = 'Menipis'; cls = i <= 45 ? 'A' : 'B'; stk = 3; ord = 7; }
  else if (i <= 100) { status = 'Aman'; cls = 'B'; stk = 12; ord = 0; }
  else if (i <= 115) { status = 'Berlebih'; cls = 'C'; stk = 30; ord = 0; }
  else { status = 'Cek LPP'; origin = 'PARETO_ONLY'; cls = 'A'; stk = 0; ord = 0; }
  mockItems.push({
    plu: String(1000000 + i),
    plu_raw: String(1000000 + i),
    plu_norm: String(1000000 + i),
    name: i === 85 ? 'PRODUK AMAN KHUSUS 85G' : (i === 118 ? 'VIXAL PARETO ONLY 720ML' : `ITEM TEST ${i}`),
    pareto_class: cls,
    source_origin: origin,
    category_code: 'MINUMAN',
    category_label: 'Minuman Kemasan',
    department: 'Minuman Kemasan',
    kode_modis: 'BRE01O01489',
    modis_racks: ['BRE01O01489'],
    modis_location: 'BRE01O01489 • S1-U1',
    qty_stock: stk, pkm, qty_sold: 10, lpp_qty_sold: 10,
    pareto_avg_qty: 20, pareto_avg_sales: 200000, unit_price: 10000, sales_amount: 100000,
    rekomendasi_order: ord, estimasi_biaya: ord * 10000, status_sederhana: status,
    est_lost_sales_daily: status === 'Habis' ? 6600 : 0,
  });
}

let getPbDataCalls = 0;
const timers = [];
const sandbox = {
  console,
  currentPeriodId: 67,
  allPeriods: [{ id: 67, period_label: 'Agustus 2026' }],
  Option: function(text, value) { return { text, value, selected: false, _isOpt: true, _owner: elements['pb-modis-select'] }; },
  setTimeout: (fn) => { timers.push(fn); return timers.length; },
  clearTimeout: () => {},
  document: {
    getElementById: (id) => elements[id] || null,
    querySelectorAll: () => [],
  },
  window: {
    addEventListener: () => {},
    pywebview: {
      api: {
        get_pb_data: async () => {
          getPbDataCalls++;
          return {
            success: true,
            is_daily_session: true,
            is_lpp_divisi_basis: true,
            total_pareto_periods: 3,
            lpp_snapshot: { report_date: '2026-12-03', source_filename: 'LPP_TGL_3.xls' },
            modis_racks: [{ kode_modis: 'BRE01O01489', nama_modis: 'BREAKFAST' }],
            metrics: { is_early_month: true, mtd_days: 3 },
            items: mockItems,
            search_hints_index: [
              { plu: '7400010', plu_norm: '7400010', name: 'TITAN SARI ROTI TAWAR', reason: 'TTN' },
              { plu: '1424410', plu_norm: '1424410', name: 'YC SOSIS BAKAR', reason: 'YCG' },
            ],
          };
        },
      },
    },
  },
  navigator: { clipboard: { writeText: async () => {} } },
  onTtnSearchInput: () => {},
  loadTtnStockData: () => {},
};
vm.createContext(sandbox);
vm.runInContext(utilsJs + '\n' + pbJs, sandbox);

(async () => {
  await sandbox.loadPbData();
  assert.strictEqual(getPbDataCalls, 1, 'Initial load must invoke get_pb_data exactly once');

  // Default RESTOCK tab = 80 items (20 Habis + 60 Menipis), paginated to 50 rows on page 1!
  const trCountPage1 = (elements['pb-table-body'].innerHTML.match(/<tr/g) || []).length;
  assert.strictEqual(trCountPage1, 50, `Page 1 must render exactly 50 rows, got ${trCountPage1}`);
  assert.strictEqual(elements['pb-page-info'].textContent, 'Halaman 1 / 2');

  // Edit override on page 1, jump to page 2 -> 30 rows, jump back -> override preserved, 0 extra IPC calls!
  sandbox.onPbOrderOverrideChange('1000001', '25');
  sandbox.changePbPage(1);
  const trCountPage2 = (elements['pb-table-body'].innerHTML.match(/<tr/g) || []).length;
  assert.strictEqual(trCountPage2, 30, `Page 2 must render 30 rows, got ${trCountPage2}`);
  assert.strictEqual(vm.runInContext("pbOrderOverrides['1000001']", sandbox), 25);

  // Switch all 5 status pills -> 0 extra backend calls, exact counts!
  sandbox.setPbStockFilter('OOS');
  assert.strictEqual((elements['pb-table-body'].innerHTML.match(/<tr/g) || []).length, 20);
  sandbox.setPbStockFilter('MENIPIS');
  assert.strictEqual((elements['pb-table-body'].innerHTML.match(/<tr/g) || []).length, 50); // 60 total -> 50 on page 1
  sandbox.setPbStockFilter('OVERLOAD');
  assert.strictEqual((elements['pb-table-body'].innerHTML.match(/<tr/g) || []).length, 15);
  sandbox.setPbStockFilter('RESTOCK');

  // Option 3A: Search for Aman item while on RESTOCK tab -> hint banner appears, 1-click jump reveals it!
  elements['pb-search'].value = 'aman 85g';
  sandbox.onPbFilterChange();
  timers.pop()(); // flush debounce
  assert.strictEqual(elements['pb-search-hint-banner'].style.display, 'flex');
  assert.ok(elements['pb-search-hint-banner'].innerHTML.includes('Tampilkan Semua'));
  sandbox.jumpPbSearchToAllSku();
  assert.ok(elements['pb-table-body'].innerHTML.includes('PRODUK AMAN KHUSUS 85G'));

  // Option 3A: Search for TTN item -> TTN hint button appears!
  elements['pb-search'].value = 'sari roti';
  sandbox.onPbFilterChange();
  timers.pop()();
  assert.ok(elements['pb-search-hint-banner'].innerHTML.includes('Buka di Tab TTN'));

  // Option 2A: Search for PARETO_ONLY item -> found immediately!
  elements['pb-search'].value = 'vixal 720ml';
  sandbox.onPbFilterChange();
  timers.pop()();
  assert.ok(elements['pb-table-body'].innerHTML.includes('VIXAL PARETO ONLY 720ML'));

  assert.strictEqual(getPbDataCalls, 1, `Expected 0 extra backend calls during search/filter/pagination, got ${getPbDataCalls}`);
  console.log(JSON.stringify({ status: 'PASS', getPbDataCalls, trCountPage1, trCountPage2 }));
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        proc = subprocess.run(
            ["node", "-e", node_script, PROJECT_ROOT],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"Node VM PB v3.2 test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["status"], "PASS")
        self.assertEqual(payload["getPbDataCalls"], 1)

    def test_06_v33_modis_first_simplification_pareto_and_pb(self):
        """
        Verifies v3.3 MODIS-First UI & API simplification:
        - Redundant Departemen dropdowns removed from #view-pareto & #pb-panel-indogrosir
        - Col 4 headers updated to 'Lokasi Rak / Jalur' (Pareto) & 'Lokasi Rak MODIS' (PB)
        - API enriches ttn_jenis (Pareto) and divisi_name / modis_primary_pill / modis_extra_count (PB)
        - export_pareto_excel supports TTN_74 and NON_MODIS_REG filters
        """
        assert_sample_exists(self, PARETO_AUG_PATH, "Pareto Aug")
        assert_sample_exists(self, MASTER_MODIS_PATH, "Master MODIS")
        assert_sample_exists(self, LPP_DIVISI_SEP_PATH, "LPP Divisi Sep")

        with open(os.path.join(PROJECT_ROOT, "frontend", "index.html"), encoding="utf-8") as fh:
            index_html = fh.read()
        self.assertNotIn('id="pareto-category-select"', index_html)
        self.assertNotIn('id="pb-category-select"', index_html)
        self.assertIn("Lokasi Rak / Jalur", index_html)
        self.assertIn("Lokasi Rak MODIS", index_html)

        with IsolatedDbContext():
            api = import_api_cls()()
            res_p = call_dialog_api(api.upload_excel_dialog, PARETO_AUG_PATH)
            pid = res_p["period_id"]
            call_dialog_api(api.upload_modis_dialog, MASTER_MODIS_PATH)
            call_dialog_api(api.upload_lpp_divisi_dialog, LPP_DIVISI_SEP_PATH)

            # Pareto items carry ttn_jenis for TTN items
            pdata = api.get_period_data(pid)
            self.assertTrue(pdata.get("success"))
            ttn_items = [it for it in pdata["items"] if it.get("item_type") == "TTN"]
            self.assertGreater(len(ttn_items), 50)
            self.assertTrue(all(str(it.get("ttn_jenis") or "").strip() for it in ttn_items))

            # PB items carry divisi_name, modis_primary_pill, modis_extra_count
            pb = api.get_pb_data(channel_tab="DC", stock_filter="ALL")
            self.assertTrue(pb.get("success"))
            mapped_pb = [it for it in pb["items"] if it.get("has_modis")]
            self.assertGreater(len(mapped_pb), 500)
            self.assertTrue(all(str(it.get("modis_primary_pill") or "").strip() for it in mapped_pb))
            self.assertIn("divisi_name", mapped_pb[0])
            self.assertIn("modis_extra_count", mapped_pb[0])

            # export_pareto_excel supports TTN_74 & NON_MODIS_REG
            with tempfile.TemporaryDirectory() as tmpd:
                out_ttn = os.path.join(tmpd, "pareto_ttn74.xlsx")
                exp_ttn = api.export_pareto_excel(pid, "ALL", save_path=out_ttn, modis_rack="TTN_74")
                self.assertTrue(exp_ttn.get("success"), exp_ttn)
                self.assertEqual(exp_ttn.get("total_items"), len(ttn_items))

                out_floor = os.path.join(tmpd, "pareto_floor.xlsx")
                exp_floor = api.export_pareto_excel(pid, "ALL", save_path=out_floor, modis_rack="NON_MODIS_REG")
                self.assertTrue(exp_floor.get("success"), exp_floor)
                expected_floor = [it for it in pdata["items"] if not it.get("has_modis") and it.get("item_type") != "TTN"]
                self.assertEqual(exp_floor.get("total_items"), len(expected_floor))


if __name__ == "__main__":
    unittest.main()
