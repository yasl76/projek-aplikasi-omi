# Catatan Perubahan (Changelog) — Pareto Studio

Semua perubahan penting pada proyek **Pareto Studio** didokumentasikan di file ini dalam Bahasa Indonesia secara kronologis dari versi terbaru ke versi sebelumnya.

---

## [3.5.4] — 2026-12-10

Perbaikan koneksi HTTPS saat mengecek & mengunduh update dari GitHub Releases di komputer toko Windows.

### Diperbaiki
- **Verifikasi Sertifikat SSL HTTPS GitHub (`src/updater.py` & `build_exe.py`):**
  - Mengatasi error `ssl.SSLCertVerificationError: unable to get issuer certificate` di Windows/PyInstaller dengan menambahkan `_build_github_ssl_context()` yang menggabungkan store sertifikat sistem Windows sekaligus bundle root CA Mozilla (`certifi`).
  - Memisahkan pelaporan error sertifikat SSL (`ssl_error: True`) dari error jaringan offline agar diagnosa lebih akurat dan informatif dalam Bahasa Indonesia.
  - Memastikan `build_exe.py` selalu menyertakan data sertifikat `certifi` (`--collect-data=certifi`, `--hidden-import=certifi`).

---

## [3.5.3] — 2026-12-10

Penambahan fitur **Update Langsung dari GitHub Releases (On-Demand)** dan pipeline otomatis **GitHub Actions Auto-Release** sehingga setiap pembaruan ke depan dapat langsung dicek, diunduh, diverifikasi, dan dipasang dari dalam aplikasi toko dalam 1 klik — sambil tetap mempertahankan mode kerja harian 100% offline.

### Ditambahkan (Fitur Baru)
- **Mesin Update Langsung dari GitHub (`src/updater.py` & `src/version.py`):**
  - Menambahkan sumber repository resmi `GITHUB_REPO = "yasl76/projek-aplikasi-omi"`.
  - Menambahkan fungsi `check_github_update()` dan `download_and_apply_github_update()` berbasis pustaka standar Python (tanpa dependensi baru, tidak menyentuh jaringan saat startup).
  - **Keamanan Berlapis:** Whitelist HTTPS ketat hanya untuk domain resmi GitHub (`api.github.com`, `github.com`, `*.githubusercontent.com`) termasuk pada setiap redirect HTTP, batas ukuran aman 25 MB, verifikasi digest SHA-256 aset ZIP (jika tersedia), verifikasi kecocokan versi manifest, lalu melewati seluruh validasi `apply_patch_zip()` (CRC, SHA-256 setiap file, `py_compile`, 0-CDN, atomic swap `active/` ↔ `prev/`, dan Anti-Brick Auto-Rollback) tanpa menyentuh `data/pareto_store.db`.
  - Pesan status & error berbahasa Indonesia yang ramah ketika komputer toko sedang offline, belum ada rilis, atau batas API penuh.
- **Endpoint API & Kontrol UI Modal Update (`src/api_modules/dialogs.py`, `frontend/index.html`, `frontend/js/app.js`):**
  - Menambahkan 2 endpoint `JsApi` baru: `check_github_update()` dan `install_github_update(download_url, expected_version, expected_sha256)`.
  - Menambahkan panel **Update Langsung dari GitHub Releases (Opsional)** di modal Update Aplikasi lengkap dengan tombol **🔍 Cek Update dari GitHub**, pratinjau catatan rilis, dan tombol **⬇️ Unduh & Pasang vX.Y.Z** (opsi **📂 Pilih File Update (.zip)** offline tetap tersedia).
  - Tetap **0 URL eksternal/CDN** di seluruh folder `frontend/`.
- **Workflow Rilis Otomatis GitHub Actions (`.github/workflows/release-patch.yml`):**
  - Otomatis membangun dan memvalidasi `dist/Pareto_Update_vX.Y.Z.zip` serta mempublikasikan **GitHub Release** berbahasa Indonesia (diambil dari `CHANGELOG.md` + SHA-256) setiap kali tag versi `v*.*.*` di-push ke GitHub.
