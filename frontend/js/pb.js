/**
 * pb.js - Unified Order & Stock Controller (Pareto Studio v3.5.2):
 * Sub-Tab 1: Order PB Indogrosir (DC) - Hybrid Pareto x LPP Engine, 100% client-side cached
 *            filtering & tokenized instant search (150ms debounce, 0 backend roundtrip per keystroke),
 *            50-row pagination, consistent 5-pill status filters (Perlu Order / Habis / Menipis / Berlebih / Semua),
 *            Pareto class/source filters (A/B/C/LPP Only/Cek LPP), Cross-Tab Search Hint Banner (Option 3A),
 *            inline Order (Pcs) override with light-blue highlight, per-row 7-digit PLU Copy + Copy Semua PLU Order,
 *            and persistent "Sudah Di-PB" checklist with auto-check on PLU copy.
 * Sub-Tab 2: Pantauan & Belanja TTN (74) delegated to ttn.js.
 * Sub-Tab 3: Audit Rak & Planogram MODIS delegated to planogram.js.
 */

let currentPbChannel = 'DC';
let currentPbSubTab = 'indogrosir'; // 'indogrosir' | 'ttn' | 'planogram'
let currentPbStockFilter = 'RESTOCK'; // 'RESTOCK' | 'OOS' | 'MENIPIS' | 'OVERLOAD' | 'ALL'
let currentPbClassFilter = 'ALL'; // 'ALL' | 'A' | 'B' | 'C' | 'LPP_ONLY' | 'PARETO_ONLY'
let currentPbCategory = 'ALL';
let currentPbModisRack = 'ALL';
let currentPbSortBy = 'DISPLAY_EMPTY_FIRST';
let pbSortInitialized = false;
let currentPbSettings = {};
let pbReasonActivePlu = '';
let currentPbSearch = '';
let currentPbIncludeBkl = false;
let currentPbData = null;
let pbFullItemsCache = [];
let pbFilteredItems = [];
let pbSearchHintsIndex = [];
let pbLastScopedBase = [];
let pbCurrentPage = 1;
const PB_PAGE_SIZE = 50;
let pbSearchDebounceTimer = null;
let pbLoadSeq = 0;

let pbUseDailySession = true;
let activePbSession = null;
let pbOrderOverrides = {}; // Map of PLU -> overridden integer order qty

// Persistent "Sudah Di-PB" checklist state (v3.5.2)
let currentPbSessionKey = '';
let pbCheckedMap = {}; // Keyed by pluNorm (lowercase/trimmed) -> { checked_order_qty, checked_at }
let currentPbHideChecked = false;

function escapePbAttr(str) {
  return String(str || '').replace(/[^a-zA-Z0-9_-]/g, '_');
}

function escapePbJs(str) {
  return String(str || '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '&quot;')
    .replace(/\r?\n/g, ' ');
}

function escapePbHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function normalizePbPluToken(val) {
  const alnum = String(val || '').replace(/[^0-9A-Za-z]/g, '');
  if (!alnum) return '';
  return alnum.replace(/^0+/, '') || '0';
}

function normalizePbCheckedMap(rawChecked) {
  const out = {};
  if (!rawChecked || typeof rawChecked !== 'object') return out;
  const source = (rawChecked.checked_items && typeof rawChecked.checked_items === 'object')
    ? rawChecked.checked_items
    : rawChecked;

  if (Array.isArray(source)) {
    source.forEach(entry => {
      if (!entry) return;
      const k = normalizePbPluToken(entry.plu_norm || entry.plu || entry.plu_raw).toLowerCase();
      if (!k) return;
      out[k] = {
        checked_order_qty: Number(entry.checked_order_qty) || 0,
        checked_at: entry.checked_at || ''
      };
    });
    return out;
  }

  Object.keys(source).forEach(rawKey => {
    const val = source[rawKey];
    if (!val) return;
    const k = normalizePbPluToken((val && typeof val === 'object' && val.plu_norm) ? val.plu_norm : rawKey).toLowerCase();
    if (!k) return;
    out[k] = (typeof val === 'object')
      ? {
          checked_order_qty: Number(val.checked_order_qty) || 0,
          checked_at: val.checked_at || ''
        }
      : { checked_order_qty: 0, checked_at: '' };
  });
  return out;
}

function isPbItemChecked(item) {
  if (!item) return false;
  const pluNorm = item._pluNorm
    ? String(item._pluNorm).trim().toLowerCase()
    : normalizePbPluToken(item.plu_norm || item._pluKey || item.plu || item.plu_raw).toLowerCase();
  return Boolean(pluNorm && Object.prototype.hasOwnProperty.call(pbCheckedMap, pluNorm));
}

function resolvePbSessionKeyFallback() {
  if (pbUseDailySession && activePbSession && activePbSession.id) {
    return 'session:' + activePbSession.id;
  }
  return 'period:' + (typeof currentPeriodId !== 'undefined' && currentPeriodId ? currentPeriodId : 'latest');
}

function updatePbCheckedProgressBadge(scopedBase) {
  const el = document.getElementById('pb-checked-progress');
  if (!el) return;
  const base = Array.isArray(scopedBase) ? scopedBase : pbFullItemsCache;
  const restockPool = base.filter(it => it._statusSimple === 'Habis' || it._statusSimple === 'Menipis');
  const targetPool = restockPool.length > 0 ? restockPool : base;
  const targetCount = targetPool.length;
  let checkedCount = 0;
  for (let i = 0; i < targetPool.length; i++) {
    if (isPbItemChecked(targetPool[i])) checkedCount++;
  }
  el.textContent = `✅ Sudah Di-PB: ${formatNum(checkedCount)} / ${formatNum(targetCount)}`;
  if (el.classList) {
    el.classList.toggle('pb-progress-complete', targetCount > 0 && checkedCount >= targetCount);
  }
}

async function setPbRowChecked(pluKey, isChecked, orderQty = null) {
  const cleanPlu = String(pluKey || '').replace(/^'+/, '').trim();
  const pluNorm = normalizePbPluToken(cleanPlu).toLowerCase();
  if (!pluNorm) return;

  const matched = pbFullItemsCache.find(it => it._pluNorm === pluNorm || it._pluKey === cleanPlu);
  const qtyVal = (orderQty !== null && orderQty !== undefined && !isNaN(Number(orderQty)))
    ? Math.max(0, parseInt(orderQty, 10) || 0)
    : (matched ? getEffectivePbOrder(matched) : 0);

  const checkedBool = Boolean(isChecked);
  if (checkedBool) {
    pbCheckedMap[pluNorm] = {
      checked_order_qty: qtyVal,
      checked_at: new Date().toISOString()
    };
  } else {
    delete pbCheckedMap[pluNorm];
  }

  const targetAttr = escapePbAttr(matched ? matched._pluKey : cleanPlu);
  const rowEl = document.getElementById(`pb-row-${targetAttr}`);
  if (rowEl) {
    if (rowEl.classList) {
      rowEl.classList.toggle('pb-row-checked', checkedBool);
    }
    const cb = rowEl.querySelector ? rowEl.querySelector('.pb-check-cb') : null;
    if (cb) {
      cb.checked = checkedBool;
    }
  }

  if (currentPbHideChecked) {
    applyPbFilters();
  } else {
    updatePbCheckedProgressBadge(pbLastScopedBase.length > 0 ? pbLastScopedBase : pbFullItemsCache);
  }

  const sessionKey = currentPbSessionKey || resolvePbSessionKeyFallback();
  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.set_pb_checked_item === 'function') {
      const res = await window.pywebview.api.set_pb_checked_item(sessionKey, cleanPlu, checkedBool, qtyVal);
      if (res && res.success === false && res.error) {
        showToast(res.error, true);
      }
    }
  } catch (err) {
    console.error('Gagal menyimpan status centang PB:', err);
  }
}

function onPbRowCheckToggle(pluKey, checked) {
  setPbRowChecked(pluKey, Boolean(checked));
}

function onPbHideCheckedChange(checked) {
  currentPbHideChecked = Boolean(checked);
  pbCurrentPage = 1;
  applyPbFilters();
}

async function resetPbCheckedItems() {
  pbCheckedMap = {};
  const sessionKey = currentPbSessionKey || resolvePbSessionKeyFallback();
  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.reset_pb_checked_items === 'function') {
      await window.pywebview.api.reset_pb_checked_items(sessionKey);
    }
  } catch (err) {
    console.error('Gagal mereset centang PB:', err);
  }
  applyPbFilters();
  showToast('Centang PB direset.');
}

