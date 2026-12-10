/**
 * dashboard.js - Dynamic Multi-Month Executive Dashboard (Pareto Studio v3):
 * - Scope Selector: Semua Bulan (N Bulan), 3 Bulan Terakhir, 6 Bulan Terakhir, Bulan Aktif
 * - 4 Consolidated KPI Cards (Total & Avg/Month, Class A/B/C + Stability Counts)
 * - SVG Chart Point (All-of-Time) with Monthly Points, Green Dashed Average Line, % MoM Badges & Hover Tooltips
 * - Compact Product Table with Top 10, Top 50, Flop 50, Konsisten A, Naik Kelas, Turun Kelas, Metric Toggle (Omset Rp vs Qty Pcs), Departemen Column & Excel Export
 */

let dashboardScope = 'ALL'; // 'ALL' | 'LAST_3' | 'LAST_6' | 'SINGLE'
let dashboardTableFilter = 'TOP_10'; // 'TOP_10' | 'TOP_50' | 'FLOP_50' | 'STABLE_A' | 'UP' | 'DOWN'
let dashboardMetric = 'sales'; // 'sales' | 'qty'
let dashboardCurrentSummary = null;
let dashboardCurrentItems = [];
let dashboardSelectedPeriodRange = { startId: null, endId: null, count: 0 };

function getDashboardTargetPeriods() {
  if (typeof allPeriods === 'undefined' || !Array.isArray(allPeriods) || allPeriods.length === 0) {
    return [];
  }
  if (dashboardScope === 'SINGLE' || allPeriods.length === 1) {
    const active = allPeriods.find(p => Number(p.id) === Number(currentPeriodId)) || allPeriods[allPeriods.length - 1];
    return active ? [active] : [];
  }
  const fullOnly = allPeriods.filter(p => String(p.period_type || 'MONTHLY_FULL').toUpperCase() === 'MONTHLY_FULL');
  const pool = fullOnly.length > 0 ? fullOnly : allPeriods;
  if (dashboardScope === 'LAST_3') {
    return pool.slice(-3);
  }
  if (dashboardScope === 'LAST_6') {
    return pool.slice(-6);
  }
  return pool.slice();
}

async function setDashboardScope(scope, btn) {
  dashboardScope = scope || 'ALL';
  const group = document.getElementById('dash-scope-pills');
  if (group) {
    group.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const map = {
      'ALL': 'btn-dash-scope-all',
      'LAST_3': 'btn-dash-scope-last3',
      'LAST_6': 'btn-dash-scope-last6',
      'SINGLE': 'btn-dash-scope-single'
    };
    const target = document.getElementById(map[dashboardScope]);
    if (target) target.classList.add('active');
  }
  await loadDashboardOverview();
}

function setDashboardMetric(metric, btn) {
  dashboardMetric = (String(metric || 'sales').toLowerCase() === 'qty') ? 'qty' : 'sales';
  const group = document.getElementById('dash-metric-toggle');
  if (group) {
    group.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const targetId = dashboardMetric === 'qty' ? 'btn-dash-metric-qty' : 'btn-dash-metric-sales';
    const target = document.getElementById(targetId);
    if (target) target.classList.add('active');
  }
  applyDashboardTableFilter();
}

function setDashboardTableFilter(filterCode, btn) {
  dashboardTableFilter = filterCode || 'TOP_10';
  const group = document.getElementById('dash-table-filter-pills');
  if (group) {
    group.querySelectorAll('button').forEach(b => b.classList.remove('active'));
  }
  if (btn) {
    btn.classList.add('active');
  } else {
    const map = {
      'TOP_10': 'btn-dash-filter-top10',
      'STABLE_A': 'btn-dash-filter-stable-a',
      'UP': 'btn-dash-filter-up',
      'DOWN': 'btn-dash-filter-down'
    };
    const target = document.getElementById(map[dashboardTableFilter] || 'btn-dash-filter-top10');
    if (target) target.classList.add('active');
  }
  applyDashboardTableFilter();
}