- **Suite Pengujian v3.5.3 (`tests/test_v353_github_updater.py`):**
  - Menguji whitelist domain HTTPS, skenario update tersedia/terbaru/offline/404, guard SHA-256 & mismatch versi, pemasangan nyata patch ZIP + rollback + DB steril, parity Facade `JsApi`, Node.js VM UI, dan validasi workflow Actions.

---

## [3.5.2] — 2026-12-10

Rilis pembaruan operasional toko (**Centang "Sudah Di-PB"**) sekaligus **pemecahan modular besar-besaran (*Zero-Break Facade Pattern*)** agar basis kode tetap ramping, mudah dirawat, dan 100% kompatibel dengan patch offline 1-klik dari installer dasar `v3.4`.

### Ditambahkan (Fitur Baru)
- **Centang "Sudah Di-PB" pada Menu Order PB Indogrosir:**
  - Menambahkan tabel SQLite baru `pb_checked_items` (+ indeks `idx_pb_checked_session`) di `src/db/connection.py` dan fungsi CRUD di `src/db/pb_sessions.py` (`get_pb_checked_items`, `set_pb_checked_item`, `reset_pb_checked_items`).
  - Menambahkan 3 endpoint baru di `JsApi` (`src/api_modules/pb_api.py`) serta menyertakan `session_key` (`session:<id>` atau `period:<id>`) dan peta `checked_items` dalam respon `get_pb_data()`.
  - **Auto-Centang saat Copy PLU:** Menekan tombol **`📋 Copy`** (`copySinglePbPlu` di `frontend/js/pb.js`) menyalin PLU 7-digit ke clipboard sekaligus otomatis menandai baris sebagai sudah di-PB secara optimistik.
  - **Indikator & Kontrol Progres Live:** Menambahkan penanda visual baris hijau lembut (`.pb-row-checked`), badge progres **`✅ Sudah Di-PB: X / Y`** (`#pb-checked-progress`), checkbox filter **`Sembunyikan Sudah Di-PB`** (`#pb-hide-checked`), dan tombol **`Reset Centang`** (`#btn-reset-pb-checked`).
  - **Isolasi Sesi LPP:** Status centang tersimpan permanen lintas pindah tab & restart aplikasi, lalu otomatis mulai bersih dari `0` setiap kali staf mengunggah file LPP baru.
- **Indikator Mode Offline di Sidebar:**
  - Mengganti label `Terkoneksi` di pojok kiri bawah sidebar (`frontend/index.html`) menjadi **`Mode Offline (DB Lokal)`** (`#sidebar-offline-label`) dengan tooltip lokasi jalur file SQLite aktif melalui endpoint baru `get_db_info()` dan `get_app_update_info()`.
- **Dokumentasi Arsitektur Modular:**
  - Menambahkan `docs/ARSITEKTUR_MODUL.md` berisi peta folder lengkap, tabel perbandingan ukuran modul sebelum/sesudah refactor, diagram alur data Mermaid, penjelasan pola *Zero-Break Facade*, mekanisme hot-patch sub-package, dan panduan menambah fitur baru.
- **Suite Pengujian v3.5.2 & Bukti Live Hot-Patch:**
  - Menambahkan `tests/test_v352_modular_and_pb_checklist.py` yang menguji parity 49 metode `JsApi`, persistensi `pb_checked_items`, simulasi perilaku UI lewat Node.js VM, bebas CDN, serta **pembuktian nyata (non-mock) `_OverrideSrcMetaFinder`** memuat sub-package bersarang langsung dari `Pareto_Update_v3.5.2.zip` + rollback bersih ke `v3.5.1`.

