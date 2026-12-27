# Catatan Perubahan (Changelog) — Pareto Studio

Semua perubahan penting pada proyek **Pareto Studio** didokumentasikan di file ini dalam Bahasa Indonesia secara kronologis dari versi terbaru ke versi sebelumnya.

---

## [3.6.2] — 2026-12-27

Pembaruan menyeluruh mesin stok **Tab Barang TTN (Titan / Grosir 74)**: perhitungan **Safety Stock & Minimum Stock dinamis**, klasifikasi status **OOS / Defisit (Cek BPB) / Menipis / Tersedia / Kosong Pasif / Jasa (Unlimited)**, kecepatan laku lintas seluruh bulan penuh (`0.65^k`) + *cold-start* 4-level barang baru, konversi kemasan pada **Saran Beli**, modal detail/override, serta **modal pratinjau Ekspor Excel** sebelum mengunduh `.xlsx`.

### Ditambahkan (Fitur Baru)
- **4 Profil Masa Simpan & Klasifikasi Status TTN (`src/category_engine.py`, `src/db/categories.py`, `src/db/connection.py`, `src/db/ttn.py`):**
  - Menambahkan `classify_ttn_shelf_profile()` untuk membedakan profil **Reguler** (`min = lead + 1` = 3 hr, `safety = 7` hr), **Buah Utuh** (`min = 2` hr, `safety = 5` hr), **Buah Potong** (`min = 1` hr, `safety = 2` hr), dan **Jasa** (`0/0`), serta tier kecepatan **Aktif / Lambat / Mati** yang menjaga invarian ketat `0 < min_stock < safety_stock` pada semua barang fisik aktif.
  - Menambahkan deteksi otomatis barang **Jasa (Unlimited)** (`is_ttn_service_item()`: Es Batu, Air Panas, Top Up E-Money) beserta kolom SQLite `custom_product_categories.is_ttn_service` dan tombol **override manual 1-klik (`♾️ Jasa` / `+ Jasa`)**. Barang Jasa selalu dipisahkan dari metrik KPI fisik.
  - Memperluas status stok menjadi **Habis (OOS)**, **Defisit (`⚠️ Cek BPB` untuk stok minus)**, **Menipis**, **Tersedia**, **Kosong Pasif** (stok 0 pada barang mati, tidak memicu alarm OOS), dan **♾️ Jasa (Unlimited)**, dilengkapi saklar mode **`🎯 Otomatis (Min/Aman)`** ↔ **`✏️ Manual (≤ X pcs)`**.
- **Kecepatan Laku `0.65^k` Lintas Bulan, *Cold-Start* 4-Level, & Konversi Kemasan (`src/db/ttn.py`, `src/category_engine.py`, `src/db/pb_settings.py`):**
  - Menghitung `Laku/Hari` dari **seluruh periode `MONTHLY_FULL`** dengan peluruhan bobot `0.65^k`, penjaga *outlier* median (`> 2.5×` dipangkas ke `2.0×`), pembobotan hari *snapshot* dinamis + *spike shift* (`75/25` bila hari ≥ 7 dan `mtd > 1.5× hist`), serta koreksi hari kosong OOS (dibatasi maksimal `+35%`).
  - Menambahkan estimasi **Cold-Start 4-Level** yang dikunci khusus untuk SKU baru (belum pernah tercatat di periode `MONTHLY_FULL` maupun sebelum awal bulan) agar barang mati lama tidak salah ditandai sebagai barang baru.
  - Menambahkan `guess_ttn_pack_size()` untuk konversi kemasan (`dus`, `pack`, `slop`, `box`) **hanya pada `Saran Beli`** (Pristine/Ades/Fanta/Coca-Cola 24 dus, Greenfield/Oatside/Rapika/Minyakita 12 dus, Terea 5 pack / 10 slop, Paletas 13 box, Shin Ramyun 5 pack, Happy Dent 15 box; Galon tetap `pcs`), sementara `Min Stok` & `Safety Stock` tetap konsisten dalam `pcs`.
  - Menambahkan kunci pengaturan persisten di `pb_settings` (`ttn_stock_mode`, `ttn_safety_days`, `ttn_lead_days`, `ttn_fruit_safety_days`, `ttn_hide_service_default`) serta opsi urutan **`⏳ Urut: Sisa Hari Terpendek` (`DAYS_LEFT_ASC`)**.
