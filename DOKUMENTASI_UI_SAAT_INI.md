# Dokumentasi UI & Arsitektur Frontend Saat Ini — Sistem Analisa Pareto & Tren Toko (`Pareto Studio`)

> Dokumen ini mendeskripsikan secara lengkap kondisi **UI/UX, struktur HTML, sistem styling CSS, komponen interaktif, state JavaScript, kontrak API `pywebview`, serta catatan UX/teknis yang ada saat ini** di folder `c:\projek aplikasi omi\frontend\` sebagai acuan untuk proses **redesign UI**.

---

## 1. Konteks Runtime & Batasan Teknis Redesign

Sebelum merancang ulang UI, penting untuk memahami lingkungan tempat UI ini berjalan:

* **Host Desktop**: **PyWebView** (`main.py`), membungkus **Microsoft Edge WebView2** di Windows (`100% offline-first`).
  * Ukuran jendela awal: `1320 × 840 px` (`min_size: 1024 × 680 px`), warna latar `#FAFAFA`, `text_select=True`.
* **Stack Frontend**: **HTML5 + CSS3 + Vanilla JavaScript ES6+** tanpa bundler (Vite/Webpack), tanpa framework (React/Vue/Tailwind), dan tanpa library chart pihak ketiga (grafik menggunakan **inline SVG** buatan sendiri).
* **Aturan Offline Mutlak**:
  * Jangan bergantung pada CDN eksternal (Google Fonts CDN, Tailwind CDN, FontAwesome CDN, Chart.js CDN, dll.), karena aplikasi sering dijalankan di komputer kasir/toko tanpa koneksi internet.
  * Jika memakai font tambahan, ikon library, atau library chart, asetnya harus dibundel lokal di dalam `frontend/`.
* **Komunikasi Backend**: Memanggil method Python pada kelas `JsApi` (`src/api.py`) secara asinkron melalui `window.pywebview.api.<nama_method>(...)`, dimulai setelah event `pywebviewready` (`waitForBridge()` di `frontend/js/utils.js`).

### Struktur File Frontend
| File | Baris | Peran |
| --- | ---: | --- |
| `frontend/index.html` | 836 | Kerangka shell aplikasi, 4 view utama, mobile bottom nav, toast, dan 5 modal |
| `frontend/css/style.css` | 1.151 | Seluruh stylesheet utama + media query responsif `@media (max-width: 768px)` |
| `frontend/js/utils.js` | 66 | `waitForBridge()`, formatter (`formatRp`, `formatCompactRp`, `formatNum`), `showToast()`, file-lock modal |
| `frontend/js/app.js` | 306 | State global (`allPeriods`, `currentPeriodId`, `currentPeriodData`), router `switchNav()`, pemuat awal periode, modal verifikasi kategori baru |
| `frontend/js/dashboard.js` | 388 | Logika Dashboard rekapan lintas-bulan (`ALL`/`LAST_3`/`LAST_6`/`SINGLE`), perbandingan MoM, bar Pareto, tabel 10 produk + ekspor rekap |
| `frontend/js/pareto.js` | 523 | Filter tabel Pareto (pencarian debounce 180ms, departemen, kelas A/B/C), pagination (50/hal), mode `Top 50 & Flop 50` (omset vs qty), modal quick-edit departemen |
| `frontend/js/pb.js` | 433 | Controller `Order & Stok`: switcher sub-tab `Indogrosir (DC)` vs `TTN (74)`, toggle sumber stok harian vs bulanan, kalkulasi live `pbOrderOverrides`, ekspor Excel PB |
| `frontend/js/ttn.js` | 455 | Controller pelacakan stok `TTN (74)`: snapshot per tanggal, KPI OOS/Defisit, filter status, pencarian debounce 200ms, modal riwayat perubahan stok per PLU, impor/ekspor LPP |
| `frontend/js/trend.js` | 536 | Pencarian produk autocomplete (keyboard nav + debounce 220ms), pemilih tahun, toggle Rp vs Pcs, renderer grafik garis SVG 12 bulan + tooltip + rekomendasi strategis |
| `frontend/js/periods.js` | 99 | Modal `#periods-modal`: daftar periode tersimpan, trigger upload Excel bulanan, hapus periode |

