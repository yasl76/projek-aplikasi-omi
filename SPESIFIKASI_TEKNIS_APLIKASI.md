# Spesifikasi Teknis & Arsitektur Lengkap: Sistem Analisa Pareto & Tren Toko OMI (`Pareto Studio`)

> Dokumen ini merangkum arsitektur lengkap, skema database SQLite, alur parsing Excel POS, aturan bisnis ritel, kontrak API `JsApi`, struktur DOM/JavaScript frontend, serta alur build & pengujian dari aplikasi yang berada di folder `c:\projek aplikasi omi`.

---

## 1. Gambaran Umum & Konteks Bisnis
* **Nama Aplikasi**: Sistem Analisa Pareto & Tren Toko (`Pareto Studio` / `SistemParetoToko`)
* **Target Pengguna**: Manajemen, kepala toko, dan staf kasir minimarket ritel OMI (*TITAN EKSEKUTIF MART*, kode toko default `O8BM`).
* **Arsitektur**: Aplikasi desktop **100% offline-first** berbasis **Python + PyWebView (Microsoft Edge WebView2) + SQLite + HTML/CSS/Vanilla JS**, dikompilasi menjadi aplikasi Windows mandiri (`--onedir` via PyInstaller).
* **Alur Operasional Toko yang Didukung**:
  1. **Analisis Pareto Bulanan** dari laporan POS OMI (`.xls` / `.xlsx` / `.csv`) untuk memetakan penyumbang omset Prinsip 80/15/5 dan klasifikasi 8 departemen ritel standar.
  2. **Dashboard Rekapan Pareto Lintas-Bulan Dinamis** yang otomatis menyesuaikan seluruh periode bulanan di database (*Juni–Agustus 2026* saat ini, dan otomatis bertambah ketika bulan September, Oktober, dst. diunggah).
  3. **Purchase Booking (PB) Indogrosir (DC)** dengan pengayaan **PKM** (*Pola Kebutuhan Maksimum*) otomatis dari laporan Pareto bulanan terakhir dan pengubahan langsung `Order (Pcs)` sebelum ekspor formulir Excel PO.
  4. **Pelacakan Stok Barang TTN (`PLU 74xxxx` / `TITAN`)** dari **LPP (Laporan Posisi Persediaan)** harian dengan prioritas pengurutan barang habis (`OOS`) & defisit beromset tertinggi.
  5. **Pengecualian Mutlak Produk `YCG`** dari perhitungan PB Indogrosir dan pelacakan Stok TTN (namun tetap dipertahankan pada laporan Pareto bulanan agar total omset cocok 100% dengan POS).

---

## 2. Tech Stack & Struktur Direktori

### Runtime & Dependensi
* **Python**: `3.12` (`.venv`), tanpa runtime Node.js ataupun build-step frontend saat aplikasi desktop dijalankan.
* **Dependensi (`requirements.txt`)**:
  * `pywebview>=5.0.0` (antarmuka desktop native berbasis Edge WebView2 & file dialog Windows)
  * `pandas>=2.0.0`, `numpy` (kalkulasi vektor, manipulasi DataFrame, dan agregasi)
  * `openpyxl>=3.1.0` (membaca & membuat workbook `.xlsx` terformat)
  * `xlrd>=2.0.1` (membaca file `.xls` biner ekspor POS OMI; memiliki fallback `_HTMLTableExtractor` jika file `.xls` sebenarnya berisi tabel HTML)

### Peta File & Direktori
* **Entry Point, Build & Packaging**:
  * `main.py` — Resolusi resource (`sys._MEIPASS`, `exe_dir`, `_internal`, source dir), inisialisasi `JsApi()` & `webview.create_window(width=1320, height=840, min_size=(1024, 680))`.
  * `build_exe.py` & `SistemParetoToko.spec` — Kompilasi PyInstaller `--onedir --noconsole` + bundling `frontend/`, `assets/`, dan `data/pareto_store.db`.
  * `package_installer.py` — Membungkus hasil build menjadi `dist/Sistem_Pareto_Toko_Installer.zip` lengkap dengan `Setup_Sistem_Pareto.bat` (auto-check/install Edge WebView2 Runtime, izin tulis `icacls`, auto `Unblock-File` untuk unduhan Google Drive, serta backup/proteksi database toko agar tidak tertimpa saat update).
