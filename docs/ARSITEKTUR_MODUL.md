# Dokumentasi Arsitektur Modul — Pareto Studio v3.5.2

> **Versi Aplikasi:** `v3.5.2` | **Base Runtime Minimum:** `v3.4` (`SistemParetoToko.exe`)  
> **Arsitektur:** 100% Offline-First Desktop App (`Python` + `PyWebView / WebView2` + `SQLite` lokal + `Vanilla JS` + `Tailwind CSS` terkompilasi offline)  
> **Target Pembaca:** Engineer internal, maintainer fitur baru, dan pengembang patch rilis toko.

---

## 1. Ringkasan Arsitektur v3.5.2

**Pareto Studio v3.5.2** adalah aplikasi desktop analitik ritel minimarket (OMI) yang dirancang berjalan **100% lokal tanpa ketergantungan internet/CDN** di komputer operasional toko Windows. Seluruh pengolahan data laporan Pareto bulanan, LPP By Divisi harian, Planogram MODIS, pelacakan stok TTN (Titan / Grosir 74), hingga rekomendasi Order Purchase Booking (PB) Indogrosir dieksekusi lokal di Python dan disimpan permanen di database SQLite `data/pareto_store.db`.

### Prinsip Desain Inti

1. **100% Offline-First (Zero CDN):** Seluruh aset antarmuka (`frontend/css/tailwind.min.css`, 4 stylesheet modular, 9 modul JS, serta ikon SVG inline) dibundel lokal. Baik `build_exe.py` maupun `src/updater.py` menolak segala URL eksternal (`http://`, `https://` selain namespace XML `www.w3.org/`, maupun CDN publik).
2. **Modularitas Domain dengan Zero-Break Facade:** Pada v3.5.2, empat file monolitik Python (`database.py`, `parser.py`, `pb_engine.py`, `api.py`), satu stylesheet besar (`style.css`), dan controller PB (`pb.js`) dipecah menjadi sub-paket domain yang terfokus tanpa merusak satu pun kontrak import lama, binding PyWebView, atau suite pengujian.
3. **Sterilitas Data Bulanan vs Operasional Harian:** Data arsip bulanan resmi (`periods`, `items`) diisolasi ketat dari snapshot LPP harian (`lpp_snapshots`, `lpp_snapshot_items`), sesi stok PB harian (`pb_sessions`, `pb_session_items`), dan status centang operasional (`pb_checked_items`).
4. **Kompatibel 1-Klik Hot-Patch dari Base Installer v3.4:** File update ringan `dist/Pareto_Update_v3.5.2.zip` (~245,7 KB) dapat langsung dipasang dari menu **Update** di dalam aplikasi pada instalasi dasar `v3.4+` tanpa uninstall, tanpa rebuild `.exe`, dan tanpa menyentuh `data/pareto_store.db`.

---

## 2. Peta Struktur Folder & Tabel Tanggung Jawab Modul

### 2.1 Peta Struktur Folder Lengkap (`root`, `src/`, `frontend/`)