> **Urutan pemuatan skrip di `index.html`**: `utils.js` → `dashboard.js` → `pareto.js` → `ttn.js` → `trend.js` → `pb.js` → `periods.js` → `app.js`. Seluruh fungsi dipanggil langsung melalui atribut inline HTML (`onclick="..."`, `oninput="..."`, `onchange="..."`).

---

## 2. Design System & Token Visual Saat Ini (`frontend/css/style.css`)

Saat ini CSS belum menggunakan variabel `:root`, melainkan nilai warna dan ukuran yang ditulis langsung (*hardcoded*), serta masih cukup banyak *inline style* di `index.html` dan string HTML di JS.

### A. Palet Warna
| Kategori | Token / Peran | Kode Hex | Pemakaian Saat Ini |
| --- | --- | --- | --- |
| **Netral / Surface** | App Background | `#FAFAFA` | Latar `.main-content`, `body`, dan `background_color` PyWebView |
| | Card / Panel Surface | `#FFFFFF` | Sidebar, header, `.card`, `.table-container`, `.chart-box`, modal |
| | Subtle Surface / Table Head | `#F8FAFC` / `#FAFBFB` | Header tabel (`th`), `.table-footer`, `.table-mode-bar`, input, kotak ringkasan modal |
| | Border Utama | `#E2E8F0` / `#CBD5E1` | Border card, sidebar, header, tombol sekunder, input |
| | Divider Lembut | `#F1F5F9` | Garis antarbaris tabel (`td`), pembatas brand/footer sidebar |
| **Tipografi** | Teks Primer | `#0F172A` | Judul, angka KPI, nama produk, tombol utama (`btn-primary`), background toast/tooltip |
| | Teks Sekunder | `#334155` / `#475569` | Isi sel tabel, tombol navigasi non-aktif, label filter |
| | Teks Muted / Hint | `#64748B` / `#94A3B8` | Subjudul, `.card-title`, `.card-sub`, placeholder/empty state |
| **Semantik** | **Kelas A / Bahaya / OOS** | `#DC2626` | Bar Kelas A, KPI OOS, badge `.badge-a` & `.badge-down` (bg `#FEF2F2`/`#FEE2E2`, border `#FECACA`/`#FCA5A5`) |
| | **Kelas B / Peringatan / Menipis** | `#D97706` / `#F59E0B` / `#EA580C` | Bar Kelas B, KPI Stok Menipis, badge `.badge-b` & `.badge-warning` (bg `#FFFBEB`/`#FFF7ED`) |
| | **Kelas C / Netral** | `#475569` / `#64748B` / `#94A3B8` | Bar Kelas C, badge `.badge-c` (bg `#F1F5F9`, border `#CBD5E1`) |
| | **Sukses / Stok Aman / TTN / Daily PB** | `#059669` / `#10B981` / `#16A34A` | Status dot, banner hijau PB Harian & TTN, garis rata-rata grafik tren, `.badge-up` (bg `#ECFDF5`/`#DCFCE7`) |
| | **Info / Grafik Tren / MoM** | `#2563EB` / `#0EA5E9` / `#0284C7` | Garis/area grafik tren 12 bulan, bar progress MoM, `.badge-stable` (bg `#EFF6FF`) |
| | **Stok Berlebih / Overload** | `#7C3AED` / `#7E22CE` | KPI & pill `Berlebih` (`Modal Tertahan`), bg `#F3E8FF`, border `#DDD6FE` |

