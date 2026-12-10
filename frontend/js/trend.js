/**
 * trend.js - Tren Penjualan 12 Bulan (Streamlined Smart Search + Year Picker + Unique Metric Toggle IDs)
 */

let currentTrendClass = 'ALL';
let currentTrendCat = 'ALL';
let currentTrendSearchQuery = '';
let currentTrendPlu = null;
let currentTrendMetric = 'SALES'; // 'SALES' (Rp) atau 'QTY' (Pcs)
let trendDebounceTimer = null;
let lastTrendData = null;

function populateTrendItemDropdown(items) {
  if (items && items.length > 0) {
    const currentTitleEl = document.getElementById('trend-item-name');
    const currentTitle = currentTitleEl ? currentTitleEl.textContent.trim() : '';
    if (!currentTitle || currentTitle === '-') {
      const first = items[0];
      const input = document.getElementById('trend-smart-search');
      if (input) input.value = first.name;
      loadTrendForItem(first.plu);
    }
  }
}

function onTrendSmartSearchInput(val) {
  currentTrendSearchQuery = (val || '').trim();
  const clearBtn = document.getElementById('trend-search-clear');
  if (clearBtn) clearBtn.style.display = currentTrendSearchQuery ? 'block' : 'none';

  clearTimeout(trendDebounceTimer);
  trendDebounceTimer = setTimeout(() => {
    executeTrendSearch();
  }, 220);
}

function onTrendSmartSearchFocus() {
  executeTrendSearch();
}

function onTrendSearchKeyDown(e) {
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  if (!dropdown || dropdown.style.display === 'none') return;
  const items = dropdown.querySelectorAll('.trend-search-item');
  if (!items.length) return;

  let activeIdx = -1;
  items.forEach((it, idx) => {
    if (it.classList.contains('focused')) activeIdx = idx;
  });

  if (e.key === 'ArrowDown') {
    e.preventDefault();
    activeIdx = (activeIdx + 1) % items.length;
    items.forEach((it, idx) => it.classList.toggle('focused', idx === activeIdx));
    items[activeIdx].scrollIntoView({ block: 'nearest' });
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    activeIdx = (activeIdx - 1 + items.length) % items.length;
    items.forEach((it, idx) => it.classList.toggle('focused', idx === activeIdx));
    items[activeIdx].scrollIntoView({ block: 'nearest' });
  } else if (e.key === 'Enter') {
    e.preventDefault();
    if (activeIdx >= 0 && items[activeIdx]) {
      items[activeIdx].click();
    }
  } else if (e.key === 'Escape') {
    dropdown.style.display = 'none';
  }
}

function clearTrendSearch() {
  const input = document.getElementById('trend-smart-search');
  if (input) input.value = '';
  currentTrendSearchQuery = '';
  const clearBtn = document.getElementById('trend-search-clear');
  if (clearBtn) clearBtn.style.display = 'none';
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  if (dropdown) dropdown.style.display = 'none';
}

async function executeTrendSearch() {
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  if (!dropdown) return;
  try {
    const res = await window.pywebview.api.search_trend_items(
      currentTrendSearchQuery,
      currentTrendClass,
      currentTrendCat,
      currentPeriodId,
      25
    );
    if (res && res.success) {
      renderTrendAutocompleteDropdown(res.items);
    }
  } catch (err) {
    console.error('Error saat pencarian tren:', err);
  }
}