```text
c:\projek aplikasi omi\
├── main.py                             (369 baris)  Entry point, Hot-Patch Bootstrapper & _OverrideSrcMetaFinder
├── build_patch.py                      (175 baris)  Packager patch 1-klik dist/Pareto_Update_v<ver>.zip
├── build_exe.py                        (303 baris)  Builder Windows standalone PyInstaller (--onedir --noconsole)
├── data/
│   └── pareto_store.db                              Database SQLite lokal (TIDAK PERNAH masuk patch)
├── docs/
│   └── ARSITEKTUR_MODUL.md                          Dokumen arsitektur ini
│
├── src/                                (37 file .py)
│   ├── __init__.py                       (3 baris)  Inisialisasi paket src
│   ├── version.py                       (39 baris)  Single source of truth APP_VERSION="3.5.2", BASE_RUNTIME_VERSION="3.4"
│   ├── updater.py                      (524 baris)  Validasi ZIP/SHA-256/py_compile/0-CDN, atomic swap, rollback
│   │
│   ├── database.py                     (113 baris)  [Facade] Re-export 76 simbol DB + category_engine/stdlib
│   ├── db/                                          Sub-paket persistensi SQLite (8 file, 4.378 baris)
│   │   ├── __init__.py                 (178 baris)  Agregator ekspor internal paket src.db
│   │   ├── connection.py               (987 baris)  Path DB, _resolve_facade, get_connection, init_db (11 tabel) & migrasi
│   │   ├── periods.py                  (973 baris)  CRUD periods/items, tren 12 bulan, lookup multi-periode
│   │   ├── ttn.py                      (708 baris)  Pelacakan & riwayat stok TTN (Grosir 74 / Divisi 550)
│   │   ├── lpp_snapshots.py            (530 baris)  Snapshot LPP By Divisi harian (19 kolom Qty/Rp) & live stock map
│   │   ├── categories.py               (448 baris)  Pembelajaran kategori kustom & jenis barang TTN
│   │   ├── pb_sessions.py              (306 baris)  Sesi PB harian + CRUD checklist "Sudah Di-PB" (pb_checked_items)
│   │   └── modis.py                    (248 baris)  Master rak & penempatan 1-to-many Planogram MODIS + YCG lookup
│   │
│   ├── parser.py                        (68 baris)  [Facade] Re-export 31 simbol parser
│   ├── parsers/                                     Sub-paket parser laporan (5 file, 1.947 baris)
│   │   ├── __init__.py                  (71 baris)  Agregator ekspor paket src.parsers
│   │   ├── pareto_parser.py            (618 baris)  Ekstraksi & validasi laporan Pareto / penjualan & stok
│   │   ├── io_utils.py                 (508 baris)  Reader XLS/XLSX/HTML/CSV, deteksi file lock & tipe laporan
│   │   ├── lpp_parser.py               (446 baris)  Parser LPP By Divisi (deteksi dinamis kolom 21 vs 22)
│   │   └── modis_parser.py             (304 baris)  Parser workbook multi-sheet Planogram MODIS
│   │
│   ├── pb_engine.py                     (59 baris)  [Facade] Re-export 25 simbol mesin PB & kategori
│   ├── pb/                                          Sub-paket mesin rekomendasi PB (4 file, 1.452 baris)
│   │   ├── __init__.py                  (35 baris)  Agregator ekspor paket src.pb
│   │   ├── recommender.py              (817 baris)  Kalkulasi Order PB Dual-Axis v3.5.1, include_bkl, pack size, awal bulan
│   │   ├── stock_health.py             (342 baris)  CATEGORY_CONFIG, velocity tier, safety/min/max stock & kualifikasi
│   │   └── exporter.py                 (258 baris)  Ekspor formulir cetak PB Excel (.xlsx) & ringkasan WhatsApp
│   │
│   ├── api.py                           (97 baris)  [Facade] Kelas JsApi (49 method) menyatukan 6 mixin + re-export simbol
│   ├── api_modules/                                 Sub-paket jembatan JS <-> Python (7 file, 3.479 baris)
│   │   ├── __init__.py                  (25 baris)  Ekspor 6 mixin + helper deteksi file lock
│   │   ├── pb_api.py                 (1.398 baris)  PbApiMixin (12 method): LPP, PB harian, session_key, checklist PB, ekspor
│   │   ├── pareto_api.py               (845 baris)  ParetoApiMixin (10 method): periode, Pareto, Top/Flop 50, rekap lintas-bulan
│   │   ├── ttn_api.py                  (450 baris)  TtnApiMixin (3 method): impor harian TTN, pelacakan & ekspor TTN
│   │   ├── planogram_api.py            (273 baris)  PlanogramApiMixin (4 method): upload MODIS, ringkasan, audit rak & ekspor
│   │   ├── dialogs.py                  (265 baris)  DialogsUpdaterMixin (9 method): file dialog, get_db_info, updater & restart
│   │   └── trend_api.py                (223 baris)  TrendApiMixin (9 method): tren 12 bulan, pencarian produk & kategori kustom
│   │
│   ├── category_engine.py            (1.111 baris)  Taksonomi ritel OMI, deteksi TTN/YCG/BKL/Non-Ritel & pack size
│   ├── planogram_engine.py             (642 baris)  Mesin Audit Rak & Planogram MODIS + ekspor Excel 2-sheet
│   ├── recap_engine.py                 (632 baris)  Konsolidasi rekapitulasi Pareto lintas-bulan & ekspor Excel
│   ├── pareto_engine.py                (440 baris)  Kalkulasi klasifikasi ABC 80/15/5, Top/Flop 50 & ekspor Pareto
│   ├── chart_engine.py                 (325 baris)  Utilitas helper grafik / visualisasi legacy
│   └── recommendation_engine.py        (320 baris)  Mesin rekomendasi arah tren & laju pertumbuhan MoM
│
└── frontend/                           (17 file; 16 file masuk patch ZIP)
    ├── index.html                    (1.063 baris)  Shell SPA 4 tab utama, modal, sidebar offline & kontrak ID DOM
    ├── css/
    │   ├── tailwind.min.css            (417 baris)  Bundle Tailwind v3.4.17 terkompilasi offline (0 CDN)
    │   ├── base.css                    (252 baris)  Reset, tipografi, layout app, sidebar, header & animasi refresh
    │   ├── components.css              (615 baris)  Tombol, badge, kartu KPI, tabel, modal, toast & style checklist PB
    │   ├── views.css                   (374 baris)  Style spesifik Dashboard, Pareto Top/Flop, PB, TTN, Planogram & Trend
    │   ├── responsive.css              (215 baris)  Navigasi bawah mobile & aturan @media (max-width: 768px)
    │   ├── style.css                     (4 baris)  [Facade] 4 baris @import ke base/components/views/responsive.css
    │   └── input.css                     (3 baris)  Sumber directive @tailwind (dev-only, dikecualikan dari patch ZIP)
    └── js/                                          9 modul JS (urutan muat deterministik di index.html)
        ├── utils.js                     (66 baris)  [1] Formatter Rupiah/angka, toast, inisialisasi bridge & modal utilitas
        ├── dashboard.js                (507 baris)  [2] Dashboard eksekutif lintas-bulan (Semua/3 Bln/6 Bln/Aktif)
        ├── pareto.js                   (726 baris)  [3] Filter Analisis Pareto (MODIS-first, debounce 180ms), Top/Flop 50
        ├── ttn.js                      (559 baris)  [4] Sub-tab 2 Order & Stok: pelacakan & checklist belanja TTN (74)
        ├── trend.js                    (586 baris)  [5] Pencarian pintar & grafik tren 12 bulan per SKU
        ├── planogram.js                (410 baris)  [6] [BARU] Sub-tab 3 Order & Stok: Audit Rak & Planogram MODIS mandiri
        ├── pb.js                     (1.453 baris)  [7] Sub-tab 1 Order & Stok: Order PB Indogrosir + checklist "Sudah Di-PB"
        ├── periods.js                  (167 baris)  [8] Modal Kelola Periode (#periods-modal), upload & hapus periode
        └── app.js                      (676 baris)  [9] Orkestrator global, navigasi 4 tab, F5 refresh, badge versi & tooltip DB
```