### B. Tipografi, Ukuran & Radius
* **Font Utama**: `-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`
  * Base font: `13px`, `line-height: 1.5`
  * Angka KPI (`.card-value`): `22px`, `font-weight: 700`, `letter-spacing: -0.3px` (`17px` di mobile)
  * Tabel & toolbar: `12px`; header tabel (`th`) & label pill: `10px–11px` uppercase
* **Font Angka & Kode (`td.num`, PLU)**: `ui-monospace, SFMono-Regular, Menlo, monospace` dengan `font-variant-numeric: tabular-nums`
* **Border Radius**: Card/Modal `12px`, Banner/InputBox/NavBtn `8px`–`10px`, Tombol & Toggle `6px`–`7px`, Badge `4px`–`5px`, Pill penuh `999px`/`9999px`
* **Shadow**: Card sangat tipis (`0 1px 3px rgba(0,0,0,0.02)`), Dropdown/Modal `0 20px 25px -5px rgba(0,0,0,0.1)`, Backdrop modal `rgba(15,23,42,0.4)` + `backdrop-filter: blur(2px)`.

### C. Layout Shell Global
```text
+-------------------------------------------------------------------------+
| .sidebar (250px fixed) | .main-content (flex: 1, overflow-y: auto)      |
|------------------------+------------------------------------------------|
| .brand                 | .header (height: 62px, bg: #FFFFFF)            |
|  [P] Pareto Studio     |  #page-title-text | Periode: [select] [Kelola] |
|  #store-label          |------------------------------------------------|
|                        | .view-container.active (padding: 24px 28px)    |
| .nav-section (4 tab)   |  gap: 20px, flex-direction: column             |
|  - Dashboard           |                                                |
|  - Analisis Pareto     |  (Isi View 1 / View 2 / View 3 / View 4)       |
|  - Order & Stok        |                                                |
|  - Tren 12 Bulan       |                                                |
|                        |                                                |
| .sidebar-footer        |                                                |
|  ● Terkoneksi | v2.5   |                                                |
+-------------------------------------------------------------------------+
```

* **Responsivitas Mobile (`@media (max-width: 768px)`)**:
  * `.sidebar` disembunyikan, digantikan `#mobile-bottom-nav` fixed di bawah (`height: 60px`, 4 tombol tab).
  * `.header` bertumpuk vertikal (`flex-direction: column`), `.header-divider` disembunyikan.
  * `.kpi-grid` berubah dari 4 kolom menjadi **2 kolom**.
  * `.table-container` memiliki `overflow-x: auto`, seluruh sel tabel `white-space: nowrap`.
  * `.trend-card` berubah dari `1fr 340px` menjadi 1 kolom.

---

## 3. Rincian Setiap Halaman (4 View Utama)

### View 1: Dashboard (`#view-dashboard`, `dashboard.js`)
Menyajikan ringkasan eksekutif yang bisa beralih antara agregasi multi-bulan (dinamis mengikuti jumlah periode di DB) dan bulan tunggal aktif.

1. **Scope Control Bar (`#dashboard-scope-bar`)** — Card aksen border kiri biru `#2563EB`:
   * Pill cakupan (`#dash-scope-pills`): `Semua Bulan (N)`, `3 Bulan Terakhir`, `6 Bulan Terakhir`, `Bulan Aktif` (`setDashboardScope`).
   * Badge status cakupan (`#dash-scope-badge`), misal `Rekapan 3 Bulan: Juni 2026 – Agustus 2026`.
   * Tombol aksi kanan: `Ekspor Rekap Excel` (`#btn-export-dash-recap`).
