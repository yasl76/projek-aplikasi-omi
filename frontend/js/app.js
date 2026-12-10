/**
 * app.js - Main Application Orchestrator, Global State, and View Navigation (4 Core Tabs)
 */

// GLOBAL SHARED STATE
let allPeriods = [];
let currentPeriodId = null;
let currentPeriodData = null;
let currentFilteredItems = [];

const VALID_NAV_VIEWS = new Set(['dashboard', 'pareto', 'pb', 'trend']);

// NAVIGATION ANTAR-MODUL (SIDEBAR & MOBILE BOTTOM NAV)
function switchNav(viewId, btn = null) {
  if (!viewId || typeof viewId !== 'string') return;
  const cleanId = viewId.trim();
  if (!VALID_NAV_VIEWS.has(cleanId)) return;

  const target = document.getElementById('view-' + cleanId);
  if (!target) return;

  // 1. Matikan semua view container
  document.querySelectorAll('.view-container').forEach(el => el.classList.remove('active'));

  // 2. Matikan status aktif di semua tombol navigasi (desktop sidebar dan mobile bottom bar)
  document.querySelectorAll('.nav-btn, .mobile-nav-btn, [data-nav]').forEach(el => el.classList.remove('active'));

  // 3. Aktifkan view container tujuan
  target.classList.add('active');

  // 4. Aktifkan seluruh tombol navigasi yang memiliki data-nav sama (sinkronisasi sidebar & mobile bar)
  const matchingBtns = document.querySelectorAll(`[data-nav="${cleanId}"]`);
  if (matchingBtns.length > 0) {
    matchingBtns.forEach(b => b.classList.add('active'));
  } else if (btn && btn.classList) {
    btn.classList.add('active');
  }

  // 5. Perbarui judul halaman di header & visibilitas dropdown periode kontekstual
  const titles = {
    'dashboard': 'Dashboard Ringkasan',
    'pareto': 'Analisis Pareto & Tabel Kontribusi',
    'pb': 'Order PB Indogrosir & Pantauan Stok TTN',
    'trend': 'Tren Penjualan 12 Bulan'
  };
  const titleEl = document.getElementById('page-title-text');
  if (titleEl) titleEl.textContent = titles[cleanId] || 'Pareto Studio';

  // Dropdown periode bulanan di header hanya tampil pada tab Dashboard & Analisis Pareto
  const showPeriodPicker = (cleanId === 'dashboard' || cleanId === 'pareto');
  const periodPickerEl = document.querySelector('.period-picker');
  const periodSelectEl = document.getElementById('global-period-select');
  const headerDividerEl = document.querySelector('.header-divider');
  if (periodPickerEl) {
    periodPickerEl.style.display = showPeriodPicker ? 'flex' : 'none';
    periodPickerEl.classList.toggle('hidden', !showPeriodPicker);
  }
  if (periodSelectEl) {
    periodSelectEl.style.display = showPeriodPicker ? '' : 'none';
    periodSelectEl.classList.toggle('hidden', !showPeriodPicker);
  }
  if (headerDividerEl) {
    headerDividerEl.style.display = showPeriodPicker ? '' : 'none';
  }

  // 6. Lazy-load data sesuai tab yang aktif
  if (cleanId === 'dashboard') {
    if (typeof loadDashboardOverview === 'function') {
      loadDashboardOverview();
    } else if (currentPeriodData) {
      renderDashboardKPI(currentPeriodData);
      renderDashboardTop10(currentPeriodData.items);
    }
  } else if (cleanId === 'pareto') {
    if (currentPeriodData && typeof applyParetoFilters === 'function') {
      applyParetoFilters();
    }
  } else if (cleanId === 'pb') {
    if (typeof currentPbSubTab !== 'undefined' && currentPbSubTab === 'ttn') {
      if (typeof loadTtnStockData === 'function') loadTtnStockData();
    } else if (typeof currentPbSubTab !== 'undefined' && currentPbSubTab === 'planogram') {
      if (typeof loadPlanogramAuditData === 'function') loadPlanogramAuditData();
    } else {
      if (typeof checkPbSessionStatus === 'function') checkPbSessionStatus();
      if (typeof loadPbData === 'function') loadPbData();
    }
  } else if (cleanId === 'trend') {
    if (currentPeriodData && currentPeriodData.items && typeof populateTrendItemDropdown === 'function') {
      populateTrendItemDropdown(currentPeriodData.items);
    }
    if (typeof executeTrendSearch === 'function') {
      executeTrendSearch();
    }
  }
}

