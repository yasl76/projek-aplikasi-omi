/**
 * ttn.js - Dedicated TTN (Titan / Grosir 74 / Divisi 550) Stock Tracking & Shopping Checklist Controller (Pareto Studio v3.6.2)
 * Features:
 * - Shelf-life profile & velocity-based Min Stock / Safety Stock (AUTO) or fixed threshold (MANUAL)
 * - 1-click BKL & Jasa (Unlimited) toggle pills + hide filters
 * - Per-row & select-all Checkboxes + quick-select shortcuts
 * - 10-option persistent "Jenis Barang" dropdown per row
 * - Interactive Stock Rule & Global TTN Settings modal (#ttn-stock-rule-modal)
 * - Pre-export Shopping Preview modal (#ttn-export-preview-modal) with persistent Qty Belanja draft
 * - Legacy exportTtnExcel(qtyOverrides = null) direct callability preserved
 */

let currentTtnDate = null;
let currentTtnStatusFilter = 'ALL'; // 'ALL', 'AVAILABLE', 'MENIPIS', 'OOS'
let currentTtnSearchQuery = '';
let currentTtnHideBkl = false;
let ttnHideBklInitialized = false;
let currentTtnHideService = true;
let ttnHideServiceInitialized = false;
let currentTtnStockMode = 'AUTO'; // 'AUTO' | 'MANUAL'
let ttnStockModeInitialized = false;
let currentTtnLowThreshold = 3;
let ttnLowThresholdInitialized = false;
let currentTtnSortBy = 'STATUS_URGENCY';
let ttnSortInitialized = false;
let currentTtnSafetyDays = 7;
let currentTtnLeadDays = 2;
let currentTtnFruitSafetyDays = 5;
let cachedTtnData = null;
let ttnSearchTimer = null;
let selectedTtnPlus = new Set(); // Set of checked 7-digit PLU strings
let ttnStockRuleActivePlu = '';
let ttnExportPreviewQtyDraft = {}; // Map plu -> string/number draft while #ttn-export-preview-modal is open

const TTN_VALID_SORT_MODES = new Set([
  'STATUS_URGENCY',
  'DAYS_LEFT_ASC',
  'SALES_DESC',
  'SALES_ASC',
  'STOCK_ASC',
  'STOCK_DESC',
  'SOLD_DESC',
  'SOLD_ASC',
  'JENIS_ASC',
  'PARETO_ASC',
  'NAME_ASC',
  'NAME_DESC',
]);

const TTN_SORT_LABELS = {
  STATUS_URGENCY: 'Status (Habis → Menipis → Tersedia)',
  DAYS_LEFT_ASC: 'Sisa Hari Terpendek',
  SALES_DESC: 'Omzet Terbesar',
  SALES_ASC: 'Omzet Terkecil',
  STOCK_ASC: 'Sisa Stok Terkecil',
  STOCK_DESC: 'Sisa Stok Terbesar',
  SOLD_DESC: 'Terjual Terbanyak',
  SOLD_ASC: 'Terjual Paling Sedikit',
  JENIS_ASC: 'Kelompok Jenis Barang',
  PARETO_ASC: 'Kelas Pareto (A → B → C)',
  NAME_ASC: 'Nama Barang (A → Z)',
  NAME_DESC: 'Nama Barang (Z → A)',
};

const TTN_JENIS_OPTIONS = [
  'Susu',
  'Roti & Bakery',
  'Buah & Fresh',
  'Minuman',
  'Sembako & Dapur',
  'Snack',
  'Personal Care & Medis',
  'Home Care',
  'Rokok',
  'ATK / Lainnya'
];

function escapeTtnJs(str) {
  return String(str || '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '\\"')
    .replace(/\r/g, '\\r')
    .replace(/\n/g, '\\n')
    .replace(/</g, '\\x3C')
    .replace(/>/g, '\\x3E');
}

function escapeTtnAttrJs(str) {
  return escapeTtnHtml(escapeTtnJs(str));
}

function escapeTtnHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function formatTtnDateLabel(isoDate) {
  if (!isoDate) return '-';
  const parts = String(isoDate).trim().split('-');
  if (parts.length === 3) {
    const monthNames = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
    const mIdx = parseInt(parts[1], 10);
    return `${parts[2]} ${monthNames[mIdx] || parts[1]} ${parts[0]}`;
  }
  return isoDate;
}

function getTtnMinDaysForItem(item) {
  if (item && item.min_days !== undefined && item.min_days !== null && isFinite(Number(item.min_days))) {
    return Number(item.min_days);
  }
  const prof = String((item && item.shelf_profile) || 'REGULER').trim().toUpperCase();
  if (prof === 'BUAH_POTONG') return 1;
  if (prof === 'BUAH_UTUH') return 2;
  if (prof === 'JASA') return 0;
  return (Number(currentTtnLeadDays) || 2) + 1;
}

function classifyTtnRowStatus(item) {
  if (!item) return 'TERSEDIA';
  const rawSimple = String(item.stock_status_simple || '').trim().toUpperCase();
  if (Boolean(item.is_ttn_service) || rawSimple === 'JASA') {
    return 'JASA';
  }

  const stk = Number(item.qty_stock) || 0;
  const isDef = Boolean(item.is_deficit) || stk < 0;

  if (currentTtnStockMode === 'MANUAL') {
    if (isDef) return 'DEFISIT';
    if (stk === 0) return 'HABIS';
    if (stk <= currentTtnLowThreshold) return 'MENIPIS';
    return 'TERSEDIA';
  }

  if (
    rawSimple === 'DEFISIT' ||
    rawSimple === 'HABIS' ||
    rawSimple === 'KOSONG_PASIF' ||
    rawSimple === 'MENIPIS' ||
    rawSimple === 'TERSEDIA'
  ) {
    return rawSimple;
  }

  if (isDef) return 'DEFISIT';
  const vTier = String(item.velocity_tier || '').trim().toUpperCase();
  const isDead = (vTier === 'DEAD') || Boolean(item.is_passive_empty);
  const isNew = Boolean(item.is_new_item) || vTier === 'NEW';
  if (stk === 0) {
    if (isDead && !isNew) return 'KOSONG_PASIF';
    return 'HABIS';
  }
  const minStk = (item.min_stock !== undefined && item.min_stock !== null)
    ? Number(item.min_stock)
    : currentTtnLowThreshold;
  if (!isDead && minStk > 0 && stk <= minStk) {
    return 'MENIPIS';
  }
  return 'TERSEDIA';
}

function getEffectiveTtnMinSafety(item) {
  if (!item || classifyTtnRowStatus(item) === 'JASA') {
    return { min: 0, safety: 0, isDead: false };
  }
  const autoMin = Number(item.min_stock) || 0;
  const autoSafety = Number(item.safety_stock) || 0;
  if (currentTtnStockMode === 'MANUAL') {
    const m = Math.max(1, Number(currentTtnLowThreshold) || 3);
    const s = Math.max(m + 1, autoSafety);
    return { min: m, safety: s, isDead: false };
  }
  const vTier = String(item.velocity_tier || '').trim().toUpperCase();
  const isDead = (vTier === 'DEAD') || (item.min_stock !== undefined && autoMin === 0 && autoSafety === 0);
  if (isDead) {
    return { min: 0, safety: 0, isDead: true };
  }
  return { min: autoMin, safety: autoSafety, isDead: false };
}

function getEffectiveTtnDaysLeft(item) {
  if (!item) return 999.0;
  const st = classifyTtnRowStatus(item);
  if (st === 'JASA') return 999.0;
  if (st === 'HABIS' || st === 'DEFISIT') return 0.0;
  const hasVelProp = item.velocity_daily !== undefined && item.velocity_daily !== null;
  const vel = hasVelProp ? Number(item.velocity_daily) : NaN;
  if (hasVelProp && (!isFinite(vel) || vel <= 0)) {
    return 999.0;
  }
  if (item.days_left !== undefined && item.days_left !== null && isFinite(Number(item.days_left))) {
    return Number(item.days_left);
  }
  if (isFinite(vel) && vel > 0) {
    const stk = Number(item.qty_stock) || 0;
    return stk > 0 ? Math.round((stk / vel) * 10) / 10 : 0.0;
  }
  return 999.0;
}

function getTtnScopeItems() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  return allItems.filter(it => {
    if (currentTtnHideBkl && Boolean(it && it.is_ttn_bkl)) return false;
    if (currentTtnHideService && classifyTtnRowStatus(it) === 'JASA') return false;
    return true;
  });
}

function computeTtnLiveKpi(scopeItems) {
  const list = Array.isArray(scopeItems) ? scopeItems : [];
  let safeStockSku = 0;
  let lowStockSku = 0;
  let oosSku = 0;
  let deficitSku = 0;
  let passiveOosSku = 0;
  let totalSales = 0;
  let totalQtySold = 0;
  let totalStockQty = 0;

  for (let i = 0; i < list.length; i++) {
    const it = list[i];
    const st = classifyTtnRowStatus(it);
    if (st === 'JASA') continue;

    const stk = Number(it.qty_stock) || 0;
    if (st === 'DEFISIT') {
      oosSku++;
      deficitSku++;
    } else if (st === 'HABIS') {
      oosSku++;
    } else if (st === 'KOSONG_PASIF') {
      passiveOosSku++;
    } else if (st === 'MENIPIS') {
      lowStockSku++;
    } else {
      safeStockSku++;
    }

    totalSales += Number(it.sales_amount) || 0;
    totalQtySold += Number(it.qty_sold) || 0;
    totalStockQty += stk;
  }

  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : list;
  const serviceSku = allItems.reduce((acc, it) => {
    if (currentTtnHideBkl && Boolean(it && it.is_ttn_bkl)) return acc;
    return acc + (classifyTtnRowStatus(it) === 'JASA' ? 1 : 0);
  }, 0);

  const inStockSku = safeStockSku + lowStockSku;
  const totalSku = safeStockSku + lowStockSku + oosSku + passiveOosSku;
  const oosRate = totalSku > 0 ? Math.round((oosSku / totalSku) * 10000) / 100 : 0.0;

  return {
    total_sku: totalSku,
    in_stock_sku: inStockSku,
    safe_stock_sku: safeStockSku,
    low_stock_sku: lowStockSku,
    oos_sku: oosSku,
    deficit_sku: deficitSku,
    passive_oos_sku: passiveOosSku,
    service_sku: serviceSku,
    oos_rate_pct: oosRate,
    total_sales: totalSales,
    total_qty_sold: totalQtySold,
    total_stock_qty: totalStockQty,
  };
}