2. **KPI Grid 4 Kolom (`.kpi-grid`)**:
   * **Kartu 1**: Total Penjualan / Akumulasi `N` Bulan (`#kpi-total-title`, `#kpi-total-sales`, `#kpi-total-qty` — menampilkan rata-rata omset/bulan jika multi-bulan).
   * **Kartu 2**: Kelas A Vital + badge `80% OMSET` (`#kpi-a-sales`, `#kpi-a-sku` + jumlah SKU `Konsisten A`).
   * **Kartu 3**: Kelas B Sekunder + badge `15% OMSET` (`#kpi-b-sales`, `#kpi-b-sku` + jumlah SKU `Naik Kelas`).
   * **Kartu 4**: Kelas C Pelengkap + badge `5% OMSET` (`#kpi-c-sales`, `#kpi-c-sku` + jumlah SKU `Turun Kelas`).
3. **Baris Visualisasi 2 Kolom (`repeat(auto-fit, minmax(320px, 1fr))`)**:
   * **Kiri (`#dash-monthly-comparison-card`)**: Daftar bar horizontal pertumbuhan omset antar-bulan (*Month-over-Month*), menampilkan nama bulan, jumlah SKU, total omset Rp, badge persentase pertumbuhan (`+x.x%` / `-x.x%` / `Awal`), dan bar gradien biru proporsional terhadap omset bulan tertinggi.
   * **Kanan**: Card **Proporsi Distribusi Omset Pareto (80 / 15 / 5)** berisi stacked horizontal bar (`#bar-a`, `#bar-b`, `#bar-c`) dan legenda jumlah SKU + % omset per kelas.
4. **Tabel Ringkas Produk & Pergerakan Kelas (`.table-container`)**:
   * Toolbar: Judul `#dash-table-title`, 4 pill filter pergerakan (`🏆 Top 10 Terlaris`, `⭐ Konsisten Kelas A`, `📈 Naik Kelas`, `📉 Turun Kelas`), serta tombol shortcut `Lihat Seluruh Barang →` ke tab Pareto.
   * **8 Kolom Tabel (`#dashboard-top10-body`, maksimal 10 baris)**:
     `#` | `PLU` | `Nama Barang` (+ status label pergerakan) | `Kelas & Riwayat` (badge kelas + riwayat huruf mis. `A → A → A`) | `Terjual` (+ rata-rata/bln) | `Total Omset` (+ rata-rata/bln) | `% Kumulatif` | `Aksi` (tombol `Lihat Tren`).

---

### View 2: Analisis Pareto (`#view-pareto`, `pareto.js`)
Eksplorasi katalog SKU per periode laporan bulanan yang dipilih di `#global-period-select`.

1. **Mode & Dual-Metric Strip (`#pareto-mode-bar`)**:
   * Pill mode (`#pareto-mode-pills`): `📋 Semua Barang` (`ALL`) vs `⚖️ Top 50 & Flop 50` (`TOP_FLOP`).
   * Toggle metrik kondisional (`#pareto-metric-container`, hanya tampil di mode `TOP_FLOP`): `💰 Omzet Rp` vs `📦 Kuantitas Pcs`.
   * Teks info kanan (`#pareto-mode-desc-text`).
2. **Toolbar Filter 1 Baris (`.table-toolbar`)**:
   * Input cari nama/PLU (`#pareto-search`, debounce `180ms`).
   * Dropdown departemen (`#pareto-category-select`): Semua Departemen + 8 kategori (`GROSIR_74`, `ROKOK`, `MINUMAN`, `SEMBAKO`, `SNACK`, `PERSONAL_CARE`, `HOME_CARE`, `GENERAL`).
   * Pill kelas Pareto (`#pareto-class-pills`): `Semua Kelas`, `Kelas A`, `Kelas B`, `Kelas C`.
   * Tombol `Ekspor Excel` (`exportCurrentPeriodExcel()` — ikut memfilter sesuai departemen terpilih).
3. **Tabel 10 Kolom (`#pareto-table`)**:
   * Kolom: `#` (atau badge `Top #n` / `Flop #n`), `PLU`, `Nama Produk`, `Departemen` (badge interaktif bertanda `✎` yang membuka modal `#quick-edit-category-modal`), `Kelas`, `Terjual`, `Harga (Rp)`, `Omset (Rp)`, `% Kum.`, `Aksi` (`Tren`).
   * Pada mode `TOP_FLOP`, tabel menyisipkan 2 baris banner pemisah full-width (`.divider-top-50` kuning/amber & `.divider-flop-50` merah).