function normalizePbItem(item) {
  const pluKey = String(item.plu || item.plu_raw || '').replace(/^'+/, '').trim();
  const pluNorm = String(item.plu_norm || normalizePbPluToken(pluKey)).toLowerCase();
  const nameStr = String(item.name || '');
  const deptStr = String(item.department || item.retail_dept || item.category_label || '');
  const divCode = String(item.divisi_code || '').trim();
  const divName = String(item.divisi_name || '').trim();
  const modisLoc = String(item.modis_location || item.kode_modis || '');
  const modisSearch = String(item.modis_search_text || '');
  const namaModis = String(item.nama_modis || '');

  const rawRacks = Array.isArray(item.modis_racks) ? item.modis_racks.slice() : [];
  if (item.kode_modis && !rawRacks.includes(item.kode_modis)) {
    rawRacks.push(item.kode_modis);
  }
  const racksUpper = Array.from(new Set(rawRacks.map(r => String(r || '').trim().toUpperCase()).filter(Boolean)));

  const sourceOrigin = String(item.source_origin || 'DIRECT').trim().toUpperCase();
  let statusSimple = String(item.status_sederhana || '').trim();
  if (!statusSimple) {
    if (sourceOrigin === 'PARETO_ONLY') {
      statusSimple = 'Cek LPP';
    } else if (Number(item.qty_stock) <= 0) {
      statusSimple = 'Habis';
    } else if (String(item.stock_zone || '').toUpperCase() === 'OVERLOAD') {
      statusSimple = 'Berlebih';
    } else if ((Number(item.pkm) > 0 && Number(item.qty_stock) < Number(item.pkm)) || ['KRITIS', 'REORDER'].includes(String(item.stock_zone || '').toUpperCase())) {
      statusSimple = 'Menipis';
    } else {
      statusSimple = 'Aman';
    }
  }

  const cls = String(item.pareto_class || 'C').trim().toUpperCase();
  const classRank = cls === 'A' ? 1 : (cls === 'B' ? 2 : (cls === 'C' ? 3 : 4));
  const statusRankMap = { 'Habis': 1, 'Menipis': 2, 'Cek LPP': 3, 'Aman': 4, 'Berlebih': 5 };
  const statusRank = statusRankMap[statusSimple] || 4;
  const prioritySales = Math.max(Number(item.pareto_avg_sales) || 0, Number(item.sales_amount) || 0);
  const effQty = Math.max(Number(item.effective_qty_sold) || 0, Number(item.pareto_avg_qty) || 0, Number(item.qty_sold) || 0);
  const effDsv = Number(item.effective_dsv) || (effQty > 0 ? effQty / 30.0 : 0);
  const stkVal = Number(item.qty_stock) || 0;
  const minDisplay = Math.max(1, Number(item.min_display) || 3);
  const recOrd = Math.max(0, parseInt(item.rekomendasi_order, 10) || 0);
  let displayBucket = 5;
  if (statusSimple === 'Cek LPP') displayBucket = 4;
  else if (statusSimple === 'Aman' || statusSimple === 'Berlebih') displayBucket = 5;
  else if (recOrd <= 0) displayBucket = 3;
  else if (statusSimple === 'Habis' || stkVal <= 0) displayBucket = 0;
  else if (statusSimple === 'Menipis' && stkVal < minDisplay) displayBucket = 1;
  else displayBucket = 2;

  const rackFastTier = Number(item.rack_fast_tier) || (racksUpper.length > 0 ? 3 : 4);
  const rackFastRank = Number(item.rack_fast_rank) || (racksUpper.length > 0 ? 50 : 99);
  const kodeModisUpper = String(item.kode_modis || (racksUpper[0] || '')).trim().toUpperCase();
  const hasModisRank = kodeModisUpper ? 0 : 1;
  const modisShelf = Number(item.modis_shelf) || 9999;
  const modisUrut = Number(item.modis_urut) || 9999;
  const unitCost = (Number(item.cost_unit) > 0)
    ? Number(item.cost_unit)
    : ((Number(item.hpp_unit) > 0) ? Number(item.hpp_unit) : (Number(item.unit_price) || 0));

  return {
    ...item,
    _pluKey: pluKey,
    _pluLower: pluKey.toLowerCase(),
    _pluNorm: pluNorm,
    _racksUpper: racksUpper,
    _sourceOrigin: sourceOrigin,
    _statusSimple: statusSimple,
    _cls: cls,
    _classRank: classRank,
    _statusRank: statusRank,
    _prioritySales: prioritySales,
    _effQty: effQty,
    _effDsv: effDsv,
    _displayBucket: displayBucket,
    _rackFastTier: rackFastTier,
    _rackFastRank: rackFastRank,
    _hasModisRank: hasModisRank,
    _kodeModisSort: kodeModisUpper,
    _modisShelf: modisShelf,
    _modisUrut: modisUrut,
    _unitCost: unitCost,
    _catCode: String(item.category_code || 'GENERAL').trim().toUpperCase(),
    _searchHaystack: `${nameStr} ${pluKey} ${pluNorm} ${modisLoc} ${modisSearch} ${namaModis} ${divCode} ${divName} ${deptStr}`.toLowerCase(),
  };
}

function getEffectivePbUnitCost(item) {
  if (!item) return 0;
  if (Number(item._unitCost) > 0) return Number(item._unitCost);
  if (Number(item.cost_unit) > 0) return Number(item.cost_unit);
  if (Number(item.hpp_unit) > 0) return Number(item.hpp_unit);
  return Number(item.unit_price) || 0;
}

function getEffectivePbOrder(item) {
  const pluKey = item._pluKey || String(item.plu || '').replace(/^'+/, '').trim();
  if (Object.prototype.hasOwnProperty.call(pbOrderOverrides, pluKey)) {
    return Math.max(0, parseInt(pbOrderOverrides[pluKey], 10) || 0);
  }
  return Math.max(0, parseInt(item.rekomendasi_order, 10) || 0);
}

function matchesPbSearchQuery(item, rawQuery) {
  const q = String(rawQuery || '').trim().toLowerCase();
  if (!q) return true;
  const tokens = q.split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return true;

  if (tokens.length === 1 && /^'?0+[0-9]+$/.test(tokens[0])) {
    const cleanSq = tokens[0].replace(/^'+/, '');
    const qNorm = normalizePbPluToken(cleanSq).toLowerCase();
    return item._pluLower.includes(cleanSq) || (Boolean(qNorm) && item._pluNorm === qNorm);
  }

  if (tokens.every(tok => item._searchHaystack.includes(tok))) {
    return true;
  }
  if (tokens.length === 1) {
    const qNorm = normalizePbPluToken(tokens[0]).toLowerCase();
    if (qNorm && item._pluNorm && item._pluNorm.includes(qNorm)) {
      return true;
    }
  }
  return false;
}

function matchesHintEntry(hint, rawQuery) {
  const q = String(rawQuery || '').trim().toLowerCase();
  if (!q) return false;
  const tokens = q.split(/\s+/).filter(Boolean);
  if (tokens.length === 0) return false;
  const pRaw = String(hint.plu || '').toLowerCase();
  const pNorm = String(hint.plu_norm || normalizePbPluToken(pRaw)).toLowerCase();
  const nameLower = String(hint.name || '').toLowerCase();
  if (tokens.length === 1 && /^'?0+[0-9]+$/.test(tokens[0])) {
    const cleanSq = tokens[0].replace(/^'+/, '');
    const qNorm = normalizePbPluToken(cleanSq).toLowerCase();
    return pRaw.includes(cleanSq) || (Boolean(qNorm) && pNorm === qNorm);
  }
  const hay = `${nameLower} ${pRaw} ${pNorm}`;
  if (tokens.every(tok => hay.includes(tok))) return true;
  if (tokens.length === 1) {
    const qNorm = normalizePbPluToken(tokens[0]).toLowerCase();
    if (qNorm && pNorm && pNorm.includes(qNorm)) return true;
  }
  return false;
}

/**
 * Switch sub-tab inside #view-pb between 'indogrosir', 'ttn', and 'planogram'
 */
function switchPbSubTab(subTab) {
  const raw = String(subTab || '').toLowerCase().trim();
  const normalized = (raw === 'ttn') ? 'ttn' : ((raw === 'planogram' || raw === 'audit') ? 'planogram' : 'indogrosir');
  currentPbSubTab = normalized;

  const btnInd = document.getElementById('btn-pb-subtab-indogrosir');
  const btnTtn = document.getElementById('btn-pb-subtab-ttn');
  const btnPlano = document.getElementById('btn-pb-subtab-planogram');
  if (btnInd) btnInd.classList.toggle('active', normalized === 'indogrosir');
  if (btnTtn) btnTtn.classList.toggle('active', normalized === 'ttn');
  if (btnPlano) btnPlano.classList.toggle('active', normalized === 'planogram');

  const panelInd = document.getElementById('pb-panel-indogrosir');
  const panelTtn = document.getElementById('pb-panel-ttn');
  const panelPlano = document.getElementById('pb-panel-planogram');
  if (panelInd) panelInd.style.display = (normalized === 'indogrosir') ? 'flex' : 'none';
  if (panelTtn) panelTtn.style.display = (normalized === 'ttn') ? 'flex' : 'none';
  if (panelPlano) panelPlano.style.display = (normalized === 'planogram') ? 'flex' : 'none';

  if (normalized === 'ttn') {
    if (typeof loadTtnStockData === 'function') {
      loadTtnStockData();
    }
  } else if (normalized === 'planogram') {
    if (typeof loadPlanogramAuditData === 'function') {
      loadPlanogramAuditData();
    }
  } else {
    loadPbData();
  }
}

async function checkPbSessionStatus() {
  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.get_active_pb_session_info) return;
    const res = await window.pywebview.api.get_active_pb_session_info();
    if (res && res.success && res.has_session) {
      activePbSession = res.session;
    } else {
      activePbSession = null;
      pbUseDailySession = false;
    }
    updatePbSourceBanner();
  } catch (err) {
    console.error('Error memeriksa status sesi PB:', err);
  }
}

function updatePbSourceBanner() {
  const titleEl = document.getElementById('pb-source-title');
  const badgeEl = document.getElementById('pb-source-badge');
  const descEl = document.getElementById('pb-source-desc');
  const iconEl = document.getElementById('pb-source-icon');
  const bannerEl = document.getElementById('pb-source-banner');
  const fallbackBtnLabel = document.getElementById('btn-pb-fallback-label');

  let latestLabel = 'Periode Terakhir';
  if (typeof allPeriods !== 'undefined' && allPeriods && allPeriods.length > 0) {
    latestLabel = allPeriods[allPeriods.length - 1].period_label;
  }

  const lppSnap = currentPbData && currentPbData.lpp_snapshot ? currentPbData.lpp_snapshot : null;
  const isEarlyMonth = Boolean(currentPbData && currentPbData.metrics && currentPbData.metrics.is_early_month);
  const paretoPeriodsCount = Number((currentPbData && currentPbData.total_pareto_periods) || 0);
  const earlyMonthNote = isEarlyMonth
    ? ' Mode Awal Bulan aktif: kecepatan jual & Order mengacu pada rata-rata Pareto historis.'
    : (paretoPeriodsCount > 0 ? ` Diperkaya performa Pareto lintas ${paretoPeriodsCount} bulan.` : '');

  if (lppSnap && pbUseDailySession && currentPbData.is_lpp_divisi_basis !== false) {
    if (bannerEl) bannerEl.style.borderLeftColor = '#10B981';
    if (iconEl) {
      iconEl.textContent = '🟢';
      iconEl.style.background = '#ECFDF5';
      iconEl.style.color = '#059669';
    }
    if (titleEl) titleEl.textContent = `Basis Stok LPP Aktif: ${lppSnap.report_date || 'Terbaru'}`;
    if (badgeEl) {
      badgeEl.textContent = isEarlyMonth ? 'LPP Awal Bulan × Pareto' : 'LPP By Divisi × Pareto';
      badgeEl.className = 'badge badge-up';
    }
    if (descEl) descEl.textContent = `Sumber LPP: "${lppSnap.source_filename || 'LPP By Divisi'}".${earlyMonthNote} Arsip bulanan resmi tetap steril 100%.`;
    if (fallbackBtnLabel) fallbackBtnLabel.textContent = `📁 Gunakan Data Periode Terakhir (${latestLabel})`;
  } else if (activePbSession && pbUseDailySession) {
    if (bannerEl) bannerEl.style.borderLeftColor = '#10B981';
    if (iconEl) {
      iconEl.textContent = '🟢';
      iconEl.style.background = '#ECFDF5';
      iconEl.style.color = '#059669';
    }
    if (titleEl) titleEl.textContent = `Sumber Data: Laporan Stok Harian Aktif (${activePbSession.session_date || 'Hari Ini'})`;
    if (badgeEl) {
      badgeEl.textContent = isEarlyMonth ? 'Stok Awal Bulan × Pareto' : 'Stok Harian × Pareto';
      badgeEl.className = 'badge badge-up';
    }
    if (descEl) descEl.textContent = `Memuat file: "${activePbSession.source_filename || activePbSession.session_label}" (${formatNum(activePbSession.total_items)} SKU).${earlyMonthNote}`;
    if (fallbackBtnLabel) fallbackBtnLabel.textContent = `📁 Gunakan Data Periode Terakhir (${latestLabel})`;
  } else {
    if (bannerEl) bannerEl.style.borderLeftColor = '#0284C7';
    if (iconEl) {
      iconEl.textContent = '📁';
      iconEl.style.background = '#E0F2FE';
      iconEl.style.color = '#0284C7';
    }
    if (titleEl) titleEl.textContent = `Sumber Data: Laporan Bulanan Resmi (${latestLabel})`;
    if (badgeEl) {
      badgeEl.textContent = 'Mode Fallback Bulanan';
      badgeEl.className = 'badge badge-stable';
    }
    if (descEl) {
      descEl.textContent = activePbSession
        ? `Sedang menggunakan data bulanan fallback (${latestLabel}). Draf stok harian staff (${activePbSession.source_filename}) tetap tersimpan.`
        : 'Belum ada file LPP harian yang diunggah staff. Menggunakan data snapshot stok dari laporan bulanan resmi.';
    }
    if (fallbackBtnLabel) {
      fallbackBtnLabel.textContent = activePbSession
        ? '🟢 Kembali ke Stok Harian Aktif'
        : `Gunakan Data Periode Terakhir (${latestLabel})`;
    }
  }
}

async function triggerUploadDailyPb() {
  try {
    showToast('Membuka file dialog LPP / Stok PB...');
    const res = await window.pywebview.api.upload_pb_session_dialog();
    if (res && res.success) {
      showToast(res.message || `Laporan stok berhasil dimuat (${formatNum(res.total_items || res.total_sku || 0)} SKU)!`);
      pbUseDailySession = true;
      pbOrderOverrides = {};
      pbCheckedMap = {};
      currentPbSessionKey = '';
      currentPbHideChecked = false;
      const hideCheckedEl = document.getElementById('pb-hide-checked');
      if (hideCheckedEl) hideCheckedEl.checked = false;
      if (typeof cachedPlanogramData !== 'undefined') cachedPlanogramData = null;
      await checkPbSessionStatus();
      await loadPbData();
      if (typeof loadTtnStockData === 'function') {
        loadTtnStockData();
      }
      if (currentPbSubTab === 'planogram' && typeof loadPlanogramAuditData === 'function') {
        await loadPlanogramAuditData(true);
      }
      if (typeof loadCurrentPeriodData === 'function') {
        await loadCurrentPeriodData();
      }
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengunggah file stok harian.', true);
    }
  } catch (err) {
    showToast('Error upload stok harian: ' + err, true);
  }
}

async function togglePbSourceFallback() {
  if (!activePbSession && pbUseDailySession) {
    showToast('Tidak ada file stok harian aktif. Silakan unggah laporan stok harian terlebih dahulu.');
    return;
  }
  pbUseDailySession = !pbUseDailySession;
  pbOrderOverrides = {};
  pbCheckedMap = {};
  currentPbSessionKey = '';
  updatePbSourceBanner();
  await loadPbData();
  if (pbUseDailySession) {
    showToast('Beralih ke draf Stok Harian Aktif');
  } else {
    showToast('Beralih ke Data Periode Bulanan Fallback');
  }
}

function setPbChannel(channel) {
  currentPbChannel = channel || 'DC';
  const exportBtnLabel = document.getElementById('btn-export-pb-label');
  const budgetTitle = document.getElementById('pb-kpi-budget-title');

  if (currentPbChannel === 'PLU_74') {
    if (exportBtnLabel) exportBtnLabel.textContent = 'Ekspor Checklist Belanja Manual';
    if (budgetTitle) budgetTitle.textContent = 'Est. Modal Belanja PLU 74';
  } else {
    if (exportBtnLabel) exportBtnLabel.textContent = 'Ekspor Formulir PB Indogrosir';
    if (budgetTitle) budgetTitle.textContent = 'Est. Modal Order Indogrosir';
  }

  loadPbData();
}

function syncPbStockPillUI() {
  const pillsGroup = document.getElementById('pb-stock-pills');
  if (!pillsGroup) return;
  const target = currentPbStockFilter === 'SAFETY' ? 'MENIPIS' : currentPbStockFilter;
  pillsGroup.querySelectorAll('button').forEach(b => {
    const df = String(b.getAttribute('data-filter') || '').toUpperCase();
    b.classList.toggle('active', df === target);
  });
}

function syncPbClassPillUI() {
  const pillsGroup = document.getElementById('pb-class-pills');
  if (!pillsGroup) return;
  pillsGroup.querySelectorAll('button').forEach(b => {
    const dc = String(b.getAttribute('data-cls') || '').toUpperCase();
    b.classList.toggle('active', dc === currentPbClassFilter);
  });
}

function setPbStockFilter(stkFilter, btn) {
  const raw = String(stkFilter || 'RESTOCK').trim().toUpperCase();
  currentPbStockFilter = (raw === 'SAFETY') ? 'MENIPIS' : raw;
  if (btn && btn.parentElement) {
    btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  } else {
    syncPbStockPillUI();
  }
  pbCurrentPage = 1;
  applyPbFilters();
}

function setPbClassFilter(clsFilter, btn) {
  const raw = String(clsFilter || 'ALL').trim().toUpperCase();
  currentPbClassFilter = raw;
  if (raw === 'PARETO_ONLY' && currentPbStockFilter !== 'ALL') {
    currentPbStockFilter = 'ALL';
    syncPbStockPillUI();
  }
  if (btn && btn.parentElement) {
    btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  } else {
    syncPbClassPillUI();
  }
  pbCurrentPage = 1;
  applyPbFilters();
}

function onPbCategoryFilterChange() {
  currentPbCategory = 'ALL';
  pbCurrentPage = 1;
  applyPbFilters();
}

function onPbModisFilterChange() {
  const sel = document.getElementById('pb-modis-select');
  currentPbModisRack = sel && sel.value ? String(sel.value).trim().toUpperCase() : 'ALL';
  pbCurrentPage = 1;
  applyPbFilters();
}

function onPbSortChange() {
  const sel = document.getElementById('pb-sort-select');
  currentPbSortBy = sel && sel.value ? String(sel.value).trim().toUpperCase() : 'DISPLAY_EMPTY_FIRST';
  pbSortInitialized = true;
  pbCurrentPage = 1;
  applyPbFilters();

  // Ingat otomatis pilihan sorting terakhir di pengaturan lokal
  if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
    window.pywebview.api.save_pb_settings({ default_pb_sort: currentPbSortBy }).catch(() => {});
  }
}

function togglePbAdvancedDrawer() {
  const drawer = document.getElementById('pb-advanced-drawer');
  const caret = document.getElementById('pb-adv-caret');
  if (!drawer) return;
  const isOpen = drawer.style.display !== 'none';
  drawer.style.display = isOpen ? 'none' : 'flex';
  if (caret) caret.textContent = isOpen ? '▾' : '▴';
}

function openPbSettingsModal() {
  const modal = document.getElementById('pb-settings-modal');
  if (!modal) return;
  const cfg = currentPbSettings || {};
  const setVal = (id, v) => {
    const el = document.getElementById(id);
    if (el) el.value = String(v);
  };
  setVal('pb-set-default-sort', cfg.default_pb_sort || currentPbSortBy || 'DISPLAY_EMPTY_FIRST');
  setVal('pb-set-tgt-sf', cfg.target_days_super_fast ?? 15);
  setVal('pb-set-tgt-fast', cfg.target_days_fast ?? 12);
  setVal('pb-set-tgt-reg', cfg.target_days_regular ?? 9);
  setVal('pb-set-buf-sf', cfg.buffer_days_super_fast ?? 5);
  setVal('pb-set-buf-fast', cfg.buffer_days_fast ?? 3);
  setVal('pb-set-buf-reg', cfg.buffer_days_regular ?? 1.5);
  const spCb = document.getElementById('pb-set-smart-pack');
  if (spCb) spCb.checked = Boolean(cfg.smart_pack_rounding);
  modal.style.display = 'flex';
}

function closePbSettingsModal() {
  const modal = document.getElementById('pb-settings-modal');
  if (modal) modal.style.display = 'none';
}

async function savePbSettingsFromModal() {
  const getVal = (id, fb) => {
    const el = document.getElementById(id);
    return el ? el.value : fb;
  };
  const spCb = document.getElementById('pb-set-smart-pack');
  const payload = {
    default_pb_sort: String(getVal('pb-set-default-sort', currentPbSortBy) || 'DISPLAY_EMPTY_FIRST').toUpperCase(),
    target_days_super_fast: Number(getVal('pb-set-tgt-sf', 15)) || 15,
    target_days_fast: Number(getVal('pb-set-tgt-fast', 12)) || 12,
    target_days_regular: Number(getVal('pb-set-tgt-reg', 9)) || 9,
    buffer_days_super_fast: Number(getVal('pb-set-buf-sf', 5)) || 5,
    buffer_days_fast: Number(getVal('pb-set-buf-fast', 3)) || 3,
    buffer_days_regular: Number(getVal('pb-set-buf-reg', 1.5)) || 1.5,
    smart_pack_rounding: Boolean(spCb && spCb.checked),
  };

  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_settings === 'function') {
      const res = await window.pywebview.api.save_pb_settings(payload);
      if (res && res.success) {
        currentPbSettings = res.settings || payload;
        currentPbSortBy = currentPbSettings.default_pb_sort || payload.default_pb_sort;
        pbSortInitialized = true;
        const sortSel = document.getElementById('pb-sort-select');
        if (sortSel) sortSel.value = currentPbSortBy;
        closePbSettingsModal();
        showToast('Pengaturan PB disimpan! Menghitung ulang...');
        await loadPbData();
        return;
      }
      showToast((res && res.error) ? res.error : 'Gagal menyimpan pengaturan PB.', true);
    }
  } catch (err) {
    showToast('Error menyimpan pengaturan PB: ' + err, true);
  }
}