function applyDashboardTableFilter() {
  const sourceItems = Array.isArray(dashboardCurrentItems) && dashboardCurrentItems.length > 0
    ? dashboardCurrentItems.slice()
    : ((typeof currentPeriodData !== 'undefined' && currentPeriodData && Array.isArray(currentPeriodData.items)) ? currentPeriodData.items.slice() : []);

  const getMetricValue = (it) => {
    if (dashboardMetric === 'qty') {
      return Number(it.qty_sold !== undefined ? it.qty_sold : (it.total_qty || 0)) || 0;
    }
    return Number(it.sales_amount !== undefined ? it.sales_amount : (it.total_sales || 0)) || 0;
  };

  sourceItems.sort((a, b) => getMetricValue(b) - getMetricValue(a));

  let filtered = sourceItems;
  let maxRows = 10;
  const titleEl = document.getElementById('dash-table-title');
  const metricLabel = dashboardMetric === 'qty' ? 'Kuantitas (Pcs)' : 'Omset (Rp)';

  if (dashboardTableFilter === 'TOP_50') {
    maxRows = 50;
    filtered = sourceItems.slice(0, 50);
    if (titleEl) titleEl.textContent = `Top 50 Produk Terlaris (${metricLabel})`;
  } else if (dashboardTableFilter === 'FLOP_50') {
    maxRows = 50;
    const positiveItems = sourceItems.filter(it => getMetricValue(it) > 0);
    const pool = positiveItems.length > 0 ? positiveItems : sourceItems;
    filtered = pool.slice().sort((a, b) => getMetricValue(a) - getMetricValue(b)).slice(0, 50);
    if (titleEl) titleEl.textContent = `Flop 50 Produk Terendah (${metricLabel})`;
  } else if (dashboardTableFilter === 'STABLE_A') {
    filtered = sourceItems.filter(it => it.status_code === 'STABLE_A' || (!it.status_code && it.pareto_class === 'A'));
    if (titleEl) titleEl.textContent = '10 Produk Konsisten Kelas A Teratas';
  } else if (dashboardTableFilter === 'UP') {
    filtered = sourceItems.filter(it => it.status_code === 'UP');
    if (titleEl) titleEl.textContent = '10 Produk Naik Kelas Teratas';
  } else if (dashboardTableFilter === 'DOWN') {
    filtered = sourceItems.filter(it => it.status_code === 'DOWN');
    if (titleEl) titleEl.textContent = '10 Produk Turun Kelas (Perlu Evaluasi)';
  } else {
    if (titleEl) {
      titleEl.textContent = (dashboardSelectedPeriodRange.count > 1)
        ? `10 Produk Vital Teratas (${dashboardSelectedPeriodRange.count} Bulan • ${metricLabel})`
        : `10 Produk Vital Teratas Periode Ini (${metricLabel})`;
    }
  }

  renderDashboardTop10(filtered, maxRows);
}

async function loadDashboardOverview() {
  const btnAll = document.getElementById('btn-dash-scope-all');
  if (btnAll && typeof allPeriods !== 'undefined' && Array.isArray(allPeriods) && allPeriods.length > 0) {
    btnAll.textContent = `📊 Semua Bulan (${allPeriods.length})`;
  }

  const targetPeriods = getDashboardTargetPeriods();
  const badgeEl = document.getElementById('dash-scope-badge');

  if (targetPeriods.length === 0) {
    if (badgeEl) badgeEl.textContent = 'Belum ada periode';
    if (typeof currentPeriodData !== 'undefined' && currentPeriodData) {
      renderDashboardKPI(currentPeriodData);
      renderDashboardTop10(currentPeriodData.items);
    }
    renderDashboardMonthlyComparison([]);
    return;
  }

  const firstP = targetPeriods[0];
  const lastP = targetPeriods[targetPeriods.length - 1];
  dashboardSelectedPeriodRange = {
    startId: firstP.id,
    endId: lastP.id,
    count: targetPeriods.length
  };

  if (badgeEl) {
    if (targetPeriods.length === 1) {
      badgeEl.textContent = `Periode Tunggal: ${firstP.period_label}`;
    } else {
      badgeEl.textContent = `Rekapan ${targetPeriods.length} Bulan: ${firstP.period_label} – ${lastP.period_label}`;
    }
  }

  renderDashboardMonthlyComparison(targetPeriods);

  if (typeof currentPeriodData !== 'undefined' && currentPeriodData) {
    dashboardCurrentItems = currentPeriodData.items || [];
    renderDashboardKPI(currentPeriodData);
    applyDashboardTableFilter();
  }

  if (targetPeriods.length >= 2 && window.pywebview && window.pywebview.api && window.pywebview.api.get_multi_period_recap) {
    try {
      const res = await window.pywebview.api.get_multi_period_recap(firstP.id, lastP.id);
      if (res && res.success && res.summary && Array.isArray(res.items)) {
        dashboardCurrentSummary = res.summary;
        dashboardCurrentItems = res.items;
        renderDashboardKPI({ kpi: res.summary });
        if (Array.isArray(res.periods) && res.periods.length > 0) {
          renderDashboardMonthlyComparison(res.periods);
        }
        applyDashboardTableFilter();
      }
    } catch (err) {
      console.warn('Fallback ke data periode aktif pada Dashboard:', err);
    }
  }
}

