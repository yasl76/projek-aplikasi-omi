/**
 * ttn.js - Dedicated TTN (Titan / Grosir 74 / Divisi 550) Stock Tracking & Shopping Checklist Controller (Pareto Studio v3)
 * Features:
 * - Per-row & select-all Checkboxes (NO Qty Order number inputs)
 * - Quick-select shortcuts: "✓ Pilih Semua OOS", "⚠ Pilih Stok Minus", "Bersihkan"
 * - 10-option persistent "Jenis Barang" dropdown per row (saved permanently to SQLite custom_product_categories)
 * - Checked-only Excel export (Ekspor Excel TTN (X)) with Sisa Stok, Terjual, PKM, Jenis Barang & empty shopping columns
 * - Multi-snapshot date tracking & historical progression modal
 */

let currentTtnDate = null;
let currentTtnStatusFilter = 'ALL'; // 'ALL', 'AVAILABLE', 'MENIPIS', 'OOS'
let currentTtnSearchQuery = '';
let currentTtnHideBkl = false;
let ttnHideBklInitialized = false;
let currentTtnLowThreshold = 3;
let ttnLowThresholdInitialized = false;
let currentTtnSortBy = 'STATUS_URGENCY';
let ttnSortInitialized = false;
let cachedTtnData = null;
let ttnSearchTimer = null;
let selectedTtnPlus = new Set(); // Set of checked 7-digit PLU strings