// INISIALISASI SAAT APLIKASI DIBUKA
let _appBootInitialized = false;
function _bootParetoApp() {
  if (_appBootInitialized) return;
  _appBootInitialized = true;
  waitForBridge(() => {
    loadPeriodsInitial();
    loadAppUpdateBadge();
  });
}
document.addEventListener('DOMContentLoaded', _bootParetoApp);
window.addEventListener('DOMContentLoaded', _bootParetoApp);

async function loadPeriodsInitial(targetPeriodId = null) {
  try {
    const res = await window.pywebview.api.get_periods();
    if (res && res.success && res.periods) {
      allPeriods = res.periods;
      populatePeriodSelects();
      if (allPeriods.length > 0) {
        if (targetPeriodId && allPeriods.some(p => Number(p.id) === Number(targetPeriodId))) {
          currentPeriodId = Number(targetPeriodId);
        } else {
          currentPeriodId = allPeriods[allPeriods.length - 1].id;
        }
        const gSelect = document.getElementById('global-period-select');
        if (gSelect) gSelect.value = currentPeriodId;
        await loadCurrentPeriodData();
      }
      if (typeof renderPeriodManagementTable === 'function') {
        renderPeriodManagementTable();
      }
      if (typeof loadTrendYears === 'function') {
        await loadTrendYears();
      }
    }
  } catch (err) {
    console.error('Error saat memuat periode:', err);
    showToast('Gagal memuat periode: ' + err, true);
  }
}

function populatePeriodSelects() {
  const globalSel = document.getElementById('global-period-select');
  if (globalSel) globalSel.innerHTML = '';

  allPeriods.forEach((p) => {
    const isPartial = String(p.period_type || 'MONTHLY_FULL').toUpperCase() === 'PARTIAL_MONTH';
    const optText = `${isPartial ? '⏳ ' : ''}${p.period_label} (${p.total_items} SKU)`;
    if (globalSel) globalSel.appendChild(new Option(optText, p.id));
  });

  if (allPeriods.length > 0) {
    const storeEl = document.getElementById('store-label');
    if (storeEl) storeEl.textContent = allPeriods[0].store_name || 'TITAN EKSEKUTIF MART';
  }
}

async function onPeriodChange() {
  const gSelect = document.getElementById('global-period-select');
  if (!gSelect) return;
  currentPeriodId = parseInt(gSelect.value, 10);

  if (typeof clearTopFlopCache === 'function') {
    clearTopFlopCache();
  }

  await loadCurrentPeriodData();

  const trendView = document.getElementById('view-trend');
  if (trendView && trendView.classList.contains('active') && allPeriods && currentPeriodId) {
    const p = allPeriods.find(x => Number(x.id) === Number(currentPeriodId));
    if (p && p.year) {
      const yrSelect = document.getElementById('trend-year-select');
      if (yrSelect && yrSelect.value !== String(p.year)) {
        if (Array.from(yrSelect.options).some(o => o.value === String(p.year))) {
          yrSelect.value = p.year;
          if (typeof currentTrendPlu !== 'undefined' && currentTrendPlu) {
            await loadTrendForItem(currentTrendPlu, p.year);
          }
        }
      }
    }
  }
}