### Diubah (Refactor Modular *Zero-Break Facade*)
- **Database (`src/database.py` → `src/db/*`):** Memecah file monolitik `3.696` baris menjadi Facade tipis (`113` baris) + 7 modul domain (`connection.py`, `periods.py`, `ttn.py`, `lpp_snapshots.py`, `categories.py`, `pb_sessions.py`, `modis.py`) dengan sinkronisasi penuh terhadap monkey-patch tes lama.
- **API Bridge (`src/api.py` → `src/api_modules/*`):** Memecah `3.155` baris menjadi Facade `JsApi` (`97` baris) yang menggabungkan 6 mixin (`dialogs.py`, `pareto_api.py`, `pb_api.py`, `ttn_api.py`, `planogram_api.py`, `trend_api.py`).
- **Parser Excel (`src/parser.py` → `src/parsers/*`):** Memecah `1.825` baris menjadi Facade (`68` baris) + 4 modul (`io_utils.py`, `pareto_parser.py`, `lpp_parser.py`, `modis_parser.py`).
- **Mesin Order PB (`src/pb_engine.py` → `src/pb/*`):** Memecah `1.397` baris menjadi Facade (`59` baris) + 3 modul (`stock_health.py`, `recommender.py`, `exporter.py`).
- **Stylesheet CSS (`frontend/css/style.css` → 4 modul CSS):** Memecah `1.026` baris menjadi `base.css`, `components.css`, `views.css`, dan `responsive.css` (dengan `style.css` dipertahankan sebagai Facade `@import` 4 baris).
- **Frontend Planogram (`frontend/js/planogram.js`):** Mengekstrak seluruh logika sub-tab **Audit Rak & Planogram MODIS** (`410` baris) keluar dari `frontend/js/pb.js` agar terpisah rapi dan mandiri.
- **Kompatibilitas Build & Patch:** Memperbarui `build_exe.py` (hidden-imports sub-package baru & validasi `planogram.js` + 6 file CSS lokal) serta menaikkan `APP_VERSION` & `BASE_APP_VERSION` ke `3.5.2` sambil tetap menjaga `BASE_RUNTIME_VERSION = "3.4"`.

---

## [3.5.1] — 2026-12-08

Pembaruan akurasi perhitungan stok pengaman Order PB untuk barang *fast-moving* bervolume tinggi, penyaringan barang kirim langsung (BKL), perbaikan 3 bug laporan toko, dan penambahan tombol Refresh global.