function renderDashboardMonthlyComparison(periods) {
  const cardEl = document.getElementById('dash-monthly-comparison-card');
  const container = document.getElementById('dash-monthly-bars-container') || cardEl;
  const subEl = document.getElementById('dash-monthly-comparison-sub');
  if (!container) return;

  const list = (Array.isArray(periods) && periods.length > 0)
    ? periods
    : ((typeof allPeriods !== 'undefined' && Array.isArray(allPeriods)) ? allPeriods : []);

  if (!Array.isArray(list) || list.length === 0) {
    container.innerHTML = '<div style="font-size: 12px; color: #94A3B8;">Belum ada data periode bulanan.</div>';
    return;
  }

  const salesValues = list.map(p => Math.max(0, Number(p.total_sales) || 0));
  const maxSales = Math.max(...salesValues, 1);
  const minSales = Math.min(...salesValues);
  const totalAll = salesValues.reduce((acc, v) => acc + v, 0);
  const avgAll = list.length > 0 ? (totalAll / list.length) : 0;

  if (subEl) {
    subEl.textContent = `${list.length} Bulan Tersimpan • Rata-rata ${formatRp(avgAll)} / bln (% MoM)`;
  }

  // Build SVG Chart Point (All-of-Time)
  const svgW = 540;
  const svgH = 175;
  const padL = 42;
  const padR = 36;
  const padT = 30;
  const padB = 34;
  const plotW = Math.max(svgW - padL - padR, 1);
  const plotH = Math.max(svgH - padT - padB, 1);
  const stepX = list.length > 1 ? (plotW / (list.length - 1)) : 0;

  const scaleMin = list.length > 1 ? Math.max(0, minSales * 0.85) : 0;
  const denom = Math.max(maxSales - scaleMin, 1);

  const avgY = Math.round(padT + plotH - ((Math.max(avgAll - scaleMin, 0) / denom) * plotH));

  const pointsMeta = [];
  let prevSales = null;
  list.forEach((p, idx) => {
    const sales = Math.max(0, Number(p.total_sales) || 0);
    const skuCount = Number(p.total_items) || 0;
    const x = list.length > 1 ? Math.round(padL + idx * stepX) : Math.round(padL + plotW / 2);
    const ratio = denom > 0 ? Math.max(0, Math.min(1, (sales - scaleMin) / denom)) : 0.5;
    const y = Math.round(padT + plotH - (ratio * plotH));

    let momVal = null;
    if (p.growth_pct !== undefined && p.growth_pct !== null) {
      momVal = Number(p.growth_pct);
    } else if (prevSales !== null && prevSales > 0) {
      momVal = ((sales - prevSales) / prevSales) * 100.0;
    }
    prevSales = sales;

    let momText = 'Awal';
    let momColor = '#2563EB';
    let momBadgeCls = 'badge-stable';
    if (momVal !== null && !isNaN(momVal)) {
      if (momVal > 0) {
        momText = `+${momVal.toFixed(1)}% MoM`;
        momColor = '#059669';
        momBadgeCls = 'badge-up';
      } else if (momVal < 0) {
        momText = `${momVal.toFixed(1)}% MoM`;
        momColor = '#DC2626';
        momBadgeCls = 'badge-down';
      } else {
        momText = '0.0% MoM';
      }
    }

    pointsMeta.push({
      x,
      y,
      sales,
      skuCount,
      label: String(p.period_label || `Bln ${idx + 1}`),
      momText,
      momColor,
      momBadgeCls
    });
  });

  const polyPoints = pointsMeta.map(pt => `${pt.x},${pt.y}`).join(' ');
  const areaPoints = `${pointsMeta[0].x},${padT + plotH} ${polyPoints} ${pointsMeta[pointsMeta.length - 1].x},${padT + plotH}`;

  let circlesHtml = '';
  pointsMeta.forEach((pt) => {
    const shortLabel = pt.label.length > 10 ? pt.label.slice(0, 10) : pt.label;
    circlesHtml += `
      <g class="dash-point-group">
        <line x1="${pt.x}" y1="${padT}" x2="${pt.x}" y2="${padT + plotH}" stroke="#F1F5F9" stroke-width="1"></line>
        <circle cx="${pt.x}" cy="${pt.y}" r="5" fill="#2563EB" stroke="#FFFFFF" stroke-width="2">
          <title>${pt.label}: ${formatRp(pt.sales)} (${pt.momText} • ${formatNum(pt.skuCount)} SKU)</title>
        </circle>
        <text x="${pt.x}" y="${Math.max(12, pt.y - 10)}" text-anchor="middle" fill="${pt.momColor}" font-size="9" font-weight="700">${pt.momText}</text>
        <text x="${pt.x}" y="${svgH - 10}" text-anchor="middle" fill="#475569" font-size="10" font-weight="600">${shortLabel}</text>
      </g>
    `;
  });

  const svgChartHtml = `
    <div style="width: 100%; overflow-x: auto;">
      <svg id="dash-monthly-svg" viewBox="0 0 ${svgW} ${svgH}" style="width: 100%; height: 175px; overflow: visible;">
        <line x1="${padL}" y1="${padT + plotH}" x2="${svgW - padR}" y2="${padT + plotH}" stroke="#CBD5E1" stroke-width="1"></line>
        <line x1="${padL}" y1="${avgY}" x2="${svgW - padR}" y2="${avgY}" stroke="#10B981" stroke-width="1.5" stroke-dasharray="4 4"></line>
        <text x="${svgW - padR}" y="${Math.max(12, avgY - 4)}" text-anchor="end" fill="#059669" font-size="9" font-weight="700">Avg: ${formatRp(avgAll)}</text>
        ${pointsMeta.length > 1 ? `<polygon points="${areaPoints}" fill="rgba(37,99,235,0.08)"></polygon>` : ''}
        ${pointsMeta.length > 1 ? `<polyline fill="none" stroke="#2563EB" stroke-width="2.5" points="${polyPoints}"></polyline>` : ''}
        ${circlesHtml}
      </svg>
    </div>
  `;

  let legendRowsHtml = '<div style="display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px;">';
  pointsMeta.forEach(pt => {
    legendRowsHtml += `
      <div style="display: inline-flex; align-items: center; gap: 6px; background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 6px; padding: 4px 8px; font-size: 11px;">
        <span style="font-weight: 700; color: #0F172A;">${pt.label}</span>
        <span style="color: #334155;">${formatRp(pt.sales)}</span>
        <span class="badge ${pt.momBadgeCls}" style="font-size: 9px;">${pt.momText}</span>
      </div>
    `;
  });
  legendRowsHtml += '</div>';

  container.innerHTML = svgChartHtml + legendRowsHtml;
}

