/**
 * tests/adversarial_frontend_runner.js
 * Headless empirical adversarial test runner for Milestone 3 frontend modules:
 * - frontend/js/utils.js
 * - frontend/js/ttn.js
 * - frontend/js/pareto.js
 * - frontend/js/app.js
 *
 * Runs inside Node.js with a synthetic DOM and mock pywebview bridge.
 * Returns structured JSON report on stdout.
 */

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT_DIR = path.resolve(__dirname, '..');
const UTILS_JS = path.join(ROOT_DIR, 'frontend', 'js', 'utils.js');
const TTN_JS = path.join(ROOT_DIR, 'frontend', 'js', 'ttn.js');
const PARETO_JS = path.join(ROOT_DIR, 'frontend', 'js', 'pareto.js');
const TREND_JS = path.join(ROOT_DIR, 'frontend', 'js', 'trend.js');
const APP_JS = path.join(ROOT_DIR, 'frontend', 'js', 'app.js');
const INDEX_HTML = path.join(ROOT_DIR, 'frontend', 'index.html');

// Lightweight Mock DOM
class MockClassList {
  constructor() {
    this._classes = new Set();
  }
  add(...names) {
    names.forEach(n => {
      if (n) n.split(/\s+/).forEach(c => this._classes.add(c));
    });
  }
  remove(...names) {
    names.forEach(n => {
      if (n) n.split(/\s+/).forEach(c => this._classes.delete(c));
    });
  }
  contains(name) {
    return this._classes.has(name);
  }
  toggle(name, force) {
    if (force === true) this._classes.add(name);
    else if (force === false) this._classes.delete(name);
    else if (this._classes.has(name)) this._classes.delete(name);
    else this._classes.add(name);
  }
}

class MockElement {
  constructor(tag = 'div', id = '') {
    this.tagName = String(tag).toUpperCase();
    this.id = id;
    this.classList = new MockClassList();
    this.style = {};
    this.children = [];
    this.parentElement = null;
    this._innerHTML = '';
    this._textContent = '';
    this.value = '';
    this.options = [];
    this.selectedIndex = 0;
    this.disabled = false;
    this.attributes = new Map();
  }

  get className() {
    return Array.from(this.classList._classes).join(' ');
  }
  set className(val) {
    this.classList._classes.clear();
    if (val) {
      val.split(/\s+/).filter(Boolean).forEach(c => this.classList._classes.add(c));
    }
  }

  get innerHTML() {
    if (this.children.length > 0) {
      return this.children.map(c => `<${c.tagName.toLowerCase()} class="${c.className}">${c.innerHTML}</${c.tagName.toLowerCase()}>`).join('');
    }
    return this._innerHTML;
  }
  set innerHTML(val) {
    this._innerHTML = String(val);
    // If innerHTML is cleared, also clear children and options
    if (val === '') {
      this.children = [];
      this.options = [];
    }
  }

  get textContent() {
    return this._textContent;
  }
  set textContent(val) {
    this._textContent = String(val);
  }

  setAttribute(k, v) {
    this.attributes.set(k, String(v));
    if (k === 'id') this.id = String(v);
    if (k === 'class') this.className = String(v);
  }
  getAttribute(k) {
    return this.attributes.get(k) || null;
  }
  hasAttribute(k) {
    return this.attributes.has(k);
  }

  appendChild(child) {
    child.parentElement = this;
    this.children.push(child);
    if (this.tagName === 'SELECT') {
      this.options.push(child);
    }
    return child;
  }

  querySelectorAll(selector) {
    const results = [];
    const walk = (node) => {
      for (const ch of node.children) {
        if (matchesSelector(ch, selector)) {
          results.push(ch);
        }
        walk(ch);
      }
    };
    walk(this);
    return results;
  }

  querySelector(selector) {
    const list = this.querySelectorAll(selector);
    return list.length > 0 ? list[0] : null;
  }
}

