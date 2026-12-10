/**
 * pareto.js - Pareto Analysis Filtering (MODIS-First + 180ms Debounce),
 * Pagination, 10-Column Table Rendering, and Top 50 & Flop 50 Dual Metric Mode
 */

let paretoSearchQuery = '';
let paretoClassFilter = '';
let paretoCategoryFilter = 'ALL';
let paretoModisFilter = 'ALL';
let paretoHideNonRetail = false;
let paretoRackSummaryExpanded = false;
let currentPage = 1;
const PAGE_SIZE = 50;
let paretoSearchDebounceTimer = null;

// Top 50 & Flop 50 Dual Metric State
let paretoMode = 'ALL'; // 'ALL' | 'TOP_FLOP'
let topFlopMetric = 'sales'; // 'sales' | 'qty'
let topFlopDataCache = {}; // Cache: `${periodId}_${metric}` -> Array of items

// Quick-Edit Category Modal State
let quickEditTargetPlu = null;
let quickEditTargetName = '';

const STANDARD_CATEGORY_METADATA = {
  'GROSIR_74': { label: 'Grosir & Fresh Titan', icon: '🌾' },
  'ROKOK': { label: 'Rokok & Tembakau', icon: '🚬' },
  'MINUMAN': { label: 'Minuman Kemasan', icon: '🥤' },
  'SEMBAKO': { label: 'Makanan Pokok & Dapur', icon: '🍚' },
  'SNACK': { label: 'Makanan Ringan & Biskuit', icon: '🍪' },
  'PERSONAL_CARE': { label: 'Perawatan Tubuh & Medis', icon: '🧴' },
  'HOME_CARE': { label: 'Kebersihan Rumah Tangga', icon: '🧹' },
  'GENERAL': { label: 'Perlengkapan Lainnya / ATK', icon: '📦' }
};