- **Modal Detail/Override & Modal Pratinjau Ekspor Excel (`frontend/index.html`, `frontend/js/ttn.js`, `frontend/css/views.css`, `src/api_modules/ttn_api.py`):**
  - Mempertahankan struktur **`#ttn-table` 12 kolom** dan **0 CDN** sambil menambahkan sub-baris klik `Min · Aman` + sisa hari pada kolom `Sisa Stok` dan pill `♾️ Jasa` pada nama barang.
  - Menambahkan **`#ttn-stock-rule-modal`** untuk penjelasan bahasa sehari-hari per barang, *override* manual per-SKU (`Min Stok`, `Safety Stock`, `Isi/Dus`), serta **Pengaturan Global TTN**.
  - Menambahkan **`#ttn-export-preview-modal`** saat menekan **Ekspor Excel**: menampilkan ringkasan pilihan, input **`Qty Belanja`** yang dapat diedit per baris, tombol hapus baris (`✕`) yang tersinkron langsung ke centang tabel utama tanpa menghilangkan editan baris lain, serta kolom baru `Min Stok`, `Safety Stock`, `Saran Beli (Pcs)`, `Saran Beli (Kemasan)`, dan `Qty Belanja (Isian)` di file `.xlsx`.
- **Suite Pengujian & Backtest (`tests/test_v362_ttn_safety_min_oos.py`):**
  - Menambahkan pengujian otomatis menyeluruh untuk klasifikasi, rumus `0.65^k`, *cold-start* 4-level, konversi kemasan, `DAYS_LEFT_ASC`, Ekspor Excel, serta verifikasi runtime Node VM (`#ttn-table` 12 kolom, 0 CDN, modal rule/override, dan modal pratinjau ekspor).

### Diperbaiki
- **Klasifikasi Jenis Barang TTN (`src/category_engine.py`):** Memperbaiki aturan `guess_ttn_jenis_barang()` sehingga **`PALETAS`** dan **`AYAM NANAS SREEYA`** masuk kategori **`Snack`** (tidak salah terbaca sebagai Buah/Susu/Minuman) dan **`PROTAPE`** masuk **`ATK / Lainnya`**, serta memastikan telur diarahkan ke profil masa simpan **`REGULER`**.
- **Ketahanan Snapshot & Filter Status (`src/db/ttn.py`, `frontend/js/ttn.js`):** Melewati *snapshot* korup/nol massal pada perhitungan MTD, menjaga `status_filter` dan pemilihan awal otomatis agar barang `JASA` dan `KOSONG_PASIF` tidak bercampur ke OOS/Menipis, serta menyelaraskan badge **Modal Riwayat Stok** dengan mode `AUTO`/`MANUAL`.

---

## [3.6.1] — 2026-12-26

Pembaruan khusus untuk kenyamanan pemantauan & rekap belanja **Tab Barang TTN (Titan / Grosir 74)**: pembagian **3 status stok yang jelas (`Tersedia`, `Menipis`, `Habis`)** serta **fitur Urutkan (*Sort By*)** lengkap lewat dropdown maupun klik langsung judul kolom tabel.

### Ditambahkan (Fitur Baru)
- **3 Status Stok Sederhana di Tab Barang TTN (`src/db/pb_settings.py`, `src/db/ttn.py`, `src/api_modules/ttn_api.py`, `frontend/index.html`, `frontend/js/ttn.js`, `frontend/css/views.css`):**
  - Membagi stok TTN menjadi **🟢 Tersedia** (`> batas`), **🟡 Menipis** (`1` s.d. batas), dan **🔴 Habis** (`≤ 0` / defisit).
  - Menambahkan pengaturan batas **`Menipis ≤ [3] pcs`** (`ttn_low_stock_threshold`, rentang `1–50 pcs`) yang langsung mengubah KPI, pill, dan tabel secara real-time serta tersimpan permanen di SQLite.
  - Menyempurnakan 4 kartu KPI Tab TTN (*Total Barang TTN*, *Stok Tersedia*, *Stok Menipis*, *Stok Habis*), menambahkan pill filter **🟡 Menipis**, tombol pilih cepat **`✓ Pilih Menipis`**, serta menyelaraskan badge kuning `MENIPIS` di **Modal Riwayat Stok** dan **Ekspor Excel TTN** (termasuk kartu ringkasan `STOK MENIPIS`).
