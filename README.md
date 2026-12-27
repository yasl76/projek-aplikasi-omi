# Pareto Studio — Sistem Analisis Pareto & Order PB Indogrosir

**Versi Saat Ini:** `v3.6.2` (Update 1-Klik dari GitHub Releases & Patch Offline dari Installer Dasar `v3.4`)  
**Arsitektur:** Aplikasi Desktop Windows **100% Offline-First** (Python + PyWebView + SQLite Lokal, Zero CDN)

Pareto Studio adalah aplikasi desktop analisis penjualan ritel, kontrol stok harian, audit planogram rak MODIS, dan penyusunan **Order Permintaan Barang (PB) Indogrosir** untuk operasional toko OMI/minimarket. Seluruh pemrosesan data dan penyimpanan database berjalan sepenuhnya secara lokal tanpa memerlukan koneksi internet.

---

## Fitur Utama

- **Dashboard & Analisis Pareto ABC (Kelas A / B / C):** Otomatis mengelompokkan barang penyumbang 80% omzet, menyorot Top & Flop produk, serta menyediakan rekap multi-periode.
- **Order PB Indogrosir Cerdas (Dual-Axis v3.5.1 + Checklist v3.5.2):**
  - Menghitung kebutuhan order berdasarkan dua sumbu sekaligus: **kontribusi omzet (Kelas Pareto)** dan **kecepatan penjualan unit harian (`🔥 Super Fast` / `⚡ Fast Qty`)** agar barang cepat habis seperti air mineral dan mie instan tetap aman stoknya.
  - Dilengkapi filter khusus **BKL** (barang kirim langsung seperti Mr. Bread, Wall's, Yakult, Arnon), konversi estimasi **dus/slop/karton**, serta ekspor Excel dan ringkasan WhatsApp.
  - **Fitur Centang "Sudah Di-PB" (`v3.5.2`):** Auto-centang otomatis saat klik **`📋 Copy`** PLU, progres live **`✅ Sudah Di-PB: X / Y`**, filter **`Sembunyikan Sudah Di-PB`**, tombol **`Reset Centang`**, dan tersimpan permanen di SQLite per sesi LPP aktif.
- **Pemantauan Stok Barang TTN (`v3.6.2`):** Pelacakan stok harian barang TTN dengan perhitungan **Safety Stock & Minimum Stock** berbasis 4 profil masa simpan (`Reguler`, `Buah Utuh`, `Buah Potong`, `Jasa`), kecepatan jual `0.65^k` lintas seluruh bulan penuh + *cold-start* 4-level barang baru, klasifikasi status (`Habis (OOS)`, `Cek BPB`, `Menipis`, `Tersedia`, `Kosong Pasif`, dan `Jasa/Unlimited` otomatis & manual 1-klik), konversi kemasan (`dus`/`pack`/`slop`/`box`) pada Saran Beli, modal detail/override per-SKU & Pengaturan Global TTN, serta **modal pratinjau Ekspor Excel** dengan isian `Qty Belanja`.
- **Audit Rak & Planogram MODIS:** Membandingkan data Master MODIS per rak terhadap performa penjualan Pareto untuk mendeteksi barang kosong di rak, *dead stock*, dan rekomendasi penataan rak.
- **Tren Penjualan Tahunan 12 Bulan:** Pencarian produk lintas periode dengan grafik tren penjualan bulanan.
- **Update Langsung dari GitHub & Patch Offline 1-Klik (`v3.5.3`):** Pembaruan aplikasi di komputer toko kini bisa dicek dan diunduh langsung dari **GitHub Releases** lewat modal **Update Aplikasi → Cek Update dari GitHub → Unduh & Pasang** (saat ada Wi-Fi), atau tetap dipasang secara 100% offline via file `.zip` (`Pareto_Update_vX.Y.Z.zip`) tanpa install ulang `.exe`, tanpa menyentuh database toko, dan dilengkapi **Anti-Brick Auto-Rollback**.

---

## Struktur Proyek Modular (`v3.5.2`)

Sejak `v3.5.2`, seluruh modul inti telah dipecah menggunakan pola ***Zero-Break Facade*** sehingga kode mudah dirawat tanpa memutus kompatibilitas import lama:

```text
projek-aplikasi-omi/
├── main.py                      # Entry point PyWebView + Hot-Patch Loader (_OverrideSrcMetaFinder)
├── build_patch.py               # Pembangun paket update offline 1-klik (.zip)
├── build_exe.py                 # Pembangun installer desktop PyInstaller (.exe)
├── CHANGELOG.md                 # Riwayat lengkap perubahan tiap versi (Bahasa Indonesia)
├── docs/
│   ├── ARSITEKTUR_MODUL.md      # Peta arsitektur modular, diagram alur data, & panduan kontribusi
│   └── Panduan_Pareto_Studio_v3.5.pdf
├── src/
│   ├── version.py               # Sumber tunggal versi aplikasi (APP_VERSION & BASE_RUNTIME_VERSION)
│   ├── updater.py               # Mesin pasang patch ZIP, atomic swap active/prev, & rollback
│   ├── database.py              # Facade Database -> src/db/ (7 modul domain + tabel pb_checked_items)
│   ├── parser.py                # Facade Parser -> src/parsers/ (io_utils, pareto, lpp, modis)
│   ├── pb_engine.py             # Facade PB Engine -> src/pb/ (stock_health, recommender, exporter)
│   ├── api.py                   # Facade JsApi -> src/api_modules/ (6 mixin PyWebView API)
│   ├── pareto_engine.py         # Mesin perhitungan Pareto ABC & metrik Top/Flop
│   ├── planogram_engine.py      # Mesin audit rak & planogram MODIS
│   ├── category_engine.py       # Klasifikasi taksonomi kategori ritel
│   ├── recap_engine.py          # Mesin rekap & perbandingan multi-periode
│   ├── recommendation_engine.py # Mesin rekomendasi analisis penjualan
│   └── chart_engine.py          # Generator data grafik tren 12 bulan
├── frontend/
│   ├── index.html               # Halaman utama aplikasi desktop (100% aset lokal, 0 CDN)
│   ├── css/                     # base.css, components.css, views.css, responsive.css, style.css, tailwind.min.css
│   └── js/                      # app.js, pb.js, planogram.js, pareto.js, dashboard.js, ttn.js, trend.js, periods.js, utils.js
├── scripts/                     # Utilitas pembersihan & perawatan database lokal
└── tests/                       # 200+ tes otomatis (unit, integrasi, adversarial UI/CSS, E2E v3.x, & live hot-patch)
```

---

## Menjalankan di Komputer Lokal (Pengembangan)

### 1. Persiapan Lingkungan (Windows PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. Jalankan Aplikasi
```powershell
.\.venv\Scripts\python.exe main.py
```

### 3. Jalankan Pengujian Otomatis
```powershell
# Cek sintaks seluruh file JavaScript
Get-ChildItem frontend\js\*.js | ForEach-Object { node --check $_.FullName }

# Jalankan rangkaian tes regresi utama
.\.venv\Scripts\python.exe -m pytest tests/test_v352_modular_and_pb_checklist.py tests/test_v351_pb_formula_bkl_and_bugs.py tests/test_pb_engine.py tests/test_weekly_safety_min_max_pb.py tests/test_installer_and_upload_fixes.py tests/test_pb_session_and_trend_search.py tests/test_database_isolation_integrity.py tests/test_adversarial_m3_frontend.py tests/test_adversarial_m3_css_responsive.py tests/test_ui_declutter_m3.py tests/e2e_v3/test_e2e_tier1.py tests/e2e_v3/test_v31_pareto_modis.py tests/e2e_v3/test_v32_pb_pareto_hybrid.py tests/e2e_v3/test_v34_in_app_updater.py tests/e2e_v3/test_v35_planogram_and_smart_periods.py -q
```

### 4. Membuat & Merilis Paket Update Patch (`.zip`)
- **Otomatis lewat GitHub Releases (Direkomendasikan):** Cukup naikkan versi di `src/version.py` & `main.py`, catat perubahan di `CHANGELOG.md`, lalu push tag `vX.Y.Z` (`git tag -a vX.Y.Z -m "..." && git push origin vX.Y.Z`). Workflow `.github/workflows/release-patch.yml` otomatis membangun dan mempublikasikan `Pareto_Update_vX.Y.Z.zip` agar langsung bisa diambil dari dalam aplikasi toko.
- **Manual lokal (Offline):**
```powershell
.\.venv\Scripts\python.exe build_patch.py
```
Hasil paket akan tersimpan di `dist/Pareto_Update_v3.6.2.zip` dan siap dipasang di komputer toko melalui tombol **Update Aplikasi**.

---

## Dokumentasi Lengkap

- **[CHANGELOG.md](CHANGELOG.md)** — Catatan rinci setiap perubahan dari versi ke versi dalam Bahasa Indonesia.
- **[docs/ARSITEKTUR_MODUL.md](docs/ARSITEKTUR_MODUL.md)** — Penjelasan lengkap arsitektur modular v3.5.2, diagram alur data, pola Facade, dan panduan menambah fitur baru.
- **[docs/Panduan_Pareto_Studio_v3.5.pdf](docs/Panduan_Pareto_Studio_v3.5.pdf)** — Panduan operasional untuk pengguna toko.
- **[SPESIFIKASI_TEKNIS_APLIKASI.md](SPESIFIKASI_TEKNIS_APLIKASI.md)** & **[DOKUMENTASI_UI_SAAT_INI.md](DOKUMENTASI_UI_SAAT_INI.md)** — Spesifikasi teknis dan referensi antarmuka.

---

## Keamanan Data Toko

File database lokal (`data/*.db`), file ekspor/laporan toko (`*.xls`, `*.xlsx`, `data bpb/`, `data pareto/`), dan folder runtime `app_override/` dikecualikan secara ketat melalui `.gitignore` agar data penjualan toko tidak pernah ikut terunggah ke repository publik.
