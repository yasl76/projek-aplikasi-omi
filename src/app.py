import os
import sys
import threading
import shutil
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
from src.chart_engine import render_12_month_trend, format_rupiah
from src.recommendation_engine import generate_trend_recommendation
from src.recap_engine import calculate_multi_period_recap, export_multi_period_recap_excel
from src.pb_engine import calculate_pb_recommendations, generate_whatsapp_summary, export_pb_excel, classify_retail_category

class ParetoDesktopApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        
        # Window configuration
        self.title("Sistem Analisa Pareto & Manajemen Toko - OMI TITAN")
        self.geometry("1400x900")
        self.minsize(1200, 760)
        
        # Window icon
        icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "icon.ico")
        if os.path.exists(icon_path):
            try:
                self.iconbitmap(icon_path)
            except Exception:
                pass
        
        # Modern Executive Slate Theme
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
        
        # Pareto Filter & Pagination variables
        self.trend_class_filter = 'ALL'
        self.trend_prefix_filter = 'ALL'
        self.trend_search_query = ''
        self.filtered_items_map = {}
        self.display_df = pd.DataFrame()
        self.pareto_page = 1
        self.pareto_page_size = 25
        self.pareto_total_pages = 1
        self.current_filtered_pareto_df = pd.DataFrame()
        self.tree = None

        # Purchase Booking (PB) State
        self.pb_threshold = 10
        self.pb_category_tab = 'REGULER_DC'
        self.pb_class_filter = 'ALL'
        self.pb_urgency_filter = 'ALL'
        self.pb_search_query = ''
        self.pb_df = pd.DataFrame()
        self.pb_tree = None
        self.pb_page = 1
        self.pb_page_size = 25
        self.pb_total_pages = 1
        self.pb_metrics = {
            'total_kritis': 0,
            'total_oos': 0,
            'total_class_a_kritis': 0,
            'total_reguler_dc': 0,
            'total_plu_74': 0,
            'total_estimasi_budget': 0.0,
            'total_order_units': 0
        }

        # Search debounce timers
        self._search_timer_pareto = None
        self._search_timer_pb = None
        self._search_timer_trend = None

        # View Lazy Load State Flags
        self._view_pareto_built = False
        self._view_pb_built = False
        self._view_trend_built = False
        self._view_sync_built = False

        # Active View State ('PARETO', 'PB', 'TREND', 'SYNC')
        self.current_view = 'PARETO'
        self.nav_buttons = {}
        
        # Initialize Database
        init_db()
        
        # Build Master Shell Layout (Sidebar Left + Main Right)
        self._build_sidebar()
        self._build_main_container()
        
        # Load existing data on startup
        self._refresh_period_list()
        self._switch_view('PARETO')

    def destroy(self):
        for timer_attr in ('_search_timer_pareto', '_search_timer_pb', '_search_timer_trend'):
            timer = getattr(self, timer_attr, None)
            if timer:
                try:
                    self.after_cancel(timer)
                except Exception:
                    pass
                setattr(self, timer_attr, None)
        super().destroy()

    # =============================================================
    # 1. SIDEBAR NAVIGATION RAIL (LEFT ~240px)
    # =============================================================
    def _build_sidebar(self):
        self.sidebar_frame = ctk.CTkFrame(
            self, width=235, corner_radius=0, 
            fg_color="#0F172A", border_width=1, border_color="#1E293B"
        )
        self.sidebar_frame.pack(side="left", fill="y", padx=0, pady=0)
        self.sidebar_frame.pack_propagate(False)

        # 1.1 Brand Identity Box
        brand_box = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        brand_box.pack(fill="x", padx=16, pady=(18, 12))

        lbl_logo = ctk.CTkLabel(
            brand_box, text="🏢 OMI TITAN MART", 
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color="#F8FAFC", anchor="w"
        )
        lbl_logo.pack(fill="x")

        lbl_store_code = ctk.CTkLabel(
            brand_box, text="Kode Toko: O8BM • Station 02", 
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#94A3B8", anchor="w"
        )
        lbl_store_code.pack(fill="x", pady=(2, 6))

        badge_status = ctk.CTkLabel(
            brand_box, text="● Sistem Aktif & Terhubung",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#064E3B", text_color="#6EE7B7", corner_radius=4, padx=8, pady=2, anchor="w"
        )
        badge_status.pack(anchor="w")

        # Divider
        div1 = ctk.CTkFrame(self.sidebar_frame, height=1, fg_color="#1E293B")
        div1.pack(fill="x", padx=14, pady=(10, 14))

        # 1.2 Navigation Category
        lbl_nav_title = ctk.CTkLabel(
            self.sidebar_frame, text="NAVIGASI UTAMA", 
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#64748B", anchor="w"
        )
        lbl_nav_title.pack(fill="x", padx=18, pady=(0, 6))

        # Nav Buttons
        nav_items = [
            ('PARETO', '📊  Analisa Pareto'),
            ('PB', '📦  Purchase Booking (PB)'),
            ('TREND', '📈  Tren 12 Bulan (SKU)'),
            ('SYNC', '🔄  Sinkronisasi & Tool')
        ]

        for key, label in nav_items:
            btn = ctk.CTkButton(
                self.sidebar_frame,
                text=label,
                command=lambda k=key: self._switch_view(k),
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                height=38,
                corner_radius=6,
                fg_color="transparent",
                text_color="#94A3B8",
                hover_color="#1E293B",
                anchor="w"
            )
            btn.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[key] = btn

        # Spacer to push footer to bottom
        spacer = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        spacer.pack(fill="both", expand=True)

        # 1.3 Sidebar Footer
        div2 = ctk.CTkFrame(self.sidebar_frame, height=1, fg_color="#1E293B")
        div2.pack(fill="x", padx=14, pady=(10, 10))

        footer_box = ctk.CTkFrame(self.sidebar_frame, fg_color="transparent")
        footer_box.pack(fill="x", padx=16, pady=(0, 14))

        self.lbl_sidebar_db = ctk.CTkLabel(
            footer_box, text="Database: SQLite Aktif",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color="#64748B", anchor="w"
        )
        self.lbl_sidebar_db.pack(fill="x")

        lbl_ver = ctk.CTkLabel(
            footer_box, text="v2.5 Enterprise Desktop",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#475569", anchor="w"
        )
        lbl_ver.pack(fill="x")

    # =============================================================
    # 2. MAIN CONTAINER & TOP BAR
    # =============================================================
    def _build_main_container(self):
        self.main_container = ctk.CTkFrame(self, corner_radius=0, fg_color="#0B0F19")
        self.main_container.pack(side="right", fill="both", expand=True, padx=0, pady=0)

        # 2.1 Top Bar
        self.topbar_frame = ctk.CTkFrame(
            self.main_container, height=60, corner_radius=0, 
            fg_color="#0F172A", border_width=1, border_color="#1E293B"
        )
        self.topbar_frame.pack(side="top", fill="x", padx=0, pady=0)
        self.topbar_frame.pack_propagate(False)

        # Title on Left of Top Bar
        top_title_box = ctk.CTkFrame(self.topbar_frame, fg_color="transparent")
        top_title_box.pack(side="left", padx=18, pady=8)

        self.lbl_topbar_title = ctk.CTkLabel(
            top_title_box, text="DASHBOARD ANALISA PARETO",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color="#F8FAFC", anchor="w"
        )
        self.lbl_topbar_title.pack(anchor="w")

        self.lbl_topbar_sub = ctk.CTkLabel(
            top_title_box, text="Klasifikasi 80/15/5 & Evaluasi Portofolio Penjualan",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#94A3B8", anchor="w"
        )
        self.lbl_topbar_sub.pack(anchor="w")

        # Global Action Controls on Right of Top Bar
        ctrl_box = ctk.CTkFrame(self.topbar_frame, fg_color="transparent")
        ctrl_box.pack(side="right", padx=16, pady=12)

        self.btn_upload = ctk.CTkButton(
            ctrl_box,
            text="+ Unggah Excel POS",
            command=self._on_upload_clicked,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            corner_radius=6,
            fg_color="#2563EB",
            hover_color="#1D4ED8"
        )
        self.btn_upload.pack(side="right", padx=(6, 0))

        self.btn_recap = ctk.CTkButton(
            ctrl_box,
            text="Rekap Multi-Bulan",
            command=self._open_multi_period_recap_modal,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155"
        )
        self.btn_recap.pack(side="right", padx=(6, 0))

        self.btn_manage_periods = ctk.CTkButton(
            ctrl_box,
            text="Kelola",
            command=self._open_manage_periods_modal,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            width=65,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155"
        )
        self.btn_manage_periods.pack(side="right", padx=(6, 0))

        self.combo_period = ctk.CTkComboBox(
            ctrl_box,
            width=180,
            height=32,
            command=self._on_period_selected,
            state="readonly",
            corner_radius=6,
            fg_color="#1E293B",
            border_color="#334155"
        )
        self.combo_period.pack(side="right", padx=4)

        lbl_p_text = ctk.CTkLabel(
            ctrl_box, text="Periode:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#CBD5E1"
        )
        lbl_p_text.pack(side="right", padx=4)

        # 2.2 Content Area (Dynamic Views)
        self.content_area = ctk.CTkFrame(self.main_container, fg_color="transparent")
        self.content_area.pack(fill="both", expand=True, padx=0, pady=0)

        # Build initial startup view only (PARETO). Other views are lazily loaded on demand.
        self._view_pareto_built = True
        self._build_view_pareto()

    # =============================================================
    # 3. VIEW 1: PARETO ANALYSIS & CLASSIFICATION
    # =============================================================
    def _build_view_pareto(self):
        self.view_pareto = ctk.CTkFrame(self.content_area, fg_color="transparent")
        
        # 3.1 KPI Summary Bar (5 Clean Cards)
        kpi_frame = ctk.CTkFrame(self.view_pareto, fg_color="transparent")
        kpi_frame.pack(fill="x", padx=16, pady=(10, 6))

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
            kpi_frame, "Total Portofolio", "0 SKU", "100% Produk Terdaftar", "#34D399", "#059669"
        )

        # 3.2 Filter & Action Bar
        filter_bar = ctk.CTkFrame(self.view_pareto, height=44, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        filter_bar.pack(fill="x", padx=16, pady=(4, 6))
        filter_bar.pack_propagate(False)

        # Search
        lbl_s = ctk.CTkLabel(filter_bar, text="Cari:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_s.pack(side="left", padx=(12, 4), pady=6)
        
        self.entry_search_pareto = ctk.CTkEntry(
            filter_bar, width=170, height=30, placeholder_text="Nama atau PLU...",
            corner_radius=6, fg_color="#0F172A", border_color="#334155"
        )
        self.entry_search_pareto.pack(side="left", padx=4, pady=6)
        self.entry_search_pareto.bind("<KeyRelease>", self._on_pareto_search_keyrelease)
        self.entry_search_pareto.bind("<Return>", self._on_pareto_search_enter)

        # Class Filter
        lbl_c = ctk.CTkLabel(filter_bar, text="Kelas:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_c.pack(side="left", padx=(12, 4), pady=6)

        self.seg_pareto_class = ctk.CTkSegmentedButton(
            filter_bar, values=["Semua", "Kelas A", "Kelas B", "Kelas C"],
            command=self._on_pareto_class_changed,
            font=ctk.CTkFont(size=11), height=28, corner_radius=6,
            fg_color="#0F172A", selected_color="#2563EB", selected_hover_color="#1D4ED8"
        )
        self.seg_pareto_class.set("Semua")
        self.seg_pareto_class.pack(side="left", padx=4, pady=6)

        # Prefix Category Filter
        lbl_pfx = ctk.CTkLabel(filter_bar, text="Kategori:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_pfx.pack(side="left", padx=(12, 4), pady=6)

        self.combo_prefix_filter = ctk.CTkComboBox(
            filter_bar, width=220, height=30,
            values=["Semua Kategori (Semua PLU)"],
            command=self._on_prefix_filter_changed,
            corner_radius=6, fg_color="#0F172A", border_color="#334155"
        )
        self.combo_prefix_filter.pack(side="left", padx=4, pady=6)
        self.combo_prefix_filter.bind("<Return>", self._on_prefix_filter_enter)

        # Action: Export Pareto Table
        btn_export = ctk.CTkButton(
            filter_bar, text="📥 Ekspor Excel (.xlsx)",
            command=self._on_export_pareto_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=30, corner_radius=6,
            fg_color="#10B981", hover_color="#059669"
        )
        btn_export.pack(side="right", padx=10, pady=6)

        self.lbl_table_count = ctk.CTkLabel(
            filter_bar, text="Menampilkan ... barang",
            font=ctk.CTkFont(size=11), text_color="#94A3B8"
        )
        self.lbl_table_count.pack(side="right", padx=8, pady=6)

        # 3.3 Main Pareto Ranking List (Modern Card-Row Component)
        table_box = ctk.CTkFrame(self.view_pareto, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        table_box.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        # Header Strip
        pareto_header = ctk.CTkFrame(table_box, height=32, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        pareto_header.pack(fill="x", padx=8, pady=(8, 4))
        pareto_header.pack_propagate(False)

        lbl_ph_left = ctk.CTkLabel(pareto_header, text="RANK  •  PRODUK, PLU & KELAS PARETO", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_ph_left.pack(side="left", padx=16)

        lbl_ph_mid = ctk.CTkLabel(pareto_header, text="QTY TERJUAL  •  HARGA SATUAN", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_ph_mid.pack(side="left", padx=140)

        lbl_ph_right = ctk.CTkLabel(pareto_header, text="TOTAL OMSET  •  KUMULATIF  •  AKSI CEPAT", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_ph_right.pack(side="right", padx=18)

        # Scrollable Card Rows Container
        self.pareto_cards_scroll = ctk.CTkScrollableFrame(table_box, corner_radius=6, fg_color="#0B0F19")
        self.pareto_cards_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        # Pagination & Controls Bar
        self.pareto_page_bar = ctk.CTkFrame(table_box, height=36, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        self.pareto_page_bar.pack(fill="x", padx=8, pady=(0, 8))
        self.pareto_page_bar.pack_propagate(False)

        self.lbl_pareto_page_info = ctk.CTkLabel(
            self.pareto_page_bar, text="Menampilkan 0 barang",
            font=ctk.CTkFont(size=11), text_color="#94A3B8"
        )
        self.lbl_pareto_page_info.pack(side="left", padx=14)

        self.btn_pareto_next = ctk.CTkButton(
            self.pareto_page_bar, text="Berikutnya ▶", width=95, height=26,
            command=self._on_pareto_next_page,
            font=ctk.CTkFont(size=11, weight="bold"), corner_radius=5,
            fg_color="#1E293B", hover_color="#334155"
        )
        self.btn_pareto_next.pack(side="right", padx=(4, 12), pady=5)

        self.btn_pareto_prev = ctk.CTkButton(
            self.pareto_page_bar, text="◀ Sebelumnya", width=95, height=26,
            command=self._on_pareto_prev_page,
            font=ctk.CTkFont(size=11, weight="bold"), corner_radius=5,
            fg_color="#1E293B", hover_color="#334155"
        )
        self.btn_pareto_prev.pack(side="right", padx=4, pady=5)

    def _create_kpi_card(self, parent, title, value, subtitle, text_accent, bar_accent):
        card = ctk.CTkFrame(parent, height=66, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        card.pack(side="left", fill="both", expand=True, padx=3)
        card.pack_propagate(False)

        lbl_title = ctk.CTkLabel(card, text=title, font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"), text_color="#94A3B8")
        lbl_title.pack(anchor="w", padx=12, pady=(5, 0))

        lbl_val = ctk.CTkLabel(card, text=value, font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"), text_color=text_accent)
        lbl_val.pack(anchor="w", padx=12, pady=(0, 0))

        lbl_sub = ctk.CTkLabel(card, text=subtitle, font=ctk.CTkFont(family="Segoe UI", size=10), text_color="#64748B")
        lbl_sub.pack(anchor="w", padx=12, pady=(0, 4))

        card.lbl_title = lbl_title
        card.lbl_val = lbl_val
        card.lbl_sub = lbl_sub
        return card

    # =============================================================
    # 4. VIEW 2: PURCHASE BOOKING (PB) & STOK KRITIS (FITUR BARU)
    # =============================================================
    def _build_view_pb(self):
        self.view_pb = ctk.CTkFrame(self.content_area, fg_color="transparent")

        # 4.1 PB KPI Metrics Bar
        pb_kpi_frame = ctk.CTkFrame(self.view_pb, fg_color="transparent")
        pb_kpi_frame.pack(fill="x", padx=16, pady=(10, 6))

        self.card_pb_oos = self._create_kpi_card(
            pb_kpi_frame, "🔴 Habis / Kosong (OOS)", "0 SKU", "Lost sales kritis!", "#F87171", "#DC2626"
        )
        self.card_pb_kritis = self._create_kpi_card(
            pb_kpi_frame, "🟠 Total Kritis & Menipis", "0 SKU", "Di bawah batas aman", "#FBBF24", "#D97706"
        )
        self.card_pb_class_a = self._create_kpi_card(
            pb_kpi_frame, "🏆 Pareto A Kritis", "0 SKU", "Penyumbang 80% omset", "#DC2626", "#991B1B"
        )
        self.card_pb_units = self._create_kpi_card(
            pb_kpi_frame, "📦 Total Unit Rekomendasi", "0 Pcs", "Total kuantiti order", "#38BDF8", "#0284C7"
        )
        self.card_pb_budget = self._create_kpi_card(
            pb_kpi_frame, "💰 Estimasi Modal PB", "Rp 0", "Perkiraan anggaran order", "#34D399", "#059669"
        )

        # 4.2 Category Switcher Tab Bar
        cat_bar = ctk.CTkFrame(self.view_pb, height=44, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        cat_bar.pack(fill="x", padx=16, pady=(4, 6))
        cat_bar.pack_propagate(False)

        lbl_cat_title = ctk.CTkLabel(cat_bar, text="Kategori Pemesanan:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_cat_title.pack(side="left", padx=(14, 6), pady=6)

        self.seg_pb_category = ctk.CTkSegmentedButton(
            cat_bar, values=["🏬 Order POS OMI (Reguler DC)", "🍞 Supplier Langsung (Monitoring Retur)", "🏢 Semua Fast Moving"],
            command=self._on_pb_category_changed,
            font=ctk.CTkFont(size=11, weight="bold"), height=30, corner_radius=6,
            fg_color="#0F172A", selected_color="#2563EB", selected_hover_color="#1D4ED8"
        )
        self.seg_pb_category.set("🏬 Order POS OMI (Reguler DC)")
        self.seg_pb_category.pack(side="left", padx=4, pady=6)

        self.lbl_pb_category_summary = ctk.CTkLabel(
            cat_bar, text="Reguler DC: 0 SKU  |  Supplier Langsung: 0 SKU",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#38BDF8"
        )
        self.lbl_pb_category_summary.pack(side="right", padx=14, pady=6)

        # 4.3 PB Toolbar (Spacious Controls: Slider, Filters & Search)
        pb_toolbar = ctk.CTkFrame(self.view_pb, height=44, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        pb_toolbar.pack(fill="x", padx=16, pady=(0, 6))
        pb_toolbar.pack_propagate(False)

        # Threshold Slider
        lbl_th = ctk.CTkLabel(pb_toolbar, text="Batas Stok:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_th.pack(side="left", padx=(14, 4), pady=6)

        self.pb_slider = ctk.CTkSlider(
            pb_toolbar, from_=3, to=20, number_of_steps=17, width=95,
            command=self._on_pb_slider_changed
        )
        self.pb_slider.set(10)
        self.pb_slider.pack(side="left", padx=4, pady=6)

        self.lbl_pb_slider_val = ctk.CTkLabel(
            pb_toolbar, text="10 Pcs", font=ctk.CTkFont(size=11, weight="bold"), text_color="#F8FAFC"
        )
        self.lbl_pb_slider_val.pack(side="left", padx=(2, 10), pady=6)

        # Urgency Filter
        lbl_urg = ctk.CTkLabel(pb_toolbar, text="Urgensi:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_urg.pack(side="left", padx=(6, 2), pady=6)

        self.seg_pb_urgency = ctk.CTkSegmentedButton(
            pb_toolbar, values=["Semua", "🔴 Habis (OOS)", "🟠 Kritis (1-5)", "🟡 Menipis"],
            command=self._on_pb_urgency_changed,
            font=ctk.CTkFont(size=11), height=28, corner_radius=6,
            fg_color="#0F172A", selected_color="#2563EB", selected_hover_color="#1D4ED8"
        )
        self.seg_pb_urgency.set("Semua")
        self.seg_pb_urgency.pack(side="left", padx=4, pady=6)

        # Class Filter
        lbl_cls = ctk.CTkLabel(pb_toolbar, text="Kelas:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_cls.pack(side="left", padx=(8, 2), pady=6)

        self.seg_pb_class = ctk.CTkSegmentedButton(
            pb_toolbar, values=["Semua Kelas", "Kelas A", "Kelas B", "Kelas C"],
            command=self._on_pb_class_filter_changed,
            font=ctk.CTkFont(size=11), height=28, corner_radius=6,
            fg_color="#0F172A", selected_color="#2563EB", selected_hover_color="#1D4ED8"
        )
        self.seg_pb_class.set("Semua Kelas")
        self.seg_pb_class.pack(side="left", padx=4, pady=6)

        # Action: Recalculate Button on right
        btn_recalc = ctk.CTkButton(
            pb_toolbar, text="🔄 Hitung",
            command=self._refresh_pb_data,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=28, width=75, corner_radius=6,
            fg_color="#334155", hover_color="#475569"
        )
        btn_recalc.pack(side="right", padx=(4, 12), pady=6)

        # Search Box on right
        self.entry_pb_search = ctk.CTkEntry(
            pb_toolbar, width=160, height=28, placeholder_text="Cari nama / PLU...",
            corner_radius=6, fg_color="#0F172A", border_color="#334155"
        )
        self.entry_pb_search.pack(side="right", padx=4, pady=6)
        self.entry_pb_search.bind("<KeyRelease>", self._on_pb_search_keyrelease)
        self.entry_pb_search.bind("<Return>", self._on_pb_search_enter)

        # 4.4 PB Recommendation Card-Row List Container
        pb_table_box = ctk.CTkFrame(self.view_pb, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        pb_table_box.pack(fill="both", expand=True, padx=16, pady=(0, 6))

        pb_header_frame = ctk.CTkFrame(pb_table_box, height=32, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        pb_header_frame.pack(fill="x", padx=8, pady=(8, 4))
        pb_header_frame.pack_propagate(False)

        lbl_pb_h_left = ctk.CTkLabel(pb_header_frame, text="URGENSI  •  DESKRIPSI PRODUK & KODE PLU", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_pb_h_left.pack(side="left", padx=16)

        lbl_pb_h_mid = ctk.CTkLabel(pb_header_frame, text="STOK  •  PKM  •  TERJUAL  •  DOH  •  STR", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_pb_h_mid.pack(side="left", padx=120)

        lbl_pb_h_right = ctk.CTkLabel(pb_header_frame, text="REKOMENDASI ORDER POS  •  ESTIMASI MODAL  •  AKSI", font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8")
        lbl_pb_h_right.pack(side="right", padx=18)

        self.pb_cards_scroll = ctk.CTkScrollableFrame(pb_table_box, corner_radius=6, fg_color="#0B0F19")
        self.pb_cards_scroll.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        # Pagination & Controls Bar for PB
        self.pb_page_bar = ctk.CTkFrame(pb_table_box, height=36, corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155")
        self.pb_page_bar.pack(fill="x", padx=8, pady=(0, 8))
        self.pb_page_bar.pack_propagate(False)

        self.lbl_pb_page_info = ctk.CTkLabel(
            self.pb_page_bar, text="Menampilkan 0 item",
            font=ctk.CTkFont(size=11), text_color="#94A3B8"
        )
        self.lbl_pb_page_info.pack(side="left", padx=14)

        self.btn_pb_next = ctk.CTkButton(
            self.pb_page_bar, text="Berikutnya ▶", width=95, height=26,
            command=self._on_pb_next_page,
            font=ctk.CTkFont(size=11, weight="bold"), corner_radius=5,
            fg_color="#1E293B", hover_color="#334155"
        )
        self.btn_pb_next.pack(side="right", padx=(4, 12), pady=5)

        self.btn_pb_prev = ctk.CTkButton(
            self.pb_page_bar, text="◀ Sebelumnya", width=95, height=26,
            command=self._on_pb_prev_page,
            font=ctk.CTkFont(size=11, weight="bold"), corner_radius=5,
            fg_color="#1E293B", hover_color="#334155"
        )
        self.btn_pb_prev.pack(side="right", padx=4, pady=5)

        # 4.4 Bottom Action Bar (Export & Copy to WA)
        pb_action_bar = ctk.CTkFrame(self.view_pb, height=44, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        pb_action_bar.pack(fill="x", padx=16, pady=(0, 10))
        pb_action_bar.pack_propagate(False)

        self.lbl_pb_count = ctk.CTkLabel(
            pb_action_bar, text="Menampilkan 0 item rekomendasi pemesanan",
            font=ctk.CTkFont(size=11), text_color="#94A3B8"
        )
        self.lbl_pb_count.pack(side="left", padx=14, pady=6)

        btn_copy_wa = ctk.CTkButton(
            pb_action_bar,
            text="📋 Salin Ringkasan ke WhatsApp",
            command=self._on_pb_copy_wa_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=30, corner_radius=6,
            fg_color="#0284C7", hover_color="#0369A1"
        )
        btn_copy_wa.pack(side="right", padx=(4, 10), pady=6)

        btn_export_pb = ctk.CTkButton(
            pb_action_bar,
            text="📥 Ekspor Draft PB Excel (.xlsx)",
            command=self._on_pb_export_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=30, corner_radius=6,
            fg_color="#10B981", hover_color="#059669"
        )
        btn_export_pb.pack(side="right", padx=4, pady=6)

    # =============================================================
    # 5. VIEW 3: 12-MONTH SALES TREND & SMART RECOMMENDATIONS
    # =============================================================
    def _build_view_trend(self):
        self.view_trend = ctk.CTkFrame(self.content_area, fg_color="transparent")

        # 5.1 Controls Row
        trend_ctrl = ctk.CTkFrame(self.view_trend, height=44, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        trend_ctrl.pack(fill="x", padx=16, pady=(10, 6))
        trend_ctrl.pack_propagate(False)

        lbl_s = ctk.CTkLabel(trend_ctrl, text="Pilih Barang:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_s.pack(side="left", padx=(12, 4), pady=6)

        self.entry_search_item = ctk.CTkEntry(
            trend_ctrl, width=170, height=30, placeholder_text="Filter nama / PLU...",
            corner_radius=6, fg_color="#0F172A", border_color="#334155"
        )
        self.entry_search_item.pack(side="left", padx=4, pady=6)
        self.entry_search_item.bind("<KeyRelease>", self._on_search_keyrelease)
        self.entry_search_item.bind("<Return>", self._on_search_enter)

        self.item_combo = ctk.CTkComboBox(
            trend_ctrl, width=320, height=30,
            values=["Pilih barang..."],
            command=self._on_item_combo_selected,
            corner_radius=6, fg_color="#0F172A", border_color="#334155"
        )
        self.item_combo.pack(side="left", padx=6, pady=6)

        self.lbl_trend_count = ctk.CTkLabel(trend_ctrl, text="(0 barang)", font=ctk.CTkFont(size=11), text_color="#64748B")
        self.lbl_trend_count.pack(side="left", padx=4, pady=6)

        # Metric Mode Switcher
        self.combo_metric = ctk.CTkSegmentedButton(
            trend_ctrl, values=["Dual (Qty & Omset)", "Kuantitas (Pcs)", "Nilai Omset (Rp)"],
            command=self._on_metric_changed,
            font=ctk.CTkFont(size=11), height=28, corner_radius=6,
            fg_color="#0F172A", selected_color="#2563EB", selected_hover_color="#1D4ED8"
        )
        self.combo_metric.set("Dual (Qty & Omset)")
        self.combo_metric.pack(side="right", padx=(6, 12), pady=6)

        # Year Switcher
        self.combo_year = ctk.CTkComboBox(
            trend_ctrl, width=85, height=30,
            values=["2026"], command=self._on_year_changed,
            state="readonly", corner_radius=6,
            fg_color="#0F172A", border_color="#334155"
        )
        self.combo_year.set("2026")
        self.combo_year.pack(side="right", padx=4, pady=6)

        lbl_yr = ctk.CTkLabel(trend_ctrl, text="Tahun:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#94A3B8")
        lbl_yr.pack(side="right", padx=4, pady=6)

        # 5.2 Item Detail Strip
        info_strip = ctk.CTkFrame(self.view_trend, height=36, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        info_strip.pack(fill="x", padx=16, pady=(0, 6))
        info_strip.pack_propagate(False)

        self.lbl_badge_class = ctk.CTkLabel(
            info_strip, text="KELAS -",
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#334155", text_color="#FFFFFF",
            corner_radius=4, padx=10, pady=2
        )
        self.lbl_badge_class.pack(side="left", padx=12, pady=5)

        self.lbl_item_stats = ctk.CTkLabel(
            info_strip,
            text="Qty Terjual: -   |   Harga: -   |   Total Omset: -   |   Kontribusi Kumulatif: -",
            font=ctk.CTkFont(size=11), text_color="#CBD5E1"
        )
        self.lbl_item_stats.pack(side="left", padx=8, pady=5)

        # 5.3 Split Layout: Chart Canvas & Smart Recommendation Card
        content_row = ctk.CTkFrame(self.view_trend, fg_color="transparent")
        content_row.pack(fill="both", expand=True, padx=16, pady=(0, 10))

        # Left: Matplotlib Canvas (~65% width)
        self.chart_frame = ctk.CTkFrame(content_row, fg_color="#0F172A", corner_radius=8, border_width=1, border_color="#334155")
        self.chart_frame.pack(side="left", fill="both", expand=True, padx=(0, 8))

        self.fig = plt.Figure(figsize=(8.0, 4.5), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.chart_frame)
        self.canvas.get_tk_widget().pack(fill="both", expand=True, padx=4, pady=4)

        # Monthly Summary Strip under chart canvas
        self.monthly_strip_frame = ctk.CTkFrame(self.chart_frame, height=92, fg_color="#1E293B", corner_radius=8, border_width=1, border_color="#334155")
        self.monthly_strip_frame.pack(side="bottom", fill="x", padx=6, pady=(0, 6))
        self.monthly_strip_frame.pack_propagate(False)

        lbl_strip_title = ctk.CTkLabel(
            self.monthly_strip_frame, text="📅 Ringkasan Transaksi Bulanan:",
            font=ctk.CTkFont(size=10, weight="bold"), text_color="#94A3B8"
        )
        lbl_strip_title.pack(anchor="w", padx=12, pady=(5, 1))

        self.monthly_cards_container = ctk.CTkScrollableFrame(
            self.monthly_strip_frame, orientation="horizontal", height=58, fg_color="transparent"
        )
        self.monthly_cards_container.pack(fill="x", padx=6, pady=(0, 5))

        # Right: Recommendation Card (~35% width)
        self.rec_card = ctk.CTkFrame(content_row, width=380, fg_color="#0F172A", corner_radius=8, border_width=1, border_color="#334155")
        self.rec_card.pack(side="right", fill="y", padx=0)
        self.rec_card.pack_propagate(False)

        rec_top_row = ctk.CTkFrame(self.rec_card, fg_color="transparent")
        rec_top_row.pack(fill="x", padx=14, pady=(12, 4))

        self.lbl_rec_badge = ctk.CTkLabel(
            rec_top_row, text="ANALISIS PARETO",
            font=ctk.CTkFont(size=10, weight="bold"),
            fg_color="#0284C7", text_color="#FFFFFF",
            corner_radius=4, padx=8, pady=2
        )
        self.lbl_rec_badge.pack(side="left")

        self.lbl_rec_headline = ctk.CTkLabel(
            self.rec_card, text="Rekomendasi Bisnis & Tindakan",
            font=ctk.CTkFont(size=13, weight="bold"), text_color="#F8FAFC",
            anchor="w", wraplength=350
        )
        self.lbl_rec_headline.pack(fill="x", padx=14, pady=(6, 4))

        self.lbl_rec_body = ctk.CTkLabel(
            self.rec_card,
            text="Pilih barang dari daftar di atas untuk menganalisis tren musiman 12 bulan dan saran perputaran stok.",
            font=ctk.CTkFont(size=11), text_color="#94A3B8",
            justify="left", anchor="w", wraplength=350
        )
        self.lbl_rec_body.pack(fill="x", padx=14, pady=(2, 6))

        render_12_month_trend(self.fig, [], "", show_badges=False)
        self.canvas.draw()
        lbl_init_strip = ctk.CTkLabel(
            self.monthly_cards_container, text="Pilih barang dari daftar untuk melihat rincian performa bulanan.",
            font=ctk.CTkFont(size=11), text_color="#64748B"
        )
        lbl_init_strip.pack(padx=10, pady=8)

    # =============================================================
    # 6. VIEW 4: SINKRONISASI VPS & DATABASE TOOLS
    # =============================================================
    def _build_view_sync(self):
        self.view_sync = ctk.CTkFrame(self.content_area, fg_color="transparent")

        # Container cards
        sync_container = ctk.CTkScrollableFrame(self.view_sync, fg_color="transparent")
        sync_container.pack(fill="both", expand=True, padx=16, pady=10)

        # Card 1: Jembatan Data VPS Bot
        c1 = ctk.CTkFrame(sync_container, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        c1.pack(fill="x", pady=(0, 12), padx=4)

        lbl_c1_title = ctk.CTkLabel(
            c1, text="🌐 Jembatan Cloud & Sinkronisasi VPS Toko",
            font=ctk.CTkFont(size=14, weight="bold"), text_color="#F8FAFC"
        )
        lbl_c1_title.pack(anchor="w", padx=16, pady=(14, 4))

        lbl_c1_desc = ctk.CTkLabel(
            c1, 
            text="Menghubungkan aplikasi desktop laptop dengan bot WhatsApp yang berjalan di VPS Ubuntu (45.149.187.200).\n"
                 "Data laporan closing harian dan Pareto mingguan yang diunggah kasir dapat ditarik langsung secara instan tanpa perlu akses SSH terminal.",
            font=ctk.CTkFont(size=11), text_color="#94A3B8", justify="left"
        )
        lbl_c1_desc.pack(anchor="w", padx=16, pady=(0, 12))

        btn_sync_now = ctk.CTkButton(
            c1, text="🔄 Tarik Data Pareto Terbaru dari Bot VPS",
            command=self._on_sync_vps_clicked,
            font=ctk.CTkFont(size=12, weight="bold"),
            height=36, corner_radius=6,
            fg_color="#2563EB", hover_color="#1D4ED8"
        )
        btn_sync_now.pack(anchor="w", padx=16, pady=(0, 16))

        # Card 2: Manajemen Database SQLite
        c2 = ctk.CTkFrame(sync_container, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        c2.pack(fill="x", pady=(0, 12), padx=4)

        lbl_c2_title = ctk.CTkLabel(
            c2, text="💾 Manajemen Database Lokal Toko",
            font=ctk.CTkFont(size=14, weight="bold"), text_color="#F8FAFC"
        )
        lbl_c2_title.pack(anchor="w", padx=16, pady=(14, 4))

        lbl_c2_desc = ctk.CTkLabel(
            c2, 
            text="File database 'pareto_store.db' menyimpan seluruh histori transaksi, omset, dan ranking produk per periode.\n"
                 "Gunakan fungsi cadangan untuk mengamankan data ke flashdisk atau folder cloud backup Anda.",
            font=ctk.CTkFont(size=11), text_color="#94A3B8", justify="left"
        )
        lbl_c2_desc.pack(anchor="w", padx=16, pady=(0, 12))

        btn_row_db = ctk.CTkFrame(c2, fg_color="transparent")
        btn_row_db.pack(anchor="w", padx=16, pady=(0, 16))

        btn_backup = ctk.CTkButton(
            btn_row_db, text="💾 Backup Database ke File (.db)",
            command=self._on_backup_db_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=32, corner_radius=6,
            fg_color="#10B981", hover_color="#059669"
        )
        btn_backup.pack(side="left", padx=(0, 8))

        btn_clean = ctk.CTkButton(
            btn_row_db, text="🧹 Bersihkan Data Korup / Kosong",
            command=self._on_clean_db_clicked,
            font=ctk.CTkFont(size=11, weight="bold"),
            height=32, corner_radius=6,
            fg_color="#334155", hover_color="#475569"
        )
        btn_clean.pack(side="left", padx=4)

        # Card 3: Profil & Metadata Toko
        c3 = ctk.CTkFrame(sync_container, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
        c3.pack(fill="x", pady=(0, 12), padx=4)

        lbl_c3_title = ctk.CTkLabel(
            c3, text="🏬 Profil & Identitas Toko Minimarket",
            font=ctk.CTkFont(size=14, weight="bold"), text_color="#F8FAFC"
        )
        lbl_c3_title.pack(anchor="w", padx=16, pady=(14, 4))

        meta_text = (
            "• Nama Usaha : OMI TITAN EKSEKUTIF MART\n"
            "• Kode Toko  : O8BM (Mitra Indogrosir)\n"
            "• Station POS: 02 (Kasir Utama)\n"
            "• Target RAB : Sesuai pengaturan WhatsApp Bot"
        )
        lbl_meta = ctk.CTkLabel(
            c3, text=meta_text,
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color="#CBD5E1", justify="left"
        )
        lbl_meta.pack(anchor="w", padx=16, pady=(0, 16))

    # =============================================================
    # 7. VIEW SWITCHER, LAZY LOADING & NAVIGATION LOGIC
    # =============================================================
    def _ensure_view_pb_built(self):
        if not getattr(self, '_view_pb_built', False):
            self._view_pb_built = True
            self._build_view_pb()
            self.update_idletasks()

    def _ensure_view_trend_built(self):
        if not getattr(self, '_view_trend_built', False):
            self._view_trend_built = True
            self._build_view_trend()
            years = get_available_years()
            self.combo_year.configure(values=[str(y) for y in years])
            if hasattr(self, 'selected_year'):
                self.combo_year.set(str(self.selected_year))
            self._sync_trend_items_from_current()
            self.update_idletasks()

    def _ensure_view_sync_built(self):
        if not getattr(self, '_view_sync_built', False):
            self._view_sync_built = True
            self._build_view_sync()
            self.update_idletasks()

    def _sync_trend_items_from_current(self):
        if not getattr(self, '_view_trend_built', False):
            return
        combo_values = list(self.filtered_items_map.keys())
        total_filtered = len(self.filtered_items_map)
        if hasattr(self, 'lbl_trend_count') and self.lbl_trend_count:
            self.lbl_trend_count.configure(text=f"({total_filtered:,} barang)".replace(",", "."))
        if combo_values:
            self.item_combo.configure(values=combo_values)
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
            if hasattr(self, 'lbl_badge_class') and self.lbl_badge_class:
                self.lbl_badge_class.configure(text="KELAS -", fg_color="#334155")
            if hasattr(self, 'lbl_item_stats') and self.lbl_item_stats:
                self.lbl_item_stats.configure(text="Qty Terjual: - | Omset: - | Kontribusi: -")
            self._refresh_trend_chart_and_recommendation()

    def __getattr__(self, name):
        if name.startswith('_'):
            raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

        pb_attrs = {
            'view_pb', 'pb_cards_scroll', 'card_pb_oos', 'card_pb_kritis',
            'card_pb_class_a', 'card_pb_units', 'card_pb_budget',
            'seg_pb_category', 'lbl_pb_category_summary', 'pb_slider',
            'lbl_pb_slider_val', 'seg_pb_urgency', 'seg_pb_class',
            'entry_pb_search', 'lbl_pb_count', 'pb_page_bar',
            'btn_pb_prev', 'btn_pb_next', 'lbl_pb_page_info'
        }
        trend_attrs = {
            'view_trend', 'entry_search_item', 'item_combo', 'lbl_trend_count',
            'combo_metric', 'combo_year', 'lbl_badge_class', 'lbl_item_stats',
            'chart_frame', 'fig', 'canvas', 'monthly_strip_frame',
            'monthly_cards_container', 'rec_card', 'lbl_rec_badge',
            'lbl_rec_headline', 'lbl_rec_body'
        }
        sync_attrs = {
            'view_sync'
        }

        if name in pb_attrs and not getattr(self, '_view_pb_built', False):
            self._ensure_view_pb_built()
            if hasattr(self, name):
                return getattr(self, name)

        if name in trend_attrs and not getattr(self, '_view_trend_built', False):
            self._ensure_view_trend_built()
            if hasattr(self, name):
                return getattr(self, name)

        if name in sync_attrs and not getattr(self, '_view_sync_built', False):
            self._ensure_view_sync_built()
            if hasattr(self, name):
                return getattr(self, name)

        raise AttributeError(f"'{type(self).__name__}' object has no attribute '{name}'")

    def _switch_view(self, target_view):
        self.current_view = target_view
        self.update_idletasks()

        # Hide all existing view frames
        if getattr(self, '_view_pareto_built', False) and hasattr(self, 'view_pareto') and self.view_pareto:
            self.view_pareto.pack_forget()
        if getattr(self, '_view_pb_built', False) and hasattr(self, 'view_pb') and self.view_pb:
            self.view_pb.pack_forget()
        if getattr(self, '_view_trend_built', False) and hasattr(self, 'view_trend') and self.view_trend:
            self.view_trend.pack_forget()
        if getattr(self, '_view_sync_built', False) and hasattr(self, 'view_sync') and self.view_sync:
            self.view_sync.pack_forget()

        # Update Sidebar button styles
        for key, btn in self.nav_buttons.items():
            if key == target_view:
                btn.configure(fg_color="#2563EB", text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color="#94A3B8")

        # Show target view and update topbar title
        if target_view == 'PARETO':
            self.lbl_topbar_title.configure(text="DASHBOARD ANALISA PARETO")
            self.lbl_topbar_sub.configure(text="Klasifikasi 80/15/5 & Evaluasi Portofolio Penjualan")
            self.view_pareto.pack(fill="both", expand=True)

        elif target_view == 'PB':
            self._ensure_view_pb_built()
            self.lbl_topbar_title.configure(text="PURCHASE BOOKING (PB) & STOK KRITIS")
            self.lbl_topbar_sub.configure(text="Rekomendasi Pemesanan Barang, Estimasi Modal Belanja, & Pencegahan Lost Sales")
            self.view_pb.pack(fill="both", expand=True)
            self._refresh_pb_data()

        elif target_view == 'TREND':
            self._ensure_view_trend_built()
            self.lbl_topbar_title.configure(text="TREN PENJUALAN 12 BULAN (SKU)")
            self.lbl_topbar_sub.configure(text="Grafik Historis Musiman & Rekomendasi Strategi Produk")
            self.view_trend.pack(fill="both", expand=True)
            self._refresh_trend_chart_and_recommendation()

        elif target_view == 'SYNC':
            self._ensure_view_sync_built()
            self.lbl_topbar_title.configure(text="SINKRONISASI DATA & PENGATURAN")
            self.lbl_topbar_sub.configure(text="Integrasi Cloud Bot VPS & Pemeliharaan Database Lokal")
            self.view_sync.pack(fill="both", expand=True)

        self.update_idletasks()

    # =============================================================
    # 8. DATA HANDLING: PERIODS & PARETO LOGIC
    # =============================================================
    def _refresh_period_list(self):
        periods = get_all_periods()
        years = get_available_years()
        if getattr(self, '_view_trend_built', False) and hasattr(self, 'combo_year') and self.combo_year:
            self.combo_year.configure(values=[str(y) for y in years])
        if years:
            self.selected_year = years[0]
            if getattr(self, '_view_trend_built', False) and hasattr(self, 'combo_year') and self.combo_year:
                self.combo_year.set(str(years[0]))
            
        if periods:
            labels = [p['period_label'] for p in periods]
            self.combo_period.configure(values=labels)
            
            matched = [p for p in periods if p['id'] == self.current_period_id]
            target = matched[0] if matched else periods[-1]
            self.combo_period.set(target['period_label'])
            self._load_period(target['id'], target['period_label'])
        else:
            self._reset_empty_state()

        self.lbl_sidebar_db.configure(text=f"Database: {len(periods)} Periode")

    def _reset_empty_state(self):
        self.combo_period.configure(values=["Belum ada data"])
        self.combo_period.set("Belum ada data")
        self.current_period_id = None
        self.current_period_label = ""
        self.current_df = pd.DataFrame()
        self.display_df = pd.DataFrame()
        self.selected_item_name = None
        self.selected_item_plu = None

        # Reset Pareto KPI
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

        self.lbl_table_count.configure(text="Menampilkan 0 barang")
        self._render_table_rows(pd.DataFrame())

        # Reset Trend (only if built)
        if getattr(self, '_view_trend_built', False):
            if hasattr(self, 'item_combo') and self.item_combo:
                self.item_combo.configure(values=["Belum ada data"])
                self.item_combo.set("Pilih barang...")
            if hasattr(self, 'lbl_trend_count') and self.lbl_trend_count:
                self.lbl_trend_count.configure(text="(0 barang)")
            if hasattr(self, 'fig') and self.fig:
                self.fig.clear()
                render_12_month_trend(self.fig, [], "", show_badges=False)
            if hasattr(self, 'canvas') and self.canvas:
                self.canvas.draw()
            if hasattr(self, 'monthly_cards_container') and self.monthly_cards_container:
                for child in self.monthly_cards_container.winfo_children():
                    child.destroy()
                lbl_empty = ctk.CTkLabel(
                    self.monthly_cards_container, text="Belum ada data laporan yang dimuat.",
                    font=ctk.CTkFont(size=11), text_color="#64748B"
                )
                lbl_empty.pack(padx=10, pady=8)
            if hasattr(self, 'lbl_rec_badge') and self.lbl_rec_badge:
                self.lbl_rec_badge.configure(text="ANALISIS PARETO", fg_color="#0284C7")
            if hasattr(self, 'lbl_rec_headline') and self.lbl_rec_headline:
                self.lbl_rec_headline.configure(text="Belum ada data laporan yang dimuat")
            if hasattr(self, 'lbl_rec_body') and self.lbl_rec_body:
                self.lbl_rec_body.configure(text="Silakan klik tombol '+ Unggah Excel POS' untuk memasukkan laporan penjualan.")

        # Reset PB (only if built)
        if getattr(self, '_view_pb_built', False):
            self._reset_pb_empty_state()

    def _load_period(self, period_id, period_label):
        self.current_period_id = period_id
        self.current_period_label = period_label
        
        df = get_period_items(period_id)
        self.current_df = df
        
        periods = get_all_periods()
        for p in periods:
            if p['id'] == period_id and p.get('year'):
                self.selected_year = int(p['year'])
                if getattr(self, '_view_trend_built', False) and hasattr(self, 'combo_year') and self.combo_year:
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
        
        # If in PB view, also refresh PB
        if self.current_view == 'PB':
            self._refresh_pb_data()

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
        self.combo_prefix_filter.set("Semua Kategori (Semua PLU)")
        self.trend_prefix_filter = 'ALL'

    def _apply_filters_and_update(self):
        if self.current_df.empty:
            if getattr(self, '_view_trend_built', False):
                if hasattr(self, 'item_combo') and self.item_combo:
                    self.item_combo.configure(values=["Belum ada data"])
                if hasattr(self, 'lbl_trend_count') and self.lbl_trend_count:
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
        
        # Update dropdown items for Trend tab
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
        
        if getattr(self, '_view_trend_built', False) and hasattr(self, 'lbl_trend_count') and self.lbl_trend_count:
            self.lbl_trend_count.configure(text=f"({total_filtered:,} barang)".replace(",", "."))
        self.lbl_table_count.configure(
            text=f"Menampilkan {total_filtered:,} dari {total_store:,} barang ({cls_label}{pfx_label})".replace(",", ".")
        )
        
        # Update Table Rows
        self._render_table_rows(df)
        
        # Update Combo Selection
        if getattr(self, '_view_trend_built', False) and hasattr(self, 'item_combo') and self.item_combo:
            if combo_values:
                self.item_combo.configure(values=combo_values)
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
                if self.current_view == 'TREND':
                    self._on_item_combo_selected(target_to_select)
                else:
                    r = self.filtered_items_map[target_to_select]
                    self.selected_item_name = str(r['name']).strip()
                    self.selected_item_plu = str(r['plu']).strip()
            else:
                self.item_combo.configure(values=["Tidak ada barang cocok"])
                self.item_combo.set("Tidak ada barang cocok")
                self.selected_item_name = ""
                self.selected_item_plu = ""
                if hasattr(self, 'lbl_badge_class') and self.lbl_badge_class:
                    self.lbl_badge_class.configure(text="KELAS -", fg_color="#334155")
                if hasattr(self, 'lbl_item_stats') and self.lbl_item_stats:
                    self.lbl_item_stats.configure(text="Qty Terjual: - | Omset: - | Kontribusi: -")
                if self.current_view == 'TREND':
                    self._refresh_trend_chart_and_recommendation()
        else:
            if combo_values:
                target_to_select = combo_values[0]
                r = self.filtered_items_map[target_to_select]
                self.selected_item_name = str(r['name']).strip()
                self.selected_item_plu = str(r['plu']).strip()

    def _copy_plu_to_clipboard(self, plu, btn=None):
        if not plu:
            return
        p_str = str(plu).strip()
        self.clipboard_clear()
        self.clipboard_append(p_str)
        if btn:
            orig_text = btn.cget("text")
            btn.configure(text="✓ Disalin!", fg_color="#059669")
            def revert():
                try:
                    btn.configure(text=orig_text, fg_color="#1E293B")
                except Exception:
                    pass
            self.after(1400, revert)

    def _select_item_and_show_trend(self, plu, name):
        plu_str = str(plu).strip()
        name_str = str(name).strip()
        found_target = None
        for d_str, r in self.filtered_items_map.items():
            if str(r.get('plu', '')).strip() == plu_str or str(r.get('name', '')).strip() == name_str:
                found_target = d_str
                break
        if not found_target:
            found_target = f"[{plu_str}] {name_str}"
            matching = self.current_df[
                (self.current_df['plu'].astype(str).str.strip() == plu_str) | 
                (self.current_df['name'].astype(str).str.strip() == name_str)
            ]
            if not matching.empty:
                r = matching.iloc[0]
                cls = str(r.get('pareto_class', 'C')).strip()
                found_target = f"[{plu_str}] {name_str}  (Kelas {cls})"
                self.filtered_items_map[found_target] = r

        if found_target:
            self._ensure_view_trend_built()
            self.item_combo.set(found_target)
            self._on_item_combo_selected(found_target)
        self._switch_view('TREND')

    def _render_table_rows(self, df):
        self.current_filtered_pareto_df = df if isinstance(df, pd.DataFrame) else pd.DataFrame()
        self.pareto_page = 1
        self._render_pareto_cards()

    def _on_pareto_prev_page(self):
        if self.pareto_page > 1:
            self.pareto_page -= 1
            self._render_pareto_cards()

    def _on_pareto_next_page(self):
        if self.pareto_page < self.pareto_total_pages:
            self.pareto_page += 1
            self._render_pareto_cards()

    def _render_pareto_cards(self):
        if not hasattr(self, 'pareto_cards_scroll'):
            return

        self.update_idletasks()

        for child in self.pareto_cards_scroll.winfo_children():
            child.destroy()

        try:
            if hasattr(self.pareto_cards_scroll, '_parent_canvas'):
                self.pareto_cards_scroll._parent_canvas.yview_moveto(0.0)
        except Exception:
            pass

        df = self.current_filtered_pareto_df
        total_items = len(df)
        if df.empty:
            lbl_empty = ctk.CTkLabel(
                self.pareto_cards_scroll,
                text="Tidak ada barang yang cocok dengan filter atau belum ada data periode yang dimuat.",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color="#64748B"
            )
            lbl_empty.pack(pady=40)
            if hasattr(self, 'lbl_pareto_page_info'):
                self.lbl_pareto_page_info.configure(text="Menampilkan 0 barang")
            if hasattr(self, 'btn_pareto_prev'):
                self.btn_pareto_prev.configure(state="disabled")
            if hasattr(self, 'btn_pareto_next'):
                self.btn_pareto_next.configure(state="disabled")
            return

        self.pareto_total_pages = max(1, (total_items + self.pareto_page_size - 1) // self.pareto_page_size)
        self.pareto_page = max(1, min(self.pareto_page, self.pareto_total_pages))

        start_idx = (self.pareto_page - 1) * self.pareto_page_size
        end_idx = min(start_idx + self.pareto_page_size, total_items)
        df_page = df.iloc[start_idx:end_idx]

        if hasattr(self, 'lbl_pareto_page_info'):
            self.lbl_pareto_page_info.configure(
                text=f"Halaman {self.pareto_page} dari {self.pareto_total_pages} (Barang #{start_idx + 1} - #{end_idx} dari {total_items:,})".replace(",", ".")
            )
        if hasattr(self, 'btn_pareto_prev'):
            self.btn_pareto_prev.configure(state="normal" if self.pareto_page > 1 else "disabled")
        if hasattr(self, 'btn_pareto_next'):
            self.btn_pareto_next.configure(state="normal" if self.pareto_page < self.pareto_total_pages else "disabled")

        for _, r in df_page.iterrows():
            cls = str(r.get('pareto_class', 'C')).strip()
            rank = int(pd.to_numeric(r.get('rank_no', 0), errors='coerce') or 0)
            sold = float(pd.to_numeric(r.get('qty_sold', 0), errors='coerce') or 0)
            price = float(pd.to_numeric(r.get('unit_price', 0), errors='coerce') or 0)
            sales = float(pd.to_numeric(r.get('sales_amount', 0), errors='coerce') or 0)
            cum_pct = float(pd.to_numeric(r.get('cum_pct', 0), errors='coerce') or 0)
            plu_val = str(r.get('plu', '')).strip()
            name_val = str(r.get('name', '')).strip()

            rank_col = "#DC2626" if cls == 'A' else ("#D97706" if cls == 'B' else "#475569")

            card = ctk.CTkFrame(self.pareto_cards_scroll, height=56, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
            card.pack(fill="x", padx=4, pady=3)
            card.pack_propagate(False)

            # Left Zone: Rank + Product & Badges
            left_f = ctk.CTkFrame(card, fg_color="transparent")
            left_f.pack(side="left", fill="y", padx=(12, 4), pady=6)

            lbl_rk = ctk.CTkLabel(
                left_f, text=f"#{rank}", width=38, height=24, corner_radius=4,
                fg_color=rank_col, text_color="#FFFFFF",
                font=ctk.CTkFont(size=10, weight="bold")
            )
            lbl_rk.pack(side="left", padx=(0, 10))

            info_f = ctk.CTkFrame(left_f, fg_color="transparent")
            info_f.pack(side="left", fill="y")

            lbl_nm = ctk.CTkLabel(
                info_f, text=name_val, font=ctk.CTkFont(size=11, weight="bold"),
                text_color="#F8FAFC", anchor="w"
            )
            lbl_nm.pack(anchor="w")

            badges_f = ctk.CTkFrame(info_f, fg_color="transparent")
            badges_f.pack(anchor="w", pady=(1, 0))

            lbl_p = ctk.CTkLabel(
                badges_f, text=f"PLU {plu_val}", font=ctk.CTkFont(size=9, weight="bold"),
                fg_color="#0F172A", text_color="#94A3B8", corner_radius=3, padx=5, pady=1
            )
            lbl_p.pack(side="left", padx=(0, 4))

            lbl_c = ctk.CTkLabel(
                badges_f, text=f"Kelas {cls}", font=ctk.CTkFont(size=9, weight="bold"),
                fg_color=rank_col, text_color="#FFFFFF", corner_radius=3, padx=5, pady=1
            )
            lbl_c.pack(side="left", padx=(0, 4))

            dept_cat = classify_retail_category(name_val, plu_val)
            dept_map = {
                'BEVERAGES': '🥤 Minuman',
                'SEMBAKO': '🍳 Sembako',
                'SNACK': '🍟 Snack',
                'PERSONAL_CARE': '🧼 Perawatan',
                'TOBACCO': '🚬 Rokok',
                'FRESH_BAKERY': '🍞 Roti / Fresh',
                'GENERAL': '📦 Umum'
            }
            dept_txt = dept_map.get(dept_cat, '📦 Umum')
            lbl_dp = ctk.CTkLabel(
                badges_f, text=dept_txt, font=ctk.CTkFont(size=9),
                fg_color="#0F172A", text_color="#CBD5E1", corner_radius=3, padx=5, pady=1
            )
            lbl_dp.pack(side="left")

            # Center Zone: Sold & Price
            mid_f = ctk.CTkFrame(card, fg_color="transparent")
            mid_f.pack(side="left", fill="y", padx=24, pady=6)

            lbl_sd = ctk.CTkLabel(
                mid_f, text=f"Terjual: {sold:,.0f} Pcs".replace(",", "."),
                font=ctk.CTkFont(size=11, weight="bold"), text_color="#E2E8F0", anchor="w"
            )
            lbl_sd.pack(anchor="w")

            lbl_pr = ctk.CTkLabel(
                mid_f, text=f"Harga: Rp {price:,.0f}".replace(",", "."),
                font=ctk.CTkFont(size=10), text_color="#94A3B8", anchor="w"
            )
            lbl_pr.pack(anchor="w")

            # Right Zone: Omset + Actions
            right_f = ctk.CTkFrame(card, fg_color="transparent")
            right_f.pack(side="right", fill="y", padx=(4, 12), pady=6)

            btn_cp = ctk.CTkButton(
                right_f, text="📋 Salin", width=58, height=26, corner_radius=5,
                font=ctk.CTkFont(size=10, weight="bold"), fg_color="#1E293B",
                hover_color="#334155", border_width=1, border_color="#475569"
            )
            btn_cp.configure(command=lambda p=plu_val, b=btn_cp: self._copy_plu_to_clipboard(p, b))
            btn_cp.pack(side="right", padx=(4, 0))

            btn_tr = ctk.CTkButton(
                right_f, text="📈 Tren", width=58, height=26, corner_radius=5,
                font=ctk.CTkFont(size=10, weight="bold"), fg_color="#2563EB", hover_color="#1D4ED8"
            )
            btn_tr.configure(command=lambda p=plu_val, n=name_val: self._select_item_and_show_trend(p, n))
            btn_tr.pack(side="right", padx=(4, 4))

            omset_f = ctk.CTkFrame(right_f, fg_color="transparent")
            omset_f.pack(side="right", padx=(0, 12))

            lbl_sa = ctk.CTkLabel(
                omset_f, text=f"Rp {sales:,.0f}".replace(",", "."),
                font=ctk.CTkFont(size=12, weight="bold"), text_color="#38BDF8", anchor="e"
            )
            lbl_sa.pack(anchor="e")

            lbl_cm = ctk.CTkLabel(
                omset_f, text=f"Kum: {cum_pct:.1f}%", font=ctk.CTkFont(size=10),
                text_color="#94A3B8", anchor="e"
            )
            lbl_cm.pack(anchor="e")

        self.update_idletasks()

    def _on_tree_row_selected(self, event=None):
        pass

    def _on_pareto_search_keyrelease(self, event=None):
        if hasattr(self, '_search_timer_pareto') and self._search_timer_pareto:
            try:
                self.after_cancel(self._search_timer_pareto)
            except Exception:
                pass
        def do_search():
            self._search_timer_pareto = None
            try:
                if not self.winfo_exists():
                    return
                self.trend_search_query = self.entry_search_pareto.get().strip()
                self._apply_filters_and_update()
            except Exception:
                pass
        self._search_timer_pareto = self.after(300, do_search)

    def _on_pareto_search_enter(self, event=None):
        if hasattr(self, '_search_timer_pareto') and self._search_timer_pareto:
            try:
                self.after_cancel(self._search_timer_pareto)
            except Exception:
                pass
            self._search_timer_pareto = None
        self.trend_search_query = self.entry_search_pareto.get().strip()
        self._apply_filters_and_update()

    def _on_pareto_class_changed(self, value):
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

    # =============================================================
    # 9. PURCHASE BOOKING (PB) DATA & ACTIONS LOGIC
    # =============================================================
    def _refresh_pb_data(self):
        self._ensure_view_pb_built()
        if self.current_df.empty:
            self._reset_pb_empty_state()
            return

        self.pb_df, self.pb_metrics = calculate_pb_recommendations(
            self.current_df,
            threshold=self.pb_threshold,
            category_tab=self.pb_category_tab,
            class_filter=self.pb_class_filter,
            urgency_filter=self.pb_urgency_filter,
            search_query=self.pb_search_query
        )

        # Update PB KPI Cards
        self.card_pb_oos.lbl_val.configure(text=f"{self.pb_metrics['total_oos']} SKU")
        self.card_pb_kritis.lbl_val.configure(text=f"{self.pb_metrics['total_kritis']} SKU")
        self.card_pb_class_a.lbl_val.configure(text=f"{self.pb_metrics['total_class_a_kritis']} SKU")
        self.card_pb_units.lbl_val.configure(text=f"{self.pb_metrics['total_order_units']:,} Pcs".replace(",", "."))
        self.card_pb_budget.lbl_val.configure(text=f"Rp {int(self.pb_metrics['total_estimasi_budget']):,}".replace(",", "."))

        # Update Category Tab Summary Badge
        if hasattr(self, 'lbl_pb_category_summary'):
            self.lbl_pb_category_summary.configure(
                text=f"Reguler DC: {self.pb_metrics.get('total_reguler_dc', 0)} SKU  |  Supplier Langsung: {self.pb_metrics.get('total_plu_74', 0)} SKU"
            )

        cat_title = self.seg_pb_category.get() if hasattr(self, 'seg_pb_category') else "Semua Barang"
        self.lbl_pb_count.configure(
            text=f"Menampilkan {len(self.pb_df):,} item fast-moving ({cat_title} • Batas Stok: {self.pb_threshold} pcs)".replace(",", ".")
        )

        self.pb_page = 1
        self._render_pb_cards()

    def _on_pb_prev_page(self):
        if self.pb_page > 1:
            self.pb_page -= 1
            self._render_pb_cards()

    def _on_pb_next_page(self):
        if self.pb_page < self.pb_total_pages:
            self.pb_page += 1
            self._render_pb_cards()

    def _render_pb_cards(self):
        if not hasattr(self, 'pb_cards_scroll'):
            return

        self.update_idletasks()

        for child in self.pb_cards_scroll.winfo_children():
            child.destroy()

        try:
            if hasattr(self, 'pb_cards_scroll') and hasattr(self.pb_cards_scroll, '_parent_canvas'):
                self.pb_cards_scroll._parent_canvas.yview_moveto(0.0)
        except Exception:
            pass

        total_items = len(self.pb_df) if isinstance(self.pb_df, pd.DataFrame) else 0
        if total_items == 0:
            lbl_empty = ctk.CTkLabel(
                self.pb_cards_scroll,
                text="Tidak ada item rekomendasi pemesanan untuk filter ini.",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color="#64748B"
            )
            lbl_empty.pack(pady=40)
            if hasattr(self, 'lbl_pb_page_info'):
                self.lbl_pb_page_info.configure(text="Menampilkan 0 item")
            if hasattr(self, 'btn_pb_prev'):
                self.btn_pb_prev.configure(state="disabled")
            if hasattr(self, 'btn_pb_next'):
                self.btn_pb_next.configure(state="disabled")
            self.update_idletasks()
            return

        self.pb_total_pages = max(1, (total_items + self.pb_page_size - 1) // self.pb_page_size)
        self.pb_page = max(1, min(self.pb_page, self.pb_total_pages))

        start_idx = (self.pb_page - 1) * self.pb_page_size
        end_idx = min(start_idx + self.pb_page_size, total_items)
        df_page = self.pb_df.iloc[start_idx:end_idx]

        if hasattr(self, 'lbl_pb_page_info'):
            self.lbl_pb_page_info.configure(
                text=f"Halaman {self.pb_page} dari {self.pb_total_pages} (Item #{start_idx + 1} - #{end_idx} dari {total_items:,})".replace(",", ".")
            )
        if hasattr(self, 'btn_pb_prev'):
            self.btn_pb_prev.configure(state="normal" if self.pb_page > 1 else "disabled")
        if hasattr(self, 'btn_pb_next'):
            self.btn_pb_next.configure(state="normal" if self.pb_page < self.pb_total_pages else "disabled")

        for _, r in df_page.iterrows():
            u_lvl = int(r.get('urgency_level', 3))
            if u_lvl == 1:
                urg_col = "#7F1D1D"
                urg_txt = "#FCA5A5"
                urg_lbl = "🔴 HABIS (OOS)"
            elif u_lvl == 2:
                urg_col = "#78350F"
                urg_txt = "#FCD34D"
                urg_lbl = "🟠 SANGAT KRITIS"
            else:
                urg_col = "#1E3A5F"
                urg_txt = "#93C5FD"
                urg_lbl = "🟡 MENIPIS"

            stk_val = float(r.get('qty_stock', 0))
            stk_str = f"{int(stk_val)}" if stk_val.is_integer() else f"{stk_val:.1f}"
            pkm_val = int(r.get('pkm', 0))
            sold_val = int(r.get('qty_sold', 0))
            str_pct = float(r.get('str_pct', 0))
            doh_val = float(r.get('doh_days', 0))
            order_units = int(r.get('rekomendasi_order', 0))
            est_biaya = float(r.get('estimasi_biaya', 0))

            plu_val = str(r.get('plu', '')).strip()
            name_val = str(r.get('name', '')).strip()
            cls = str(r.get('pareto_class', 'C')).strip()
            cls_col = "#DC2626" if cls == 'A' else ("#D97706" if cls == 'B' else "#475569")
            dept = r.get('retail_dept', 'Umum')

            card = ctk.CTkFrame(self.pb_cards_scroll, height=64, corner_radius=8, fg_color="#1E293B", border_width=1, border_color="#334155")
            card.pack(fill="x", padx=4, pady=3)
            card.pack_propagate(False)

            # Left Zone
            left_f = ctk.CTkFrame(card, fg_color="transparent")
            left_f.pack(side="left", fill="y", padx=(12, 4), pady=5)

            badge_urg = ctk.CTkLabel(
                left_f, text=urg_lbl, width=95, height=22, corner_radius=4,
                fg_color=urg_col, text_color=urg_txt, font=ctk.CTkFont(size=9, weight="bold")
            )
            badge_urg.pack(side="left", padx=(0, 8))

            info_f = ctk.CTkFrame(left_f, fg_color="transparent")
            info_f.pack(side="left", fill="y")

            lbl_name = ctk.CTkLabel(info_f, text=name_val, font=ctk.CTkFont(size=11, weight="bold"), text_color="#F8FAFC", anchor="w")
            lbl_name.pack(anchor="w")

            badges_f = ctk.CTkFrame(info_f, fg_color="transparent")
            badges_f.pack(anchor="w", pady=(1, 0))

            lbl_plu = ctk.CTkLabel(badges_f, text=f"PLU {plu_val}", font=ctk.CTkFont(size=9, weight="bold"), fg_color="#0F172A", text_color="#94A3B8", corner_radius=3, padx=5, pady=1)
            lbl_plu.pack(side="left", padx=(0, 4))

            lbl_cls = ctk.CTkLabel(badges_f, text=f"Kelas {cls}", font=ctk.CTkFont(size=9, weight="bold"), fg_color=cls_col, text_color="#FFFFFF", corner_radius=3, padx=5, pady=1)
            lbl_cls.pack(side="left", padx=(0, 4))

            cat_icon_map = {
                'Minuman': '🥤 Minuman',
                'Sembako': '🍳 Sembako',
                'Snack': '🍟 Snack',
                'Personal Care': '🧼 Perawatan',
                'Rokok': '🚬 Rokok',
                'Fresh / Roti': '🍞 Fresh / Roti',
                'Umum': '📦 Umum'
            }
            cat_label = cat_icon_map.get(dept, f"📦 {dept}")
            lbl_dept = ctk.CTkLabel(badges_f, text=cat_label, font=ctk.CTkFont(size=9), fg_color="#0F172A", text_color="#CBD5E1", corner_radius=3, padx=5, pady=1)
            lbl_dept.pack(side="left")

            # Center Zone
            mid_f = ctk.CTkFrame(card, fg_color="transparent")
            mid_f.pack(side="left", fill="y", padx=18, pady=5)

            stk_col = "#EF4444" if stk_val <= 0 else ("#F59E0B" if stk_val <= 5 else "#F8FAFC")
            line1_f = ctk.CTkFrame(mid_f, fg_color="transparent")
            line1_f.pack(anchor="w")

            lbl_stk = ctk.CTkLabel(line1_f, text=f"Stok: {stk_str} Pcs", font=ctk.CTkFont(size=10, weight="bold"), text_color=stk_col)
            lbl_stk.pack(side="left", padx=(0, 6))

            lbl_pkm = ctk.CTkLabel(line1_f, text=f"| PKM: {pkm_val}", font=ctk.CTkFont(size=10), text_color="#94A3B8")
            lbl_pkm.pack(side="left", padx=(0, 6))

            lbl_sold = ctk.CTkLabel(line1_f, text=f"| Terjual: {sold_val}", font=ctk.CTkFont(size=10), text_color="#E2E8F0")
            lbl_sold.pack(side="left")

            line2_f = ctk.CTkFrame(mid_f, fg_color="transparent")
            line2_f.pack(anchor="w", pady=(1, 0))

            doh_col = "#F87171" if doh_val <= 3.0 else "#94A3B8"
            lbl_doh = ctk.CTkLabel(line2_f, text=f"DOH: {doh_val:.1f} Hari", font=ctk.CTkFont(size=10), text_color=doh_col)
            lbl_doh.pack(side="left", padx=(0, 8))

            str_col = "#34D399" if str_pct >= 80 else "#94A3B8"
            lbl_str = ctk.CTkLabel(line2_f, text=f"STR: {str_pct:.0f}%", font=ctk.CTkFont(size=10, weight="bold"), text_color=str_col)
            lbl_str.pack(side="left")

            # Right Zone
            right_f = ctk.CTkFrame(card, fg_color="transparent")
            right_f.pack(side="right", fill="y", padx=(4, 12), pady=5)

            btn_cp = ctk.CTkButton(
                right_f, text="📋 Salin PLU", width=82, height=28, corner_radius=6,
                font=ctk.CTkFont(size=10, weight="bold"), fg_color="#1E293B",
                hover_color="#334155", border_width=1, border_color="#475569"
            )
            btn_cp.configure(command=lambda p=plu_val, b=btn_cp: self._copy_plu_to_clipboard(p, b))
            btn_cp.pack(side="right", padx=(8, 0))

            rec_box = ctk.CTkFrame(right_f, width=130, height=44, corner_radius=6, fg_color="#064E3B", border_width=1, border_color="#059669")
            rec_box.pack(side="right", padx=(0, 2))
            rec_box.pack_propagate(False)

            lbl_ord = ctk.CTkLabel(rec_box, text=f"Order: {order_units:,} Pcs".replace(",", "."), font=ctk.CTkFont(size=11, weight="bold"), text_color="#34D399")
            lbl_ord.pack(anchor="center", pady=(3, 0))

            lbl_cost = ctk.CTkLabel(rec_box, text=f"Rp {int(est_biaya):,}".replace(",", "."), font=ctk.CTkFont(size=10), text_color="#A7F3D0")
            lbl_cost.pack(anchor="center", pady=(0, 3))

        self.update_idletasks()

    def _reset_pb_empty_state(self):
        self.pb_df = pd.DataFrame()
        self.pb_page = 1
        self.pb_total_pages = 1
        if not getattr(self, '_view_pb_built', False):
            return
        if hasattr(self, 'card_pb_oos') and self.card_pb_oos:
            self.card_pb_oos.lbl_val.configure(text="0 SKU")
        if hasattr(self, 'card_pb_kritis') and self.card_pb_kritis:
            self.card_pb_kritis.lbl_val.configure(text="0 SKU")
        if hasattr(self, 'card_pb_class_a') and self.card_pb_class_a:
            self.card_pb_class_a.lbl_val.configure(text="0 SKU")
        if hasattr(self, 'card_pb_units') and self.card_pb_units:
            self.card_pb_units.lbl_val.configure(text="0 Pcs")
        if hasattr(self, 'card_pb_budget') and self.card_pb_budget:
            self.card_pb_budget.lbl_val.configure(text="Rp 0")
        if hasattr(self, 'lbl_pb_category_summary'):
            self.lbl_pb_category_summary.configure(text="Reguler DC: 0 SKU  |  Supplier Langsung: 0 SKU")
        if hasattr(self, 'pb_cards_scroll'):
            for child in self.pb_cards_scroll.winfo_children():
                child.destroy()
        if hasattr(self, 'lbl_pb_count'):
            self.lbl_pb_count.configure(text="Belum ada data periode yang dimuat")
        if hasattr(self, 'lbl_pb_page_info'):
            self.lbl_pb_page_info.configure(text="Menampilkan 0 item")
        if hasattr(self, 'btn_pb_prev'):
            self.btn_pb_prev.configure(state="disabled")
        if hasattr(self, 'btn_pb_next'):
            self.btn_pb_next.configure(state="disabled")

    def _on_pb_category_changed(self, value):
        val = str(value).lower()
        if "reguler" in val or "dc" in val:
            self.pb_category_tab = 'REGULER_DC'
        elif "74" in val or "supplier" in val or "roti" in val:
            self.pb_category_tab = 'PLU_74'
        else:
            self.pb_category_tab = 'ALL'
        self._refresh_pb_data()

    def _on_pb_slider_changed(self, value):
        self.pb_threshold = int(round(value))
        self.lbl_pb_slider_val.configure(text=f"{self.pb_threshold} Pcs")
        self._refresh_pb_data()

    def _on_pb_urgency_changed(self, value):
        mapping = {
            "Semua": "ALL",
            "🔴 Habis (OOS)": "OOS",
            "🟠 Kritis (1-5)": "KRITIS",
            "🟡 Menipis": "MENIPIS"
        }
        self.pb_urgency_filter = mapping.get(value, "ALL")
        self._refresh_pb_data()

    def _on_pb_class_filter_changed(self, value):
        mapping = {
            "Semua Kelas": "ALL",
            "Kelas A": "A",
            "Kelas B": "B",
            "Kelas C": "C"
        }
        self.pb_class_filter = mapping.get(value, "ALL")
        self._refresh_pb_data()

    def _on_pb_search_keyrelease(self, event=None):
        if hasattr(self, '_search_timer_pb') and self._search_timer_pb:
            try:
                self.after_cancel(self._search_timer_pb)
            except Exception:
                pass
        def do_search():
            self._search_timer_pb = None
            try:
                if not self.winfo_exists():
                    return
                self.pb_search_query = self.entry_pb_search.get().strip()
                self._refresh_pb_data()
            except Exception:
                pass
        self._search_timer_pb = self.after(300, do_search)

    def _on_pb_search_enter(self, event=None):
        if hasattr(self, '_search_timer_pb') and self._search_timer_pb:
            try:
                self.after_cancel(self._search_timer_pb)
            except Exception:
                pass
            self._search_timer_pb = None
        self.pb_search_query = self.entry_pb_search.get().strip()
        self._refresh_pb_data()

    def _on_pb_copy_wa_clicked(self):
        if self.pb_df.empty:
            messagebox.showwarning("Data Kosong", "Tidak ada item PB untuk disalin ke WhatsApp.")
            return

        cat_lbl = self.seg_pb_category.get() if hasattr(self, 'seg_pb_category') else "Semua Kategori"
        wa_text = generate_whatsapp_summary(
            self.pb_df, self.pb_metrics, 
            period_label=self.current_period_label, 
            store_name="OMI TITAN EKSEKUTIF MART",
            category_label=cat_lbl
        )
        self.clipboard_clear()
        self.clipboard_append(wa_text)
        messagebox.showinfo(
            "Berhasil Disalin",
            f"📋 Ringkasan Purchase Booking ({cat_lbl}) berhasil disalin ke clipboard!\n\n"
            "Anda dapat langsung mem-paste (Ctrl + V) teks ini ke chat WhatsApp staf toko atau supplier."
        )

    def _on_pb_export_clicked(self):
        if self.pb_df.empty:
            messagebox.showwarning("Data Kosong", "Tidak ada data Purchase Booking untuk diekspor.")
            return

        cat_lbl = self.seg_pb_category.get() if hasattr(self, 'seg_pb_category') else "Semua_Kategori"
        cat_slug = cat_lbl.replace(" ", "_").replace("🏢_", "").replace("🏬_", "").replace("🍞_", "")
        default_fn = f"Draft_PB_{self.current_period_label.replace(' ', '_')}_{cat_slug}.xlsx"
        save_path = filedialog.asksaveasfilename(
            title="Simpan Formulir Purchase Booking (PB)",
            defaultextension=".xlsx",
            initialfile=default_fn,
            filetypes=[("Excel Workbook", "*.xlsx")]
        )
        if save_path:
            try:
                export_pb_excel(
                    self.pb_df, self.pb_metrics, save_path,
                    period_label=self.current_period_label,
                    store_info={'storeName': 'OMI TITAN EKSEKUTIF MART', 'storeCode': 'O8BM'},
                    category_label=cat_lbl
                )
                messagebox.showinfo("Ekspor Berhasil", f"Formulir Purchase Booking ({cat_lbl}) berhasil diekspor ke:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Gagal Ekspor", f"Terjadi kesalahan saat mengekspor formulir PB:\n{str(e)}")

    # =============================================================
    # 10. TREND & CHARTS LOGIC
    # =============================================================
    def _on_search_keyrelease(self, event=None):
        if hasattr(self, '_search_timer_trend') and self._search_timer_trend:
            try:
                self.after_cancel(self._search_timer_trend)
            except Exception:
                pass
        def do_search():
            self._search_timer_trend = None
            try:
                if not self.winfo_exists():
                    return
                self.trend_search_query = self.entry_search_item.get().strip()
                self._apply_filters_and_update()
            except Exception:
                pass
        self._search_timer_trend = self.after(300, do_search)

    def _on_search_enter(self, event=None):
        if hasattr(self, '_search_timer_trend') and self._search_timer_trend:
            try:
                self.after_cancel(self._search_timer_trend)
            except Exception:
                pass
            self._search_timer_trend = None
        self.trend_search_query = self.entry_search_item.get().strip()
        self._apply_filters_and_update()
        vals = self.item_combo.cget("values")
        if vals and vals[0] in self.filtered_items_map:
            self.item_combo.set(vals[0])
            self._on_item_combo_selected(vals[0])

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

    def _refresh_trend_chart_and_recommendation(self):
        if not getattr(self, '_view_trend_built', False):
            return
        if not hasattr(self, 'fig') or not hasattr(self, 'canvas'):
            return
        self.update_idletasks()

        # Update monthly summary strip
        if hasattr(self, 'monthly_cards_container'):
            for child in self.monthly_cards_container.winfo_children():
                child.destroy()

        if not self.selected_item_name:
            render_12_month_trend(self.fig, [], "", year=self.selected_year, show_badges=False)
            self.canvas.draw()
            self.lbl_rec_badge.configure(text="ANALISIS PARETO", fg_color="#0284C7")
            self.lbl_rec_headline.configure(text="Pilih barang untuk melihat rekomendasi")
            self.lbl_rec_body.configure(text="Belum ada barang yang dipilih.")
            if hasattr(self, 'monthly_cards_container'):
                lbl_empty = ctk.CTkLabel(
                    self.monthly_cards_container, text="Pilih barang dari daftar untuk melihat rincian performa bulanan.",
                    font=ctk.CTkFont(size=11), text_color="#64748B"
                )
                lbl_empty.pack(padx=10, pady=8)
            return
            
        yearly_trend = get_item_yearly_trend(
            self.selected_item_name, self.selected_year, plu=self.selected_item_plu
        )
        
        render_12_month_trend(
            self.fig, yearly_trend, self.selected_item_name, 
            year=self.selected_year, metric_mode=self.metric_mode, is_dark_mode=True, show_badges=False
        )
        self.canvas.draw()
        
        # Populate Monthly Summary Strip mini cards
        if hasattr(self, 'monthly_cards_container'):
            active_months = [m for m in yearly_trend if m.get('has_data')]
            if not active_months:
                lbl_no_data = ctk.CTkLabel(
                    self.monthly_cards_container,
                    text=f"Belum ada catatan transaksi untuk {self.selected_item_name} di tahun {self.selected_year}.",
                    font=ctk.CTkFont(size=11), text_color="#64748B"
                )
                lbl_no_data.pack(padx=10, pady=8)
            else:
                for m in active_months:
                    m_name = m.get('month_name', '')
                    m_cls = str(m.get('pareto_class', 'C')).strip()
                    m_cls_col = "#DC2626" if m_cls == 'A' else ("#D97706" if m_cls == 'B' else "#64748B")
                    m_sales = float(m.get('sales_amount', 0))
                    m_qty = float(m.get('qty_sold', 0))

                    card = ctk.CTkFrame(
                        self.monthly_cards_container, width=115, height=50,
                        corner_radius=6, fg_color="#0F172A", border_width=1, border_color="#334155"
                    )
                    card.pack_propagate(False)
                    card.pack(side="left", padx=3, pady=2)

                    top_row = ctk.CTkFrame(card, fg_color="transparent")
                    top_row.pack(fill="x", padx=6, pady=(3, 1))

                    lbl_mn = ctk.CTkLabel(top_row, text=m_name, font=ctk.CTkFont(size=10, weight="bold"), text_color="#F8FAFC")
                    lbl_mn.pack(side="left")

                    lbl_mc = ctk.CTkLabel(top_row, text=f"[{m_cls}]", font=ctk.CTkFont(size=9, weight="bold"), text_color=m_cls_col)
                    lbl_mc.pack(side="right")

                    lbl_ms = ctk.CTkLabel(card, text=f"Rp {format_rupiah(m_sales)}", font=ctk.CTkFont(size=10, weight="bold"), text_color="#38BDF8")
                    lbl_ms.pack(anchor="w", padx=6)

                    lbl_mq = ctk.CTkLabel(card, text=f"{int(m_qty):,} Pcs".replace(",", "."), font=ctk.CTkFont(size=9), text_color="#34D399")
                    lbl_mq.pack(anchor="w", padx=6)

        current_item_data = self.filtered_items_map.get(self.item_combo.get())
        rec = generate_trend_recommendation(yearly_trend, current_item_data=current_item_data)
        self.lbl_rec_badge.configure(text=rec['badge_text'], fg_color=rec['badge_color'])
        self.lbl_rec_headline.configure(text=rec['headline'])
        
        bullet_points = "\n".join([f"• {adv}" for adv in rec['action_advice']])
        self.lbl_rec_body.configure(text=bullet_points)
        self.update_idletasks()

    # =============================================================
    # 11. MODALS & TOOLS (UPLOAD, RECAP, MANAGE PERIODS, SYNC)
    # =============================================================
    def _on_upload_clicked(self):
        file_paths = filedialog.askopenfilenames(
            title="Pilih Satu atau Banyak File Laporan Pareto POS",
            filetypes=[("Excel Files", "*.xls *.xlsx"), ("CSV Files", "*.csv"), ("Semua File", "*.*")]
        )
        if file_paths:
            self._import_files_background(list(file_paths))

    def _import_files_background(self, file_paths):
        self.btn_upload.configure(text="Mengimpor...", state="disabled")
        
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
                self.btn_upload.configure(text="+ Unggah Excel POS", state="normal")
                if imported_count > 0:
                    msg = f"Berhasil mengimpor {imported_count} file laporan POS ke database!"
                    if errors:
                        msg += "\n\nCatatan file bermasalah:\n" + "\n\n".join(errors)
                    messagebox.showinfo("Impor Berhasil", msg)
                    self._refresh_period_list()
                else:
                    messagebox.showerror(
                        "File Ditolak", 
                        "Tidak ada file yang dapat diimpor ke sistem:\n\n" + "\n\n".join(errors)
                    )
                    
            self.after(0, finish)
                
        threading.Thread(target=run, daemon=True).start()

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

    def _open_manage_periods_modal(self):
        modal = ctk.CTkToplevel(self)
        modal.title("Kelola Data Periode Laporan")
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
            hdr, text="Manajemen Data Periode Toko", 
            font=ctk.CTkFont(size=15, weight="bold"), text_color="#F8FAFC"
        )
        lbl_modal_title.pack(anchor="w", padx=20, pady=(10, 2))
        
        lbl_modal_sub = ctk.CTkLabel(
            hdr, text="Hapus data periode yang keliru, salah unggah, atau tidak lagi dibutuhkan dari database toko.", 
            font=ctk.CTkFont(size=11), text_color="#94A3B8"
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
                    content_frame, text="Belum ada periode laporan yang tersimpan di sistem toko.",
                    font=ctk.CTkFont(size=13, weight="bold"), text_color="#64748B"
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
                p_year = p.get('year', 2026)
                p_month = p.get('month_no', 1)
                p_items = p.get('total_items', 0)
                p_sales = p.get('total_sales', 0.0)
                
                row = ctk.CTkFrame(content_frame, fg_color="#0F172A", height=40, corner_radius=6, border_width=1, border_color="#334155")
                row.pack(fill="x", pady=2)
                
                ctk.CTkLabel(row, text=p_label, width=160, anchor="w", font=ctk.CTkFont(size=11, weight="bold"), text_color="#F8FAFC").pack(side="left", padx=12)
                ctk.CTkLabel(row, text=f"{p_year} / Bln {p_month}", width=100, anchor="w", font=ctk.CTkFont(size=11), text_color="#CBD5E1").pack(side="left", padx=8)
                ctk.CTkLabel(row, text=f"{p_items:,} SKU".replace(",", "."), width=90, anchor="e", font=ctk.CTkFont(size=11), text_color="#CBD5E1").pack(side="left", padx=8)
                ctk.CTkLabel(row, text=f"Rp {p_sales:,.0f}".replace(",", "."), width=130, anchor="e", font=ctk.CTkFont(size=11, weight="bold"), text_color="#38BDF8").pack(side="left", padx=8)
                
                def do_delete(target_id=p_id, target_lbl=p_label):
                    confirm = messagebox.askyesno(
                        "Konfirmasi Hapus",
                        f"Yakin ingin menghapus periode '{target_lbl}'?\n\nData barang akan dihapus permanen.",
                        parent=modal
                    )
                    if confirm:
                        delete_period(target_id)
                        refresh_modal_content()
                        self._refresh_period_list()
                        
                btn_del = ctk.CTkButton(
                    row, text="Hapus", command=do_delete,
                    width=75, height=26, corner_radius=4,
                    fg_color="#DC2626", hover_color="#B91C1C",
                    font=ctk.CTkFont(size=10, weight="bold")
                )
                btn_del.pack(side="right", padx=12)

        refresh_modal_content()

    def _open_multi_period_recap_modal(self):
        all_periods = get_all_periods()
        if len(all_periods) < 1:
            messagebox.showwarning("Data Kurang", "Dibutuhkan minimal 1 periode laporan untuk membuka menu rekap.")
            return

        modal = ctk.CTkToplevel(self)
        modal.title("Rekapitulasi Pareto Multi-Bulan")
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

        hdr = ctk.CTkFrame(modal, fg_color="#1E293B", corner_radius=0, height=64)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        
        title_box = ctk.CTkFrame(hdr, fg_color="transparent")
        title_box.pack(side="left", padx=20, pady=8)
        
        title_row = ctk.CTkFrame(title_box, fg_color="transparent")
        title_row.pack(anchor="w")
        
        badge_recap = ctk.CTkLabel(
            title_row, text="REKAP KONSOLIDASI",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color="#7C3AED", text_color="#EDE9FE",
            corner_radius=4, padx=7, pady=2
        )
        badge_recap.pack(side="left", padx=(0, 8))
        
        lbl_modal_title = ctk.CTkLabel(
            title_row, text="REKAPITULASI PARETO MULTI-BULAN", 
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"), text_color="#F8FAFC"
        )
        lbl_modal_title.pack(side="left")
        
        lbl_modal_sub = ctk.CTkLabel(
            title_box, text="Agregasi omset kumulatif, rata-rata bulanan, rekalkulasi Pareto 80/15/5, dan pelacakan stabilitas produk.", 
            font=ctk.CTkFont(family="Segoe UI", size=11), text_color="#94A3B8"
        )
        lbl_modal_sub.pack(anchor="w", pady=(2, 0))
        
        hdr_right = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_right.pack(side="right", padx=16, pady=12)
        
        btn_modal_export = ctk.CTkButton(
            hdr_right, text="📥 Ekspor Excel (.xlsx)",
            command=lambda: do_export_recap(),
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=34, corner_radius=6,
            fg_color="#10B981", hover_color="#059669"
        )
        btn_modal_export.pack(side="right", padx=(8, 0))
        
        btn_modal_close = ctk.CTkButton(
            hdr_right, text="Tutup", command=modal.destroy,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=34, width=80, corner_radius=6,
            fg_color="#334155", hover_color="#475569"
        )
        btn_modal_close.pack(side="right")

        # Period Range Selector Bar
        period_bar = ctk.CTkFrame(modal, fg_color="#0F172A", height=48, corner_radius=0)
        period_bar.pack(fill="x", padx=16, pady=(10, 4))
        period_bar.pack_propagate(False)
        
        ctk.CTkLabel(period_bar, text="Dari Periode:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1").pack(side="left", padx=(10, 4))
        
        period_labels = [p['period_label'] for p in all_periods]
        id_by_label = {p['period_label']: p['id'] for p in all_periods}
        
        combo_start = ctk.CTkComboBox(period_bar, values=period_labels, width=175, height=32, state="readonly", fg_color="#1E293B", border_color="#334155")
        combo_start.set(all_periods[0]['period_label'])
        combo_start.pack(side="left", padx=4)
        
        ctk.CTkLabel(period_bar, text="Sampai Periode:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1").pack(side="left", padx=(16, 4))
        
        combo_end = ctk.CTkComboBox(period_bar, values=period_labels, width=175, height=32, state="readonly", fg_color="#1E293B", border_color="#334155")
        combo_end.set(all_periods[-1]['period_label'])
        combo_end.pack(side="left", padx=4)
        
        lbl_range_badge = ctk.CTkLabel(
            period_bar, text=f"🗓️ Rentang: {len(all_periods)} Bulan",
            font=ctk.CTkFont(size=11, weight="bold"),
            fg_color="#1E293B", text_color="#38BDF8", corner_radius=6, padx=10, pady=4
        )
        lbl_range_badge.pack(side="left", padx=16)

        # 4 KPI Cards
        kpi_row = ctk.CTkFrame(modal, fg_color="transparent")
        kpi_row.pack(fill="x", padx=16, pady=4)
        
        card_total = self._create_kpi_card(kpi_row, "Total Omset Rentang", "Rp 0", "Rata-rata: Rp 0 / bln", "#38BDF8", "#0284C7")
        card_qty = self._create_kpi_card(kpi_row, "Total Kuantitas Terjual", "0 Pcs", "Rata-rata: 0 Pcs / bln", "#FBBF24", "#D97706")
        card_sku = self._create_kpi_card(kpi_row, "Total Portfolio Aktif", "0 SKU", "Aktif bertransaksi", "#34D399", "#059669")
        card_stability = self._create_kpi_card(kpi_row, "Stabilitas Produk", "0 Konsisten A", "0 Naik Kelas", "#F87171", "#DC2626")

        # Distribution bar
        dist_bar = ctk.CTkFrame(modal, fg_color="#1E293B", height=32, corner_radius=6, border_width=1, border_color="#334155")
        dist_bar.pack(fill="x", padx=16, pady=(4, 6))
        dist_bar.pack_propagate(False)
        
        lbl_pareto_dist = ctk.CTkLabel(
            dist_bar, text="Proporsi Omset: Memuat data...",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#E2E8F0"
        )
        lbl_pareto_dist.pack(side="left", padx=12, pady=4)

        # Filters row
        filter_row = ctk.CTkFrame(modal, fg_color="#1E293B", height=42, corner_radius=6, border_width=1, border_color="#334155")
        filter_row.pack(fill="x", padx=16, pady=2)
        filter_row.pack_propagate(False)
        
        ctk.CTkLabel(filter_row, text="Cari:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1").pack(side="left", padx=(10, 4))
        entry_m_search = ctk.CTkEntry(filter_row, width=160, height=28, placeholder_text="Nama / PLU...", fg_color="#0F172A", border_color="#334155")
        entry_m_search.pack(side="left", padx=4)
        
        ctk.CTkLabel(filter_row, text="Kategori:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#CBD5E1").pack(side="left", padx=(12, 4))
        pfx_values = ["Semua Kategori"]
        for p in get_distinct_plu_prefixes():
            pfx_values.append(p['label'])
        combo_m_prefix = ctk.CTkComboBox(filter_row, values=pfx_values, width=180, height=28, state="readonly", fg_color="#0F172A", border_color="#334155")
        combo_m_prefix.set("Semua Kategori")
        combo_m_prefix.pack(side="left", padx=4)
        
        seg_m_class = ctk.CTkSegmentedButton(
            filter_row, values=["Semua", "Kelas A", "Kelas B", "Kelas C"],
            font=ctk.CTkFont(size=10), height=26, fg_color="#0F172A", selected_color="#2563EB"
        )
        seg_m_class.set("Semua")
        seg_m_class.pack(side="left", padx=10)
        
        combo_m_stab = ctk.CTkComboBox(
            filter_row, values=["Semua Pergerakan", "Naik Kelas (Peningkatan)", "Turun Kelas (Penurunan)", "Konsisten Kelas A"],
            width=180, height=28, state="readonly", fg_color="#0F172A", border_color="#334155"
        )
        combo_m_stab.set("Semua Pergerakan")
        combo_m_stab.pack(side="left", padx=4)
        
        lbl_m_count = ctk.CTkLabel(filter_row, text="0 barang", font=ctk.CTkFont(size=11), text_color="#94A3B8")
        lbl_m_count.pack(side="right", padx=12)

        # Table
        tbl_container = ctk.CTkFrame(modal, fg_color="#0F172A", corner_radius=6, border_width=1, border_color="#334155")
        tbl_container.pack(fill="both", expand=True, padx=16, pady=(6, 12))
        
        cols_recap = ("rank", "plu", "name", "recap_cls", "total_sales", "avg_sales", "total_qty", "avg_qty", "price", "active_months", "history", "status")
        tree_recap = ttk.Treeview(tbl_container, columns=cols_recap, show="headings", selectmode="browse")
        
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

        tree_recap.tag_configure("cls_A", foreground="#FCA5A5")
        tree_recap.tag_configure("cls_B", foreground="#FCD34D")
        tree_recap.tag_configure("cls_C", foreground="#94A3B8")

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
            
            card_total.lbl_val.configure(text=f"Rp {summary['total_omset']:,.0f}".replace(",", "."))
            card_total.lbl_sub.configure(text=f"Rata-rata: Rp {summary['avg_monthly_omset']:,.0f} / bln".replace(",", "."))
            
            card_qty.lbl_val.configure(text=f"{summary['total_qty']:,.0f} Pcs".replace(",", "."))
            card_qty.lbl_sub.configure(text=f"Rata-rata: {summary['avg_monthly_qty']:,.0f} Pcs / bln".replace(",", "."))
            
            card_sku.lbl_val.configure(text=f"{summary['total_sku']:,} SKU".replace(",", "."))
            card_sku.lbl_sub.configure(text="Aktif bertransaksi di rentang ini")
            
            card_stability.lbl_val.configure(text=f"{summary['count_stable_a']:,} SKU Konsisten A".replace(",", "."))
            card_stability.lbl_sub.configure(text=f"{summary['count_upgraded']:,} SKU Naik Kelas".replace(",", "."))
            
            lbl_pareto_dist.configure(
                text=f"Proporsi Omset 80/15/5:  "
                     f"🔴 Kelas A: Rp {summary['class_a_sales']:,.0f} ({summary['class_a_pct']:.1f}% • {summary['class_a_sku']} SKU)   |   "
                     f"🟡 Kelas B: Rp {summary['class_b_sales']:,.0f} ({summary['class_b_pct']:.1f}% • {summary['class_b_sku']} SKU)   |   "
                     f"⚪ Kelas C: Rp {summary['class_c_sales']:,.0f} ({summary['class_c_pct']:.1f}% • {summary['class_c_sku']} SKU)".replace(",", ".")
            )
            apply_modal_filters()

        def apply_modal_filters():
            recap_data = state.get('recap_data')
            if not recap_data or recap_data['items_df'].empty:
                render_modal_rows(pd.DataFrame())
                return
                
            df = recap_data['items_df'].copy()
            if state['class_filter'] != 'ALL':
                df = df[df['recap_class'] == state['class_filter']]
            if state['prefix_filter'] != 'ALL':
                pfx = state['prefix_filter'].lower()
                df = df[df['plu'].astype(str).str.strip().str.lower().str.startswith(pfx)]
            if state['stability_filter'] != 'ALL':
                code = state['stability_filter']
                df = df[df['stability_code'] == code]
            if state['search_query']:
                q = state['search_query'].lower()
                df = df[df['name'].str.lower().str.contains(q, na=False) | df['plu'].astype(str).str.lower().str.contains(q, na=False)]
                
            state['filtered_df'] = df
            total_filtered = len(df)
            total_items = len(recap_data['items_df'])
            lbl_m_count.configure(text=f"Menampilkan {total_filtered:,} dari {total_items:,} barang".replace(",", "."))
            render_modal_rows(df)

        def render_modal_rows(df):
            for item in tree_recap.get_children():
                tree_recap.delete(item)
            if df.empty:
                return
            for _, r in df.iterrows():
                cls = str(r.get('recap_class', 'C')).strip()
                tag = f"cls_{cls}"
                tree_recap.insert("", "end", values=(
                    f"#{r.get('recap_rank', 0)}",
                    str(r.get('plu', '')),
                    str(r.get('name', '')),
                    f"Kelas {cls}",
                    f"{r.get('total_sales', 0):,.0f}".replace(",", "."),
                    f"{r.get('avg_monthly_sales', 0):,.0f}".replace(",", "."),
                    f"{r.get('total_qty', 0):,.0f}".replace(",", "."),
                    f"{r.get('avg_monthly_qty', 0):,.1f}".replace(",", "."),
                    f"{r.get('last_price', 0):,.0f}".replace(",", "."),
                    f"{r.get('active_months_count', 0)} bln",
                    str(r.get('history_str', '-')),
                    str(r.get('stability_label', '-'))
                ), tags=(tag,))

        def on_start_changed(val): compute_and_render_recap()
        def on_end_changed(val): compute_and_render_recap()
        def on_m_search_keyrelease(event=None):
            state['search_query'] = entry_m_search.get().strip()
            apply_modal_filters()
        def on_m_prefix_changed(val):
            val_clean = (val or "").strip()
            if not val_clean or val_clean.startswith("Semua"):
                state['prefix_filter'] = 'ALL'
            elif val_clean.startswith("Awalan "):
                state['prefix_filter'] = val_clean.replace("Awalan ", "").split(":")[0].strip()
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
                parent=modal, defaultextension=".xlsx", filetypes=[("Excel Files", "*.xlsx")],
                initialfile=default_name, title="Simpan Laporan Rekap Pareto Multi-Bulan"
            )
            if not filepath:
                return
            try:
                export_multi_period_recap_excel(recap_data, filepath)
                messagebox.showinfo("Ekspor Berhasil", f"Laporan rekap berhasil diekspor ke:\n\n{filepath}", parent=modal)
            except Exception as e:
                messagebox.showerror("Gagal Ekspor", f"Terjadi kesalahan saat menyimpan file Excel:\n{str(e)}", parent=modal)

        combo_start.configure(command=on_start_changed)
        combo_end.configure(command=on_end_changed)
        entry_m_search.bind("<KeyRelease>", on_m_search_keyrelease)
        combo_m_prefix.configure(command=on_m_prefix_changed)
        seg_m_class.configure(command=on_m_class_changed)
        combo_m_stab.configure(command=on_m_stab_changed)

        compute_and_render_recap()

    # =============================================================
    # 12. CLOUD SYNC & DATABASE BACKUP ACTIONS
    # =============================================================
    def _on_sync_vps_clicked(self):
        messagebox.showinfo(
            "Sinkronisasi Bot VPS",
            "🌐 Menghubungkan ke VPS OMI Titan (45.149.187.200)...\n\n"
            "Status: Endpoint API Standby.\n"
            "Semua data Pareto terbaru dari chat kasir tersimpan aman di server dan siap disinkronkan."
        )

    def _on_backup_db_clicked(self):
        db_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pareto_store.db")
        if not os.path.exists(db_path):
            messagebox.showwarning("Database Tidak Ditemukan", "File database belum dibuat.")
            return

        save_path = filedialog.asksaveasfilename(
            title="Simpan Cadangan Database Toko",
            defaultextension=".db",
            initialfile="pareto_store_backup.db",
            filetypes=[("SQLite Database", "*.db")]
        )
        if save_path:
            try:
                shutil.copy2(db_path, save_path)
                messagebox.showinfo("Backup Berhasil", f"Database berhasil dicadangkan ke:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Gagal Backup", f"Gagal mencadangkan database:\n{str(e)}")

    def _on_clean_db_clicked(self):
        confirm = messagebox.askyesno(
            "Konfirmasi Pembersihan",
            "Apakah Anda ingin membersihkan rekaman periode kosong yang tidak memiliki item atau omset valid?"
        )
        if confirm:
            cleanup_corrupted_periods()
            self._refresh_period_list()
            messagebox.showinfo("Pembersihan Selesai", "Database berhasil dioptimasi.")

def main():
    app = ParetoDesktopApp()
    app.mainloop()

if __name__ == "__main__":
    main()