4. **Pagination Footer (`.table-footer`)**:
   * Mode `ALL`: 50 item/halaman, info rentang (`Menampilkan 1-50 dari X barang`), tombol `Sebelumnya` / `Selanjutnya`, info `Hal X / Y`.
   * Mode `TOP_FLOP`: 100 item sekaligus dalam 1 halaman (`Sebelumnya`/`Selanjutnya` disabled).

---

### View 3: Order & Stok (`#view-pb`, `pb.js` + `ttn.js`)
Menggabungkan operasional pemesanan barang Indogrosir dan pemantauan barang konsinyasi/grosir TTN (PLU 74).

1. **Header Sub-Tab Bar & Notice YCG**:
   * Pill switcher (`#pb-subtab-pills`): `🏢 Order PB Indogrosir (DC)` vs `🌾 Pantauan Stok TTN (74)`.
   * Badge notice statis: `✓ Produk YCG dikecualikan otomatis dari kalkulasi PB & Stok TTN`.

#### Sub-Panel 3A: Order PB Indogrosir (`#pb-panel-indogrosir`, `pb.js`)
* **Data Source Control Bar (`#pb-source-banner`)**:
  * Aksen border kiri hijau `#10B981` (saat memakai sesi stok harian aktif) atau biru `#0284C7` (mode fallback periode bulanan).
  * Menampilkan sumber file aktif (`#pb-source-title`, `#pb-source-badge`, `#pb-source-desc`).
  * 2 Tombol aksi: Toggle sumber (`#btn-pb-fallback`) dan `+ Unggah Laporan Stok PB Hari Ini` (`#btn-upload-daily-pb`).
* **KPI Grid 4 Kolom**:
  * **Est. Kebutuhan Modal Order** (`#pb-kpi-budget` & `#pb-kpi-units` — **berubah real-time** saat staf mengedit kolom `Order (Pcs)`).
  * **Stok Habis Total (OOS)** (`#pb-kpi-oos`, merah `#DC2626`).
  * **Stok Menipis** (`#pb-kpi-a-kritis` & `#pb-kpi-reorder-sub`, oranye `#EA580C`).
  * **Stok Berlebih** (`#pb-kpi-overload` & `#pb-kpi-overload-sub` `Tertahan: Rp ...`, ungu `#7C3AED`).
* **Toolbar & Tabel 9 Kolom (`#pb-table`)**:
  * Toolbar: Input cari `#pb-search` (tanpa debounce di handler `oninput`), 4 pill filter status (`Semua Restock`, `🚨 Habis (OOS)`, `⚡ Menipis`, `🟣 Berlebih`), tombol `Ekspor Formulir PB Indogrosir` (`#btn-export-pb`).
  * Kolom tabel: `#` | `PLU` | `Nama Produk` (beserta badge status `Habis`/`Menipis`/`Aman`/`Berlebih` + subteks live `Est. Biaya: Rp ...`) | `Departemen` | `Kelas` | `Sisa Stok` | `PKM` | `Terjual` | `Order (Pcs)` (berisi `<input type="number" min="0">` lebar `82px`).
  * Footer (`#pb-footer-info`, `#pb-footer-budget`).
  * **Catatan penting state**: Edit manual pada input `Order (Pcs)` disimpan di memori JS (`pbOrderOverrides`) untuk ekspor Excel dan **belum disimpan ke database SQLite**. Tabel ini juga merender seluruh item hasil filter sekaligus tanpa pagination.