* **Backend (`src/`)**:
  * `src/api.py` — Kelas `JsApi` sebagai jembatan RPC PyWebView ke JavaScript (`1.742` baris).
  * `src/database.py` — Koneksi SQLite, inisialisasi/auto-migrasi skema, CRUD periode, tren 12 bulan, sesi PB harian, snapshot mingguan, kategori kustom, dan riwayat TTN (`2.472` baris).
  * `src/parser.py` — Parser `.xls` / `.xlsx` / `.xlsm` / `.csv` untuk 3 format (`TITAN_PARETO`, `LPP`, `GENERIC`) serta validator mode `'sales'` vs `'stock'`.
  * `src/pareto_engine.py` — Klasifikasi Pareto 80/15/5 (`calculate_pareto`), `Top 50 & Flop 50` dual-metric (`calculate_top_flop_pareto`), dan ekspor Pareto Excel.
  * `src/category_engine.py` — Taksonomi 8 departemen ritel standar, kamus regex FMCG Indonesia, `is_ttn_item()`, dan `is_ycg_excluded()`.
  * `src/pb_engine.py` — Kalkulasi *Safety Stock*, *Min-Max*, 5 zona kesehatan stok, `status_sederhana`, rekomendasi order PB, `apply_pb_order_overrides()`, dan ekspor formulir PO Excel 22 kolom.
  * `src/recap_engine.py` — Konsolidasi lintas-bulan (`calculate_multi_period_recap`), analisis stabilitas/pergeseran kelas (`STABLE_A`, `UP`, `DOWN`, `FLUCTUATING`), pertumbuhan omset `% MoM`, dan ekspor Excel 2-sheet.
  * `src/recommendation_engine.py` — Analisis tren 12 bulan per SKU (`generate_trend_recommendation`).
* **Frontend (`frontend/`)**:
  * `frontend/index.html` — SPA dengan 4 view utama (`view-dashboard`, `view-pareto`, `view-pb`, `view-trend`) + 5 modal.
  * `frontend/css/style.css` — Tema terang minimalis + aturan responsif `@media (max-width: 768px)` (mobile bottom nav & `.table-container { overflow-x: auto; }`).
  * `frontend/js/` — Urutan load wajib di `index.html`:
    1. `utils.js` (formatter `formatRp`, `formatCompactRp`, `formatNum`, `showToast`, `waitForBridge`, modal file lock)
    2. `dashboard.js` (cakupan rekapan lintas-bulan, 4 KPI, bar perbandingan MoM, Pareto bar 80/20, tabel produk + filter kelas, ekspor rekap)
    3. `pareto.js` (mode ALL vs Top 50/Flop 50, dropdown departemen, pencarian debounce `180ms`, tabel 10 kolom, modal quick-edit departemen)
    4. `ttn.js` (sub-tab Pantauan Stok TTN, impor LPP harian, KPI, filter status, tabel 9 kolom, modal riwayat stok per SKU)
    5. `trend.js` (autocomplete search debounce `220ms`, pemilih tahun, grafik SVG 12 bulan, toggle metrik unik, rekomendasi strategis)
    6. `pb.js` (sub-tab Order PB Indogrosir DC, sumber data harian vs fallback bulanan, 4 status sederhana, tabel 9 kolom + *inline override* Order Pcs & hitung ulang budget live, ekspor Excel)
    7. `periods.js` (modal `#periods-modal`, unggah laporan bulanan resmi, hapus periode)
    8. `app.js` (orkestrator state global, `switchNav()` 4 tab, *lazy loading*, dan modal verifikasi kategori barang baru)