### 2.2 Tabel Perbandingan Modularisasi: Sebelum (v3.5.1) vs Sesudah (v3.5.2)

Data baris di bawah terverifikasi langsung dari artefak rilis `Pareto_Update_v3.5.1.zip` dibandingkan dengan file aktual pada disk v3.5.2:

| Area Modularisasi | Sebelum (v3.5.1) | Sesudah — Facade (v3.5.2) | Sesudah — Pecahan Sub-Modul Aktual (v3.5.2) | Dampak Arsitektur |
| :--- | :---: | :---: | :--- | :--- |
| **Database SQLite** | `src/database.py`<br>**3.696 baris** | `src/database.py`<br>**113 baris** (-96,9%) | `src/db/` (**8 file, 4.378 baris**): `__init__.py` (178), `connection.py` (987), `periods.py` (973), `ttn.py` (708), `lpp_snapshots.py` (530), `categories.py` (448), `pb_sessions.py` (306), `modis.py` (248) | Isolasi domain DB + penambahan tabel & CRUD `pb_checked_items` + 76/76 simbol terjaga |
| **Parser Excel/LPP/MODIS** | `src/parser.py`<br>**1.825 baris** | `src/parser.py`<br>**68 baris** (-96,3%) | `src/parsers/` (**5 file, 1.947 baris**): `__init__.py` (71), `pareto_parser.py` (618), `io_utils.py` (508), `lpp_parser.py` (446), `modis_parser.py` (304) | Pemisahan I/O reader vs aturan bisnis LPP, MODIS & Pareto; 31/31 simbol terjaga |
| **Mesin Order PB** | `src/pb_engine.py`<br>**1.397 baris** | `src/pb_engine.py`<br>**59 baris** (-95,8%) | `src/pb/` (**4 file, 1.452 baris**): `__init__.py` (35), `recommender.py` (817), `stock_health.py` (342), `exporter.py` (258) | Pemisahan rumus stok sehat, mesin rekomendasi Dual-Axis, dan formatter ekspor; 25/25 simbol terjaga |
| **Jembatan API PyWebView** | `src/api.py`<br>**3.155 baris** (45 method) | `src/api.py`<br>**97 baris** (-96,9%, 49 method) | `src/api_modules/` (**7 file, 3.479 baris**): `__init__.py` (25), `pb_api.py` (1.398), `pareto_api.py` (845), `ttn_api.py` (450), `planogram_api.py` (273), `dialogs.py` (265), `trend_api.py` (223) | Komposisi 6 Mixin bersih + 4 method baru v3.5.2; 45/45 method lama utuh |
| **Stylesheet Kustom** | `frontend/css/style.css`<br>**1.026 baris** | `frontend/css/style.css`<br>**4 baris** (-99,6%) | `frontend/css/` (**4 modul, 1.456 baris**): `base.css` (252), `components.css` (615), `views.css` (374), `responsive.css` (215) | Pemisahan lapisan desain + style checklist PB + utilitas reusable |
| **Controller PB & Planogram** | `frontend/js/pb.js`<br>**1.635 baris** | — | `frontend/js/pb.js` (**1.453 baris**) + `frontend/js/planogram.js` (**410 baris**, BARU) | Planogram MODIS berdiri mandiri; `pb.js` fokus pada Order PB & checklist "Sudah Di-PB" |

### 2.3 Ringkasan Tanggung Jawab 6 Mixin `JsApi` (`src/api_modules/`)

| Mixin & File | Jumlah Method | Daftar Method Publik & Helper Utama |
| :--- | :---: | :--- |
| **`DialogsUpdaterMixin`** (`dialogs.py`) | 9 | `_get_active_window`, `_resolve_open_file_path`, `_resolve_open_file_paths`, `_resolve_save_file_path`, **`get_db_info`** *(baru)*, `get_app_update_info`, `install_patch_dialog`, `rollback_app_update`, `restart_application` |
| **`ParetoApiMixin`** (`pareto_api.py`) | 10 | `get_periods`, `_enrich_pareto_row`, `get_period_data`, `_import_single_pareto_file`, `upload_excel_dialog`, `delete_period_by_id`, `export_pareto_excel`, `get_top_flop_pareto_data`, `get_multi_period_recap`, `export_recap_excel` |
| **`PbApiMixin`** (`pb_api.py`) | 12 | `_sync_lpp_by_divisi_everywhere`, `upload_lpp_divisi_dialog`, `get_lpp_snapshots`, `upload_pb_session_dialog`, `get_active_pb_session_info`, `clear_pb_session`, `_prepare_pb_dataframe_and_context`, `get_pb_data`, **`get_pb_checked_items`** *(baru)*, **`set_pb_checked_item`** *(baru)*, **`reset_pb_checked_items`** *(baru)*, `export_pb_excel` |
| **`TtnApiMixin`** (`ttn_api.py`) | 3 | `import_daily_pareto_dialog`, `get_ttn_stock_tracking`, `export_ttn_stock_excel` |
| **`PlanogramApiMixin`** (`planogram_api.py`) | 4 | `upload_modis_dialog`, `get_modis_summary`, `get_planogram_audit`, `export_planogram_audit_excel` |
| **`TrendApiMixin`** (`trend_api.py`) | 9 | `get_available_years`, `get_item_trend`, `search_trend_items`, `get_standard_categories`, `check_unclassified_items`, `save_custom_category`, `save_custom_categories`, `save_custom_categories_batch`, `get_custom_categories` |
| **`JsApi` Facade** (`src/api.py`) | +2 | `__init__(self, window=None)` (memanggil `init_db()`), `set_window(self, window)` → **Total 49 method** |