async function loadCurrentPeriodData(options = null) {
  if (!currentPeriodId) return;
  const opts = options || {};
  try {
    const res = await window.pywebview.api.get_period_data(currentPeriodId);
    if (res && res.success) {
      currentPeriodData = res;
      if (typeof populateParetoModisSelect === 'function') {
        populateParetoModisSelect(res.modis_racks || []);
      }
      if (typeof renderParetoRackSummary === 'function') {
        renderParetoRackSummary(res.rack_summary || [], Boolean(res.has_modis));
      }

      if (opts.skipViewDispatch) return;

      const dashView = document.getElementById('view-dashboard');
      const paretoView = document.getElementById('view-pareto');
      const pbView = document.getElementById('view-pb');
      const trendView = document.getElementById('view-trend');

      if (!dashView || dashView.classList.contains('active')) {
        if (typeof loadDashboardOverview === 'function') {
          await loadDashboardOverview();
        } else {
          renderDashboardKPI(res);
          renderDashboardTop10(res.items);
        }
      }
      if (paretoView && paretoView.classList.contains('active')) {
        await applyParetoFilters();
      }
      if (pbView && pbView.classList.contains('active')) {
        if (typeof currentPbSubTab !== 'undefined' && currentPbSubTab === 'ttn') {
          if (typeof loadTtnStockData === 'function') await loadTtnStockData();
        } else if (typeof currentPbSubTab !== 'undefined' && currentPbSubTab === 'planogram') {
          if (typeof loadPlanogramAuditData === 'function') await loadPlanogramAuditData(true);
        } else {
          if (typeof loadPbData === 'function') await loadPbData();
        }
      }
      if (trendView && trendView.classList.contains('active')) {
        if (typeof populateTrendItemDropdown === 'function') {
          populateTrendItemDropdown(res.items);
        }
      }
    } else if (opts.rethrow) {
      throw new Error((res && res.error) ? res.error : 'Gagal memuat data periode');
    }
  } catch (err) {
    if (opts.rethrow) throw err;
    showToast('Gagal memuat data periode: ' + err, true);
  }
}

// ==========================================
// GLOBAL REFRESH (OFFLINE-FIRST, ACTIVE VIEW)
// ==========================================
let _isRefreshingView = false;