function syncTtnStockModeUI() {
  const modeSel = document.getElementById('ttn-stock-mode-select');
  if (modeSel) modeSel.value = currentTtnStockMode;

  const isManual = (currentTtnStockMode === 'MANUAL');
  const thInp = document.getElementById('ttn-low-threshold-input');
  if (thInp) {
    thInp.disabled = !isManual;
  }
  const chip = document.getElementById('ttn-low-threshold-chip');
  if (chip && chip.classList) {
    if (isManual) chip.classList.remove('is-disabled');
    else chip.classList.add('is-disabled');
  }
}

async function onTtnStockModeChange(rawMode) {
  const mode = String(rawMode || 'AUTO').trim().toUpperCase() === 'MANUAL' ? 'MANUAL' : 'AUTO';
  currentTtnStockMode = mode;
  ttnStockModeInitialized = true;
  syncTtnStockModeUI();

  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    try {
      await window.pywebview.api.save_pb_settings({ ttn_stock_mode: mode });
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_ttn_stock_tracking === 'function') {
        await loadTtnStockData(currentTtnDate);
      }
    } catch (_err) {
      // Abaikan error penyimpanan agar UI tetap responsif
    }
  }
}

function onTtnLowThresholdChange(rawVal) {
  let parsed = parseInt(rawVal, 10);
  if (isNaN(parsed) || parsed < 1) parsed = 1;
  if (parsed > 50) parsed = 50;
  currentTtnLowThreshold = parsed;
  ttnLowThresholdInitialized = true;
  const inp = document.getElementById('ttn-low-threshold-input');
  if (inp) inp.value = String(parsed);

  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ ttn_low_stock_threshold: parsed }).catch(() => {});
  }
}

function normalizeTtnSortMode(rawMode) {
  const m = String(rawMode || 'STATUS_URGENCY').trim().toUpperCase();
  return TTN_VALID_SORT_MODES.has(m) ? m : 'STATUS_URGENCY';
}

function sortTtnItemsList(list, sortMode) {
  const arr = Array.isArray(list) ? list.slice() : [];
  const mode = normalizeTtnSortMode(sortMode);
  const urgencyOrder = { HABIS: 0, DEFISIT: 0, MENIPIS: 1, TERSEDIA: 2, KOSONG_PASIF: 3, JASA: 4 };
  const daysLeftOrder = { HABIS: 0, DEFISIT: 0, MENIPIS: 1, TERSEDIA: 1, KOSONG_PASIF: 2, JASA: 3 };
  const pOrder = { A: 0, B: 1, C: 2 };

  arr.sort((a, b) => {
    const stkA = Number(a.qty_stock) || 0;
    const stkB = Number(b.qty_stock) || 0;
    const salesA = Number(a.sales_amount) || 0;
    const salesB = Number(b.sales_amount) || 0;
    const soldA = Number(a.qty_sold) || 0;
    const soldB = Number(b.qty_sold) || 0;
    const nameA = String(a.name || '').trim().toLowerCase();
    const nameB = String(b.name || '').trim().toLowerCase();

    if (mode === 'DAYS_LEFT_ASC') {
      const stA = classifyTtnRowStatus(a);
      const stB = classifyTtnRowStatus(b);
      const ba = daysLeftOrder[stA] ?? 1;
      const bb = daysLeftOrder[stB] ?? 1;
      if (ba !== bb) return ba - bb;
      if (ba === 1) {
        const dlA = getEffectiveTtnDaysLeft(a);
        const dlB = getEffectiveTtnDaysLeft(b);
        if (dlA !== dlB) return dlA - dlB;
      }
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'SALES_DESC') {
      if (salesB !== salesA) return salesB - salesA;
      if (soldB !== soldA) return soldB - soldA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'SALES_ASC') {
      if (salesA !== salesB) return salesA - salesB;
      if (soldA !== soldB) return soldA - soldB;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'STOCK_ASC') {
      if (stkA !== stkB) return stkA - stkB;
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'STOCK_DESC') {
      if (stkB !== stkA) return stkB - stkA;
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'SOLD_DESC') {
      if (soldB !== soldA) return soldB - soldA;
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'SOLD_ASC') {
      if (soldA !== soldB) return soldA - soldB;
      if (salesA !== salesB) return salesA - salesB;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'JENIS_ASC') {
      const jA = String(a.ttn_jenis || a.category_label || 'ATK / Lainnya').trim().toLowerCase();
      const jB = String(b.ttn_jenis || b.category_label || 'ATK / Lainnya').trim().toLowerCase();
      const jCmp = jA.localeCompare(jB);
      if (jCmp !== 0) return jCmp;
      const sa = urgencyOrder[classifyTtnRowStatus(a)] ?? 2;
      const sb = urgencyOrder[classifyTtnRowStatus(b)] ?? 2;
      if (sa !== sb) return sa - sb;
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'PARETO_ASC') {
      const pa = pOrder[String(a.pareto_class || 'C').toUpperCase()] ?? 3;
      const pb = pOrder[String(b.pareto_class || 'C').toUpperCase()] ?? 3;
      if (pa !== pb) return pa - pb;
      if (salesB !== salesA) return salesB - salesA;
      return nameA.localeCompare(nameB);
    }
    if (mode === 'NAME_ASC') {
      const cmp = nameA.localeCompare(nameB);
      return cmp !== 0 ? cmp : (salesB - salesA);
    }
    if (mode === 'NAME_DESC') {
      const cmp = nameB.localeCompare(nameA);
      return cmp !== 0 ? cmp : (salesB - salesA);
    }

    // Default STATUS_URGENCY: Habis/Defisit (0) -> Menipis (1) -> Tersedia (2) -> Kosong Pasif (3) -> Jasa (4)
    const sa = urgencyOrder[classifyTtnRowStatus(a)] ?? 2;
    const sb = urgencyOrder[classifyTtnRowStatus(b)] ?? 2;
    if (sa !== sb) return sa - sb;
    if (sa === 1) {
      if (currentTtnStockMode === 'MANUAL') {
        if (stkA !== stkB) return stkA - stkB;
      } else {
        const dlA = getEffectiveTtnDaysLeft(a);
        const dlB = getEffectiveTtnDaysLeft(b);
        if (dlA !== dlB) return dlA - dlB;
      }
    }
    if (salesB !== salesA) return salesB - salesA;
    return nameA.localeCompare(nameB);
  });

  return arr;
}

function updateTtnSortHeaderUI() {
  const mode = normalizeTtnSortMode(currentTtnSortBy);
  const sel = document.getElementById('ttn-sort-select');
  if (sel) sel.value = mode;

  if (typeof document === 'undefined' || typeof document.querySelectorAll !== 'function') return;
  const colMeta = {
    SALES_DESC: { col: 'SALES', arrow: '↓' },
    SALES_ASC: { col: 'SALES', arrow: '↑' },
    STOCK_ASC: { col: 'STOCK', arrow: '↑' },
    STOCK_DESC: { col: 'STOCK', arrow: '↓' },
    DAYS_LEFT_ASC: { col: 'STOCK', arrow: '⏳' },
    SOLD_DESC: { col: 'SOLD', arrow: '↓' },
    SOLD_ASC: { col: 'SOLD', arrow: '↑' },
    NAME_ASC: { col: 'NAME', arrow: '↑' },
    NAME_DESC: { col: 'NAME', arrow: '↓' },
    JENIS_ASC: { col: 'JENIS', arrow: '↑' },
    PARETO_ASC: { col: 'PARETO', arrow: '↑' },
    STATUS_URGENCY: { col: 'STATUS', arrow: '↓' },
  };
  const active = colMeta[mode] || colMeta.STATUS_URGENCY;
  const ths = document.querySelectorAll('#ttn-table thead th[data-sort-col]');
  ths.forEach((th) => {
    const col = th.getAttribute ? th.getAttribute('data-sort-col') : '';
    const isActive = (col === active.col);
    if (th.classList) {
      if (isActive) th.classList.add('ttn-sort-active');
      else th.classList.remove('ttn-sort-active');
    }
    const arrowEl = th.querySelector ? th.querySelector('.ttn-sort-arrow') : null;
    if (arrowEl) {
      arrowEl.textContent = isActive ? active.arrow : '↕';
    }
  });
}

function onTtnSortChange(rawMode) {
  const mode = normalizeTtnSortMode(rawMode);
  currentTtnSortBy = mode;
  ttnSortInitialized = true;
  updateTtnSortHeaderUI();
  renderTtnTable();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ ttn_default_sort: mode }).catch(() => {});
  }
}

function toggleTtnColumnSort(colKey) {
  const col = String(colKey || '').trim().toUpperCase();
  const cur = normalizeTtnSortMode(currentTtnSortBy);
  let next = 'STATUS_URGENCY';
  if (col === 'SALES') {
    next = (cur === 'SALES_DESC') ? 'SALES_ASC' : 'SALES_DESC';
  } else if (col === 'STOCK') {
    next = (cur === 'STOCK_ASC') ? 'STOCK_DESC' : 'STOCK_ASC';
  } else if (col === 'SOLD') {
    next = (cur === 'SOLD_DESC') ? 'SOLD_ASC' : 'SOLD_DESC';
  } else if (col === 'NAME') {
    next = (cur === 'NAME_ASC') ? 'NAME_DESC' : 'NAME_ASC';
  } else if (col === 'JENIS') {
    next = 'JENIS_ASC';
  } else if (col === 'PARETO') {
    next = 'PARETO_ASC';
  } else if (col === 'STATUS') {
    next = 'STATUS_URGENCY';
  }
  onTtnSortChange(next);
}