* **Data & Pengujian**:
  * `data/pareto_store.db` — Database SQLite produksi (`471.040` bytes; berisi 3 periode: Juni 2026 `1.053` SKU `Rp 83.813.850`, Juli 2026 `1.077` SKU `Rp 108.179.475`, Agustus 2026 `1.105` SKU `Rp 116.333.150`). Cadangan bersih tersedia di `data/pareto_store_pristine_baseline.db` + skrip pemulih `scripts/restore_db_baseline.py`.
  * `data/lpp okt.xls` — Contoh laporan LPP POS OMI nyata.
  * `tests/` — Rangkaian pengujian `unittest` Python + runner Node.js `vm`.

---

## 3. Arsitektur Database SQLite (`src/database.py`)

### Resolusi Path Database & Keamanan Akses
`get_db_path()` menentukan path database dengan urutan prioritas:
1. Environment variable `PARETO_DB_PATH` (digunakan untuk isolasi total di seluruh unit test via `set_db_path()`).
2. Jika terkompilasi (`getattr(sys, 'frozen', False)`): menguji apakah `<exe_dir>/data` memiliki izin tulis (`_is_dir_writable` & `_is_file_writable`). Jika dibatasi hak akses Windows, otomatis fallback ke `%APPDATA%\SistemParetoToko\data\pareto_store.db`.
3. `init_db()` otomatis menyalin database template dari `_internal/data/pareto_store.db` atau `data/pareto_store.db` apabila file database tujuan belum ada atau berukuran 0 byte.
4. Seluruh fungsi akses DB membungkus koneksi `sqlite3.connect(db_file, timeout=30.0)` dengan `conn.row_factory = sqlite3.Row` dan menutup koneksi deterministik lewat blok `try...finally: conn.close()`.

### Skema 8 Tabel Utama
1. **`periods`** (Arsip Laporan Bulanan Resmi — steril dari sesi harian PB/TTN):
   * Kolom: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `period_label TEXT UNIQUE`, `store_name TEXT`, `period_start TEXT`, `period_end TEXT`, `year INTEGER`, `month_no INTEGER`, `total_items INTEGER`, `total_sales REAL`, `imported_at TIMESTAMP`.
   * `_auto_fix_periods_metadata()` secara otomatis menyelaraskan `year` dan `month_no` dari label/tanggal.
2. **`items`** (Detail Barang per Periode Bulanan):
   * Kolom: `id`, `period_id` (FK `periods(id) ON DELETE CASCADE`), `no`, `plu`, `name`, `qty_sold`, `unit_price`, `sales_amount`, `qty_stock`, `pkm`, `pareto_class`, `cum_pct`, `rank_no`, `category_code`, `category_label`.
   * *Aturan bisnis*: Produk varian `YCG` **tetap disimpan** di `items` agar rekonsiliasi omset bulanan terhadap POS tetap akurat 100%.
3. **`pb_sessions`** & **`pb_session_items`** (Sesi Stok Harian PB — Terisolasi dari `periods`):
   * `pb_sessions`: `id`, `session_label`, `source_filename`, `store_name`, `session_date`, `total_items`, `total_sales`, `is_active`, `created_at`, `snapshot_id`, `period_id`, `week_no`.
   * `pb_session_items`: `id`, `session_id` (FK `pb_sessions(id) ON DELETE CASCADE`), `no`, `plu`, `name`, `qty_sold`, `unit_price`, `sales_amount`, `qty_stock`, `pkm`, `pareto_class`, `cum_pct`, `rank_no`, `category_code`, `category_label`.
   * *Aturan bisnis*: Varian `YCG` disaring keluar sebelum masuk `pb_session_items`.
4. **`weekly_stock_snapshots`** & **`weekly_stock_items`** (Arsip Kualifikasi Stok Mingguan):
   * Menyimpan ringkasan snapshot mingguan (`week_no`, `snapshot_date`, `class_a_ready_pct`, `critical_class_a_count`, `potential_lost_sales`, `reorder_count`, `overload_count`) beserta metrik per barang (`safety_stock`, `min_stock`, `max_stock`, `qualification_status`, `lost_sales_amount`).