function matchesSelector(el, selector) {
  const s = selector.trim();
  if (s.startsWith('#')) {
    return el.id === s.slice(1);
  }
  if (s.startsWith('.')) {
    return el.classList.contains(s.slice(1));
  }
  if (s.startsWith('[data-nav="')) {
    const target = s.match(/\[data-nav="([^"]+)"\]/);
    return target && el.getAttribute('data-nav') === target[1];
  }
  if (s === 'button' || s === 'tr' || s === 'td' || s === 'div' || s === 'select') {
    return el.tagName.toLowerCase() === s;
  }
  return false;
}

function createTestEnvironment() {
  const elements = new Map();

  function registerEl(id, tag = 'div', className = '', dataNav = null) {
    const el = new MockElement(tag, id);
    if (className) el.className = className;
    if (dataNav) el.setAttribute('data-nav', dataNav);
    elements.set(id, el);
    return el;
  }

  // Pre-populate elements present in index.html
  // Navigation elements
  const navContainer = new MockElement('nav');
  const viewDashboard = registerEl('view-dashboard', 'div', 'view-container active');
  const viewPareto = registerEl('view-pareto', 'div', 'view-container');
  const viewTrend = registerEl('view-trend', 'div', 'view-container');
  const viewPb = registerEl('view-pb', 'div', 'view-container');

  const navBtns = [
    registerEl('btn-nav-dash', 'button', 'nav-btn active', 'dashboard'),
    registerEl('btn-nav-pareto', 'button', 'nav-btn', 'pareto'),
    registerEl('btn-nav-trend', 'button', 'nav-btn', 'trend'),
    registerEl('btn-nav-pb', 'button', 'nav-btn', 'pb'),
  ];
  const mobileNavBtns = [
    registerEl('btn-mob-dash', 'button', 'mobile-nav-btn active', 'dashboard'),
    registerEl('btn-mob-pareto', 'button', 'mobile-nav-btn', 'pareto'),
    registerEl('btn-mob-trend', 'button', 'mobile-nav-btn', 'trend'),
    registerEl('btn-mob-pb', 'button', 'mobile-nav-btn', 'pb'),
  ];

  // Header & Toast
  registerEl('page-title-text', 'h1');
  registerEl('global-period-select', 'select');
  registerEl('period-picker', 'div');
  registerEl('header-divider', 'div');
  registerEl('toast', 'div');
  registerEl('toast-text', 'span');
  registerEl('file-lock-modal', 'div');
  registerEl('file-lock-message', 'div');

  // TTN Elements (v3)
  registerEl('btn-ttn-export-label', 'span');
  registerEl('ttn-select-all-cb', 'input');
  registerEl('btn-ttn-select-oos', 'button');
  registerEl('btn-ttn-select-neg', 'button');
  registerEl('btn-ttn-clear-sel', 'button');
  registerEl('ttn-table-body', 'tbody');
  registerEl('ttn-count-info', 'div');
  registerEl('ttn-footer-total-sales', 'div');
  registerEl('ttn-kpi-total', 'div');
  registerEl('ttn-kpi-in-stock', 'div');
  registerEl('ttn-kpi-oos', 'div');
  registerEl('ttn-kpi-oos-rate', 'div');
  registerEl('ttn-kpi-total-sub', 'div');
  registerEl('ttn-kpi-in-stock-sub', 'div');
  registerEl('ttn-kpi-oos-sub', 'div');
  registerEl('ttn-kpi-oos-rate-sub', 'div');
  registerEl('ttn-kpi-rate-badge', 'span');
  registerEl('ttn-date-select', 'select');
  registerEl('ttn-search-input', 'input');

  const statusPills = registerEl('ttn-status-pills', 'div');
  const pillAll = registerEl('ttn-pill-all', 'button', 'btn-pill active');
  const pillAvail = registerEl('ttn-pill-available', 'button', 'btn-pill');
  const pillOos = registerEl('ttn-pill-oos', 'button', 'btn-pill');
  statusPills.appendChild(pillAll);
  statusPills.appendChild(pillAvail);
  statusPills.appendChild(pillOos);

  registerEl('ttn-pill-count-all', 'span');
  registerEl('ttn-pill-count-available', 'span');
  registerEl('ttn-pill-count-oos', 'span');

  // TTN Modal
  registerEl('ttn-history-modal', 'div');
  registerEl('ttn-modal-title', 'h3');
  registerEl('ttn-modal-sub', 'div');
  registerEl('ttn-modal-stat-snapshots', 'div');
  registerEl('ttn-modal-stat-stock', 'div');
  registerEl('ttn-modal-stat-status', 'span');
  registerEl('ttn-modal-history-body', 'tbody');

  // Pareto Elements
  registerEl('pareto-mode-bar', 'div');
  const modePills = registerEl('pareto-mode-pills', 'div');
  const btnModeAll = registerEl('btn-mode-all', 'button', 'btn-pill active');
  const btnModeTopFlop = registerEl('btn-mode-topflop', 'button', 'btn-pill');
  modePills.appendChild(btnModeAll);
  modePills.appendChild(btnModeTopFlop);

  const metricContainer = registerEl('pareto-metric-container', 'div');
  const metricPills = registerEl('pareto-metric-pills', 'div');
  const btnMetricSales = registerEl('btn-metric-sales', 'button', 'btn-pill active');
  const btnMetricQty = registerEl('btn-metric-qty', 'button', 'btn-pill');
  metricPills.appendChild(btnMetricSales);
  metricPills.appendChild(btnMetricQty);
  metricContainer.appendChild(metricPills);

  registerEl('pareto-mode-desc-text', 'div');
  registerEl('pareto-table-body', 'tbody');
  registerEl('pareto-count-info', 'div');
  registerEl('page-num-info', 'div');
  registerEl('btn-prev-page', 'button');
  registerEl('btn-next-page', 'button');
  registerEl('pareto-search', 'input');

  const catPills = registerEl('pareto-category-pills', 'div');
  const pillCatAll = registerEl('pill-cat-all', 'button', 'btn-pill active');
  catPills.appendChild(pillCatAll);

  const qualPills = registerEl('pareto-qual-pills', 'div');
  const pillQualAll = registerEl('pill-qual-all', 'button', 'btn-pill active');
  qualPills.appendChild(pillQualAll);

  // Trend Elements
  registerEl('trend-smart-search', 'input');
  registerEl('trend-search-clear', 'button');
  registerEl('trend-autocomplete-dropdown', 'div');
  registerEl('trend-item-name', 'div');

  const allElementsList = Array.from(elements.values());

  const doc = {
    getElementById: (id) => elements.get(id) || null,
    createElement: (tag) => new MockElement(tag),
    querySelectorAll: (selector) => {
      const parts = selector.split(',').map(s => s.trim());
      const matched = new Set();
      for (const p of parts) {
        for (const el of allElementsList) {
          if (matchesSelector(el, p)) {
            matched.add(el);
          }
        }
      }
      return Array.from(matched);
    },
    querySelector: (selector) => {
      const all = doc.querySelectorAll(selector);
      return all.length > 0 ? all[0] : null;
    },
    addEventListener: () => {}
  };

  const win = {
    addEventListener: () => {},
    pywebview: {
      api: {
        get_ttn_stock_tracking: async () => ({ success: true, items: [], dates: [], kpi: {} }),
        get_top_flop_pareto_data: async () => ({ success: true, items: [] }),
        import_daily_pareto_dialog: async () => ({ success: true, report_date: '2026-10-09', ttn_count: 5 }),
        export_ttn_stock_excel: async () => ({ success: true, path: 'test.xlsx', total_items: 5 }),
        search_trend_items: async () => ({ success: true, items: [] }),
        get_item_trend: async () => ({ success: true, points: [] })
      }
    }
  };

  const optConstructor = function(text, val) {
    this.text = text;
    this.value = val;
    this.selected = false;
  };

  const ctx = vm.createContext({
    console,
    Array,
    Object,
    String,
    Number,
    Boolean,
    Math,
    Set,
    Map,
    setTimeout,
    clearTimeout,
    document: doc,
    window: win,
    Option: optConstructor,
    navigator: { clipboard: { writeText: async () => {} } }
  });

  // Load scripts into context
  vm.runInContext(fs.readFileSync(UTILS_JS, 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(TTN_JS, 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(PARETO_JS, 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(TREND_JS, 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(APP_JS, 'utf8'), ctx);

  return { ctx, elements, doc, win };
}

// Adversarial Test Suite
const testResults = [];

function assert(condition, message) {
  if (!condition) {
    throw new Error(message || 'Assertion failed');
  }
}

function runTest(name, fn) {
  try {
    fn();
    testResults.push({ name, status: 'PASS' });
  } catch (err) {
    testResults.push({ name, status: 'FAIL', error: err.message, stack: err.stack });
  }
}

// -------------------------------------------------------------
// SUITE 1: TTN Data Rendering & Edge Cases
// -------------------------------------------------------------

runTest('TTN: renderTtnTable handles null cachedTtnData gracefully', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext('cachedTtnData = null; renderTtnTable();', ctx);
  const tbody = elements.get('ttn-table-body');
  assert(tbody.innerHTML.includes('Belum ada data TTN yang dimuat'), 'Expected empty cache message');
  assert(tbody.innerHTML.includes('colspan="12"'), 'Expected 12-col colspan on null cache');
});

runTest('TTN: renderTtnTable handles empty items array []', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext('cachedTtnData = { success: true, items: [] }; renderTtnTable();', ctx);
  const tbody = elements.get('ttn-table-body');
  const countInfo = elements.get('ttn-count-info');
  const footerSales = elements.get('ttn-footer-total-sales');
  assert(tbody.innerHTML.includes('Tidak ada data barang TTN'), 'Expected no items message');
  assert(tbody.innerHTML.includes('colspan="12"'), 'Expected 12-col colspan on empty array');
  assert(countInfo.textContent.includes('0 dari total 0'), 'Expected count 0');
  assert(footerSales.textContent.includes('Rp 0'), 'Expected 0 sales');
});

runTest('TTN: renderTtnTable correctly classifies deficit, OOS, and in-stock items', () => {
  const { ctx, elements } = createTestEnvironment();
  const testItems = [
    { plu: '7400001', name: 'TITAN BERAS MERAH', qty_stock: -12, qty_sold: 5, sales_amount: 150000, pareto_class: 'A' },
    { plu: '7400002', name: 'TITAN GULA PASIR', qty_stock: 0, qty_sold: 20, sales_amount: 300000, pareto_class: 'A', status: 'OOS' },
    { plu: '7400003', name: 'TITAN MINYAK GORENG', qty_stock: 45, qty_sold: 50, sales_amount: 750000, pareto_class: 'B', status: 'AVAILABLE' }
  ];
  vm.runInContext(`cachedTtnData = { success: true, items: ${JSON.stringify(testItems)} }; renderTtnTable();`, ctx);
  const html = elements.get('ttn-table-body').innerHTML;
  assert(html.includes('DEFISIT (-12)'), 'Deficit badge missing');
  assert(html.includes('HABIS (OOS)'), 'OOS badge missing');
  assert(html.includes('TERSEDIA'), 'In-stock badge missing');
  assert(html.includes('7400001') && html.includes('7400002') && html.includes('7400003'), 'All PLUs rendered');
  assert(html.includes('ttn-row-cb'), 'v3 TTN checkbox missing');
  assert(html.includes('ttn-jenis-select'), 'v3 TTN Jenis Barang dropdown missing');
  assert(!html.includes('type="number"'), 'TTN table must NOT render Qty Order number input');
});

runTest('TTN: renderTtnTable with search query and zero matches does not throw', () => {
  const { ctx, elements } = createTestEnvironment();
  const testItems = [
    { plu: '7400001', name: 'TITAN BERAS', qty_stock: 10, sales_amount: 50000 }
  ];
  vm.runInContext(`
    cachedTtnData = { success: true, items: ${JSON.stringify(testItems)} };
    currentTtnSearchQuery = 'XYZ_NONEXISTENT_QUERY_9999';
    renderTtnTable();
  `, ctx);
  const html = elements.get('ttn-table-body').innerHTML;
  const footerSales = elements.get('ttn-footer-total-sales');
  assert(html.includes('Tidak ada data barang TTN yang sesuai'), 'Expected search empty message');
  assert(html.includes('colspan="12"'), 'Expected 12-col colspan on zero-match search');
  assert(footerSales.textContent.includes('Rp 0'), 'Expected footer 0 omset');
});

runTest('TTN: search query handles regex and SQL metacharacters safely', () => {
  const { ctx, elements } = createTestEnvironment();
  const testItems = [
    { plu: '7400001', name: 'TITAN BERAS [SPECIAL]*', qty_stock: 10, sales_amount: 50000 }
  ];
  const adversarialQueries = ['[SPECIAL]', '.*', "'; DROP TABLE ttn; --", '<script>alert(1)</script>', '(?=abc)'];
  for (const q of adversarialQueries) {
    vm.runInContext(`
      cachedTtnData = { success: true, items: ${JSON.stringify(testItems)} };
      currentTtnSearchQuery = ${JSON.stringify(q)};
      renderTtnTable();
    `, ctx);
    // Should complete without throwing regex compile or parsing error
  }
});

runTest('TTN: setTtnStatusFilter filters AVAILABLE, OOS, and ALL properly', () => {
  const { ctx, elements } = createTestEnvironment();
  const testItems = [
    { plu: '7400001', name: 'TITAN OOS ITEM', qty_stock: 0, status: 'OOS', sales_amount: 10000 },
    { plu: '7400002', name: 'TITAN IN STOCK', qty_stock: 25, status: 'AVAILABLE', sales_amount: 50000 }
  ];
  vm.runInContext(`
    cachedTtnData = { success: true, items: ${JSON.stringify(testItems)} };
    currentTtnSearchQuery = '';
    setTtnStatusFilter('OOS', null);
  `, ctx);
  let html = elements.get('ttn-table-body').innerHTML;
  assert(html.includes('7400001') && !html.includes('7400002'), 'OOS filter should only show OOS item');

  vm.runInContext(`setTtnStatusFilter('AVAILABLE', null);`, ctx);
  html = elements.get('ttn-table-body').innerHTML;
  assert(html.includes('7400002') && !html.includes('7400001'), 'AVAILABLE filter should only show available item');

  vm.runInContext(`setTtnStatusFilter('ALL', null);`, ctx);
  html = elements.get('ttn-table-body').innerHTML;
  assert(html.includes('7400001') && html.includes('7400002'), 'ALL filter should show both items');
});

runTest('TTN: renderTtnKpis handles boundary rates: 0%, 15%, and 25%', () => {
  const { ctx, elements } = createTestEnvironment();
  // 0% rate -> Optimal
  vm.runInContext(`renderTtnKpis({ total_sku: 50, in_stock_sku: 50, oos_sku: 0, oos_rate_pct: 0.0, total_sales: 1000000 });`, ctx);
  assert(elements.get('ttn-kpi-rate-badge').textContent === 'Optimal', '0% should be Optimal');
  assert(elements.get('ttn-kpi-oos-rate').textContent === '0.0%', '0.0% formatted');

  // 15% rate -> Perhatian
  vm.runInContext(`renderTtnKpis({ total_sku: 100, in_stock_sku: 85, oos_sku: 15, oos_rate_pct: 15.0 });`, ctx);
  assert(elements.get('ttn-kpi-rate-badge').textContent === 'Perhatian', '15% should be Perhatian');

  // 25% rate with deficit -> Kritis + Defisit message
  vm.runInContext(`renderTtnKpis({ total_sku: 100, in_stock_sku: 75, oos_sku: 25, oos_rate_pct: 25.0, deficit_sku: 4 });`, ctx);
  assert(elements.get('ttn-kpi-rate-badge').textContent === 'Kritis', '25% should be Kritis');
  assert(elements.get('ttn-kpi-oos-sub').textContent.includes('4 SKU stok negatif (defisit)'), 'Deficit count missing');
});

runTest('TTN: populateTtnDateSelect handles empty and populated dates', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`populateTtnDateSelect([], null);`, ctx);
  const sel = elements.get('ttn-date-select');
  assert(sel.options.length === 1 && sel.options[0].text === 'Tidak ada tanggal', 'Expected empty option');

  vm.runInContext(`populateTtnDateSelect(['2026-10-09', '2026-08-31'], '2026-10-09');`, ctx);
  assert(sel.options.length === 2, 'Expected 2 date options');
  assert(sel.options[0].text.includes('(Terbaru)'), 'First date should be tagged Terbaru');
  assert(sel.options[0].selected === true, 'Selected date must be selected');
});