function updateTtnQuickInfoUI(bklCount, serviceCount) {
  const quickInfo = document.getElementById('ttn-table-quick-info');
  if (!quickInfo) return;
  const parts = [];
  if (currentTtnHideBkl && bklCount > 0) parts.push(`${formatNum(bklCount)} BKL disembunyikan`);
  if (currentTtnHideService && serviceCount > 0) parts.push(`${formatNum(serviceCount)} Jasa disembunyikan`);
  quickInfo.textContent = parts.join(' • ');
}

function updateTtnBklCounterUI() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  const bklCount = allItems.reduce((acc, it) => acc + (Boolean(it && it.is_ttn_bkl) ? 1 : 0), 0);
  const serviceCount = allItems.reduce((acc, it) => acc + (classifyTtnRowStatus(it) === 'JASA' ? 1 : 0), 0);
  const cntEl = document.getElementById('ttn-cnt-bkl');
  if (cntEl) cntEl.textContent = `(${formatNum(bklCount)})`;
  const cb = document.getElementById('ttn-hide-bkl');
  if (cb) cb.checked = Boolean(currentTtnHideBkl);
  updateTtnQuickInfoUI(bklCount, serviceCount);
}

function updateTtnServiceCounterUI() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  const bklCount = allItems.reduce((acc, it) => acc + (Boolean(it && it.is_ttn_bkl) ? 1 : 0), 0);
  const serviceCount = allItems.reduce((acc, it) => acc + (classifyTtnRowStatus(it) === 'JASA' ? 1 : 0), 0);
  const cntEl = document.getElementById('ttn-cnt-service');
  if (cntEl) cntEl.textContent = `(${formatNum(serviceCount)})`;
  const cb = document.getElementById('ttn-hide-service');
  if (cb) cb.checked = Boolean(currentTtnHideService);
  updateTtnQuickInfoUI(bklCount, serviceCount);
}

function pruneHiddenItemsFromSelection() {
  if (!cachedTtnData || !Array.isArray(cachedTtnData.items)) return;
  cachedTtnData.items.forEach(it => {
    if (currentTtnHideBkl && Boolean(it && it.is_ttn_bkl)) {
      selectedTtnPlus.delete(String(it.plu));
    }
    if (currentTtnHideService && classifyTtnRowStatus(it) === 'JASA') {
      selectedTtnPlus.delete(String(it.plu));
    }
  });
}

function pruneHiddenBklFromSelection() {
  pruneHiddenItemsFromSelection();
}

function updateTtnExportButtonCount() {
  const scopeItems = getTtnScopeItems();
  const visiblePluSet = new Set(scopeItems.map(it => String(it.plu)));
  let visibleSelectedCount = 0;
  selectedTtnPlus.forEach(p => {
    if (visiblePluSet.has(p)) visibleSelectedCount++;
  });
  const labelEl = document.getElementById('btn-ttn-export-label');
  if (labelEl) {
    labelEl.textContent = `Ekspor Excel TTN (${visibleSelectedCount})`;
  }
  const masterCb = document.getElementById('ttn-select-all-cb');
  if (masterCb) {
    masterCb.checked = (scopeItems.length > 0 && visibleSelectedCount >= scopeItems.length);
  }
}

async function onTtnHideBklChange(checked) {
  currentTtnHideBkl = Boolean(checked);
  ttnHideBklInitialized = true;
  if (currentTtnHideBkl) {
    pruneHiddenItemsFromSelection();
  }
  updateTtnBklCounterUI();
  updateTtnServiceCounterUI();
  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ ttn_hide_bkl_default: currentTtnHideBkl }).catch(() => {});
  }
}

async function onTtnHideServiceChange(checked) {
  currentTtnHideService = Boolean(checked);
  ttnHideServiceInitialized = true;
  if (currentTtnHideService) {
    pruneHiddenItemsFromSelection();
  }
  updateTtnServiceCounterUI();
  updateTtnBklCounterUI();
  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ ttn_hide_service_default: currentTtnHideService }).catch(() => {});
  }
}

async function toggleTtnItemBkl(plu, nextIsBkl, itemName) {
  const cleanPlu = String(plu || '').trim();
  const bklBool = Boolean(nextIsBkl);
  if (!cleanPlu) return;

  if (cachedTtnData && Array.isArray(cachedTtnData.items)) {
    const found = cachedTtnData.items.find(it => String(it.plu) === cleanPlu);
    if (found) {
      found.is_ttn_bkl = bklBool;
      found.ttn_bkl_source = 'CUSTOM';
      found.ttn_bkl_supplier = bklBool ? (found.ttn_bkl_supplier || 'Manual BKL') : '';
    }
  }
  if (bklBool && currentTtnHideBkl) {
    selectedTtnPlus.delete(cleanPlu);
  }

  updateTtnBklCounterUI();
  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.set_ttn_bkl_override === 'function') {
      const res = await window.pywebview.api.set_ttn_bkl_override(cleanPlu, bklBool, itemName || '');
      if (res && res.success) {
        showToast(bklBool
          ? `PLU ${cleanPlu} ditandai BKL (disembunyikan saat filter aktif).`
          : `PLU ${cleanPlu} ditandai Non-BKL (selalu tampil di rekap).`);
      }
    }
  } catch (err) {
    console.error('Gagal menyimpan status BKL TTN:', err);
  }
}

async function toggleTtnItemService(plu, nextIsService, itemName) {
  const cleanPlu = String(plu || '').trim();
  const serviceBool = Boolean(nextIsService);
  if (!cleanPlu) return;

  if (cachedTtnData && Array.isArray(cachedTtnData.items)) {
    const found = cachedTtnData.items.find(it => String(it.plu) === cleanPlu);
    if (found) {
      found.is_ttn_service = serviceBool;
      found.ttn_service_source = 'CUSTOM';
      if (serviceBool) {
        found.stock_status_simple = 'JASA';
        found.shelf_profile = 'JASA';
        found.velocity_tier = 'JASA';
        found.min_stock = 0;
        found.safety_stock = 0;
        found.saran_beli_pcs = 0;
        found.gap_to_safety_pcs = 0;
        found.is_oos = false;
        found.is_low_stock = false;
      } else {
        found.stock_status_simple = '';
      }
    }
  }
  if (serviceBool && currentTtnHideService) {
    selectedTtnPlus.delete(cleanPlu);
  }

  updateTtnServiceCounterUI();
  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.set_ttn_service_override === 'function') {
      const res = await window.pywebview.api.set_ttn_service_override(cleanPlu, serviceBool, itemName || '');
      if (res && res.success) {
        showToast(serviceBool
          ? `PLU ${cleanPlu} ditandai Jasa / Unlimited (keluar dari alert stok habis).`
          : `PLU ${cleanPlu} ditandai Barang Fisik (masuk hitungan stok).`);
        if (!serviceBool) {
          await loadTtnStockData(currentTtnDate);
        }
      }
    }
  } catch (err) {
    console.error('Gagal menyimpan status Jasa TTN:', err);
  }
}

async function loadTtnStockData(targetDate = null) {
  try {
    const tbody = document.getElementById('ttn-table-body');
    if (!cachedTtnData && tbody) {
      tbody.innerHTML = '<tr><td colspan="12" class="center" style="padding: 36px; color: #94A3B8;">Memuat data pelacakan stok TTN...</td></tr>';
    }

    const dateToQuery = targetDate || currentTtnDate || null;
    const periodId = (typeof currentPeriodId !== 'undefined') ? currentPeriodId : null;

    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.get_ttn_stock_tracking) {
      console.warn('API get_ttn_stock_tracking tidak tersedia.');
      return;
    }

    const res = await window.pywebview.api.get_ttn_stock_tracking(dateToQuery, 'ALL', '', periodId);
    if (!res || !res.success) {
      const errMsg = res ? res.error : 'Gagal memuat data stok TTN.';
      if (tbody) tbody.innerHTML = `<tr><td colspan="12" class="center" style="padding: 30px; color: #DC2626;">Error: ${escapeTtnHtml(errMsg)}</td></tr>`;
      showToast(errMsg, true);
      return;
    }

    cachedTtnData = res;
    currentTtnDate = res.selected_date || (res.dates && res.dates[0]) || null;

    if (!ttnHideBklInitialized && res.ttn_hide_bkl_default !== undefined) {
      currentTtnHideBkl = Boolean(res.ttn_hide_bkl_default);
      ttnHideBklInitialized = true;
    }
    if (!ttnHideServiceInitialized && res.ttn_hide_service_default !== undefined) {
      currentTtnHideService = Boolean(res.ttn_hide_service_default);
      ttnHideServiceInitialized = true;
    }
    if (!ttnStockModeInitialized && res.ttn_stock_mode !== undefined) {
      currentTtnStockMode = String(res.ttn_stock_mode).trim().toUpperCase() === 'MANUAL' ? 'MANUAL' : 'AUTO';
      ttnStockModeInitialized = true;
    }
    if (!ttnLowThresholdInitialized && res.ttn_low_stock_threshold !== undefined) {
      const th = parseInt(res.ttn_low_stock_threshold, 10);
      if (!isNaN(th) && th >= 1 && th <= 50) {
        currentTtnLowThreshold = th;
      }
      ttnLowThresholdInitialized = true;
    }
    if (res.ttn_safety_days !== undefined && isFinite(Number(res.ttn_safety_days))) {
      currentTtnSafetyDays = Number(res.ttn_safety_days);
    }
    if (res.ttn_lead_days !== undefined && isFinite(Number(res.ttn_lead_days))) {
      currentTtnLeadDays = Number(res.ttn_lead_days);
    }
    if (res.ttn_fruit_safety_days !== undefined && isFinite(Number(res.ttn_fruit_safety_days))) {
      currentTtnFruitSafetyDays = Number(res.ttn_fruit_safety_days);
    }

    const thInp = document.getElementById('ttn-low-threshold-input');
    if (thInp) thInp.value = String(currentTtnLowThreshold);
    syncTtnStockModeUI();

    if (!ttnSortInitialized && res.ttn_default_sort !== undefined) {
      currentTtnSortBy = normalizeTtnSortMode(res.ttn_default_sort);
      ttnSortInitialized = true;
    }
    updateTtnSortHeaderUI();

    const scopeItems = getTtnScopeItems();

    // Initial auto-select on first load: ONLY active HABIS / DEFISIT in scopeItems (never JASA or KOSONG_PASIF)
    if (selectedTtnPlus.size === 0 && scopeItems.length > 0) {
      scopeItems.forEach(it => {
        const st = classifyTtnRowStatus(it);
        if (st === 'HABIS' || st === 'DEFISIT') {
          selectedTtnPlus.add(String(it.plu));
        }
      });
    } else {
      pruneHiddenItemsFromSelection();
    }

    populateTtnDateSelect(res.dates, currentTtnDate);
    updateTtnBklCounterUI();
    updateTtnServiceCounterUI();
    const effectiveKpi = computeTtnLiveKpi(scopeItems);
    renderTtnKpis(effectiveKpi);
    updateTtnStatusPillCounts(effectiveKpi);
    renderTtnTable();
    updateTtnExportButtonCount();
  } catch (err) {
    console.error('Error saat memuat data stok TTN:', err);
    showToast('Gagal memuat data stok TTN: ' + err, true);
    const tbody = document.getElementById('ttn-table-body');
    if (tbody) {
      tbody.innerHTML = `<tr><td colspan="12" class="center" style="padding: 30px; color: #DC2626;">Terjadi kesalahan saat memuat data: ${escapeTtnHtml(err)}</td></tr>`;
    }
  }
}