### Ditambahkan
- **Rumus Order PB Dual-Axis (Omzet × Kecepatan Unit Harian):** Menyeimbangkan kebutuhan stok pengaman (*safety stock* & *minimum stock*) tidak hanya dari kelas omzet Pareto, tetapi juga dari kecepatan penjualan unit harian (*quantity velocity*) sehingga barang cepat habis seperti air mineral dan mie instan tidak mudah kehabisan stok.
- **Badge Kecepatan Jual:** Menampilkan penanda **`🔥 Super Fast`** dan **`⚡ Fast Qty`** pada kartu/tabel rekomendasi Order PB.
- **Filter Barang BKL (Barang Kirim Langsung):** Menyaring barang kiriman langsung supplier (seperti Mr. Bread, Wall's, Yakult, Arnon) agar tidak bercampur dengan order Indogrosir utama (dengan opsi toggle `include_bkl`).
- **Tombol Refresh Global (`#btn-refresh-app`):** Menambahkan tombol muat ulang tampilan aktif di header kanan atas dengan animasi putar halus agar staf dapat menyegarkan data kapan saja tanpa menutup aplikasi.

### Diperbaiki
- **Bug Parser LPP By Divisi (Pergeseran Kolom):** Deteksi kolom dinamis (kolom 21 vs kolom 22) agar nilai stok LPP tetap akurat pada variasi format file dari POS toko.
- **Bug Parser Pareto (Fallback Harga Satuan & `LPP_QTY`):** Menangani file laporan Pareto yang memiliki variasi posisi kolom `LPP_QTY` dan nilai harga satuan kosong/nol dengan fallback perhitungan yang aman.
- **Stabilisasi Kalibrasi Awal Bulan:** Menjaga estimasi rata-rata penjualan harian saat periode berjalan masih di awal bulan (*early-month calibration*).

---

## [3.5.0] — 2026-11-xx

Penambahan fitur Audit Rak & Planogram MODIS, penyempurnaan deteksi periode cerdas, dan penyederhanaan antarmuka layar toko (`1366×768`).

### Ditambahkan
- **Audit Rak & Planogram MODIS:**
  - Menambahkan `src/planogram_engine.py` dan parser Master MODIS (`parse_modis_excel`) untuk membaca penempatan 29 rak dan penanda `Detail Modis :`.
  - Menyajikan rapor kesehatan rak, identifikasi barang *dead stock* di rak, barang laris tanpa lokasi rak, dan ekspor laporan Audit Rak ke Excel.
- **Periode Cerdas & Rekap Multi-Periode:** Klasifikasi otomatis rentang tanggal laporan (bulanan, mingguan, harian) dan pencocokan periode aktif tanpa tumpang tindih.
- **Panduan Pengguna Resmi:** Menambahkan dokumen panduan operasional (`docs/Panduan_Pareto_Studio_v3.5.pdf`, `.docx`, `.pptx`).

### Diubah
- **Penyederhanaan Antarmuka (UI Declutter M3):** Memadatkan tabel Order PB menjadi tepat 9 kolom agar nyaman di layar kasir/admin toko tanpa *horizontal overflow*, serta merapikan banner Top/Flop dan tata letak responsif.

---

## [3.4.0] — 2026-11-xx

Pengenalan mekanisme pembaruan aplikasi 1-klik offline tanpa perlu membangun ulang atau memasang ulang installer `.exe`.

### Ditambahkan
- **Sistem Hot-Patch Offline (`src/updater.py`, `build_patch.py`, `main.py`):**
  - Menambahkan `_OverrideSrcMetaFinder` di `main.py` untuk memuat modul Python & aset frontend terbaru dari direktori `app_override/active/` di atas runtime `.exe` dasar (`BASE_RUNTIME_VERSION = "3.4"`).
  - Menambahkan atomic swap `active/` ↔ `prev/` dan fitur **Anti-Brick Auto-Rollback** (`pending_boot.json`) yang otomatis memulihkan versi sebelumnya bila pembaruan gagal dijalankan.
  - Database `data/pareto_store.db` terisolasi penuh dan tidak pernah tertimpa saat proses update maupun rollback.

---

## [3.3.0] — 2026-10-xx

### Ditambahkan
- **Pemantauan Stok Barang TTN:** Menambahkan alur impor harian LPP/Pareto untuk memantau pergerakan dan klasifikasi status stok barang TTN (Habis, Kritis, Menipis, Aman, Overstock) beserta ekspor Excel.
- **Snapshot LPP Terpisah:** Menyimpan snapshot stok LPP harian ke database lokal agar status stok *live* dapat dibandingkan antar hari tanpa merusak data laporan penjualan bulanan.

---

## [3.2.0] — 2026-10-xx

### Ditambahkan
- **Order PB Hybrid (Pareto + LPP Harian):** Menggabungkan rata-rata penjualan Pareto historis dengan posisi stok *live* dari LPP By Divisi untuk menghasilkan saran jumlah order yang akurat.
- **Estimasi Kemasan Indogrosir & Ekspor Praktis:** Perhitungan estimasi dus/slop/karton, fitur salin PLU cepat, ekspor daftar Order PB ke Excel, serta ringkasan teks siap kirim ke WhatsApp.
- **Pencarian Tren Tahunan & Kategori Kustom:** Menyimpan pemetaan kategori ritel kustom per PLU (`src/category_engine.py`) dan pencarian tren penjualan lintas tahun.

---

## [3.0.0] — 2026-10-xx

### Diubah (Migrasi Arsitektur Desktop)
- **Migrasi ke PyWebView 100% Offline:** Menggantikan antarmuka lama berbasis Tkinter (`src/app.py`) dengan aplikasi desktop modern berbasis **PyWebView + HTML/CSS/Tailwind Lokal + JavaScript murni** tanpa dependensi CDN internet.
- **Jembatan API Python-JS (`src/api.py`):** Menyediakan `JsApi` terpadu untuk dialog pilih/simpan file native Windows, pemrosesan Excel, penyimpanan SQLite, dan generasi laporan.
- **Paket Installer & Utilitas Windows:** Menambahkan `build_exe.py`, `package_installer.py`, `create_icon.py`, `install_dependencies.bat`, dan `run.bat`.