runTest('TTN: openTtnHistoryModal handles non-existent PLU gracefully without crashing', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`
    cachedTtnData = { success: true, items: [{ plu: '7400001', name: 'TITAN COFFEE' }] };
    openTtnHistoryModal('9999999');
  `, ctx);
  const toastText = elements.get('toast-text');
  assert(toastText.textContent.includes('Barang tidak ditemukan'), 'Expected toast error');
});

runTest('TTN: openTtnHistoryModal renders stock progression deltas accurately', () => {
  const { ctx, elements } = createTestEnvironment();
  const testItem = {
    plu: '7400123',
    name: 'TITAN SUSU UHT 1L',
    pareto_class: 'A',
    qty_stock: 25,
    history: [
      { date: '2026-06-30', stock: 10, qty_sold: 5, status: 'AVAILABLE' },
      { date: '2026-07-31', stock: 30, qty_sold: 15, status: 'AVAILABLE' }, // +20 Restock
      { date: '2026-08-31', stock: 18, qty_sold: 12, status: 'AVAILABLE' }, // -12 Penurunan
      { date: '2026-10-09', stock: 18, qty_sold: 0, status: 'AVAILABLE' }   // 0 Tetap
    ]
  };
  vm.runInContext(`
    cachedTtnData = { success: true, items: [${JSON.stringify(testItem)}] };
    openTtnHistoryModal('7400123');
  `, ctx);
  const modal = elements.get('ttn-history-modal');
  const tbody = elements.get('ttn-modal-history-body');
  assert(modal.style.display === 'flex', 'Modal should be displayed');
  const html = tbody.innerHTML;
  assert(html.includes('Snapshot Pertama'), 'Initial delta missing');
  assert(html.includes('+20 (Restock)'), 'Restock delta missing');
  assert(html.includes('-12 (Penurunan)'), 'Reduction delta missing');
  assert(html.includes('0 (Tetap)'), 'Steady delta missing');
});