5. **`custom_product_categories`** (Pemetaan Departemen Kustom Permanen oleh Staf):
   * Kolom: `plu TEXT PRIMARY KEY`, `barcode`, `name`, `category_code NOT NULL`, `category_label NOT NULL`, `created_at`, `updated_at`.
   * `save_custom_product_categories_batch()` melakukan *upsert* ke tabel ini sekaligus menyinkronkan `category_code` & `category_label` ke baris yang cocok di `items` dan `pb_session_items`.
6. **`ttn_stock_history`** (Snapshot Harian Pelacakan Stok TTN):
   * Kolom: `id`, `report_date TEXT`, `period_id`, `plu TEXT`, `name TEXT`, `qty_stock`, `qty_sold`, `unit_price`, `sales_amount`, `pkm`, `pareto_class`, `status` (`AVAILABLE` / `OOS`), `category_code` (`GROSIR_74`), `created_at`.
   * Constraint atomik: `CONSTRAINT uq_ttn_date_plu UNIQUE (report_date, plu)` agar impor ulang pada tanggal yang sama bersifat *idempotent upsert*.
   * Query default `get_ttn_stock_items()`: `ORDER BY CASE WHEN qty_stock <= 0 THEN 0 ELSE 1 END ASC, sales_amount DESC, qty_sold DESC, name ASC` (stok habis/defisit selalu tampil paling atas berdasarkan omset tertinggi).

---

## 4. Pipeline Parsing & Validasi Excel (`src/parser.py`)

`parse_excel_file(file_path, mode='sales')` mendukung `.xls` (`xlrd` → fallback `_HTMLTableExtractor`), `.xlsx`/`.xlsm` (`openpyxl`), dan `.csv` (`utf-8`/`latin1`):

1. **Deteksi Metadata Header (20 baris pertama)**:
   * Jika mengandung `"TITAN"` → `store_name = "TITAN EKSEKUTIF MART"`.
   * Jika mengandung `"LAPORAN POSISI PERSEDIAAN"` → `report_type = "LPP"`.
   * Jika mengandung `"LAPORAN PARETO"` atau `"SALES PER TANGGAL"` → `report_type = "TITAN_PARETO"`.
   * Ekstraksi tanggal: pola rentang `Periode : DD-MM-YYYY s/d DD-MM-YYYY` maupun tanggal tunggal `Periode s/d : DD-MM-YYYY`. Jika tidak ditemukan di isi Excel, diekstrak dari nama file melalui `MONTH_MAP`.
2. **Pemetaan Kolom 3 Format**:
   * **Format `LPP`** (scan 35 baris awal: `len(row) >= 20`, kolom `[1]` bernilai `'1'`/`'1.0'`, dan kolom `[3]` berisi `' - '` atau header `"LAPORAN POSISI PERSEDIAAN"`):
     * `[1]`: No urut; `[3]`: gabungan `PLU - NAMA BARANG` dipecah `_split_plu_name()`; `[5]`: `saldo_awal`; `[13]`: `qty_sold`; `[21]`: `qty_stock` (nilai `unit_price`, `sales_amount`, `pkm` di-set `0.0`; berhenti saat menemukan `TOTAL` atau `====`).
   * **Format `TITAN_PARETO`** (`len(row) >= 20`, kolom `[0]` bernilai `'1'`/`'1.0'` dan kolom `[3]` tidak kosong):
     * `[0]`: No urut; `[2]`: `plu`; `[3]`: `name`; `[7]`: `qty_sold`; `[14]`: `unit_price`; `[16]`: `sales_amount`; `[24]`: `pkm`; `[29]`: `qty_stock`.
   * **Format `GENERIC`**: Pencocokan header dinamis di 25 baris pertama untuk sinonim kolom `plu/sku/kode`, `nama/barang`, `qty/terjual`, `harga/price`, `sales/omset/penjualan`, `stok/saldo akhir`, dan `pkm/max stock`.