const TTN_VALID_SORT_MODES = new Set([
  'STATUS_URGENCY',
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
  return String(str || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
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

function classifyTtnRowStatus(item) {
  const stk = Number(item && item.qty_stock) || 0;
  const isOos = Boolean(item && item.is_oos) || stk <= 0 || (item && item.status === 'OOS');
  if (isOos) return 'OOS';
  if (stk <= currentTtnLowThreshold) return 'MENIPIS';
  return 'AVAILABLE';
}

function getTtnScopeItems() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  if (!currentTtnHideBkl) return allItems;
  return allItems.filter(it => !Boolean(it.is_ttn_bkl));
}

function computeTtnLiveKpi(scopeItems) {
  const list = Array.isArray(scopeItems) ? scopeItems : [];
  let totalSku = list.length;
  let inStockSku = 0;
  let safeStockSku = 0;
  let lowStockSku = 0;
  let oosSku = 0;
  let deficitSku = 0;
  let totalSales = 0;
  let totalStockQty = 0;

  for (let i = 0; i < list.length; i++) {
    const it = list[i];
    const stk = Number(it.qty_stock) || 0;
    const st = classifyTtnRowStatus(it);
    if (st === 'OOS') {
      oosSku++;
    } else {
      inStockSku++;
      if (st === 'MENIPIS') lowStockSku++;
      else safeStockSku++;
    }
    if (stk < 0 || Boolean(it.is_deficit)) deficitSku++;
    totalSales += Number(it.sales_amount) || 0;
    totalStockQty += stk;
  }

  const oosRate = totalSku > 0 ? Math.round((oosSku / totalSku) * 10000) / 100 : 0.0;
  return {
    total_sku: totalSku,
    in_stock_sku: inStockSku,
    safe_stock_sku: safeStockSku,
    low_stock_sku: lowStockSku,
    oos_sku: oosSku,
    deficit_sku: deficitSku,
    oos_rate_pct: oosRate,
    total_sales: totalSales,
    total_stock_qty: totalStockQty,
  };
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
  const stOrder = { OOS: 0, MENIPIS: 1, AVAILABLE: 2 };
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
      const sa = stOrder[classifyTtnRowStatus(a)] ?? 2;
      const sb = stOrder[classifyTtnRowStatus(b)] ?? 2;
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

    // Default STATUS_URGENCY: Habis -> Menipis (sisa stok terkecil dulu) -> Tersedia (omzet terbesar dulu)
    const sa = stOrder[classifyTtnRowStatus(a)] ?? 2;
    const sb = stOrder[classifyTtnRowStatus(b)] ?? 2;
    if (sa !== sb) return sa - sb;
    if (sa === 1 && stkA !== stkB) return stkA - stkB;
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

function updateTtnBklCounterUI() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  const bklCount = allItems.reduce((acc, it) => acc + (Boolean(it.is_ttn_bkl) ? 1 : 0), 0);
  const cntEl = document.getElementById('ttn-cnt-bkl');
  if (cntEl) cntEl.textContent = `(${formatNum(bklCount)})`;
  const cb = document.getElementById('ttn-hide-bkl');
  if (cb) cb.checked = Boolean(currentTtnHideBkl);
  const quickInfo = document.getElementById('ttn-table-quick-info');
  if (quickInfo) {
    quickInfo.textContent = (currentTtnHideBkl && bklCount > 0)
      ? `${formatNum(bklCount)} BKL disembunyikan`
      : '';
  }
}

function pruneHiddenBklFromSelection() {
  if (!currentTtnHideBkl || !cachedTtnData || !Array.isArray(cachedTtnData.items)) return;
  cachedTtnData.items.forEach(it => {
    if (Boolean(it.is_ttn_bkl)) {
      selectedTtnPlus.delete(String(it.plu));
    }
  });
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
    pruneHiddenBklFromSelection();
  }
  updateTtnBklCounterUI();
  const liveKpi = computeTtnLiveKpi(getTtnScopeItems());
  renderTtnKpis(liveKpi);
  updateTtnStatusPillCounts(liveKpi);
  renderTtnTable();
  updateTtnExportButtonCount();

  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ ttn_hide_bkl_default: currentTtnHideBkl }).catch(() => {});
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
      if (tbody) tbody.innerHTML = `<tr><td colspan="12" class="center" style="padding: 30px; color: #DC2626;">Error: ${errMsg}</td></tr>`;
      showToast(errMsg, true);
      return;
    }

    cachedTtnData = res;
    currentTtnDate = res.selected_date || (res.dates && res.dates[0]) || null;

    if (!ttnHideBklInitialized && res.ttn_hide_bkl_default !== undefined) {
      currentTtnHideBkl = Boolean(res.ttn_hide_bkl_default);
      ttnHideBklInitialized = true;
    }
    if (!ttnLowThresholdInitialized && res.ttn_low_stock_threshold !== undefined) {
      const th = parseInt(res.ttn_low_stock_threshold, 10);
      if (!isNaN(th) && th >= 1 && th <= 50) {
        currentTtnLowThreshold = th;
      }
      ttnLowThresholdInitialized = true;
    }
    const thInp = document.getElementById('ttn-low-threshold-input');
    if (thInp) thInp.value = String(currentTtnLowThreshold);
    if (!ttnSortInitialized && res.ttn_default_sort !== undefined) {
      currentTtnSortBy = normalizeTtnSortMode(res.ttn_default_sort);
      ttnSortInitialized = true;
    }
    updateTtnSortHeaderUI();

    const scopeItems = getTtnScopeItems();

    // Default auto-select OOS items on first load (hanya dari scope aktif agar BKL tersembunyi tidak ikut terpilih)
    if (selectedTtnPlus.size === 0 && scopeItems.length > 0) {
      scopeItems.forEach(it => {
        if (Boolean(it.is_oos) || Number(it.qty_stock) <= 0) {
          selectedTtnPlus.add(String(it.plu));
        }
      });
    } else if (currentTtnHideBkl) {
      pruneHiddenBklFromSelection();
    }

    populateTtnDateSelect(res.dates, currentTtnDate);
    updateTtnBklCounterUI();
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
      tbody.innerHTML = `<tr><td colspan="12" class="center" style="padding: 30px; color: #DC2626;">Terjadi kesalahan saat memuat data: ${err}</td></tr>`;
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

  if (totalSub) totalSub.textContent = `Total Omset: ${formatRp(kpi.total_sales || 0)}`;
  if (inStockSub) inStockSub.textContent = `Stok > ${currentTtnLowThreshold} pcs • Fisik: ${formatNum(kpi.total_stock_qty || 0)} Pcs`;
  if (menipisSub) menipisSub.textContent = `Sisa stok 1–${currentTtnLowThreshold} pcs (segera beli)`;
  if (oosSub) {
    const defSku = kpi.deficit_sku || 0;
    oosSub.textContent = defSku > 0 ? `${defSku} SKU stok negatif (defisit)` : 'Stok fisik 0 pcs';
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
    if (Boolean(it.is_oos) || Number(it.qty_stock) <= 0 || it.status === 'OOS') {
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
    if (Boolean(it.is_deficit) || Number(it.qty_stock) < 0) {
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
    if (currentTtnStatusFilter === 'AVAILABLE' && rowSt !== 'AVAILABLE') return false;
    if (currentTtnStatusFilter === 'MENIPIS' && rowSt !== 'MENIPIS') return false;
    if (currentTtnStatusFilter === 'OOS' && rowSt !== 'OOS') return false;

    if (currentTtnSearchQuery) {
      const q = currentTtnSearchQuery.toLowerCase();
      const plu = String(item.plu || '').toLowerCase();
      const name = String(item.name || '').toLowerCase();
      if (!plu.includes(q) && !name.includes(q)) return false;
    }

    return true;
  });

  // Urutkan sesuai pilihan dropdown / klik header kolom (default: Habis -> Menipis -> Tersedia)
  const sorted = sortTtnItemsList(filtered, currentTtnSortBy);

  if (countInfo) {
    const visiblePluSet = new Set(scopeItems.map(it => String(it.plu)));
    let selCnt = 0;
    selectedTtnPlus.forEach(p => { if (visiblePluSet.has(p)) selCnt++; });
    const bklHiddenNote = currentTtnHideBkl ? ' • BKL disembunyikan' : '';
    countInfo.textContent = `Menampilkan ${formatNum(sorted.length)} dari total ${formatNum(scopeItems.length)} barang TTN (${selCnt} dipilih${bklHiddenNote})`;
  }

  const sumSales = sorted.reduce((acc, curr) => acc + (Number(curr.sales_amount) || 0), 0);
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
    const safePluJs = escapeTtnJs(pluStr);
    const safeNameJs = escapeTtnJs(item.name || '');
    const isChecked = selectedTtnPlus.has(pluStr);
    const rowSt = classifyTtnRowStatus(item);
    const isOos = (rowSt === 'OOS');
    const isMenipis = (rowSt === 'MENIPIS');
    const isDeficit = Boolean(item.is_deficit) || Number(item.qty_stock) < 0;

    let statusBadgeHtml = '';
    if (isDeficit) {
      statusBadgeHtml = `<span class="badge" style="background: #FEF2F2; color: #991B1B; border: 1px solid #F87171; font-weight: 800;">DEFISIT (${formatNum(item.qty_stock)})</span>`;
    } else if (isOos) {
      statusBadgeHtml = `<span class="badge badge-down badge-oos" style="font-weight: 700;">HABIS (OOS)</span>`;
    } else if (isMenipis) {
      statusBadgeHtml = `<span class="badge badge-warning badge-ttn-menipis" style="font-weight: 700;">MENIPIS</span>`;
    } else {
      statusBadgeHtml = `<span class="badge badge-up badge-instock" style="font-weight: 700;">TERSEDIA</span>`;
    }

    const pClass = String(item.pareto_class || 'C').toUpperCase();
    const classBadge = (pClass === 'A') ? '<span class="badge badge-a">Kelas A</span>' : ((pClass === 'B') ? '<span class="badge badge-b">Kelas B</span>' : '<span class="badge badge-c">Kelas C</span>');
    const stockStyle = isOos
      ? 'color: #DC2626; font-weight: 700;'
      : (isMenipis ? 'color: #D97706; font-weight: 700;' : 'color: #0F172A; font-weight: 600;');

    const currentJenis = item.ttn_jenis || item.category_label || 'ATK / Lainnya';
    let optionsHtml = '';
    TTN_JENIS_OPTIONS.forEach(opt => {
      const selAttr = (opt === currentJenis) ? ' selected' : '';
      optionsHtml += `<option value="${escapeTtnHtml(opt)}"${selAttr}>${escapeTtnHtml(opt)}</option>`;
    });

    const isBkl = Boolean(item.is_ttn_bkl);
    const bklSup = item.ttn_bkl_supplier ? ` · ${escapeTtnHtml(item.ttn_bkl_supplier)}` : '';
    const bklPillHtml = isBkl
      ? `<button type="button" class="ttn-bkl-pill ttn-bkl-pill-active" onclick="toggleTtnItemBkl('${safePluJs}', false, '${safeNameJs}')" title="Barang BKL rutin — klik untuk ubah jadi Non-BKL">🚚 BKL${bklSup}</button>`
      : `<button type="button" class="ttn-bkl-pill ttn-bkl-pill-add" onclick="toggleTtnItemBkl('${safePluJs}', true, '${safeNameJs}')" title="Tandai sebagai barang BKL rutin (bisa disembunyikan)">+ BKL</button>`;

    html += `
      <tr style="${isChecked ? 'background: #F0FDF4;' : ''}">
        <td class="center">
          <input type="checkbox" class="ttn-row-cb" data-plu="${escapeTtnHtml(pluStr)}" ${isChecked ? 'checked' : ''} onchange="toggleTtnRowCheckbox('${safePluJs}', this.checked)">
        </td>
        <td class="center" style="color: #94A3B8; font-size: 11px;">${idx + 1}</td>
        <td class="center" style="font-family: monospace; font-weight: 600; color: #475569;">${pluStr}</td>
        <td style="font-weight: 600; color: #0F172A;">
          <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">
            <span>${escapeTtnHtml(item.name)}</span>
            ${bklPillHtml}
          </div>
        </td>
        <td>
          <select class="select-input ttn-jenis-select" style="width: 100%; font-size: 11px; padding: 3px 6px;" onchange="onTtnJenisChange('${safePluJs}', this.value, '${safeNameJs}')">
            ${optionsHtml}
          </select>
        </td>
        <td class="center">${classBadge}</td>
        <td class="num" style="${stockStyle}">${formatNum(item.qty_stock)}</td>
        <td class="num" style="color: #475569;">${formatNum(item.qty_sold)}</td>
        <td class="num" style="color: #475569;">${formatNum(item.pkm || 0)}</td>
        <td class="num" style="font-weight: 600; color: #0F172A;">${formatRp(item.sales_amount)}</td>
        <td class="center">${statusBadgeHtml}</td>
        <td class="center">
          <button class="btn btn-secondary btn-sm" onclick="openTtnHistoryModal('${safePluJs}')" title="Lihat riwayat pergerakan stok SKU ini">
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

async function exportTtnExcel() {
  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.export_ttn_stock_excel) {
      showToast('API export_ttn_stock_excel tidak tersedia.', true);
      return;
    }
    const scopePluSet = new Set(getTtnScopeItems().map(it => String(it.plu)));
    const checkedList = Array.from(selectedTtnPlus).filter(p => scopePluSet.has(p));
    if (checkedList.length === 0) {
      showToast('Pilih minimal 1 barang TTN (centang checkbox) sebelum mengekspor Excel.', true);
      return;
    }
    showToast(`Mengekspor ${checkedList.length} barang TTN tercentang ke Excel...`);
    const res = await window.pywebview.api.export_ttn_stock_excel(currentTtnDate, null, checkedList, currentTtnHideBkl, currentTtnSortBy);
    if (res && res.success) {
      showToast(`Berhasil mengekspor ${res.total_items || checkedList.length} barang TTN ke ${res.path}!`);
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengekspor berkas Excel.', true);
    }
  } catch (err) {
    console.error('Error saat ekspor Excel TTN:', err);
    showToast('Error ekspor Excel: ' + err, true);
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
  const isOos = (rowStatus === 'OOS');
  const isMenipis = (rowStatus === 'MENIPIS');
  const pClass = String(item.pareto_class || 'C').toUpperCase();

  if (titleEl) titleEl.textContent = `${item.name}`;
  if (subEl) subEl.textContent = `PLU: ${item.plu} • Kelas ${pClass} • Sisa Stok Saat Ini: ${formatNum(item.qty_stock)} Unit`;

  const history = item.history || [];
  if (statSnapshots) statSnapshots.textContent = `${history.length} Snapshot`;
  if (statStock) statStock.textContent = `${formatNum(item.qty_stock)} Unit`;
  if (statStatus) {
    if (isOos) {
      statStatus.textContent = 'Habis (OOS)';
      statStatus.className = 'badge badge-down badge-oos';
    } else if (isMenipis) {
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
        const isEntryOos = curStock <= 0 || String(h.status).toUpperCase() === 'OOS';
        const isEntryMenipis = !isEntryOos && curStock <= currentTtnLowThreshold;
        const entryBadge = isEntryOos
          ? '<span class="badge badge-down badge-oos">HABIS</span>'
          : (isEntryMenipis
            ? '<span class="badge badge-warning badge-ttn-menipis">MENIPIS</span>'
            : '<span class="badge badge-up badge-instock">TERSEDIA</span>');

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

        const stockStyle = isEntryOos ? 'color: #DC2626; font-weight: 700;' : 'color: #0F172A; font-weight: 600;';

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
      if (e.target === historyModal) {
        closeTtnHistoryModal();
      }
    });
  }

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const modal = document.getElementById('ttn-history-modal');
      if (modal && modal.style.display === 'flex') {
        closeTtnHistoryModal();
      }
    }
  });
});