---

## 3. Diagram Alur Data End-to-End

Diagram berikut menggambarkan perjalanan data lengkap dari antarmuka WebView2 menuju jembatan `pywebview.api`, komposisi mixin `JsApi`, lapisan facade + sub-paket domain, hingga penyimpanan lokal SQLite dan berkas Excel/LPP/MODIS.

```mermaid
flowchart LR
    subgraph UI["Frontend WebView2 - 100% Offline"]
        HTML["frontend/index.html"]
        CSS["Modular CSS: tailwind.min + base + components + views + responsive"]
        JS_CORE["app.js, utils.js, periods.js"]
        JS_VIEWS["dashboard.js, pareto.js, ttn.js, trend.js"]
        JS_PB["pb.js & planogram.js (Client Cache & Optimistic UI)"]
    end

    BRIDGE["window.pywebview.api (IPC Bridge Lokal)"]

    subgraph API_LAYER["API Facade & 6 Domain Mixins"]
        JSAPI["src/api.py: JsApi Facade (49 Methods)"]
        M_DLG["dialogs.py: DialogsUpdaterMixin"]
        M_PAR["pareto_api.py: ParetoApiMixin"]
        M_PB["pb_api.py: PbApiMixin"]
        M_TTN["ttn_api.py: TtnApiMixin"]
        M_PLG["planogram_api.py: PlanogramApiMixin"]
        M_TRD["trend_api.py: TrendApiMixin"]
    end

    subgraph ENGINE_LAYER["Zero-Break Facades & Domain Sub-Packages"]
        F_DB["src/database.py → src/db/* (8 modul)"]
        F_PRS["src/parser.py → src/parsers/* (5 modul)"]
        F_PB["src/pb_engine.py → src/pb/* (4 modul)"]
        ENG_OTH["pareto_engine, recap_engine, planogram_engine, category_engine, recommendation_engine"]
        UPD["src/updater.py & main.py (_OverrideSrcMetaFinder)"]
    end

    subgraph STORAGE["Penyimpanan & Berkas Lokal"]
        SQLITE[("SQLite: data/pareto_store.db (11 Tabel)")]
        FILES["Input/Output Excel: Pareto, LPP By Divisi, MODIS, Ekspor .xlsx"]
        PATCH["app_override/active & prev (Hot-Patch ZIP)"]
    end

    HTML --> JS_CORE
    CSS -.-> HTML
    JS_CORE --> BRIDGE
    JS_VIEWS --> BRIDGE
    JS_PB --> BRIDGE

    BRIDGE --> JSAPI
    JSAPI --> M_DLG
    JSAPI --> M_PAR
    JSAPI --> M_PB
    JSAPI --> M_TTN
    JSAPI --> M_PLG
    JSAPI --> M_TRD

    M_DLG --> F_DB
    M_DLG --> UPD
    M_PAR --> F_PRS
    M_PAR --> F_DB
    M_PAR --> ENG_OTH
    M_PB --> F_PRS
    M_PB --> F_PB
    M_PB --> F_DB
    M_TTN --> F_PRS
    M_TTN --> F_DB
    M_PLG --> F_PRS
    M_PLG --> F_DB
    M_PLG --> ENG_OTH
    M_TRD --> F_DB
    M_TRD --> ENG_OTH

    F_DB --> SQLITE
    F_PRS --> FILES
    F_PB --> FILES
    ENG_OTH --> FILES
    UPD --> PATCH
```

> **Catatan Performa Client-Side:** Pada `pb.js` dan `planogram.js`, katalog SKU dimuat **satu kali** dari backend (`get_pb_data` / `get_planogram_audit`) ke cache memori JS (`pbFullItemsCache` / `cachedPlanogramData`). Pencarian teks (debounce 150ms), perpindahan pil status, filter kelas/rak MODIS, toggle *Sembunyikan Sudah Di-PB*, sortir, dan paginasi 50 baris/halaman berjalan 100% di sisi klien (`< 2ms`, 0 roundtrip IPC per ketikan).

---

## 4. Pola Zero-Break Facade & Kompatibilitas Tes

Alih-alih menghapus file-file lama dan memaksa ratusan baris kode/tes melakukan migrasi import besar-besaran, Pareto Studio v3.5.2 mempertahankan **5 thin facade** sebagai pintu gerbang publik yang stabil:

| File Facade | Ukuran v3.5.2 | Alasan Dipertahankan |
| :--- | :---: | :--- |
| `src/database.py` | 113 baris | Menjaga semua import `from src.database import ...` (76 simbol DB + `category_engine` + `pd`/stdlib) serta target `unittest.mock.patch('src.database.*')`. |
| `src/parser.py` | 68 baris | Mengekspor ulang 31 simbol `src.parsers.*` dalam `__all__` secara identik untuk semua modul & unit test parser. |
| `src/pb_engine.py` | 59 baris | Mengekspor ulang 25 simbol `src.pb.*` + helper `src.category_engine` sehingga formula PB dan tes regresi tetap merujuk ke satu nama modul stabil. |
| `src/api.py` | 97 baris | Menyediakan kelas tunggal `JsApi` untuk `webview.create_window(..., js_api=api)` dengan MRO 6 mixin + re-export seluruh simbol modul-level (`webview`, fungsi DB/parser/engine/updater). |
| `frontend/css/style.css` | 4 baris | Berfungsi sebagai `@import` facade untuk kompatibilitas mundur dan pemeriksaan aset, sementara `frontend/index.html` menautkan 4 file CSS modular secara langsung untuk pemuatan paralel tanpa rantai `@import`. |