function populateTtnDateSelect(dates, selectedDate) {
  const sel = document.getElementById('ttn-date-select');
  if (!sel) return;
  sel.innerHTML = '';

  if (!dates || dates.length === 0) {
    sel.appendChild(new Option('Tidak ada tanggal', ''));
    return;
  }

  dates.forEach((d, idx) => {
    const label = `${formatTtnDateLabel(d)}${idx === 0 ? ' (Terbaru)' : ''}`;
    const opt = new Option(label, d);
    if (d === selectedDate) {
      opt.selected = true;
    }
    sel.appendChild(opt);
  });
}

function renderTtnKpis(kpi) {
  if (!kpi) return;

  const totalEl = document.getElementById('ttn-kpi-total');
  const inStockEl = document.getElementById('ttn-kpi-in-stock');
  const menipisEl = document.getElementById('ttn-kpi-menipis');
  const oosEl = document.getElementById('ttn-kpi-oos');
  const rateEl = document.getElementById('ttn-kpi-oos-rate');

  const totalSub = document.getElementById('ttn-kpi-total-sub');
  const inStockSub = document.getElementById('ttn-kpi-in-stock-sub');
  const menipisSub = document.getElementById('ttn-kpi-menipis-sub');
  const oosSub = document.getElementById('ttn-kpi-oos-sub');
  const rateSub = document.getElementById('ttn-kpi-oos-rate-sub');

  const safeCount = (kpi.safe_stock_sku !== undefined && kpi.safe_stock_sku !== null)
    ? kpi.safe_stock_sku
    : (kpi.in_stock_sku || 0);
  const lowCount = kpi.low_stock_sku || 0;

  if (totalEl) totalEl.textContent = `${formatNum(kpi.total_sku || 0)} SKU`;
  if (inStockEl) inStockEl.textContent = `${formatNum(safeCount)} SKU`;
  if (menipisEl) menipisEl.textContent = `${formatNum(lowCount)} SKU`;
  if (oosEl) oosEl.textContent = `${formatNum(kpi.oos_sku || 0)} SKU`;

  const oosRate = typeof kpi.oos_rate_pct === 'number' ? kpi.oos_rate_pct : 0.0;
  if (rateEl) rateEl.textContent = `${oosRate.toFixed(1)}%`;

  if (totalSub) {
    const svcCount = Number(kpi.service_sku) || 0;
    totalSub.textContent = svcCount > 0
      ? `Omset Fisik: ${formatRp(kpi.total_sales || 0)} • ${svcCount} Jasa`
      : `Total Omset: ${formatRp(kpi.total_sales || 0)}`;
  }
  if (inStockSub) {
    inStockSub.textContent = currentTtnStockMode === 'MANUAL'
      ? `Stok > ${currentTtnLowThreshold} pcs • Fisik: ${formatNum(kpi.total_stock_qty || 0)} Pcs`
      : `Stok di atas Min Stok • Fisik: ${formatNum(kpi.total_stock_qty || 0)} Pcs`;
  }
  if (menipisSub) {
    menipisSub.textContent = currentTtnStockMode === 'MANUAL'
      ? `Sisa stok 1–${currentTtnLowThreshold} pcs (segera beli)`
      : 'Stok ≤ Min Stok otomatis (segera beli)';
  }
  if (oosSub) {
    const defSku = kpi.deficit_sku || 0;
    const pasSku = kpi.passive_oos_sku || 0;
    const baseTxt = defSku > 0 ? `${defSku} SKU stok negatif (defisit) · Cek BPB` : 'Stok fisik 0 pcs';
    oosSub.textContent = pasSku > 0 ? `${baseTxt} • ${pasSku} pasif` : baseTxt;
  }
  if (rateSub) {
    rateSub.textContent = oosRate > 20 ? 'Tinggi: butuh restock segera' : (oosRate > 0 ? 'Normal: pantau harian' : 'Prima: 100% ketersediaan');
  }

  const rateBadge = document.getElementById('ttn-kpi-rate-badge');
  if (rateBadge) {
    if (oosRate > 20) {
      rateBadge.className = 'badge badge-down';
      rateBadge.textContent = 'Kritis';
    } else if (oosRate > 0) {
      rateBadge.className = 'badge badge-warning';
      rateBadge.textContent = 'Perhatian';
    } else {
      rateBadge.className = 'badge badge-up';
      rateBadge.textContent = 'Optimal';
    }
  }
}

function updateTtnStatusPillCounts(kpi) {
  if (!kpi) return;
  const cAll = document.getElementById('ttn-pill-count-all');
  const cAvail = document.getElementById('ttn-pill-count-available');
  const cMenipis = document.getElementById('ttn-pill-count-menipis');
  const cOos = document.getElementById('ttn-pill-count-oos');

  const safeCount = (kpi.safe_stock_sku !== undefined && kpi.safe_stock_sku !== null)
    ? kpi.safe_stock_sku
    : (kpi.in_stock_sku || 0);
  if (cAll) cAll.textContent = formatNum(kpi.total_sku || 0);
  if (cAvail) cAvail.textContent = formatNum(safeCount);
  if (cMenipis) cMenipis.textContent = formatNum(kpi.low_stock_sku || 0);
  if (cOos) cOos.textContent = formatNum(kpi.oos_sku || 0);
}

function toggleTtnRowCheckbox(plu, checked) {
  const key = String(plu || '').trim();
  if (!key) return;
  if (checked) {
    selectedTtnPlus.add(key);
  } else {
    selectedTtnPlus.delete(key);
  }
  updateTtnExportButtonCount();
}

function toggleSelectAllTtn(checked) {
  const items = getTtnScopeItems();
  if (checked) {
    items.forEach(it => selectedTtnPlus.add(String(it.plu)));
  } else {
    selectedTtnPlus.clear();
  }
  renderTtnTable();
  updateTtnExportButtonCount();
}

function selectAllMenipisTtn() {
  const items = getTtnScopeItems();
  selectedTtnPlus.clear();
  items.forEach(it => {
    if (classifyTtnRowStatus(it) === 'MENIPIS') {
      selectedTtnPlus.add(String(it.plu));
    }
  });
  renderTtnTable();
  updateTtnExportButtonCount();
  showToast(`${selectedTtnPlus.size} barang TTN Menipis dipilih.`);
}

function selectAllOosTtn() {
  const items = getTtnScopeItems();
  selectedTtnPlus.clear();
  items.forEach(it => {
    const st = classifyTtnRowStatus(it);
    if (st === 'HABIS' || st === 'DEFISIT') {
      selectedTtnPlus.add(String(it.plu));
    }
  });
  renderTtnTable();
  updateTtnExportButtonCount();
  showToast(`${selectedTtnPlus.size} barang TTN Habis dipilih.`);
}

function selectNegativeTtn() {
  const items = getTtnScopeItems();
  selectedTtnPlus.clear();
  items.forEach(it => {
    if (classifyTtnRowStatus(it) === 'DEFISIT') {
      selectedTtnPlus.add(String(it.plu));
    }
  });
  renderTtnTable();
  updateTtnExportButtonCount();
  showToast(`${selectedTtnPlus.size} barang TTN Stok Minus dipilih.`);
}

function clearTtnSelection() {
  selectedTtnPlus.clear();
  const masterCb = document.getElementById('ttn-select-all-cb');
  if (masterCb) masterCb.checked = false;
  renderTtnTable();
  updateTtnExportButtonCount();
}

async function onTtnJenisChange(plu, newJenis, itemName) {
  const cleanPlu = String(plu || '').trim();
  const cleanJenis = String(newJenis || 'ATK / Lainnya').trim();
  if (!cleanPlu) return;

  if (cachedTtnData && Array.isArray(cachedTtnData.items)) {
    const found = cachedTtnData.items.find(it => String(it.plu) === cleanPlu);
    if (found) {
      found.ttn_jenis = cleanJenis;
      found.category_label = cleanJenis;
    }
  }

  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.save_custom_category) {
      const res = await window.pywebview.api.save_custom_category(cleanPlu, 'TTN_JENIS', cleanJenis, itemName || '');
      if (res && res.success) {
        showToast(`Jenis barang PLU ${cleanPlu} disimpan: ${cleanJenis}`);
      }
    }
  } catch (err) {
    console.error('Gagal menyimpan Jenis Barang TTN:', err);
  }
}

