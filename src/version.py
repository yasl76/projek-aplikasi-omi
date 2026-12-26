"""
Sumber tunggal metadata versi aplikasi Pareto Studio.
Dipakai oleh main.py (hot-patch loader), src/updater.py, src/api.py, build_exe.py, dan build_patch.py.
"""

import re
from typing import Tuple

APP_VERSION = "3.6.1"
BASE_RUNTIME_VERSION = "3.4"
GITHUB_REPO = "yasl76/projek-aplikasi-omi"
APP_RELEASE_NOTES = (
    "Pareto Studio v3.6.1: (1) 3 Status Stok sederhana di Tab Barang TTN (Tersedia, Menipis, Habis) "
    "dengan 4 kartu KPI ringkas, pill filter Menipis, tombol Pilih Menipis, batas Menipis <= 3 pcs yang "
    "bisa diatur (1-50 pcs) & tersimpan otomatis, serta penandaan warna kuning di modal riwayat & Ekspor Excel TTN, "
    "(2) Fitur Urutkan (Sort By) lengkap di Tab Barang TTN (Status Stok, Omzet Terbesar/Terkecil, Sisa Stok "
    "Terkecil/Terbesar, Terjual Terbanyak/Tersedikit, Kelompok Jenis Barang, Kelas Pareto, Nama A-Z/Z-A) "
    "melalui dropdown maupun klik langsung judul kolom tabel, tersimpan otomatis di SQLite, dan urutan "
    "otomatis ikut terbawa ke Ekspor Excel TTN, serta toolbar Tab TTN 2 baris yang lebih rapi "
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