function renderTrendAutocompleteDropdown(items) {
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  if (!dropdown) return;
  dropdown.innerHTML = '';

  if (!items || items.length === 0) {
    dropdown.innerHTML = `
      <div style="padding: 14px; text-align: center; color: #94A3B8; font-size: 12px;">
        Tidak ada produk yang cocok dengan pencarian / filter ini.
      </div>
    `;
    dropdown.style.display = 'block';
    return;
  }

  items.forEach(item => {
    const row = document.createElement('div');
    row.className = 'trend-search-item';
    row.style.cssText = 'padding: 9px 14px; cursor: pointer; border-bottom: 1px solid #F1F5F9; display: flex; align-items: center; justify-content: space-between; gap: 10px; transition: background 0.12s;';

    let badgeColor = '#64748B';
    let badgeBg = '#F1F5F9';
    if (item.pareto_class === 'A') { badgeColor = '#DC2626'; badgeBg = '#FEF2F2'; }
    else if (item.pareto_class === 'B') { badgeColor = '#D97706'; badgeBg = '#FFFBEB'; }

    const is74 = Boolean(item.is_74 || item.category_type === 'PLU_74' || item.category_code === 'GROSIR_74');

    row.innerHTML = `
      <div style="display: flex; align-items: center; gap: 10px; overflow: hidden;">
        <span style="font-size: 10px; font-weight: 700; color: ${badgeColor}; background: ${badgeBg}; border: 1px solid ${badgeColor}33; border-radius: 4px; padding: 2px 6px; flex-shrink: 0;">
          [${item.pareto_class}]
        </span>
        <div style="overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
          <div style="font-weight: 600; font-size: 12px; color: #0F172A; overflow: hidden; text-overflow: ellipsis;">${item.name}</div>
          <div style="font-size: 11px; color: #64748B;">PLU: ${item.plu} ${is74 ? '• 🛒 Fresh Titan' : '• 🏢 Reguler DC'}</div>
        </div>
      </div>
      <div style="text-align: right; flex-shrink: 0;">
        <div style="font-weight: 700; font-size: 11px; color: #0F172A;">${formatRp(item.sales_amount)}</div>
        <div style="font-size: 10px; color: #94A3B8;">${formatNum(item.qty_sold)} Unit</div>
      </div>
    `;

    row.onmouseenter = () => { row.style.background = '#F8FAFC'; };
    row.onmouseleave = () => { row.style.background = '#FFFFFF'; };
    row.onclick = () => {
      selectTrendProduct(item);
    };

    dropdown.appendChild(row);
  });

  dropdown.style.display = 'block';
}

function selectTrendProduct(item) {
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  if (dropdown) dropdown.style.display = 'none';

  const input = document.getElementById('trend-smart-search');
  if (input) input.value = item.name;

  loadTrendForItem(item.plu);
}

function inspectTrendFromItem(plu) {
  switchNav('trend');

  if (currentPeriodData && currentPeriodData.items) {
    const match = currentPeriodData.items.find(i => i.plu === plu || i.name === plu);
    if (match) {
      const input = document.getElementById('trend-smart-search');
      if (input) input.value = match.name;
    }
  }
  loadTrendForItem(plu);
}

// PEMILIH TAHUN MULTI-TAHUN
async function loadTrendYears() {
  try {
    const res = await window.pywebview.api.get_available_years();
    const yearSelect = document.getElementById('trend-year-select');
    if (!yearSelect) return;
    yearSelect.innerHTML = '';
    const years = (res && res.success && res.years && res.years.length > 0) ? res.years : [2026];
    years.forEach(y => {
      yearSelect.appendChild(new Option(y, y));
    });

    let defaultYear = 2026;
    if (allPeriods && currentPeriodId) {
      const p = allPeriods.find(x => Number(x.id) === Number(currentPeriodId));
      if (p && p.year) defaultYear = p.year;
    } else if (years.length > 0) {
      defaultYear = years[0];
    }

    if (years.some(y => Number(y) === Number(defaultYear))) {
      yearSelect.value = defaultYear;
    } else {
      yearSelect.value = years[0];
    }
  } catch (err) {
    console.warn('Gagal memuat tahun tren:', err);
  }
}

function onTrendYearChange() {
  const yr = parseInt(document.getElementById('trend-year-select').value, 10) || 2026;
  if (currentTrendPlu) {
    loadTrendForItem(currentTrendPlu, yr);
  }
}

