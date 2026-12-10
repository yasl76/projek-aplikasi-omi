/**
 * planogram.js - Audit Rak & Planogram MODIS Controller (Pareto Studio v3.5.2)
 * Sub-Tab 3 di Order & Stok: 4 KPI klik-filter, Rapor Kesehatan per Rak MODIS,
 * 3 tombol aksi ringkas + Semua SKU, pencarian instan client-side (< 2ms), & ekspor Excel 2-sheet.
 */

let currentPlanogramScope = 'LAST_3';
let currentPlanogramHideSpecial = false;
let currentPlanogramActionTab = 'REMOVE_OR_CLEAR'; // 'REMOVE_OR_CLEAR' | 'SLOW_C' | 'ADD_TO_RACK' | 'ALL'
let currentPlanogramRack = 'ALL';
let currentPlanogramSearch = '';
let cachedPlanogramData = null;
let planogramFilteredItems = [];
let planogramCurrentPage = 1;
const PLANOGRAM_PAGE_SIZE = 50;
let planogramScorecardExpanded = true;
let planogramLoadSeq = 0;
let planogramSearchDebounceTimer = null;

function escapePlanogramJs(str) {
  return String(str || '')
    .replace(/\\/g, '\\\\')
    .replace(/'/g, "\\'")
    .replace(/"/g, '&quot;')
    .replace(/\r?\n/g, ' ');
}

function escapePlanogramHtml(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

async function copyTextToClipboard(text, successMsg = '') {
  const clean = String(text || '').replace(/^'+/, '').trim();
  if (!clean) return;
  try {
    if (navigator && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(clean);
    }
    if (typeof showToast === 'function') {
      showToast(successMsg || `PLU ${clean} disalin!`);
    }
  } catch (err) {
    if (typeof showToast === 'function') {
      showToast(`Gagal menyalin teks: ${err}`, true);
    }
  }
}

async function loadPlanogramAuditData(forceReload = false) {
  if (!forceReload && cachedPlanogramData && cachedPlanogramData.success) {
    renderPlanogramKpi(cachedPlanogramData);
    renderPlanogramRackScorecard(cachedPlanogramData);
    populatePlanogramRackSelect(cachedPlanogramData);
    applyPlanogramFilters();
    return;
  }

  const reqSeq = ++planogramLoadSeq;
  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.get_planogram_audit !== 'function') {
      return;
    }
    const scopeSel = document.getElementById('planogram-scope-select');
    const hideChk = document.getElementById('planogram-hide-special');
    if (scopeSel && scopeSel.value) currentPlanogramScope = scopeSel.value;
    if (hideChk) currentPlanogramHideSpecial = Boolean(hideChk.checked);

    const res = await window.pywebview.api.get_planogram_audit(
      currentPlanogramScope,
      currentPlanogramHideSpecial
    );
    if (reqSeq !== planogramLoadSeq) return;

    if (res && res.success) {
      cachedPlanogramData = res;
      renderPlanogramKpi(res);
      renderPlanogramRackScorecard(res);
      populatePlanogramRackSelect(res);
      planogramCurrentPage = 1;
      applyPlanogramFilters();
    } else {
      cachedPlanogramData = null;
      planogramFilteredItems = [];
      renderPlanogramTablePage();
      if (res && res.error) showToast(res.error, true);
    }
  } catch (err) {
    if (reqSeq !== planogramLoadSeq) return;
    console.error('Error memuat Audit Rak & Planogram:', err);
  }
}

function onPlanogramScopeChange() {
  const scopeSel = document.getElementById('planogram-scope-select');
  const hideChk = document.getElementById('planogram-hide-special');
  currentPlanogramScope = scopeSel && scopeSel.value ? scopeSel.value : 'LAST_3';
  currentPlanogramHideSpecial = hideChk ? Boolean(hideChk.checked) : false;
  currentPlanogramRack = 'ALL';
  cachedPlanogramData = null;
  loadPlanogramAuditData(true);
}

function renderPlanogramKpi(data) {
  const kpi = (data && data.kpi) ? data.kpi : {};
  const effEl = document.getElementById('planogram-kpi-eff');
  const effSubEl = document.getElementById('planogram-kpi-eff-sub');
  const deadEl = document.getElementById('planogram-kpi-dead');
  const deadSubEl = document.getElementById('planogram-kpi-dead-sub');
  const slowEl = document.getElementById('planogram-kpi-slow');
  const starEl = document.getElementById('planogram-kpi-star');
  const badgeEl = document.getElementById('planogram-scope-badge');
  const descEl = document.getElementById('planogram-source-desc');

  if (effEl) effEl.textContent = `${Number(kpi.efficiency_pct || 0).toFixed(1)}%`;
  if (effSubEl) effSubEl.textContent = `${formatNum(kpi.productive_count || 0)} dari ${formatNum(kpi.total_modis_sku || 0)} SKU aktif A/B`;
  if (deadEl) deadEl.textContent = `${formatNum(kpi.dead_count || 0)} SKU`;
  if (deadSubEl) {
    const capTxt = formatRp(kpi.total_dead_capital_rp || 0);
    deadSubEl.textContent = data && data.has_lpp
      ? `Modal tertahan: ${capTxt} (${formatNum(kpi.dead_with_stock_count || 0)} SKU)`
      : `Unggah LPP untuk melihat Rp modal tertahan`;
  }
  if (slowEl) slowEl.textContent = `${formatNum(kpi.slow_c_count || 0)} SKU`;
  if (starEl) starEl.textContent = `${formatNum(kpi.star_non_modis_count || 0)} SKU`;

  const periodsUsed = Array.isArray(data && data.periods_used) ? data.periods_used : [];
  if (badgeEl) {
    if (periodsUsed.length === 0) {
      badgeEl.textContent = 'Belum Ada Pareto';
    } else if (periodsUsed.length === 1) {
      badgeEl.textContent = `${periodsUsed[0].period_label} (${data.total_audit_days || 30} hr)`;
    } else {
      badgeEl.textContent = `${periodsUsed.length} Bulan Penuh (${periodsUsed[0].period_label} – ${periodsUsed[periodsUsed.length - 1].period_label})`;
    }
  }
  if (descEl) {
    const lppPart = data && data.latest_lpp_date ? `LPP ${data.latest_lpp_date}` : 'tanpa LPP';
    const warnPart = data && data.partial_only_warning ? ' • ⚠️ Baru ada periode parsial' : '';
    descEl.textContent = `MODIS ${formatNum(kpi.active_racks || 0)} rak aktif × ${periodsUsed.length} bulan Pareto × ${lppPart}${warnPart}`;
  }
}

function togglePlanogramScorecard() {
  planogramScorecardExpanded = !planogramScorecardExpanded;
  const wrap = document.getElementById('planogram-scorecard-wrap');
  const toggleEl = document.getElementById('planogram-scorecard-toggle');
  if (wrap) wrap.style.display = planogramScorecardExpanded ? 'block' : 'none';
  if (toggleEl) toggleEl.textContent = planogramScorecardExpanded ? 'Sembunyikan ▲' : 'Tampilkan ▼';
}

function renderPlanogramRackScorecard(data) {
  const tbody = document.getElementById('planogram-scorecard-body');
  const activeBadge = document.getElementById('planogram-active-rack-badge');
  if (activeBadge) {
    if (currentPlanogramRack && currentPlanogramRack !== 'ALL') {
      activeBadge.style.display = 'inline-flex';
      activeBadge.textContent = `Filter Rak: ${currentPlanogramRack}`;
    } else {
      activeBadge.style.display = 'none';
    }
  }
  if (!tbody) return;

  const racks = Array.isArray(data && data.rack_scorecards) ? data.rack_scorecards : [];
  if (racks.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="center" style="padding: 20px; color: #94A3B8;">Unggah Master MODIS (.xlsx) untuk melihat Rapor Rak MODIS.</td></tr>';
    return;
  }

  let html = '';
  racks.forEach(r => {
    const code = String(r.kode_modis || '');
    const isSelected = currentPlanogramRack === code;
    const rowBg = isSelected ? 'background: #EFF6FF;' : '';
    const gradeCls = r.rack_grade === 'KRITIS'
      ? 'badge-down'
      : (r.rack_grade === 'EVALUASI' ? 'badge-warning' : (r.rack_grade === 'SEHAT' ? 'badge-up' : 'badge-c'));
    const safeCodeJs = escapePlanogramJs(code);
    html += `
      <tr onclick="selectPlanogramRackFromScorecard('${safeCodeJs}')" style="cursor: pointer; ${rowBg}" title="Klik untuk memfilter tabel SKU ke rak ${escapePlanogramHtml(code)}">
        <td>
          <div style="font-weight: 700; color: #0F172A;">${escapePlanogramHtml(code)}${r.is_special ? ' <span style="font-size: 10px; font-weight: 500; color: #64748B;">(Khusus)</span>' : ''}</div>
          <div style="font-size: 10px; color: #64748B;">${escapePlanogramHtml(r.nama_modis || '')}</div>
        </td>
        <td class="num">${formatNum(r.total_sku || 0)}</td>
        <td class="num" style="font-weight: 700; color: ${Number(r.dead_pct || 0) >= 50 ? '#DC2626' : '#475569'};">${formatNum(r.dead_count || 0)} (${Number(r.dead_pct || 0).toFixed(0)}%)</td>
        <td class="num" style="font-weight: 700; color: ${Number(r.efficiency_pct || 0) >= 60 ? '#059669' : '#0F172A'};">${Number(r.efficiency_pct || 0).toFixed(1)}%</td>
        <td class="num">${formatRp(r.sales_per_sku || 0)}</td>
        <td class="num" style="color: ${Number(r.dead_capital_rp || 0) > 0 ? '#DC2626' : '#64748B'}; font-weight: ${Number(r.dead_capital_rp || 0) > 0 ? '700' : '400'};">${formatRp(r.dead_capital_rp || 0)}</td>
        <td class="center"><span class="badge ${gradeCls}" style="font-size: 10px;">${escapePlanogramHtml(r.rack_grade_label || r.rack_grade || '-')}</span></td>
      </tr>
    `;
  });
  tbody.innerHTML = html;
}

function populatePlanogramRackSelect(data) {
  const sel = document.getElementById('planogram-modis-select');
  if (!sel) return;
  const racks = Array.isArray(data && data.rack_scorecards) ? data.rack_scorecards : [];
  const prev = currentPlanogramRack || 'ALL';
  sel.innerHTML = '';
  sel.appendChild(new Option('📍 Semua Rak MODIS', 'ALL'));
  sel.appendChild(new Option('⭐ Non-MODIS (Bintang Belum di Rak)', 'NON_MODIS'));
  let foundPrev = (prev === 'ALL' || prev === 'NON_MODIS');
  racks.forEach(r => {
    if (!r || !r.kode_modis || Number(r.total_sku || 0) <= 0) return;
    const label = `📍 ${r.kode_modis} — ${r.nama_modis || ''} (${r.total_sku} SKU)`;
    const opt = new Option(label, r.kode_modis);
    if (r.kode_modis === prev) {
      opt.selected = true;
      foundPrev = true;
    }
    sel.appendChild(opt);
  });
  if (!foundPrev) currentPlanogramRack = 'ALL';
  sel.value = currentPlanogramRack;
}

function selectPlanogramRackFromScorecard(rackCode) {
  currentPlanogramRack = (currentPlanogramRack === rackCode) ? 'ALL' : rackCode;
  const sel = document.getElementById('planogram-modis-select');
  if (sel) sel.value = currentPlanogramRack;
  if (cachedPlanogramData) renderPlanogramRackScorecard(cachedPlanogramData);
  planogramCurrentPage = 1;
  applyPlanogramFilters();
}

function onPlanogramRackSelectChange() {
  const sel = document.getElementById('planogram-modis-select');
  currentPlanogramRack = sel && sel.value ? sel.value : 'ALL';
  if (cachedPlanogramData) renderPlanogramRackScorecard(cachedPlanogramData);
  planogramCurrentPage = 1;
  applyPlanogramFilters();
}

function setPlanogramActionTab(tabCode, btn = null) {
  currentPlanogramActionTab = tabCode || 'REMOVE_OR_CLEAR';
  const group = document.getElementById('planogram-action-pills');
  if (group) {
    group.querySelectorAll('button').forEach(b => {
      const active = (b.dataset && b.dataset.tab) ? (b.dataset.tab === currentPlanogramActionTab) : (b === btn);
      b.classList.toggle('active', active);
    });
  }
  planogramCurrentPage = 1;
  applyPlanogramFilters();
}

function onPlanogramSearchInput() {
  if (planogramSearchDebounceTimer) clearTimeout(planogramSearchDebounceTimer);
  planogramSearchDebounceTimer = setTimeout(() => {
    const inp = document.getElementById('planogram-search-input');
    currentPlanogramSearch = inp ? inp.value.trim().toLowerCase() : '';
    planogramCurrentPage = 1;
    applyPlanogramFilters();
  }, 150);
}

function applyPlanogramFilters() {
  const rawItems = (cachedPlanogramData && Array.isArray(cachedPlanogramData.items)) ? cachedPlanogramData.items : [];
  const rackFilter = String(currentPlanogramRack || 'ALL').toUpperCase();
  const qTokens = String(currentPlanogramSearch || '').trim().toLowerCase().split(/\s+/).filter(Boolean);

  // Hitung counter tab sesuai filter rak & pencarian aktif (sebelum saring tab)
  let cntDead = 0, cntSlow = 0, cntStar = 0, cntAll = 0;
  const afterRackSearch = rawItems.filter(it => {
    if (rackFilter !== 'ALL') {
      const racks = Array.isArray(it.all_racks) ? it.all_racks.map(r => String(r).toUpperCase()) : [String(it.kode_modis || '').toUpperCase()];
      if (!racks.includes(rackFilter)) return false;
    }
    if (qTokens.length > 0) {
      const hay = `${it.plu || ''} ${it.plu_norm || ''} ${it.name || ''} ${it.location_label || ''} ${it.nama_modis || ''} ${it.sub_label || ''}`.toLowerCase();
      if (!qTokens.every(tok => hay.includes(tok))) return false;
    }
    return true;
  });

  afterRackSearch.forEach(it => {
    cntAll++;
    if (it.audit_status === 'REMOVE_OR_CLEAR') cntDead++;
    else if (it.audit_status === 'SLOW_C') cntSlow++;
    else if (it.audit_status === 'ADD_TO_RACK') cntStar++;
  });

  const cDead = document.getElementById('planogram-cnt-dead');
  const cSlow = document.getElementById('planogram-cnt-slow');
  const cStar = document.getElementById('planogram-cnt-star');
  const cAll = document.getElementById('planogram-cnt-all');
  if (cDead) cDead.textContent = `(${formatNum(cntDead)})`;
  if (cSlow) cSlow.textContent = `(${formatNum(cntSlow)})`;
  if (cStar) cStar.textContent = `(${formatNum(cntStar)})`;
  if (cAll) cAll.textContent = `(${formatNum(cntAll)})`;

  planogramFilteredItems = afterRackSearch.filter(it => {
    if (currentPlanogramActionTab === 'ALL') return true;
    return it.audit_status === currentPlanogramActionTab;
  });

  renderPlanogramTablePage();
}

function changePlanogramPage(delta) {
  const totalPages = Math.max(1, Math.ceil(planogramFilteredItems.length / PLANOGRAM_PAGE_SIZE));
  planogramCurrentPage = Math.min(totalPages, Math.max(1, planogramCurrentPage + delta));
  renderPlanogramTablePage();
}

function renderPlanogramTablePage() {
  const tbody = document.getElementById('planogram-table-body');
  const infoEl = document.getElementById('planogram-footer-info');
  const capEl = document.getElementById('planogram-footer-capital');
  const prevBtn = document.getElementById('planogram-btn-prev');
  const nextBtn = document.getElementById('planogram-btn-next');
  const pageInfo = document.getElementById('planogram-page-info');
  if (!tbody) return;

  const total = planogramFilteredItems.length;
  const totalPages = Math.max(1, Math.ceil(total / PLANOGRAM_PAGE_SIZE));
  if (planogramCurrentPage > totalPages) planogramCurrentPage = totalPages;
  const startIdx = (planogramCurrentPage - 1) * PLANOGRAM_PAGE_SIZE;
  const pageItems = planogramFilteredItems.slice(startIdx, startIdx + PLANOGRAM_PAGE_SIZE);

  if (prevBtn) prevBtn.disabled = planogramCurrentPage <= 1;
  if (nextBtn) nextBtn.disabled = planogramCurrentPage >= totalPages;
  if (pageInfo) pageInfo.textContent = `Halaman ${planogramCurrentPage} / ${totalPages}`;
  if (infoEl) {
    infoEl.textContent = total > 0
      ? `Menampilkan ${startIdx + 1}–${startIdx + pageItems.length} dari ${formatNum(total)} barang`
      : 'Menampilkan 0 barang';
  }
  const sumCap = planogramFilteredItems.reduce((acc, it) => acc + (Number(it.dead_capital_rp) || 0), 0);
  if (capEl) capEl.textContent = `Modal Tertahan: ${formatRp(sumCap)}`;

  if (pageItems.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="center" style="padding: 36px; color: #94A3B8;">Tidak ada SKU pada filter Audit Rak ini.</td></tr>';
    return;
  }

  let html = '';
  pageItems.forEach(it => {
    const pluSafeJs = escapePlanogramJs(it.plu || '');
    let statusBadgeCls = 'badge-up';
    if (it.audit_status === 'REMOVE_OR_CLEAR') statusBadgeCls = 'badge-down';
    else if (it.audit_status === 'SLOW_C') statusBadgeCls = 'badge-warning';
    else if (it.audit_status === 'ADD_TO_RACK') statusBadgeCls = 'badge-stable';

    const modalLine = Number(it.dead_capital_rp || 0) > 0
      ? `<div style="font-size: 10px; color: #DC2626; font-weight: 700;">Modal: ${formatRp(it.dead_capital_rp)}</div>`
      : '';
    const stkLine = it.has_lpp_row
      ? `<div style="font-size: 10px; color: #64748B;">Stok LPP: ${formatNum(it.qty_stock || 0)} pcs</div>`
      : '';

    html += `
      <tr>
        <td>
          <span class="badge badge-stable" style="font-size: 10px;">📍 ${escapePlanogramHtml(it.location_label || '-')}</span>
        </td>
        <td style="font-family: monospace; font-weight: 600;">
          <button type="button" onclick="copyTextToClipboard('${pluSafeJs}', 'PLU ${pluSafeJs} disalin!')" style="background: none; border: none; padding: 0; font-family: monospace; font-weight: 700; color: #1D4ED8; cursor: pointer;" title="Klik untuk salin PLU">${escapePlanogramHtml(it.plu || '')}</button>
        </td>
        <td style="font-weight: 600; color: #0F172A;">${escapePlanogramHtml(it.name || '')}</td>
        <td class="center" style="font-family: monospace; font-weight: 700; color: #334155;">${escapePlanogramHtml(it.pareto_history || '-')}</td>
        <td class="num">
          <div style="font-weight: 700; color: #0F172A;">${formatRp(it.total_sales || 0)}</div>
          ${stkLine}
          ${modalLine}
        </td>
        <td class="center"><span class="badge ${statusBadgeCls}" style="font-size: 10px;">${escapePlanogramHtml(it.sub_label || it.audit_status)}</span></td>
        <td style="font-size: 11px; color: #475569;">${escapePlanogramHtml(it.action_suggestion || '-')}</td>
      </tr>
    `;
  });
  tbody.innerHTML = html;
}

async function exportPlanogramAuditExcelFile() {
  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.export_planogram_audit_excel !== 'function') {
      showToast('API export_planogram_audit_excel tidak tersedia.', true);
      return;
    }
    showToast('Menyiapkan Lembar Kerja Audit Rak & Planogram (.xlsx)...');
    const liveSearchInp = document.getElementById('planogram-search-input');
    const activeSearchQ = liveSearchInp ? liveSearchInp.value.trim().toLowerCase() : currentPlanogramSearch;
    const res = await window.pywebview.api.export_planogram_audit_excel(
      currentPlanogramScope,
      currentPlanogramRack,
      currentPlanogramActionTab,
      activeSearchQ,
      currentPlanogramHideSpecial
    );
    if (res && res.success) {
      showToast(`Audit Rak berhasil diekspor (${formatNum(res.total_racks || 0)} rak, ${formatNum(res.total_items || 0)} SKU)!`);
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengekspor Audit Rak.', true);
    }
  } catch (err) {
    showToast('Error ekspor Audit Rak: ' + err, true);
  }
}