async function refreshActiveView() {
  if (_isRefreshingView) return;
  _isRefreshingView = true;

  const btn = document.getElementById('btn-refresh-app');
  if (btn) {
    btn.disabled = true;
    if (btn.classList) btn.classList.add('btn-refresh-spinning');
  }

  try {
    if (!window.pywebview || !window.pywebview.api) {
      throw new Error('Bridge aplikasi belum siap.');
    }

    // 1. Catat tab aktif & periode terpilih agar tetap dipertahankan
    const preservedPeriodId = currentPeriodId;
    const dashView = document.getElementById('view-dashboard');
    const paretoView = document.getElementById('view-pareto');
    const pbView = document.getElementById('view-pb');
    const trendView = document.getElementById('view-trend');

    let activeView = 'dashboard';
    if (paretoView && paretoView.classList && paretoView.classList.contains('active')) {
      activeView = 'pareto';
    } else if (pbView && pbView.classList && pbView.classList.contains('active')) {
      activeView = 'pb';
    } else if (trendView && trendView.classList && trendView.classList.contains('active')) {
      activeView = 'trend';
    } else if (dashView && dashView.classList && dashView.classList.contains('active')) {
      activeView = 'dashboard';
    }

    const trendYearSelect = document.getElementById('trend-year-select');
    const prevTrendYear = (trendYearSelect && trendYearSelect.value) ? String(trendYearSelect.value) : null;

    // 2. Bersihkan cache client-side yang bisa basi secara aman (isolated-VM safe)
    currentPeriodData = null;
    currentFilteredItems = [];
    _cachedUpdateInfo = null;

    if (typeof clearTopFlopCache === 'function') {
      clearTopFlopCache();
    }
    if (typeof dashboardCurrentSummary !== 'undefined') {
      dashboardCurrentSummary = null;
    }
    if (typeof dashboardCurrentItems !== 'undefined') {
      dashboardCurrentItems = [];
    }
    if (typeof dashboardSelectedPeriodRange !== 'undefined') {
      dashboardSelectedPeriodRange = { startId: null, endId: null, count: 0 };
    }
    if (typeof currentPbData !== 'undefined') {
      currentPbData = null;
    }
    if (typeof pbFullItemsCache !== 'undefined') {
      pbFullItemsCache = [];
    }
    if (typeof pbFilteredItems !== 'undefined') {
      pbFilteredItems = [];
    }
    if (typeof pbSearchHintsIndex !== 'undefined') {
      pbSearchHintsIndex = [];
    }
    if (typeof cachedTtnData !== 'undefined') {
      cachedTtnData = null;
    }
    if (typeof cachedPlanogramData !== 'undefined') {
      cachedPlanogramData = null;
    }
    if (typeof planogramFilteredItems !== 'undefined') {
      planogramFilteredItems = [];
    }
    if (typeof lastTrendData !== 'undefined') {
      lastTrendData = null;
    }

    // 3. Muat ulang daftar periode dari database (pertahankan currentPeriodId jika masih ada)
    if (typeof window.pywebview.api.get_periods === 'function') {
      const pRes = await window.pywebview.api.get_periods();
      if (!pRes || !pRes.success) {
        throw new Error((pRes && pRes.error) ? pRes.error : 'Gagal memuat daftar periode');
      }
      allPeriods = Array.isArray(pRes.periods) ? pRes.periods : [];
      populatePeriodSelects();
      if (allPeriods.length > 0) {
        if (preservedPeriodId && allPeriods.some(p => Number(p.id) === Number(preservedPeriodId))) {
          currentPeriodId = Number(preservedPeriodId);
        } else {
          currentPeriodId = allPeriods[allPeriods.length - 1].id;
        }
        const gSelect = document.getElementById('global-period-select');
        if (gSelect) gSelect.value = currentPeriodId;
      } else {
        currentPeriodId = null;
      }
      if (typeof renderPeriodManagementTable === 'function') {
        renderPeriodManagementTable();
      }
    }

    // 4. Muat ulang data periode aktif (tanpa double-dispatch view)
    if (currentPeriodId) {
      await loadCurrentPeriodData({ skipViewDispatch: true, rethrow: true });
    }

    // 5. Jalankan loader spesifik sesuai tab & sub-tab yang sedang aktif
    if (activeView === 'dashboard') {
      if (typeof loadDashboardOverview === 'function') {
        await loadDashboardOverview();
      } else if (currentPeriodData) {
        if (typeof renderDashboardKPI === 'function') renderDashboardKPI(currentPeriodData);
        if (typeof renderDashboardTop10 === 'function') renderDashboardTop10(currentPeriodData.items);
      }
    } else if (activeView === 'pareto') {
      if (typeof applyParetoFilters === 'function') {
        await applyParetoFilters();
      }
    } else if (activeView === 'pb') {
      const subTab = (typeof currentPbSubTab !== 'undefined' && currentPbSubTab) ? currentPbSubTab : 'indogrosir';
      if (subTab === 'ttn') {
        if (typeof loadTtnStockData === 'function') {
          await loadTtnStockData();
        }
      } else if (subTab === 'planogram') {
        if (typeof loadPlanogramAuditData === 'function') {
          await loadPlanogramAuditData(true);
        }
      } else {
        if (typeof checkPbSessionStatus === 'function') {
          await checkPbSessionStatus();
        }
        if (typeof loadPbData === 'function') {
          await loadPbData();
        }
      }
    } else if (activeView === 'trend') {
      if (typeof loadTrendYears === 'function') {
        await loadTrendYears();
        if (prevTrendYear && trendYearSelect && trendYearSelect.options) {
          if (Array.from(trendYearSelect.options).some(o => String(o.value) === prevTrendYear)) {
            trendYearSelect.value = prevTrendYear;
          }
        }
      }
      const trendDropdown = document.getElementById('trend-autocomplete-dropdown');
      const wasDropdownOpen = Boolean(trendDropdown && trendDropdown.style && trendDropdown.style.display === 'block');
      if (typeof executeTrendSearch === 'function') {
        await executeTrendSearch();
        if (!wasDropdownOpen && trendDropdown && trendDropdown.style) {
          trendDropdown.style.display = 'none';
        }
      }
      const hadTrendPlu = Boolean(typeof currentTrendPlu !== 'undefined' && currentTrendPlu);
      if (hadTrendPlu && typeof loadTrendForItem === 'function') {
        const targetYear = (trendYearSelect && trendYearSelect.value) ? parseInt(trendYearSelect.value, 10) : null;
        await loadTrendForItem(currentTrendPlu, targetYear);
      } else if (currentPeriodData && currentPeriodData.items && typeof populateTrendItemDropdown === 'function') {
        populateTrendItemDropdown(currentPeriodData.items);
      }
    }

    // 6. Perbarui badge versi/update aplikasi secara opsional
    if (typeof loadAppUpdateBadge === 'function') {
      await loadAppUpdateBadge();
    }

    if (typeof showToast === 'function') {
      showToast('Data berhasil diperbarui!');
    }
  } catch (err) {
    console.error('Gagal memperbarui data:', err);
    if (typeof showToast === 'function') {
      showToast('Gagal memperbarui data: ' + err, true);
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      if (btn.classList) btn.classList.remove('btn-refresh-spinning');
    }
    _isRefreshingView = false;
  }
}