runTest('TTN: closeTtnHistoryModal sets modal display to none', () => {
  const { ctx, elements } = createTestEnvironment();
  const modal = elements.get('ttn-history-modal');
  modal.style.display = 'flex';
  vm.runInContext(`closeTtnHistoryModal();`, ctx);
  assert(modal.style.display === 'none', 'Modal should be closed');
});

// -------------------------------------------------------------
// SUITE 2: Pareto Top 50 & Flop 50 Dual Metric Controls
// -------------------------------------------------------------

runTest('Pareto: setParetoMode toggles between ALL and TOP_FLOP and resets filters', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`
    currentPeriodData = { items: [] };
    setParetoMode('TOP_FLOP', null);
  `, ctx);
  assert(elements.get('btn-mode-topflop').classList.contains('active'), 'TOP_FLOP pill should be active');
  assert(elements.get('pareto-metric-container').style.display === 'inline-flex', 'Metric container should be visible');
  assert(elements.get('pareto-mode-desc-text').textContent.includes('50 Tertinggi & 50 Terendah'), 'Desc text updated');

  vm.runInContext(`setParetoMode('ALL', null);`, ctx);
  assert(elements.get('btn-mode-all').classList.contains('active'), 'ALL pill should be active');
  assert(elements.get('pareto-metric-container').style.display === 'none', 'Metric container should be hidden');
});