- **Fitur Urutkan (*Sort By*) di Tab Barang TTN (`src/db/pb_settings.py`, `src/db/ttn.py`, `src/api_modules/ttn_api.py`, `frontend/index.html`, `frontend/js/ttn.js`, `frontend/css/views.css`):**
  - Menambahkan **11 mode pengurutan** melalui dropdown **`#ttn-sort-select`**: Status Stok (`Habis → Menipis → Tersedia`), Omzet Terbesar/Terkecil, Sisa Stok Terkecil/Terbesar, Terjual Terbanyak/Tersedikit, Kelompok Jenis Barang, Kelas Pareto (`A → B → C`), dan Nama Barang (`A → Z` / `Z → A`).
  - Menambahkan **klik langsung pada 7 judul kolom tabel** (`Nama Barang TTN`, `Jenis Barang`, `Kelas`, `Sisa Stok`, `Terjual`, `Omzet (Rp)`, `Status`) lengkap dengan indikator panah `↕ / ↑ / ↓` yang saling sinkron dengan dropdown.
  - Pilihan urutan terakhir tersimpan otomatis di SQLite (`ttn_default_sort`) dan **urutan baris di file Ekspor Excel TTN ikut menyamakan urutan aktif di layar**.
- **Suite Pengujian Otomatis (`tests/test_ttn_menipis_status.py`):**
  - 6 pengujian menyeluruh mencakup persistensi `ttn_low_stock_threshold` & `ttn_default_sort`, klasifikasi 3 status backend, seluruh 11 mode `sort_ttn_items()`, verifikasi isi & urutan Ekspor Excel, serta simulasi runtime Node VM untuk dropdown `Urutkan`, klik judul kolom, dan sinkronisasi filter BKL.

### Diubah (Kerapian Antarmuka)
- **Toolbar 2 Baris di Tab TTN (`frontend/index.html`, `frontend/css/views.css`):** Merapikan toolbar Tab TTN menjadi 2 baris bersih (seragam dengan Tab Order PB) agar pencarian, dropdown Urutkan, tanggal, batas Menipis, Sembunyikan BKL, pill status, dan tombol pilih cepat tetap lega di layar kasir sambil menjaga struktur **12 kolom** `#ttn-table` dan **0 CDN offline-first**.

---

## [3.6.0] — 2026-12-26

Pembaruan besar untuk kenyamanan staf toko harian: **5 Mode Sorting PB Fleksibel** dengan prioritas rak fast-moving di atas **1 rumus PB v3.6.0 yang aman**, **penyederhanaan antarmuka Tab Order PB & TTN** agar mudah dipakai pengguna awam komputer, **fitur Sembunyikan Barang BKL (Sari Roti) di Tab TTN**, serta **perbaikan bug buka cepat `run.bat`**.

### Ditambahkan (Fitur Baru)
- **5 Mode Sorting PB Fleksibel (`src/pb/recommender.py`, `src/category_engine.py`, `frontend/js/pb.js`):**
  - Mode default baru: **`🔴 Urut: Pajangan Kosong Dulu` (`DISPLAY_EMPTY_FIRST`)** yang mengutamakan barang habis/hampir kosong pada **rak fast-moving hasil bedah data toko**:
    - *Tier 1 (Ultra Fast):* Cooler Beverage 3 Pintu (`CLB03TP02240`), Mie & Instant Food (`IFD01DO01501`), Rak Rokok (`R07600002`), Minuman Rak (`BEV01O01498`), Cooler Perishable (`RCP01O02241`).
    - *Tier 2 (Fast Moving):* Snack & Biskuit, Meja Kasir, Basic Food, Sarapan/Kopi, Permen/Coklat, Tisu/Paper.
    - Barang mati (`Pesan: 0`) otomatis diletakkan di bawah barang aktif yang perlu dipesan.
  - 4 mode sorting lain yang bisa diganti 1 klik (pilihan terakhir otomatis diingat di SQLite, angka saran pesan tetap 100% konsisten, dan Ekspor Excel PB ikut urutan aktif): **`🏆 Prioritas Omzet (A→B→C)`**, **`📍 Jalur Rak (MODIS → Shelf)`**, **`⚡ Paling Cepat Laku (Pcs/Hr)`**, dan **`📦 Jumlah Pesan Terbesar`**.
- **Pengaturan Pemilik PB & Penjelasan "Kenapa Segini?" (`src/db/pb_settings.py`, `frontend/index.html`, `frontend/js/pb.js`):**
  - Menambahkan tabel SQLite baru `pb_settings` & `pb_sku_rules` beserta modal **`⚙️ Pengaturan`** (atur urutan default, target hari, buffer aman, saklar pembulatan dus otomatis, dan sumber data bulanan cadangan).
  - Menambahkan tombol **`?`** di sebelah kolom `Pesan (Pcs)` setiap barang untuk membuka kartu penjelasan 1–2 kalimat bahasa sehari-hari plus input cepat **Isi per Dus/Slop manual** per barang (`pack_size_override`).