if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
  document.addEventListener('keydown', (e) => {
    if (e && e.key === 'F5' && !e.ctrlKey && !e.altKey && !e.metaKey) {
      if (typeof e.preventDefault === 'function') e.preventDefault();
      refreshActiveView();
    }
  });
}

// ==========================================
// IN-APP 1-KLIK OFFLINE UPDATER & ROLLBACK (v3.4+)
// ==========================================
let _cachedUpdateInfo = null;

async function loadAppUpdateBadge() {
  try {
    if (!window.pywebview || !window.pywebview.api) {
      return null;
    }

    let info = null;
    if (typeof window.pywebview.api.get_app_update_info === 'function') {
      info = await window.pywebview.api.get_app_update_info();
    }

    let dbPath = (info && info.success && info.db_path) ? String(info.db_path) : '';
    if (!dbPath && typeof window.pywebview.api.get_db_info === 'function') {
      try {
        const dbInfo = await window.pywebview.api.get_db_info();
        if (dbInfo && (dbInfo.db_path || dbInfo.path)) {
          dbPath = String(dbInfo.db_path || dbInfo.path);
        }
      } catch (_dbErr) {
        // Optional fallback endpoint
      }
    }

    const offlineLabel = document.getElementById('sidebar-offline-label');
    if (offlineLabel && dbPath) {
      offlineLabel.title = `Database lokal: ${dbPath}`;
    }

    if (!info || !info.success) return null;
    _cachedUpdateInfo = info;

    const badge = document.getElementById('app-version-badge');
    if (badge && info.current_version) {
      badge.textContent = 'v' + info.current_version;
      badge.title = info.is_patched
        ? `Versi patch aktif (Base installer v${info.base_version || info.current_version})`
        : `Versi bawaan installer (v${info.current_version})`;
    }

    if (info.auto_rolled_back_from) {
      showToast(
        `Auto-Rollback aktif: patch v${info.auto_rolled_back_from} gagal dimuat dan sudah dikembalikan otomatis ke v${info.current_version}.`,
        true
      );
    }
    return info;
  } catch (err) {
    console.warn('Gagal memuat info versi aplikasi:', err);
    return null;
  }
}

function _setUpdateResultBanner(message, isError = false, showRestart = false) {
  const banner = document.getElementById('upd-result-banner');
  const textEl = document.getElementById('upd-result-text');
  const restartRow = document.getElementById('upd-restart-row');
  if (!banner || !textEl) return;

  if (!message) {
    banner.style.display = 'none';
    if (restartRow) restartRow.style.display = 'none';
    return;
  }

  banner.style.display = 'block';
  banner.style.background = isError ? '#FEF2F2' : '#ECFDF5';
  banner.style.border = isError ? '1px solid #FECACA' : '1px solid #A7F3D0';
  banner.style.color = isError ? '#991B1B' : '#065F46';
  textEl.textContent = message;
  if (restartRow) {
    restartRow.style.display = showRestart ? 'block' : 'none';
  }
}

let _latestGithubRelease = null;