### 4.1 Mekanisme Monkey-Patch Compatibility (`_resolve_facade` & `_resolve_api`)

Tantangan klasik saat memecah file Python monolitik adalah ketika suite tes melakukan `unittest.mock.patch('src.database.DB_PATH', ...)` atau `patch('src.api.webview')`—jika sub-modul menyimpan referensi lokal langsung (`from src.db.connection import get_connection`), patch pada modul facade tidak akan terlihat oleh sub-modul.

Pareto Studio v3.5.2 menyelesaikan ini dengan **dynamic facade lookup**:

1. **Di lapisan DB (`src/db/connection.py`):**
   - `_resolve_facade(name, default)` memeriksa `sys.modules.get('src.database')` secara dinamis dan mengambil atribut terkini dari facade jika sudah dimuat.
   - Seluruh sub-modul di `src/db/*.py` memanggil `_call_init_db()` dan `_call_get_connection()` (bukan `init_db()`/`get_connection()` lokal langsung), sehingga fault-injection seperti `patch.object(src.database, 'get_connection')` bekerja menembus ke semua 7 sub-modul.
   - `get_db_path()` membaca `src.database.DB_PATH`, `_is_dir_writable`, `_is_file_writable`, dan `_get_base_dir` dari facade jika ada.
   - `set_db_path(path)` melakukan **sinkronisasi 3-arah** (`src.db.connection.DB_PATH`, `src.db.DB_PATH`, dan `src.database.DB_PATH`) agar pembacaan variabel global di modul mana pun selalu konsisten.

2. **Di lapisan API (`src/api_modules/dialogs.py` & seluruh mixin):**
   - `_resolve_api(name, default)` membaca `sys.modules.get('src.api')` pada saat pemanggilan, sehingga `patch('src.api.webview')`, `patch('src.api.apply_patch_zip')`, `patch('src.api.calculate_pb_recommendations')`, dan `patch('src.api.db_set_pb_checked_item')` langsung mencegat eksekusi di dalam mixin mana pun.

3. **Penyesuaian Kedalaman Direktori (`3x os.path.dirname`):**
   - Karena sub-modul kini berada satu tingkat lebih dalam (`src/<subpkg>/<file>.py`), fungsi pencari akar proyek (`_get_base_dir()` di `src/db/connection.py`, `_resolve_input_path()` di `src/parsers/io_utils.py`, dan `restart_application()` di `src/api_modules/dialogs.py`) menggunakan **3x `os.path.dirname(os.path.abspath(__file__))`** untuk kembali tepat ke root workspace.

---

## 5. Arsitektur Fitur Baru v3.5.2

### 5.1 Centang "Sudah Di-PB" (Persistent Checklist + Auto-Check on Copy)

Fitur ini membantu staf toko menandai SKU yang sudah diinput ke aplikasi POS OMI saat melakukan Order PB Indogrosir, dengan status yang **tetap tersimpan walau aplikasi ditutup** namun **otomatis bersih** setiap kali file LPP harian baru diunggah.

#### A. Skema SQLite (`src/db/connection.py` → `init_db()`)

```sql
CREATE TABLE IF NOT EXISTS pb_checked_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_key TEXT NOT NULL,
    plu_norm TEXT NOT NULL,
    plu_raw TEXT DEFAULT '',
    checked_order_qty INTEGER DEFAULT 0,
    checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(session_key, plu_norm)
);
CREATE INDEX IF NOT EXISTS idx_pb_checked_session ON pb_checked_items(session_key);
```

- **CRUD Terisolasi (`src/db/pb_sessions.py`):**
  - `get_pb_checked_items(session_key: str) -> Dict[str, Dict[str, Any]]` — mengembalikan peta `{plu_norm: {plu_raw, plu_norm, checked_order_qty, checked_at}}`.
  - `set_pb_checked_item(session_key: str, plu: str, is_checked: bool, order_qty: int = 0) -> bool` — membersihkan PLU dengan `clean_plu_raw` & `normalize_plu`. Saat `is_checked=True` menjalankan **UPSERT idempoten** (`ON CONFLICT(session_key, plu_norm) DO UPDATE`); saat `is_checked=False` menjalankan `DELETE`.
  - `reset_pb_checked_items(session_key: str) -> int` — menghapus seluruh centang untuk satu `session_key` dan mengembalikan jumlah baris terhapus.
  - `delete_pb_session(session_id)` — ikut membersihkan baris `pb_checked_items WHERE session_key = 'session:<id>'` agar tidak ada data yatim (*orphan rows*).

#### B. Isolasi `session_key` & Kontrak API (`src/api_modules/pb_api.py`)

Di dalam `get_pb_data()`, backend membentuk `session_key` deterministik:
- **Mode Sesi LPP Harian Aktif:** `session:<session_id>` (misalnya `session:42`). Setiap unggah LPP baru menghasilkan `session_id` baru di `pb_sessions`, sehingga `session_key` berubah otomatis dan checklist sesi baru mulai bersih di `0 / N` tanpa mencemari atau membocorkan status sesi sebelumnya.
- **Mode Fallback Periode Bulanan:** `period:<selected_period_id>` (atau `period:latest` bila belum ada ID spesifik).