// TOGGLE METRIK PENJUALAN (OMSET RP VS KUANTITAS PCS) - UNIQUE IDS
function setTrendMetric(metric, btn) {
  const normalized = (String(metric || '').toUpperCase() === 'QTY') ? 'QTY' : 'SALES';
  currentTrendMetric = normalized;

  const btnSales = document.getElementById('btn-trend-metric-sales');
  const btnQty = document.getElementById('btn-trend-metric-qty');
  if (btnSales) btnSales.classList.toggle('active', normalized === 'SALES');
  if (btnQty) btnQty.classList.toggle('active', normalized === 'QTY');

  const footerEl = document.getElementById('trend-metric-footer-label');
  if (footerEl) {
    footerEl.textContent = normalized === 'SALES'
      ? 'Garis biru: Nilai Omset Penjualan (Rp)'
      : 'Garis biru: Kuantitas Produk Terjual (Unit/Pcs)';
  }

  if (lastTrendData) {
    renderTrendChart(
      lastTrendData.points,
      lastTrendData.target,
      lastTrendData.rec,
      lastTrendData.year,
      lastTrendData.canonicalName,
      lastTrendData.meta
    );
  }
}

async function loadTrendForItem(plu, targetYear = null) {
  if (!plu) return;
  currentTrendPlu = plu;
  const yrSelect = document.getElementById('trend-year-select');
  const year = targetYear || (yrSelect ? parseInt(yrSelect.value, 10) : 2026) || 2026;
  try {
    const res = await window.pywebview.api.get_item_trend(plu, year);
    if (res && res.success) {
      const meta = {
        department: res.department || res.category_label || '-',
        modis_location: res.modis_location || (Array.isArray(res.modis_locations) && res.modis_locations[0]) || '-',
        lpp_stock_status: res.lpp_stock_status || '-'
      };
      lastTrendData = {
        points: res.points,
        target: res.plu || res.target,
        rec: res.recommendation,
        year: res.year || year,
        canonicalName: res.item_name,
        meta
      };
      renderTrendChart(res.points, res.plu || res.target, res.recommendation, res.year || year, res.item_name, meta);
    }
  } catch (err) {
    showToast('Gagal memuat data tren: ' + err, true);
  }
}