function renderUpdateModalStatus(info) {
  if (!info || !info.success) return;
  _cachedUpdateInfo = info;

  const curVerEl = document.getElementById('upd-current-version');
  const modeBadgeEl = document.getElementById('upd-mode-badge');
  const baseVerEl = document.getElementById('upd-base-version');
  const appliedAtEl = document.getElementById('upd-applied-at');
  const notesEl = document.getElementById('upd-release-notes');
  const rbBtn = document.getElementById('btn-upd-rollback');
  const ghRepoEl = document.getElementById('upd-github-repo');

  if (ghRepoEl && info.github_repo) {
    ghRepoEl.textContent = info.github_repo;
  }

  if (curVerEl) curVerEl.textContent = 'v' + (info.current_version || '3.4.0');
  if (modeBadgeEl) {
    if (info.is_patched) {
      modeBadgeEl.textContent = 'Patch Aktif';
      modeBadgeEl.className = 'badge badge-up';
    } else {
      modeBadgeEl.textContent = 'Bawaan';
      modeBadgeEl.className = 'badge badge-stable';
    }
  }
  if (baseVerEl) {
    baseVerEl.textContent = `v${info.base_version || info.current_version || '3.4.0'} (Runtime ${info.base_runtime || '3.4'})`;
  }
  if (appliedAtEl) {
    if (info.active_patch_version && info.active_patch_applied_at) {
      appliedAtEl.textContent = `v${info.active_patch_version} (${info.active_patch_applied_at})`;
    } else if (info.active_patch_version) {
      appliedAtEl.textContent = `v${info.active_patch_version}`;
    } else {
      appliedAtEl.textContent = 'Belum ada patch terpasang';
    }
  }
  if (notesEl) {
    const notesText = info.active_patch_notes || info.release_notes || '';
    notesEl.textContent = notesText ? ('Catatan rilis: ' + notesText) : '';
    notesEl.style.display = notesText ? 'block' : 'none';
  }
  if (rbBtn) {
    rbBtn.style.display = info.can_rollback ? 'inline-flex' : 'none';
    if (info.previous_patch_version) {
      rbBtn.textContent = `↩️ Rollback ke v${info.previous_patch_version}`;
    } else {
      rbBtn.textContent = `↩️ Rollback ke Bawaan (v${info.base_version || '3.4.0'})`;
    }
  }

  if (info.has_pending_restart && info.active_patch_version) {
    _setUpdateResultBanner(
      `Patch v${info.active_patch_version} sudah terpasang dan menunggu restart untuk aktif.`,
      false,
      true
    );
  }
}

async function openUpdateAppModal() {
  const modal = document.getElementById('update-app-modal');
  if (modal) modal.style.display = 'flex';
  _setUpdateResultBanner('');
  _resetGithubUpdateBox();
  const info = await loadAppUpdateBadge();
  if (info) {
    renderUpdateModalStatus(info);
  }
}

function _resetGithubUpdateBox() {
  _latestGithubRelease = null;
  const statusEl = document.getElementById('upd-github-status');
  const notesEl = document.getElementById('upd-github-notes');
  const installBtn = document.getElementById('btn-upd-install-github');
  if (statusEl) {
    statusEl.textContent = 'Klik "Cek Update dari GitHub" saat komputer terhubung internet. Mode harian tetap 100% offline.';
    statusEl.style.color = '#1E40AF';
  }
  if (notesEl) {
    notesEl.textContent = '';
    notesEl.style.display = 'none';
  }
  if (installBtn) {
    installBtn.style.display = 'none';
    installBtn.disabled = false;
    installBtn.textContent = '⬇️ Unduh & Pasang';
  }
}