function openPbReasonModal(pluKey) {
  const cleanKey = String(pluKey || '').replace(/^'+/, '').trim();
  const item = pbFullItemsCache.find(it => it._pluKey === cleanKey);
  if (!item) return;
  pbReasonActivePlu = cleanKey;

  const modal = document.getElementById('pb-reason-modal');
  const titleEl = document.getElementById('pb-reason-title');
  const subEl = document.getElementById('pb-reason-sub');
  const textEl = document.getElementById('pb-reason-text');
  const statsEl = document.getElementById('pb-reason-stats');
  const packInp = document.getElementById('pb-reason-pack-input');
  const packHint = document.getElementById('pb-reason-pack-hint');

  const effOrder = getEffectivePbOrder(item);
  const unitCost = getEffectivePbUnitCost(item);
  const dsvTxt = (Number(item._effDsv) || 0).toFixed(1).replace('.', ',');
  const hppSrcLabel = (item.hpp_source === 'PARETO_SELL_EST') ? 'Est. Harga Jual (~est)' : 'HPP LPP Murni';

  if (titleEl) titleEl.textContent = item.name || 'Penjelasan Saran Pesan';
  if (subEl) subEl.textContent = `PLU ${item._pluKey} • Kelas ${item._cls} • ${item.modis_primary_pill || 'Non-MODIS'}`;
  if (textEl) {
    textEl.textContent = item.order_reason_text || `Stok sisa ${formatNum(item.qty_stock)} pcs, laku ~${dsvTxt}/hari. Saran pesan ${formatNum(effOrder)} pcs.`;
  }
  if (statsEl) {
    statsEl.innerHTML = `
      <div class="pb-reason-stat"><span>Stok Saat Ini</span><strong>${formatNum(item.qty_stock)} pcs</strong></div>
      <div class="pb-reason-stat"><span>Laku Rata-Rata</span><strong>${dsvTxt} pcs/hr</strong></div>
      <div class="pb-reason-stat"><span>Batas Aman / Target</span><strong>${formatNum(item.min_stock)} / ${formatNum(item.max_stock)} pcs</strong></div>
      <div class="pb-reason-stat"><span>Basis Harga Modal</span><strong>${formatRp(unitCost)} <small style="color:#64748B;font-weight:500;">(${hppSrcLabel})</small></strong></div>
    `;
  }
  if (packInp) {
    packInp.value = item.pack_size_override ? String(item.pack_size_override) : '';
  }
  if (packHint) {
    packHint.textContent = item.pack_size > 1
      ? `Saat ini: ${item.pack_size} pcs/${item.pack_unit || 'dus'} (isi 0 untuk otomatis)`
      : 'Kosongkan atau isi 0 untuk kembali otomatis';
  }
  if (modal) modal.style.display = 'flex';
}

function closePbReasonModal() {
  const modal = document.getElementById('pb-reason-modal');
  if (modal) modal.style.display = 'none';
  pbReasonActivePlu = '';
}

async function savePbReasonPackOverride() {
  if (!pbReasonActivePlu) return;
  const packInp = document.getElementById('pb-reason-pack-input');
  const rawVal = packInp ? parseInt(packInp.value, 10) : 0;
  const packVal = (!isNaN(rawVal) && rawVal > 0) ? rawVal : null;
  try {
    if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.save_pb_sku_rule === 'function') {
      const res = await window.pywebview.api.save_pb_sku_rule(pbReasonActivePlu, packVal, null, null);
      if (res && res.success) {
        closePbReasonModal();
        showToast(packVal ? `Isi kemasan PLU ${pbReasonActivePlu} disimpan: ${packVal} pcs/dus.` : `Isi kemasan PLU ${pbReasonActivePlu} dikembalikan ke otomatis.`);
        await loadPbData();
        return;
      }
      showToast((res && res.error) ? res.error : 'Gagal menyimpan isi kemasan.', true);
    }
  } catch (err) {
    showToast('Error menyimpan isi kemasan: ' + err, true);
  }
}

