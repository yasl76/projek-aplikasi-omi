/**
 * utils.js - Formatters, Toast Notifications, Bridge Initialization & Modals
 */

// Memeriksa apakah jembatan PyWebView API sudah benar-benar siap terisi method (bukan objek kosong {})
function isPywebviewBridgeReady() {
  if (!window.pywebview || !window.pywebview.api) return false;
  const api = window.pywebview.api;
  if (typeof api.get_periods === 'function') return true;
  try {
    return Object.keys(api).some(k => typeof api[k] === 'function');
  } catch (e) {
    return false;
  }
}

// Menunggu inisialisasi API jembatan PyWebView secara aman (anti race condition saat buka via run.bat)
function waitForBridge(callback) {
  let called = false;
  let pollTimer = null;
  const invokeOnce = () => {
    if (called) return;
    called = true;
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
    callback();
  };

  if (isPywebviewBridgeReady()) {
    invokeOnce();
    return;
  }

  window.addEventListener('pywebviewready', () => {
    if (isPywebviewBridgeReady()) {
      invokeOnce();
    } else {
      setTimeout(() => {
        if (isPywebviewBridgeReady() || (window.pywebview && window.pywebview.api)) {
          invokeOnce();
        }
      }, 60);
    }
  });

  let attempts = 0;
  pollTimer = setInterval(() => {
    attempts += 1;
    if (isPywebviewBridgeReady()) {
      invokeOnce();
    } else if (attempts >= 150) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }, 100);
}

// Format mata uang Rupiah lengkap (contoh: Rp 1.617.000)
function formatRp(val) {
  const n = Number(val) || 0;
  return 'Rp ' + n.toLocaleString('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 0 });
}

// Format mata uang ringkas untuk titik label grafik (contoh: Rp 1,6 Jt / Rp 450 Rb)
function formatCompactRp(val) {
  const n = Number(val) || 0;
  if (n >= 1000000000) {
    return 'Rp ' + (n / 1000000000).toLocaleString('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + ' M';
  }
  if (n >= 1000000) {
    return 'Rp ' + (n / 1000000).toLocaleString('id-ID', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + ' Jt';
  }
  if (n >= 1000) {
    return 'Rp ' + (n / 1000).toLocaleString('id-ID', { minimumFractionDigits: 0, maximumFractionDigits: 0 }) + ' Rb';
  }
  return 'Rp ' + n.toLocaleString('id-ID');
}

// Format angka desimal/kuantitas (contoh: 1.250)
function formatNum(val) {
  const n = Number(val) || 0;
  return n.toLocaleString('id-ID');
}

// Menampilkan pesan pop-up Toast
function showToast(text, isError = false) {
  const toast = document.getElementById('toast');
  const toastText = document.getElementById('toast-text');
  if (!toast || !toastText) return;
  toastText.textContent = text;
  toast.style.background = isError ? '#DC2626' : '#0F172A';
  toast.style.display = 'flex';
  setTimeout(() => { toast.style.display = 'none'; }, 3500);
}

// Modal peringatan jika file Excel sedang terbuka/dikunci program lain
function showFileLockModal(msg) {
  const modal = document.getElementById('file-lock-modal');
  const msgEl = document.getElementById('file-lock-message');
  if (msgEl && msg) msgEl.textContent = msg;
  if (modal) modal.style.display = 'flex';
}

function closeFileLockModal() {
  const modal = document.getElementById('file-lock-modal');
  if (modal) modal.style.display = 'none';
}