async function triggerCheckGithubUpdate() {
  const checkBtn = document.getElementById('btn-upd-check-github');
  const installBtn = document.getElementById('btn-upd-install-github');
  const statusEl = document.getElementById('upd-github-status');
  const notesEl = document.getElementById('upd-github-notes');
  const repoEl = document.getElementById('upd-github-repo');

  if (checkBtn) {
    checkBtn.disabled = true;
    checkBtn.textContent = '⏳ Memeriksa GitHub...';
  }
  if (installBtn) installBtn.style.display = 'none';
  if (notesEl) notesEl.style.display = 'none';
  if (statusEl) {
    statusEl.textContent = 'Menghubungi GitHub Releases untuk mengecek versi terbaru...';
    statusEl.style.color = '#1E40AF';
  }

  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.check_github_update !== 'function') {
      if (statusEl) {
        statusEl.textContent = 'Fitur cek update GitHub belum tersedia di runtime ini.';
        statusEl.style.color = '#B91C1C';
      }
      return;
    }

    const res = await window.pywebview.api.check_github_update();
    if (!res || !res.success) {
      _latestGithubRelease = null;
      const errMsg = (res && res.error) ? res.error : 'Gagal mengecek update dari GitHub.';
      if (statusEl) {
        statusEl.textContent = errMsg;
        statusEl.style.color = '#B91C1C';
      }
      showToast(errMsg, true);
      return;
    }

    if (repoEl && res.repo) repoEl.textContent = res.repo;
    _latestGithubRelease = res;

    if (res.update_available && res.has_patch_asset) {
      if (statusEl) {
        statusEl.textContent = `✨ ${res.message || ('Tersedia v' + res.latest_version + ' (' + (res.asset_size_kb || 0) + ' KB)')}`;
        statusEl.style.color = '#065F46';
      }
      if (notesEl && res.release_notes) {
        notesEl.textContent = res.release_notes;
        notesEl.style.display = 'block';
      }
      if (installBtn) {
        installBtn.textContent = `⬇️ Unduh & Pasang v${res.latest_version}`;
        installBtn.style.display = 'inline-flex';
        installBtn.disabled = false;
      }
      showToast(`Tersedia update baru v${res.latest_version} di GitHub!`);
    } else if (res.update_available && !res.has_patch_asset) {
      if (statusEl) {
        statusEl.textContent = res.message || `Versi v${res.latest_version} terdeteksi, namun file patch .zip belum tersedia.`;
        statusEl.style.color = '#B45309';
      }
      if (notesEl && res.release_notes) {
        notesEl.textContent = res.release_notes;
        notesEl.style.display = 'block';
      }
    } else {
      if (statusEl) {
        statusEl.textContent = `✅ ${res.message || ('Aplikasi sudah versi terbaru (v' + (res.current_version || '') + ').')}`;
        statusEl.style.color = '#065F46';
      }
      showToast(`Aplikasi sudah versi terbaru (v${res.current_version || ''}).`);
    }
  } catch (err) {
    const errMsg = 'Gagal menghubungi GitHub: ' + err;
    if (statusEl) {
      statusEl.textContent = errMsg;
      statusEl.style.color = '#B91C1C';
    }
    showToast(errMsg, true);
  } finally {
    if (checkBtn) {
      checkBtn.disabled = false;
      checkBtn.textContent = '🔍 Cek Update dari GitHub';
    }
  }
}

async function triggerInstallGithubUpdate() {
  const checkBtn = document.getElementById('btn-upd-check-github');
  const installBtn = document.getElementById('btn-upd-install-github');
  const statusEl = document.getElementById('upd-github-status');

  if (checkBtn) checkBtn.disabled = true;
  if (installBtn) {
    installBtn.disabled = true;
    installBtn.textContent = '⏳ Mengunduh & memasang...';
  }
  if (statusEl) {
    statusEl.textContent = 'Mengunduh file patch dari GitHub dan memverifikasi keaslian SHA-256...';
    statusEl.style.color = '#1E40AF';
  }

  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.install_github_update !== 'function') {
      _setUpdateResultBanner('API unduh update GitHub belum tersedia di runtime ini.', true, false);
      return;
    }

    const rel = _latestGithubRelease || {};
    const res = await window.pywebview.api.install_github_update(
      rel.download_url || null,
      rel.latest_version || null,
      rel.asset_sha256 || null
    );
    if (!res || !res.success) {
      const errMsg = (res && res.error) ? res.error : 'Gagal mengunduh & memasang update dari GitHub.';
      _setUpdateResultBanner(errMsg, true, false);
      if (statusEl) {
        statusEl.textContent = errMsg;
        statusEl.style.color = '#B91C1C';
      }
      showToast(errMsg, true);
      if (installBtn) {
        installBtn.disabled = false;
        installBtn.textContent = rel.latest_version ? `⬇️ Unduh & Pasang v${rel.latest_version}` : '⬇️ Unduh & Pasang';
      }
      return;
    }

    if (res.status) {
      renderUpdateModalStatus(res.status);
    } else {
      await loadAppUpdateBadge();
    }

    const okMsg = res.message || `Update ke v${res.new_version} dari GitHub berhasil disiapkan (${res.file_count || 0} file diverifikasi).`;
    _setUpdateResultBanner(okMsg, false, true);
    if (statusEl) {
      statusEl.textContent = `✅ Patch v${res.new_version} berhasil diunduh & diverifikasi dari GitHub.`;
      statusEl.style.color = '#065F46';
    }
    if (installBtn) installBtn.style.display = 'none';
    showToast(`Patch v${res.new_version} siap! Klik Restart untuk menerapkan.`);
  } catch (err) {
    const errMsg = 'Gagal memasang update dari GitHub: ' + err;
    _setUpdateResultBanner(errMsg, true, false);
    if (statusEl) {
      statusEl.textContent = errMsg;
      statusEl.style.color = '#B91C1C';
    }
    showToast(errMsg, true);
  } finally {
    if (checkBtn) checkBtn.disabled = false;
  }
}