function cleanPbRackTitle(rawName) {
  let s = String(rawName || '').trim();
  s = s.replace(/^OMI\s*;\s*/i, '').trim();
  s = s.replace(/\s+\d+\s+RAK\s+(SINGLE|DOUBLE).*$/i, '').trim();
  s = s.replace(/\s+TANPA\s+PERISHABLE$/i, '').trim();
  if (s.length > 28) s = s.slice(0, 27) + '…';
  return s;
}

function buildPbModisCellHtml(item) {
  const primaryPill = item.modis_primary_pill || item.modis_location || item.kode_modis || '';
  const extraCount = Number(item.modis_extra_count) || Math.max(0, (item._racksUpper ? item._racksUpper.length : 0) - 1);
  const fullLoc = item.modis_location || primaryPill;
  const rackTitle = cleanPbRackTitle(item.nama_modis || '');

  if (primaryPill) {
    const extraHtml = extraCount > 0
      ? ` <span class="badge" style="background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; font-size: 9px; padding: 1px 5px;" title="Semua lokasi rak: ${escapePbHtml(fullLoc)}">+${extraCount} rak</span>`
      : '';
    const subLine = rackTitle
      ? `<div style="font-size: 10px; color: #64748B; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 185px;" title="${escapePbHtml(item.nama_modis || fullLoc)}">${escapePbHtml(rackTitle)}</div>`
      : '';
    return `
      <div style="display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap;">
        <span class="badge badge-stable" style="font-size: 10px; padding: 2px 6px;" title="${escapePbHtml(fullLoc)}">📍 ${escapePbHtml(primaryPill)}</span>${extraHtml}
      </div>
      ${subLine}
    `;
  }

  const divCode = String(item.divisi_code || '').trim();
  const divName = String(item.divisi_name || '').trim();
  if (divCode) {
    const shortDiv = divName.length > 24 ? divName.slice(0, 23) + '…' : divName;
    return `
      <span class="badge" style="background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; font-size: 10px; padding: 2px 6px;" title="Non-MODIS • Divisi LPP ${escapePbHtml(divCode)} ${escapePbHtml(divName)}">📦 Non-MODIS</span>
      <div style="font-size: 10px; color: #64748B; margin-top: 2px;" title="${escapePbHtml(divName)}">Div. ${escapePbHtml(divCode)}${shortDiv ? ' • ' + escapePbHtml(shortDiv) : ''}</div>
    `;
  }
  return `
    <span class="badge" style="background: #F8FAFC; color: #64748B; border: 1px solid #E2E8F0; font-size: 10px; padding: 2px 6px;">📦 Non-MODIS</span>
    <div style="font-size: 10px; color: #94A3B8; margin-top: 2px;">Floor / Non-Planogram</div>
  `;
}

function populatePbModisSelect(racks) {
  const sel = document.getElementById('pb-modis-select');
  if (!sel || !Array.isArray(racks)) return;
  const prevVal = currentPbModisRack || sel.value || 'ALL';

  const countByRack = {};
  let nonModisCnt = 0;
  pbFullItemsCache.forEach(it => {
    if (!it._racksUpper || it._racksUpper.length === 0) {
      nonModisCnt++;
    } else {
      it._racksUpper.forEach(rc => {
        countByRack[rc] = (countByRack[rc] || 0) + 1;
      });
    }
  });

  sel.innerHTML = '';
  sel.appendChild(new Option(`📍 Semua Rak MODIS (${formatNum(pbFullItemsCache.length)} SKU)`, 'ALL'));
  sel.appendChild(new Option(`📦 Belum di MODIS / Non-Planogram (${formatNum(nonModisCnt)} SKU)`, 'NON_MODIS'));
  racks.forEach(r => {
    if (!r || !r.kode_modis) return;
    const code = String(r.kode_modis).trim().toUpperCase();
    const shortName = r.rack_short || r.kode_modis;
    const cleanTitle = cleanPbRackTitle(r.nama_modis || '');
    const dcCnt = countByRack[code] || 0;
    const label = cleanTitle
      ? `📍 ${shortName} — ${cleanTitle} (${dcCnt} SKU)`
      : `📍 ${r.kode_modis} (${dcCnt} SKU)`;
    const opt = new Option(label, code);
    if (code === prevVal) opt.selected = true;
    sel.appendChild(opt);
  });
  if (prevVal === 'NON_MODIS') {
    sel.value = 'NON_MODIS';
  }
}

/**
 * Loads full PB catalog ONCE from Python backend into pbFullItemsCache.
 * All subsequent search, status-tab switch, class/dept/MODIS filter, sort, and pagination run 100% client-side (<2ms).
 */