#### Sub-Panel 3B: Pantauan Stok TTN 74 (`#pb-panel-ttn`, `ttn.js`)
* **Header Section Bar**: Card aksen border kiri hijau `#10B981` dengan judul + badge `Multi-Snapshot`, tombol `Ekspor Excel` (`#btn-ttn-export`) dan `+ Impor LPP Harian` (`#btn-ttn-import`).
* **KPI Grid 4 Kolom**: `Total SKU TTN` (`#ttn-kpi-total`), `Stok Tersedia` (`#ttn-kpi-in-stock`), `Stok Habis (OOS)` (`#ttn-kpi-oos`), `Tingkat OOS` (`#ttn-kpi-oos-rate` + badge dinamis `Kritis`/`Perhatian`/`Optimal`).
* **Toolbar & Tabel 9 Kolom (`#ttn-table`)**:
  * Toolbar: Input cari `#ttn-search-input` (debounce `200ms`), dropdown `#ttn-date-select` untuk berpindah antar tanggal snapshot, 3 pill status dengan counter dinamis (`Semua (N)`, `🟢 Tersedia (N)`, `🔴 Habis (OOS) (N)`).
  * Kolom tabel: `#` | `PLU` | `Nama Barang TTN` | `Kelas` | `Stok Akhir` | `Terjual` | `Omzet (Rp)` | `Status` (`DEFISIT (angka)` / `HABIS (OOS)` / `TERSEDIA`) | `Aksi` (tombol `Riwayat` membuka `#ttn-history-modal`).
  * Footer: `#ttn-count-info` dan `#ttn-footer-total-sales`.

---

### View 4: Tren 12 Bulan (`#view-trend`, `trend.js`)
Menampilkan performa penjualan satu produk pilihan sepanjang 12 bulan kalender dalam 1 tahun.

1. **Search & Year Card**:
   * Smart search bar (`#trend-smart-search`, `height: 38px`) dengan ikon kaca pembesar, tombol clear `✕` (`#trend-search-clear`), navigasi keyboard (`ArrowUp`, `ArrowDown`, `Enter`, `Escape`), dan dropdown autocomplete mengambang (`#trend-autocomplete-dropdown`, maks 25 hasil, menampilkan badge kelas `[A/B/C]`, nama, PLU, penanda `Fresh Titan` / `Reguler DC`, omset, dan qty).
   * Pemilih tahun multi-tahun (`#trend-year-select`).
2. **Grid Utama 2 Kolom (`.trend-card`: `1fr 340px`)**:
   * **Kiri — Box Grafik SVG (`.chart-box`)**:
     * Header: Nama produk (`#trend-item-name`), subjudul PLU & tahun (`#trend-item-sub`), toggle metrik `💰 Omset (Rp)` vs `📦 Kuantitas (Pcs)` (`.metric-toggle-group`), serta legenda warna titik kelas Pareto (A merah, B kuning, C abu-abu).
     * Kanvas `#trend-svg` (`viewBox="0 0 700 240"`, tinggi `240px`):
       * 5 garis grid horizontal + label sumbu Y.
       * Garis putus-putus hijau rata-rata penjualan + label nilai rata-rata di kanan atas garis.
       * Area gradasi biru di bawah garis (`#2563EB` opacity `0.22 → 0`) + garis kurva lurus berwarna `#2563EB`.
       * 12 label bulan di sumbu X (abu-abu pudar jika bulan belum punya data).
       * Setiap titik aktif memiliki lingkaran berwarna kelas Pareto (`r=5.5`), pill tag nilai melayang tepat di atas titik (`[A] Rp 12,3 Jt`), serta hitbox `r=16` untuk memunculkan tooltip gelap mengambang (`#trend-tooltip`: bulan, kelas, omset, qty terjual, sisa stok, dan PKM jika > 0).
     * Footer penjelasan garis & titik.
   * **Kanan — Side Info Box (`.side-info-box`)**:
     * **Ringkasan Metrik**: Akumulasi Omset (`#metric-year-sales`), Total Terjual (`#metric-year-qty`), Bulan Aktif Penjualan (`#metric-active-months`).
     * **Rekomendasi Strategis**: Badge status (`#rec-badge`: `badge-up`/`badge-down`/`badge-stable`), judul singkat (`#rec-headline`), dan paragraf saran tindakan (`#rec-body`).

