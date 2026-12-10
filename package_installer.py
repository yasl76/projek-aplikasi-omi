"""
Packager installer satu-klik Windows untuk Pareto Studio v3.5.
Menghasilkan folder dist/Installer_Package/ dan arsip terverifikasi
dist/Sistem_Pareto_Toko_Installer.zip untuk dipasang di komputer toko.
"""

import argparse
import os
import shutil
import sqlite3
import sys
import time
import zipfile

from src.version import APP_VERSION, GITHUB_REPO


def verify_sqlite_integrity(db_path: str) -> None:
    if not os.path.isfile(db_path) or os.path.getsize(db_path) == 0:
        raise RuntimeError(f"Database SQLite kosong/tidak ditemukan: {db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or str(row[0]).lower() != "ok":
            raise RuntimeError(f"Integritas SQLite gagal ({db_path}): {row}")
    finally:
        conn.close()


def safe_backup_sqlite(src_db: str, dst_db: str) -> None:
    """Salin SQLite secara transaksional aman (Online Backup API + integrity check)."""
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


def _write_windows_batch(path: str, content: str) -> None:
    """Menulis file .bat murni ASCII dengan line ending CRLF agar bebas mojibake di cmd.exe."""
    try:
        content.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError(f"Batch script {os.path.basename(path)} mengandung karakter non-ASCII: {exc}") from exc
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write(normalized)


def create_installer_package(include_db: bool = True, output_zip: str = ""):
    workspace = os.path.dirname(os.path.abspath(__file__))
    dist_app_dir = os.path.join(workspace, "dist", "SistemParetoToko")
    package_dir = os.path.join(workspace, "dist", "Installer_Package")

    # 0. Validasi hasil build PyInstaller terlebih dahulu
    required_build_files = [
        os.path.join(dist_app_dir, "SistemParetoToko.exe"),
        os.path.join(dist_app_dir, "frontend", "index.html"),
        os.path.join(dist_app_dir, "frontend", "css", "tailwind.min.css"),
        os.path.join(dist_app_dir, "assets", "icon.ico"),
    ]
    missing = [p for p in required_build_files if not os.path.isfile(p)]
    if missing:
        print("[ERROR] Hasil build aplikasi belum lengkap / belum ditemukan:")
        for p in missing:
            print(f"        - {p}")
        print("Silakan jalankan build_exe.py terlebih dahulu!")
        sys.exit(1)

    if os.path.exists(package_dir):
        shutil.rmtree(package_dir)
    os.makedirs(package_dir, exist_ok=True)

    # 1. Salin folder aplikasi SistemParetoToko ke dalam paket installer
    target_app_dir = os.path.join(package_dir, "SistemParetoToko")
    print(f"[1/4] Menyalin file aplikasi Pareto Studio v{APP_VERSION} ke paket installer...")
    shutil.copytree(dist_app_dir, target_app_dir)

    # Pastikan database bersih & terverifikasi (atau kosong pada mode --no-db untuk GitHub publik)
    data_dir = os.path.join(target_app_dir, "data")
    os.makedirs(data_dir, exist_ok=True)
    src_db = os.path.join(workspace, "data", "pareto_store.db")
    dist_db = os.path.join(dist_app_dir, "data", "pareto_store.db")
    internal_db = os.path.join(target_app_dir, "_internal", "data", "pareto_store.db")
    target_db = os.path.join(data_dir, "pareto_store.db")

    if not include_db:
        print("[2/4] Mode --no-db aktif: menyiapkan folder data kosong (0 file .db pribadi toko)...")
        for root_d, _, fnames in os.walk(target_app_dir):
            for fn in fnames:
                if fn.lower().endswith((".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3")):
                    os.remove(os.path.join(root_d, fn))
        with open(os.path.join(data_dir, ".gitkeep"), "w", encoding="ascii") as f:
            pass
    else:
        chosen_source_db = None
        for cand in (src_db, dist_db, internal_db):
            if os.path.isfile(cand) and os.path.getsize(cand) > 0:
                chosen_source_db = cand
                break

        if chosen_source_db:
            print("[2/4] Menyalin snapshot bersih database SQLite & cek integritas...")
            safe_backup_sqlite(chosen_source_db, target_db)
            internal_dir = os.path.join(target_app_dir, "_internal")
            if os.path.isdir(internal_dir):
                safe_backup_sqlite(target_db, os.path.join(internal_dir, "data", "pareto_store.db"))
            print(f"      OK — Database siap pakai ({os.path.getsize(target_db):,} bytes, integrity_check=ok).")
        else:
            print("[2/4] Database awal tidak ditemukan; menyiapkan folder data kosong...")
            with open(os.path.join(data_dir, ".gitkeep"), "w", encoding="ascii") as f:
                pass

    # 2. Buat script Setup satu-klik Windows: Setup_Sistem_Pareto.bat (pure ASCII, hardened)
    print(f"[3/4] Membuat Setup_Sistem_Pareto.bat, Uninstall_Sistem_Pareto.bat & Panduan v{APP_VERSION}...")
    setup_bat_content = r'''@echo off
setlocal EnableExtensions
title Setup Installer - Pareto Studio v3.5 (Sistem Analisa Pareto Toko)
color 0B
cls

set "SRC=%~dp0SistemParetoToko"
set "DEST=C:\SistemParetoToko"
set "HAS_EXISTING_DB=0"
set "BACKUP_LOCAL=%DEST%\data\pareto_store_backup_sebelum_update.db"
set "BACKUP_TEMP=%TEMP%\pareto_store_setup_backup.db"

if not exist "%SRC%\SistemParetoToko.exe" (
    cls
    color 0C
    echo ======================================================================
    echo  PERINGATAN: APLIKASI BELUM DIEKSTRAK DARI FILE ZIP!
    echo ======================================================================
    echo.
    echo  Skrip setup tidak dapat dijalankan langsung dari dalam pratinjau ZIP.
    echo.
    echo  Langkah penyelesaian:
    echo  1. Klik kanan file ZIP "Sistem_Pareto_Toko_Installer.zip"
    echo  2. Pilih "Extract All..." - Ekstrak Semua ke folder biasa
    echo  3. Buka folder hasil ekstrak tersebut, lalu jalankan "Setup_Sistem_Pareto.bat"
    echo.
    echo ======================================================================
    pause
    exit /b 1
)

echo ======================================================================
echo           INSTALASI / UPDATE PARETO STUDIO v3.5 (OFFLINE)
echo         Sistem Analisa Pareto, Master MODIS ^& Order PB Toko
echo ======================================================================
echo.
echo  Lokasi pasang : C:\SistemParetoToko
echo  Mode offline  : 100%% Mandiri (tanpa Python, tanpa internet)
echo  Keamanan data : Database toko lama otomatis dicadangkan ^& dipertahankan
echo.
echo  Tekan tombol apa saja untuk memulai instalasi...
pause >nul
echo.

echo [1/5] Memeriksa aplikasi Sistem Pareto Toko yang sedang berjalan...
taskkill /F /IM SistemParetoToko.exe >nul 2>nul
ping -n 2 127.0.0.1 >nul
tasklist /FI "IMAGENAME eq SistemParetoToko.exe" 2>nul | find /I "SistemParetoToko.exe" >nul
if not errorlevel 1 (
    color 0C
    echo.
    echo [GAGAL] Aplikasi SistemParetoToko.exe masih berjalan dan tidak bisa ditutup.
    echo         Tutup aplikasi secara manual, lalu klik kanan Setup_Sistem_Pareto.bat
    echo         dan pilih "Run as administrator".
    echo.
    pause
    exit /b 1
)
echo       OK - Tidak ada proses aplikasi yang mengunci file.

echo [2/5] Memeriksa Microsoft Edge WebView2 Runtime...
set "WV2_FOUND=0"
reg query "HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-F600A7E40384}" /v pv >nul 2>nul
if not errorlevel 1 set "WV2_FOUND=1"
if "%WV2_FOUND%"=="0" (
    reg query "HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-F600A7E40384}" /v pv >nul 2>nul
    if not errorlevel 1 set "WV2_FOUND=1"
)
if "%WV2_FOUND%"=="0" (
    reg query "HKCU\Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-F600A7E40384}" /v pv >nul 2>nul
    if not errorlevel 1 set "WV2_FOUND=1"
)
if "%WV2_FOUND%"=="1" (
    echo       OK - Microsoft Edge WebView2 Runtime sudah terpasang.
) else (
    echo       WebView2 belum terdeteksi. Mencoba memasang otomatis, batas 15 detik...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $f = Join-Path $env:TEMP 'MicrosoftEdgeWebview2Setup.exe'; Invoke-WebRequest -UseBasicParsing -TimeoutSec 15 -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $f; Start-Process $f -ArgumentList '/silent /install' -Wait; exit 0 } catch { exit 1 }" >nul 2>nul
    if not errorlevel 1 (
        echo       OK - WebView2 Runtime berhasil dipasang.
    ) else (
        echo       [CATATAN] Komputer offline / unduhan dilewati. Windows 10/11 terbaru
        echo                 biasanya sudah memiliki WebView2 bawaan.
    )
)

echo [3/5] Menyiapkan direktori C:\SistemParetoToko ^& mengamankan database...
if not exist "%DEST%" mkdir "%DEST%" 2>nul
if not exist "%DEST%\data" mkdir "%DEST%\data" 2>nul

echo test > "%DEST%\._write_test.tmp" 2>nul
if not exist "%DEST%\._write_test.tmp" (
    color 0C
    echo.
    echo ======================================================================
    echo  [GAGAL] AKSES DITOLAK KE C:\SistemParetoToko
    echo ======================================================================
    echo  Akun Windows ini tidak memiliki izin menulis ke drive C:\.
    echo.
    echo  Solusi:
    echo  1. Tutup jendela ini
    echo  2. Klik KANAN pada file "Setup_Sistem_Pareto.bat"
    echo  3. Pilih "Run as administrator" - Jalankan sebagai administrator
    echo ======================================================================
    pause
    exit /b 1
)
del /f /q "%DEST%\._write_test.tmp" >nul 2>nul

if exist "%DEST%\data\pareto_store.db" (
    set "HAS_EXISTING_DB=1"
    attrib -R "%DEST%\data\pareto_store.db" >nul 2>nul
    attrib -R "%BACKUP_LOCAL%" >nul 2>nul
    echo       Database toko lama terdeteksi! Membuat cadangan aman...
    copy /Y "%DEST%\data\pareto_store.db" "%BACKUP_LOCAL%" >nul 2>nul
    if errorlevel 1 (
        color 0C
        echo [GAGAL] Tidak dapat mencadangkan database lama di %DEST%\data\pareto_store.db
        echo         Instalasi dibatalkan demi keamanan data toko.
        pause
        exit /b 1
    )
    copy /Y "%DEST%\data\pareto_store.db" "%BACKUP_TEMP%" >nul 2>nul
    echo       OK - Cadangan database lama tersimpan aman.
)

rem Bersihkan sisa file aplikasi & patch versi lama (folder data TIDAK PERNAH dihapus)
if exist "%DEST%\_internal" rmdir /s /q "%DEST%\_internal" >nul 2>nul
if exist "%DEST%\frontend" rmdir /s /q "%DEST%\frontend" >nul 2>nul
if exist "%DEST%\assets" rmdir /s /q "%DEST%\assets" >nul 2>nul
if exist "%DEST%\app_override" rmdir /s /q "%DEST%\app_override" >nul 2>nul
if exist "%DEST%\SistemParetoToko.exe" del /f /q "%DEST%\SistemParetoToko.exe" >nul 2>nul

if exist "%DEST%\SistemParetoToko.exe" (
    color 0C
    echo.
    echo [GAGAL] File SistemParetoToko.exe lama masih terkunci oleh Windows/Antivirus.
    echo         Jalankan Setup_Sistem_Pareto.bat sebagai Administrator.
    pause
    exit /b 1
)

echo [4/5] Menyalin file aplikasi Pareto Studio v3.5...
xcopy /E /I /Y /R /Q "%SRC%\*" "%DEST%\" >nul
if errorlevel 1 (
    color 0C
    echo.
    echo [GAGAL] Terjadi kesalahan saat menyalin file aplikasi ke %DEST%.
    echo         Pastikan ruang disk cukup dan jalankan sebagai Administrator.
    if "%HAS_EXISTING_DB%"=="1" (
        if exist "%BACKUP_TEMP%" copy /Y "%BACKUP_TEMP%" "%DEST%\data\pareto_store.db" >nul 2>nul
    )
    pause
    exit /b 1
)

if "%HAS_EXISTING_DB%"=="1" (
    echo       Mengembalikan database toko lama - data riwayat toko aman tidak tertimpa...
    attrib -R "%DEST%\data\pareto_store.db" >nul 2>nul
    copy /Y "%BACKUP_LOCAL%" "%DEST%\data\pareto_store.db" >nul 2>nul
    if errorlevel 1 (
        if exist "%BACKUP_TEMP%" copy /Y "%BACKUP_TEMP%" "%DEST%\data\pareto_store.db" >nul 2>nul
    )
    if errorlevel 1 (
        color 0C
        echo [PERINGATAN] Gagal memulihkan otomatis. Cadangan Anda aman di:
        echo              %BACKUP_LOCAL%
        echo              dan %BACKUP_TEMP%
        pause
        exit /b 1
    )
    if exist "%BACKUP_TEMP%" del /f /q "%BACKUP_TEMP%" >nul 2>nul
)

rem Verifikasi file inti pasca-salin
if not exist "%DEST%\SistemParetoToko.exe" (
    color 0C
    echo [GAGAL] File SistemParetoToko.exe tidak ditemukan setelah penyalinan!
    echo         Periksa apakah Windows Defender/Antivirus memblokir file tersebut.
    pause
    exit /b 1
)
if not exist "%DEST%\frontend\css\tailwind.min.css" (
    color 0C
    echo [GAGAL] Aset tampilan offline tailwind.min.css tidak lengkap!
    pause
    exit /b 1
)

rem Hapus blokir Mark-of-the-Web (unduhan Google Drive/WhatsApp) agar DLL pythonnet & WebView2 lancar
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-ChildItem -Path '%DEST%' -Recurse -File -ErrorAction SilentlyContinue | Unblock-File -ErrorAction SilentlyContinue" >nul 2>nul

rem Pastikan folder data, database, dan app_override (In-App Update) memiliki hak tulis penuh
if not exist "%DEST%\app_override" mkdir "%DEST%\app_override" 2>nul
attrib -R "%DEST%\data\pareto_store.db" >nul 2>nul
icacls "%DEST%\data" /grant Users:(OI)(CI)M /T >nul 2>nul
icacls "%DEST%\data" /grant Everyone:(OI)(CI)M /T >nul 2>nul
icacls "%DEST%\app_override" /grant Users:(OI)(CI)M /T >nul 2>nul
icacls "%DEST%\app_override" /grant Everyone:(OI)(CI)M /T >nul 2>nul

echo [5/5] Membuat shortcut resmi di Desktop dan Start Menu...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$desktop = [System.Environment]::GetFolderPath('Desktop'); " ^
  "$s = $ws.CreateShortcut(\"$desktop\Sistem Pareto Toko.lnk\"); " ^
  "$s.TargetPath = 'C:\SistemParetoToko\SistemParetoToko.exe'; " ^
  "$s.WorkingDirectory = 'C:\SistemParetoToko'; " ^
  "$s.IconLocation = 'C:\SistemParetoToko\assets\icon.ico, 0'; " ^
  "$s.Description = 'Pareto Studio v3.5 - Analisa Pareto, Audit Rak MODIS, Order PB Hybrid & In-App Update'; " ^
  "$s.Save();" >nul 2>nul

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$programs = [System.Environment]::GetFolderPath('Programs'); " ^
  "$s = $ws.CreateShortcut(\"$programs\Sistem Pareto Toko.lnk\"); " ^
  "$s.TargetPath = 'C:\SistemParetoToko\SistemParetoToko.exe'; " ^
  "$s.WorkingDirectory = 'C:\SistemParetoToko'; " ^
  "$s.IconLocation = 'C:\SistemParetoToko\assets\icon.ico, 0'; " ^
  "$s.Description = 'Pareto Studio v3.5 - Analisa Pareto, Audit Rak MODIS, Order PB Hybrid & In-App Update'; " ^
  "$s.Save();" >nul 2>nul

cls
color 0A
echo ======================================================================
echo            INSTALASI PARETO STUDIO v3.5 SELESAI DENGAN SUKSES!
echo ======================================================================
echo.
echo  [V] Aplikasi terpasang bersih di : C:\SistemParetoToko
echo  [V] Mode tampilan                : 100%% Offline (tanpa perlu internet)
if "%HAS_EXISTING_DB%"=="1" (
    echo  [V] Database toko lama           : AMAN ^& DIPERTAHANKAN
) else (
    echo  [V] Database awal toko           : SIAP PAKAI
)
echo  [V] Shortcut Desktop             : "Sistem Pareto Toko" sudah dibuat
echo.
echo ======================================================================
echo  Tekan tombol apa saja untuk langsung membuka aplikasi sekarang...
pause >nul
start "" "C:\SistemParetoToko\SistemParetoToko.exe"
exit /b 0
'''
    _write_windows_batch(
        os.path.join(package_dir, "Setup_Sistem_Pareto.bat"),
        setup_bat_content.replace("v3.5", f"v{APP_VERSION}"),
    )

    # 3. Buat script Uninstaller jika sewaktu-waktu ingin dihapus bersih
    uninstall_bat_content = r'''@echo off
setlocal EnableExtensions
title Uninstall Pareto Studio v3.5 (Sistem Pareto Toko)
color 0C
cls
echo ======================================================================
echo           PENGHAPUSAN APLIKASI PARETO STUDIO v3.5 (TOKO)
echo ======================================================================
echo.
echo  PERINGATAN: Ini akan menghapus aplikasi beserta folder C:\SistemParetoToko.
echo  Jika ingin menyimpan data toko, salin dulu file berikut sebelum lanjut:
echo    C:\SistemParetoToko\data\pareto_store.db
echo.
set /p confirm="Apakah Anda yakin ingin menghapus? (Y/N): "
if /i "%confirm%" neq "Y" (
    echo Penghapusan dibatalkan.
    pause
    exit /b 0
)

echo.
echo [1/3] Menutup aplikasi jika masih berjalan...
taskkill /F /IM SistemParetoToko.exe >nul 2>nul
ping -n 2 127.0.0.1 >nul

echo [2/3] Menghapus shortcut Desktop dan Start Menu...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = [System.Environment]::GetFolderPath('Desktop'); Remove-Item \"$d\Sistem Pareto Toko.lnk\" -ErrorAction SilentlyContinue" >nul 2>nul
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = [System.Environment]::GetFolderPath('Programs'); Remove-Item \"$p\Sistem Pareto Toko.lnk\" -ErrorAction SilentlyContinue" >nul 2>nul

echo [3/3] Menghapus file aplikasi di C:\SistemParetoToko...
if exist "C:\SistemParetoToko" rmdir /s /q "C:\SistemParetoToko"

if exist "C:\SistemParetoToko" (
    echo.
    echo [PERINGATAN] Sebagian file di C:\SistemParetoToko belum terhapus.
    echo              Klik kanan "Uninstall_Sistem_Pareto.bat" lalu pilih
    echo              "Run as administrator" untuk menghapus tuntas.
    pause
    exit /b 1
)

echo.
echo ======================================================================
echo  Aplikasi Pareto Studio telah berhasil dihapus bersih dari komputer.
echo ======================================================================
pause
exit /b 0
'''
    _write_windows_batch(
        os.path.join(package_dir, "Uninstall_Sistem_Pareto.bat"),
        uninstall_bat_content.replace("v3.5", f"v{APP_VERSION}"),
    )

    # 4. Buat File PANDUAN_PEMASANGAN.txt (v3.5 lengkap)
    readme_content = """PANDUAN PEMASANGAN PARETO STUDIO v3.5 (SISTEM ANALISA PARETO TOKO)
======================================================================

APAKAH PERLU INSTALL PYTHON ATAU KONEKSI INTERNET?
TIDAK PERLU! Aplikasi ini sudah 100% mandiri (standalone offline-first).
Seluruh mesin analitik dan tampilan sudah terpasang lokal di komputer toko.

CARA PASANG PERTAMA KALI DI KOMPUTER TOKO (CUKUP 1x SEUMUR HIDUP):
1. Salin file "Sistem_Pareto_Toko_Installer.zip" ke Komputer Toko (via Flashdisk / Google Drive / WA).
2. Klik kanan file ZIP tersebut -> Pilih "Extract All..." (Ekstrak Semua) ke folder biasa.
   (PENTING: Jangan menjalankan setup langsung dari dalam pratinjau ZIP).
3. Buka folder hasil ekstrak, lalu klik 2x file: "Setup_Sistem_Pareto.bat"
   - Jika muncul jendela biru Windows SmartScreen: klik "More info" -> "Run anyway".
   - Jika muncul pesan "AKSES DITOLAK": klik KANAN "Setup_Sistem_Pareto.bat" -> "Run as administrator".
4. Tekan tombol apa saja untuk memulai. Jika versi lama sedang terbuka, installer akan menutupnya otomatis.
5. Selesai! Icon "Sistem Pareto Toko" akan langsung siap di Desktop dan aplikasi terbuka otomatis.

CARA UPDATE CEPAT SELANJUTNYA (TANPA UNINSTALL & TANPA SETUP ULANG!):
Mulai versi v3.5.4, untuk pembaruan fitur atau perbaikan bug berikutnya Anda TIDAK PERLU
uninstall atau mengunduh ulang installer penuh:
- Cara Online (1-Klik via GitHub): Buka aplikasi -> klik tombol "Update" di pojok kiri bawah
  sidebar -> klik "Cek Update dari GitHub" -> "Unduh & Pasang" -> klik Restart.
  (Sumber resmi: GitHub Releases """ + GITHUB_REPO + """)
- Cara Offline Manual: Kirim file patch kecil "Pareto_Update_v*.zip" (~250 KB) -> klik "Update" ->
  "Pilih File Update (.zip)" -> pilih file patch -> klik Restart.
- Selesai dalam hitungan detik! Seluruh database toko (Pareto, MODIS, LPP, TTN, checklist PB)
  100% AMAN tak tersentuh, serta dilengkapi Rollback 1-klik & Auto-Rollback anti-crash.

KEAMANAN DATABASE SAAT UPDATE VERSI:
- Instalasi baru (pertama kali): langsung membawa database siap pakai (arsip Pareto Juni-Agustus 2026,
  Master MODIS 29 rak, serta snapshot LPP By Divisi terbaru).
- Update dari versi sebelumnya: database toko Anda di C:\\SistemParetoToko\\data\\pareto_store.db
  OTOMATIS DICADANGKAN & DIPERTAHANKAN (seluruh arsip bulanan, MODIS, LPP, & label Anda tidak akan hilang).

RINGKASAN FITUR UTAMA PARETO STUDIO v3.5:
1. Audit Rak & Planogram MODIS (Pengganti Kesehatan Stok):
   - Evaluasi produktivitas 29 rak MODIS otomatis dari Master MODIS x Pareto Bulanan x LPP (tanpa upload file baru).
   - 4 Kartu KPI, Rapor Rak klik-filter, 3 tombol aksi ringkas (Keluarkan/Obral, Lambat Kelas C, Masukkan ke Rak),
     filter Rak Khusus (YCG/Bakery/Walls/Materai), dan Ekspor Excel 2-sheet siap cetak.
2. Aturan Pareto Smart Duration & Multi-Select Batch Upload:
   - Deteksi otomatis Bulan Penuh (toleransi 3 hari libur), Parsial auto-upgrade, proteksi bulan penuh,
     tolak otomatis file lintas-bulan, serta pilih banyak file bulanan sekaligus (1 klik).
3. In-App 1-Klik Offline Updater (~200 KB Patch + 1-Klik Rollback + Auto-Rollback Anti-Crash):
   - Update fitur/perbaikan bug langsung dari dalam aplikasi tanpa uninstall & tanpa jalankan Setup.bat lagi.
   - Verifikasi SHA-256 setiap file, cek sintaks Python, cek 0-CDN offline, dan proteksi penuh database SQLite.
4. Order PB Indogrosir Berbasis Performa Pareto x LPP (MODIS-First & Instan):
   - Pencarian Instan Client-Side (< 2ms, 0 lag, paginasi 50 baris/halaman setara Analisis Pareto).
   - Kolom khusus Lokasi Rak MODIS (+ fallback Divisi LPP resmi untuk barang Non-MODIS), bebas duplikasi Departemen.
   - Mendukung pencarian multi-kata (mis. "indomie 85"), PLU 7-digit / tanpa nol depan, & kode rak MODIS.
   - 5 Tab Status 100% Akurat & Konsisten: Perlu Order, Habis (OOS), Menipis, Berlebih, & Semua SKU.
   - Perlindungan LPP Awal Bulan (tgl 1-10) & OOS Kelas A/B: barang laris Pareto tetap mendapat rekomendasi
     order berbasis rata-rata Pareto walau angka terjual LPP awal bulan masih 0.
   - Katalog Lengkap 3 Segmen (Pareto + LPP, LPP Only, & Cek LPP untuk barang Pareto yang hilang dari LPP),
     ditambah Banner Petunjuk Pencarian Lintas-Tab 1-klik (Aman/Berlebih, TTN 74, YCG/Non-Ritel).
   - Filter Kelas Pareto (A/B/C/LPP Only/Cek LPP), Rak MODIS (dengan jumlah SKU per rak), 5 Mode Urutkan, & Salin PLU POS.
3. Analisis Pareto Terpadu MODIS-First (10 Kolom):
   - Kolom khusus Lokasi Rak / Jalur (Rak MODIS + Shelfing-Urut, TTN 74 + Jenis Barang, Divisi LPP, atau Floor/Non-MODIS).
   - 1 Dropdown filter terpadu (Semua Rak & Jalur, Produk TTN 74, 29 Rak MODIS, & Non-MODIS / Floor Display).
   - Ringkasan Produktivitas per Rak MODIS (kolapsibel), Sembunyikan Non-Ritel/YCG, Badge OOS LPP, Salin PLU 7-digit, & Ekspor Excel.
4. Dashboard Rekapan Pareto Lintas-Bulan (Chart Point SVG + % MoM + Top 50 / Flop 50 Omset & Qty).
5. Pantauan Stok TTN (Divisi 550 / PLU 74, 10 Jenis Barang persisten) & Kesehatan Stok / Cek Rak MODIS.
6. Validasi Ketat 3 Pintu Upload (Pareto Bulanan, LPP By Divisi / LPP Qty, Master MODIS 29 Rak).
7. Tren Penjualan 12 Bulan dengan grafik interaktif & rekomendasi strategis otomatis.

TROUBLESHOOTING RINGKAS:
- Muncul pesan "File Excel sedang dibuka": Tutup dulu file Excel yang mau diunggah di Microsoft Excel, lalu unggah ulang.
- Gagal saat klik Setup: Klik kanan "Setup_Sistem_Pareto.bat" -> "Run as administrator".
- Ingin menghapus aplikasi: Klik 2x "Uninstall_Sistem_Pareto.bat".
======================================================================
"""
    with open(os.path.join(package_dir, "PANDUAN_PEMASANGAN.txt"), "w", encoding="utf-8", newline="\r\n") as f:
        f.write(readme_content.replace("PARETO STUDIO v3.5", f"PARETO STUDIO v{APP_VERSION}"))

    # 5. Bungkus menjadi file ZIP terkompresi & verifikasi CRC seluruh entri
    zip_output_path = (
        os.path.abspath(output_zip)
        if output_zip
        else os.path.join(workspace, "dist", f"Sistem_Pareto_Toko_Installer_v{APP_VERSION}.zip")
    )
    os.makedirs(os.path.dirname(zip_output_path), exist_ok=True)
    zip_tmp_path = zip_output_path + ".tmp"
    if os.path.exists(zip_tmp_path):
        os.remove(zip_tmp_path)

    print(f"[4/4] Membuat arsip ZIP terkompresi di: {zip_output_path}...")
    file_count = 0
    with zipfile.ZipFile(zip_tmp_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zipf:
        for root, dirs, files in os.walk(package_dir):
            dirs.sort()
            files.sort()
            for d in dirs:
                dir_path = os.path.join(root, d)
                rel_dir = os.path.relpath(dir_path, package_dir)
                zipf.write(dir_path, rel_dir)
            for fname in files:
                abs_path = os.path.join(root, fname)
                rel_path = os.path.relpath(abs_path, package_dir)
                for attempt in range(5):
                    try:
                        zipf.write(abs_path, rel_path)
                        file_count += 1
                        break
                    except OSError:
                        if attempt == 4:
                            raise
                        time.sleep(1)

    # Verifikasi integritas seluruh CRC file di dalam ZIP
    print("      Memverifikasi integritas arsip ZIP (CRC check)...")
    with zipfile.ZipFile(zip_tmp_path, "r") as zcheck:
        bad_entry = zcheck.testzip()
        if bad_entry is not None:
            raise RuntimeError(f"Arsip ZIP korup pada file: {bad_entry}")
        names = set(zcheck.namelist())
        for must_have in (
            "Setup_Sistem_Pareto.bat",
            "Uninstall_Sistem_Pareto.bat",
            "PANDUAN_PEMASANGAN.txt",
            "SistemParetoToko/SistemParetoToko.exe",
            "SistemParetoToko/frontend/index.html",
            "SistemParetoToko/frontend/css/tailwind.min.css",
            "SistemParetoToko/assets/icon.ico",
        ):
            if must_have not in names:
                raise RuntimeError(f"File wajib tidak ditemukan di dalam ZIP: {must_have}")
        if not include_db:
            leaked_dbs = [n for n in names if n.lower().endswith((".db", ".sqlite", ".sqlite3"))]
            if leaked_dbs:
                raise RuntimeError(f"Mode --no-db gagal: file database bocor ke ZIP: {leaked_dbs}")

    os.replace(zip_tmp_path, zip_output_path)

    zip_size_mb = os.path.getsize(zip_output_path) / (1024 * 1024)
    print("=" * 64)
    print(f" PAKET INSTALLER PARETO STUDIO v{APP_VERSION} BERHASIL DIBUAT!")
    print("=" * 64)
    print(f"File Installer ZIP : {zip_output_path}")
    print(f"Total File di ZIP  : {file_count} file (CRC verified: OK)")
    print(f"Database Terbundel : {'YA' if include_db else 'TIDAK (--no-db, aman untuk GitHub publik)'}")
    print(f"Ukuran Download/Zip: +/- {zip_size_mb:.1f} MB")
    print(f"Lokasi Paket       : {package_dir}")
    print("=" * 64)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bungkus build PyInstaller menjadi ZIP Installer Windows.")
    parser.add_argument(
        "--no-db",
        action="store_true",
        help="Jangan sertakan database .db pribadi toko ke dalam ZIP installer (aman untuk GitHub publik).",
    )
    parser.add_argument(
        "--output",
        default="",
        help="Path kustom file output .zip installer.",
    )
    args = parser.parse_args()
    create_installer_package(include_db=not args.no_db, output_zip=args.output)
