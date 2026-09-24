# 1. Desktop Pareto & Restock Analysis Application Architecture

Date: 2026-09-17

## Status

Accepted

## Context

Pengguna membutuhkan aplikasi desktop untuk:
1. Membaca laporan penjualan Excel/CSV.
2. Melakukan kalkulasi Pareto klasifikasi ABC berdasarkan total nilai penjualan (Omset/Revenue).
3. Menampilkan grafik tren penjualan per barang dengan opsi agregasi fleksibel (Harian, Mingguan, Bulanan).
4. Menyediakan fitur terpisah untuk menganalisis rekomendasi restock (barang dengan sisa stok < ambang batas dinamis, default 10) dengan prioritas kelas Pareto (Kelas A diutamakan).
5. Mengekspor tabel rekomendasi restock ke file Excel (.xlsx).

## Decision

1. **GUI Framework**: Python 3.10 dengan `CustomTkinter` untuk antarmuka modern (Dark/Light mode, tab navigasi) dan responsif.
2. **Data & Excel Engine**: `Pandas` + `openpyxl` (untuk `.xlsx`) + `xlrd` (untuk legacy binary `.xls` seperti `Laporan Pareto Aug.xls`).
3. **Database Riwayat**: `sqlite3` lokal (`data/pareto_store.db`) untuk mengarsip setiap periode laporan bulanan secara otomatis sehingga grafik tren multi-bulan tersimpan permanen.
4. **Chart Engine**: `Matplotlib` di-embed ke Canvas `Tkinter` dengan sumbu X terstruktur 12 bulan (Januari s/d Desember) untuk tahun yang dipilih, mendukung toggle metrik (Qty, Omset, Dual Axis).
5. **Smart Recommendation Engine**: Algoritma kalkulasi arah tren (tren naik/turun, laju MoM, estimasi hari ketahanan stok) yang ditampilkan dalam kartu rekomendasi interaktif di bawah chart.
6. **Multi-File Upload**: Dialog file picker yang mendukung multi-select untuk mengimpor beberapa file bulanan sekaligus.
7. **Struktur Navigasi**: Tabbed View (Tab 1: Tren Pareto & Grafik Barang 12 Bulan, Tab 2: Rekomendasi Restock Stok < 10).
8. **Ekspor**: Ekspor tabel rekomendasi restock ke file Excel `.xlsx` menggunakan `openpyxl`.



## Consequences

- Aplikasi mandiri dan portabel, dapat dijalankan langsung dengan python atau dipaketkan menjadi file executable standalone (`.exe`) via PyInstaller.
- Pengolahan data dilakukan 100% lokal di komputer pengguna sehingga aman dan tidak membutuhkan koneksi internet.