function renderTrendChart(points, target, rec, year = 2026, canonicalName = null, meta = null) {
  let itemName = canonicalName || target;
  if (currentPeriodData && currentPeriodData.items) {
    const match = currentPeriodData.items.find(i => i.plu === target || i.name === target);
    if (match) itemName = match.name;
  }
  const nameEl = document.getElementById('trend-item-name');
  const subEl = document.getElementById('trend-item-sub');
  if (nameEl) nameEl.textContent = itemName;
  if (subEl) subEl.textContent = `PLU: ${target} • Kalender Penjualan ${year}`;

  const modisBadge = document.getElementById('trend-modis-badge');
  const lppBadge = document.getElementById('trend-lpp-badge');
  if (modisBadge) {
    const modisVal = (meta && meta.modis_location) ? meta.modis_location : '-';
    modisBadge.textContent = `📍 Rak MODIS: ${modisVal}`;
  }
  if (lppBadge) {
    const lppVal = (meta && meta.lpp_stock_status) ? meta.lpp_stock_status : '-';
    lppBadge.textContent = `📊 ${lppVal}`;
  }

  let totalSales = 0, totalQty = 0, activeMonths = 0;
  (points || []).forEach(p => {
    if (p.has_data) {
      totalSales += p.sales_amount;
      totalQty += p.qty_sold;
      activeMonths++;
    }
  });
  const mSales = document.getElementById('metric-year-sales');
  const mQty = document.getElementById('metric-year-qty');
  const mActive = document.getElementById('metric-active-months');
  if (mSales) mSales.textContent = formatRp(totalSales);
  if (mQty) mQty.textContent = `${formatNum(totalQty)} Unit`;
  if (mActive) mActive.textContent = `${activeMonths} / 12 Bulan`;

  if (rec) {
    const hEl = document.getElementById('rec-headline');
    const bEl = document.getElementById('rec-body');
    const badgeEl = document.getElementById('rec-badge');
    if (hEl) hEl.textContent = rec.headline || 'Evaluasi Tren';
    if (bEl) bEl.textContent = rec.action || '-';
    if (badgeEl) {
      badgeEl.textContent = rec.badge_text || 'INFO';
      badgeEl.className = 'badge ' + (rec.trend_type === 'UP' ? 'badge-up' : (rec.trend_type === 'DOWN' ? 'badge-down' : 'badge-stable'));
    }
  }

  const svg = document.getElementById('trend-svg');
  if (!svg) return;
  svg.innerHTML = '';

  const tooltipEl = document.getElementById('trend-tooltip');
  if (tooltipEl) tooltipEl.style.display = 'none';

  const width = 700;
  const height = 240;
  const paddingLeft = 70;
  const paddingRight = 45;
  const paddingTop = 36;
  const paddingBottom = 42;

  const chartW = width - paddingLeft - paddingRight;
  const chartH = height - paddingTop - paddingBottom;
  const baselineY = height - paddingBottom;

  const isQty = (currentTrendMetric === 'QTY');
  const values = (points || []).map(p => isQty ? (p.qty_sold || 0) : (p.sales_amount || 0));
  const maxVal = Math.max(...values, isQty ? 20 : 100000);

  const xStep = chartW / 11;
  const coords = (points || []).map((p, idx) => {
    const val = isQty ? (p.qty_sold || 0) : (p.sales_amount || 0);
    const x = paddingLeft + (idx * xStep);
    const y = baselineY - ((val / maxVal) * chartH);
    return { x, y, point: p, val };
  });

  const defs = document.createElementNS('http://www.w3.org/2000/svg', 'defs');
  defs.innerHTML = `
    <linearGradient id="trend-area-grad" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#2563EB" stop-opacity="0.22" />
      <stop offset="100%" stop-color="#2563EB" stop-opacity="0.0" />
    </linearGradient>
    <filter id="badge-shadow" x="-10%" y="-10%" width="120%" height="130%">
      <feDropShadow dx="0" dy="1" stdDeviation="1.5" flood-color="#0F172A" flood-opacity="0.08" />
    </filter>
  `;
  svg.appendChild(defs);

  for (let i = 0; i <= 4; i++) {
    const yVal = baselineY - (i * (chartH / 4));
    const stepVal = (maxVal / 4) * i;
    const valText = isQty ? `${formatNum(Math.round(stepVal))} Unit` : formatRp(stepVal);

    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', paddingLeft);
    line.setAttribute('y1', yVal);
    line.setAttribute('x2', width - paddingRight);
    line.setAttribute('y2', yVal);
    line.setAttribute('stroke', '#F1F5F9');
    line.setAttribute('stroke-width', '1');
    svg.appendChild(line);

    const text = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    text.setAttribute('x', paddingLeft - 8);
    text.setAttribute('y', yVal + 3);
    text.setAttribute('fill', '#94A3B8');
    text.setAttribute('font-size', '10');
    text.setAttribute('text-anchor', 'end');
    text.textContent = valText;
    svg.appendChild(text);
  }

  const activeCoords = coords.filter(c => c.point.has_data);

  if (activeCoords.length > 0) {
    const sumActive = activeCoords.reduce((acc, c) => acc + c.val, 0);
    const avgVal = sumActive / activeCoords.length;
    const yAvg = baselineY - ((avgVal / maxVal) * chartH);

    const avgLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    avgLine.setAttribute('x1', paddingLeft);
    avgLine.setAttribute('y1', yAvg);
    avgLine.setAttribute('x2', width - paddingRight);
    avgLine.setAttribute('y2', yAvg);
    avgLine.setAttribute('stroke', '#10B981');
    avgLine.setAttribute('stroke-width', '1.5');
    avgLine.setAttribute('stroke-dasharray', '4,4');
    avgLine.setAttribute('opacity', '0.85');
    svg.appendChild(avgLine);

    const avgText = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    avgText.setAttribute('x', width - paddingRight);
    avgText.setAttribute('y', yAvg - 5);
    avgText.setAttribute('fill', '#059669');
    avgText.setAttribute('font-size', '9');
    avgText.setAttribute('font-weight', '700');
    avgText.setAttribute('text-anchor', 'end');
    avgText.textContent = `Rata-rata: ${isQty ? `${formatNum(Math.round(avgVal))} Unit` : formatCompactRp(avgVal)}`;
    svg.appendChild(avgText);
  }

  if (activeCoords.length > 1) {
    let areaPathStr = `M ${activeCoords[0].x} ${baselineY} L ${activeCoords[0].x} ${activeCoords[0].y}`;
    for (let i = 1; i < activeCoords.length; i++) {
      areaPathStr += ` L ${activeCoords[i].x} ${activeCoords[i].y}`;
    }
    areaPathStr += ` L ${activeCoords[activeCoords.length - 1].x} ${baselineY} Z`;

    const areaPath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    areaPath.setAttribute('d', areaPathStr);
    areaPath.setAttribute('fill', 'url(#trend-area-grad)');
    svg.appendChild(areaPath);

    let linePathStr = `M ${activeCoords[0].x} ${activeCoords[0].y}`;
    for (let i = 1; i < activeCoords.length; i++) {
      linePathStr += ` L ${activeCoords[i].x} ${activeCoords[i].y}`;
    }
    const linePath = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    linePath.setAttribute('d', linePathStr);
    linePath.setAttribute('fill', 'none');
    linePath.setAttribute('stroke', '#2563EB');
    linePath.setAttribute('stroke-width', '2.5');
    linePath.setAttribute('stroke-linejoin', 'round');
    linePath.setAttribute('stroke-linecap', 'round');
    svg.appendChild(linePath);
  }

  const crosshairLine = document.createElementNS('http://www.w3.org/2000/svg', 'line');
  crosshairLine.setAttribute('id', 'trend-crosshair-line');
  crosshairLine.setAttribute('class', 'trend-crosshair');
  crosshairLine.setAttribute('x1', paddingLeft);
  crosshairLine.setAttribute('y1', paddingTop - 6);
  crosshairLine.setAttribute('x2', paddingLeft);
  crosshairLine.setAttribute('y2', baselineY);
  crosshairLine.setAttribute('stroke', '#94A3B8');
  crosshairLine.setAttribute('stroke-width', '1');
  crosshairLine.setAttribute('stroke-dasharray', '3,3');
  crosshairLine.setAttribute('opacity', '0');
  svg.appendChild(crosshairLine);

  // Label collision avoidance tracking across adjacent months
  let prevPillX = -999;
  let prevPillY = -999;

  coords.forEach(c => {
    const p = c.point;
    const monthLabelText = p.month_name || p.month_label || '';

    const label = document.createElementNS('http://www.w3.org/2000/svg', 'text');
    label.setAttribute('x', c.x);
    label.setAttribute('y', height - 12);
    label.setAttribute('fill', p.has_data ? '#0F172A' : '#CBD5E1');
    label.setAttribute('font-size', '11');
    label.setAttribute('font-weight', p.has_data ? '700' : '400');
    label.setAttribute('text-anchor', 'middle');
    label.textContent = monthLabelText;
    svg.appendChild(label);

    if (p.has_data) {
      let dotColor = '#64748B';
      if (p.pareto_class === 'A') dotColor = '#DC2626';
      else if (p.pareto_class === 'B') dotColor = '#F59E0B';

      const circle = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      circle.setAttribute('cx', c.x);
      circle.setAttribute('cy', c.y);
      circle.setAttribute('r', '5.5');
      circle.setAttribute('fill', dotColor);
      circle.setAttribute('stroke', '#FFFFFF');
      circle.setAttribute('stroke-width', '2');
      svg.appendChild(circle);

      const displayValStr = isQty ? `${formatNum(p.qty_sold)} Pcs` : formatCompactRp(p.sales_amount);
      const tagText = `[${p.pareto_class}] ${displayValStr}`;
      const tagWidth = tagText.length * 6.2 + 10;

      // Label collision avoidance: push overlapping pill labels apart vertically
      let tagY = c.y - 14;
      if (Math.abs(c.x - prevPillX) < (tagWidth + 8) && Math.abs(tagY - prevPillY) < 18) {
        tagY = (tagY <= prevPillY) ? Math.max(16, prevPillY - 18) : Math.min(baselineY - 12, prevPillY + 18);
      }
      prevPillX = c.x;
      prevPillY = tagY;

      const tagG = document.createElementNS('http://www.w3.org/2000/svg', 'g');
      tagG.setAttribute('transform', `translate(${c.x}, ${tagY})`);

      const pillBg = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
      pillBg.setAttribute('x', -tagWidth / 2);
      pillBg.setAttribute('y', -12);
      pillBg.setAttribute('width', tagWidth);
      pillBg.setAttribute('height', 15);
      pillBg.setAttribute('rx', 4);
      pillBg.setAttribute('fill', '#FFFFFF');
      pillBg.setAttribute('stroke', '#E2E8F0');
      pillBg.setAttribute('stroke-width', '1');
      pillBg.setAttribute('filter', 'url(#badge-shadow)');
      tagG.appendChild(pillBg);

      const valTag = document.createElementNS('http://www.w3.org/2000/svg', 'text');
      valTag.setAttribute('x', 0);
      valTag.setAttribute('y', -1);
      valTag.setAttribute('fill', dotColor);
      valTag.setAttribute('font-size', '9.5');
      valTag.setAttribute('font-weight', '700');
      valTag.setAttribute('text-anchor', 'middle');
      valTag.textContent = tagText;
      tagG.appendChild(valTag);

      svg.appendChild(tagG);

      const hitTarget = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      hitTarget.setAttribute('cx', c.x);
      hitTarget.setAttribute('cy', c.y);
      hitTarget.setAttribute('r', '16');
      hitTarget.setAttribute('fill', 'transparent');
      hitTarget.setAttribute('cursor', 'pointer');

      hitTarget.onmouseenter = () => {
        circle.setAttribute('r', '7.5');
        circle.setAttribute('stroke-width', '3');
        crosshairLine.setAttribute('x1', c.x);
        crosshairLine.setAttribute('x2', c.x);
        crosshairLine.setAttribute('opacity', '0.9');
        if (tooltipEl) {
          const badgeCls = p.pareto_class === 'A' ? 'badge-a' : (p.pareto_class === 'B' ? 'badge-b' : 'badge-c');
          tooltipEl.innerHTML = `
            <div style="font-weight: 700; font-size: 12px; margin-bottom: 6px; display: flex; align-items: center; justify-content: space-between; gap: 8px;">
              <span>📅 ${monthLabelText} ${year}</span>
              <span class="badge ${badgeCls}">Kelas ${p.pareto_class}</span>
            </div>
            <div style="color: #CBD5E1; font-size: 11px; line-height: 1.6;">
              <div>💰 Omset: <strong style="color: #FFFFFF;">${formatRp(p.sales_amount)}</strong></div>
              <div>📦 Terjual: <strong style="color: #FFFFFF;">${formatNum(p.qty_sold)} Unit</strong></div>
              <div>🏪 Sisa Stok: <strong style="color: #FFFFFF;">${formatNum(p.qty_stock)} Unit</strong></div>
              ${p.pkm > 0 ? `<div>🎯 PKM Toko: <strong style="color: #FFFFFF;">${formatNum(p.pkm)} Unit</strong></div>` : ''}
            </div>
          `;

          const svgBox = svg.getBoundingClientRect();
          const contBox = svg.parentElement.getBoundingClientRect();
          const scaleX = svgBox.width / width;
          const scaleY = svgBox.height / height;
          const posX = (c.x * scaleX) + (svgBox.left - contBox.left);
          const posY = (c.y * scaleY) + (svgBox.top - contBox.top) - 18;

          tooltipEl.style.left = posX + 'px';
          tooltipEl.style.top = posY + 'px';
          tooltipEl.style.display = 'block';
        }
      };

      hitTarget.onmouseleave = () => {
        circle.setAttribute('r', '5.5');
        circle.setAttribute('stroke-width', '2');
        crosshairLine.setAttribute('opacity', '0');
        if (tooltipEl) tooltipEl.style.display = 'none';
      };

      svg.appendChild(hitTarget);
    }
  });
}

document.addEventListener('click', (e) => {
  const dropdown = document.getElementById('trend-autocomplete-dropdown');
  const searchInput = document.getElementById('trend-smart-search');
  if (dropdown && !dropdown.contains(e.target) && e.target !== searchInput) {
    dropdown.style.display = 'none';
  }
});
