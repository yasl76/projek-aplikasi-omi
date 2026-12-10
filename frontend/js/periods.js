/**
 * periods.js - Period Management Modal (#periods-modal), Excel Upload Dialog, and Period Deletion
 */

function escapePeriodAttr(str) {
  return String(str || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function openPeriodsModal() {
  const modal = document.getElementById('periods-modal');
  if (!modal) return;
  renderPeriodManagementTable();
  loadModisSummaryInModal();
  modal.style.display = 'flex';
  modal.classList.add('active');
}

function closePeriodsModal() {
  const modal = document.getElementById('periods-modal');
  if (!modal) return;
  modal.style.display = 'none';
  modal.classList.remove('active');
}

async function loadModisSummaryInModal() {
  try {
    const badgeEl = document.getElementById('modis-status-badge');
    const summaryEl = document.getElementById('modis-status-summary');
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.get_modis_summary) return;
    const res = await window.pywebview.api.get_modis_summary();
    if (res && res.success && res.total_racks > 0) {
      if (badgeEl) {
        badgeEl.className = 'badge badge-up';
        badgeEl.textContent = `${res.total_racks} Rak Aktif`;
      }
      if (summaryEl) {
        summaryEl.textContent = `Terdaftar ${formatNum(res.total_racks)} Rak MODIS • ${formatNum(res.total_placements || 0)} titik display (${formatNum(res.distinct_plu || 0)} SKU unik).`;
      }
    } else {
      if (badgeEl) {
        badgeEl.className = 'badge badge-c';
        badgeEl.textContent = 'Belum Diunggah';
      }
      if (summaryEl) {
        summaryEl.textContent = 'Belum ada Master MODIS (.xlsx) yang dimuat. Unggah file Master MODIS toko untuk menampilkan lokasi rak & shelfing.';
      }
    }
  } catch (err) {
    console.warn('Gagal memuat ringkasan MODIS:', err);
  }
}

async function triggerUploadModis() {
  try {
    if (!window.pywebview || !window.pywebview.api || !window.pywebview.api.upload_modis_dialog) {
      showToast('API upload_modis_dialog tidak tersedia.', true);
      return;
    }
    showToast('Membuka dialog Master MODIS (.xlsx)...');
    const res = await window.pywebview.api.upload_modis_dialog();
    if (res && res.success) {
      showToast(`Master MODIS berhasil dimuat (${res.total_racks} rak, ${res.total_placements} titik display)!`);
      await loadModisSummaryInModal();
      if (typeof clearTopFlopCache === 'function') clearTopFlopCache();
      if (typeof loadCurrentPeriodData === 'function') await loadCurrentPeriodData();
      if (typeof loadDashboardOverview === 'function') loadDashboardOverview();
      if (typeof loadPbData === 'function') loadPbData();
      if (typeof loadPlanogramAuditData === 'function') loadPlanogramAuditData(true);
    } else if (res && res.cancelled) {
      // User cancelled
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengunggah Master MODIS.', true);
    }
  } catch (err) {
    showToast('Error unggah Master MODIS: ' + err, true);
  }
}

function renderPeriodManagementTable() {
  const tbody = document.getElementById('period-mgmt-body');
  if (!tbody) return;
  tbody.innerHTML = '';
  if (!allPeriods || allPeriods.length === 0) {
    tbody.innerHTML = '<tr><td colspan="7" class="center" style="padding: 30px; color: #94A3B8;">Belum ada periode laporan yang diunggah.</td></tr>';
    return;
  }
  allPeriods.forEach(p => {
    const tr = document.createElement('tr');
    const safeLabelHtml = escapePeriodAttr(p.period_label);
    const safeStoreHtml = escapePeriodAttr(p.store_name);
    const safeLabelJs = String(p.period_label || '').replace(/\\/g, '\\\\').replace(/'/g, "\\'");
    const isPartial = String(p.period_type || 'MONTHLY_FULL').toUpperCase() === 'PARTIAL_MONTH';
    const durBadge = isPartial
      ? ` <span class="badge badge-warning" style="font-size: 9px; margin-left: 4px;">⏳ Parsial ${Number(p.days_span || 0)} hr</span>`
      : '';
    tr.innerHTML = `
      <td>${p.id}</td>
      <td style="font-weight: 600; color: #0F172A;">${safeLabelHtml}${durBadge}</td>
      <td>${safeStoreHtml}</td>
      <td class="num">${formatNum(p.total_items)}</td>
      <td class="num" style="font-weight: 700;">${formatRp(p.total_sales)}</td>
      <td>${p.imported_at || '-'}</td>
      <td class="center">
        <button class="btn btn-danger btn-sm" onclick="deletePeriod(${p.id}, '${safeLabelJs}')">Hapus</button>
      </td>
    `;
    tbody.appendChild(tr);
  });
}

async function triggerUploadExcel() {
  try {
    showToast('Membuka dialog file Excel...');
    const res = await window.pywebview.api.upload_excel_dialog();
    if (res && res.success) {
      if (typeof clearTopFlopCache === 'function') {
        clearTopFlopCache();
      }
      if (res.batch) {
        const okCnt = Number(res.uploaded_count || 0);
        const failCnt = Number(res.failed_count || 0);
        const msg = failCnt > 0
          ? `${okCnt} laporan berhasil diimpor (${res.period_label}), ${failCnt} ditolak.`
          : `${okCnt} laporan bulanan berhasil diimpor sekaligus!`;
        showToast(msg, failCnt > 0);
      } else {
        const extra = res.duration_notice ? ` — ${res.duration_notice}` : '';
        showToast(`Laporan ${res.period_label} berhasil diimpor!${extra}`);
      }
      await loadPeriodsInitial(res.period_id);
      if (typeof loadPlanogramAuditData === 'function') loadPlanogramAuditData(true);
    } else if (res && res.cancelled) {
      // User membatalkan dialog
    } else if (res && res.is_locked) {
      showFileLockModal(res.error);
    } else {
      showToast(res ? res.error : 'Gagal mengimpor file Excel.', true);
    }
  } catch (err) {
    showToast('Error impor: ' + err, true);
  }
}

async function deletePeriod(periodId, label) {
  if (!confirm(`Apakah Anda yakin ingin menghapus laporan periode ${label} secara permanen?`)) return;
  try {
    const res = await window.pywebview.api.delete_period_by_id(periodId);
    if (res && res.success) {
      if (typeof clearTopFlopCache === 'function') {
        clearTopFlopCache();
      }
      showToast(`Periode ${label} berhasil dihapus.`);
      await loadPeriodsInitial();
      if (typeof loadPlanogramAuditData === 'function') loadPlanogramAuditData(true);
    } else {
      showToast((res && res.error) || 'Gagal menghapus periode.', true);
    }
  } catch (err) {
    showToast('Error penghapusan: ' + err, true);
  }
}