Respons `get_pb_data()` — baik saat katalog **berisi item maupun kosong** — selalu menyertakan `"session_key"` dan `"checked_items"`. Tiga endpoint `JsApi` baru juga diekspos langsung ke frontend:
- `window.pywebview.api.get_pb_checked_items(session_key)`
- `window.pywebview.api.set_pb_checked_item(session_key, plu, is_checked, order_qty=0)`
- `window.pywebview.api.reset_pb_checked_items(session_key)`

#### C. Alur UI, Optimistic Update, & Auto-Check (`frontend/index.html`, `frontend/js/pb.js`, `frontend/css/components.css`)

1. **Kontrak 9 Kolom `#pb-table` Terjaga:** Checkbox diletakkan bersama nomor urut di **Kolom 1** (`<th style="width: 62px;">☑ #</th>`, `colspan="9"` pada baris kosong) sehingga tidak merusak lebar tabel maupun tes kontrak DOM.
2. **Toolbar Checklist Strip (`.pb-checklist-strip`):** Memuat pil progres live `#pb-checked-progress` (`✅ Sudah Di-PB: X / Y`, berubah hijau penuh saat selesai via `.pb-progress-complete`), toggle filter `#pb-hide-checked` (*Sembunyikan Sudah Di-PB*), dan tombol `#btn-reset-pb-checked` (*↺ Reset Centang*).
3. **Optimistic UI di `setPbRowChecked(pluKey, isChecked, orderQty)`:**
   - Memperbarui `pbCheckedMap` di memori seketika.
   - Menambahkan/menghapus kelas `.pb-row-checked` (latar hijau lembut `#F0FDF4`, opacity `0.78`) dan status checkbox baris secara langsung.
   - Jika `#pb-hide-checked` aktif, memanggil `applyPbFilters()` agar baris langsung menghilang dari daftar antrean; jika tidak, memperbarui `#pb-checked-progress`.
   - Memanggil `window.pywebview.api.set_pb_checked_item(...)` secara asinkron untuk menyimpan ke SQLite.
4. **Auto-Check Saat Copy PLU (`copySinglePbPlu`):** Ketika staf menekan tombol `📋 Copy` pada sebuah baris, 7-digit PLU (termasuk leading zero untuk POS OMI) disalin ke clipboard dan langsung memanggil `await setPbRowChecked(cleanPlu, true)` secara otomatis.
5. **Clean Reset Saat Upload LPP Baru (`triggerUploadDailyPb` & `togglePbSourceFallback`):** State `pbCheckedMap = {}`, `currentPbSessionKey = ''`, dan `currentPbHideChecked = false` (termasuk uncheck `#pb-hide-checked`) langsung direset sebelum memuat ulang sesi baru.

### 5.2 Indikator Sidebar `Mode Offline (DB Lokal)` & Tooltip Jalur Database

Untuk menegaskan kepada operator toko bahwa aplikasi tidak memerlukan koneksi internet dan menampilkan lokasi persis berkas database lokal saat diarahkan kursor:

- **HTML (`frontend/index.html` `.sidebar-footer`):**
  - Mengganti label lama `Terkoneksi` menjadi `<span id="sidebar-offline-label" title="Database lokal SQLite aktif (100% offline)">Mode Offline (DB Lokal)</span>`.
- **Backend (`src/api_modules/dialogs.py`):**
  - `get_app_update_info()` kini menyisipkan field `"db_path": get_db_path()` dalam respons JSON.
  - Endpoint dedicated `get_db_info()` mengembalikan `{"success": True, "db_path": <path>, "offline": True}`.
- **Frontend (`frontend/js/app.js` → `loadAppUpdateBadge()`):**
  - Membaca `info.db_path` dari `get_app_update_info()` (dengan fallback otomatis memanggil `window.pywebview.api.get_db_info()` jika `db_path` belum ada), lalu menetapkan `offlineLabel.title = "Database lokal: " + dbPath`.

---

## 6. Mekanisme Offline Hot-Patch (`build_patch.py` & `_OverrideSrcMetaFinder`)

Pareto Studio mendukung **pembaruan 1-klik dalam hitungan detik** melalui file `.zip` kecil (~245,7 KB pada v3.5.2) tanpa perlu mengompilasi ulang atau menginstal ulang `SistemParetoToko.exe` (base runtime `v3.4`).

### 6.1 Siklus Hidup Pembuatan, Pemasangan, & Boot Hot-Patch

```mermaid
flowchart TD
    DEV["Developer menjalankan: python build_patch.py"]
    PACK["Walk src/ & frontend/, py_compile, 0-CDN check, SHA-256 → manifest.json"]
    ZIP["dist/Pareto_Update_v3.5.2.zip (53 file + manifest.json, ~245.7 KB)"]
    VAL["src/updater.py: validate_patch_zip (CRC, whitelist path, runtime >= 3.4, SHA-256, py_compile, 0-CDN)"]
    SWAP["apply_patch_zip: Ekstrak ke staging/ → os.replace active ke prev → os.replace staging ke active"]
    PEND["Tulis app_override/pending_boot.json (attempts = 0) & Restart"]
    BOOT["main.py: _bootstrap_hot_patch() SEBELUM import src.*"]
    GUARD{"pending_boot.json attempts >= 1?"}
    RB["Auto-Rollback: prev/ → active/ atau hapus active/ ke Base .exe"]
    FINDER["Sisipkan _OverrideSrcMetaFinder di sys.meta_path[0]"]
    LOAD["Import src.api & sub-paket dari app_override/active/src/ + HTML dari active/frontend/"]
    HEALTHY["JsApi() sukses → _mark_boot_healthy_stdlib() hapus pending_boot.json"]

    DEV --> PACK --> ZIP --> VAL --> SWAP --> PEND --> BOOT --> GUARD
    GUARD -->|"Ya (boot sebelumnya crash)"| RB
    GUARD -->|"Tidak (attempts 0 → 1)"| FINDER --> LOAD --> HEALTHY
```