function buildTtnStatusBadgeHtml(item, rowSt) {
  if (rowSt === 'JASA') {
    return '<span class="badge badge-ttn-service">♾️ JASA</span>';
  }
  if (rowSt === 'DEFISIT') {
    return `<span class="badge badge-ttn-deficit" title="Stok negatif — cek input BPB/LPP">DEFISIT (${formatNum(item.qty_stock)}) · Cek BPB</span>`;
  }
  if (rowSt === 'KOSONG_PASIF') {
    return '<span class="badge badge-ttn-passive" title="Barang lambat/mati tidak terjual">KOSONG PASIF</span>';
  }
  if (rowSt === 'HABIS') {
    return '<span class="badge badge-down badge-oos">HABIS (OOS)</span>';
  }
  if (rowSt === 'MENIPIS') {
    return '<span class="badge badge-warning badge-ttn-menipis">MENIPIS</span>';
  }
  return '<span class="badge badge-up badge-instock">TERSEDIA</span>';
}

function buildTtnCol7SubrowHtml(item, rowSt, safePluAttr) {
  const { min, safety, isDead } = getEffectiveTtnMinSafety(item);
  let inner = '';
  if (rowSt === 'JASA') {
    inner = '♾️ Jasa (Unlimited)';
  } else if (rowSt === 'DEFISIT') {
    inner = `⚠️ Cek BPB · Aman ${formatNum(safety)}`;
  } else if (isDead && min === 0 && safety === 0) {
    inner = 'Pasif (0/0)';
  } else {
    inner = `Min ${formatNum(min)} · Aman ${formatNum(safety)}`;
    const minDays = getTtnMinDaysForItem(item);
    const hasDays = item.days_left !== undefined && item.days_left !== null && isFinite(Number(item.days_left));
    const dl = hasDays ? Number(item.days_left) : getEffectiveTtnDaysLeft(item);
    const vel = Number(item.velocity_daily) || 0;
    const showDays = (rowSt === 'MENIPIS') || (vel > 0 && hasDays && dl <= minDays && rowSt !== 'HABIS');
    if (showDays && isFinite(dl) && dl < 999) {
      const daysText = Number(dl).toFixed(1).replace(/\.0$/, '');
      inner += ` <span class="ttn-stock-subrow-days">· ~${daysText} hr</span>`;
    }
  }
  return `<div class="ttn-stock-subrow" onclick="openTtnStockRuleModal('${safePluAttr}')" title="Klik untuk lihat alasan perhitungan &amp; atur Min / Safety Stock">${inner}</div>`;
}

function renderTtnTable() {
  const tbody = document.getElementById('ttn-table-body');
  const countInfo = document.getElementById('ttn-count-info');
  const footerSales = document.getElementById('ttn-footer-total-sales');
  if (!tbody) return;

  if (!cachedTtnData || !cachedTtnData.items) {
    tbody.innerHTML = '<tr><td colspan="12" class="center" style="padding: 30px; color: #94A3B8;">Belum ada data TTN yang dimuat.</td></tr>';
    return;
  }

  const scopeItems = getTtnScopeItems();

  const filtered = scopeItems.filter(item => {
    const rowSt = classifyTtnRowStatus(item);
    if (currentTtnStatusFilter === 'AVAILABLE' && rowSt !== 'TERSEDIA') return false;
    if (currentTtnStatusFilter === 'MENIPIS' && rowSt !== 'MENIPIS') return false;
    if (currentTtnStatusFilter === 'OOS' && rowSt !== 'HABIS' && rowSt !== 'DEFISIT') return false;

    if (currentTtnSearchQuery) {
      const q = currentTtnSearchQuery.toLowerCase();
      const plu = String(item.plu || '').toLowerCase();
      const name = String(item.name || '').toLowerCase();
      if (!plu.includes(q) && !name.includes(q)) return false;
    }

    return true;
  });

  const sorted = sortTtnItemsList(filtered, currentTtnSortBy);

  if (countInfo) {
    const visiblePluSet = new Set(scopeItems.map(it => String(it.plu)));
    let selCnt = 0;
    selectedTtnPlus.forEach(p => { if (visiblePluSet.has(p)) selCnt++; });
    const hiddenNotes = [];
    if (currentTtnHideBkl) hiddenNotes.push('BKL disembunyikan');
    if (currentTtnHideService) hiddenNotes.push('Jasa disembunyikan');
    const hiddenSuffix = hiddenNotes.length > 0 ? ` • ${hiddenNotes.join(', ')}` : '';
    countInfo.textContent = `Menampilkan ${formatNum(sorted.length)} dari total ${formatNum(scopeItems.length)} barang TTN (${selCnt} dipilih${hiddenSuffix})`;
  }

  const sumSales = sorted.reduce((acc, curr) => {
    if (classifyTtnRowStatus(curr) === 'JASA') return acc;
    return acc + (Number(curr.sales_amount) || 0);
  }, 0);
  if (footerSales) {
    footerSales.textContent = `Total Omset: ${formatRp(sumSales)}`;
  }

  if (sorted.length === 0) {
    tbody.innerHTML = '<tr><td colspan="12" class="center" style="padding: 36px; color: #94A3B8;">Tidak ada data barang TTN yang sesuai dengan kriteria filter atau pencarian.</td></tr>';
    return;
  }

  let html = '';
  sorted.forEach((item, idx) => {
    const pluStr = String(item.plu || '').trim();
    const safePluAttr = escapeTtnAttrJs(pluStr);
    const safeNameAttr = escapeTtnAttrJs(item.name || '');
    const isChecked = selectedTtnPlus.has(pluStr);
    const rowSt = classifyTtnRowStatus(item);
    const isOosOrDef = (rowSt === 'HABIS' || rowSt === 'DEFISIT');
    const isMenipis = (rowSt === 'MENIPIS');
    const isPassive = (rowSt === 'KOSONG_PASIF');
    const isJasa = (rowSt === 'JASA');

    const statusBadgeHtml = buildTtnStatusBadgeHtml(item, rowSt);

    const pClass = String(item.pareto_class || 'C').toUpperCase();
    const classBadge = (pClass === 'A') ? '<span class="badge badge-a">Kelas A</span>' : ((pClass === 'B') ? '<span class="badge badge-b">Kelas B</span>' : '<span class="badge badge-c">Kelas C</span>');
    const stockStyle = isOosOrDef
      ? 'color: #DC2626; font-weight: 700;'
      : (isMenipis ? 'color: #D97706; font-weight: 700;' : ((isPassive || isJasa) ? 'color: #64748B; font-weight: 600;' : 'color: #0F172A; font-weight: 600;'));

    const currentJenis = item.ttn_jenis || item.category_label || 'ATK / Lainnya';
    let optionsHtml = '';
    TTN_JENIS_OPTIONS.forEach(opt => {
      const selAttr = (opt === currentJenis) ? ' selected' : '';
      optionsHtml += `<option value="${escapeTtnHtml(opt)}"${selAttr}>${escapeTtnHtml(opt)}</option>`;
    });

    const isBkl = Boolean(item.is_ttn_bkl);
    const bklSup = item.ttn_bkl_supplier ? ` · ${escapeTtnHtml(item.ttn_bkl_supplier)}` : '';
    const bklPillHtml = isBkl
      ? `<button type="button" class="ttn-bkl-pill ttn-bkl-pill-active" onclick="toggleTtnItemBkl('${safePluAttr}', false, '${safeNameAttr}')" title="Barang BKL rutin — klik untuk ubah jadi Non-BKL">🚚 BKL${bklSup}</button>`
      : `<button type="button" class="ttn-bkl-pill ttn-bkl-pill-add" onclick="toggleTtnItemBkl('${safePluAttr}', true, '${safeNameAttr}')" title="Tandai sebagai barang BKL rutin (bisa disembunyikan)">+ BKL</button>`;

    const servicePillHtml = isJasa
      ? `<button type="button" class="ttn-service-pill ttn-service-pill-active" onclick="toggleTtnItemService('${safePluAttr}', false, '${safeNameAttr}')" title="Item Jasa/Unlimited — klik untuk ubah menjadi Barang Fisik">♾️ Jasa</button>`
      : `<button type="button" class="ttn-service-pill ttn-service-pill-add" onclick="toggleTtnItemService('${safePluAttr}', true, '${safeNameAttr}')" title="Tandai sebagai item Jasa/Non-Fisik (keluar dari alert OOS)">+ Jasa</button>`;

    let newBadgeHtml = '';
    if (Boolean(item.is_new_item)) {
      newBadgeHtml = Boolean(item.is_new_estimate)
        ? '<span class="ttn-new-badge ttn-new-badge-est" title="Barang baru bulan ini (estimasi awal)">🆕 Baru (Estimasi)</span>'
        : '<span class="ttn-new-badge" title="Barang baru bulan ini">🆕 Baru</span>';
    }

    const col7SubrowHtml = buildTtnCol7SubrowHtml(item, rowSt, safePluAttr);
    const velDaily = Number(item.velocity_daily) || 0;
    const soldSubHtml = (!isJasa && velDaily > 0)
      ? `<div class="ttn-sold-subtext">${velDaily.toFixed(1).replace(/\.0$/, '').replace('.', ',')}/hr</div>`
      : '';

    html += `
      <tr style="${isChecked ? 'background: #F0FDF4;' : ''}">
        <td class="center">
          <input type="checkbox" class="ttn-row-cb" data-plu="${escapeTtnHtml(pluStr)}" ${isChecked ? 'checked' : ''} onchange="toggleTtnRowCheckbox('${safePluAttr}', this.checked)">
        </td>
        <td class="center" style="color: #94A3B8; font-size: 11px;">${idx + 1}</td>
        <td class="center" style="font-family: monospace; font-weight: 600; color: #475569;">${escapeTtnHtml(pluStr)}</td>
        <td style="font-weight: 600; color: #0F172A;">
          <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
            <span>${escapeTtnHtml(item.name)}</span>
            ${newBadgeHtml}
            ${servicePillHtml}
            ${bklPillHtml}
          </div>
        </td>
        <td>
          <select class="select-input ttn-jenis-select" style="width: 100%; font-size: 11px; padding: 3px 6px;" onchange="onTtnJenisChange('${safePluAttr}', this.value, '${safeNameAttr}')">
            ${optionsHtml}
          </select>
        </td>
        <td class="center">${classBadge}</td>
        <td class="num">
          <div style="${stockStyle}">${formatNum(item.qty_stock)}</div>
          ${col7SubrowHtml}
        </td>
        <td class="num" style="color: #475569;">
          <div>${formatNum(item.qty_sold)}</div>
          ${soldSubHtml}
        </td>
        <td class="num" style="color: #475569;">${formatNum(item.pkm || 0)}</td>
        <td class="num" style="font-weight: 600; color: #0F172A;">${formatRp(item.sales_amount)}</td>
        <td class="center">${statusBadgeHtml}</td>
        <td class="center">
          <button class="btn btn-secondary btn-sm" onclick="openTtnHistoryModal('${safePluAttr}')" title="Lihat riwayat pergerakan stok SKU ini">
            Riwayat
          </button>
        </td>
      </tr>
    `;
  });

  tbody.innerHTML = html;
}