async function loadPbData() {
  const reqSeq = ++pbLoadSeq;
  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.get_pb_data) return;
    const tbody = document.getElementById('pb-table-body');
    if (pbFullItemsCache.length === 0 && tbody) {
      tbody.innerHTML = '<tr><td colspan="9" class="center" style="padding: 36px; color: #94A3B8;">Memuat katalog Order PB (Pareto × LPP)...</td></tr>';
    }

    const res = await window.pywebview.api.get_pb_data(
      currentPeriodId,
      'ALL',
      'ALL',
      'ALL',
      '',
      0.0,
      'ALL',
      currentPbChannel,
      pbUseDailySession,
      'ALL',
      currentPbSortBy,
      'ALL',
      currentPbIncludeBkl
    );
    if (reqSeq !== pbLoadSeq) return;

    if (res && res.success) {
      currentPbData = res;
      if (res.pb_settings && typeof res.pb_settings === 'object') {
        currentPbSettings = res.pb_settings;
        if (!pbSortInitialized && res.pb_settings.default_pb_sort) {
          currentPbSortBy = String(res.pb_settings.default_pb_sort).trim().toUpperCase();
          pbSortInitialized = true;
          const sortSel = document.getElementById('pb-sort-select');
          if (sortSel) sortSel.value = currentPbSortBy;
        }
      }
      const rawItems = Array.isArray(res.items) ? res.items : [];
      pbFullItemsCache = rawItems.map(normalizePbItem);
      pbSearchHintsIndex = Array.isArray(res.search_hints_index) ? res.search_hints_index : [];

      const bklCntEl = document.getElementById('pb-cnt-bkl');
      const totalBkl = Number(res.total_bkl_count ?? (res.metrics && res.metrics.total_bkl_count) ?? 0);
      if (bklCntEl) {
        bklCntEl.textContent = totalBkl > 0 ? `(${formatNum(totalBkl)})` : '';
      }
      const bklCb = document.getElementById('pb-include-bkl');
      if (bklCb) {
        bklCb.checked = Boolean(currentPbIncludeBkl);
      }

      if (Array.isArray(res.modis_racks) && res.modis_racks.length > 0) {
        populatePbModisSelect(res.modis_racks);
      }
      if (res.is_daily_session !== undefined) {
        pbUseDailySession = res.is_daily_session;
        if (res.session_info) activePbSession = res.session_info;
        updatePbSourceBanner();
      }

      const prevSessionKey = currentPbSessionKey;
      const fallbackSessionKey = (pbUseDailySession && res.session_info && res.session_info.id)
        ? ('session:' + res.session_info.id)
        : ('period:' + (typeof currentPeriodId !== 'undefined' && currentPeriodId ? currentPeriodId : 'latest'));
      currentPbSessionKey = String(res.session_key || fallbackSessionKey);

      if (res.checked_items !== undefined && res.checked_items !== null) {
        pbCheckedMap = normalizePbCheckedMap(res.checked_items);
      } else if (window.pywebview && window.pywebview.api && typeof window.pywebview.api.get_pb_checked_items === 'function') {
        try {
          const chkRes = await window.pywebview.api.get_pb_checked_items(currentPbSessionKey);
          if (reqSeq !== pbLoadSeq) return;
          if (chkRes && chkRes.success) {
            pbCheckedMap = normalizePbCheckedMap(chkRes.checked_items || chkRes.items || {});
          } else if (prevSessionKey !== currentPbSessionKey) {
            pbCheckedMap = {};
          }
        } catch (chkErr) {
          console.warn('Gagal memuat status centang PB:', chkErr);
          if (prevSessionKey !== currentPbSessionKey) pbCheckedMap = {};
        }
      } else if (prevSessionKey !== currentPbSessionKey) {
        pbCheckedMap = {};
      }

      pbCurrentPage = 1;
      applyPbFilters();
    } else {
      if (res && res.is_locked) {
        showFileLockModal(res.error);
      } else {
        showToast(res ? res.error : 'Gagal memuat rekomendasi PB', true);
      }
    }
  } catch (err) {
    if (reqSeq !== pbLoadSeq) return;
    showToast('Error PB: ' + err, true);
  }
}

/**
 * Pure client-side filtering, counting, sorting, cross-tab hint detection & 50-row rendering (< 2ms, 0 IPC)
 */
function applyPbFilters() {
  const searchEl = document.getElementById('pb-search');
  if (searchEl) {
    currentPbSearch = String(searchEl.value || '').trim();
  }

  const rackFilter = String(currentPbModisRack || 'ALL').trim().toUpperCase();
  const catFilter = String(currentPbCategory || 'ALL').trim().toUpperCase();
  const clsFilter = String(currentPbClassFilter || 'ALL').trim().toUpperCase();
  const stkFilter = String(currentPbStockFilter || 'RESTOCK').trim().toUpperCase();

  // Stage 1: Filter by Dept, MODIS Rack, Class/Source (BEFORE status pill & search -> for pill counts & KPI cards)
  const scopedBase = pbFullItemsCache.filter(item => {
    if (catFilter && catFilter !== 'ALL') {
      if (item._catCode !== catFilter) return false;
    }
    if (rackFilter && rackFilter !== 'ALL') {
      if (rackFilter === 'NON_MODIS') {
        if (item._racksUpper.length > 0) return false;
      } else if (!item._racksUpper.includes(rackFilter)) {
        return false;
      }
    }
    if (clsFilter && clsFilter !== 'ALL') {
      if (clsFilter === 'LPP_ONLY') {
        if (item._sourceOrigin !== 'LPP_ONLY') return false;
      } else if (clsFilter === 'PARETO_ONLY') {
        if (item._sourceOrigin !== 'PARETO_ONLY') return false;
      } else if (item._cls !== clsFilter) {
        return false;
      }
    }
    return true;
  });

  pbLastScopedBase = scopedBase;
  updatePbCheckedProgressBadge(scopedBase);

  // Stage 2: Search match across scopedBase AND across full catalog (for Option 3A cross-tab hint banner)
  const searchScoped = currentPbSearch
    ? scopedBase.filter(it => matchesPbSearchQuery(it, currentPbSearch))
    : scopedBase;

  // Compute exact counts per status tab from searchScoped (100% consistent with displayed table!)
  let cntOos = 0;
  let cntMenipis = 0;
  let cntOverload = 0;
  let cntParetoOnly = 0;
  let cntClassAKritis = 0;
  let totalOverloadCapital = 0;
  let totalLostSalesDaily = 0;

  searchScoped.forEach(it => {
    if (it._statusSimple === 'Habis') {
      cntOos++;
      totalLostSalesDaily += Number(it.est_lost_sales_daily) || 0;
      if (it._cls === 'A') cntClassAKritis++;
    } else if (it._statusSimple === 'Menipis') {
      cntMenipis++;
      if (it._cls === 'A') cntClassAKritis++;
    } else if (it._statusSimple === 'Berlebih') {
      cntOverload++;
      totalOverloadCapital += (Number(it.qty_stock) || 0) * getEffectivePbUnitCost(it);
    }
    if (it._sourceOrigin === 'PARETO_ONLY') {
      cntParetoOnly++;
    }
  });
  const cntRestock = cntOos + cntMenipis;
  const cntAll = searchScoped.length;

  // Update badge counts on status pills
  const setTxt = (id, val) => {
    const el = document.getElementById(id);
    if (el) el.textContent = `(${formatNum(val)})`;
  };
  setTxt('pb-cnt-restock', cntRestock);
  setTxt('pb-cnt-oos', cntOos);
  setTxt('pb-cnt-menipis', cntMenipis);
  setTxt('pb-cnt-overload', cntOverload);
  setTxt('pb-cnt-all', cntAll);

  // Total PARETO_ONLY across full catalog (for Cek LPP class pill badge)
  const totalParetoOnlyCatalog = pbFullItemsCache.reduce((acc, it) => acc + (it._sourceOrigin === 'PARETO_ONLY' ? 1 : 0), 0);
  const poBadgeEl = document.getElementById('pb-cnt-pareto-only');
  if (poBadgeEl) {
    poBadgeEl.textContent = totalParetoOnlyCatalog > 0 ? `(${formatNum(totalParetoOnlyCatalog)})` : '';
  }

  // Stage 3: Apply Status Pill Filter + optional Hide Checked filter
  const filtered = searchScoped.filter(it => {
    if (currentPbHideChecked && isPbItemChecked(it)) {
      return false;
    }
    if (stkFilter === 'RESTOCK') {
      return it._statusSimple === 'Habis' || it._statusSimple === 'Menipis';
    }
    if (stkFilter === 'OOS') {
      return it._statusSimple === 'Habis';
    }
    if (stkFilter === 'MENIPIS' || stkFilter === 'SAFETY') {
      return it._statusSimple === 'Menipis';
    }
    if (stkFilter === 'OVERLOAD' || stkFilter === 'BERLEBIH') {
      return it._statusSimple === 'Berlebih';
    }
    if (stkFilter === 'PARETO_ONLY') {
      return it._sourceOrigin === 'PARETO_ONLY';
    }
    return true; // 'ALL'
  });

  // Stage 4: Client-side Sort (5 Mode Pilihan User — 100% sinkron dengan backend)
  const sortMode = String(currentPbSortBy || 'DISPLAY_EMPTY_FIRST').trim().toUpperCase();
  filtered.sort((a, b) => {
    if (stkFilter === 'OVERLOAD' || stkFilter === 'BERLEBIH') {
      const capA = (Number(a.qty_stock) || 0) * getEffectivePbUnitCost(a);
      const capB = (Number(b.qty_stock) || 0) * getEffectivePbUnitCost(b);
      if (capB !== capA) return capB - capA;
      return (Number(b.doh_days) || 0) - (Number(a.doh_days) || 0);
    }
    if (sortMode === 'DISPLAY_EMPTY_FIRST') {
      if (a._displayBucket !== b._displayBucket) return a._displayBucket - b._displayBucket;
      if (a._rackFastTier !== b._rackFastTier) return a._rackFastTier - b._rackFastTier;
      if (a._rackFastRank !== b._rackFastRank) return a._rackFastRank - b._rackFastRank;
      if (b._effDsv !== a._effDsv) return b._effDsv - a._effDsv;
      return b._prioritySales - a._prioritySales;
    }
    if (sortMode === 'MODIS_ROUTE') {
      if (a._hasModisRank !== b._hasModisRank) return a._hasModisRank - b._hasModisRank;
      if (a._kodeModisSort !== b._kodeModisSort) return a._kodeModisSort.localeCompare(b._kodeModisSort);
      if (a._modisShelf !== b._modisShelf) return a._modisShelf - b._modisShelf;
      if (a._modisUrut !== b._modisUrut) return a._modisUrut - b._modisUrut;
      return String(a.name || '').localeCompare(String(b.name || ''));
    }
    if (sortMode === 'VELOCITY_DESC') {
      if (b._effDsv !== a._effDsv) return b._effDsv - a._effDsv;
      if (a._statusRank !== b._statusRank) return a._statusRank - b._statusRank;
      return b._prioritySales - a._prioritySales;
    }
    if (sortMode === 'URGENCY_SALES') {
      if (a._statusRank !== b._statusRank) return a._statusRank - b._statusRank;
      if (b._prioritySales !== a._prioritySales) return b._prioritySales - a._prioritySales;
      return a._classRank - b._classRank;
    }
    if (sortMode === 'SALES_DESC') {
      if (b._prioritySales !== a._prioritySales) return b._prioritySales - a._prioritySales;
      return b._effQty - a._effQty;
    }
    if (sortMode === 'QTY_DESC') {
      if (b._effQty !== a._effQty) return b._effQty - a._effQty;
      return b._prioritySales - a._prioritySales;
    }
    if (sortMode === 'ORDER_DESC') {
      const ordDiff = getEffectivePbOrder(b) - getEffectivePbOrder(a);
      if (ordDiff !== 0) return ordDiff;
      const costDiff = (getEffectivePbOrder(b) * getEffectivePbUnitCost(b)) - (getEffectivePbOrder(a) * getEffectivePbUnitCost(a));
      if (costDiff !== 0) return costDiff;
      return b._prioritySales - a._prioritySales;
    }
    // PARETO_PRIORITY: Kelas A->B->C -> Urgensi (Habis->Menipis->Cek LPP->Aman->Berlebih) -> Omset Pareto DESC -> Qty DESC
    if (a._classRank !== b._classRank) return a._classRank - b._classRank;
    if (a._statusRank !== b._statusRank) return a._statusRank - b._statusRank;
    const urgDiff = (Number(a.urgency_rank) || 3) - (Number(b.urgency_rank) || 3);
    if (urgDiff !== 0) return urgDiff;
    if (b._prioritySales !== a._prioritySales) return b._prioritySales - a._prioritySales;
    return b._effQty - a._effQty;
  });

  pbFilteredItems = filtered;

  // Update KPI Cards with 100% live consistent numbers
  renderPbKPI({
    total_oos: cntOos,
    total_menipis: cntMenipis,
    total_safety_kritis: cntMenipis,
    total_class_a_kritis: cntClassAKritis,
    total_reorder: cntRestock,
    total_overload: cntOverload,
    total_overload_capital: totalOverloadCapital,
    total_lost_sales_daily: totalLostSalesDaily,
    total_order_units: 0,
    total_estimasi_budget: 0,
  });

  // Render Option 3A Cross-Tab Search Hint Banner
  renderPbSearchHintBanner(currentPbSearch, filtered.length, searchScoped.length);

  renderPbTablePage();
}

