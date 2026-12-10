/**
 * utils.js - Formatters, Toast Notifications, Bridge Initialization & Modals
 */

// Menunggu inisialisasi API jembatan PyWebView
function waitForBridge(callback) {
  if (window.pywebview && window.pywebview.api) {
    callback();
  } else {
    window.addEventListener('pywebviewready', () => {
      callback();
    });
  }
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