async function onTtnDateChange() {
  const sel = document.getElementById('ttn-date-select');
  if (!sel || !sel.value) return;
  currentTtnDate = sel.value;
  await loadTtnStockData(currentTtnDate);
}

function onTtnSearchInput() {
  clearTimeout(ttnSearchTimer);
  ttnSearchTimer = setTimeout(() => {
    const input = document.getElementById('ttn-search-input');
    currentTtnSearchQuery = input ? input.value.trim().toLowerCase() : '';
    renderTtnTable();
  }, 200);
}

function setTtnStatusFilter(filterVal, btn) {
  currentTtnStatusFilter = filterVal || 'ALL';
  const group = document.getElementById('ttn-status-pills');
  if (group) {
    group.querySelectorAll('.btn-pill').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const idMap = { 'ALL': 'ttn-pill-all', 'AVAILABLE': 'ttn-pill-available', 'MENIPIS': 'ttn-pill-menipis', 'OOS': 'ttn-pill-oos' };
    const target = document.getElementById(idMap[currentTtnStatusFilter]);
    if (target) target.classList.add('active');
  }
  renderTtnTable();
}

async function importDailyTtnDialog() {
  try {
    showToast('Membuka file dialog LPP Harian...');
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.import_daily_pareto_dialog) {
      showToast('API import_daily_pareto_dialog tidak tersedia.', true);
      return;
    }
    const res = await window.pywebview.api.import_daily_pareto_dialog();
    if (res && res.success) {
      showToast(res.message || `Berhasil mengimpor ${res.ttn_count} barang TTN (${res.report_date})!`);
      selectedTtnPlus.clear();
      await loadTtnStockData(res.report_date);
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengimpor file LPP.', true);
    }
  } catch (err) {
    console.error('Error saat impor LPP TTN:', err);
    showToast('Error impor LPP: ' + err, true);
  }
}

function getEffectiveTtnSaranBeli(item) {
  if (!item) return { pcs: 0, packs: 0, packPcs: 0, label: '' };
  if (currentTtnStockMode === 'MANUAL') {
    const status = classifyTtnRowStatus(item);
    if (status !== 'HABIS' && status !== 'MENIPIS') {
      return { pcs: 0, packs: 0, packPcs: 0, label: '' };
    }
    const { safety } = getEffectiveTtnMinSafety(item);
    const stk = Math.max(0, Number(item.qty_stock) || 0);
    const pcs = Math.max(0, Math.ceil(safety - stk));
    if (pcs <= 0) {
      return { pcs: 0, packs: 0, packPcs: 0, label: '' };
    }
    const packSize = Number(item.pack_size) || 1;
    const packUnit = String(item.pack_unit || 'pcs').trim() || 'pcs';
    if (packSize > 1) {
      const packs = Math.ceil(pcs / packSize);
      const packPcs = packs * packSize;
      return { pcs, packs, packPcs, label: `${packs} ${packUnit} (${packPcs} pcs)` };
    }
    return { pcs, packs: pcs, packPcs: pcs, label: `+${pcs} pcs` };
  }
  const pcs = Number(item.saran_beli_pcs) || 0;
  const packs = Number(item.saran_beli_packs) || pcs;
  const packPcs = Number(item.saran_beli_pack_pcs) || pcs;
  const label = String(item.saran_beli_label || (pcs > 0 ? `+${pcs} pcs` : ''));
  return { pcs, packs, packPcs, label };
}

function getSelectedTtnPreviewItems() {
  const scopeItems = getTtnScopeItems();
  const chosen = scopeItems.filter(it => selectedTtnPlus.has(String(it.plu).trim()));
  return sortTtnItemsList(chosen, currentTtnSortBy);
}

function openTtnExportPreviewModal() {
  const previewItems = getSelectedTtnPreviewItems();
  if (previewItems.length === 0) {
    showToast('Pilih minimal 1 barang TTN (centang checkbox) sebelum mengekspor Excel.', true);
    return;
  }

  ttnExportPreviewQtyDraft = {};
  previewItems.forEach(it => {
    const plu = String(it.plu || '').trim();
    const effSaran = getEffectiveTtnSaranBeli(it);
    ttnExportPreviewQtyDraft[plu] = effSaran.pcs > 0 ? String(effSaran.pcs) : '';
  });

  renderTtnExportPreviewModal();
  const modal = document.getElementById('ttn-export-preview-modal');
  if (modal) modal.style.display = 'flex';
}

function closeTtnExportPreviewModal() {
  const modal = document.getElementById('ttn-export-preview-modal');
  if (modal) modal.style.display = 'none';
  ttnExportPreviewQtyDraft = {};
}

function onTtnPreviewQtyInput(plu, val) {
  const key = String(plu || '').trim();
  if (!key) return;
  ttnExportPreviewQtyDraft[key] = (val === undefined || val === null) ? '' : String(val);
}

function removeTtnPreviewItem(plu) {
  const key = String(plu || '').trim();
  if (!key) return;
  delete ttnExportPreviewQtyDraft[key];
  selectedTtnPlus.delete(key);

  if (typeof document !== 'undefined' && typeof document.querySelectorAll === 'function') {
    document.querySelectorAll('#ttn-table .ttn-row-cb').forEach(cb => {
      const cbPlu = cb.getAttribute ? cb.getAttribute('data-plu') : (cb.dataset ? cb.dataset.plu : '');
      if (String(cbPlu || '').trim() === key) {
        cb.checked = false;
      }
    });
  }

  renderTtnTable();
  updateTtnExportButtonCount();

  const remaining = getSelectedTtnPreviewItems();
  if (remaining.length === 0) {
    closeTtnExportPreviewModal();
    showToast('Semua baris pratinjau ekspor dihapus.');
    return;
  }
  renderTtnExportPreviewModal();
}

function renderTtnExportPreviewModal() {
  const previewItems = getSelectedTtnPreviewItems();
  const summaryEl = document.getElementById('ttn-preview-summary');
  const tbody = document.getElementById('ttn-preview-table-body');
  const subEl = document.getElementById('ttn-preview-sub');

  let cntHabis = 0;
  let cntDefisit = 0;
  let cntMenipis = 0;
  let cntTersedia = 0;
  let totalSuggested = 0;

  previewItems.forEach(it => {
    const st = classifyTtnRowStatus(it);
    if (st === 'DEFISIT') cntDefisit++;
    else if (st === 'HABIS') cntHabis++;
    else if (st === 'MENIPIS') cntMenipis++;
    else if (st === 'TERSEDIA') cntTersedia++;
    totalSuggested += getEffectiveTtnSaranBeli(it).pcs;
  });

  const sortLabel = TTN_SORT_LABELS[normalizeTtnSortMode(currentTtnSortBy)] || currentTtnSortBy;
  if (subEl) {
    subEl.textContent = `Tanggal: ${formatTtnDateLabel(currentTtnDate)} • Urutan: ${sortLabel}`;
  }

  if (summaryEl) {
    summaryEl.innerHTML = `
      <div class="flex-row" style="gap: 10px;">
        <strong>${formatNum(previewItems.length)} SKU Dipilih</strong>
        <span>🔴 Habis: <strong>${formatNum(cntHabis)}</strong></span>
        ${cntDefisit > 0 ? `<span>⚠️ Cek BPB: <strong>${formatNum(cntDefisit)}</strong></span>` : ''}
        <span>🟡 Menipis: <strong>${formatNum(cntMenipis)}</strong></span>
        <span>🟢 Tersedia: <strong>${formatNum(cntTersedia)}</strong></span>
      </div>
      <div>
        <span>Total Saran Beli: <strong>${formatNum(totalSuggested)} pcs</strong></span>
      </div>
    `;
  }

  if (!tbody) return;
  if (previewItems.length === 0) {
    tbody.innerHTML = '<tr><td colspan="8" class="center" style="padding: 24px; color: #94A3B8;">Tidak ada barang terpilih.</td></tr>';
    return;
  }

  let html = '';
  previewItems.forEach((it, idx) => {
    const pluStr = String(it.plu || '').trim();
    const safePluAttr = escapeTtnAttrJs(pluStr);
    const st = classifyTtnRowStatus(it);
    const badgeHtml = buildTtnStatusBadgeHtml(it, st);
    const { min, safety } = getEffectiveTtnMinSafety(it);
    const effSaran = getEffectiveTtnSaranBeli(it);
    const saranPcs = effSaran.pcs;
    const saranLabel = effSaran.label
      ? escapeTtnHtml(effSaran.label)
      : (saranPcs > 0 ? `+${formatNum(saranPcs)} pcs` : '-');
    const saranDisplay = (saranPcs > 0)
      ? `<div style="font-weight: 700; color: #059669;">+${formatNum(saranPcs)} pcs</div>${(Number(it.pack_size) || 1) > 1 && effSaran.label ? `<div style="font-size: 10px; color: #64748B;">${saranLabel}</div>` : ''}`
      : '<span style="color: #94A3B8;">-</span>';

    const draftVal = Object.prototype.hasOwnProperty.call(ttnExportPreviewQtyDraft, pluStr)
      ? ttnExportPreviewQtyDraft[pluStr]
      : (saranPcs > 0 ? String(saranPcs) : '');

    html += `
      <tr>
        <td class="center" style="color: #94A3B8;">${idx + 1}</td>
        <td>
          <div style="font-weight: 600; color: #0F172A;">${escapeTtnHtml(it.name)}</div>
          <div style="font-size: 10px; color: #64748B; font-family: monospace;">PLU ${escapeTtnHtml(pluStr)}</div>
        </td>
        <td class="center">${badgeHtml}</td>
        <td class="num" style="font-weight: 600;">${formatNum(it.qty_stock)}</td>
        <td class="center" style="font-size: 11px; color: #475569;">${formatNum(min)} / ${formatNum(safety)}</td>
        <td class="num">${saranDisplay}</td>
        <td class="center">
          <input type="number" class="ttn-preview-qty-input" data-plu="${escapeTtnHtml(pluStr)}" min="0" max="99999" step="1" value="${escapeTtnHtml(draftVal)}" placeholder="-" oninput="onTtnPreviewQtyInput('${safePluAttr}', this.value)">
        </td>
        <td class="center">
          <button type="button" class="ttn-preview-remove-btn" onclick="removeTtnPreviewItem('${safePluAttr}')" title="Hapus baris ini dari daftar ekspor">✕</button>
        </td>
      </tr>
    `;
  });
  tbody.innerHTML = html;
}