function renderDashboardKPI(data) {
  const kpi = (data && (data.kpi || data.summary)) ? (data.kpi || data.summary) : {};
  const isMultiMonth = Number(kpi.num_periods) > 1;

  const titleEl = document.getElementById('kpi-total-title');
  const totalSalesEl = document.getElementById('kpi-total-sales');
  const totalQtyEl = document.getElementById('kpi-total-qty');
  const aSalesEl = document.getElementById('kpi-a-sales');
  const aSkuEl = document.getElementById('kpi-a-sku');
  const bSalesEl = document.getElementById('kpi-b-sales');
  const bSkuEl = document.getElementById('kpi-b-sku');
  const cSalesEl = document.getElementById('kpi-c-sales');
  const cSkuEl = document.getElementById('kpi-c-sku');

  if (titleEl) {
    titleEl.textContent = isMultiMonth
      ? `Total Akumulasi (${kpi.num_periods} Bulan)`
      : 'Total Penjualan Toko';
  }
  if (totalSalesEl) totalSalesEl.textContent = formatRp(kpi.total_sales);
  if (totalQtyEl) {
    if (isMultiMonth) {
      totalQtyEl.textContent = `Rata-rata: ${formatRp(kpi.avg_monthly_sales)}/bln • ${formatNum(kpi.total_sku)} SKU`;
    } else {
      totalQtyEl.textContent = `${formatNum(kpi.total_qty)} Unit Terjual • ${formatNum(kpi.total_sku)} SKU`;
    }
  }

  const aPctSku = kpi.class_a_sku_pct !== undefined ? Math.round(Number(kpi.class_a_sku_pct) * 10) / 10 : 0;
  const bPctSku = kpi.class_b_sku_pct !== undefined ? Math.round(Number(kpi.class_b_sku_pct) * 10) / 10 : 0;
  const cPctSku = kpi.class_c_sku_pct !== undefined ? Math.round(Number(kpi.class_c_sku_pct) * 10) / 10 : 0;

  if (aSalesEl) aSalesEl.textContent = formatRp(kpi.class_a_sales);
  if (aSkuEl) {
    aSkuEl.textContent = isMultiMonth
      ? `${kpi.class_a_sku || 0} SKU (${aPctSku}%) • ⭐ ${kpi.stable_a_sku || 0} Konsisten A`
      : `${kpi.class_a_sku || 0} SKU (${aPctSku}%)`;
  }

  if (bSalesEl) bSalesEl.textContent = formatRp(kpi.class_b_sales);
  if (bSkuEl) {
    bSkuEl.textContent = isMultiMonth
      ? `${kpi.class_b_sku || 0} SKU (${bPctSku}%) • 📈 ${kpi.upgraded_sku || 0} Naik Kelas`
      : `${kpi.class_b_sku || 0} SKU (${bPctSku}%)`;
  }

  if (cSalesEl) cSalesEl.textContent = formatRp(kpi.class_c_sales);
  if (cSkuEl) {
    cSkuEl.textContent = isMultiMonth
      ? `${kpi.class_c_sku || 0} SKU (${cPctSku}%) • 📉 ${kpi.downgraded_sku || 0} Turun Kelas`
      : `${kpi.class_c_sku || 0} SKU (${cPctSku}%)`;
  }

  const pctA = Math.max(1, Math.round((Number(kpi.class_a_pct) || 80) * 10) / 10);
  const pctB = Math.max(1, Math.round((Number(kpi.class_b_pct) || 15) * 10) / 10);
  const pctC = Math.max(1, Math.round((Number(kpi.class_c_pct) || 5) * 10) / 10);
  const barA = document.getElementById('bar-a');
  const barB = document.getElementById('bar-b');
  const barC = document.getElementById('bar-c');
  if (barA) barA.style.width = pctA + '%';
  if (barB) barB.style.width = pctB + '%';
  if (barC) barC.style.width = pctC + '%';

  const legA = document.getElementById('legend-text-a');
  const legB = document.getElementById('legend-text-b');
  const legC = document.getElementById('legend-text-c');
  if (legA) legA.textContent = `Kelas A (${pctA}% Omset • ${kpi.class_a_sku || 0} SKU)`;
  if (legB) legB.textContent = `Kelas B (${pctB}% Omset • ${kpi.class_b_sku || 0} SKU)`;
  if (legC) legC.textContent = `Kelas C (${pctC}% Omset • ${kpi.class_c_sku || 0} SKU)`;
}