runTest('Pareto: setTopFlopMetric toggles sales and qty metrics', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`
    currentPeriodData = { items: [] };
    paretoMode = 'TOP_FLOP';
    setTopFlopMetric('qty', null);
  `, ctx);
  assert(elements.get('btn-metric-qty').classList.contains('active'), 'Qty pill should be active');
  assert(elements.get('pareto-mode-desc-text').textContent.includes('Kuantitas Terjual (Pcs)'), 'Desc should show Qty');

  vm.runInContext(`setTopFlopMetric('sales', null);`, ctx);
  assert(elements.get('btn-metric-sales').classList.contains('active'), 'Sales pill should be active');
  assert(elements.get('pareto-mode-desc-text').textContent.includes('Omzet Penjualan (Rp)'), 'Desc should show Sales');
});

runTest('Pareto: renderParetoTablePage creates 10-column section divider banners for Top and Flop cohorts', () => {
  const { ctx, elements } = createTestEnvironment();
  const mockItems = [
    { plu: '10001', name: 'ITEM TOP 1', performance_group: 'TOP_50', perf_badge: 'Top #1', sales_amount: 1000000, qty_sold: 100, pareto_class: 'A' },
    { plu: '10002', name: 'ITEM FLOP 1', performance_group: 'FLOP_50', perf_badge: 'Flop #1', sales_amount: 1000, qty_sold: 1, pareto_class: 'C' }
  ];
  vm.runInContext(`
    paretoMode = 'TOP_FLOP';
    topFlopMetric = 'sales';
    currentFilteredItems = ${JSON.stringify(mockItems)};
    renderParetoTablePage();
  `, ctx);

  const tbody = elements.get('pareto-table-body');
  const dividerRows = tbody.children.filter(r => r.classList.contains('table-divider-row'));
  assert(dividerRows.length === 2, `Expected 2 divider rows, found ${dividerRows.length}`);
  assert(dividerRows[0].classList.contains('divider-top-50'), 'First divider must be top-50');
  assert(dividerRows[1].classList.contains('divider-flop-50'), 'Second divider must be flop-50');

  // Verify divider spans 10 columns
  assert(dividerRows[0].innerHTML.includes('colspan="10"'), 'Top divider must have colspan 10');
  assert(dividerRows[1].innerHTML.includes('colspan="10"'), 'Flop divider must have colspan 10');

  // Verify rank badges
  const html = tbody.innerHTML;
  assert(html.includes('badge-top-rank') && html.includes('Top #1'), 'Top rank badge missing');
  assert(html.includes('badge-flop-rank') && html.includes('Flop #1'), 'Flop rank badge missing');

  // Verify pagination disabled
  assert(elements.get('btn-prev-page').disabled === true, 'Prev page must be disabled in TOP_FLOP mode');
  assert(elements.get('btn-next-page').disabled === true, 'Next page must be disabled in TOP_FLOP mode');
});