async function confirmTtnExportExcel() {
  const overrides = Object.assign({}, ttnExportPreviewQtyDraft);
  const ok = await exportTtnExcel(overrides);
  if (ok) {
    closeTtnExportPreviewModal();
  }
}

async function exportTtnExcel(qtyOverrides = null) {
  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.export_ttn_stock_excel) {
      showToast('API export_ttn_stock_excel tidak tersedia.', true);
      return false;
    }
    const scopePluSet = new Set(getTtnScopeItems().map(it => String(it.plu)));
    const checkedList = Array.from(selectedTtnPlus).filter(p => scopePluSet.has(p));
    if (checkedList.length === 0) {
      showToast('Pilih minimal 1 barang TTN (centang checkbox) sebelum mengekspor Excel.', true);
      return false;
    }
    showToast(`Mengekspor ${checkedList.length} barang TTN tercentang ke Excel...`);
    const cleanOverrides = (qtyOverrides && typeof qtyOverrides === 'object') ? qtyOverrides : null;
    const res = await window.pywebview.api.export_ttn_stock_excel(
      currentTtnDate,
      null,
      checkedList,
      currentTtnHideBkl,
      currentTtnSortBy,
      currentTtnHideService,
      cleanOverrides
    );
    if (res && res.success) {
      showToast(`Berhasil mengekspor ${res.total_items || checkedList.length} barang TTN ke ${res.path}!`);
      return true;
    } else if (res && res.cancelled) {
      return false;
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
      return false;
    } else {
      showToast(res ? res.error : 'Gagal mengekspor berkas Excel.', true);
      return false;
    }
  } catch (err) {
    console.error('Error saat ekspor Excel TTN:', err);
    showToast('Error ekspor Excel: ' + err, true);
    return false;
  }
}

function getTtnProfileBadgeLabel(item) {
  const st = classifyTtnRowStatus(item);
  if (st === 'JASA') return '♾️ Jasa (Unlimited)';
  const vTier = String(item.velocity_tier || '').trim().toUpperCase();
  const prof = String(item.shelf_profile || 'REGULER').trim().toUpperCase();
  let base = `Reguler ${currentTtnSafetyDays} hr`;
  if (vTier === 'DEAD') base = 'Mati (0/0)';
  else if (vTier === 'SLOW') base = 'Lambat';
  else if (prof === 'BUAH_POTONG') base = 'Buah Potong 2 hr';
  else if (prof === 'BUAH_UTUH') base = `Buah Utuh ${currentTtnFruitSafetyDays} hr`;
  if (Boolean(item.is_new_item)) {
    base += ' • 🆕 Baru';
  }
  return base;
}

function openTtnStockRuleModal(plu) {
  if (!cachedTtnData || !Array.isArray(cachedTtnData.items)) return;
  const cleanPlu = String(plu || '').trim();
  const item = cachedTtnData.items.find(i => String(i.plu).trim() === cleanPlu);
  if (!item) {
    showToast('Barang tidak ditemukan.', true);
    return;
  }

  ttnStockRuleActivePlu = cleanPlu;

  const modal = document.getElementById('ttn-stock-rule-modal');
  const titleEl = document.getElementById('ttn-rule-modal-title');
  const subEl = document.getElementById('ttn-rule-modal-sub');
  const profileBadgeEl = document.getElementById('ttn-rule-profile-badge');
  const reasonEl = document.getElementById('ttn-rule-reason-text');
  const statsEl = document.getElementById('ttn-rule-stats-grid');
  const minInp = document.getElementById('ttn-rule-min-input');
  const safetyInp = document.getElementById('ttn-rule-safety-input');
  const packInp = document.getElementById('ttn-rule-pack-input');
  const packHintEl = document.getElementById('ttn-rule-pack-hint');
  const gSafetyInp = document.getElementById('ttn-global-safety-days-input');
  const gLeadInp = document.getElementById('ttn-global-lead-days-input');
  const gFruitInp = document.getElementById('ttn-global-fruit-safety-days-input');

  const pClass = String(item.pareto_class || 'C').toUpperCase();
  const { min, safety } = getEffectiveTtnMinSafety(item);
  const vel = Number(item.velocity_daily) || 0;
  const velTxt = vel.toFixed(2).replace(/\.?0+$/, '').replace('.', ',') || '0';
  const gapPcs = currentTtnStockMode === 'MANUAL'
    ? Math.max(0, safety - Math.max(0, Number(item.qty_stock) || 0))
    : (Number(item.gap_to_safety_pcs) || Math.max(0, safety - Math.max(0, Number(item.qty_stock) || 0)));
  const effSaran = getEffectiveTtnSaranBeli(item);
  const saranPcs = effSaran.pcs;
  const packSize = Number(item.pack_size) || 1;
  const packUnit = item.pack_unit || 'pcs';

  if (titleEl) titleEl.textContent = item.name || 'Aturan Min & Safety Stock TTN';
  if (subEl) subEl.textContent = `PLU: ${cleanPlu} • Kelas ${pClass} • ${item.ttn_jenis || item.category_label || 'TTN'}`;
  if (profileBadgeEl) profileBadgeEl.textContent = getTtnProfileBadgeLabel(item);

  if (reasonEl) {
    if (currentTtnStockMode !== 'MANUAL' && item.stock_reason_text) {
      reasonEl.textContent = item.stock_reason_text;
    } else if (classifyTtnRowStatus(item) === 'JASA') {
      reasonEl.textContent = 'Item ini ditandai sebagai Jasa / Non-Fisik (Unlimited) sehingga dikecualikan dari perhitungan Min Stock, Safety Stock, dan alert stok habis.';
    } else {
      const saranPart = saranPcs > 0
        ? `Saran beli: ${effSaran.label || ('+' + formatNum(saranPcs) + ' pcs')}.`
        : (gapPcs > 0 ? `Kurang ${formatNum(gapPcs)} pcs ke target Safety Stock.` : 'Stok sudah memenuhi target Safety Stock.');
      reasonEl.textContent = `Laku rata-rata ${velTxt} pcs/hari. Min Stok ${formatNum(min)} pcs, Safety Stock ${formatNum(safety)} pcs, Sisa Stok ${formatNum(item.qty_stock)} pcs. ${saranPart}`;
    }
  }

  if (statsEl) {
    const saranSummary = saranPcs > 0
      ? (effSaran.label || `+${formatNum(saranPcs)} pcs`)
      : (gapPcs > 0 ? `Kurang ${formatNum(gapPcs)} pcs ke Aman` : 'Sudah Aman');
    statsEl.innerHTML = `
      <div class="pb-reason-stat"><span>Laku Rata-Rata</span><strong>${velTxt} pcs/hr</strong></div>
      <div class="pb-reason-stat"><span>Min Stok / Safety Stock</span><strong>${formatNum(min)} / ${formatNum(safety)} pcs</strong></div>
      <div class="pb-reason-stat"><span>Sisa Stok Saat Ini</span><strong>${formatNum(item.qty_stock)} pcs</strong></div>
      <div class="pb-reason-stat"><span>Gap / Saran Beli</span><strong>${escapeTtnHtml(saranSummary)}</strong></div>
    `;
  }

  if (minInp) minInp.value = item.min_display_override ? String(item.min_display_override) : '';
  if (safetyInp) safetyInp.value = item.max_display_override ? String(item.max_display_override) : '';
  if (packInp) packInp.value = item.pack_size_override ? String(item.pack_size_override) : '';
  if (packHintEl) {
    packHintEl.textContent = packSize > 1
      ? `Kemasan aktif: ${packSize} pcs/${packUnit}. Kosongkan atau isi 0 untuk kembali otomatis.`
      : 'Kosongkan atau isi 0 untuk kembali otomatis mengikuti perhitungan toko.';
  }

  if (gSafetyInp) gSafetyInp.value = String(currentTtnSafetyDays);
  if (gLeadInp) gLeadInp.value = String(currentTtnLeadDays);
  if (gFruitInp) gFruitInp.value = String(currentTtnFruitSafetyDays);

  if (modal) modal.style.display = 'flex';
}

function closeTtnStockRuleModal() {
  const modal = document.getElementById('ttn-stock-rule-modal');
  if (modal) modal.style.display = 'none';
  ttnStockRuleActivePlu = '';
}