### 6.2 Bagaimana `_OverrideSrcMetaFinder` Meng-Override Sub-Paket Bersarang (`src.db.*`, `src.parsers.*`, `src.pb.*`, `src.api_modules.*`)

Pada executable PyInstaller (`v3.4`), modul bawaan dibundel di dalam `PyiFrozenImporter` pada `sys.meta_path`. Sebelum satu pun modul `src.*` diimpor, `main.py` menjalankan `_bootstrap_hot_patch()` dan menyisipkan `_OverrideSrcMetaFinder(active_dir)` di **indeks 0 (`sys.meta_path.insert(0, ...)`)** sehingga selalu diperiksa lebih dulu daripada `PyiFrozenImporter`.

Cara kerja `find_spec(fullname, path, target=None)` untuk sub-paket bersarang:
1. Hanya mencegat nama modul `"src"` atau yang diawali `"src."` (seluruh library pihak ketiga seperti `pandas`, `webview`, `openpyxl` tetap dilayani oleh runtime base `.exe` v3.4).
2. Memecah `fullname.split(".")` menjadi segmen direktori (`parts`).
3. **Jika segmen menunjuk ke paket (`app_override/active/src/<pkg>/__init__.py`):** mengembalikan `importlib.util.spec_from_file_location(fullname, pkg_init, submodule_search_locations=[pkg_dir])`. Mekanisme inilah yang memungkinkan sub-paket baru v3.5.2 seperti `src.db`, `src.parsers`, `src.pb`, dan `src.api_modules` langsung dikenali sebagai paket Python valid walaupun **tidak pernah ada** di dalam `.exe` bawaan v3.4!
4. **Jika segmen menunjuk ke modul daun (`app_override/active/src/<pkg>/<mod>.py`):** mengembalikan `importlib.util.spec_from_file_location(fullname, mod_file)` — misalnya `src.db.connection`, `src.parsers.lpp_parser`, `src.pb.recommender`, atau `src.api_modules.pb_api`.
5. **Aset Frontend:** `get_resource_path("frontend/index.html")` memprioritaskan `ACTIVE_OVERRIDE_DIR` (`app_override/active/frontend/index.html`), sehingga seluruh tag relatif (`css/base.css`, `js/planogram.js`, dll.) otomatis dilayani dari folder patch aktif.

### 6.3 Jaminan Keamanan & Anti-Brick Rollback

- **Whitelist Path Ketat:** `src/updater.py` (`_is_safe_patch_relpath`) hanya mengizinkan `manifest.json` dan path di bawah `ALLOWED_TOP_DIRS = ("src", "frontend", "assets")`. Path traversal (`..`), path absolut, drive letter, dan folder `data/` **selalu ditolak**.
- **Database 100% Terselamatkan:** `build_patch.py` dan `src/updater.py` tidak pernah membaca, menyalin, atau memodifikasi `data/pareto_store.db`.
- **Atomic Swap + Backup `prev/`:** Sebelum folder `staging/` dipromosikan ke `active/` lewat `os.replace`, versi `active/` lama dipindahkan ke `prev/`.
- **Rollback 1-Klik Manual:** Melalui tombol **↩️ Rollback** di modal Update (`rollback_app_update` → `rollback_last_patch`), aplikasi kembali ke `prev/` (patch sebelumnya) atau menghapus `active/` untuk kembali ke versi bawaan `.exe`.
- **Auto-Rollback Anti-Crash:**
  - Setiap pemasangan patch menulis `pending_boot.json` dengan `attempts = 0`.
  - Saat startup berikutnya, `_handle_pending_boot_stdlib()` menaikkan `attempts` menjadi `1`.
  - Jika `JsApi()` berhasil inisialisasi, `_mark_boot_healthy_stdlib()` menghapus `pending_boot.json` dan menandai patch sehat.
  - Jika terjadi exception saat boot, blok `except` di `main.py` langsung menjalankan `_rollback_override_stdlib()` sebelum keluar. Bahkan jika proses mati mendadak (*hard crash*), startup berikutnya mendeteksi `attempts >= 1` dan langsung melakukan auto-rollback sebelum `src.*` dimuat, lalu menampilkan notifikasi toast via `PARETO_AUTO_ROLLBACK_FROM`.
- **Proteksi Base Installer Lebih Baru:** Jika di masa depan toko memasang Full Installer baru (`BASE_APP_VERSION > manifest["version"]`), `_bootstrap_hot_patch()` dan `resolve_active_patch_dir()` otomatis mengabaikan patch lama yang usang.

---

## 7. Panduan Praktis Menambah Fitur Baru

Gunakan tabel dan daftar periksa berikut agar setiap pengembangan baru tetap bersih, modular, 100% offline, dan tidak menggelembungkan kembali file inti.

### 7.1 Panduan Penempatan Kode ("Taruh di Mana?")