function renderDashboardTop10(items, limit = 10) {
  const tbody = document.getElementById('dashboard-top10-body');
  if (!tbody) return;
  tbody.innerHTML = '';
  const maxSlice = (dashboardTableFilter === 'TOP_50' || dashboardTableFilter === 'FLOP_50') ? 50 : (limit || 10);
  const sliced = (items || []).slice(0, maxSlice);
  if (sliced.length === 0) {
    tbody.innerHTML = '<tr><td colspan="9" class="center" style="padding: 20px;">Tidak ada data barang pada kategori ini.</td></tr>';
    return;
  }
  sliced.forEach((item, idx) => {
    const tr = document.createElement('tr');
    const safePlu = String(item.plu || '').replace(/'/g, "\\'");
    const pClass = item.pareto_class || 'A';
    const badgeCls = pClass === 'A' ? 'badge-a' : (pClass === 'B' ? 'badge-b' : 'badge-c');
    const salesVal = item.sales_amount !== undefined ? item.sales_amount : (item.total_sales || 0);
    const qtyVal = item.qty_sold !== undefined ? item.qty_sold : (item.total_qty || 0);
    const cumPct = item.cum_pct !== undefined ? item.cum_pct : 0;
    const deptText = item.category_label || item.department || item.retail_dept || 'Umum';
    const deptIcon = item.category_icon ? `${item.category_icon} ` : '';

    const historySub = item.history_display
      ? `<div style="font-size: 10px; color: #64748B; margin-top: 2px; font-family: monospace;">${item.history_display}</div>`
      : '';
    const avgSalesSub = item.avg_monthly_sales
      ? `<div style="font-size: 10px; color: #64748B; font-weight: 400;">Rata-rata: ${formatRp(item.avg_monthly_sales)}/bln</div>`
      : '';
    const avgQtySub = item.avg_monthly_qty
      ? `<div style="font-size: 10px; color: #64748B;">Rata-rata: ${formatNum(Math.round(item.avg_monthly_qty))}/bln</div>`
      : '';

    const modisPrimary = item.modis_primary_pill || item.modis_location || item.kode_modis || '';
    const modisExtra = Number(item.modis_extra_count) || 0;
    const modisFull = item.modis_location || modisPrimary;
    const isTtnRow = Boolean(item.is_ttn) || String(item.plu || '').replace(/^0+/, '').startsWith('74');
    const divName = String(item.divisi_name || '').trim();
    let lokasiHtml = '';
    if (modisPrimary) {
      const safeFull = String(modisFull).replace(/"/g, '&quot;');
      lokasiHtml = `<span class="badge badge-stable" style="font-size: 10px; padding: 2px 6px;" title="${safeFull}">📍 ${modisPrimary}</span>${modisExtra > 0 ? ` <span style="font-size: 9px; color: #1D4ED8; font-weight: 700;" title="${safeFull}">+${modisExtra} rak</span>` : ''}`;
    } else if (isTtnRow) {
      lokasiHtml = `<span class="badge badge-up" style="font-size: 10px; padding: 2px 6px;">🌾 TTN (74)</span>`;
    } else if (divName) {
      lokasiHtml = `<span class="badge badge-c" style="font-size: 10px; padding: 2px 6px;">📦 Non-MODIS (${divName})</span>`;
    } else {
      lokasiHtml = `<span class="badge badge-c" style="font-size: 10px; padding: 2px 6px;">📦 Non-MODIS</span>`;
    }

    tr.innerHTML = `
      <td>${idx + 1}</td>
      <td style="font-family: monospace; font-weight: 600;">${item.plu}</td>
      <td>
        <div style="font-weight: 600; color: #0F172A;">${item.name}</div>
        ${item.status_label ? `<div style="margin-top: 2px;"><span style="font-size: 10px; color: #0284C7; font-weight: 600;">${item.status_label}</span></div>` : ''}
      </td>
      <td>${lokasiHtml}</td>
      <td class="center">
        <span class="badge ${badgeCls}">Kelas ${pClass}</span>
        ${historySub}
      </td>
      <td class="num">
        <div>${formatNum(qtyVal)}</div>
        ${avgQtySub}
      </td>
      <td class="num" style="font-weight: 700; color: #0F172A;">
        <div>${formatRp(salesVal)}</div>
        ${avgSalesSub}
      </td>
      <td class="num">${cumPct}%</td>
      <td class="center">
        <button class="btn btn-secondary btn-sm" onclick="inspectTrendFromItem('${safePlu}')">Lihat Tren</button>
      </td>
    `;
    tbody.appendChild(tr);
  });
}

async function exportDashboardRecapExcel() {
  try {
    const targetPeriods = getDashboardTargetPeriods();
    if (targetPeriods.length >= 2 && window.pywebview && window.pywebview.api && window.pywebview.api.export_recap_excel) {
      const firstId = targetPeriods[0].id;
      const lastId = targetPeriods[targetPeriods.length - 1].id;
      showToast(`Menyiapkan ekspor Rekap Excel (${targetPeriods.length} Bulan)...`);
      const res = await window.pywebview.api.export_recap_excel(firstId, lastId);
      if (res && res.success) {
        showToast('Ekspor Rekap Excel berhasil! File tersimpan.');
      } else if (res && res.cancelled) {
        // User cancelled
      } else if (res && res.is_locked) {
        showFileLockModal(res.error);
      } else {
        showToast((res && res.error) || 'Gagal mengekspor Rekap Excel.', true);
      }
    } else if (typeof exportCurrentPeriodExcel === 'function') {
      await exportCurrentPeriodExcel();
    }
  } catch (err) {
    showToast('Error ekspor Rekap Excel: ' + err, true);
  }
}