function closeUpdateAppModal() {
  const modal = document.getElementById('update-app-modal');
  if (modal) modal.style.display = 'none';
}

async function triggerInstallPatchFile() {
  const btn = document.getElementById('btn-upd-install');
  if (btn) btn.disabled = true;
  try {
    if (!window.pywebview || !window.pywebview.api || typeof window.pywebview.api.install_patch_dialog !== 'function') {
      _setUpdateResultBanner('API updater belum tersedia di runtime ini.', true, false);
      return;
    }
    const res = await window.pywebview.api.install_patch_dialog();
    if (!res) return;
    if (res.cancelled) return;

    if (!res.success) {
      const errMsg = res.error || 'Gagal memasang file update.';
      _setUpdateResultBanner(errMsg, true, false);
      showToast(errMsg, true);
      return;
    }

    if (res.status) {
      renderUpdateModalStatus(res.status);
    } else {
      await loadAppUpdateBadge();
    }

    const okMsg = res.message || `Update ke v${res.new_version} berhasil disiapkan (${res.file_count || 0} file diverifikasi).`;
    _setUpdateResultBanner(okMsg, false, true);
    showToast(`Patch v${res.new_version} siap! Klik Restart untuk menerapkan.`);
  } catch (err) {
    _setUpdateResultBanner('Gagal memproses file update: ' + err, true, false);
    showToast('Gagal memproses file update: ' + err, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function triggerRollbackPatch() {
  if (typeof confirm === 'function') {
    const ok = confirm('Kembalikan aplikasi ke versi sebelumnya? Database toko tetap 100% aman dan tidak berubah.');
    if (!ok) return;
  }
  const btn = document.getElementById('btn-upd-rollback');
  if (btn) btn.disabled = true;
  try {
    const res = await window.pywebview.api.rollback_app_update();
    if (!res || !res.success) {
      const errMsg = (res && res.error) ? res.error : 'Rollback gagal dijalankan.';
      _setUpdateResultBanner(errMsg, true, false);
      showToast(errMsg, true);
      return;
    }
    if (res.status) {
      renderUpdateModalStatus(res.status);
    }
    _setUpdateResultBanner(res.message || 'Rollback berhasil. Restart aplikasi untuk menerapkan.', false, true);
    showToast('Rollback siap! Klik Restart untuk kembali ke versi sebelumnya.');
  } catch (err) {
    _setUpdateResultBanner('Gagal rollback: ' + err, true, false);
    showToast('Gagal rollback: ' + err, true);
  } finally {
    if (btn) btn.disabled = false;
  }
}

async function triggerRestartApp() {
  const btn = document.getElementById('btn-upd-restart');
  if (btn) {
    btn.disabled = true;
    btn.textContent = '⏳ Memulai ulang aplikasi...';
  }
  try {
    const res = await window.pywebview.api.restart_application();
    if (!res || !res.success) {
      const errMsg = (res && res.error) ? res.error : 'Gagal memulai ulang otomatis. Tutup lalu buka aplikasi secara manual.';
      _setUpdateResultBanner(errMsg, true, false);
      if (btn) {
        btn.disabled = false;
        btn.textContent = '🚀 Restart Aplikasi Sekarang';
      }
      return;
    }
    showToast('Memulai ulang Sistem Pareto Toko...');
  } catch (err) {
    _setUpdateResultBanner('Tutup lalu buka kembali aplikasi secara manual untuk menyelesaikan update.', true, false);
    if (btn) {
      btn.disabled = false;
      btn.textContent = '🚀 Restart Aplikasi Sekarang';
    }
  }
}