3. **Validasi Ketat Berbasis Mode**:
   * `mode='sales'` (`validate_parsed_sales_report`): Wajib memiliki `name`, `qty_sold`, `sales_amount`, dan total penjualan/kuantitas `> 0`.
   * `mode='stock'` / `'pb'` (`validate_parsed_stock_report`): Cukup memvalidasi keberadaan baris barang dengan `name` atau `plu` yang valid; mengizinkan file LPP murni tanpa angka omset/penjualan (`sales_amount = 0`).

---

## 5. Mesin Logika Bisnis (`src/*_engine.py`)

### A. Taksonomi 8 Departemen, Identifikasi TTN, & Pengecualian YCG (`src/category_engine.py`)
1. **8 Departemen Standar (`STANDARD_CATEGORIES`)**:
   `GROSIR_74`, `ROKOK`, `MINUMAN`, `SEMBAKO`, `SNACK`, `PERSONAL_CARE`, `HOME_CARE`, `GENERAL` (plus `CATEGORY_ALIASES` seperti `BEVERAGES -> MINUMAN`, `TOBACCO -> ROKOK`, `FRESH_BAKERY -> GROSIR_74`).
2. **Prioritas Klasifikasi `classify_product(plu, name, custom_mappings)`**:
   1) Mutlak `GROSIR_74` jika `is_ttn_item()` bernilai `True`.
   2) Pemetaan kustom staf pada `custom_product_categories`.
   3) Pencocokan kamus regex FMCG Indonesia (`COMPILED_RULES`, urutan evaluasi: `ROKOK` → `HOME_CARE` → `PERSONAL_CARE` → `MINUMAN` → `SEMBAKO` → `SNACK` → `GENERAL`).
   4) Fallback `GENERAL` dengan `is_unclassified = True` (memicu modal verifikasi departemen saat impor).
3. **Kriteria Mutlak TTN (`is_ttn_item` & SQL `TTN_SQL_CONDITION`)**:
   Bernilai `True` jika salah satu terpenuhi:
   * `plu` diawali `'74'` (setelah strip `.0`), atau
   * `name` diawali `'TITAN'` (*case-insensitive*), atau
   * `category_code` bernilai `'GROSIR_74'` atau `'PLU_74'`.
4. **Kriteria Pengecualian YCG (`is_ycg_excluded` & SQL `NOT_YCG_SQL_CONDITION`)**:
   * Python: `bool(re.search(r'(?<![A-Z])YCG(?![A-Z])', combined))` atas gabungan uppercase `PLU + NAME`. Mencocokkan `'KOPI YCG'`, `'Kopi-Ycg/250ml'`, `'YCG-001'`, `'74ycg88'`, tanpa salah tangkap kata seperti `'MYCGAWA'` atau `'YC G COFFEE'`.

### B. Mesin Pareto & Top/Flop 50 (`src/pareto_engine.py`)
* **Pareto 80/15/5 (`calculate_pareto`)**: Urut `sales_amount DESC, qty_sold DESC`. Item dengan `sales_amount > 0` dan `prev_cum_pct < 80.0` masuk **Kelas A** (item yang melintasi batas 80% tetap masuk Kelas A), `prev_cum_pct < 95.0` masuk **Kelas B**, sisanya **Kelas C**.
* **Top 50 & Flop 50 (`calculate_top_flop_pareto`)**: Menerima `metric='sales'` atau `'qty'` dengan tie-breaker `(primary DESC, secondary DESC, name ASC, plu ASC)`. Untuk dataset `<= 100` SKU, dilakukan pemisahan proporsional tanpa duplikasi item antara grup `TOP_50` dan `FLOP_50`.

### C. Pengayaan PKM Otomatis (`get_latest_items_lookup` di `src/database.py` & `src/api.py`)
* Saat mengunggah file LPP/stok harian melalui `upload_pb_session_dialog()` maupun `import_daily_pareto_dialog()`, backend memanggil `get_latest_items_lookup()` yang mengambil data SKU dari **periode bulanan terbaru** (`ORDER BY year DESC, month_no DESC, id DESC`).
* Jika `pkm <= 0`, `unit_price <= 0`, `qty_sold <= 0`, `sales_amount <= 0`, atau `pareto_class` kosong di file harian, nilainya otomatis diperkaya dari lookup periode bulanan terakhir (prioritas cocok `PLU`, fallback `NAME` uppercase).