async function saveTtnStockRuleOverride() {
  if (!ttnStockRuleActivePlu) return;
  const parseOptionalPosInt = (id) => {
    const el = document.getElementById(id);
    if (!el) return null;
    const raw = parseInt(el.value, 10);
    return (!isNaN(raw) && raw > 0) ? raw : null;
  };
  const minVal = parseOptionalPosInt('ttn-rule-min-input');
  const maxVal = parseOptionalPosInt('ttn-rule-safety-input');
  const packVal = parseOptionalPosInt('ttn-rule-pack-input');

  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.save_pb_sku_rule !== 'function') {
      showToast('API save_pb_sku_rule tidak tersedia.', true);
      return;
    }
    const res = await window.pywebview.api.save_pb_sku_rule(ttnStockRuleActivePlu, packVal, minVal, maxVal);
    if (res && res.success) {
      const savedPlu = ttnStockRuleActivePlu;
      closeTtnStockRuleModal();
      showToast(`Override aturan stok PLU ${savedPlu} berhasil disimpan.`);
      await loadTtnStockData(currentTtnDate);
      return;
    }
    showToast((res && res.error) ? res.error : 'Gagal menyimpan override aturan stok.', true);
  } catch (err) {
    showToast('Error menyimpan override stok TTN: ' + err, true);
  }
}

async function resetTtnStockRuleOverride() {
  if (!ttnStockRuleActivePlu) return;
  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.save_pb_sku_rule !== 'function') {
      showToast('API save_pb_sku_rule tidak tersedia.', true);
      return;
    }
    const res = await window.pywebview.api.save_pb_sku_rule(ttnStockRuleActivePlu, null, null, null);
    if (res && res.success) {
      const resetPlu = ttnStockRuleActivePlu;
      closeTtnStockRuleModal();
      showToast(`Aturan stok PLU ${resetPlu} dikembalikan ke otomatis.`);
      await loadTtnStockData(currentTtnDate);
      return;
    }
    showToast((res && res.error) ? res.error : 'Gagal mereset aturan stok.', true);
  } catch (err) {
    showToast('Error mereset aturan stok TTN: ' + err, true);
  }
}

async function saveTtnGlobalSettings() {
  const clamp = (raw, lo, hi, fb) => {
    const n = Number(raw);
    if (!isFinite(n)) return fb;
    return Math.max(lo, Math.min(hi, n));
  };
  const gSafetyEl = document.getElementById('ttn-global-safety-days-input');
  const gLeadEl = document.getElementById('ttn-global-lead-days-input');
  const gFruitEl = document.getElementById('ttn-global-fruit-safety-days-input');

  const safetyDays = clamp(gSafetyEl ? gSafetyEl.value : currentTtnSafetyDays, 3, 21, 7);
  const leadDays = clamp(gLeadEl ? gLeadEl.value : currentTtnLeadDays, 1, 5, 2);
  const fruitSafetyDays = clamp(gFruitEl ? gFruitEl.value : currentTtnFruitSafetyDays, 2, 14, 5);

  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.save_pb_settings !== 'function') {
      showToast('API save_pb_settings tidak tersedia.', true);
      return;
    }
    const res = await window.pywebview.api.save_pb_settings({
      ttn_safety_days: safetyDays,
      ttn_lead_days: leadDays,
      ttn_fruit_safety_days: fruitSafetyDays,
    });
    if (res && res.success) {
      currentTtnSafetyDays = safetyDays;
      currentTtnLeadDays = leadDays;
      currentTtnFruitSafetyDays = fruitSafetyDays;
      showToast('Pengaturan global TTN disimpan! Menghitung ulang...');
      await loadTtnStockData(currentTtnDate);
      return;
    }
    showToast((res && res.error) ? res.error : 'Gagal menyimpan pengaturan global TTN.', true);
  } catch (err) {
    showToast('Error menyimpan pengaturan global TTN: ' + err, true);
  }
}

function openTtnHistoryModal(plu) {
  if (!cachedTtnData || !cachedTtnData.items) return;
  const item = cachedTtnData.items.find(i => String(i.plu) === String(plu));
  if (!item) {
    showToast('Barang tidak ditemukan.', true);
    return;
  }

  const modal = document.getElementById('ttn-history-modal');
  const titleEl = document.getElementById('ttn-modal-title');
  const subEl = document.getElementById('ttn-modal-sub');
  const statSnapshots = document.getElementById('ttn-modal-stat-snapshots');
  const statStock = document.getElementById('ttn-modal-stat-stock');
  const statStatus = document.getElementById('ttn-modal-stat-status');
  const historyTbody = document.getElementById('ttn-modal-history-body');

  const rowStatus = classifyTtnRowStatus(item);
  const pClass = String(item.pareto_class || 'C').toUpperCase();
  const { min } = getEffectiveTtnMinSafety(item);

  if (titleEl) titleEl.textContent = `${item.name}`;
  if (subEl) subEl.textContent = `PLU: ${item.plu} • Kelas ${pClass} • Sisa Stok Saat Ini: ${formatNum(item.qty_stock)} Unit`;

  const history = item.history || [];
  if (statSnapshots) statSnapshots.textContent = `${history.length} Snapshot`;
  if (statStock) statStock.textContent = `${formatNum(item.qty_stock)} Unit`;
  if (statStatus) {
    if (rowStatus === 'JASA') {
      statStatus.textContent = 'Jasa (Unlimited)';
      statStatus.className = 'badge badge-ttn-service';
    } else if (rowStatus === 'DEFISIT') {
      statStatus.textContent = `Cek BPB (${formatNum(item.qty_stock)})`;
      statStatus.className = 'badge badge-ttn-deficit';
    } else if (rowStatus === 'KOSONG_PASIF') {
      statStatus.textContent = 'Kosong Pasif';
      statStatus.className = 'badge badge-ttn-passive';
    } else if (rowStatus === 'HABIS') {
      statStatus.textContent = 'Habis (OOS)';
      statStatus.className = 'badge badge-down badge-oos';
    } else if (rowStatus === 'MENIPIS') {
      statStatus.textContent = 'Menipis';
      statStatus.className = 'badge badge-warning badge-ttn-menipis';
    } else {
      statStatus.textContent = 'Tersedia';
      statStatus.className = 'badge badge-up badge-instock';
    }
  }

  if (historyTbody) {
    if (history.length === 0) {
      historyTbody.innerHTML = '<tr><td colspan="5" class="center" style="padding: 24px; color: #94A3B8;">Tidak ada catatan riwayat historis untuk barang ini.</td></tr>';
    } else {
      let rowsHtml = '';
      let prevStock = null;

      history.forEach((h) => {
        const curStock = Number(h.stock) || 0;
        const curSold = Number(h.qty_sold) || 0;
        const hStatusUpper = String(h.status || '').toUpperCase();

        let entryBadge = '<span class="badge badge-up badge-instock">TERSEDIA</span>';
        let isEntryRed = false;

        if (rowStatus === 'JASA') {
          entryBadge = '<span class="badge badge-ttn-service">♾️ JASA</span>';
        } else if (curStock < 0) {
          entryBadge = '<span class="badge badge-ttn-deficit">DEFISIT</span>';
          isEntryRed = true;
        } else if (curStock === 0 || hStatusUpper === 'OOS') {
          if (currentTtnStockMode !== 'MANUAL' && rowStatus === 'KOSONG_PASIF') {
            entryBadge = '<span class="badge badge-ttn-passive">KOSONG PASIF</span>';
          } else {
            entryBadge = '<span class="badge badge-down badge-oos">HABIS</span>';
            isEntryRed = true;
          }
        } else if (min > 0 && curStock <= min) {
          entryBadge = '<span class="badge badge-warning badge-ttn-menipis">MENIPIS</span>';
        }

        let deltaHtml = '<span style="color: #64748B;">Snapshot Pertama</span>';
        if (prevStock !== null) {
          const delta = curStock - prevStock;
          if (delta > 0) {
            deltaHtml = `<span style="color: #059669; font-weight: 600;">+${formatNum(delta)} (Restock)</span>`;
          } else if (delta < 0) {
            deltaHtml = `<span style="color: #DC2626; font-weight: 600;">${formatNum(delta)} (Penurunan)</span>`;
          } else {
            deltaHtml = `<span style="color: #64748B;">0 (Tetap)</span>`;
          }
        }
        prevStock = curStock;

        const stockStyle = isEntryRed ? 'color: #DC2626; font-weight: 700;' : 'color: #0F172A; font-weight: 600;';

        rowsHtml += `
          <tr style="border-bottom: 1px solid #F1F5F9;">
            <td style="padding: 8px 12px; font-weight: 500; color: #334155;">${formatTtnDateLabel(h.date)}</td>
            <td style="padding: 8px 12px; text-align: right; ${stockStyle}">${formatNum(curStock)}</td>
            <td style="padding: 8px 12px; text-align: right; color: #475569;">${formatNum(curSold)}</td>
            <td style="padding: 8px 12px; text-align: center;">${entryBadge}</td>
            <td style="padding: 8px 12px; font-size: 11px;">${deltaHtml}</td>
          </tr>
        `;
      });

      historyTbody.innerHTML = rowsHtml;
    }
  }

  if (modal) modal.style.display = 'flex';
}

function closeTtnHistoryModal() {
  const modal = document.getElementById('ttn-history-modal');
  if (modal) modal.style.display = 'none';
}

document.addEventListener('DOMContentLoaded', () => {
  const historyModal = document.getElementById('ttn-history-modal');
  if (historyModal) {
    historyModal.addEventListener('click', (e) => {
      if (e.target === historyModal) closeTtnHistoryModal();
    });
  }

  const ruleModal = document.getElementById('ttn-stock-rule-modal');
  if (ruleModal) {
    ruleModal.addEventListener('click', (e) => {
      if (e.target === ruleModal) closeTtnStockRuleModal();
    });
  }

  const previewModal = document.getElementById('ttn-export-preview-modal');
  if (previewModal) {
    previewModal.addEventListener('click', (e) => {
      if (e.target === previewModal) closeTtnExportPreviewModal();
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const previewM = document.getElementById('ttn-export-preview-modal');
      if (previewM && previewM.style.display === 'flex') {
        closeTtnExportPreviewModal();
        return;
      }
      const ruleM = document.getElementById('ttn-stock-rule-modal');
      if (ruleM && ruleM.style.display === 'flex') {
        closeTtnStockRuleModal();
        return;
      }
      const historyM = document.getElementById('ttn-history-modal');
      if (historyM && historyM.style.display === 'flex') {
        closeTtnHistoryModal();
      }
    }
  });
});
