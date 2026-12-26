"""
Sumber tunggal metadata versi aplikasi Pareto Studio.
Dipakai oleh main.py (hot-patch loader), src/updater.py, src/api.py, build_exe.py, dan build_patch.py.
"""

import re
from typing import Tuple

APP_VERSION = "3.6.0"
BASE_RUNTIME_VERSION = "3.4"
GITHUB_REPO = "yasl76/projek-aplikasi-omi"
APP_RELEASE_NOTES = (
    "Pareto Studio v3.6.0: (1) 5 Mode Sorting PB Fleksibel dengan default Pajangan Kosong Dulu "
    "yang memprioritaskan rak fast moving (Cooler 3 Pintu, Mie Instan, Rokok, Minuman, Cooler Perishable) "
    "di atas rumus PB v3.6.0 yang aman (HPP murni, anti-expired, clamp stok minus, smart pack), "
    "(2) Tampilan Tab Order PB & TTN lebih simpel & ramah staf awam komputer + popover 'Kenapa segini?' "
    "& Pengaturan Pemilik, (3) Fitur 'Sembunyikan Barang BKL (Sari Roti)' di Tab TTN dengan override 1-klik "
    "permanen yang tersinkron ke KPI & Ekspor Excel, serta perbaikan buka cepat run.bat "
    "(melengkapi fitur Centang 'Sudah Di-PB', Mode Offline, dan Update 1-Klik GitHub)."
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