| Kebutuhan Fitur Baru | Lokasi File yang Tepat | Langkah Wajib Tambahan |
| :--- | :--- | :--- |
| **Tabel / kolom SQLite baru** | `src/db/connection.py` di dalam `init_db()` | Gunakan `CREATE TABLE IF NOT EXISTS` / `PRAGMA table_info` + `ALTER TABLE` yang idempoten. **Jangan pernah** memutasi baris `periods`/`items` yang sudah ada. |
| **Query CRUD SQLite baru** | Pilih sub-modul domain di `src/db/`: `periods.py`, `pb_sessions.py`, `lpp_snapshots.py`, `ttn.py`, `modis.py`, atau `categories.py` (buat modul baru di `src/db/` jika domain baru). | Gunakan `_call_init_db()` & `_call_get_connection()`, bungkus koneksi dengan `try...finally: conn.close()`, lalu ekspor ulang di `src/db/__init__.py` dan `src/database.py`. |
| **Aturan parsing Excel / LPP / MODIS** | `src/parsers/io_utils.py`, `lpp_parser.py`, `modis_parser.py`, atau `pareto_parser.py` | Pertahankan deteksi file-lock Windows (`[WinError 32]`), ekspor ulang simbol baru di `src/parsers/__init__.py` & `src/parser.py`. |
| **Rumus stok sehat / rekomendasi PB / ekspor PB** | `src/pb/stock_health.py`, `src/pb/recommender.py`, atau `src/pb/exporter.py` | Pertahankan kompatibilitas Dual-Axis, `include_bkl`, pack size, dan ekspor ulang simbol baru di `src/pb/__init__.py` & `src/pb_engine.py`. |
| **Endpoint `JsApi` baru untuk UI** | Tambahkan method pada mixin terkait di `src/api_modules/` (`dialogs.py`, `pareto_api.py`, `pb_api.py`, `ttn_api.py`, `planogram_api.py`, `trend_api.py`). | Jangan menaruh logika bisnis di `src/api.py`. Gunakan `_resolve_api(...)` untuk memanggil `webview` atau fungsi eksternal agar tetap bisa di-mock lewat `patch('src.api.*')`. |
| **Style CSS baru** | `base.css` (layout/header/sidebar), `components.css` (komponen reusable/tabel/tombol/badge), `views.css` (tampilan per tab), atau `responsive.css` (mobile `<= 768px`). | Jangan menambah aturan CSS langsung ke `style.css` (biarkan tetap 4 baris `@import`). Jangan memakai URL font/gambar eksternal. |
| **Logika interaksi UI (JS)** | File fitur di `frontend/js/` (`dashboard.js`, `pareto.js`, `pb.js`, `planogram.js`, `ttn.js`, `trend.js`, `periods.js`, `app.js`, `utils.js`). Buat file baru jika modul besar & independen. | Jika menambah file JS baru, daftarkan `<script src="js/nama.js">` di `frontend/index.html` **sebelum `js/app.js`** (dan sesudah `js/utils.js`) serta tambahkan ke `REQUIRED_FRONTEND_JS` di `build_exe.py`. |
| **Sub-modul Python baru (`.py`)** | Paket `src/<subpkg>/<baru>.py` | Daftarkan `--hidden-import=src.<subpkg>.<baru>` di `build_exe.py` (agar masuk full installer) — untuk patch ZIP, `build_patch.py` sudah memindai seluruh `src/` secara rekursif. |

### 7.2 Aturan Wajib Sebelum Commit / Rilis Patch

1. **Verifikasi 100% Offline (Zero CDN):**
   - Pastikan tidak ada `http://`, `https://` (selain `http://www.w3.org/2000/svg` pada SVG), Google Fonts, atau CDN JS/CSS di `frontend/`.
   - Verifikasi otomatis via `build_exe.verify_offline_frontend_assets('frontend')`.
2. **Sterilitas Database Produksi (`data/pareto_store.db`):**
   - **Dilarang keras** mengarahkan pengujian ke `data/pareto_store.db`. Semua test wajib memakai `tmp_path` + `set_db_path(...)` (atau `PARETO_DB_PATH`).
   - Pastikan setiap fungsi DB menutup koneksi dalam `try...finally: conn.close()`.
3. **Kontrak DOM & Sintaks JS:**
   - Setiap `document.getElementById('...')` di seluruh `frontend/js/*.js` wajib memiliki elemen ber-ID unik yang cocok di `frontend/index.html`.
   - Jaga konsistensi jumlah kolom `<th>` dan atribut `colspan` pada tabel (`#pb-table` = 9 kolom, `#ttn-table` = 12 kolom).
   - Validasi seluruh JS dengan `node --check frontend/js/*.js` (semua exit 0).
4. **Sinkronisasi Versi & Keputusan Patch vs Full Installer:**
   - **Cukup Hot-Patch (`python build_patch.py`):** Jika perubahan hanya di `src/**/*.py` dan `frontend/**/*` tanpa menambah paket pip/C-extension baru dan tanpa mengubah `main.py`. Naikkan `APP_VERSION` & `APP_RELEASE_NOTES` di `src/version.py` (pertahankan `BASE_RUNTIME_VERSION = "3.4"`).
   - **Wajib Full Installer (`python build_exe.py`):** Hanya jika menambah dependency pihak ketiga baru (misalnya library binary/pip baru) atau mengubah logika bootstrap di `main.py`. Sinkronkan `BASE_APP_VERSION` di `main.py` dan `BASE_RUNTIME_VERSION` bila diperlukan.
5. **Validasi End-to-End Sebelum Distribusi:**
   - Jalankan `py_compile` pada seluruh file Python yang diubah.
   - Jalankan `pytest` pada suite regresi dan tes fitur baru.
   - Bangun patch dengan `python build_patch.py` dan uji pemasangan + loading `_OverrideSrcMetaFinder` + rollback pada direktori instalasi terisolasi sebelum mengirim `.zip` ke toko.