// -------------------------------------------------------------
// SUITE 3: Navigation Resilience (switchNav)
// -------------------------------------------------------------

runTest('Navigation: switchNav gracefully handles non-existent view IDs without throwing', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`switchNav('invalid_view_9999');`, ctx);
  // Active view should remain safe without throwing
  assert(elements.get('view-dashboard').classList.contains('active'), 'Dashboard should remain active on invalid viewId');
});

runTest('Navigation: switchNav handles null and empty string safely', () => {
  const { ctx } = createTestEnvironment();
  vm.runInContext(`switchNav(null); switchNav(''); switchNav(undefined);`, ctx);
  // Should complete without throwing
});

runTest('Navigation: switchNav activates view-pb and syncs sidebar & mobile data-nav buttons', () => {
  const { ctx, elements } = createTestEnvironment();
  vm.runInContext(`switchNav('pb');`, ctx);
  assert(elements.get('view-pb').classList.contains('active'), 'view-pb must be active');
  assert(elements.get('btn-nav-pb').classList.contains('active'), 'Sidebar PB button must be active');
  assert(elements.get('btn-mob-pb').classList.contains('active'), 'Mobile PB button must be active');
  assert(!elements.get('btn-nav-dash').classList.contains('active'), 'Sidebar dashboard must be inactive');
});