### D. Mesin PB Indogrosir (`src/pb_engine.py`)
* **Pemisahan Jalur (`channel_tab`)**: `'DC'` menyaring hanya `REGULER_DC` (otomatis mengecualikan TTN/PLU 74 & YCG); `'PLU_74'` menyaring `PLU_74`; `'ALL'` menampilkan keduanya.
* **Parameter Kecepatan & Buffer**:
  * `dsv` (Daily Sales Velocity) = `qty_sold / 30.0`, `doh_days = qty_stock / dsv`, `str_pct = qty_sold / (qty_sold + qty_stock) * 100`.
  * *Safety stock buffer days* (`ss_days`): Kelas A `3.5` hari, Kelas B `2.0` hari, Kelas C `1.0` hari.
  * `safety_stock = max(1, ceil(dsv * ss_days))`; `min_stock = ceil((dsv * lead_time) + safety_stock) + facing_min`; `lead_time = 3.0` hari untuk DC Indogrosir dan `1.0` hari untuk `PLU_74`.
  * 5 zona kesehatan stok (`OOS`, `KRITIS`, `REORDER`, `OPTIMAL`, `OVERLOAD`). Pada sesi stok murni, item berlebih ditandai `OVERLOAD` bila `pkm > 0` dan `qty_stock > 1.5 * pkm`.
* **4 Status Sederhana (`status_sederhana`)**:
  `'Habis'` (`qty_stock <= 0`), `'Menipis'` (`qty_stock < pkm` atau zona `KRITIS`/`REORDER`), `'Berlebih'` (`qty_stock > 1.5 * pkm` atau zona `OVERLOAD` saat `pkm == 0`), atau `'Aman'`.
* **Rekomendasi Order & Override**:
  * Target buffer 14 hari + `facing_min`; jika `pkm > 0`, `rekomendasi_order = max(0, ceil(max(pkm, target_units) - qty_stock))`; item `OPTIMAL`/`OVERLOAD` mendapat order `0`.
  * `apply_pb_order_overrides(pb_df, metrics, order_overrides)` menerima map `{plu: qty}` (angka negatif/invalid di-clamp ke `0`), menimpa `rekomendasi_order`, serta menghitung ulang `estimasi_biaya`, `total_order_units`, dan `total_estimasi_budget` sebelum ditulis ke Excel PO 22 kolom (`export_pb_excel`).

### E. Mesin Rekap Lintas-Bulan (`src/recap_engine.py`) & Tren (`src/recommendation_engine.py`)
* `calculate_multi_period_recap(period_ids)`: Mengagregasi omset/kuantitas lintas bulan secara kronologis (`ORDER BY year ASC, month_no ASC, id ASC`), menghitung pertumbuhan omset antar-bulan (`growth_pct` % MoM), merekalkulasi Pareto konsolidasi 80/15/5, serta mendeteksi status pergeseran kelas (`STABLE_A`, `STABLE_B`, `STABLE_C`, `UP`, `DOWN`, `FLUCTUATING`).
* `generate_trend_recommendation(yearly_trend, target)`: Menganalisis array 12 bulan (`Jan..Des`) untuk menghasilkan diagnosa tren (`UP`, `DOWN`, `STABLE`, `SINGLE`, `EMPTY`), *coverage days*, dan saran pengadaan.

---

## 6. Kontrak API Backend (`JsApi` di `src/api.py`)

