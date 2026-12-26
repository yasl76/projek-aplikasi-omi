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
let currentTtnStatusFilter = 'ALL'; // 'ALL', 'AVAILABLE', 'OOS'
let currentTtnSearchQuery = '';
let currentTtnHideBkl = false;
let ttnHideBklInitialized = false;
let cachedTtnData = null;
let ttnSearchTimer = null;
let selectedTtnPlus = new Set(); // Set of checked 7-digit PLU strings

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

function getTtnScopeItems() {
  const allItems = (cachedTtnData && Array.isArray(cachedTtnData.items)) ? cachedTtnData.items : [];
  if (!currentTtnHideBkl) return allItems;
  return allItems.filter(it => !Boolean(it.is_ttn_bkl));
}

function computeTtnLiveKpi(scopeItems) {
  const list = Array.isArray(scopeItems) ? scopeItems : [];
  let totalSku = list.length;
  let inStockSku = 0;
  let oosSku = 0;
  let deficitSku = 0;
  let totalSales = 0;
  let totalStockQty = 0;

  for (let i = 0; i < list.length; i++) {
    const it = list[i];
    const stk = Number(it.qty_stock) || 0;
    const isOos = Boolean(it.is_oos) || stk <= 0 || it.status === 'OOS';
    if (isOos) oosSku++;
    else inStockSku++;
    if (stk < 0 || Boolean(it.is_deficit)) deficitSku++;
    totalSales += Number(it.sales_amount) || 0;
    totalStockQty += stk;
  }

  const oosRate = totalSku > 0 ? Math.round((oosSku / totalSku) * 10000) / 100 : 0.0;
  return {
    total_sku: totalSku,
    in_stock_sku: inStockSku,
    oos_sku: oosSku,
    deficit_sku: deficitSku,
    oos_rate_pct: oosRate,
    total_sales: totalSales,
    total_stock_qty: totalStockQty,
  };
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
    const effectiveKpi = currentTtnHideBkl ? computeTtnLiveKpi(scopeItems) : (res.kpi || computeTtnLiveKpi(scopeItems));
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
  const oosEl = document.getElementById('ttn-kpi-oos');
  const rateEl = document.getElementById('ttn-kpi-oos-rate');

  const totalSub = document.getElementById('ttn-kpi-total-sub');
  const inStockSub = document.getElementById('ttn-kpi-in-stock-sub');
  const oosSub = document.getElementById('ttn-kpi-oos-sub');
  const rateSub = document.getElementById('ttn-kpi-oos-rate-sub');

  if (totalEl) totalEl.textContent = `${formatNum(kpi.total_sku || 0)} SKU`;
  if (inStockEl) inStockEl.textContent = `${formatNum(kpi.in_stock_sku || 0)} SKU`;
  if (oosEl) oosEl.textContent = `${formatNum(kpi.oos_sku || 0)} SKU`;

  const oosRate = typeof kpi.oos_rate_pct === 'number' ? kpi.oos_rate_pct : 0.0;
  if (rateEl) rateEl.textContent = `${oosRate.toFixed(1)}%`;

  if (totalSub) totalSub.textContent = `Total Omset: ${formatRp(kpi.total_sales || 0)}`;
  if (inStockSub) inStockSub.textContent = `Total Fisik: ${formatNum(kpi.total_stock_qty || 0)} Pcs`;
  if (oosSub) {
    const defSku = kpi.deficit_sku || 0;
    oosSub.textContent = defSku > 0 ? `${defSku} SKU stok negatif (defisit)` : 'Stok fisik rak & gudang 0 pcs';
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
  const cOos = document.getElementById('ttn-pill-count-oos');

  if (cAll) cAll.textContent = formatNum(kpi.total_sku || 0);
  if (cAvail) cAvail.textContent = formatNum(kpi.in_stock_sku || 0);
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
    const isOos = Boolean(item.is_oos) || Number(item.qty_stock) <= 0 || item.status === 'OOS';
    if (currentTtnStatusFilter === 'AVAILABLE' && isOos) return false;
    if (currentTtnStatusFilter === 'OOS' && !isOos) return false;

    if (currentTtnSearchQuery) {
      const q = currentTtnSearchQuery.toLowerCase();
      const plu = String(item.plu || '').toLowerCase();
      const name = String(item.name || '').toLowerCase();
      if (!plu.includes(q) && !name.includes(q)) return false;
    }

    return true;
  });

  if (countInfo) {
    const visiblePluSet = new Set(scopeItems.map(it => String(it.plu)));
    let selCnt = 0;
    selectedTtnPlus.forEach(p => { if (visiblePluSet.has(p)) selCnt++; });
    const bklHiddenNote = currentTtnHideBkl ? ' • BKL disembunyikan' : '';
    countInfo.textContent = `Menampilkan ${formatNum(filtered.length)} dari total ${formatNum(scopeItems.length)} barang TTN (${selCnt} dipilih${bklHiddenNote})`;
  }

  const sumSales = filtered.reduce((acc, curr) => acc + (Number(curr.sales_amount) || 0), 0);
  if (footerSales) {
    footerSales.textContent = `Total Omset: ${formatRp(sumSales)}`;
  }

  if (filtered.length === 0) {
    tbody.innerHTML = '<tr><td colspan="12" class="center" style="padding: 36px; color: #94A3B8;">Tidak ada data barang TTN yang sesuai dengan kriteria filter atau pencarian.</td></tr>';
    return;
  }

  let html = '';
  filtered.forEach((item, idx) => {
    const pluStr = String(item.plu || '').trim();
    const safePluJs = escapeTtnJs(pluStr);
    const safeNameJs = escapeTtnJs(item.name || '');
    const isChecked = selectedTtnPlus.has(pluStr);
    const isOos = Boolean(item.is_oos) || Number(item.qty_stock) <= 0 || item.status === 'OOS';
    const isDeficit = Boolean(item.is_deficit) || Number(item.qty_stock) < 0;

    let statusBadgeHtml = '';
    if (isDeficit) {
      statusBadgeHtml = `<span class="badge" style="background: #FEF2F2; color: #991B1B; border: 1px solid #F87171; font-weight: 800;">DEFISIT (${formatNum(item.qty_stock)})</span>`;
    } else if (isOos) {
      statusBadgeHtml = `<span class="badge badge-down badge-oos" style="font-weight: 700;">HABIS (OOS)</span>`;
    } else {
      statusBadgeHtml = `<span class="badge badge-up badge-instock" style="font-weight: 700;">TERSEDIA</span>`;
    }

    const pClass = String(item.pareto_class || 'C').toUpperCase();
    const classBadge = (pClass === 'A') ? '<span class="badge badge-a">Kelas A</span>' : ((pClass === 'B') ? '<span class="badge badge-b">Kelas B</span>' : '<span class="badge badge-c">Kelas C</span>');
    const stockStyle = isOos ? 'color: #DC2626; font-weight: 700;' : 'color: #0F172A; font-weight: 600;';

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
    const idMap = { 'ALL': 'ttn-pill-all', 'AVAILABLE': 'ttn-pill-available', 'OOS': 'ttn-pill-oos' };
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
    const res = await window.pywebview.api.export_ttn_stock_excel(currentTtnDate, null, checkedList, currentTtnHideBkl);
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

  const isOos = Boolean(item.is_oos) || Number(item.qty_stock) <= 0;
  const pClass = String(item.pareto_class || 'C').toUpperCase();

  if (titleEl) titleEl.textContent = `${item.name}`;
  if (subEl) subEl.textContent = `PLU: ${item.plu} • Kelas ${pClass} • Sisa Stok Saat Ini: ${formatNum(item.qty_stock)} Unit`;

  const history = item.history || [];
  if (statSnapshots) statSnapshots.textContent = `${history.length} Snapshot`;
  if (statStock) statStock.textContent = `${formatNum(item.qty_stock)} Unit`;
  if (statStatus) {
    statStatus.textContent = isOos ? 'Habis (OOS)' : 'Tersedia';
    statStatus.className = isOos ? 'badge badge-down badge-oos' : 'badge badge-up badge-instock';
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
        const entryBadge = isEntryOos ? '<span class="badge badge-down badge-oos">HABIS</span>' : '<span class="badge badge-up badge-instock">TERSEDIA</span>';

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