function renderPbSearchHintBanner(query, visibleCount, sameScopeAllStatusCount) {
  const banner = document.getElementById('pb-search-hint-banner');
  if (!banner) return;

  if (!query) {
    banner.style.display = 'none';
    banner.innerHTML = '';
    return;
  }

  const allCatalogMatches = pbFullItemsCache.filter(it => matchesPbSearchQuery(it, query));
  const hiddenInOtherTabsOrFilters = Math.max(0, allCatalogMatches.length - visibleCount);

  const hintMatches = pbSearchHintsIndex.filter(h => matchesHintEntry(h, query));
  const ttnHints = hintMatches.filter(h => h.reason === 'TTN');
  const bklHints = hintMatches.filter(h => h.reason === 'BKL');
  const ycgHints = hintMatches.filter(h => h.reason === 'YCG');
  const nonRitelHints = hintMatches.filter(h => h.reason === 'NON_RITEL');

  const parts = [];
  const actions = [];

  if (hiddenInOtherTabsOrFilters > 0) {
    const otherStatusSet = new Set();
    allCatalogMatches.forEach(it => {
      if (!pbFilteredItems.includes(it)) {
        otherStatusSet.add(it._statusSimple);
      }
    });
    const statusLabels = Array.from(otherStatusSet).join(', ');
    parts.push(`🔎 Ditemukan <strong>${formatNum(hiddenInOtherTabsOrFilters)} produk lain</strong> di luar tab/filter aktif (status: <strong>${escapePbHtml(statusLabels || 'Lainnya')}</strong>).`);
    actions.push(`<button class="btn btn-primary btn-sm" onclick="jumpPbSearchToAllSku()">📦 Tampilkan Semua (${formatNum(allCatalogMatches.length)})</button>`);
  }

  if (bklHints.length > 0 && !currentPbIncludeBkl) {
    const sampleBkl = bklHints[0];
    const sampleName = escapePbHtml(sampleBkl.name || sampleBkl.plu);
    const brandNote = sampleBkl.bkl_brand ? ` (${escapePbHtml(sampleBkl.bkl_brand)})` : '';
    parts.push(`🚚 Ditemukan <strong>${formatNum(bklHints.length)} produk BKL Supplier Langsung</strong>${brandNote} seperti <em>${sampleName}</em> yang disembunyikan dari PB DC.`);
    actions.push(`<button class="btn btn-secondary btn-sm" onclick="enablePbIncludeBkl()">🚚 Sertakan Barang BKL</button>`);
  }

  if (ttnHints.length > 0) {
    const sampleName = escapePbHtml(ttnHints[0].name || ttnHints[0].plu);
    parts.push(`🌾 Ditemukan <strong>${formatNum(ttnHints.length)} produk TTN (Divisi 550 / 74)</strong> seperti <em>${sampleName}</em> di Sub-Tab Pantauan TTN.`);
    actions.push(`<button class="btn btn-secondary btn-sm" onclick="jumpPbSearchToTtn('${escapePbJs(query)}')">🌾 Buka di Tab TTN</button>`);
  }

  if (ycgHints.length > 0 || nonRitelHints.length > 0) {
    const exclTotal = ycgHints.length + nonRitelHints.length;
    const sample = ycgHints[0] || nonRitelHints[0];
    parts.push(`ℹ️ <strong>${formatNum(exclTotal)} produk</strong> (mis. <em>${escapePbHtml(sample.name)}</em>) dikecualikan otomatis dari Order DC karena berjenis <strong>${sample.reason}</strong>.`);
  }

  if (parts.length === 0) {
    banner.style.display = 'none';
    banner.innerHTML = '';
    return;
  }

  banner.style.display = 'flex';
  banner.innerHTML = `
    <div style="display: flex; flex-direction: column; gap: 3px;">${parts.map(p => `<div>${p}</div>`).join('')}</div>
    <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap;">${actions.join('')}</div>
  `;
}

function onPbIncludeBklChange(checked) {
  currentPbIncludeBkl = Boolean(checked);
  loadPbData();
}

function enablePbIncludeBkl() {
  currentPbIncludeBkl = true;
  const bklCb = document.getElementById('pb-include-bkl');
  if (bklCb) bklCb.checked = true;
  loadPbData();
}

function formatPbPackHint(qty, packSize, packUnit) {
  const q = Number(qty) || 0;
  const p = Number(packSize) || 1;
  if (p <= 1 || q < p * 0.5) return '';
  const unit = String(packUnit || 'dus');
  const approx = (q / p).toFixed(1).replace('.', ',').replace(/,0$/, '');
  return `≈ ${approx} ${escapePbHtml(unit)} (${p})`;
}

function jumpPbSearchToAllSku() {
  currentPbStockFilter = 'ALL';
  currentPbClassFilter = 'ALL';
  currentPbCategory = 'ALL';
  currentPbModisRack = 'ALL';
  currentPbHideChecked = false;

  syncPbStockPillUI();
  syncPbClassPillUI();
  const modSel = document.getElementById('pb-modis-select');
  if (modSel) modSel.value = 'ALL';
  const hideCb = document.getElementById('pb-hide-checked');
  if (hideCb) hideCb.checked = false;

  pbCurrentPage = 1;
  applyPbFilters();
}

function jumpPbSearchToTtn(query) {
  const q = String(query || currentPbSearch || '').trim();
  switchPbSubTab('ttn');
  const ttnSearchEl = document.getElementById('ttn-search-input');
  if (ttnSearchEl) {
    ttnSearchEl.value = q;
    if (typeof onTtnSearchInput === 'function') {
      onTtnSearchInput();
    }
  }
}

function renderPbKPI(metrics) {
  if (!metrics) return;
  const budgetEl = document.getElementById('pb-kpi-budget');
  if (budgetEl) budgetEl.textContent = formatRp(metrics.total_estimasi_budget || 0);

  const unitsEl = document.getElementById('pb-kpi-units');
  if (unitsEl) unitsEl.textContent = `${formatNum(metrics.total_order_units || 0)} Unit Fisik Order`;

  const oosEl = document.getElementById('pb-kpi-oos');
  if (oosEl) oosEl.textContent = `${formatNum(metrics.total_oos || 0)} SKU`;

  const oosSubEl = document.getElementById('pb-kpi-oos-sub');
  if (oosSubEl) {
    const lostDaily = Number(metrics.total_lost_sales_daily) || 0;
    oosSubEl.textContent = lostDaily > 0
      ? `Potensi Lost Sales: ~${formatCompactRp(lostDaily)}/hari`
      : 'Stok di rak/gudang 0 Pcs';
  }

  const aKritisEl = document.getElementById('pb-kpi-a-kritis');
  if (aKritisEl) {
    const mCount = metrics.total_menipis ?? metrics.total_safety_kritis ?? metrics.total_stok_menipis ?? 0;
    aKritisEl.textContent = `${formatNum(mCount)} SKU`;
  }

  const reorderSub = document.getElementById('pb-kpi-reorder-sub');
  if (reorderSub) {
    const clsAKritis = Number(metrics.total_class_a_kritis) || 0;
    const rCount = metrics.total_reorder ?? 0;
    reorderSub.textContent = clsAKritis > 0
      ? `${formatNum(clsAKritis)} Kelas A Kritis • Total ${formatNum(rCount)} Restock`
      : `${formatNum(rCount)} SKU Perlu Restock`;
  }

  const overloadEl = document.getElementById('pb-kpi-overload');
  if (overloadEl) {
    overloadEl.textContent = `${formatNum(metrics.total_overload || 0)} SKU`;
  }

  const overloadSub = document.getElementById('pb-kpi-overload-sub');
  if (overloadSub) {
    overloadSub.textContent = `Tertahan: ${formatRp(metrics.total_overload_capital || 0)}`;
  }
}