Seluruh metode publik dipanggil dari JavaScript via `window.pywebview.api.<method>(...)`:
1. `get_periods()` → `{success, periods}`
2. `get_period_data(period_id)` → `{success, period, kpi, summary, items}` *(dirampingkan: tidak memanggil helper snapshot/kualifikasi mingguan)*
3. `upload_excel_dialog()` & `delete_period_by_id(period_id)` → impor/hapus periode bulanan resmi + daftar `unclassified_items`.
4. `export_pareto_excel(period_id, category_filter='ALL')` → ekspor tabel Pareto ke `.xlsx`.
5. `get_top_flop_pareto_data(period_id, metric='sales')` → `{success, period, metric, total_count, top_count, flop_count, items}`.
6. `get_multi_period_recap(start_period_id, end_period_id)` → `{success, summary, periods, items}` *(tiap elemen `periods` memuat `total_sales`, `total_items`, `growth_pct`; tiap item memuat `sales_amount`, `qty_sold`, `cum_pct`, `history_display`, `status_code`, `status_label`)*.
7. `export_recap_excel(start_period_id, end_period_id)` → ekspor workbook rekap 2-sheet.
8. `get_available_years()`, `search_trend_items(query, pareto_class, category, period_id, limit)`, `get_item_trend(plu_or_name, year)`.
9. `get_active_pb_session_info()`, `clear_pb_session()`, `upload_pb_session_dialog()` → sesi stok PB harian terisolasi + pengayaan PKM & pengecualian YCG.
10. `get_pb_data(period_id, category_tab, class_filter, urgency_filter, search_query, max_budget, stock_filter, channel_tab, use_session)` → data PB Indogrosir (`status_sederhana`, `excluded_ycg_count`).
11. `export_pb_excel(period_id, category_tab, class_filter, urgency_filter, search_query, stock_filter, channel_tab, use_session, order_overrides=None)`.
12. `get_ttn_stock_tracking(report_date, status_filter, search_query, period_id)`, `import_daily_pareto_dialog(file_path=None)`, `export_ttn_stock_excel(report_date=None, save_path=None)`.
13. `get_standard_categories()`, `check_unclassified_items(items)`, `save_custom_categories(mappings)`, `get_custom_categories()`.
14. *(Legacy backend tetap ada, UI widget telah dihapus)*: `get_friday_radar_alert()`, `get_whatsapp_alert_text()`.

Seluruh operasi baca/tulis Excel dilindungi `_is_file_lock_exception()` yang mengembalikan `{"success": False, "is_locked": True, "error": ...}` apabila file masih dibuka di Microsoft Excel.

---

## 7. Arsitektur Frontend (`frontend/index.html` & `frontend/js/*.js`)

### Navigasi 4 Tab Inti & Modal
Navigasi desktop (`.nav-btn`) dan mobile bottom nav (`.mobile-nav-btn`) dikendalikan `switchNav(viewId, btn)` melalui atribut `data-nav`:
1. **`#view-dashboard`** (`dashboard.js`):
   * Bar cakupan `#dash-scope-pills`: `ALL` (*Semua Bulan*, default), `LAST_3`, `LAST_6`, `SINGLE` + tombol `#btn-export-dash-recap`.
   * 4 KPI card (`#kpi-total-sales`, `#kpi-a-sales`, `#kpi-b-sales`, `#kpi-c-sales`).
   * Kartu perbandingan omset antar-bulan `#dash-monthly-bars-container` (`% MoM`) + Pareto bar 80/20 (`#bar-a`, `#bar-b`, `#bar-c`).
   * Tabel ringkas **8 kolom** (`#dashboard-top10-body`, `colspan="8"`) dengan filter `#dash-table-filter-pills` (`TOP_10`, `STABLE_A`, `UP`, `DOWN`).
2. **`#view-pareto`** (`pareto.js`):
   * Strip mode `#btn-mode-all` / `#btn-mode-topflop` + metrik `#btn-metric-sales` / `#btn-metric-qty`.
   * Toolbar 1 baris: `#pareto-search` (*debounce* `180ms`), dropdown `#pareto-category-select` (`ALL` + 8 kode departemen standar), `#pareto-class-pills`, dan tombol Ekspor Excel.
   * Tabel `#pareto-table` **10 kolom** (`#pareto-table-body`, `colspan="10"`). Klik `.badge-category` pada baris membuka `#quick-edit-category-modal` yang memanggil `save_custom_categories`.
