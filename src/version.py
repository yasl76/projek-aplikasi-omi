"""
Sumber tunggal metadata versi aplikasi Pareto Studio.
Dipakai oleh main.py (hot-patch loader), src/updater.py, src/api.py, build_exe.py, dan build_patch.py.
"""

import re
from typing import Tuple

APP_VERSION = "3.6.2"
BASE_RUNTIME_VERSION = "3.4"
GITHUB_REPO = "yasl76/projek-aplikasi-omi"
APP_RELEASE_NOTES = (
    "Pareto Studio v3.6.2: Pembaruan besar Tab Barang TTN — "
    "(1) Perhitungan Safety Stock & Minimum Stock otomatis berbasis 4 profil masa simpan (Reguler 7 hr, Buah Utuh 5 hr, "
    "Buah Potong 2 hr, serta tier Lambat & Mati dengan invarian 0 < Min < Safety) plus opsi mode Manual, "
    "(2) Klasifikasi status stok akurat: Habis (OOS), Defisit / Cek BPB, Menipis, Tersedia, Kosong Pasif, serta "
    "Jasa/Unlimited otomatis (Es Batu, Air Panas, Top Up E-Money) & override manual 1-klik yang dipisahkan dari KPI fisik, "
    "(3) Kecepatan laku 0.65^k lintas seluruh bulan penuh dengan penjaga outlier median, pembobotan snapshot dinamis + "
    "spike shift, koreksi hari kosong OOS (maks +35%), dan cold-start 4-level barang baru, "
    "(4) Konversi kemasan dus/pack/slop/box otomatis pada Saran Beli (Min/Safety tetap dalam pcs) serta perbaikan salah kategori "
    "(Paletas, Ayam Nanas Sreeya, Protape), dan "
    "(5) Modal detail/override per-SKU & Pengaturan Global TTN (#ttn-stock-rule-modal), urutan Sisa Hari Terpendek, "
    "serta modal pratinjau Ekspor Excel (#ttn-export-preview-modal) dengan isian Qty Belanja "
    "(melengkapi 5 Mode Sorting PB, Sembunyikan BKL Sari Roti, Centang 'Sudah Di-PB', Mode Offline, dan Update 1-Klik GitHub)."
)


def parse_version_tuple(version_str: str) -> Tuple[int, ...]:
    """Mengubah string versi semantik (mis. '3.4.1') menjadi tuple integer (3, 4, 1)."""
    if not version_str:
        return (0, 0, 0)
    nums = [int(x) for x in re.findall(r"\d+", str(version_str))]
    if not nums:
        return (0, 0, 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:4])


def is_version_newer(candidate: str, current: str) -> bool:
    """Mengembalikan True jika candidate > current secara semantik."""
    return parse_version_tuple(candidate) > parse_version_tuple(current)


def is_runtime_compatible(min_base_runtime: str, current_base_runtime: str = BASE_RUNTIME_VERSION) -> bool:
    """Memastikan runtime installer dasar (.exe) memenuhi syarat minimum patch."""
    if not min_base_runtime:
        return True
    return parse_version_tuple(current_base_runtime) >= parse_version_tuple(min_base_runtime)