function getSimpleStatusBadge(statusSederhana) {
  const s = String(statusSederhana || 'Aman').trim();
  if (s === 'Habis') {
    return '<span class="badge badge-down">Habis</span>';
  }
  if (s === 'Menipis') {
    return '<span class="badge badge-warning">Menipis</span>';
  }
  if (s === 'Cek LPP') {
    return '<span class="badge" style="background: #FEF3C7; color: #B45309; border: 1px solid #FDE68A; font-weight: 700;" title="Ada di Arsip Pareto bulanan tetapi tidak tercetak di LPP terbaru — cek fisik rak">⚠️ Tidak di LPP</span>';
  }
  if (s === 'Berlebih') {
    return '<span class="badge" style="background: #F3E8FF; color: #7C3AED; border: 1px solid #DDD6FE; font-weight: 700;">Berlebih</span>';
  }
  return '<span class="badge badge-up">Aman</span>';
}

/**
 * Copy a single 7-digit PLU to clipboard (preserving leading zeros for POS OMI)
 */
async function copySinglePbPlu(pluRaw, btnEl) {
  const cleanPlu = String(pluRaw || '').replace(/^'+/, '').trim();
  if (!cleanPlu) return;
  try {
    if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(cleanPlu);
    }
    if (btnEl) {
      const origHtml = btnEl.innerHTML;
      btnEl.textContent = '✓';
      btnEl.style.color = '#059669';
      setTimeout(() => {
        btnEl.innerHTML = origHtml;
        btnEl.style.color = '';
      }, 1200);
    }
    await setPbRowChecked(cleanPlu, true);
    showToast(`PLU ${cleanPlu} disalin ke clipboard POS & ditandai Sudah Di-PB!`);
  } catch (err) {
    showToast(`Gagal menyalin PLU: ${err}`, true);
  }
}

/**
 * Copy all 7-digit PLUs with Order > 0 across ALL filtered items (not just active page)
 */
async function copyAllPbOrderPlus() {
  const items = Array.isArray(pbFilteredItems) ? pbFilteredItems : [];
  const plusToCopy = [];
  items.forEach(it => {
    const pluKey = it._pluKey || String(it.plu || '').replace(/^'+/, '').trim();
    if (!pluKey) return;
    const qty = getEffectivePbOrder(it);
    if (qty > 0) {
      plusToCopy.push(pluKey);
    }
  });

  if (plusToCopy.length === 0) {
    showToast('Tidak ada item dengan Order > 0 untuk disalin.', true);
    return;
  }

  try {
    const payload = plusToCopy.join('\n');
    if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(payload);
    }
    showToast(`Berhasil menyalin ${plusToCopy.length} kode PLU Order ke clipboard!`);
  } catch (err) {
    showToast('Gagal menyalin daftar PLU: ' + err, true);
  }
}

function changePbPage(delta) {
  const totalPages = Math.max(1, Math.ceil(pbFilteredItems.length / PB_PAGE_SIZE));
  pbCurrentPage = Math.min(totalPages, Math.max(1, pbCurrentPage + Number(delta || 0)));
  renderPbTablePage();
}

/**
 * Renders max 50 rows per page via single batch innerHTML assignment (fast 60fps, zero DOM thrash)
 */
function renderPbTablePage() {
  const tbody = document.getElementById('pb-table-body');
  if (!tbody) return;

  const total = pbFilteredItems.length;
  const totalPages = Math.max(1, Math.ceil(total / PB_PAGE_SIZE));
  if (pbCurrentPage > totalPages) pbCurrentPage = totalPages;
  if (pbCurrentPage < 1) pbCurrentPage = 1;

  const prevBtn = document.getElementById('pb-btn-prev');
  const nextBtn = document.getElementById('pb-btn-next');
  const pageInfo = document.getElementById('pb-page-info');
  if (prevBtn) prevBtn.disabled = (pbCurrentPage <= 1);
  if (nextBtn) nextBtn.disabled = (pbCurrentPage >= totalPages);
  if (pageInfo) pageInfo.textContent = `Halaman ${pbCurrentPage} / ${totalPages}`;

  if (total === 0) {
    tbody.innerHTML = '<tr><td colspan="9" class="center" style="padding: 36px; color: #94A3B8;">Tidak ada barang yang memenuhi kriteria filter ini.</td></tr>';
    const fInfo = document.getElementById('pb-footer-info');
    if (fInfo) fInfo.textContent = 'Menampilkan 0 barang';
    recalculatePbFooterBudget();
    return;
  }

  const start = (pbCurrentPage - 1) * PB_PAGE_SIZE;
  const pageItems = pbFilteredItems.slice(start, start + PB_PAGE_SIZE);

  let html = '';
  for (let i = 0; i < pageItems.length; i++) {
    const item = pageItems[i];
    const rowNo = start + i + 1;
    const pluKey = item._pluKey;
    const safePluAttr = escapePbAttr(pluKey);
    const safePluJs = escapePbJs(pluKey);

    const badgeClass = item._cls === 'A' ? 'badge-a' : (item._cls === 'B' ? 'badge-b' : 'badge-c');
    const statusBadgeHtml = getSimpleStatusBadge(item._statusSimple);

    const hasOverride = Object.prototype.hasOwnProperty.call(pbOrderOverrides, pluKey);
    const isChecked = isPbItemChecked(item);
    const effectiveOrder = getEffectivePbOrder(item);
    const unitCost = getEffectivePbUnitCost(item);
    const effectiveCost = effectiveOrder * unitCost;
    const hppTag = (item.hpp_source === 'PARETO_SELL_EST') ? ' <span style="color:#94A3B8;">(~est)</span>' : '';

    const rowBgStyle = hasOverride ? ' style="background-color: #EFF6FF;"' : '';
    const rowClsAttr = isChecked ? ' class="pb-row-checked"' : '';
    const stockNum = Number(item.qty_stock) || 0;
    const stockColor = (stockNum <= 0 || item._statusSimple === 'Cek LPP')
      ? '#DC2626'
      : (item._statusSimple === 'Berlebih' ? '#7C3AED' : '#334155');
    const stockDisplay = item._sourceOrigin === 'PARETO_ONLY' ? '-' : formatNum(stockNum);

    const modisCellHtml = buildPbModisCellHtml(item);

    const originTagHtml = item._sourceOrigin === 'LPP_ONLY'
      ? '<span class="badge" style="background: #F0F9FF; color: #0369A1; border: 1px solid #BAE6FD; font-size: 9px; padding: 1px 5px;" title="Barang baru (hanya ada di LPP)">Baru</span>'
      : '';
    const effDsv = Number(item.effective_dsv) || 0;
    const dsvTxt = effDsv > 0 ? effDsv.toFixed(1).replace('.', ',') : '0';
    let fastQtyTagHtml = '';
    if (effDsv >= 3.0) {
      fastQtyTagHtml = `<span class="badge" style="background: #EEF2FF; color: #4338CA; border: 1px solid #C7D2FE; font-size: 9px; padding: 1px 5px; white-space: nowrap;" title="Sangat cepat laku (${dsvTxt} pcs/hari)">🔥 Super Cepat</span>`;
    } else if (effDsv >= 1.0) {
      fastQtyTagHtml = `<span class="badge" style="background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; font-size: 9px; padding: 1px 5px; white-space: nowrap;" title="Cepat laku (${dsvTxt} pcs/hari)">⚡ Cepat Laku</span>`;
    }
    const physCheckTagHtml = (Boolean(item.needs_physical_check) || stockNum < 0)
      ? '<span class="badge" style="background: #FEF3C7; color: #B45309; border: 1px solid #FDE68A; font-size: 9px; padding: 1px 5px; white-space: nowrap;" title="Stok di komputer minus — cek fisik di rak &amp; cek apakah BPB sudah diinput (order dihitung dari stok 0)">⚠️ Cek Fisik/BPB</span>'
      : '';
    const bklTagHtml = item.is_bkl
      ? `<span class="badge" style="background: #FFF7ED; color: #C2410C; border: 1px solid #FED7AA; font-size: 9px; padding: 1px 5px;" title="Barang BKL Supplier Langsung (non-DC Indogrosir)">🚚 BKL${item.bkl_brand ? ' · ' + escapePbHtml(item.bkl_brand) : ''}</span>`
      : '';
    const ssNum = Number(item.safety_stock) || 0;
    const minNum = Number(item.min_stock) || 0;
    const maxNum = Number(item.max_stock) || 0;
    const dohNum = Number(item.doh_days);
    const dohTxt = (isFinite(dohNum) && dohNum < 900) ? `${dohNum.toFixed(1)} hr` : '>90 hr';
    const stockTooltip = `Batas Aman: ${formatNum(ssNum)} | Min: ${formatNum(minNum)} | Target: ${formatNum(maxNum)} | Cukup ±${dohTxt}`;
    const packHintHtml = formatPbPackHint(effectiveOrder, item.pack_size, item.pack_unit);

    // Kecepatan Jual column (bahasa sehari-hari: Laku ~X/hr + Omset/bln)
    const pAvgSales = Number(item.pareto_avg_sales) || 0;
    const pAvgQty = Number(item.pareto_avg_qty) || 0;
    const lppSold = Number(item.lpp_qty_sold ?? item.qty_sold) || 0;
    let perfHtml = '';
    if (effDsv > 0) {
      const subPerf = (pAvgSales > 0)
        ? `${formatCompactRp(pAvgSales)}/bln • LPP: <strong>${formatNum(lppSold)}</strong>`
        : `Terjual LPP: <strong>${formatNum(lppSold)} pcs</strong>`;
      perfHtml = `
        <div style="font-weight: 700; color: #0F172A; font-size: 12px;">Laku ~${dsvTxt}/hr</div>
        <div style="font-size: 10px; color: #64748B;">${subPerf}</div>
      `;
    } else if (pAvgSales > 0 || pAvgQty > 0) {
      perfHtml = `
        <div style="font-weight: 700; color: #0F172A; font-size: 12px;">${formatCompactRp(pAvgSales)}/bln</div>
        <div style="font-size: 10px; color: #64748B;">Avg ${formatNum(Math.round(pAvgQty))} • LPP: <strong>${formatNum(lppSold)}</strong></div>
      `;
    } else {
      perfHtml = `
        <div style="font-weight: 600; color: #334155; font-size: 12px;">${formatNum(lppSold)} pcs</div>
        <div style="font-size: 10px; color: #94A3B8;">LPP bulan ini</div>
      `;
    }

    const lostDaily = Number(item.est_lost_sales_daily) || 0;
    const subCostNote = (item._statusSimple === 'Habis' && lostDaily > 0)
      ? `Modal: ${formatRp(effectiveCost)}${hppTag} • <span style="color: #DC2626;">Potensi rugi ~${formatCompactRp(lostDaily)}/hr</span>`
      : `Modal: ${formatRp(effectiveCost)}${hppTag}`;

    html += `
      <tr id="pb-row-${safePluAttr}"${rowClsAttr}${rowBgStyle}>
        <td style="white-space: nowrap;"><label style="display:inline-flex;align-items:center;gap:5px;cursor:pointer;"><input type="checkbox" class="pb-check-cb" data-plu="${safePluAttr}" ${isChecked ? 'checked' : ''} onchange="onPbRowCheckToggle('${safePluJs}', this.checked)" title="Tandai sudah diinput ke POS OMI"><span>${rowNo}</span></label></td>
        <td style="font-family: monospace; font-weight: 600; white-space: nowrap;">
          <div style="display: flex; align-items: center; gap: 4px;">
            <span>${escapePbHtml(pluKey)}</span>
            <button class="btn btn-secondary btn-sm" style="padding: 2px 6px; font-size: 10px;" onclick="copySinglePbPlu('${safePluJs}', this)" title="Copy PLU ${escapePbHtml(pluKey)}">📋 Copy</button>
          </div>
        </td>
        <td>
          <div style="display: flex; align-items: center; gap: 5px; flex-wrap: wrap;">
            <span style="font-weight: 600; color: #0F172A;">${escapePbHtml(item.name)}</span>
            ${statusBadgeHtml}
            ${physCheckTagHtml}
            ${fastQtyTagHtml}
            ${bklTagHtml}
            ${originTagHtml}
          </div>
          <div id="pb-cost-${safePluAttr}" style="font-size: 11px; color: #64748B; margin-top: 2px;">${subCostNote}</div>
        </td>
        <td>${modisCellHtml}</td>
        <td class="center"><span class="badge ${badgeClass}">Kelas ${escapePbHtml(item._cls)}</span></td>
        <td class="num" style="color: ${stockColor}; font-weight: ${stockNum <= 0 ? '700' : '500'};" title="${escapePbHtml(stockTooltip)}">${stockDisplay}</td>
        <td class="num" title="${escapePbHtml(stockTooltip)}">${formatNum(item.pkm)}</td>
        <td class="num">${perfHtml}</td>
        <td class="num">
          <div style="display: inline-flex; align-items: center; gap: 4px; justify-content: flex-end;">
            <input
              type="number"
              min="0"
              step="1"
              class="search-input"
              id="pb-order-${safePluAttr}"
              value="${effectiveOrder}"
              style="width: 74px; text-align: right; padding: 4px 7px; font-weight: 700; color: #0F172A; ${hasOverride ? 'background: #EFF6FF; border-color: #3B82F6;' : ''}"
              onchange="onPbOrderOverrideChange('${safePluJs}', this.value)"
              oninput="onPbOrderOverrideChange('${safePluJs}', this.value)"
            >
            <button type="button" class="pb-reason-btn" onclick="openPbReasonModal('${safePluJs}')" title="Kenapa disarankan pesan segini?">?</button>
          </div>
          <div id="pb-pack-${safePluAttr}" style="font-size: 10px; color: #64748B; margin-top: 2px; min-height: 12px; white-space: nowrap;">${packHintHtml}</div>
        </td>
      </tr>
    `;
  }

  tbody.innerHTML = html;

  const fInfo = document.getElementById('pb-footer-info');
  if (fInfo) {
    const endIdx = Math.min(total, start + pageItems.length);
    fInfo.textContent = `Menampilkan ${formatNum(start + 1)}–${formatNum(endIdx)} dari ${formatNum(total)} barang`;
  }

  recalculatePbFooterBudget();
}