- **Fitur "Sembunyikan Barang BKL" di Tab TTN (`src/category_engine.py`, `src/db/categories.py`, `src/db/ttn.py`, `src/api_modules/ttn_api.py`, `frontend/js/ttn.js`):**
  - Deteksi otomatis BKL khusus TTN difokuskan **hanya pada Sari Roti** (kiriman rutin tiap Jumat), sedangkan barang TTN manual lain (Greenfields, Galon, Buah, Telur, dll.) tetap tampil sebagai Non-BKL.
  - Dilengkapi **override manual 1-klik per barang (`🚚 BKL` ↔ `+ BKL`)** yang tersimpan permanen di `custom_product_categories.is_ttn_bkl`.
  - Checkbox **`🙈 Sembunyikan BKL`** + tombol cepat **`✓ Pilih Habis`** & **`↺ Bersihkan`** tersinkron penuh ke 4 kartu KPI, pill status, checkbox Pilih Semua, dan **Ekspor Excel TTN** agar barang BKL tidak pernah bocor ke rekap belanja Non-BKL.
- **Suite Pengujian v3.6.0 (`tests/test_v360_pb_sorting_simple_ui_ttn_bkl.py`):**
  - 14 pengujian otomatis mencakup 5 mode sorting, prioritas rak fast-moving, proteksi anti-expired & clamp stok minus, HPP murni, outlier & Habis Lintas Bulan, LPP_QTY 10-kolom, `pb_settings` & `pb_sku_rules`, `waitForBridge` Node VM, cache `init_db`, serta TTN BKL Sari Roti & ekspor Excel.

### Diubah (Rumus PB v3.6.0 & Tampilan Lebih Simpel)
- **Rumus PB v3.6.0 yang Lebih Aman (`src/pb/stock_health.py`, `src/pb/recommender.py`, `src/pb/exporter.py`, `src/db/periods.py`):**
  - **Estimasi Modal Berbasis HPP Murni (`hpp_unit`):** Mengambil HPP asli dari LPP (`LPP_AKHIR → LPP_SALES_HPP → LPP_IN_SUP → LPP_AWAL → cache LPP`), bukan harga jual (hanya fallback `~est` jika HPP LPP belum ada).
  - **Proteksi Anti-Expired:** Barang mudah basi (`RCP01O02241`, `FRESH_BAKERY`, `GROSIR_74`) dibatasi keras maksimal **7 hari jual**, dan barang lambat tidak dipaksa naik ke `max_display`.
  - **Clamp Stok Minus:** Stok negatif di LPP dihitung sebagai `0` agar tidak menggandakan saran order, disertai badge kuning **`⚠️ Cek Fisik/BPB`**.
  - **Weighted DSV (`50/30/20`), `days_span` Kalender Nyata, Proteksi Lonjakan Borongan (>2.5× median), & Habis Lintas Bulan.**
  - **Parser `LPP_QTY` 10-Kolom Dinamis (`src/parsers/pareto_parser.py` & `src/db/pb_sessions.py`):** Mendeteksi Layout-21 vs Layout-22 otomatis dan menyimpan seluruh kolom qty ke `pb_session_items` (tetap steril dari `lpp_snapshots`).
- **Tampilan Lebih Simpel di Tab Order PB & Tab TTN (`frontend/index.html`, `frontend/css/views.css`):**
  - Banner sumber data diringkas menjadi 1 baris tipis; toolbar Order PB dirapikan menjadi **2 baris bersih** dengan filter lanjutan (Kelas A/B/C, Barang Baru, Belum di LPP, Sertakan BKL Indogrosir, Reset Centang) terlipat rapi di tombol **`🎛️ Filter ▾`**.
  - Bahasa di layar staf dibuat lebih akrab sehari-hari (`Habis`, `Perlu Pesan`, `Laku ~X/hr`, `Modal`) sambil mempertahankan 100% kontrak 9 kolom `#pb-table`, 12 kolom `#ttn-table`, dan 0 CDN offline-first.

### Diperbaiki
- **Race Condition Startup `run.bat` (`frontend/js/utils.js`):** `waitForBridge()` kini memastikan method API (`get_periods`) benar-benar sudah terpasang di `window.pywebview.api` sebelum memuat data, mencegah layar kosong saat dibuka via `run.bat`.
- **Kecepatan Startup & Pindah Tab (`src/db/connection.py`):** Menambahkan cache inisialisasi skema per path DB pada `_call_init_db()` (otomatis dibersihkan saat `set_db_path()` dipanggil) sehingga waktu buka awal jauh lebih cepat.
- **Sinkronisasi Snapshot PB & 2 Bug Lama (`src/api_modules/pb_api.py`, `src/pb/recommender.py`):** Menyelaraskan lookup LPP dengan `active_session['snapshot_id']`, memperbaiki klasifikasi `FAST_MOVING_50` pada Kelas C lambat, serta memperbaiki parameter default `min_str`.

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