runTest('Navigation: switchNav activates all standard tabs and updates title headers', () => {
  const { ctx, elements } = createTestEnvironment();
  const tabs = [
    { id: 'dashboard', title: 'Dashboard Ringkasan' },
    { id: 'pareto', title: 'Analisis Pareto' },
    { id: 'pb', title: 'Order PB' },
    { id: 'trend', title: 'Tren Penjualan 12 Bulan' }
  ];
  for (const t of tabs) {
    vm.runInContext(`switchNav('${t.id}');`, ctx);
    assert(elements.get(`view-${t.id}`).classList.contains('active'), `view-${t.id} must be active`);
    assert(elements.get('page-title-text').textContent.includes(t.title), `Title for ${t.id} incorrect`);
  }
});

// -------------------------------------------------------------
// SUITE 4: Trend Autocomplete Classification (BUG-1 Regression)
// -------------------------------------------------------------

runTest('Trend: renderTrendAutocompleteDropdown labels PLU_74/GROSIR_74 without is_74 and with is_74 as Fresh Titan', () => {
  const { ctx, elements } = createTestEnvironment();
  const mockItems = [
    {
      plu: '7400270',
      name: 'TITAN TELUR BEBEK (NO is_74)',
      pareto_class: 'A',
      sales_amount: 250000,
      qty_sold: 15,
      category_type: 'PLU_74',
      category_code: 'GROSIR_74'
    },
    {
      plu: '7400280',
      name: 'TITAN GROSIR CODE ONLY',
      pareto_class: 'B',
      sales_amount: 120000,
      qty_sold: 8,
      category_code: 'GROSIR_74'
    },
    {
      plu: '7400010',
      name: 'TITAN WITH IS_74 FLAG',
      pareto_class: 'A',
      sales_amount: 300000,
      qty_sold: 20,
      is_74: true
    },
    {
      plu: '0007770',
      name: 'K/API KOPI SPC.60GR',
      pareto_class: 'A',
      sales_amount: 212500,
      qty_sold: 25,
      is_74: false,
      category_type: 'REGULER_DC',
      category_code: 'MINUMAN'
    }
  ];
  vm.runInContext(`renderTrendAutocompleteDropdown(${JSON.stringify(mockItems)});`, ctx);
  const dropdown = elements.get('trend-autocomplete-dropdown');
  assert(dropdown.children.length === 4, `Expected 4 dropdown rows, got ${dropdown.children.length}`);
  assert(dropdown.children[0].innerHTML.includes('Fresh Titan') && !dropdown.children[0].innerHTML.includes('Reguler DC'), 'PLU_74 without is_74 must show Fresh Titan');
  assert(dropdown.children[1].innerHTML.includes('Fresh Titan') && !dropdown.children[1].innerHTML.includes('Reguler DC'), 'GROSIR_74 without is_74 must show Fresh Titan');
  assert(dropdown.children[2].innerHTML.includes('Fresh Titan') && !dropdown.children[2].innerHTML.includes('Reguler DC'), 'is_74=true must show Fresh Titan');
  assert(dropdown.children[3].innerHTML.includes('Reguler DC') && !dropdown.children[3].innerHTML.includes('Fresh Titan'), 'REGULER_DC item must show Reguler DC');
});

// Output Summary Report
const passed = testResults.filter(t => t.status === 'PASS').length;
const failed = testResults.filter(t => t.status === 'FAIL').length;
const report = {
  total: testResults.length,
  passed,
  failed,
  success: failed === 0,
  results: testResults
};

console.log(JSON.stringify(report, null, 2));
process.exit(failed === 0 ? 0 : 1);