function escapeParetoJsStr(val) {
  return String(val || '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '&quot;')
    .replace(/\r?\n/g, ' ');
}

function escapeParetoHtml(val) {
  return String(val || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function isParetoTtnPlu(plu) {
  const clean = String(plu || '').replace(/[^0-9A-Za-z]/g, '');
  return /^74\d{5}$/.test(clean);
}

function cleanParetoRackTitle(rawName) {
  let s = String(rawName || '').trim();
  s = s.replace(/^OMI\s*;\s*/i, '').trim();
  s = s.replace(/\s+\d+\s+RAK\s+(SINGLE|DOUBLE).*$/i, '').trim();
  s = s.replace(/\s+TANPA\s+PERISHABLE$/i, '').trim();
  if (s.length > 28) s = s.slice(0, 27) + '…';
  return s;
}

function buildParetoModisBadgeHtml(item, hasModisData) {
  const primaryPill = item.modis_primary_pill || item.modis_location || item.kode_modis || '';
  const extraCount = Number(item.modis_extra_count) || 0;
  const fullLoc = item.modis_location || primaryPill;
  const rackTitle = cleanParetoRackTitle(item.nama_modis || '');
  const isTtn = item.item_type === 'TTN' || isParetoTtnPlu(item.plu);

  if (primaryPill) {
    const extraHtml = extraCount > 0
      ? ` <span class="badge" style="background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; font-size: 9px; padding: 1px 5px;" title="Semua lokasi rak: ${escapeParetoHtml(fullLoc)}">+${extraCount} rak</span>`
      : '';
    const subLine = rackTitle
      ? `<div style="font-size: 10px; color: #64748B; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 185px;" title="${escapeParetoHtml(item.nama_modis || fullLoc)}">${escapeParetoHtml(rackTitle)}</div>`
      : '';
    return `
      <div style="display: inline-flex; align-items: center; gap: 4px; flex-wrap: wrap;">
        <span class="badge badge-stable" style="font-size: 10px; padding: 2px 6px;" title="${escapeParetoHtml(fullLoc)}">📍 ${escapeParetoHtml(primaryPill)}</span>${extraHtml}
      </div>
      ${subLine}
    `;
  }

  if (isTtn) {
    const ttnJenis = String(item.ttn_jenis || '').trim();
    const subLine = ttnJenis
      ? `<div style="font-size: 10px; color: #047857; margin-top: 2px;">${escapeParetoHtml(ttnJenis)} • Non-MODIS</div>`
      : `<div style="font-size: 10px; color: #64748B; margin-top: 2px;">Divisi 550 • Non-MODIS</div>`;
    return `
      <span class="badge" style="background: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; font-size: 10px; padding: 2px 6px; font-weight: 700;">🌾 TTN (74)</span>
      ${subLine}
    `;
  }

  const divCode = String(item.divisi_code || '').trim();
  const divName = String(item.divisi_name || '').trim();
  if (divCode) {
    const shortDivName = divName.length > 22 ? divName.slice(0, 21) + '…' : divName;
    return `
      <span class="badge" style="background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; font-size: 10px; padding: 2px 6px;" title="Non-MODIS • Divisi LPP ${escapeParetoHtml(divCode)} ${escapeParetoHtml(divName)}">📦 Non-MODIS</span>
      <div style="font-size: 10px; color: #64748B; margin-top: 2px;" title="${escapeParetoHtml(divName)}">Div. ${escapeParetoHtml(divCode)}${shortDivName ? ' • ' + escapeParetoHtml(shortDivName) : ''}</div>
    `;
  }

  if (hasModisData) {
    return `
      <span class="badge" style="background: #FFFBEB; color: #92400E; border: 1px solid #FDE68A; font-size: 10px; padding: 2px 6px;" title="Belum terdaftar di Master Planogram MODIS">📦 Non-MODIS</span>
      <div style="font-size: 10px; color: #94A3B8; margin-top: 2px;">Floor / Non-Planogram</div>
    `;
  }
  return '<span style="font-size: 11px; color: #94A3B8;">-</span>';
}

function populateParetoModisSelect(racks) {
  const sel = document.getElementById('pareto-modis-select');
  if (!sel) return;
  const prevVal = paretoModisFilter || sel.value || 'ALL';
  const allItems = (currentPeriodData && Array.isArray(currentPeriodData.items)) ? currentPeriodData.items : [];
  const ttnCount = allItems.filter(it => it.item_type === 'TTN' || isParetoTtnPlu(it.plu)).length;
  const nonModisRegCount = allItems.filter(it => !it.has_modis && it.item_type !== 'TTN' && !isParetoTtnPlu(it.plu)).length;
  const nonModisAllCount = allItems.filter(it => !it.has_modis).length;

  sel.innerHTML = '';
  sel.appendChild(new Option(`📍 Semua Rak & Jalur (${formatNum(allItems.length)} SKU)`, 'ALL'));
  sel.appendChild(new Option(`🌾 Produk TTN / Grosir 74 (${formatNum(ttnCount)} SKU)`, 'TTN_74'));
  sel.appendChild(new Option(`📦 Non-MODIS / Floor Display (${formatNum(nonModisRegCount)} SKU)`, 'NON_MODIS_REG'));
  sel.appendChild(new Option(`⚠️ Semua Belum di MODIS (${formatNum(nonModisAllCount)} SKU)`, 'NON_MODIS'));

  if (Array.isArray(racks) && racks.length > 0) {
    racks.forEach(r => {
      const code = String(r.kode_modis || '').trim();
      if (!code) return;
      const shortName = r.rack_short || code;
      const cleanTitle = cleanParetoRackTitle(r.nama_modis || '');
      const label = cleanTitle ? `📍 ${shortName} — ${cleanTitle} (${r.sku_count || 0} SKU)` : `📍 ${shortName} (${code})`;
      sel.appendChild(new Option(label, code.toUpperCase()));
    });
  }

  const validValues = Array.from(sel.options).map(o => o.value);
  if (validValues.includes(prevVal)) {
    sel.value = prevVal;
  } else {
    sel.value = 'ALL';
    paretoModisFilter = 'ALL';
  }
}

function toggleParetoRackSummary() {
  paretoRackSummaryExpanded = !paretoRackSummaryExpanded;
  if (currentPeriodData) {
    renderParetoRackSummary(currentPeriodData.rack_summary || [], Boolean(currentPeriodData.has_modis));
  }
}

function selectParetoModisFromCard(kodeModis) {
  const target = String(kodeModis || 'ALL').toUpperCase().trim();
  paretoModisFilter = (paretoModisFilter === target) ? 'ALL' : target;
  const sel = document.getElementById('pareto-modis-select');
  if (sel) {
    if (Array.from(sel.options).some(o => o.value === paretoModisFilter)) {
      sel.value = paretoModisFilter;
    } else {
      sel.value = 'ALL';
    }
  }
  currentPage = 1;
  applyParetoFilters();
}

function renderParetoRackSummary(rackSummary, hasModis) {
  const container = document.getElementById('pareto-rack-summary-container');
  if (!container) return;

  if (!hasModis) {
    container.style.display = 'block';
    container.innerHTML = `
      <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; background: #F8FAFC; border: 1px dashed #CBD5E1; border-radius: 8px; padding: 8px 12px;">
        <div style="font-size: 11px; color: #475569;">
          📍 <strong>Master MODIS belum diunggah.</strong> Unggah file <code>Model Display Barang.xlsx</code> 1× agar lokasi rak &amp; ringkasan produktivitas per rak muncul otomatis di Analisis Pareto.
        </div>
        <button class="btn btn-secondary btn-sm" onclick="openPeriodsModal()">Unggah Master MODIS</button>
      </div>
    `;
    return;
  }

  const list = Array.isArray(rackSummary) ? rackSummary : [];
  if (list.length === 0) {
    container.style.display = 'none';
    container.innerHTML = '';
    return;
  }

  container.style.display = 'block';
  const mappedRacks = list.filter(r => r.kode_modis !== 'NON_MODIS');
  const mappedSku = mappedRacks.reduce((acc, r) => acc + (Number(r.sku_count) || 0), 0);
  const nonModisEntry = list.find(r => r.kode_modis === 'NON_MODIS');
  const nonModisSku = nonModisEntry ? (Number(nonModisEntry.sku_count) || 0) : 0;

  let cardsHtml = '';
  if (paretoRackSummaryExpanded) {
    cardsHtml = '<div style="display: grid; grid-template-columns: repeat(auto-fill, minmax(195px, 1fr)); gap: 8px; margin-top: 10px; max-height: 230px; overflow-y: auto; padding-right: 4px;">';
    list.forEach(rk => {
      const kodeUp = String(rk.kode_modis || '').toUpperCase();
      const isSelected = (paretoModisFilter === kodeUp);
      const isNonModis = (kodeUp === 'NON_MODIS');
      const borderStyle = isSelected ? '2px solid #2563EB; background: #EFF6FF;' : (isNonModis ? '1px dashed #F59E0B; background: #FFFBEB;' : '1px solid #E2E8F0; background: #F8FAFC;');
      const safeKodeJs = escapeParetoJsStr(kodeUp);
      const oosBadge = (Number(rk.oos_sku) || 0) > 0
        ? `<span style="font-size: 9px; font-weight: 700; color: #DC2626; background: #FEE2E2; padding: 1px 4px; border-radius: 4px;">${rk.oos_sku} OOS</span>`
        : '';

      cardsHtml += `
        <div onclick="selectParetoModisFromCard('${safeKodeJs}')" style="${borderStyle} border-radius: 8px; padding: 8px 10px; cursor: pointer; transition: all 0.15s;" title="${escapeParetoHtml(rk.nama_modis || kodeUp)} — Klik untuk filter tabel">
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 4px;">
            <span style="font-size: 11px; font-weight: 700; color: #0F172A; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${isNonModis ? '⚠️ ' : '📍 '}${escapeParetoHtml(rk.rack_short || kodeUp)}</span>
            <span style="font-size: 10px; font-weight: 700; color: #2563EB;">${rk.sales_pct || 0}%</span>
          </div>
          <div style="font-size: 12px; font-weight: 800; color: #0F172A; margin-top: 3px;">${formatRp(rk.total_sales || 0)}</div>
          <div style="display: flex; align-items: center; justify-content: space-between; gap: 4px; margin-top: 4px; font-size: 10px; color: #64748B;">
            <span><strong style="color: #059669;">A:${rk.class_a_sku || 0}</strong> • <strong style="color: #D97706;">B:${rk.class_b_sku || 0}</strong> • C:${rk.class_c_sku || 0}</span>
            ${oosBadge}
          </div>
        </div>
      `;
    });
    cardsHtml += '</div>';
  }

  container.innerHTML = `
    <div style="display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap;">
      <div style="display: flex; align-items: center; gap: 8px; flex-wrap: wrap;">
        <button class="btn btn-secondary btn-sm" id="btn-toggle-pareto-rack-summary" onclick="toggleParetoRackSummary()">
          📊 Produktivitas per Rak MODIS (${mappedRacks.length} Rak) ${paretoRackSummaryExpanded ? '▲' : '▼'}
        </button>
        <span style="font-size: 11px; color: #64748B;">
          Terpetakan: <strong>${formatNum(mappedSku)} SKU</strong> • Belum di MODIS: <strong>${formatNum(nonModisSku)} SKU</strong>
        </span>
      </div>
      ${paretoModisFilter !== 'ALL' ? `<button class="btn btn-secondary btn-sm" onclick="selectParetoModisFromCard('ALL')" style="color: #2563EB;">✕ Reset Filter Rak (${escapeParetoHtml(paretoModisFilter)})</button>` : ''}
    </div>
    ${cardsHtml}
  `;
}

async function copySingleParetoPlu(pluRaw, btnEl) {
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
    showToast(`PLU ${cleanPlu} disalin ke clipboard POS!`);
  } catch (err) {
    showToast(`Gagal menyalin PLU: ${err}`, true);
  }
}

/**
 * Switch Pareto view mode: 'ALL' (standard Pareto table) or 'TOP_FLOP' (Top 50 & Flop 50 dual metric)
 */
async function setParetoMode(mode, btn) {
  paretoMode = mode || 'ALL';

  const modePills = document.getElementById('pareto-mode-pills');
  if (modePills) {
    modePills.querySelectorAll('.btn-pill').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const targetBtn = (paretoMode === 'TOP_FLOP')
      ? document.getElementById('btn-mode-topflop')
      : document.getElementById('btn-mode-all');
    if (targetBtn) targetBtn.classList.add('active');
  }

  const metricContainer = document.getElementById('pareto-metric-container');
  if (metricContainer) {
    metricContainer.style.display = (paretoMode === 'TOP_FLOP') ? 'inline-flex' : 'none';
  }

  // When switching to TOP_FLOP mode, reset residual filters so all 100 items show immediately
  if (paretoMode === 'TOP_FLOP') {
    paretoClassFilter = '';
    paretoCategoryFilter = 'ALL';
    paretoModisFilter = 'ALL';
    const modisSelect = document.getElementById('pareto-modis-select');
    if (modisSelect) {
      modisSelect.value = 'ALL';
    }
    const classPills = document.getElementById('pareto-class-pills');
    if (classPills) {
      const btns = classPills.querySelectorAll('button');
      btns.forEach((b, i) => b.classList.toggle('active', i === 0));
    }
  }

  updateParetoModeDescription();
  currentPage = 1;
  await applyParetoFilters();
}

const setParetoViewMode = setParetoMode;

/**
 * Switch Top/Flop sorting metric: 'sales' (Omzet Rp) or 'qty' (Kuantitas Pcs)
 */
async function setTopFlopMetric(metric, btn) {
  topFlopMetric = (metric === 'qty') ? 'qty' : 'sales';

  const metricPills = document.getElementById('pareto-metric-pills');
  if (metricPills) {
    metricPills.querySelectorAll('.btn-pill').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const targetBtn = (topFlopMetric === 'qty')
      ? document.getElementById('btn-metric-qty')
      : document.getElementById('btn-metric-sales');
    if (targetBtn) targetBtn.classList.add('active');
  }

  updateParetoModeDescription();
  currentPage = 1;
  await applyParetoFilters();
}

function updateParetoModeDescription() {
  const descEl = document.getElementById('pareto-mode-desc-text');
  if (!descEl) return;
  if (paretoMode === 'TOP_FLOP') {
    const mLabel = (topFlopMetric === 'qty') ? 'Kuantitas Terjual (Pcs)' : 'Omzet Penjualan (Rp)';
    descEl.textContent = `Mode 100 Produk: 50 Tertinggi & 50 Terendah berdasarkan ${mLabel}`;
  } else {
    descEl.textContent = 'Menampilkan seluruh data klasifikasi Pareto ABC';
  }
}

async function fetchTopFlopItems(periodId, metric) {
  if (!periodId) return [];
  const cacheKey = `${periodId}_${metric}`;
  if (topFlopDataCache[cacheKey]) {
    return topFlopDataCache[cacheKey];
  }

  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.get_top_flop_pareto_data) {
      return [];
    }
    const res = await window.pywebview.api.get_top_flop_pareto_data(periodId, metric);
    if (res && res.success && Array.isArray(res.items)) {
      topFlopDataCache[cacheKey] = res.items;
      return res.items;
    } else {
      showToast(res ? res.error : 'Gagal memuat data Top/Flop.', true);
      return [];
    }
  } catch (err) {
    console.error('Error fetching Top/Flop data:', err);
    showToast('Error memuat Top/Flop: ' + err, true);
    return [];
  }
}