---

## 4. Sistem Modal & Notifikasi (`frontend/index.html`)

| Elemen / ID | Lebar | Pemicu | Fungsi |
| --- | --- | --- | --- |
| `#toast` (`#toast-text`) | max `480px` | `showToast(msg, isError)` | Notifikasi melayang di kanan bawah selama 3,5 detik (`#0F172A` normal, `#DC2626` error). |
| `#periods-modal` | `780px` | Tombol `📅 Kelola Periode` di header | Daftar seluruh periode di DB (ID, Periode, Toko, SKU, Omset, Tgl Impor), tombol `+ Unggah File Laporan Excel`, dan tombol `Hapus` per periode. |
| `#quick-edit-category-modal` | `440px` | Klik badge departemen di tabel Pareto | Preview PLU & nama barang, dropdown 8 departemen standar, simpan permanen lintas periode via `save_custom_categories`. |
| `#file-lock-modal` | `440px` | Error kunci file Excel (`is_locked`) | Peringatan jika file `.xls`/`.xlsx` target impor/ekspor masih terbuka di Microsoft Excel. |
| `#category-verification-modal` | `720px` | Otomatis pasca upload jika ada item tak terklasifikasi | Tabel massal `PLU | Nama Barang | Select Departemen` + tombol `Lewati (Simpan Default)` / `Simpan & Terapkan`. |
| `#ttn-history-modal` | `620px` | Klik tombol `Riwayat` di tabel TTN | Ringkasan snapshot terkini + tabel kronologis `Tanggal | Sisa Stok | Terjual | Status | Perubahan Stok (+Restock / -Penurunan)`. |

---

## 5. Kontrak API Backend & ID Elemen Kritis

Jika UI didesain ulang namun tetap memakai file JS dan backend Python (`src/api.py`) yang ada, pastikan seluruh endpoint JS-Python dan elemen ID kunci tetap terjaga atau dipetakan ulang:

### Daftar Endpoint `window.pywebview.api.*` yang Dipanggil Frontend
* **Periode & Upload**: `get_periods()`, `get_period_data(period_id)`, `upload_excel_dialog()`, `delete_period_by_id(period_id)`
* **Dashboard Rekap**: `get_multi_period_recap(start_period_id, end_period_id)`, `export_recap_excel(start_period_id, end_period_id)`
* **Pareto & Kategori**: `get_top_flop_pareto_data(period_id, metric)`, `export_pareto_excel(period_id, category_filter)`, `get_standard_categories()`, `save_custom_categories(mappings)`
* **Order PB Indogrosir**: `get_active_pb_session_info()`, `upload_pb_session_dialog()`, `get_pb_data(period_id, category_tab, class_filter, urgency_filter, search_query, max_budget, stock_filter, channel_tab, use_session)`, `export_pb_excel(..., order_overrides)`
* **Stok TTN**: `get_ttn_stock_tracking(report_date, status_filter, search_query, period_id)`, `import_daily_pareto_dialog()`, `export_ttn_stock_excel(report_date)`
* **Tren 12 Bulan**: `get_available_years()`, `search_trend_items(query, class_filter, cat_filter, period_id, limit)`, `get_item_trend(plu, year)`

---

## 6. Audit UX, Inkonsistensi & Peluang Perbaikan untuk Redesign

Berikut beberapa temuan konkret dari kode UI saat ini yang layak diperbaiki dalam rancangan baru:

1. **Global Period Picker di Top Header Terlalu Dominan / Membingungkan Konteks**:
   * `#global-period-select` selalu tampil di header atas untuk semua tab, padahal pada **Order PB Harian** (saat sesi harian aktif) & **Pantauan TTN** (memakai dropdown snapshot tanggal sendiri) & **Dashboard** mode `Semua Bulan`, pemilihan periode di header tidak mencerminkan sumber data aktif tab tersebut.
   * **Saran redesign**: Jadikan header atas lebih kontekstual atau pisahkan antara *Global Action* (`Kelola Arsip / Upload Data`) dengan *Filter Periode* di tab yang relevan (Dashboard & Analisis Pareto).
2. **Banyak Inline Styles & Belum Ada Design Token CSS (`:root`)**:
   * Banyak komponen di `index.html`, `dashboard.js`, `pb.js`, `ttn.js`, dan `trend.js` memakai `style="..."` inline. Memindahkan token warna, spasi, elevasi, dan ukuran ke CSS Variables akan memudahkan konsistensi visual maupun mode tampilan berbeda.
3. **Sisa CSS Legacy / Tidak Terpakai di `frontend/css/style.css`**:
   * Class `.pb-channel-card` (L329–348), `.smart-banner` (L626–654), `.radar-alert-card` (L656–716), `.portfolio-card` / `.portfolio-metrics-grid` (L719–755), dan `.badge-qual-*` (L762–769) ada di CSS namun tidak dipakai lagi oleh DOM `index.html`. Bisa dibersihkan saat redesign.
4. **Keterbatasan Grafik SVG Tren 12 Bulan (`trend.js`)**:
   * Badge pill angka (`[A] Rp 12,3 Jt`) digambar di atas setiap titik tanpa deteksi tabrakan (*collision avoidance*), sehingga jika dua bulan berurutan memiliki nilai mirip atau berdekatan, label pill berisiko saling menimpa.
   * Rasio SVG dipatok `700x240`, dan interaksi hanya sebatas hover node (`tooltip`) tanpa garis crosshair vertikal.
5. **Tabel Operasional Belum Mendukung Sorting & Kontrol Filter PB Tersembunyi**:
   * Tabel `#pareto-table`, `#pb-table`, dan `#ttn-table` belum mendukung klik header kolom untuk mengurutkan (*sorting*).
   * Tabel `#pb-table` belum menggunakan pagination maupun pencarian ber-debounce, dan parameter `category_tab` / `class_filter` yang sudah didukung backend `get_pb_data()` belum memiliki kontrol UI di halaman PB.
   * Quick-edit kategori departemen baru bisa diakses dari kolom `Departemen` di `#view-pareto`, belum tersedia di Dashboard maupun PB.
6. **Ketidakkonsistenan Modal & State Memori**:
   * Tombol `Escape` dan klik backdrop saat ini baru ditangani pada `#ttn-history-modal` (`ttn.js:437–454`), belum seragam untuk modal lain (`#periods-modal`, `#quick-edit-category-modal`, `#category-verification-modal`, `#file-lock-modal`).
   * Perubahan angka manual pada input `Order (Pcs)` di tab PB hanya hidup di memori JS (`pbOrderOverrides`) dan belum ditandai secara visual mana baris yang sudah di-override oleh staf vs nilai rekomendasi otomatis (serta belum tersimpan ke DB jika aplikasi ditutup).
   * Di `app.js:65–66`, saat tab `Order & Stok` dibuka, `checkPbSessionStatus()` dan `loadPbData()` dijalankan paralel tanpa `await`, sehingga berisiko memicu update banner dua kali.
7. **Empty State & Onboarding Belum Terpadu**:
   * Saat baru terinstal atau belum ada file harian/bulanan (misalnya TTN kosong atau PB harian belum diunggah), UI hanya menampilkan teks abu-abu di tengah tabel (`Memuat data...` / `Belum ada data...`), belum ada *empty-state card* yang memandu kasir langkah mana yang harus diklik terlebih dahulu (upload LPP vs upload Pareto bulanan).
