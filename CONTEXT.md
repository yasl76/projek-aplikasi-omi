# Project Domain: Aplikasi Desktop Analisa Tren Pareto & Restock

> This file defines the shared vocabulary (ubiquitous language) for this project.
> It is consumed by engineering skills to ensure consistent terminology across
> code, issues, specs, and conversations.

## Language

**Pareto Analysis (Klasifikasi ABC)**:
Metode kategorisasi barang berdasarkan kontribusi total nilai penjualan (revenue/omset).
- **Kelas A**: Barang vital yang menyumbang 80% total omset (prioritas tertinggi).
- **Kelas B**: Barang sekunder yang menyumbang 15% berikutnya (akumulasi 80% - 95%).
- **Kelas C**: Barang pelengkap yang menyumbang 5% sisanya (akumulasi 95% - 100%).
_Avoid_: Pareto kuantitas, ranking semata

**Tren Penjualan 12 Bulan (Calendar Sales Trend)**:
Visualisasi grafik pergerakan penjualan barang yang diurutkan secara tetap dari bulan Januari hingga Desember untuk tahun berjalan, memetakan fluktuasi, kenaikan, atau penurunan volume/omset.
_Avoid_: history statis, tabel log murni, grafik dengan urutan tanggal acak

**Rekomendasi Bisnis & Tren (Smart Trend Recommendation)**:
Analisis otomatis terhadap arah tren penjualan suatu barang (Tren Naik/Peluang, Tren Turun/Risiko, Stabil, atau Fluktuatif) yang menghasilkan saran operasional pengadaan barang (penyesuaian safety stock, estimasi ketahanan stok harian, dan pencegahan overstock/stockout).
_Avoid_: saran manual tanpa dasar data, peringatan stok statis


**Rekomendasi Restock (Restock Alert)**:
Daftar barang yang sisa stok fisiknya berada di bawah ambang batas kritis (default < 10) dan diprioritaskan berdasarkan kelas Pareto (Kelas A stok menipis = risiko kehilangan omset terbesar).
_Avoid_: reminder umum, reorder point tanpa bobot

**Ambang Batas Stok (Stock Threshold)**:
Nilai batas minimal stok (default: 10) yang dapat disesuaikan secara dinamis oleh pengguna untuk menyaring barang yang butuh pengadaan ulang.
_Avoid_: hardcoded limit, safety stock kaku

**Pemetaan Kolom (Column Mapping)**:
Mekanisme auto-detect untuk mencocokkan kolom file Excel dari berbagai sistem POS/toko ke model data standar aplikasi (Nama Barang, Tanggal, Qty, Harga/Omset, Sisa Stok).
_Avoid_: template kaku tanpa toleransi format

## Relationships

- Satu **File Transaksi Bulanan** memuat laporan akumulasi penjualan bulanan dan snapshot sisa stok saat periode berakhir (seperti pada `Laporan Pareto Aug.xls`).
- Setiap kali file bulanan diunggah, data disimpan ke **Database Riwayat Lokal (SQLite)**.
- Setiap **Barang** memiliki riwayat **Kelas Pareto** (A, B, atau C) dan kurva **Tren Penjualan Multi-Bulan** (pergerakan omset dan qty terjual antar periode).
- **Rekomendasi Restock** memfilter barang berdasarkan `Qty Stock < Ambang Batas Stok` (default 10) pada periode aktif, dengan prioritas tertinggi diberikan pada **Kelas A** (barang penyumbang 80% omset yang stoknya menipis).