function renderPbTable(items) {
  if (Array.isArray(items)) {
    pbFilteredItems = items.map(it => (it && it._pluKey ? it : normalizePbItem(it)));
  }
  renderPbTablePage();
}

function onPbOrderOverrideChange(plu, rawValue) {
  const pluKey = String(plu || '').replace(/^'+/, '').trim();
  if (!pluKey) return;

  let parsed = parseInt(rawValue, 10);
  if (isNaN(parsed) || parsed < 0) {
    parsed = 0;
  }
  pbOrderOverrides[pluKey] = parsed;

  const safePluAttr = escapePbAttr(pluKey);
  const inpEl = document.getElementById(`pb-order-${safePluAttr}`);
  if (inpEl) {
    if (isNaN(parseInt(rawValue, 10)) || parseInt(rawValue, 10) < 0) {
      inpEl.value = String(parsed);
    }
    inpEl.style.backgroundColor = '#EFF6FF';
    inpEl.style.borderColor = '#3B82F6';
  }

  const matched = pbFullItemsCache.find(it => it._pluKey === pluKey);
  if (matched) {
    const unitCost = getEffectivePbUnitCost(matched);
    const hppTag = (matched.hpp_source === 'PARETO_SELL_EST') ? ' <span style="color:#94A3B8;">(~est)</span>' : '';
    const costEl = document.getElementById(`pb-cost-${safePluAttr}`);
    if (costEl) {
      const lostDaily = Number(matched.est_lost_sales_daily) || 0;
      costEl.innerHTML = (matched._statusSimple === 'Habis' && lostDaily > 0)
        ? `Modal: ${formatRp(parsed * unitCost)}${hppTag} • <span style="color: #DC2626;">Potensi rugi ~${formatCompactRp(lostDaily)}/hr</span>`
        : `Modal: ${formatRp(parsed * unitCost)}${hppTag}`;
    }
    const packEl = document.getElementById(`pb-pack-${safePluAttr}`);
    if (packEl) {
      packEl.innerHTML = formatPbPackHint(parsed, matched.pack_size, matched.pack_unit);
    }
  }

  recalculatePbFooterBudget();
}

function recalculatePbFooterBudget() {
  const items = Array.isArray(pbFilteredItems) ? pbFilteredItems : [];
  let totalUnits = 0;
  let totalBudget = 0;

  for (let i = 0; i < items.length; i++) {
    const it = items[i];
    const qty = getEffectivePbOrder(it);
    const unitCost = getEffectivePbUnitCost(it);
    totalUnits += qty;
    totalBudget += (qty * unitCost);
  }

  const fBudg = document.getElementById('pb-footer-budget');
  if (fBudg) fBudg.textContent = `Total Est. Modal: ${formatRp(totalBudget)}`;

  const kpiBudget = document.getElementById('pb-kpi-budget');
  if (kpiBudget) kpiBudget.textContent = formatRp(totalBudget);

  const kpiUnits = document.getElementById('pb-kpi-units');
  if (kpiUnits) kpiUnits.textContent = `${formatNum(totalUnits)} Pcs Disarankan Pesan`;
}

/**
 * Instant debounced client-side search (150ms debounce, 0 backend IPC)
 */
function onPbFilterChange() {
  if (pbSearchDebounceTimer) {
    clearTimeout(pbSearchDebounceTimer);
  }
  pbSearchDebounceTimer = setTimeout(() => {
    const searchEl = document.getElementById('pb-search');
    currentPbSearch = searchEl ? String(searchEl.value || '').trim() : '';
    pbCurrentPage = 1;
    applyPbFilters();
  }, 150);
}

async function exportPbExcelFile() {
  try {
    const channelName = currentPbChannel === 'PLU_74' ? 'Checklist Belanja PLU 74' : 'Formulir PB Indogrosir';
    showToast(`Menyiapkan ${channelName}...`);
    const clsArg = ['A', 'B', 'C'].includes(currentPbClassFilter) ? currentPbClassFilter : 'ALL';
    const srcArg = ['LPP_ONLY', 'PARETO_ONLY'].includes(currentPbClassFilter) ? currentPbClassFilter : 'ALL';
    const res = await window.pywebview.api.export_pb_excel(
      currentPeriodId,
      currentPbCategory,
      clsArg,
      'ALL',
      currentPbSearch,
      currentPbStockFilter,
      currentPbChannel,
      pbUseDailySession,
      pbOrderOverrides,
      currentPbModisRack,
      null,
      currentPbSortBy,
      srcArg,
      currentPbIncludeBkl
    );
    if (res && res.success) {
      showToast(`File ${channelName} berhasil diekspor!`);
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal ekspor Excel.', true);
    }
  } catch (err) {
    showToast('Error ekspor: ' + err, true);
  }
}

const exportPbToExcel = exportPbExcelFile;

document.addEventListener('DOMContentLoaded', () => {
  const settingsModal = document.getElementById('pb-settings-modal');
  if (settingsModal) {
    settingsModal.addEventListener('click', (e) => {
      if (e.target === settingsModal) closePbSettingsModal();
    });
  }
  const reasonModal = document.getElementById('pb-reason-modal');
  if (reasonModal) {
    reasonModal.addEventListener('click', (e) => {
      if (e.target === reasonModal) closePbReasonModal();
    });
  }
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (settingsModal && settingsModal.style.display === 'flex') closePbSettingsModal();
      if (reasonModal && reasonModal.style.display === 'flex') closePbReasonModal();
    }
  });
});
