import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import customtkinter as ctk
import pandas as pd
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.pyplot as plt

from src.parser import parse_excel_file
from src.pareto_engine import calculate_pareto, export_pareto_to_excel
from src.database import (
    init_db, save_period_data, get_all_periods, get_period_items, 
    get_available_years, get_item_yearly_trend, delete_period, cleanup_corrupted_periods,
    get_distinct_plu_prefixes, get_periods_in_range
)
from src.chart_engine import render_12_month_trend
from src.recommendation_engine import generate_trend_recommendation
from src.recap_engine import calculate_multi_period_recap, export_multi_period_recap_excel

class ParetoDesktopApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        # Window configuration
        self.title("Sistem Analisa Pareto & Tren Penjualan Minimarket")
        self.geometry("1360x900")
        self.minsize(1160, 760)
        
        # Window icon
        icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass
        
        # Modern Slate Dark Theme
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        
        # State variables
        self.current_period_id = None
        self.current_period_label = ""
        self.selected_year = 2026
        self.metric_mode = 'DUAL'
        self.current_df = pd.DataFrame()
        self.selected_item_name = ""
        self.selected_item_plu = ""
        
        # Filter variables
        self.trend_class_filter = 'ALL'
        self.trend_prefix_filter = 'ALL'
        self.trend_search_query = ''
        self.filtered_items_map = {}
        self.display_df = pd.DataFrame()
        
        # Initialize Database
        init_db()
        
        # Build Single-View UI Layout
        self._build_header()
        self._build_kpi_bar()
        self._build_trend_section()
        self._build_pareto_table_section()
        
        # Load existing data on startup
        self._refresh_period_list()
        
    # -------------------------------------------------------------
    # 1. HEADER SECTION
    # -------------------------------------------------------------
    def _build_header(self):
        header_frame = ctk.CTkFrame(self, corner_radius=0, height=62, fg_color="#0F172A", border_width=1, border_color="#1E293B")
        header_frame.pack(side="top", fill="x", padx=0, pady=0)
        header_frame.pack_propagate(False)
        
        title_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_box.pack(side="left", padx=18, pady=6)
        
        title_row = ctk.CTkFrame(title_box, fg_color="transparent")
        title_row.pack(anchor="w")
        
        badge_app = ctk.CTkLabel(
            title_row,
            text="PARETO ANALYTICS",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#0369A1",
            text_color="#E0F2FE",
            corner_radius=4,
            padx=7,
            pady=2
        )
        badge_app.pack(side="left", padx=(0, 8))
        
        lbl_title = ctk.CTkLabel(
            title_row, 
            text="DASHBOARD ANALISA PARETO & TREN PENJUALAN", 
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            text_color="#F8FAFC"
        )
        lbl_title.pack(side="left")
        
        self.lbl_store = ctk.CTkLabel(
            title_box, 
            text="Toko: Menunggu data... | Periode: -", 
            font=ctk.CTkFont(family="Segoe UI", size=12), 
            text_color="#94A3B8"
        )
        self.lbl_store.pack(anchor="w", pady=(1, 0))
        
        # Right Controls: Upload, Manage Periods, Delete Current Period, and Period Selector
        ctrl_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        ctrl_box.pack(side="right", padx=16, pady=8)
        
        self.btn_upload = ctk.CTkButton(
            ctrl_box, 
            text="+ Unggah File Excel", 
            command=self._on_upload_clicked,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32, 
            corner_radius=6,
            fg_color="#0284C7", 
            hover_color="#0369A1"
        )
        self.btn_upload.pack(side="right", padx=(8, 0))
        
        self.btn_recap = ctk.CTkButton(
            ctrl_box,
            text="📊 Rekap Multi-Bulan",
            command=self._open_multi_period_recap_modal,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            corner_radius=6,
            fg_color="#7C3AED",
            hover_color="#6D28D9"
        )
        self.btn_recap.pack(side="right", padx=(6, 0))
        
        self.btn_manage_periods = ctk.CTkButton(
            ctrl_box,
            text="Kelola Periode",
            command=self._open_manage_periods_modal,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            width=100,
            corner_radius=6,
            fg_color="#475569",
            hover_color="#334155"
        )
        self.btn_manage_periods.pack(side="right", padx=(6, 0))
        
        self.btn_delete_period = ctk.CTkButton(
            ctrl_box,
            text="Hapus Periode Ini",
            command=self._on_delete_current_period_clicked,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            width=115,
            corner_radius=6,
            fg_color="#DC2626",
            hover_color="#B91C1C"
        )
        self.btn_delete_period.pack(side="right", padx=(6, 0))
        
        self.combo_period = ctk.CTkComboBox(
            ctrl_box, 
            width=165, 
            height=32, 
            command=self._on_period_selected,
            state="readonly",
            corner_radius=6,
            fg_color="#1E293B",
            border_color="#334155"
        )
        self.combo_period.pack(side="right", padx=4)
        
        lbl_period = ctk.CTkLabel(
            ctrl_box, 
            text="Periode:", 
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#CBD5E1"
        )
        lbl_period.pack(side="right", padx=4)

    # -------------------------------------------------------------
    # 2. PARETO KPI BAR (5 METRIC CARDS)
    # -------------------------------------------------------------
    def _build_kpi_bar(self):
        kpi_frame = ctk.CTkFrame(self, fg_color="transparent")
        kpi_frame.pack(fill="x", padx=16, pady=(8, 4))
        
        self.card_total = self._create_kpi_card(
            kpi_frame, "Total Omset Toko", "Rp 0", "0 Unit terjual", "#38BDF8", "#0284C7"
        )
        self.card_class_a = self._create_kpi_card(
            kpi_frame, "Kelas A (Vital)", "Rp 0 (80%)", "0 Barang (0% SKU)", "#F87171", "#DC2626"
        )
        self.card_class_b = self._create_kpi_card(
            kpi_frame, "Kelas B (Sekunder)", "Rp 0 (15%)", "0 Barang (0% SKU)", "#FBBF24", "#D97706"
        )
        self.card_class_c = self._create_kpi_card(
            kpi_frame, "Kelas C (Pelengkap)", "Rp 0 (5%)", "0 Barang (0% SKU)", "#94A3B8", "#475569"
        )
        self.card_portfolio = self._create_kpi_card(
            kpi_frame, "Total Portfolio Produk", "0 SKU", "100% Produk Terdaftar", "#34D399", "#059669"
        )
        
    def _create_kpi_card(self, parent, title, value, subtitle, text_accent, bar_accent):
        card = ctk.CTkFrame(parent, height=66, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        card.pack(side="left", fill="both", expand=True, padx=3)
        card.pack_propagate(False)
        
        lbl_title = ctk.CTkLabel(card, text=title, font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"), text_color="#94A3B8")
        lbl_title.pack(anchor="w", padx=12, pady=(5, 0))
        
        lbl_val = ctk.CTkLabel(card, text=value, font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"), text_color=text_accent)
        lbl_val.pack(anchor="w", padx=12, pady=(0, 0))
        
        lbl_sub = ctk.CTkLabel(card, text=subtitle, font=ctk.CTkFont(family="Segoe UI", size=10), text_color="#64748B")
        lbl_sub.pack(anchor="w", padx=12, pady=(0, 4))
        
        card.lbl_title = lbl_title
        card.lbl_val = lbl_val
        card.lbl_sub = lbl_sub
        return card

    # -------------------------------------------------------------
    # 3. 12-MONTH SALES TREND & SMART RECOMMENDATION SECTION
    # -------------------------------------------------------------
    def _build_trend_section(self):
        trend_box = ctk.CTkFrame(self, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        trend_box.pack(fill="x", padx=16, pady=(4, 4))
        
        # ROW 1: SEARCH, FILTER, AND ITEM SELECTION
        row1 = ctk.CTkFrame(trend_box, height=40, fg_color="transparent")
        row1.pack(fill="x", padx=12, pady=(8, 4))
        
        lbl_search = ctk.CTkLabel(row1, text="Cari:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#E2E8F0")
        lbl_search.pack(side="left", padx=(0, 4))
        
        self.entry_search_item = ctk.CTkEntry(
            row1, 
            width=160, 
            height=32, 
            placeholder_text="Nama atau PLU...",
            corner_radius=6,
            fg_color="#0F172A",
            border_color="#334155"
        )
        self.entry_search_item.pack(side="left", padx=(0, 8))
        self.entry_search_item.bind("<KeyRelease>", self._on_search_keyrelease)
        self.entry_search_item.bind("<Return>", self._on_search_enter)

        lbl_prefix = ctk.CTkLabel(row1, text="Kategori PLU:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#E2E8F0")
        lbl_prefix.pack(side="left", padx=(0, 4))

        self.combo_prefix_filter = ctk.CTkComboBox(
            row1,
            width=220,
            height=32,
            values=["Semua Kategori (Semua PLU)"],
            command=self._on_prefix_filter_changed,
            corner_radius=6,
            fg_color="#0F172A",
            border_color="#334155"
        )
        self.combo_prefix_filter.pack(side="left", padx=(0, 8))
        self.combo_prefix_filter.set("Semua Kategori (Semua PLU)")
        self.combo_prefix_filter.bind("<Return>", self._on_prefix_filter_enter)
        
        lbl_filter_cls = ctk.CTkLabel(row1, text="Kelas:", font=ctk.CTkFont(size=12, weight="bold"), text_color="#E2E8F0")
        lbl_filter_cls.pack(side="left", padx=(0, 4))
        
        self.seg_class_trend = ctk.CTkSegmentedButton(
            row1, 
            values=["Semua", "Kelas A", "Kelas B", "Kelas C"],
            command=self._on_class_filter_changed,
            corner_radius=6,
            selected_color="#0284C7"
        )
        self.seg_class_trend.pack(side="left", padx=(0, 8))
        self.seg_class_trend.set("Semua")
        
        self.item_combo = ctk.CTkComboBox(
            row1, 
            width=270, 
            height=32, 
            command=self._on_item_combo_selected,
            corner_radius=6,
            fg_color="#0F172A",
            border_color="#334155"
        )
        self.item_combo.pack(side="left", padx=(0, 6))
        self.item_combo.set("Pilih barang...")
        
        self.lbl_trend_count = ctk.CTkLabel(row1, text="(0 barang)", font=ctk.CTkFont(size=11), text_color="#94A3B8")
        self.lbl_trend_count.pack(side="left", padx=(0, 8))
        
        self.lbl_badge_class = ctk.CTkLabel(
            row1, 
            text="KELAS -", 
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#334155", 
            text_color="#FFFFFF",
            corner_radius=6, 
            padx=12, 
            pady=3
        )
        self.lbl_badge_class.pack(side="right", padx=5)

        # ROW 2: CHART CONTROLS & ITEM METRICS
        row2 = ctk.CTkFrame(trend_box, height=36, fg_color="#0F172A", corner_radius=6, border_width=1, border_color="#334155")
        row2.pack(fill="x", padx=12, pady=(0, 6))
        
        lbl_year = ctk.CTkLabel(row2, text="Tahun Kalender:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_year.pack(side="left", padx=(10, 4), pady=3)
        
        self.combo_year = ctk.CTkComboBox(
            row2, 
            width=85, 
            height=26, 
            values=["2026"], 
            command=self._on_year_changed,
            corner_radius=6,
            fg_color="#1E293B",
            border_color="#334155"
        )
        self.combo_year.pack(side="left", padx=(0, 12), pady=3)
        
        self.seg_metric = ctk.CTkSegmentedButton(
            row2, 
            values=["Dual (Qty & Omset)", "Kuantitas (Pcs)", "Nilai Omset (Rp)"],
            command=self._on_metric_changed,
            corner_radius=6,
            height=26,
            selected_color="#0284C7"
        )
        self.seg_metric.pack(side="left", padx=(0, 15), pady=3)
        self.seg_metric.set("Dual (Qty & Omset)")
        
        self.lbl_item_stats = ctk.CTkLabel(
            row2, 
            text="Qty Terjual: - | Omset: - | Kontribusi Kumulatif: -",
            font=ctk.CTkFont(size=11, weight="bold"), 
            text_color="#CBD5E1"
        )
        self.lbl_item_stats.pack(side="left", padx=10, pady=3)
        
        # ROW 3: SPLIT VIEW (CHART ON LEFT, SMART RECOMMENDATION ON RIGHT)
        content_row = ctk.CTkFrame(trend_box, fg_color="transparent")
        content_row.pack(fill="x", padx=12, pady=(0, 8))
        
        # Chart Canvas (Left, ~70% width)
        self.chart_frame = ctk.CTkFrame(content_row, height=210, fg_color="#0F172A", corner_radius=8, border_width=1, border_color="#334155")
        self.chart_frame.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.chart_frame.pack_propagate(False)
        
        self.fig = plt.Figure(figsize=(7.5, 2.3), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.chart_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=2, pady=2)
        
        # Recommendation Card (Right, ~35% width, spacious 430px)
        self.rec_card = ctk.CTkFrame(content_row, width=430, height=210, fg_color="#0F172A", corner_radius=8, border_width=1, border_color="#334155")
        self.rec_card.pack(side="right", fill="y", padx=0)
        self.rec_card.pack_propagate(False)
        
        # Row 1: Badge on its own line
        rec_top_row = ctk.CTkFrame(self.rec_card, fg_color="transparent")
        rec_top_row.pack(fill="x", padx=14, pady=(8, 2))
        
        self.lbl_rec_badge = ctk.CTkLabel(
            rec_top_row, 
            text="ANALISIS PARETO", 
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#0284C7", 
            text_color="#FFFFFF", 
            corner_radius=4, 
            padx=8, 
            pady=2
        )
        self.lbl_rec_badge.pack(side="left")
        
        # Row 2: Headline with full width so it is never clipped
        self.lbl_rec_headline = ctk.CTkLabel(
            self.rec_card, 
            text="Rekomendasi Bisnis", 
            font=ctk.CTkFont(size=12, weight="bold"), 
            text_color="#F8FAFC",
            anchor="w",
            wraplength=400
        )
        self.lbl_rec_headline.pack(fill="x", padx=14, pady=(3, 3))
        
        # Row 3: Bullet points advice
        self.lbl_rec_body = ctk.CTkLabel(
            self.rec_card, 
            text="Pilih barang dari daftar atau klik baris pada tabel di bawah untuk melihat grafik tren 12 bulan dan rekomendasi strategi penjualan.",
            font=ctk.CTkFont(size=11), 
            text_color="#94A3B8", 
            justify="left", 
            anchor="w",
            wraplength=400
        )
        self.lbl_rec_body.pack(fill="x", padx=14, pady=(2, 6))
        
        render_12_month_trend(self.fig, [], "")
        self.canvas.draw()

    # -------------------------------------------------------------
    # 4. PARETO RANKING & CONTRIBUTION TABLE SECTION
    # -------------------------------------------------------------
    def _build_pareto_table_section(self):
        table_container = ctk.CTkFrame(self, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        table_container.pack(fill="both", expand=True, padx=16, pady=(4, 12))
        
        # Table Header Bar
        tbl_bar = ctk.CTkFrame(table_container, height=40, fg_color="transparent")
        tbl_bar.pack(fill="x", padx=12, pady=(6, 4))
        
        lbl_tbl_title = ctk.CTkLabel(
            tbl_bar, 
            text="Tabel Kontribusi & Peringkat Pareto (Urut Omset Tertinggi)", 
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"), 
            text_color="#F8FAFC"
        )
        lbl_tbl_title.pack(side="left", padx=(4, 10))
        
        self.lbl_table_count = ctk.CTkLabel(
            tbl_bar, 
            text="Menampilkan ... barang", 
            font=ctk.CTkFont(size=11), 
            text_color="#94A3B8"
        )
        self.lbl_table_count.pack(side="left", padx=4)
        
        btn_export = ctk.CTkButton(
            tbl_bar, 
            text="Ekspor Tabel Pareto (.xlsx)", 
            command=self._on_export_pareto_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=30, 
            corner_radius=6,
            fg_color="#10B981", 
            hover_color="#059669"
        )
        btn_export.pack(side="right", padx=4)
        
        # Treeview Container
        tree_frame = ctk.CTkFrame(table_container, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        tree_frame.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        
        style = ttk.Style()
        style.theme_use("default")
        style.configure(
            "Treeview", 
            background="#0F172A", 
            foreground="#F8FAFC", 
            fieldbackground="#0F172A",
            rowheight=26,
            font=("Segoe UI", 10)
        )
        style.configure(
            "Treeview.Heading", 
            background="#1E293B", 
            foreground="#F8FAFC", 
            relief="flat",
            font=("Segoe UI", 10, "bold")
        )
        style.map("Treeview", background=[('selected', '#0284C7')])
        
        cols = ("rank", "plu", "name", "cls", "sold", "price", "sales", "cum_pct")
        self.tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="browse")
        
        self.tree.heading("rank", text="Peringkat (#)")
        self.tree.heading("plu", text="Kode PLU")
        self.tree.heading("name", text="Nama Barang")
        self.tree.heading("cls", text="Kelas Pareto")
        self.tree.heading("sold", text="Qty Terjual")
        self.tree.heading("price", text="Harga (Rp)")
        self.tree.heading("sales", text="Total Omset (Rp)")
        self.tree.heading("cum_pct", text="Kumulatif (%)")
        
        self.tree.column("rank", width=85, anchor="center")
        self.tree.column("plu", width=105, anchor="center")
        self.tree.column("name", width=380, anchor="w")
        self.tree.column("cls", width=95, anchor="center")
        self.tree.column("sold", width=95, anchor="e")
        self.tree.column("price", width=110, anchor="e")
        self.tree.column("sales", width=145, anchor="e")
        self.tree.column("cum_pct", width=110, anchor="e")
        
        v_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=v_scroll.set)
        
        self.tree.pack(side="left", fill="both", expand=True, padx=(2, 0), pady=2)
        v_scroll.pack(side="right", fill="y", padx=(0, 2), pady=2)
        
        # Tags for Pareto Classes
        self.tree.tag_configure("class_a", foreground="#F87171", font=("Segoe UI", 10, "bold"))
        self.tree.tag_configure("class_b", foreground="#FBBF24")
        self.tree.tag_configure("class_c", foreground="#94A3B8")
        
        # Interactive click on table row to select item
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_row_selected)

    # -------------------------------------------------------------
    # 5. DATA HANDLING & LOGIC
    # -------------------------------------------------------------
    def _refresh_period_list(self):
        periods = get_all_periods()
        years = get_available_years()
        self.combo_year.configure(values=[str(y) for y in years])
        if years:
            self.selected_year = years[0]
            self.combo_year.set(str(years[0]))
            
        if periods:
            labels = [p['period_label'] for p in periods]
            self.combo_period.configure(values=labels)
            
            # Keep current period if it still exists, else use latest
            matched = [p for p in periods if p['id'] == self.current_period_id]
            target = matched[0] if matched else periods[-1]
            self.combo_period.set(target['period_label'])
            self._load_period(target['id'], target['period_label'])
        else:
            self._reset_empty_state()

    def _reset_empty_state(self):
        self.combo_period.configure(values=["Belum ada data"])
        self.combo_period.set("Belum ada data")
        self.current_period_id = None
        self.current_period_label = ""
        self.current_df = pd.DataFrame()
        self.display_df = pd.DataFrame()
        self.selected_item_name = None
        self.selected_item_plu = None
        self.lbl_store.configure(text="Toko: Belum ada periode laporan yang dimuat | Silakan klik '+ Unggah File Excel'")
        
        # Reset 5 KPI Cards
        self.card_total.lbl_val.configure(text="Rp 0")
        self.card_total.lbl_sub.configure(text="0 Unit terjual")
        self.card_class_a.lbl_val.configure(text="Rp 0 (0.0%)")
        self.card_class_a.lbl_sub.configure(text="0 Barang (0.0% SKU)")
        self.card_class_b.lbl_val.configure(text="Rp 0 (0.0%)")
        self.card_class_b.lbl_sub.configure(text="0 Barang (0.0% SKU)")
        self.card_class_c.lbl_val.configure(text="Rp 0 (0.0%)")
        self.card_class_c.lbl_sub.configure(text="0 Barang (0.0% SKU)")
        self.card_portfolio.lbl_val.configure(text="0 SKU")
        self.card_portfolio.lbl_sub.configure(text="100% Portofolio Toko")
        
        self.item_combo.configure(values=["Belum ada data"])
        self.item_combo.set("Pilih barang...")
        self.combo_prefix_filter.configure(values=["Semua Kategori (Semua PLU)"])
        self.combo_prefix_filter.set("Semua Kategori (Semua PLU)")
        self.trend_prefix_filter = 'ALL'
        self.lbl_trend_count.configure(text="(0 barang)")
        self.lbl_table_count.configure(text="Menampilkan 0 dari 0 barang")
        self._render_table_rows(pd.DataFrame())
        
        self.fig.clear()
        render_12_month_trend(self.fig, [], "")
        self.canvas.draw()
        self.lbl_rec_badge.configure(text="ANALISIS PARETO", fg_color="#0284C7")
        self.lbl_rec_headline.configure(text="Belum ada data laporan yang dimuat")
        self.lbl_rec_body.configure(text="Silakan klik tombol '+ Unggah File Excel' untuk memasukkan laporan penjualan bulanan.")

    def _on_delete_current_period_clicked(self):
        if not self.current_period_id or not self.current_period_label:
            messagebox.showwarning("Pilih Periode", "Tidak ada periode laporan yang aktif untuk dihapus.")
            return
            
        confirm = messagebox.askyesno(
            "Konfirmasi Hapus Periode",
            f"Apakah Anda yakin ingin menghapus data periode:\n\n"
            f"   » {self.current_period_label}\n\n"
            f"PERINGATAN: Seluruh data transaksi barang dan riwayat Pareto pada periode ini akan dihapus permanen dari sistem toko.",
            icon="warning"
        )
        if confirm:
            target_label = self.current_period_label
            delete_period(self.current_period_id)
            self._refresh_period_list()
            messagebox.showinfo("Periode Dihapus", f"Data periode '{target_label}' berhasil dihapus dari sistem toko.")

    def _open_manage_periods_modal(self):
        modal = ctk.CTkToplevel(self)
        modal.title("Kelola Periode Laporan Toko")
        modal.geometry("740x500")
        modal.minsize(680, 400)
        modal.transient(self)
        modal.grab_set()
        modal.configure(fg_color="#0F172A")
        
        try:
            x = self.winfo_x() + (self.winfo_width() // 2) - 370
            y = self.winfo_y() + (self.winfo_height() // 2) - 250
            modal.geometry(f"+{x}+{y}")
        except Exception:
            pass

        hdr = ctk.CTkFrame(modal, fg_color="#1E293B", corner_radius=0, height=64)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        
        lbl_modal_title = ctk.CTkLabel(
            hdr, 
            text="Manajemen Data Periode Laporan", 
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color="#F8FAFC"
        )
        lbl_modal_title.pack(anchor="w", padx=20, pady=(10, 2))
        
        lbl_modal_sub = ctk.CTkLabel(
            hdr, 
            text="Hapus data periode yang keliru, salah unggah, atau tidak lagi dibutuhkan dari database toko.", 
            font=ctk.CTkFont(size=11),
            text_color="#94A3B8"
        )
        lbl_modal_sub.pack(anchor="w", padx=20, pady=(0, 10))
        
        content_frame = ctk.CTkScrollableFrame(modal, fg_color="transparent")
        content_frame.pack(fill="both", expand=True, padx=20, pady=16)
        
        def refresh_modal_content():
            for widget in content_frame.winfo_children():
                widget.destroy()
                
            periods = get_all_periods()
            if not periods:
                empty_lbl = ctk.CTkLabel(
                    content_frame,
                    text="Belum ada periode laporan yang tersimpan di sistem toko.",
                    font=ctk.CTkFont(size=13, weight="bold"),
                    text_color="#64748B"
                )
                empty_lbl.pack(pady=50)
                return
                
            head_row = ctk.CTkFrame(content_frame, fg_color="#1E293B", height=32, corner_radius=6)
            head_row.pack(fill="x", pady=(0, 6))
            
            ctk.CTkLabel(head_row, text="Periode Laporan", width=160, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=12)
            ctk.CTkLabel(head_row, text="Tahun/Bulan", width=100, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=8)
            ctk.CTkLabel(head_row, text="Total SKU", width=90, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=8)
            ctk.CTkLabel(head_row, text="Total Omset", width=130, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="left", padx=8)
            ctk.CTkLabel(head_row, text="Aksi", width=90, anchor="center", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8").pack(side="right", padx=12)
            
            for p in periods:
                p_id = p['id']
                p_label = p['period_label']
                p_year = p.get('year', '-')
                p_month = p.get('month_no', '-')
                p_items = p.get('total_items', 0)
                p_sales = p.get('total_sales', 0.0)
                
                row_card = ctk.CTkFrame(content_frame, fg_color="#1E293B", corner_radius=6, border_width=1, border_color="#334155")
                row_card.pack(fill="x", pady=3)
                
                ctk.CTkLabel(row_card, text=p_label, width=160, anchor="w", font=ctk.CTkFont(size=12, weight="bold"), text_color="#38BDF8").pack(side="left", padx=12, pady=10)
                ctk.CTkLabel(row_card, text=f"{p_year} / Bln {p_month}", width=100, anchor="w", font=ctk.CTkFont(size=11), text_color="#E2E8F0").pack(side="left", padx=8)
                ctk.CTkLabel(row_card, text=f"{p_items:,} SKU".replace(",", "."), width=90, anchor="e", font=ctk.CTkFont(size=11), text_color="#E2E8F0").pack(side="left", padx=8)
                ctk.CTkLabel(row_card, text=f"Rp {p_sales:,.0f}".replace(",", "."), width=130, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color="#34D399").pack(side="left", padx=8)
                
                def make_delete_cmd(target_id=p_id, target_label=p_label):
                    def do_delete():
                        confirm = messagebox.askyesno(
                            "Konfirmasi Hapus", 
                            f"Hapus data periode '{target_label}' secara permanen dari sistem toko?",
                            parent=modal
                        )
                        if confirm:
                            delete_period(target_id)
                            refresh_modal_content()
                            self._refresh_period_list()
                            messagebox.showinfo("Berhasil", f"Periode '{target_label}' telah dihapus.", parent=modal)
                    return do_delete
                        
                btn_del = ctk.CTkButton(
                    row_card, 
                    text="Hapus", 
                    width=75, 
                    height=28, 
                    fg_color="#DC2626", 
                    hover_color="#B91C1C",
                    font=ctk.CTkFont(size=11, weight="bold"),
                    command=make_delete_cmd(p_id, p_label)
                )
                btn_del.pack(side="right", padx=12, pady=8)

        refresh_modal_content()
        
        footer = ctk.CTkFrame(modal, fg_color="transparent")
        footer.pack(fill="x", side="bottom", padx=20, pady=(0, 16))
        
        btn_close = ctk.CTkButton(
            footer, 
            text="Tutup", 
            width=100, 
            height=32, 
            fg_color="#334155", 
            hover_color="#475569",
            command=modal.destroy
        )
        btn_close.pack(side="right")

    def _open_multi_period_recap_modal(self):
        all_periods = get_all_periods()
        if not all_periods:
            messagebox.showwarning("Peringatan", "Belum ada periode laporan yang tersimpan di sistem toko.")
            return

        modal = ctk.CTkToplevel(self)
        modal.title("Rekapitulasi & Konsolidasi Pareto Multi-Bulan")
        modal.geometry("1200x760")
        modal.minsize(1050, 650)
        modal.transient(self)
        modal.grab_set()
        modal.configure(fg_color="#0F172A")
        
        try:
            x = self.winfo_x() + (self.winfo_width() // 2) - 600
            y = self.winfo_y() + (self.winfo_height() // 2) - 380
            modal.geometry(f"+{x}+{y}")
        except Exception:
            pass

        # State tracker
        state = {
            'start_period_id': all_periods[0]['id'],
            'end_period_id': all_periods[-1]['id'],
            'class_filter': 'ALL',
            'prefix_filter': 'ALL',
            'stability_filter': 'ALL',
            'search_query': '',
            'recap_data': None,
            'filtered_df': pd.DataFrame()
        }

        # 1. HEADER
        hdr = ctk.CTkFrame(modal, fg_color="#1E293B", corner_radius=0, height=64)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        
        title_box = ctk.CTkFrame(hdr, fg_color="transparent")
        title_box.pack(side="left", padx=20, pady=8)
        
        title_row = ctk.CTkFrame(title_box, fg_color="transparent")
        title_row.pack(anchor="w")
        
        badge_recap = ctk.CTkLabel(
            title_row,
            text="REKAP KONSOLIDASI",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#7C3AED",
            text_color="#EDE9FE",
            corner_radius=4,
            padx=7,
            pady=2
        )
        badge_recap.pack(side="left", padx=(0, 8))
        
        lbl_modal_title = ctk.CTkLabel(
            title_row, 
            text="REKAPITULASI & EVALUASI PARETO MULTI-BULAN", 
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color="#F8FAFC"
        )
        lbl_modal_title.pack(side="left")
        
        lbl_modal_sub = ctk.CTkLabel(
            title_box, 
            text="Agregasi omset kumulatif, rata-rata bulanan, rekalkulasi Pareto 80/15/5, dan pelacakan stabilitas produk.", 
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94A3B8"
        )
        lbl_modal_sub.pack(anchor="w", pady=(2, 0))
        
        hdr_right = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_right.pack(side="right", padx=16, pady=12)
        
        btn_modal_export = ctk.CTkButton(
            hdr_right,
            text="📥 Ekspor Hasil Rekap (.xlsx)",
            command=lambda: do_export_recap(),
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=34,
            corner_radius=6,
            fg_color="#10B981",
            hover_color="#059669"
        )
        btn_modal_export.pack(side="right", padx=(8, 0))
        
        btn_modal_close = ctk.CTkButton(
            hdr_right,
            text="Tutup",
            command=modal.destroy,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=34,
            width=80,
            corner_radius=6,
            fg_color="#334155",
            hover_color="#475569"
        )
        btn_modal_close.pack(side="right")

        # 2. RANGE CONTROLS & PRESETS
        ctrl_bar = ctk.CTkFrame(modal, fg_color="#111827", corner_radius=8, height=44, border_width=1, border_color="#1F2937")
        ctrl_bar.pack(fill="x", padx=16, pady=(10, 4))
        ctrl_bar.pack_propagate(False)
        
        lbl_from = ctk.CTkLabel(ctrl_bar, text="Dari Periode:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_from.pack(side="left", padx=(14, 4), pady=6)
        
        period_labels = [p['period_label'] for p in all_periods]
        id_by_label = {p['period_label']: p['id'] for p in all_periods}
        
        combo_start = ctk.CTkComboBox(
            ctrl_bar,
            width=150,
            height=28,
            values=period_labels,
            state="readonly",
            corner_radius=6,
            fg_color="#1F2937",
            border_color="#374151"
        )
        combo_start.pack(side="left", padx=(0, 6), pady=6)
        combo_start.set(period_labels[0])
        
        lbl_to = ctk.CTkLabel(ctrl_bar, text="s/d Sampai:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_to.pack(side="left", padx=(6, 4), pady=6)
        
        combo_end = ctk.CTkComboBox(
            ctrl_bar,
            width=150,
            height=28,
            values=period_labels,
            state="readonly",
            corner_radius=6,
            fg_color="#1F2937",
            border_color="#374151"
        )
        combo_end.pack(side="left", padx=(0, 12), pady=6)
        combo_end.set(period_labels[-1])
        
        # Preset buttons
        lbl_preset = ctk.CTkLabel(ctrl_bar, text="Pilihan Cepat:", font=ctk.CTkFont(size=11), text_color="#94A3B8")
        lbl_preset.pack(side="left", padx=(4, 4), pady=6)
        
        btn_preset_3m = ctk.CTkButton(
            ctrl_bar,
            text="3 Bulan (Triwulan)",
            height=26,
            width=115,
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#4C1D95",
            hover_color="#5B21B6",
            corner_radius=4,
            command=lambda: apply_preset(3)
        )
        btn_preset_3m.pack(side="left", padx=2, pady=6)
        
        btn_preset_2m = ctk.CTkButton(
            ctrl_bar,
            text="2 Bulan Terakhir",
            height=26,
            width=105,
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#1F2937",
            hover_color="#374151",
            corner_radius=4,
            command=lambda: apply_preset(2)
        )
        btn_preset_2m.pack(side="left", padx=2, pady=6)
        
        btn_preset_all = ctk.CTkButton(
            ctrl_bar,
            text="Semua Periode",
            height=26,
            width=95,
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#1F2937",
            hover_color="#374151",
            corner_radius=4,
            command=lambda: apply_preset(len(all_periods))
        )
        btn_preset_all.pack(side="left", padx=2, pady=6)
        
        lbl_range_badge = ctk.CTkLabel(
            ctrl_bar,
            text="🗓️ Rentang: -",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#C4B5FD",
            fg_color="#2E1065",
            corner_radius=6,
            padx=10,
            pady=3
        )
        lbl_range_badge.pack(side="right", padx=12, pady=6)

        # 3. 4 CONSOLIDATED KPI CARDS
        kpi_row = ctk.CTkFrame(modal, fg_color="transparent")
        kpi_row.pack(fill="x", padx=16, pady=(4, 4))
        
        card_total = self._create_kpi_card(kpi_row, "Total Omset Konsolidasi", "Rp 0", "Rata-rata: Rp 0 / bln", "#38BDF8", "#0284C7")
        card_qty = self._create_kpi_card(kpi_row, "Total Unit Terjual", "0 Pcs", "Rata-rata: 0 Pcs / bln", "#34D399", "#059669")
        card_sku = self._create_kpi_card(kpi_row, "Total Portofolio SKU", "0 SKU", "Aktif bertransaksi", "#A78BFA", "#7C3AED")
        card_stability = self._create_kpi_card(kpi_row, "Stabilitas Portofolio", "0 Konsisten A", "0 Produk Naik Kelas", "#F87171", "#DC2626")

        # 4. PARETO 80/15/5 SUMMARY BAR
        pareto_bar_frame = ctk.CTkFrame(modal, fg_color="#1E293B", corner_radius=6, height=30, border_width=1, border_color="#334155")
        pareto_bar_frame.pack(fill="x", padx=16, pady=(2, 4))
        pareto_bar_frame.pack_propagate(False)
        
        lbl_pareto_dist = ctk.CTkLabel(
            pareto_bar_frame,
            text="Distribusi Pareto 80/15/5: Menghitung...",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="#E2E8F0"
        )
        lbl_pareto_dist.pack(side="left", padx=14, pady=4)

        # 5. FILTER BAR FOR MODAL TABLE
        filter_box = ctk.CTkFrame(modal, fg_color="#0F172A", corner_radius=6, height=38, border_width=1, border_color="#334155")
        filter_box.pack(fill="x", padx=16, pady=(2, 4))
        filter_box.pack_propagate(False)
        
        lbl_m_search = ctk.CTkLabel(filter_box, text="Cari:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_m_search.pack(side="left", padx=(10, 4), pady=4)
        
        entry_m_search = ctk.CTkEntry(
            filter_box,
            width=170,
            height=28,
            placeholder_text="Nama atau PLU...",
            corner_radius=4,
            fg_color="#1E293B",
            border_color="#334155"
        )
        entry_m_search.pack(side="left", padx=(0, 8), pady=4)
        
        lbl_m_pfx = ctk.CTkLabel(filter_box, text="Kategori PLU:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_m_pfx.pack(side="left", padx=(2, 4), pady=4)
        
        combo_m_prefix = ctk.CTkComboBox(
            filter_box,
            width=210,
            height=28,
            values=["Semua Kategori (Semua PLU)"],
            state="readonly",
            corner_radius=4,
            fg_color="#1E293B",
            border_color="#334155"
        )
        combo_m_prefix.pack(side="left", padx=(0, 8), pady=4)
        combo_m_prefix.set("Semua Kategori (Semua PLU)")
        
        lbl_m_cls = ctk.CTkLabel(filter_box, text="Kelas Rekap:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_m_cls.pack(side="left", padx=(2, 4), pady=4)
        
        seg_m_class = ctk.CTkSegmentedButton(
            filter_box,
            values=["Semua", "Kelas A", "Kelas B", "Kelas C"],
            corner_radius=4,
            height=26,
            selected_color="#7C3AED"
        )
        seg_m_class.pack(side="left", padx=(0, 8), pady=4)
        seg_m_class.set("Semua")
        
        lbl_m_stab = ctk.CTkLabel(filter_box, text="Pergerakan:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1")
        lbl_m_stab.pack(side="left", padx=(2, 4), pady=4)
        
        combo_m_stab = ctk.CTkComboBox(
            filter_box,
            width=165,
            height=28,
            values=["Semua Pergerakan", "Naik Kelas (Peningkatan)", "Turun Kelas (Penurunan)", "Konsisten Kelas A"],
            state="readonly",
            corner_radius=4,
            fg_color="#1E293B",
            border_color="#334155"
        )
        combo_m_stab.pack(side="left", padx=(0, 8), pady=4)
        combo_m_stab.set("Semua Pergerakan")
        
        lbl_m_count = ctk.CTkLabel(filter_box, text="Menampilkan ... barang", font=ctk.CTkFont(size=11), text_color="#94A3B8")
        lbl_m_count.pack(side="right", padx=12, pady=4)

        # 6. TREEVIEW TABLE
        tbl_container = ctk.CTkFrame(modal, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        tbl_container.pack(fill="both", expand=True, padx=16, pady=(2, 12))
        
        cols = ("rank", "plu", "name", "recap_cls", "total_sales", "avg_sales", "total_qty", "avg_qty", "price", "active_months", "history", "status")
        tree_recap = ttk.Treeview(tbl_container, columns=cols, show="headings", selectmode="browse")
        
        tree_recap.heading("rank", text="#")
        tree_recap.heading("plu", text="Kode PLU")
        tree_recap.heading("name", text="Nama Barang")
        tree_recap.heading("recap_cls", text="Kelas Rekap")
        tree_recap.heading("total_sales", text="Total Omset (Rp)")
        tree_recap.heading("avg_sales", text="Rata-rata / Bln (Rp)")
        tree_recap.heading("total_qty", text="Total Qty")
        tree_recap.heading("avg_qty", text="Rata-rata Qty")
        tree_recap.heading("price", text="Harga Terakhir")
        tree_recap.heading("active_months", text="Bln Aktif")
        tree_recap.heading("history", text="Riwayat Kelas")
        tree_recap.heading("status", text="Status Pergerakan")
        
        tree_recap.column("rank", width=45, anchor="center")
        tree_recap.column("plu", width=80, anchor="center")
        tree_recap.column("name", width=240, anchor="w")
        tree_recap.column("recap_cls", width=85, anchor="center")
        tree_recap.column("total_sales", width=115, anchor="e")
        tree_recap.column("avg_sales", width=115, anchor="e")
        tree_recap.column("total_qty", width=80, anchor="e")
        tree_recap.column("avg_qty", width=85, anchor="e")
        tree_recap.column("price", width=90, anchor="e")
        tree_recap.column("active_months", width=65, anchor="center")
        tree_recap.column("history", width=110, anchor="center")
        tree_recap.column("status", width=145, anchor="center")
        
        scroll_y = ttk.Scrollbar(tbl_container, orient="vertical", command=tree_recap.yview)
        scroll_x = ttk.Scrollbar(tbl_container, orient="horizontal", command=tree_recap.xview)
        tree_recap.configure(yscrollcommand=scroll_y.set, xscrollcommand=scroll_x.set)
        
        scroll_y.pack(side="right", fill="y")
        scroll_x.pack(side="bottom", fill="x")
        tree_recap.pack(fill="both", expand=True)

        # Style tags
        tree_recap.tag_configure("cls_A", foreground="#FCA5A5")
        tree_recap.tag_configure("cls_B", foreground="#FCD34D")
        tree_recap.tag_configure("cls_C", foreground="#94A3B8")

        # Functions inside modal
        def compute_and_render_recap():
            s_label = combo_start.get()
            e_label = combo_end.get()
            s_id = id_by_label.get(s_label)
            e_id = id_by_label.get(e_label)
            
            selected_periods = get_periods_in_range(s_id, e_id)
            if not selected_periods:
                return
                
            p_ids = [p['id'] for p in selected_periods]
            recap_result = calculate_multi_period_recap(p_ids)
            state['recap_data'] = recap_result
            
            summary = recap_result['summary']
            periods_list = recap_result['periods']
            num_p = summary['num_periods']
            first_lbl = periods_list[0]['period_label'] if periods_list else "-"
            last_lbl = periods_list[-1]['period_label'] if periods_list else "-"
            
            lbl_range_badge.configure(text=f"🗓️ Rentang: {num_p} Bulan ({first_lbl} s/d {last_lbl})")
            
            # Update KPI cards
            card_total.lbl_val.configure(text=f"Rp {summary['total_omset']:,.0f}".replace(",", "."))
            card_total.lbl_sub.configure(text=f"Rata-rata: Rp {summary['avg_monthly_omset']:,.0f} / bln".replace(",", "."))
            
            card_qty.lbl_val.configure(text=f"{summary['total_qty']:,.0f} Pcs".replace(",", "."))
            card_qty.lbl_sub.configure(text=f"Rata-rata: {summary['avg_monthly_qty']:,.0f} Pcs / bln".replace(",", "."))
            
            card_sku.lbl_val.configure(text=f"{summary['total_sku']:,} SKU".replace(",", "."))
            card_sku.lbl_sub.configure(text="Aktif bertransaksi di rentang ini")
            
            card_stability.lbl_val.configure(text=f"{summary['count_stable_a']:,} SKU Konsisten A".replace(",", "."))
            card_stability.lbl_sub.configure(text=f"{summary['count_upgraded']:,} SKU Naik Kelas".replace(",", "."))
            
            # Update Pareto distribution bar
            lbl_pareto_dist.configure(
                text=f"Proporsi Omset 80/15/5:  "
                     f"🔴 Kelas A: Rp {summary['class_a_sales']:,.0f} ({summary['class_a_pct']:.1f}% • {summary['class_a_sku']} SKU)   |   "
                     f"🟡 Kelas B: Rp {summary['class_b_sales']:,.0f} ({summary['class_b_pct']:.1f}% • {summary['class_b_sku']} SKU)   |   "
                     f"⚪ Kelas C: Rp {summary['class_c_sales']:,.0f} ({summary['class_c_pct']:.1f}% • {summary['class_c_sku']} SKU)".replace(",", ".")
            )
            
            # Update prefix dropdown values in modal
            df_items = recap_result['items_df']
            if not df_items.empty and 'plu_prefix' in df_items.columns:
                pfx_counts = df_items.groupby('plu_prefix').size().sort_values(ascending=False)
                pfx_vals = ["Semua Kategori (Semua PLU)"]
                for pfx, cnt in pfx_counts.items():
                    matching_rows = df_items[df_items['plu_prefix'] == pfx]
                    pfx_label = matching_rows['prefix_label'].iloc[0] if not matching_rows.empty else f"PLU {pfx}"
                    pfx_vals.append(f"{pfx_label} ({cnt} SKU)")
                combo_m_prefix.configure(values=pfx_vals)
                if state['prefix_filter'] == 'ALL':
                    combo_m_prefix.set("Semua Kategori (Semua PLU)")
            
            apply_modal_filters()

        def apply_modal_filters():
            recap_res = state.get('recap_data')
            if not recap_res:
                return
            df = recap_res['items_df'].copy()
            if df.empty:
                render_tree_rows(df)
                return
                
            # Class filter
            if state['class_filter'] != 'ALL':
                df = df[df['pareto_class'] == state['class_filter']]
                
            # Prefix filter
            if state['prefix_filter'] != 'ALL':
                pfx = state['prefix_filter'].lower()
                df = df[df['plu'].astype(str).str.strip().str.lower().str.startswith(pfx)]
                
            # Stability filter
            if state['stability_filter'] == 'UP':
                df = df[df['status_code'] == 'UP']
            elif state['stability_filter'] == 'DOWN':
                df = df[df['status_code'] == 'DOWN']
            elif state['stability_filter'] == 'STABLE_A':
                df = df[df['status_code'] == 'STABLE_A']
                
            # Search filter
            q = state['search_query'].strip().lower()
            if q:
                df = df[
                    df['name'].str.lower().str.contains(q, na=False) |
                    df['plu'].astype(str).str.lower().str.contains(q, na=False)
                ]
                
            state['filtered_df'] = df
            total_items = len(recap_res['items_df'])
            filtered_count = len(df)
            lbl_m_count.configure(text=f"Menampilkan {filtered_count:,} dari {total_items:,} barang".replace(",", "."))
            render_tree_rows(df)

        def render_tree_rows(df):
            tree_recap.delete(*tree_recap.get_children())
            if df.empty:
                return
            for _, r in df.iterrows():
                cls = r['pareto_class']
                tag = f"cls_{cls}"
                tree_recap.insert("", "end", values=(
                    int(r['rank_no']),
                    str(r['plu']),
                    str(r['name']),
                    f"Kelas {cls}",
                    f"Rp {r['total_sales']:,.0f}".replace(",", "."),
                    f"Rp {r['avg_monthly_sales']:,.0f}".replace(",", "."),
                    f"{r['total_qty']:,.0f}".replace(",", "."),
                    f"{r['avg_monthly_qty']:,.1f}".replace(",", "."),
                    f"Rp {r['latest_unit_price']:,.0f}".replace(",", "."),
                    f"{r['active_months']} Bln",
                    r['history_display'],
                    r['status_label']
                ), tags=(tag,))

        def apply_preset(months):
            if not all_periods:
                return
            combo_end.set(all_periods[-1]['period_label'])
            if months >= len(all_periods):
                combo_start.set(all_periods[0]['period_label'])
            else:
                target_start_idx = max(0, len(all_periods) - months)
                combo_start.set(all_periods[target_start_idx]['period_label'])
            compute_and_render_recap()

        def on_start_changed(val):
            compute_and_render_recap()

        def on_end_changed(val):
            compute_and_render_recap()

        def on_m_search_keyrelease(event=None):
            state['search_query'] = entry_m_search.get().strip()
            apply_modal_filters()

        def on_m_prefix_changed(val):
            val_clean = (val or "").strip()
            if not val_clean or val_clean.startswith("Semua"):
                state['prefix_filter'] = 'ALL'
            elif val_clean.startswith("Awalan "):
                pfx = val_clean.replace("Awalan ", "").split(":")[0].strip()
                state['prefix_filter'] = pfx
            else:
                digits = "".join([c for c in val_clean if c.isdigit()])
                state['prefix_filter'] = digits[:2] if len(digits) >= 2 else digits
            apply_modal_filters()

        def on_m_class_changed(val):
            mapping = {"Semua": "ALL", "Kelas A": "A", "Kelas B": "B", "Kelas C": "C"}
            state['class_filter'] = mapping.get(val, "ALL")
            apply_modal_filters()

        def on_m_stab_changed(val):
            mapping = {
                "Semua Pergerakan": "ALL",
                "Naik Kelas (Peningkatan)": "UP",
                "Turun Kelas (Penurunan)": "DOWN",
                "Konsisten Kelas A": "STABLE_A"
            }
            state['stability_filter'] = mapping.get(val, "ALL")
            apply_modal_filters()

        def do_export_recap():
            recap_data = state.get('recap_data')
            if not recap_data or recap_data['items_df'].empty:
                messagebox.showwarning("Peringatan", "Tidak ada data rekapitulasi untuk diekspor.", parent=modal)
                return
                
            periods_list = recap_data['periods']
            slug = f"{len(periods_list)}_Bulan" if periods_list else "Konsolidasi"
            default_name = f"Rekap_Pareto_{slug}.xlsx"
            
            filepath = filedialog.asksaveasfilename(
                parent=modal,
                defaultextension=".xlsx",
                filetypes=[("Excel Files", "*.xlsx")],
                initialfile=default_name,
                title="Simpan Laporan Rekap Pareto Multi-Bulan"
            )
            if not filepath:
                return
                
            try:
                export_multi_period_recap_excel(recap_data, filepath)
                messagebox.showinfo(
                    "Ekspor Berhasil",
                    f"Laporan rekap konsolidasi multi-bulan berhasil diekspor ke:\n\n{filepath}",
                    parent=modal
                )
            except Exception as e:
                messagebox.showerror("Gagal Ekspor", f"Terjadi kesalahan saat menyimpan file Excel:\n{str(e)}", parent=modal)

        combo_start.configure(command=on_start_changed)
        combo_end.configure(command=on_end_changed)
        entry_m_search.bind("<KeyRelease>", on_m_search_keyrelease)
        combo_m_prefix.configure(command=on_m_prefix_changed)
        seg_m_class.configure(command=on_m_class_changed)
        combo_m_stab.configure(command=on_m_stab_changed)

        # Initial calculation and rendering
        compute_and_render_recap()

    def _load_period(self, period_id, period_label):
        self.current_period_id = period_id
        self.current_period_label = period_label
        
        df = get_period_items(period_id)
        self.current_df = df
        
        periods = get_all_periods()
        for p in periods:
            if p['id'] == period_id and p.get('year'):
                self.selected_year = int(p['year'])
                self.combo_year.set(str(self.selected_year))
                break
        
        total_items = len(df)
        total_sales = float(df['sales_amount'].sum() if not df.empty else 0)
        total_qty = float(df['qty_sold'].sum() if not df.empty else 0)
        
        # Calculate Pareto breakdown
        df_a = df[df['pareto_class'] == 'A']
        df_b = df[df['pareto_class'] == 'B']
        df_c = df[df['pareto_class'] == 'C']
        
        sales_a = float(df_a['sales_amount'].sum())
        sales_b = float(df_b['sales_amount'].sum())
        sales_c = float(df_c['sales_amount'].sum())
        
        pct_a = (sales_a / total_sales * 100.0) if total_sales > 0 else 0
        pct_b = (sales_b / total_sales * 100.0) if total_sales > 0 else 0
        pct_c = (sales_c / total_sales * 100.0) if total_sales > 0 else 0
        
        sku_pct_a = (len(df_a) / total_items * 100.0) if total_items > 0 else 0
        sku_pct_b = (len(df_b) / total_items * 100.0) if total_items > 0 else 0
        sku_pct_c = (len(df_c) / total_items * 100.0) if total_items > 0 else 0
        
        self.lbl_store.configure(text=f"Toko: TITAN EKSEKUTIF MART | Periode Aktif: {period_label} | {total_items:,} SKU Terdaftar".replace(",", "."))
        
        # Update 5 KPI Cards
        self.card_total.lbl_val.configure(text=f"Rp {total_sales:,.0f}".replace(",", "."))
        self.card_total.lbl_sub.configure(text=f"{total_qty:,.0f} Unit terjual".replace(",", "."))
        
        self.card_class_a.lbl_val.configure(text=f"Rp {sales_a:,.0f} ({pct_a:.1f}%)".replace(",", "."))
        self.card_class_a.lbl_sub.configure(text=f"{len(df_a):,} Barang ({sku_pct_a:.1f}% SKU)".replace(",", "."))
        
        self.card_class_b.lbl_val.configure(text=f"Rp {sales_b:,.0f} ({pct_b:.1f}%)".replace(",", "."))
        self.card_class_b.lbl_sub.configure(text=f"{len(df_b):,} Barang ({sku_pct_b:.1f}% SKU)".replace(",", "."))
        
        self.card_class_c.lbl_val.configure(text=f"Rp {sales_c:,.0f} ({pct_c:.1f}%)".replace(",", "."))
        self.card_class_c.lbl_sub.configure(text=f"{len(df_c):,} Barang ({sku_pct_c:.1f}% SKU)".replace(",", "."))
        
        self.card_portfolio.lbl_val.configure(text=f"{total_items:,} SKU".replace(",", "."))
        self.card_portfolio.lbl_sub.configure(text=f"100% Portofolio Toko")
        
        self._refresh_prefix_combobox()
        self._apply_filters_and_update()

    def _refresh_prefix_combobox(self):
        if not self.current_period_id:
            self.combo_prefix_filter.configure(values=["Semua Kategori (Semua PLU)"])
            self.combo_prefix_filter.set("Semua Kategori (Semua PLU)")
            self.trend_prefix_filter = 'ALL'
            return
            
        prefixes = get_distinct_plu_prefixes(self.current_period_id)
        values = ["Semua Kategori (Semua PLU)"]
        for p in prefixes:
            values.append(p['label'])
            
        self.combo_prefix_filter.configure(values=values)
        
        matched_str = None
        if self.trend_prefix_filter != 'ALL':
            for v in values:
                if v.startswith(f"Awalan {self.trend_prefix_filter}:"):
                    matched_str = v
                    break
        if matched_str:
            self.combo_prefix_filter.set(matched_str)
        else:
            self.combo_prefix_filter.set("Semua Kategori (Semua PLU)")
            self.trend_prefix_filter = 'ALL'

    def _apply_filters_and_update(self):
        """Filters both the Combobox dropdown and the Treeview Ranking Table."""
        if self.current_df.empty:
            self.item_combo.configure(values=["Belum ada data"])
            self.lbl_trend_count.configure(text="(0 barang)")
            self.lbl_table_count.configure(text="0 barang")
            self._render_table_rows(pd.DataFrame())
            return
            
        df = self.current_df.copy()
        
        # 1. Filter by Pareto Class
        if self.trend_class_filter != 'ALL':
            df = df[df['pareto_class'] == self.trend_class_filter]
            
        # 2. Filter by PLU Prefix (Category)
        if self.trend_prefix_filter != 'ALL':
            pfx = self.trend_prefix_filter.strip().lower()
            df = df[df['plu'].astype(str).str.strip().str.lower().str.startswith(pfx)]
            
        # 3. Filter by Search Query (PLU or Name)
        q = self.trend_search_query.strip().lower()
        if q:
            df = df[
                df['name'].str.lower().str.contains(q, na=False) |
                df['plu'].astype(str).str.lower().str.contains(q, na=False)
            ]
            
        self.display_df = df
        
        # Update dropdown items
        self.filtered_items_map = {}
        combo_values = []
        for _, r in df.iterrows():
            plu = str(r['plu']).strip()
            name = str(r['name']).strip()
            cls = str(r['pareto_class']).strip()
            display_str = f"[{plu}] {name}  (Kelas {cls})"
            self.filtered_items_map[display_str] = r
            combo_values.append(display_str)
            
        total_filtered = len(df)
        total_store = len(self.current_df)
        cls_label = f"Kelas {self.trend_class_filter}" if self.trend_class_filter != 'ALL' else "Semua Kelas"
        pfx_label = f" | Awalan {self.trend_prefix_filter}" if self.trend_prefix_filter != 'ALL' else ""
        
        self.lbl_trend_count.configure(text=f"({total_filtered:,} barang)".replace(",", "."))
        self.lbl_table_count.configure(
            text=f"Menampilkan {total_filtered:,} dari {total_store:,} barang ({cls_label}{pfx_label})".replace(",", ".")
        )
        
        # Update Table Rows
        self._render_table_rows(df)
        
        # Update Combo Selection
        if combo_values:
            self.item_combo.configure(values=combo_values)
            # Preserve selected item by matching PLU or Name
            matched_display = None
            if self.selected_item_plu or self.selected_item_name:
                for d_str, r in self.filtered_items_map.items():
                    if self.selected_item_plu and str(r.get('plu', '')).strip().lower() == self.selected_item_plu.lower():
                        matched_display = d_str
                        break
                    if self.selected_item_name and str(r.get('name', '')).strip().lower() == self.selected_item_name.lower():
                        matched_display = d_str
                        break
            
            target_to_select = matched_display if matched_display else combo_values[0]
            self.item_combo.set(target_to_select)
            self._on_item_combo_selected(target_to_select)
        else:
            self.item_combo.configure(values=["Tidak ada barang cocok"])
            self.item_combo.set("Tidak ada barang cocok")
            self.selected_item_name = ""
            self.selected_item_plu = ""
            self.lbl_badge_class.configure(text="KELAS -", fg_color="#334155")
            self.lbl_item_stats.configure(text="Qty Terjual: - | Omset: - | Kontribusi Kumulatif: -")
            self._refresh_trend_chart_and_recommendation()

    def _render_table_rows(self, df):
        for item in self.tree.get_children():
            self.tree.delete(item)
            
        if df.empty:
            return
            
        for _, r in df.iterrows():
            cls = str(r.get('pareto_class', 'C')).strip()
            tag = "class_a" if cls == 'A' else ("class_b" if cls == 'B' else "class_c")
            
            rank = int(r.get('rank_no', 0))
            sold = float(r.get('qty_sold', 0))
            price = float(r.get('unit_price', 0))
            sales = float(r.get('sales_amount', 0))
            cum_pct = float(r.get('cum_pct', 0))
            
            self.tree.insert("", "end", values=(
                f"#{rank}",
                str(r.get('plu', '')),
                str(r.get('name', '')),
                f"Kelas {cls}",
                f"{sold:,.0f}".replace(",", "."),
                f"{price:,.0f}".replace(",", "."),
                f"{sales:,.0f}".replace(",", "."),
                f"{cum_pct:.2f}%"
            ), tags=(tag,))

    def _on_tree_row_selected(self, event=None):
        selected_rows = self.tree.selection()
        if not selected_rows:
            return
            
        item_vals = self.tree.item(selected_rows[0], "values")
        if not item_vals or len(item_vals) < 3:
            return
            
        plu = str(item_vals[1]).strip()
        name = str(item_vals[2]).strip()
        cls = str(item_vals[3]).replace("Kelas", "").strip()
        
        target_display = f"[{plu}] {name}  (Kelas {cls})"
        if target_display in self.filtered_items_map:
            self.item_combo.set(target_display)
            self._on_item_combo_selected(target_display)
        else:
            # If item was clicked directly
            matching_rows = self.current_df[
                (self.current_df['plu'].astype(str).str.strip() == plu) | 
                (self.current_df['name'].astype(str).str.strip() == name)
            ]
            if not matching_rows.empty:
                r = matching_rows.iloc[0]
                self.filtered_items_map[target_display] = r
                self.item_combo.set(target_display)
                self._on_item_combo_selected(target_display)

    def _on_search_keyrelease(self, event=None):
        self.trend_search_query = self.entry_search_item.get().strip()
        self._apply_filters_and_update()

    def _on_search_enter(self, event=None):
        self.trend_search_query = self.entry_search_item.get().strip()
        self._apply_filters_and_update()
        vals = self.item_combo.cget("values")
        if vals and vals[0] in self.filtered_items_map:
            self.item_combo.set(vals[0])
            self._on_item_combo_selected(vals[0])

    def _on_class_filter_changed(self, value):
        mapping = {
            "Semua": "ALL",
            "Kelas A": "A",
            "Kelas B": "B",
            "Kelas C": "C"
        }
        self.trend_class_filter = mapping.get(value, "ALL")
        self._apply_filters_and_update()

    def _on_prefix_filter_changed(self, chosen_value):
        val = (chosen_value or "").strip()
        if not val or val.startswith("Semua"):
            self.trend_prefix_filter = 'ALL'
        elif val.startswith("Awalan "):
            # Format: "Awalan 74: Titan Fresh & In-House (135 SKU)"
            pfx = val.replace("Awalan ", "").split(":")[0].strip()
            self.trend_prefix_filter = pfx
        else:
            digits = "".join([c for c in val if c.isdigit()])
            if digits:
                self.trend_prefix_filter = digits[:2] if len(digits) >= 2 else digits
            else:
                self.trend_prefix_filter = 'ALL'
        self._apply_filters_and_update()

    def _on_prefix_filter_enter(self, event=None):
        typed = self.combo_prefix_filter.get().strip()
        self._on_prefix_filter_changed(typed)

    def _on_item_combo_selected(self, chosen_display_str):
        if not chosen_display_str or chosen_display_str not in self.filtered_items_map:
            return
            
        r = self.filtered_items_map[chosen_display_str]
        self.selected_item_name = str(r['name']).strip()
        self.selected_item_plu = str(r['plu']).strip()
        
        p_cls = str(r.get('pareto_class', 'C')).strip()
        sold = float(pd.to_numeric(r.get('qty_sold', 0), errors='coerce') or 0)
        price = float(pd.to_numeric(r.get('unit_price', 0), errors='coerce') or 0)
        sales = float(pd.to_numeric(r.get('sales_amount', 0), errors='coerce') or 0)
        pct = float(pd.to_numeric(r.get('cum_pct', 0), errors='coerce') or 0)
        rank = int(pd.to_numeric(r.get('rank_no', 0), errors='coerce') or 0)
        
        colors = {'A': '#DC2626', 'B': '#D97706', 'C': '#475569'}
        badge_color = colors.get(p_cls, '#334155')
        self.lbl_badge_class.configure(text=f"KELAS {p_cls} (Rank #{rank})", fg_color=badge_color)
        
        self.lbl_item_stats.configure(
            text=f"Terjual: {sold:,.0f} Pcs   |   Harga: Rp {price:,.0f}   |   Omset: Rp {sales:,.0f}   |   Kontribusi: {pct:.2f}%".replace(",", ".")
        )
        
        self._refresh_trend_chart_and_recommendation()

    def _on_period_selected(self, chosen_label):
        periods = get_all_periods()
        for p in periods:
            if p['period_label'] == chosen_label:
                self._load_period(p['id'], p['period_label'])
                break

    def _on_year_changed(self, chosen_year):
        try:
            self.selected_year = int(chosen_year)
            if self.selected_item_name:
                self._refresh_trend_chart_and_recommendation()
        except ValueError:
            pass

    def _on_metric_changed(self, chosen_metric):
        mapping = {
            "Dual (Qty & Omset)": "DUAL",
            "Kuantitas (Pcs)": "QTY",
            "Nilai Omset (Rp)": "SALES"
        }
        self.metric_mode = mapping.get(chosen_metric, "DUAL")
        if self.selected_item_name:
            self._refresh_trend_chart_and_recommendation()

    def _on_upload_clicked(self):
        file_paths = filedialog.askopenfilenames(
            title="Pilih Satu atau Banyak File Laporan Pareto",
            filetypes=[("Excel Files", "*.xls *.xlsx"), ("CSV Files", "*.csv"), ("Semua File", "*.*")]
        )
        if file_paths:
            self._import_files_background(list(file_paths))

    def _import_files_background(self, file_paths):
        self.btn_upload.configure(text="Mengimpor Data...", state="disabled")
        
        def run():
            imported_count = 0
            errors = []
            for fp in file_paths:
                try:
                    res = parse_excel_file(fp)
                    df_calc = calculate_pareto(res['df'])
                    save_period_data(res, df_calc)
                    imported_count += 1
                except Exception as e:
                    errors.append(f"{os.path.basename(fp)}: {str(e)}")
                    
            def finish():
                self.btn_upload.configure(text="+ Unggah File Excel", state="normal")
                if imported_count > 0:
                    msg = f"Berhasil mengimpor {imported_count} file laporan bulanan ke database!"
                    if errors:
                        msg += "\n\nCatatan file yang ditolak:\n" + "\n\n".join(errors)
                    messagebox.showinfo("Impor Berhasil", msg)
                    self._refresh_period_list()
                else:
                    messagebox.showerror(
                        "File Ditolak", 
                        "Tidak ada file yang dapat diimpor ke sistem:\n\n" + "\n\n".join(errors)
                    )
                    
            self.after(0, finish)
                
        threading.Thread(target=run, daemon=True).start()

    def _refresh_trend_chart_and_recommendation(self):
        if not self.selected_item_name:
            render_12_month_trend(self.fig, [], "", year=self.selected_year)
            self.canvas.draw()
            self.lbl_rec_badge.configure(text="ANALISIS PARETO", fg_color="#0284C7")
            self.lbl_rec_headline.configure(text="Pilih barang untuk melihat rekomendasi")
            self.lbl_rec_body.configure(text="Belum ada barang yang dipilih.")
            return
            
        yearly_trend = get_item_yearly_trend(
            self.selected_item_name, self.selected_year, plu=self.selected_item_plu
        )
        
        render_12_month_trend(
            self.fig, yearly_trend, self.selected_item_name, 
            year=self.selected_year, metric_mode=self.metric_mode, is_dark_mode=True
        )
        self.canvas.draw()
        
        current_item_data = self.filtered_items_map.get(self.item_combo.get())
        rec = generate_trend_recommendation(yearly_trend, current_item_data=current_item_data)
        self.lbl_rec_badge.configure(text=rec['badge_text'], fg_color=rec['badge_color'])
        self.lbl_rec_headline.configure(text=rec['headline'])
        
        bullet_points = "\n".join([f"• {adv}" for adv in rec['action_advice']])
        self.lbl_rec_body.configure(text=bullet_points)

    def _on_export_pareto_clicked(self):
        if self.display_df.empty:
            messagebox.showwarning("Data Kosong", "Belum ada data laporan yang dimuat untuk diekspor.")
            return
            
        cls_name = f"Kelas_{self.trend_class_filter}" if self.trend_class_filter != 'ALL' else "Semua_Kelas"
        default_filename = f"Laporan_Pareto_{self.current_period_label.replace(' ', '_')}_{cls_name}.xlsx"
        save_path = filedialog.asksaveasfilename(
            title="Simpan Laporan Analisa Pareto",
            defaultextension=".xlsx",
            initialfile=default_filename,
            filetypes=[("Excel Workbook", "*.xlsx")]
        )
        
        if save_path:
            try:
                export_pareto_to_excel(self.display_df, save_path, self.current_period_label)
                messagebox.showinfo("Berhasil", f"Laporan Analisa Pareto berhasil diekspor ke:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Gagal Ekspor", f"Terjadi kesalahan saat mengekspor file:\n{str(e)}")

def main():
    app = ParetoDesktopApp()
    app.mainloop()

if __name__ == "__main__":
    main()