3. **`#view-pb`** (`pb.js` & `ttn.js`):
   * Sub-tab `switchPbSubTab('indogrosir' | 'ttn')` + notice pengecualian otomatis `YCG`.
   * **`#pb-panel-indogrosir`**: Default `currentPbChannel = 'DC'`, banner sumber data (Sesi Harian vs Fallback Bulanan), 4 KPI, filter status (`ALL`, `OOS`, `SAFETY`, `OVERLOAD`), tabel `#pb-table` **9 kolom** (`colspan="9"`) tanpa jargon `DOH`/`STR`/`MIN`, disertai `<input type="number" min="0">` di kolom `Order (Pcs)` yang mengupdate `pbOrderOverrides` & `#pb-footer-budget` secara live.
   * **`#pb-panel-ttn`**: 4 KPI TTN (`Total SKU`, `Stok Tersedia`, `Stok Habis (OOS)`, `Tingkat OOS`), pemilih tanggal snapshot `#ttn-date-select`, search `#ttn-search-input` (*debounce* `200ms`), tombol `+ Impor LPP Harian` (`importDailyTtnDialog()`), tabel `#ttn-table` **9 kolom** (`colspan="9"`), dan modal riwayat pergerakan stok (`#ttn-history-modal`).
4. **`#view-trend`** (`trend.js`):
   * Smart autocomplete `#trend-smart-search` (*debounce* `220ms`), pemilih tahun `#trend-year-select`, toggle metrik unik `#btn-trend-metric-sales` & `#btn-trend-metric-qty` (terpisah dari Pareto agar tidak ada ID duplikat), grafik SVG `#trend-svg`, dan kartu rekomendasi `#rec-headline`.
* **5 Modal di `index.html`**:
  `#periods-modal` (dibuka via `#btn-open-periods-modal` di header), `#quick-edit-category-modal`, `#category-verification-modal`, `#ttn-history-modal`, dan `#file-lock-modal`.
* **Lazy Loading (`app.js`)**:
  Saat startup (`loadPeriodsInitial`) maupun pergantian periode (`onPeriodChange`), aplikasi hanya merender tab yang sedang aktif (`.view-container.active`). Tab lainnya baru dimuat ketika dipilih melalui `switchNav()`.

---

## 8. Panduan Build, Distribusi & Pengujian

* **Menjalankan Seluruh Pengujian Otomatis**:
  ```powershell
  .\.venv\Scripts\python.exe -m unittest discover -s tests
  ```
* **Menjaga Integritas Database Produksi**:
  Database `data/pareto_store.db` harus tetap utuh (`471.040` bytes, SHA-256 `7ff295ef00951ad87eec0312b788f05e176d3fd67f2bf951dda0ab6c752a8e55`). Jika perlu memulihkan baseline setelah eksperimen manual, jalankan:
  ```powershell
  .\.venv\Scripts\python.exe scripts/restore_db_baseline.py
  ```
* **Aturan Kontrak Frontend untuk Pengembangan Berikutnya**:
  1. Dilarang menduplikasi `id` elemen di `frontend/index.html` atau meninggalkan `document.getElementById('...')` statis yang menunjuk elemen yang tidak ada di HTML.
  2. Setiap `<table>` utama harus berada di dalam `.table-container` agar aman pada viewport mobile `390px`.
  3. Jumlah `<th>` pada `<thead>` harus selalu sama persis dengan nilai `colspan` pada placeholder & divider (`8` Dashboard, `10` Pareto, `9` PB, `9` TTN, `7` Periode).
* **Kompilasi Aplikasi Windows & Paket Installer Google Drive**:
  ```powershell
  .\.venv\Scripts\python.exe build_exe.py
  .\.venv\Scripts\python.exe package_installer.py
  ```
  Output akhir siap distribusi berada di `dist/Sistem_Pareto_Toko_Installer.zip` (±`58,1 MB`).
