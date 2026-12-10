import os
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def build_advanced_research_excel():
    wb = openpyxl.Workbook()

    # Color Palette - Modern Corporate Minimalist
    NAVY_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    BLUE_FILL = PatternFill(start_color="0284C7", end_color="0284C7", fill_type="solid")
    LIGHT_BLUE_FILL = PatternFill(start_color="F0F9FF", end_color="F0F9FF", fill_type="solid")
    INPUT_FILL = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    SECTION_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    SUB_HEADER_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    # Status Fills
    RED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    ORANGE_FILL = PatternFill(start_color="FFEDD5", end_color="FFEDD5", fill_type="solid")
    YELLOW_FILL = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    GREEN_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    PURPLE_FILL = PatternFill(start_color="F3E8FF", end_color="F3E8FF", fill_type="solid")

    FONT_TITLE = Font(name="Segoe UI", size=13, bold=True, color="FFFFFF")
    FONT_SUBTITLE = Font(name="Segoe UI", size=9, italic=True, color="64748B")
    FONT_HEADER = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
    FONT_SECTION = Font(name="Segoe UI", size=10, bold=True, color="0F172A")
    FONT_BOLD = Font(name="Segoe UI", size=9, bold=True, color="0F172A")
    FONT_REGULAR = Font(name="Segoe UI", size=9, color="334155")
    FONT_FORMULA = Font(name="Segoe UI", size=9, bold=True, color="0369A1")
    FONT_ALERT_RED = Font(name="Segoe UI", size=9, bold=True, color="DC2626")
    FONT_ALERT_PURPLE = Font(name="Segoe UI", size=9, bold=True, color="7E22CE")

    THIN_SIDE = Side(border_style="thin", color="CBD5E1")
    BORDER_ALL = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
    BORDER_HEADER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=Side(border_style="medium", color="0F172A"))

    ALIGN_LEFT = Alignment(horizontal="left", vertical="center")
    ALIGN_CENTER = Alignment(horizontal="center", vertical="center")
    ALIGN_RIGHT = Alignment(horizontal="right", vertical="center")
    ALIGN_HEADER = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # =========================================================================
    # SHEET 1: MASTER KUESIONER 7 PILAR OBSERVASI TOKO
    # =========================================================================
    ws1 = wb.active
    ws1.title = "1. Kuesioner 7 Pilar Toko"
    ws1.views.sheetView[0].showGridLines = True

    # Title Banner
    ws1.merge_cells("A1:G2")
    ws1["A1"] = "LEMBAR RISET & OBSERVASI OPERASIONAL TOKO MINIMARKET OMI"
    ws1["A1"].font = FONT_TITLE
    ws1["A1"].fill = NAVY_FILL
    ws1["A1"].alignment = ALIGN_CENTER

    ws1.merge_cells("A3:G3")
    ws1["A3"] = "Kompilasi 20 Parameter Kunci Ritel (Format Toko 5-7m x 10-20m). Kolom Biru Muda siap Anda isi berdasarkan hasil observasi dan wawancara lapangan."
    ws1["A3"].font = FONT_SUBTITLE
    ws1["A3"].alignment = ALIGN_LEFT

    headers1 = ["No", "Pilar Teknis", "Pertanyaan Lapangan / Observasi", "Pilihan / Konteks Ritel", "Isian Pengamatan Anda (Edit di Sini)", "Fungsi Sistem Software", "Nilai Acuan Ritel"]
    for col_idx, h in enumerate(headers1, 1):
        c = ws1.cell(row=5, column=col_idx, value=h)
        c.font = FONT_HEADER
        c.fill = BLUE_FILL
        c.alignment = ALIGN_HEADER
        c.border = BORDER_HEADER
    ws1.row_dimensions[5].height = 28

    master_questions = [
        # PILAR 1: LEAD TIME & JADWAL
        (1, "1. Lead Time DC", "Kapan tepatnya pesanan PB Indogrosir dikirim dan kapan barang fisik tiba di toko?", "Kirim Jumat sore -> Tiba Senin pagi/siang (3 Hari)\nKirim 2x seminggu", "Kirim Jumat -> Tiba Senin (3 Hari)", "Lead Time Indogrosir di backend", "3 Hari Kalender"),
        (2, "1. Lead Time PLU 74", "Berapa hari waktu belanja barang lokal/fresh awalan 74 (roti, telur, bumbu)?", "Dibelanjakan hari itu juga (0-1 Hari)\nDibelanjakan 2 hari sekali", "Dibelanjakan hari itu juga (1 Hari)", "Lead Time Belanja Mandiri", "1 Hari"),
        (3, "1. Siklus PB Toko", "Berapa hari sekali jadwal resmi pembuatan formulir PB Indogrosir?", "Seminggu 1x (Tiap hari Jumat)\nSeminggu 2x", "Seminggu 1x (Tiap Jumat)", "Review Period di rumus PKM", "7 Hari (Siklus Mingguan)"),
        
        # PILAR 2: KAPASITAS RAK & COOLER TOKO (5-7m x 10-20m)
        (4, "2. Kapasitas Cooler", "Berapa unit showcase cooler pendingin di toko dan bagaimana aturan botol besar?", "Air 1500ml tidak ditaruh cooler (rak/lantai)\nMinuman manis 1L muat di cooler\nShowcase: 2-3 Pintu", "Air 1500ml rak kering, Minuman 1L cooler muat 4-6 btl/facing", "Kapasitas maksimum display dingin", "4 - 6 Botol per facing cooler"),
        (5, "2. Gudang Belakang", "Apakah toko memiliki gudang penyimpanan kardus terpisah di belakang?", "Ada gudang kecil (kapasitas 30-50 dus)\nTidak ada gudang (stok di rak paling atas/bawah)", "Gudang sempit, dus ditumpuk di rak atas & bawah", "Batas plafon fisik overstock", "Max 30-50 Karton cadangan"),
        (6, "2. Susunan Gondola", "Berapa susun (tier) rak gondola tengah untuk sembako dan snack?", "4 susun rak\n5 susun rak", "4 - 5 Susun rak per gondola", "Planogram facing per susun", "4 - 5 Susun"),
        (7, "2. Display Sembako", "Minyak goreng 2L dan beras 5kg dipajang di mana dan muat berapa pouch?", "Rak gondola paling bawah (muat 10-15 pouch)\nPallet lantai samping kasir", "Rak bawah, kapasitas 12 pouch per merk", "Facing shelf sembako berat", "10 - 15 Pouch per merk"),

        # PILAR 3: FINANSIAL & ANGGARAN PB
        (8, "3. Plafon Anggaran PB", "Berapa batas maksimal anggaran belanja per satu kali PB hari Jumat?", "Maksimal Rp 15 - 25 Juta per minggu\nTidak ada batas (sesuai omset)", "Maksimal Rp 15.000.000 - 20.000.000", "Algoritma pemotong budget order", "Rp 15.000.000 - 20.000.000"),
        (9, "3. Prioritas Budget", "Jika total order melebihi plafon dana, barang mana yang wajib diprioritaskan?", "Wajib 100% amankan Kelas A\nPotong Kelas C dulu, lalu pangkas Kelas B", "Amankan Kelas A, pangkas Kelas C", "Logika seleksi auto-budgeting", "Kelas A 100%, Kelas C dipotong"),
        (10, "3. Sistem Bayar DC", "Bagaimana sistem pembayaran ke DC Indogrosir?", "Tunai saat kirim (COD)\nTempo 7-14 hari\nPotong deposit saldo virtual OMI", "Potong saldo virtual / Transfer tempo", "Manajemen arus kas toko", "Virtual Account / Tempo"),

        # PILAR 4: KETENTUAN SUPLIER (KARTON VS ECERAN)
        (11, "4. Aturan Kartonan", "Barang apa saja dari Indogrosir yang WAJIB dibeli per karton utuh?", "Mie instan (dus 40), Minyak pouch (dus 6/12), Air mineral botol (dus 24)\nSabun/shampo boleh ecer", "Mie, Minyak dus, Air kemasan karton wajib dus", "Pembulatan order ke kemasan karton", "Wajib karton untuk fast food & beverage"),
        (12, "4. Pembulatan Order", "Jika butuh 14 pcs tapi 1 karton isi 40 pcs, bagaimana aturan tokonya?", "Bulatkan ke atas jadi 1 karton (jika fast moving)\nBulatkan ke bawah 0 (jika slow moving)", "Kelas A bulatkan ke atas, Kelas C bulatkan ke bawah", "Aturan rounding up/down", "Round-up untuk Kelas A, Round-down C"),

        # PILAR 5: RETUR & KONSINYASI (SHRINKAGE)
        (13, "5. Retur Indogrosir", "Apakah DC Indogrosir menerima retur barang rusak atau mendekati expired?", "Bisa retur jika 2-3 bulan sebelum ED\nTidak bisa retur (toko menanggung)", "Bisa retur maksimal 2 bulan sebelum ED", "Modul proteksi expired date", "Retur 60-90 hari sebelum ED"),
        (14, "5. Sistem Produk 74", "Apakah produk fresh awalan 74 sistemnya konsinyasi (titip) atau beli putus?", "Konsinyasi (roti basi ditarik suplier)\nBeli putus (toko tanggung rugi)", "Roti konsinyasi, Telur beli putus", "Risiko shrinkage per kategori", "Roti: Konsinyasi | Telur: Beli Putus"),
        (15, "5. Jadwal Stok Opname", "Seberapa sering toko melakukan penghitungan fisik stok (Stock Opname)?", "Sebulan 1x penuh\nMingguan bergantian per lorong", "Sebulan 1x (akhir bulan)", "Sinkronisasi saldo stok riil", "Bulanan penuh + Mingguan rokok"),

        # PILAR 6: KEBIASAAN PEMBELI & JAM SIBUK
        (16, "6. Jam Puncak Toko", "Kapan jam paling ramai transaksi di toko Anda?", "Pagi (06.30 - 08.30) & Malam (17.00 - 21.00)\nSiang hari saat istirahat", "Pagi jam berangkat kerja & Malam jam 18-21", "Penjadwalan restock rak kasir", "Pagi sarapan & Sore-Malam rumah tangga"),
        (17, "6. Karakter Pembeli", "Siapa pembeli mayoritas di toko Anda?", "Warga perumahan sekitar (sembako, minyak, galon)\nAnak kos / pekerja lewat (rokok, kopi, roti)", "Campuran: Warga perumahan + pekerja lewat", "Dominasi kelompok barang pareto", "60% Rumah tangga, 40% Pekerja lewat"),

        # PILAR 7: ALUR STAF & SISTEM TEKNOLOGI
        (18, "7. Jumlah Staf Shift", "Berapa karyawan yang bertugas per shift?", "2 orang (1 kasir, 1 pramuniaga/merchandiser)\n1 orang kasir rangkap", "2 orang per shift", "Workload pengisian rak harian", "2 Orang per shift"),
        (19, "7. Serah Terima Rokok", "Apakah ada pengecekan fisik rokok setiap pergantian shift kasir?", "Ya, ada buku serah terima fisik rokok\nTidak, dihitung saat stock opname saja", "Ada buku serah terima rokok di meja kasir", "Kontrol barang bernilai tinggi", "Wajib serah terima tiap shift"),
        (20, "7. Laporan POS OMI", "Laporan apa saja yang bisa diekspor dari POS OMI selain Pareto?", "Laporan Penjualan Pareto Excel\nLaporan Saldo Stok Harian\nLaporan Penerimaan Barang (LPB)", "Pareto Penjualan & Saldo Stok Excel", "Kompatibilitas parser aplikasi", "Format Excel .xls/.xlsx POS OMI")
    ]

    for idx, (no, pilar, q, opt, ans, tech, rec) in enumerate(master_questions, 6):
        ws1.cell(row=idx, column=1, value=no).alignment = ALIGN_CENTER
        ws1.cell(row=idx, column=2, value=pilar).alignment = ALIGN_LEFT
        ws1.cell(row=idx, column=2).font = FONT_BOLD
        ws1.cell(row=idx, column=3, value=q).alignment = ALIGN_LEFT
        ws1.cell(row=idx, column=4, value=opt).alignment = ALIGN_LEFT
        
        c_ans = ws1.cell(row=idx, column=5, value=ans)
        c_ans.alignment = ALIGN_LEFT
        c_ans.fill = INPUT_FILL
        c_ans.font = FONT_BOLD

        ws1.cell(row=idx, column=6, value=tech).alignment = ALIGN_LEFT
        ws1.cell(row=idx, column=7, value=rec).alignment = ALIGN_LEFT

        for c_i in range(1, 8):
            cell = ws1.cell(row=idx, column=c_i)
            cell.border = BORDER_ALL
            if c_i not in [2, 5]:
                cell.font = FONT_REGULAR
        ws1.row_dimensions[idx].height = 32

    col_widths1 = {1: 5, 2: 18, 3: 40, 4: 35, 5: 35, 6: 28, 7: 28}
    for col_idx, width in col_widths1.items():
        ws1.column_dimensions[get_column_letter(col_idx)].width = width

    # =========================================================================
    # SHEET 2: KALKULATOR SIMULASI MIN-MAX DILENGKAPI BATASAN FISIK RAK/COOLER
    # =========================================================================
    ws2 = wb.create_sheet(title="2. Kalkulator Simulasi Min-Max")
    ws2.views.sheetView[0].showGridLines = True

    # Title Banner
    ws2.merge_cells("A1:R2")
    ws2["A1"] = "KALKULATOR SIMULASI MIN-MAX, SAFETY STOCK & KAPASITAS FISIK RAK (5-7m x 10-20m)"
    ws2["A1"].font = FONT_TITLE
    ws2["A1"].fill = NAVY_FILL
    ws2["A1"].alignment = ALIGN_CENTER

    ws2.merge_cells("A3:R3")
    ws2["A3"] = "Rumus: PKM Dihitung = (AVG Sales/Day × (LT + SS)) + Minor  |  Max Stock Efektif = MIN(PKM Dihitung, Kapasitas Fisik Rak)  |  Rekomendasi PB = IF(Stok <= Min, MAX(0, Max - Stok), 0)"
    ws2["A3"].font = FONT_SUBTITLE
    ws2["A3"].alignment = ALIGN_LEFT

    headers2 = [
        "No", "PLU", "Nama Produk", "Kategori", "Kelas", "Lokasi Display Fisik",
        "Penjualan\n30 Hari", "AVG Sales\n/ Hari", "Lead Time\n(Hari)", "Safety Stock\n(Hari)", 
        "Minor Facing\n(Rak/Pack)", "Safety Stock\n(Unit Fisik)", "Min Stock\n(Reorder Point)", 
        "PKM Rumus\n(Dihitung)", "Kapasitas Max\nRak / Cooler", "Max Stock\n(Plafon Efektif)",
        "Stok Riil\nSaat Ini", "Status Stok\n(Kesehatan Ritel)", "Rekomendasi\nOrder (PB)", "Estimasi Modal\nPB (Rp)"
    ]

    for col_idx, h in enumerate(headers2, 1):
        c = ws2.cell(row=5, column=col_idx, value=h)
        c.font = FONT_HEADER
        c.fill = BLUE_FILL
        c.alignment = ALIGN_HEADER
        c.border = BORDER_HEADER
    ws2.row_dimensions[5].height = 32

    # 15 Sampel Representatif Menggambarkan Kondisi Fisik Riil Toko
    # Kolom: (No, PLU, Nama, Kategori, Kelas, Lokasi, Sold_30, LT, SS_Days, Minor, Max_Shelf_Cap, Current_Stock, Unit_Cost)
    sample_items = [
        (1, "13002", "INDOMIE GORENG SPECIAL 85G", "Sembako", "A", "Gondola Tengah Bawah", 180, 3, 3, 10, 60, 8, 2800),
        (2, "13005", "AQUA AIR MINERAL 600ML", "Minuman", "A", "Cooler Showcase (Dingin)", 240, 3, 4, 12, 30, 15, 3000),
        (3, "17030", "AQUVIVA BTL 1600ML (BESAR)", "Minuman", "A", "Rak Kering / Lantai", 76, 3, 3, 8, 24, 4, 5200),
        (4, "15021", "SAMPOERNA MILD 16", "Rokok", "A", "Rak Kaca Kasir", 120, 3, 3, 10, 30, 5, 32000),
        (5, "14012", "MINYAK GORENG SANIA 2L", "Sembako", "A", "Gondola Bawah / Pallet", 60, 3, 3, 4, 16, 6, 34000),
        (6, "74001", "TITAN FRESH ROTI TAWAR KUPAS", "Fresh / 74", "A", "Meja Display Depan", 75, 1, 1, 3, 10, 2, 12000),
        (7, "74008", "TITAN TELUR AYAM NEGERI 10B", "Fresh / 74", "A", "Rak Khusus Fresh", 90, 1, 1, 4, 12, 3, 23000),
        (8, "16003", "FANTA STRAWBERRY 1L BTL", "Minuman", "B", "Cooler Showcase (Dingin)", 24, 3, 2, 4, 6, 2, 9500),
        (9, "16004", "COCA COLA 1L PET BTL", "Minuman", "B", "Cooler Showcase (Dingin)", 27, 3, 2, 4, 6, 1, 9500),
        (10, "17015", "CHITATO SAPI PANGGANG 68G", "Snack", "B", "Gondola Snack Atas", 30, 3, 2, 4, 12, 2, 10500),
        (11, "18002", "LIFEBUOY SABUN TOTAL 10 450ML", "Personal Care", "B", "Gondola Sabun", 24, 3, 2, 3, 10, 5, 21000),
        (12, "03286", "WALLS PPL CHO-VNL 90 (ES KRIM)", "Es Krim", "C", "Freezer Es Krim", 5, 3, 1, 2, 15, 12, 6000),
        (13, "04535", "ULTRA UHT COKLAT 125ML", "Minuman", "C", "Gondola Susu", 3, 3, 1, 2, 12, 8, 3500),
        (14, "19576", "CMORY YOG.T&C STRW 40ML", "Minuman", "C", "Cooler Showcase (Dingin)", 4, 3, 1, 2, 8, 10, 8500),
        (15, "21008", "BATERAI ABC ALKALINE AA 2S", "Lain-lain", "C", "Gantungan Kasir", 6, 3, 1, 2, 10, 9, 14000)
    ]

    for idx, (no, plu, name, cat, cls_p, loc, sold_30, lt, ss_days, minor, max_shelf, curr_stk, cost) in enumerate(sample_items, 6):
        r = idx
        ws2.cell(row=r, column=1, value=no).alignment = ALIGN_CENTER
        ws2.cell(row=r, column=2, value=plu).alignment = ALIGN_CENTER
        ws2.cell(row=r, column=3, value=name).alignment = ALIGN_LEFT
        ws2.cell(row=r, column=4, value=cat).alignment = ALIGN_LEFT
        ws2.cell(row=r, column=5, value=cls_p).alignment = ALIGN_CENTER
        ws2.cell(row=r, column=6, value=loc).alignment = ALIGN_LEFT
        
        # Qty Sold 30 Hari
        c_sold = ws2.cell(row=r, column=7, value=sold_30)
        c_sold.alignment = ALIGN_RIGHT
        c_sold.number_format = "#,##0"

        # AVG Sales/Day = Qty Sold / 30
        c_avg = ws2.cell(row=r, column=8, value=f"=ROUND(G{r}/30, 2)")
        c_avg.alignment = ALIGN_RIGHT
        c_avg.font = FONT_FORMULA
        c_avg.number_format = "0.00"

        # Lead Time
        c_lt = ws2.cell(row=r, column=9, value=lt)
        c_lt.alignment = ALIGN_CENTER

        # Safety Stock Days
        c_ss = ws2.cell(row=r, column=10, value=ss_days)
        c_ss.alignment = ALIGN_CENTER

        # Minor Facing
        c_min = ws2.cell(row=r, column=11, value=minor)
        c_min.alignment = ALIGN_RIGHT
        c_min.number_format = "#,##0"

        # Safety Stock Fisik (Unit) = ROUNDUP(AVG Sales * SS Days, 0)
        c_ss_unit = ws2.cell(row=r, column=12, value=f"=ROUNDUP(H{r}*J{r}, 0)")
        c_ss_unit.alignment = ALIGN_RIGHT
        c_ss_unit.font = FONT_FORMULA
        c_ss_unit.number_format = "#,##0"

        # Min Stock (ROP) = ROUNDUP((AVG Sales * LT) + SS Unit + Minor, 0)
        c_min_stk = ws2.cell(row=r, column=13, value=f"=ROUNDUP((H{r}*I{r})+L{r}+K{r}, 0)")
        c_min_stk.alignment = ALIGN_RIGHT
        c_min_stk.font = FONT_FORMULA
        c_min_stk.number_format = "#,##0"

        # PKM Rumus Murni = ROUNDUP((AVG Sales * (LT + SS)) + Minor, 0)
        c_pkm_raw = ws2.cell(row=r, column=14, value=f"=ROUNDUP((H{r}*(I{r}+J{r}))+K{r}, 0)")
        c_pkm_raw.alignment = ALIGN_RIGHT
        c_pkm_raw.font = FONT_FORMULA
        c_pkm_raw.number_format = "#,##0"

        # Kapasitas Max Rak / Cooler Toko (Fisik)
        c_shelf = ws2.cell(row=r, column=15, value=max_shelf)
        c_shelf.alignment = ALIGN_RIGHT
        c_shelf.fill = INPUT_FILL
        c_shelf.font = FONT_BOLD
        c_shelf.number_format = "#,##0"

        # Max Stock Efektif = MIN(PKM Rumus Murni, Kapasitas Max Rak)
        c_max_eff = ws2.cell(row=r, column=16, value=f"=MIN(N{r}, O{r})")
        c_max_eff.alignment = ALIGN_RIGHT
        c_max_eff.font = FONT_FORMULA
        c_max_eff.number_format = "#,##0"

        # Sisa Stok Riil Saat Ini
        c_curr = ws2.cell(row=r, column=17, value=curr_stk)
        c_curr.alignment = ALIGN_RIGHT
        c_curr.fill = INPUT_FILL
        c_curr.font = FONT_BOLD
        c_curr.number_format = "#,##0"

        # Status Kesehatan Stok (5 Zona)
        c_status = ws2.cell(row=r, column=18, 
            value=f'=IF(Q{r}<=0, "🔴 OOS (HABIS)", IF(Q{r}<=L{r}, "🟠 KRITIS", IF(Q{r}<=M{r}, "🟡 REORDER", IF(Q{r}>P{r}, "🟣 OVERSTOCK", "🟢 OPTIMAL"))))'
        )
        c_status.alignment = ALIGN_CENTER
        c_status.font = FONT_BOLD

        # Rekomendasi Order PB = IF(Stok <= Min, MAX(0, Max - Stok), 0)
        c_order = ws2.cell(row=r, column=19, value=f"=IF(Q{r}<=M{r}, MAX(0, P{r}-Q{r}), 0)")
        c_order.alignment = ALIGN_RIGHT
        c_order.font = FONT_FORMULA
        c_order.number_format = "#,##0"

        # Estimasi Modal Belanja = Rekomendasi Order * Unit Cost
        c_cost = ws2.cell(row=r, column=20, value=f"=S{r}*{cost}")
        c_cost.alignment = ALIGN_RIGHT
        c_cost.font = FONT_FORMULA
        c_cost.number_format = "Rp #,##0"

        for col_i in range(1, 21):
            cell = ws2.cell(row=r, column=col_i)
            cell.border = BORDER_ALL
            if col_i not in [8, 12, 13, 14, 15, 16, 17, 18, 19, 20]:
                cell.font = FONT_REGULAR
        ws2.row_dimensions[r].height = 24

    # Total Row at bottom
    row_tot = len(sample_items) + 6
    ws2.merge_cells(f"A{row_tot}:R{row_tot}")
    ws2[f"A{row_tot}"] = "TOTAL ESTIMASI KEBUTUHAN MODAL PEMESANAN (PB JUMAT):"
    ws2[f"A{row_tot}"].font = FONT_BOLD
    ws2[f"A{row_tot}"].alignment = ALIGN_RIGHT
    ws2[f"A{row_tot}"].fill = SECTION_FILL

    c_sum_units = ws2.cell(row=row_tot, column=19, value=f"=SUM(S6:S{row_tot-1})")
    c_sum_units.font = FONT_BOLD
    c_sum_units.alignment = ALIGN_RIGHT
    c_sum_units.number_format = "#,##0"
    c_sum_units.fill = SECTION_FILL

    c_sum_cost = ws2.cell(row=row_tot, column=20, value=f"=SUM(T6:T{row_tot-1})")
    c_sum_cost.font = FONT_BOLD
    c_sum_cost.alignment = ALIGN_RIGHT
    c_sum_cost.number_format = "Rp #,##0"
    c_sum_cost.fill = SECTION_FILL

    for c_i in range(1, 21):
        ws2.cell(row=row_tot, column=c_i).border = BORDER_ALL
    ws2.row_dimensions[row_tot].height = 26

    # Column widths Sheet 2
    col_widths2 = {
        1: 5, 2: 10, 3: 32, 4: 14, 5: 7, 6: 25, 7: 12, 8: 12, 9: 11, 10: 12,
        11: 13, 12: 14, 13: 15, 14: 14, 15: 15, 16: 15, 17: 13, 18: 18, 19: 14, 20: 18
    }
    for col_idx, width in col_widths2.items():
        ws2.column_dimensions[get_column_letter(col_idx)].width = width

    # =========================================================================
    # SHEET 3: AUDIT FISIK RAK, COOLER & GONDOLA (PLANOGRAM AUDIT)
    # =========================================================================
    ws3 = wb.create_sheet(title="3. Audit Fisik Rak & Cooler")
    ws3.views.sheetView[0].showGridLines = True

    ws3.merge_cells("A1:G2")
    ws3["A1"] = "LEMBAR AUDIT FISIK KAPASITAS RAK & COOLER TOKO (5-7m x 10-20m)"
    ws3["A1"].font = FONT_TITLE
    ws3["A1"].fill = NAVY_FILL
    ws3["A1"].alignment = ALIGN_CENTER

    ws3.merge_cells("A3:G3")
    ws3["A3"] = "Catat kapasitas fisik nyata di toko Anda. Angka ini digunakan sistem untuk mencegah barang dipesan melebihi daya tampung rak."
    ws3["A3"].font = FONT_SUBTITLE
    ws3["A3"].alignment = ALIGN_LEFT

    headers3 = ["No", "Area / Modul Display", "Kategori Produk", "Jumlah Susun (Tier)", "Estimasi Muat Facing (Baris)", "Kapasitas Maksimal Unit", "Catatan Khusus Lapangan Toko"]
    for col_idx, h in enumerate(headers3, 1):
        c = ws3.cell(row=5, column=col_idx, value=h)
        c.font = FONT_HEADER
        c.fill = BLUE_FILL
        c.alignment = ALIGN_HEADER
        c.border = BORDER_HEADER
    ws3.row_dimensions[5].height = 28

    store_fixtures = [
        (1, "Cooler Showcase 1", "Minuman Dingin (Soda, Teh, Isotonik)", "5 Rak Kaca", "25 - 30 Facing", "120 - 150 Botol", "Prioritas minuman botol 330ml - 600ml"),
        (2, "Cooler Showcase 2", "Susu Dingin, Kopi Cup, Yogurt", "5 Rak Kaca", "25 - 30 Facing", "120 - 150 Cup/Botol", "Wajib FIFO (First In First Out) karena rentan expired"),
        (3, "Gondola Kering 1", "Air Mineral 1500ml & Galon", "Lantai / Rak Bawah", "4 - 6 Karton", "48 - 72 Botol", "Ditaruh di lantai/rak bawah karena botol besar"),
        (4, "Gondola Tengah A", "Mie Instan & Sembako", "4 Susun", "16 - 20 Facing", "160 - 200 Bungkus", "Mie instan perputaran paling cepat"),
        (5, "Gondola Tengah B", "Minyak Goreng 2L & Beras", "3 Susun Bawah", "6 - 8 Facing", "24 - 32 Pouch / Sak", "Barang berat, ditaruh di susunan bawah"),
        (6, "Gondola Snack 1", "Keripik & Biskuit Kaleng/Pack", "5 Susun", "20 - 25 Facing", "80 - 100 Pack", "Kemasan kembung makan tempat"),
        (7, "Gondola Personal Care", "Sabun, Shampo, Pasta Gigi", "5 Susun", "25 - 30 Facing", "100 - 120 Pcs", "Botol kecil, kapasitas muat banyak"),
        (8, "Rak Kaca Kasir", "Rokok & Susu Bayi Mahal", "4 Susun Kaca", "40 - 50 Facing Rokok", "200 - 300 Bungkus", "Area khusus pengawasan kasir (anti-theft)"),
        (9, "Meja Display Depan", "Fresh Titan PLU 74 (Roti, Kue)", "2 Susun Meja", "8 - 10 Facing", "20 - 30 Bungkus", "Produk cepat laku, dekat pintu masuk"),
        (10, "End-Cap Promo Kasir", "Snack Promo / Minuman Kaleng", "4 Susun", "12 - 16 Facing", "48 - 64 Pcs", "Barang promosi mingguan / diskon Indogrosir")
    ]

    for idx, (no, fix_name, cat, tiers, fac, cap, notes) in enumerate(store_fixtures, 6):
        ws3.cell(row=idx, column=1, value=no).alignment = ALIGN_CENTER
        ws3.cell(row=idx, column=2, value=fix_name).alignment = ALIGN_LEFT
        ws3.cell(row=idx, column=2).font = FONT_BOLD
        ws3.cell(row=idx, column=3, value=cat).alignment = ALIGN_LEFT
        ws3.cell(row=idx, column=4, value=tiers).alignment = ALIGN_CENTER
        ws3.cell(row=idx, column=5, value=fac).alignment = ALIGN_CENTER
        
        c_cap = ws3.cell(row=idx, column=6, value=cap)
        c_cap.alignment = ALIGN_CENTER
        c_cap.fill = INPUT_FILL
        c_cap.font = FONT_BOLD

        ws3.cell(row=idx, column=7, value=notes).alignment = ALIGN_LEFT

        for c_i in range(1, 8):
            cell = ws3.cell(row=idx, column=c_i)
            cell.border = BORDER_ALL
            if c_i not in [2, 6]:
                cell.font = FONT_REGULAR
        ws3.row_dimensions[idx].height = 26

    col_widths3 = {1: 5, 2: 24, 3: 35, 4: 20, 5: 25, 6: 25, 7: 42}
    for col_idx, width in col_widths3.items():
        ws3.column_dimensions[get_column_letter(col_idx)].width = width

    # =========================================================================
    # SHEET 4: GLOSARIUM & STANDAR LOGIKA SISTEM
    # =========================================================================
    ws4 = wb.create_sheet(title="4. Glosarium & Rumus Standar")
    ws4.views.sheetView[0].showGridLines = True

    ws4.merge_cells("A1:E2")
    ws4["A1"] = "KAMUS RESMI FORMULA MANAJEMEN INVENTARIS TOKO OMI"
    ws4["A1"].font = FONT_TITLE
    ws4["A1"].fill = NAVY_FILL
    ws4["A1"].alignment = ALIGN_CENTER

    headers4 = ["No", "Istilah Teknis", "Definisi Operasional", "Formula Matematis", "Penerapan Nyata di Toko Anda"]
    for col_idx, h in enumerate(headers4, 1):
        c = ws4.cell(row=4, column=col_idx, value=h)
        c.font = FONT_HEADER
        c.fill = BLUE_FILL
        c.alignment = ALIGN_HEADER
        c.border = BORDER_HEADER
    ws4.row_dimensions[4].height = 26

    glossary = [
        (1, "PKM Dihitung (Kebutuhan)", "Plafon kuantitas teoritis berdasarkan laju penjualan dan waktu tunggu.", "PKM = (AVG Sales/Day × (LT + SS)) + Minor", "Menghitung kebutuhan stok aman tanpa mengandalkan angka statis suplier."),
        (2, "Max Stock Efektif (Plafon Nyata)", "Batas mutlak stok toko dengan memperhitungkan kapasitas fisik rak/cooler.", "Max Stock = MIN(PKM Dihitung, Kapasitas Rak)", "Mencegah kardus menumpuk berantakan di lorong toko 5-7 meter."),
        (3, "Safety Stock (SS Fisik)", "Unit fisik stok darurat pencegah rak kosong di hari Sabtu-Minggu.", "SS = AVG Sales/Day × Safety Stock Days", "Kelas A: 3-4 hari buffer | Kelas B: 2 hari | Kelas C: 1 hari."),
        (4, "Min Stock (Reorder Point)", "Titik lampu kuning. Begitu stok menyentuh angka ini, barang wajib masuk PB.", "Min Stock = (AVG Sales × LT) + SS + Minor", "Memberi tahu staf kapan waktu paling tepat untuk melakukan pemesanan."),
        (5, "Minor Facing", "Jumlah barang minimal yang harus berdiri di bibir rak agar tidak ompong.", "Tergantung kategori (Minuman: 6, Snack: 4, Sembako: 3)", "Menjaga daya tarik visual pajangan rak di mata pembeli."),
        (6, "5 Zona Kesehatan Stok", "Status otomatis: OOS (Merah), Kritis (Oranye), Reorder (Kuning), Sehat (Hijau), Overstock (Ungu).", "IF State Machine Logic", "Kasir atau owner langsung tahu kondisi barang dalam 3 detik."),
        (7, "Rekomendasi PB Anti-Overstock", "Jumlah fisik order yang wajib dipesan ke Indogrosir hari Jumat.", "Order = IF(Stok <= Min, MAX(0, Max - Stok), 0)", "Barang sehat atau overstock otomatis bernilai order 0 agar modal tidak macet.")
    ]

    for idx_g, (no, term, defn, form, obj) in enumerate(glossary, 5):
        ws4.cell(row=idx_g, column=1, value=no).alignment = ALIGN_CENTER
        ws4.cell(row=idx_g, column=2, value=term).alignment = ALIGN_LEFT
        ws4.cell(row=idx_g, column=2).font = FONT_BOLD
        ws4.cell(row=idx_g, column=3, value=defn).alignment = ALIGN_LEFT
        ws4.cell(row=idx_g, column=4, value=form).alignment = ALIGN_LEFT
        ws4.cell(row=idx_g, column=4).font = FONT_FORMULA
        ws4.cell(row=idx_g, column=5, value=obj).alignment = ALIGN_LEFT

        for c_i in range(1, 6):
            cell = ws4.cell(row=idx_g, column=c_i)
            cell.border = BORDER_ALL
            if c_i not in [2, 4]:
                cell.font = FONT_REGULAR
        ws4.row_dimensions[idx_g].height = 28

    col_widths4 = {1: 5, 2: 28, 3: 40, 4: 45, 5: 45}
    for col_idx, width in col_widths4.items():
        ws4.column_dimensions[get_column_letter(col_idx)].width = width

    # Save to workspace root (handle file locked in Excel)
    out_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Formulir_Riset_Manajemen_Stok_OMI.xlsx")
    saved_path = out_path
    try:
        wb.save(out_path)
    except PermissionError:
        saved_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Formulir_Riset_Manajemen_Stok_OMI_v2.xlsx")
        wb.save(saved_path)
        print(f"[CATATAN] File utama sedang dibuka di Excel. Berhasil disimpan sebagai versi terbarukan di: {saved_path}")
        return saved_path

    print(f"Advanced Excel file successfully updated at: {saved_path}")
    return saved_path

if __name__ == "__main__":
    build_advanced_research_excel()
