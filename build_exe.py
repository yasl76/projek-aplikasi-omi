"""
Build script untuk mengompilasi Pareto Studio v3.5 (arsitektur v3.0 offline-first)
menjadi aplikasi Windows standalone (.exe) menggunakan PyInstaller.
"""

import argparse
import os
import re
import shutil
import sqlite3
import subprocess
import sys

from src.version import APP_VERSION


REQUIRED_FRONTEND_JS = (
    "app.js",
    "dashboard.js",
    "pareto.js",
    "pb.js",
    "periods.js",
    "planogram.js",
    "trend.js",
    "ttn.js",
    "utils.js",
)

REQUIRED_FRONTEND_CSS = (
    "tailwind.min.css",
    "style.css",
    "base.css",
    "components.css",
    "views.css",
    "responsive.css",
)

FORBIDDEN_EXTERNAL_URL_PATTERN = re.compile(
    r"(https?://(?!www\.w3\.org/)|//cdn\.|cdn\.tailwindcss\.com|fonts\.googleapis\.com|unpkg\.com|jsdelivr\.net)",
    re.IGNORECASE,
)


def verify_sqlite_integrity(db_path: str) -> None:
    """Memastikan file SQLite valid dan lolos PRAGMA integrity_check."""
    if not os.path.isfile(db_path) or os.path.getsize(db_path) == 0:
        raise RuntimeError(f"Database SQLite kosong atau tidak ditemukan: {db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise RuntimeError(f"Integritas SQLite gagal ({db_path}): {row}")
    finally:
        conn.close()


def safe_backup_sqlite(src_db: str, dst_db: str) -> None:
    """
    Menyalin database SQLite secara aman menggunakan SQLite Online Backup API
    agar tidak rusak meskipun database sedang dibuka oleh aplikasi lain.
    """
    os.makedirs(os.path.dirname(dst_db), exist_ok=True)
    tmp_dst = dst_db + ".tmp"
    if os.path.exists(tmp_dst):
        os.remove(tmp_dst)

    src_conn = None
    dst_conn = None
    try:
        try:
            src_conn = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=30.0)
        except sqlite3.Error:
            src_conn = sqlite3.connect(src_db, timeout=30.0)
        dst_conn = sqlite3.connect(tmp_dst, timeout=30.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    verify_sqlite_integrity(tmp_dst)
    os.replace(tmp_dst, dst_db)


def verify_offline_frontend_assets(frontend_dir: str) -> None:
    """Memverifikasi seluruh aset frontend v3.1 lengkap dan 100% offline (tanpa CDN)."""
    index_html_path = os.path.join(frontend_dir, "index.html")
    tailwind_css_path = os.path.join(frontend_dir, "css", "tailwind.min.css")

    if not os.path.isfile(index_html_path):
        raise FileNotFoundError(f"Aset frontend wajib tidak ditemukan: {index_html_path}")

    for css_name in REQUIRED_FRONTEND_CSS:
        css_path = os.path.join(frontend_dir, "css", css_name)
        if not os.path.isfile(css_path):
            raise FileNotFoundError(f"File CSS frontend wajib tidak ditemukan: {css_path}")
        if os.path.getsize(css_path) == 0:
            raise RuntimeError(f"File CSS frontend kosong: {css_path}")

    if os.path.getsize(tailwind_css_path) < 2048:
        raise RuntimeError(
            f"File CSS offline terlalu kecil ({os.path.getsize(tailwind_css_path)} bytes): {tailwind_css_path}"
        )

    with open(tailwind_css_path, "r", encoding="utf-8") as f:
        tw_content = f.read()
    if "@tailwind base" in tw_content or "@tailwind utilities" in tw_content:
        raise RuntimeError("frontend/css/tailwind.min.css belum dikompilasi (masih berisi directive @tailwind).")

    for js_name in REQUIRED_FRONTEND_JS:
        js_path = os.path.join(frontend_dir, "js", js_name)
        if not os.path.isfile(js_path):
            raise FileNotFoundError(f"File JS frontend wajib tidak ditemukan: {js_path}")

    for root, _, files in os.walk(frontend_dir):
        for fname in files:
            if not fname.lower().endswith((".html", ".css", ".js")):
                continue
            fpath = os.path.join(root, fname)
            with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                content = f.read()
            match = FORBIDDEN_EXTERNAL_URL_PATTERN.search(content)
            if match:
                raise RuntimeError(
                    f"URL eksternal terdeteksi di {fpath}: {match.group(0)} (harus 100% offline!)"
                )


def build(include_db: bool = True):
    print("=" * 64)
    print(f" Memulai Proses Kompilasi Pareto Studio v{APP_VERSION}")
    print(" (100% Offline Desktop WebView2 — Windows Standalone Build)")
    print("=" * 64)

    workspace = os.path.dirname(os.path.abspath(__file__))
    python_exe = sys.executable

    # 1. Pastikan icon sudah ada
    icon_path = os.path.join(workspace, "assets", "icon.ico")
    if not os.path.exists(icon_path):
        from create_icon import create_store_icon
        create_store_icon(icon_path)

    # 2. Verifikasi aset frontend & CSS Tailwind offline (tailwind.min.css)
    frontend_dir = os.path.join(workspace, "frontend")
    print("[1/4] Memverifikasi aset frontend & Tailwind CSS offline...")
    try:
        verify_offline_frontend_assets(frontend_dir)
    except Exception as exc:
        print(f"[ERROR] Verifikasi frontend gagal: {exc}")
        sys.exit(1)
    print(
        f"      OK — frontend/index.html, {len(REQUIRED_FRONTEND_CSS)} file CSS offline, "
        f"dan {len(REQUIRED_FRONTEND_JS)} modul JS siap (0 CDN)."
    )

    # 3. Siapkan salinan aman database SQLite di folder staging (anti-korupsi walau app aktif)
    src_db = os.path.join(workspace, "data", "pareto_store.db")
    staging_db_dir = os.path.join(workspace, "build", "staging_db")
    staging_db = os.path.join(staging_db_dir, "pareto_store.db")
    has_bundled_db = False

    print("[2/4] Menyiapkan snapshot bersih database SQLite...")
    if not include_db:
        print("      [INFO] Mode --no-db aktif: tidak membundel data/pareto_store.db (aman untuk publikasi GitHub).")
        if os.path.exists(staging_db):
            os.remove(staging_db)
    elif os.path.isfile(src_db) and os.path.getsize(src_db) > 0:
        try:
            safe_backup_sqlite(src_db, staging_db)
            has_bundled_db = True
            print(f"      OK — Snapshot database terverifikasi ({os.path.getsize(staging_db):,} bytes).")
        except Exception as exc:
            print(f"[ERROR] Gagal membuat snapshot bersih database: {exc}")
            sys.exit(1)
    else:
        print("      [INFO] data/pareto_store.db belum ditemukan, aplikasi akan membuat DB baru saat pertama dibuka.")

    # 4. Jalankan PyInstaller (onedir + noconsole + lengkap seluruh modul)
    pyinstaller_cmd = [
        python_exe, "-m", "PyInstaller",
        "--name=SistemParetoToko",
        "--noconsole",
        "--onedir",
        f"--icon={icon_path}",
        "--add-data=frontend;frontend",
        "--add-data=assets;assets",
    ]
    if has_bundled_db:
        pyinstaller_cmd.append(f"--add-data={staging_db};data")

    pyinstaller_cmd.extend([
        "--collect-all=pywebview",
        "--collect-all=clr_loader",
        "--collect-all=pythonnet",
        "--collect-all=bottle",
        "--collect-data=certifi",
        "--hidden-import=certifi",
        "--hidden-import=webview",
        "--hidden-import=pandas",
        "--hidden-import=numpy",
        "--hidden-import=openpyxl",
        "--hidden-import=xlrd",
        "--hidden-import=bottle",
        "--hidden-import=sqlite3",
        "--hidden-import=html.parser",
        "--hidden-import=src.api",
        "--hidden-import=src.api_modules",
        "--hidden-import=src.api_modules.dialogs",
        "--hidden-import=src.api_modules.pareto_api",
        "--hidden-import=src.api_modules.pb_api",
        "--hidden-import=src.api_modules.planogram_api",
        "--hidden-import=src.api_modules.trend_api",
        "--hidden-import=src.api_modules.ttn_api",
        "--hidden-import=src.category_engine",
        "--hidden-import=src.database",
        "--hidden-import=src.db",
        "--hidden-import=src.db.categories",
        "--hidden-import=src.db.connection",
        "--hidden-import=src.db.lpp_snapshots",
        "--hidden-import=src.db.modis",
        "--hidden-import=src.db.pb_sessions",
        "--hidden-import=src.db.periods",
        "--hidden-import=src.db.ttn",
        "--hidden-import=src.pareto_engine",
        "--hidden-import=src.parser",
        "--hidden-import=src.parsers",
        "--hidden-import=src.parsers.io_utils",
        "--hidden-import=src.parsers.lpp_parser",
        "--hidden-import=src.parsers.modis_parser",
        "--hidden-import=src.parsers.pareto_parser",
        "--hidden-import=src.pb_engine",
        "--hidden-import=src.pb",
        "--hidden-import=src.pb.exporter",
        "--hidden-import=src.pb.recommender",
        "--hidden-import=src.pb.stock_health",
        "--hidden-import=src.planogram_engine",
        "--hidden-import=src.recap_engine",
        "--hidden-import=src.recommendation_engine",
        "--hidden-import=src.updater",
        "--hidden-import=src.version",
        "--clean",
        "--noconfirm",
        "main.py",
    ])

    print("[3/4] Menjalankan PyInstaller...")
    res = subprocess.run(pyinstaller_cmd, cwd=workspace)
    if res.returncode != 0:
        print("\n[ERROR] Kompilasi PyInstaller gagal!")
        sys.exit(1)

    dist_dir = os.path.join(workspace, "dist", "SistemParetoToko")
    exe_path = os.path.join(dist_dir, "SistemParetoToko.exe")
    if not os.path.isfile(exe_path):
        print(f"\n[ERROR] File executable tidak ditemukan setelah build: {exe_path}")
        sys.exit(1)

    # 5. Salin database bersih, assets, dan frontend ke root dist_dir agar mandiri
    print("[4/4] Menyalin aset pendamping & memverifikasi hasil build...")
    dist_data = os.path.join(dist_dir, "data")
    os.makedirs(dist_data, exist_ok=True)
    if has_bundled_db:
        dist_db = os.path.join(dist_data, "pareto_store.db")
        safe_backup_sqlite(staging_db, dist_db)
        internal_db = os.path.join(dist_dir, "_internal", "data", "pareto_store.db")
        if os.path.isdir(os.path.join(dist_dir, "_internal")):
            safe_backup_sqlite(staging_db, internal_db)
    else:
        # Pastikan tidak ada sisa file .db pada mode --no-db
        for stale_db in (
            os.path.join(dist_data, "pareto_store.db"),
            os.path.join(dist_dir, "_internal", "data", "pareto_store.db"),
        ):
            if os.path.isfile(stale_db):
                os.remove(stale_db)

    target_assets = os.path.join(dist_dir, "assets")
    if os.path.exists(target_assets):
        shutil.rmtree(target_assets)
    shutil.copytree(os.path.join(workspace, "assets"), target_assets)

    target_frontend = os.path.join(dist_dir, "frontend")
    if os.path.exists(target_frontend):
        shutil.rmtree(target_frontend)
    shutil.copytree(frontend_dir, target_frontend)

    # Verifikasi akhir hasil build (root & _internal)
    verify_offline_frontend_assets(target_frontend)
    internal_frontend = os.path.join(dist_dir, "_internal", "frontend")
    if os.path.isdir(internal_frontend):
        verify_offline_frontend_assets(internal_frontend)

    if has_bundled_db:
        verify_sqlite_integrity(os.path.join(dist_data, "pareto_store.db"))
        internal_db = os.path.join(dist_dir, "_internal", "data", "pareto_store.db")
        if os.path.isfile(internal_db):
            verify_sqlite_integrity(internal_db)

    if not os.path.isfile(os.path.join(target_assets, "icon.ico")):
        print("[ERROR] assets/icon.ico hilang di hasil build!")
        sys.exit(1)

    # Hitung total ukuran
    total_size_bytes = 0
    for root, _, files in os.walk(dist_dir):
        for fname in files:
            total_size_bytes += os.path.getsize(os.path.join(root, fname))

    total_mb = total_size_bytes / (1024 * 1024)
    print("\n[BERHASIL] Kompilasi & verifikasi build selesai tanpa error!")
    print(f"Lokasi Hasil Build: {dist_dir}")
    print(f"Ukuran Terpasang  : +/- {total_mb:.1f} MB")
    print("=" * 64)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Kompilasi Pareto Studio menjadi Windows .exe standalone.")
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Jangan membundel data/pareto_store.db ke dalam build (wajib untuk rilis publik GitHub).",
    )
    args = parser.parse_args()
    build(include_db=not args.no_db)