function clearTopFlopCache() {
  topFlopDataCache = {};
}

function populatePrefixDropdown(prefixes) {
  // Stub kept for backward compatibility
}

async function onParetoCategoryChange() {
  paretoCategoryFilter = 'ALL';
  currentPage = 1;
  await applyParetoFilters();
}

async function onParetoModisChange() {
  const sel = document.getElementById('pareto-modis-select');
  paretoModisFilter = sel ? String(sel.value || 'ALL').toUpperCase().trim() : 'ALL';
  currentPage = 1;
  await applyParetoFilters();
}

async function onParetoHideNonRetailChange() {
  const chk = document.getElementById('pareto-hide-nonretail');
  paretoHideNonRetail = chk ? Boolean(chk.checked) : false;
  currentPage = 1;
  await applyParetoFilters();
}

function setParetoCategoryFilter(catCode) {
  paretoCategoryFilter = catCode || 'ALL';
  currentPage = 1;
  applyParetoFilters();
}

function setClassFilter(cls, btn) {
  paretoClassFilter = cls || '';
  if (btn && btn.parentElement) {
    btn.parentElement.querySelectorAll('button').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  currentPage = 1;
  applyParetoFilters();
}

const setParetoClassFilter = setClassFilter;

/**
 * Search input handler with 180ms debounce
 */
function onParetoFilterChange() {
  if (paretoSearchDebounceTimer) {
    clearTimeout(paretoSearchDebounceTimer);
  }
  paretoSearchDebounceTimer = setTimeout(() => {
    const searchInput = document.getElementById('pareto-search');
    paretoSearchQuery = searchInput ? String(searchInput.value || '').toLowerCase().trim() : '';
    currentPage = 1;
    applyParetoFilters();
  }, 180);
}

/**
 * Filter items and render 10-column Pareto table
 */
async function applyParetoFilters() {
  if (!currentPeriodData || !currentPeriodData.items) return;

  populateParetoModisSelect(currentPeriodData.modis_racks || []);
  renderParetoRackSummary(currentPeriodData.rack_summary || [], Boolean(currentPeriodData.has_modis));

  const searchInput = document.getElementById('pareto-search');
  if (searchInput) {
    paretoSearchQuery = String(searchInput.value || '').toLowerCase().trim();
  }

  let baseItems = [];

  if (paretoMode === 'TOP_FLOP') {
    const rawTopFlop = await fetchTopFlopItems(currentPeriodId, topFlopMetric);
    const itemLookup = new Map();
    (currentPeriodData.items || []).forEach(it => {
      itemLookup.set(String(it.plu), it);
    });

    baseItems = rawTopFlop.map(it => {
      const match = itemLookup.get(String(it.plu));
      const catCode = match ? (match.category_code || it.category_code || 'GENERAL') : (it.category_code || 'GENERAL');
      const stdMeta = STANDARD_CATEGORY_METADATA[catCode] || STANDARD_CATEGORY_METADATA.GENERAL;
      return {
        ...(match || {}),
        ...it,
        category_code: catCode,
        category_icon: match ? (match.category_icon || stdMeta.icon) : (it.category_icon || stdMeta.icon),
        category_label: match ? (match.category_label || stdMeta.label) : (it.category_label || stdMeta.label)
      };
    });
  } else {
    baseItems = currentPeriodData.items;
  }

  currentFilteredItems = baseItems.filter(item => {
    if (paretoHideNonRetail && (item.item_type === 'YCG' || item.item_type === 'NON_RITEL')) {
      return false;
    }

    if (paretoCategoryFilter && paretoCategoryFilter !== 'ALL') {
      const cCode = String(item.category_code || '').toUpperCase();
      if (paretoCategoryFilter === 'GROSIR_74') {
        if (!isParetoTtnPlu(item.plu) && cCode !== 'GROSIR_74') return false;
      } else {
        if (cCode !== paretoCategoryFilter) return false;
      }
    }

    if (paretoModisFilter && paretoModisFilter !== 'ALL') {
      if (paretoModisFilter === 'TTN_74') {
        if (item.item_type !== 'TTN' && !isParetoTtnPlu(item.plu)) return false;
      } else if (paretoModisFilter === 'NON_MODIS_REG') {
        const hasM = Boolean(item.has_modis || (Array.isArray(item.modis_racks) && item.modis_racks.length > 0));
        if (hasM || item.item_type === 'TTN' || isParetoTtnPlu(item.plu)) return false;
      } else if (paretoModisFilter === 'NON_MODIS') {
        if (item.has_modis || (Array.isArray(item.modis_racks) && item.modis_racks.length > 0)) return false;
      } else {
        const racks = Array.isArray(item.modis_racks) ? item.modis_racks.map(r => String(r).toUpperCase()) : [];
        if (!racks.includes(paretoModisFilter)) return false;
      }
    }

    if (paretoClassFilter && item.pareto_class !== paretoClassFilter) return false;

    if (paretoSearchQuery) {
      const tokens = paretoSearchQuery.split(/\s+/).filter(Boolean);
      const hay = `${item.name || ''} ${item.plu || ''} ${item.plu_norm || ''} ${item.modis_location || ''} ${item.kode_modis || ''} ${item.nama_modis || ''} ${item.divisi_code || ''} ${item.divisi_name || ''} ${item.ttn_jenis || ''} ${item.category_label || ''}`.toLowerCase();
      if (!tokens.every(tok => hay.includes(tok))) return false;
    }

    return true;
  });

  currentPage = 1;
  renderParetoTablePage();
}

/**
 * Creates section divider banner row spanning 10 table columns
 */
function createDividerBannerRow(group, metric) {
  const tr = document.createElement('tr');
  const isTop = (group === 'TOP_50');
  tr.className = `table-divider-row ${isTop ? 'divider-top-50' : 'divider-flop-50'}`;

  const isSales = (metric === 'sales');
  const metricLabel = isSales ? 'OMZET RUPIAH' : 'KUANTITAS PCS';

  if (isTop) {
    tr.innerHTML = `
      <td colspan="10">
        <div class="divider-banner-content">
          <div class="divider-banner-title">
            <span class="divider-banner-icon">🏆</span>
            <div>
              <span class="divider-title-top">TOP 50 - BARANG DENGAN PENJUALAN TERTINGGI (${metricLabel})</span>
              <span class="divider-subtitle divider-subtitle-top">Peringkat 1 s/d 50 penyumbang ${isSales ? 'omzet rupiah' : 'volume unit'} tertinggi</span>
            </div>
          </div>
          <span class="divider-pill-top">🏆 TOP 50 PRODUK</span>
        </div>
      </td>
    `;
  } else {
    tr.innerHTML = `
      <td colspan="10">
        <div class="divider-banner-content">
          <div class="divider-banner-title">
            <span class="divider-banner-icon">⚠️</span>
            <div>
              <span class="divider-title-flop">FLOP 50 - BARANG DENGAN PENJUALAN TERENDAH (${metricLabel})</span>
              <span class="divider-subtitle divider-subtitle-flop">Peringkat 50 barang dengan ${isSales ? 'omzet rupiah' : 'volume unit'} paling minim (slow-moving)</span>
            </div>
          </div>
          <span class="divider-pill-flop">⚠️ FLOP 50 PRODUK</span>
        </div>
      </td>
    `;
  }
  return tr;
}

/**
 * Render 10-column Pareto table rows into #pareto-table-body
 */
function renderParetoTablePage() {
  const tbody = document.getElementById('pareto-table-body');
  if (!tbody) return;
  tbody.innerHTML = '';

  const isTopFlop = (paretoMode === 'TOP_FLOP');
  const pageSize = isTopFlop ? 100 : PAGE_SIZE;

  const total = currentFilteredItems.length;
  const totalPages = Math.ceil(total / pageSize) || 1;
  if (currentPage > totalPages) currentPage = totalPages;
  if (currentPage < 1) currentPage = 1;

  const start = (currentPage - 1) * pageSize;
  const pageItems = currentFilteredItems.slice(start, start + pageSize);

  if (pageItems.length === 0) {
    const emptyMsg = isTopFlop
      ? 'Tidak ada data barang Top/Flop yang sesuai filter pencarian.'
      : 'Tidak ada data barang yang sesuai filter pencarian atau departemen.';
    tbody.innerHTML = `<tr><td colspan="10" class="center" style="padding: 24px; color: #94A3B8;">${emptyMsg}</td></tr>`;
  } else {
    let renderedTopBanner = false;
    let renderedFlopBanner = false;

    pageItems.forEach((item, idx) => {
      if (isTopFlop) {
        if (item.performance_group === 'TOP_50' && !renderedTopBanner) {
          tbody.appendChild(createDividerBannerRow('TOP_50', topFlopMetric));
          renderedTopBanner = true;
        } else if (item.performance_group === 'FLOP_50' && !renderedFlopBanner) {
          tbody.appendChild(createDividerBannerRow('FLOP_50', topFlopMetric));
          renderedFlopBanner = true;
        }
      }

      const tr = document.createElement('tr');
      const badgeClass = item.pareto_class === 'A' ? 'badge-a' : (item.pareto_class === 'B' ? 'badge-b' : 'badge-c');
      const catCode = item.category_code || 'GENERAL';
      const stdMeta = STANDARD_CATEGORY_METADATA[catCode] || STANDARD_CATEGORY_METADATA.GENERAL;
      const catIcon = item.category_icon || stdMeta.icon;
      const catLabel = item.category_label || stdMeta.label;

      let rankDisplayHtml = `${start + idx + 1}`;
      if (isTopFlop && item.performance_group) {
        if (item.performance_group === 'TOP_50') {
          rankDisplayHtml = `<span class="badge-top-rank">${item.perf_badge || `Top #${item.perf_rank || (idx + 1)}`}</span>`;
        } else {
          rankDisplayHtml = `<span class="badge-flop-rank">${item.perf_badge || `Flop #${item.perf_rank || (idx + 1)}`}</span>`;
        }
      }

      const qtySoldStyle = (isTopFlop && topFlopMetric === 'qty') ? 'font-weight: 700; color: #0F172A; background: #F8FAFC;' : '';
      const salesStyle = (isTopFlop && topFlopMetric === 'sales') ? 'font-weight: 700; color: #0F172A; background: #F8FAFC;' : 'font-weight: 700; color: #0F172A;';

      const safePluJs = escapeParetoJsStr(item.plu);
      const hasModisData = Boolean(currentPeriodData && currentPeriodData.has_modis);
      const locationCellHtml = buildParetoModisBadgeHtml(item, hasModisData);

      let lppBadgeHtml = '';
      if (item.lpp_status === 'DEFICIT') {
        lppBadgeHtml = `<span class="badge badge-down" style="font-size: 9px; padding: 1px 5px;" title="Stok aktual LPP minus (${formatNum(item.lpp_qty_akhir)})">Defisit (${formatNum(item.lpp_qty_akhir)})</span>`;
      } else if (item.lpp_status === 'OOS') {
        lppBadgeHtml = `<span class="badge badge-down" style="font-size: 9px; padding: 1px 5px;" title="Stok aktual LPP habis (0)">OOS</span>`;
      }

      let typeTagHtml = '';
      if (item.item_type === 'YCG') {
        typeTagHtml = `<span class="badge" style="background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; font-size: 9px; padding: 1px 5px;">YCG</span>`;
      } else if (item.item_type === 'NON_RITEL') {
        typeTagHtml = `<span class="badge" style="background: #F1F5F9; color: #475569; border: 1px solid #CBD5E1; font-size: 9px; padding: 1px 5px;">Non-Ritel</span>`;
      }

      const subRowBadges = [lppBadgeHtml, typeTagHtml].filter(Boolean).join(' ');

      tr.innerHTML = `
        <td class="center" style="white-space: nowrap;">${rankDisplayHtml}</td>
        <td style="font-family: monospace; font-weight: 600; white-space: nowrap;">
          <div style="display: inline-flex; align-items: center; gap: 4px;">
            <span>${escapeParetoHtml(item.plu)}</span>
            <button type="button" class="btn btn-secondary btn-sm" style="padding: 1px 5px; font-size: 10px; line-height: 1.2;" title="Salin PLU ${escapeParetoHtml(item.plu)} ke clipboard POS OMI" onclick="copySingleParetoPlu('${safePluJs}', this)">📋</button>
          </div>
        </td>
        <td>
          <div style="font-weight: 500; color: #0F172A;">${escapeParetoHtml(item.name)}</div>
          ${subRowBadges ? `<div style="display: flex; align-items: center; gap: 4px; flex-wrap: wrap; margin-top: 3px;">${subRowBadges}</div>` : ''}
        </td>
        <td>${locationCellHtml}</td>
        <td class="center"><span class="badge ${badgeClass}">Kelas ${item.pareto_class}</span></td>
        <td class="num" style="${qtySoldStyle}">${formatNum(item.qty_sold)}</td>
        <td class="num">${formatRp(item.unit_price)}</td>
        <td class="num" style="${salesStyle}">${formatRp(item.sales_amount)}</td>
        <td class="num">${item.cum_pct}%</td>
        <td class="center">
          <button class="btn btn-secondary btn-sm" onclick="inspectTrendFromItem('${safePluJs}')">Tren</button>
        </td>
      `;
      tbody.appendChild(tr);
    });
  }

  const countEl = document.getElementById('pareto-count-info');
  if (countEl) {
    if (isTopFlop) {
      const topCount = pageItems.filter(i => i.performance_group === 'TOP_50').length;
      const flopCount = pageItems.filter(i => i.performance_group === 'FLOP_50').length;
      countEl.textContent = `Menampilkan ${total} barang (${topCount} Top 50 & ${flopCount} Flop 50)`;
    } else {
      const fromIdx = total === 0 ? 0 : (start + 1);
      countEl.textContent = `Menampilkan ${fromIdx}-${Math.min(start + pageSize, total)} dari ${formatNum(total)} barang`;
    }
  }

  const pageEl = document.getElementById('page-num-info');
  if (pageEl) {
    pageEl.textContent = isTopFlop ? 'Top & Flop 50' : `Hal ${currentPage} / ${totalPages}`;
  }

  const btnPrev = document.getElementById('btn-prev-page');
  if (btnPrev) btnPrev.disabled = isTopFlop ? true : (currentPage <= 1);

  const btnNext = document.getElementById('btn-next-page');
  if (btnNext) btnNext.disabled = isTopFlop ? true : (currentPage >= totalPages);
}

function changePage(delta) {
  currentPage += delta;
  renderParetoTablePage();
}

async function exportCurrentPeriodExcel() {
  if (!currentPeriodId) return;
  try {
    showToast('Menyiapkan file ekspor Excel...');
    const res = await window.pywebview.api.export_pareto_excel(
      currentPeriodId,
      paretoCategoryFilter,
      null,
      paretoModisFilter,
      paretoClassFilter || 'ALL',
      paretoHideNonRetail
    );
    if (res && res.success) {
      showToast('Ekspor Excel berhasil! File tersimpan.');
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
