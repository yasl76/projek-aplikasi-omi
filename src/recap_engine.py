import os
import numpy as np
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from src.database import (
    get_connection, get_all_periods, PREFIX_CATEGORY_MAP, get_prefix_category_label,
    clean_plu_raw, normalize_plu, get_custom_product_categories_map, get_modis_placements_map,
    get_lpp_snapshot_items_map
)
from src.category_engine import classify_product

def calculate_multi_period_recap(period_ids):
    """
    Mengakumulasikan transaksi dari sekumpulan period_id yang dipilih,
    menghitung rata-rata penjualan bulanan, menjalankan rekalkulasi Pareto Konsolidasi 80/15/5,
    dan menganalisis stabilitas/pergerakan kelas tiap produk.
    """
    if not period_ids:
        return {
            'items_df': pd.DataFrame(),
            'periods': [],
            'summary': {
                'total_omset': 0.0,
                'total_sales': 0.0,
                'total_qty': 0.0,
                'num_periods': 0,
                'avg_monthly_omset': 0.0,
                'avg_monthly_sales': 0.0,
                'avg_monthly_qty': 0.0,
                'total_sku': 0,
                'class_a_sales': 0.0, 'class_a_pct': 0.0, 'class_a_sku': 0, 'class_a_sku_pct': 0.0,
                'class_b_sales': 0.0, 'class_b_pct': 0.0, 'class_b_sku': 0, 'class_b_sku_pct': 0.0,
                'class_c_sales': 0.0, 'class_c_pct': 0.0, 'class_c_sku': 0, 'class_c_sku_pct': 0.0,
                'count_stable_a': 0,
                'stable_a_sku': 0,
                'count_upgraded': 0,
                'upgraded_sku': 0,
                'count_downgraded': 0,
                'downgraded_sku': 0
            }
        }

    conn = get_connection()
    try:
        cursor = conn.cursor()
        
        # 1. Ambil info metadata periode terpilih dengan urutan kronologis
        p_placeholders = ','.join(['?'] * len(period_ids))
        cursor.execute(f'''
            SELECT id, period_label, year, month_no, total_items, total_sales, store_name
            FROM periods 
            WHERE id IN ({p_placeholders})
            ORDER BY year ASC, month_no ASC, id ASC
        ''', tuple(period_ids))
        periods = [dict(r) for r in cursor.fetchall()]
        
        if not periods:
            return calculate_multi_period_recap([])

        prev_p_sales = None
        for p_item in periods:
            p_sales = float(p_item.get('total_sales') or 0.0)
            p_item['total_sales'] = p_sales
            p_item['total_items'] = int(p_item.get('total_items') or 0)
            if prev_p_sales is not None and prev_p_sales > 0:
                p_item['growth_pct'] = round(((p_sales - prev_p_sales) / prev_p_sales) * 100.0, 1)
            else:
                p_item['growth_pct'] = None
            prev_p_sales = p_sales
            
        num_periods = len(periods)
        sorted_period_ids = [p['id'] for p in periods]
        
        # 2. Ambil seluruh transaksi item pada periode terpilih
        query = f'''
            SELECT i.period_id, i.plu, i.name, i.qty_sold, i.unit_price, i.sales_amount, i.pareto_class,
                   p.period_label, p.year, p.month_no
            FROM items i
            JOIN periods p ON i.period_id = p.id
            WHERE i.period_id IN ({p_placeholders})
            ORDER BY p.year ASC, p.month_no ASC
        '''
        raw_df = pd.read_sql_query(query, conn, params=tuple(period_ids))
    finally:
        conn.close()
    
    if raw_df.empty:
        return calculate_multi_period_recap([])
        
    # Pastikan tipe data numerik
    raw_df['qty_sold'] = pd.to_numeric(raw_df['qty_sold'], errors='coerce').fillna(0.0)
    raw_df['sales_amount'] = pd.to_numeric(raw_df['sales_amount'], errors='coerce').fillna(0.0)
    raw_df['unit_price'] = pd.to_numeric(raw_df['unit_price'], errors='coerce').fillna(0.0)
    raw_df['plu'] = raw_df['plu'].astype(str).str.strip()
    raw_df['name'] = raw_df['name'].astype(str).str.strip()
    
    # 3. Kelompokkan per barang (berdasarkan plu_norm agar varian leading-zero tergabung rapi)
    custom_map = get_custom_product_categories_map()
    modis_map = get_modis_placements_map()
    lpp_map = get_lpp_snapshot_items_map()
    grouped = {}
    for _, row in raw_df.iterrows():
        plu_raw = clean_plu_raw(row['plu'])
        plu_key = normalize_plu(plu_raw) if plu_raw else str(row['plu']).strip()
        pid = row['period_id']
        cls = str(row['pareto_class']).strip()
        
        if plu_key not in grouped:
            grouped[plu_key] = {
                'plu': plu_raw or plu_key,
                'plu_norm': plu_key,
                'name': row['name'],
                'total_sales': 0.0,
                'total_qty': 0.0,
                'latest_unit_price': row['unit_price'],
                'latest_period_id': pid,
                'period_classes': {}, # {pid: cls}
                'active_months': 0
            }
            
        g = grouped[plu_key]
        if len(plu_raw) > len(str(g['plu'])):
            g['plu'] = plu_raw
        g['total_sales'] += float(row['sales_amount'])
        g['total_qty'] += float(row['qty_sold'])
        g['name'] = row['name'] # Ambil nama terbaru
        g['period_classes'][pid] = cls
        if float(row['sales_amount']) > 0 or float(row['qty_sold']) > 0:
            g['active_months'] += 1
        g['latest_unit_price'] = float(row['unit_price'])

    # 4. Susun list barang dan analisis stabilitas
    items_list = []
    for plu_key, g in grouped.items():
        plu = g['plu']
        plu_norm = g['plu_norm']
        total_sales = g['total_sales']
        total_qty = g['total_qty']
        avg_sales = total_sales / float(num_periods)
        avg_qty = total_qty / float(num_periods)
        
        # Urutkan riwayat kelas sesuai urutan bulan
        history_list = []
        for pid in sorted_period_ids:
            if pid in g['period_classes']:
                history_list.append(g['period_classes'][pid])
            else:
                history_list.append('-')
                
        # Analisis stabilitas / evolusi kelas
        active_classes = [c for c in history_list if c in ('A', 'B', 'C')]
        
        status_code = 'STABLE'
        status_label = 'Stabil'
        
        if len(active_classes) >= 1:
            first_c = active_classes[0]
            last_c = active_classes[-1]
            
            # Cek jika semua kelas sama
            if all(c == 'A' for c in active_classes):
                status_code = 'STABLE_A'
                status_label = 'Konsisten Kelas A'
            elif all(c == 'B' for c in active_classes):
                status_code = 'STABLE_B'
                status_label = 'Konsisten Kelas B'
            elif all(c == 'C' for c in active_classes):
                status_code = 'STABLE_C'
                status_label = 'Konsisten Kelas C'
            else:
                # Periksa apakah ada peningkatan atau penurunan
                # Nilai prioritas kelas: A=1, B=2, C=3
                class_ranks = {'A': 1, 'B': 2, 'C': 3}
                first_rank = class_ranks.get(first_c, 4)
                last_rank = class_ranks.get(last_c, 4)
                
                if last_rank < first_rank:
                    status_code = 'UP'
                    status_label = f"Naik Kelas ({first_c} \u2192 {last_c})"
                elif last_rank > first_rank:
                    status_code = 'DOWN'
                    status_label = f"Turun Kelas ({first_c} \u2192 {last_c})"
                else:
                    status_code = 'FLUCTUATING'
                    status_label = f"Fluktuatif ({first_c} \u2194 {last_c})"

        # Ekstrak 2 digit prefix PLU & klasifikasi departemen ritel (6-level: TTN -> Custom -> LPP -> MODIS -> Regex)
        plu_prefix = plu[:2] if len(plu) >= 2 else plu
        rack_entries = modis_map.get(plu_norm, [])
        lpp_it = lpp_map.get(plu_norm) if plu_norm else None
        div_code = str(lpp_it.get('divisi_code') or '') if lpp_it else ''
        rack_codes = [m['kode_modis'].upper() for m in rack_entries]
        loc_labels = [
            f"{m['kode_modis']} ({m['rack_short']}) \u2022 S{m['shelfing']}-U{m['urut']}"
            if m.get('rack_short') and m.get('rack_short') != m.get('kode_modis')
            else f"{m['kode_modis']} \u2022 S{m['shelfing']}-U{m['urut']}"
            for m in rack_entries
        ]
        primary_pill = ''
        if rack_entries:
            m0 = rack_entries[0]
            short0 = m0.get('rack_short') or m0.get('kode_modis') or ''
            primary_pill = f"{short0} \u2022 S{m0['shelfing']}-U{m0['urut']}"
        cat_info = classify_product(
            plu,
            g['name'],
            custom_map,
            divisi_code=div_code,
            modis_racks=rack_entries,
        )
        
        items_list.append({
            'plu': plu,
            'plu_norm': plu_norm,
            'name': g['name'],
            'plu_prefix': plu_prefix,
            'prefix_label': get_prefix_category_label(plu_prefix),
            'category_code': cat_info['category_code'],
            'category_label': cat_info['category_label'],
            'category_icon': cat_info['icon'],
            'department': cat_info['category_label'],
            'kode_modis': rack_entries[0]['kode_modis'] if rack_entries else '',
            'modis_racks': rack_codes,
            'modis_location': ' | '.join(loc_labels) if loc_labels else '',
            'modis_locations': loc_labels,
            'modis_primary_pill': primary_pill,
            'modis_extra_count': max(0, len(rack_entries) - 1),
            'has_modis': bool(rack_entries),
            'total_sales': total_sales,
            'avg_monthly_sales': avg_sales,
            'total_qty': total_qty,
            'avg_monthly_qty': avg_qty,
            'latest_unit_price': g['latest_unit_price'],
            'active_months': g['active_months'],
            'history_classes': history_list,
            'history_display': ' \u2192 '.join(history_list),
            'status_code': status_code,
            'status_label': status_label
        })

    items_df = pd.DataFrame(items_list)
    if items_df.empty:
        return calculate_multi_period_recap([])
        
    # 5. Hitung Pareto Konsolidasi berdasarkan total_sales
    items_df = items_df.sort_values(by=['total_sales', 'total_qty'], ascending=[False, False]).reset_index(drop=True)
    total_store_sales = float(items_df['total_sales'].sum())
    total_store_qty = float(items_df['total_qty'].sum())
    
    items_df['rank_no'] = range(1, len(items_df) + 1)
    
    if total_store_sales <= 0:
        items_df['cum_sales'] = 0.0
        items_df['cum_pct'] = 0.0
        items_df['pareto_class'] = 'C'
    else:
        items_df['cum_sales'] = items_df['total_sales'].cumsum()
        items_df['cum_pct'] = (items_df['cum_sales'] / total_store_sales) * 100.0
        
        prev_cum_pct = items_df['cum_pct'].shift(1).fillna(0.0)
        conditions = [
            (items_df['total_sales'] > 0) & (prev_cum_pct < 80.0),
            (items_df['total_sales'] > 0) & (prev_cum_pct < 95.0)
        ]
        items_df['pareto_class'] = np.select(conditions, ['A', 'B'], default='C')

    # 6. Hitung Summary Metrics
    df_a = items_df[items_df['pareto_class'] == 'A']
    df_b = items_df[items_df['pareto_class'] == 'B']
    df_c = items_df[items_df['pareto_class'] == 'C']
    
    sales_a = float(df_a['total_sales'].sum())
    sales_b = float(df_b['total_sales'].sum())
    sales_c = float(df_c['total_sales'].sum())
    
    total_sku = len(items_df)
    
    pct_a = (sales_a / total_store_sales * 100.0) if total_store_sales > 0 else 0
    pct_b = (sales_b / total_store_sales * 100.0) if total_store_sales > 0 else 0
    pct_c = (sales_c / total_store_sales * 100.0) if total_store_sales > 0 else 0
    
    sku_pct_a = (len(df_a) / total_sku * 100.0) if total_sku > 0 else 0
    sku_pct_b = (len(df_b) / total_sku * 100.0) if total_sku > 0 else 0
    sku_pct_c = (len(df_c) / total_sku * 100.0) if total_sku > 0 else 0
    
    count_stable_a = len(items_df[items_df['status_code'] == 'STABLE_A'])
    count_upgraded = len(items_df[items_df['status_code'] == 'UP'])
    count_downgraded = len(items_df[items_df['status_code'] == 'DOWN'])

    summary = {
        'total_omset': total_store_sales,
        'total_sales': total_store_sales,
        'total_qty': total_store_qty,
        'num_periods': num_periods,
        'avg_monthly_omset': total_store_sales / float(num_periods),
        'avg_monthly_sales': total_store_sales / float(num_periods),
        'avg_monthly_qty': total_store_qty / float(num_periods),
        'total_sku': total_sku,
        'class_a_sales': sales_a,
        'class_a_pct': pct_a,
        'class_a_sku': len(df_a),
        'class_a_sku_pct': sku_pct_a,
        'class_b_sales': sales_b,
        'class_b_pct': pct_b,
        'class_b_sku': len(df_b),
        'class_b_sku_pct': sku_pct_b,
        'class_c_sales': sales_c,
        'class_c_pct': pct_c,
        'class_c_sku': len(df_c),
        'class_c_sku_pct': sku_pct_c,
        'count_stable_a': count_stable_a,
        'stable_a_sku': count_stable_a,
        'count_upgraded': count_upgraded,
        'upgraded_sku': count_upgraded,
        'count_downgraded': count_downgraded,
        'downgraded_sku': count_downgraded
    }

    return {
        'items_df': items_df,
        'periods': periods,
        'summary': summary
    }

def export_multi_period_recap_excel(recap_data, output_path):
    """
    Mengekspor hasil analisis konsolidasi multi-bulan ke spreadsheet Excel (.xlsx)
    yang rapi dengan 2 sheet:
    - Sheet 1: Ringkasan Konsolidasi & KPI Rata-rata
    - Sheet 2: Detail Peringkat Pareto Konsolidasi
    """
    wb = openpyxl.Workbook()
    try:
        return _export_multi_period_recap_excel_impl(wb, recap_data, output_path)
    finally:
        wb.close()

def _export_multi_period_recap_excel_impl(wb, recap_data, output_path):
    # Sheet 1: Ringkasan
    ws_summary = wb.active
    ws_summary.title = "Ringkasan Konsolidasi"
    ws_summary.views.sheetView[0].showGridLines = True
    
    # Styling Palettes
    navy_dark = "0F172A"
    blue_header = "0369A1"
    purple_accent = "6D28D9"
    gray_sub = "475569"
    border_light = "CBD5E1"
    
    thin_border = Border(
        left=Side(style='thin', color=border_light),
        right=Side(style='thin', color=border_light),
        top=Side(style='thin', color=border_light),
        bottom=Side(style='thin', color=border_light)
    )
    
    title_font = Font(name="Segoe UI", size=15, bold=True, color="FFFFFF")
    sub_font = Font(name="Segoe UI", size=10, italic=True, color="E0F2FE")
    section_font = Font(name="Segoe UI", size=12, bold=True, color="0F172A")
    table_head_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    bold_cell_font = Font(name="Segoe UI", size=10, bold=True, color="0F172A")
    regular_font = Font(name="Segoe UI", size=10, color="1E293B")
    
    title_fill = PatternFill(start_color=blue_header, end_color=blue_header, fill_type="solid")
    sec_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    th_fill = PatternFill(start_color=navy_dark, end_color=navy_dark, fill_type="solid")
    
    fill_a = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    fill_b = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    fill_c = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    
    font_a = Font(name="Segoe UI", size=10, bold=True, color="991B1B")
    font_b = Font(name="Segoe UI", size=10, bold=True, color="92400E")
    font_c = Font(name="Segoe UI", size=10, bold=True, color="334155")
    
    periods = recap_data.get('periods', [])
    summary = recap_data.get('summary', {})
    items_df = recap_data.get('items_df', pd.DataFrame())
    
    p_labels = [p['period_label'] for p in periods]
    range_text = f"{p_labels[0]} s/d {p_labels[-1]} ({len(periods)} Bulan)" if p_labels else "-"
    
    # 1. HEADER BANNER
    ws_summary.merge_cells('A1:G2')
    hdr = ws_summary['A1']
    hdr.value = f"LAPORAN REKAPITULASI & KONSOLIDASI PARETO MULTI-BULAN\nTITAN EKSEKUTIF MART • RENTANG: {range_text.upper()}"
    hdr.font = title_font
    hdr.fill = title_fill
    hdr.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    
    # 2. KPI METRICS CARDS
    ws_summary['A4'] = "RINGKASAN METRIK KONSOLIDASI"
    ws_summary['A4'].font = section_font
    
    headers_kpi = ["Total Omset Konsolidasi", "Rata-rata Omset / Bulan", "Total Unit Terjual", "Rata-rata Unit / Bulan", "Total Portofolio SKU", "Konsisten Kelas A", "Produk Naik Kelas"]
    vals_kpi = [
        f"Rp {summary.get('total_sales', summary.get('total_omset', 0)):,.0f}".replace(",", "."),
        f"Rp {summary.get('avg_monthly_sales', summary.get('avg_monthly_omset', 0)):,.0f}".replace(",", "."),
        f"{summary.get('total_qty', 0):,.0f} Pcs".replace(",", "."),
        f"{summary.get('avg_monthly_qty', 0):,.0f} Pcs".replace(",", "."),
        f"{summary.get('total_sku', 0):,} SKU".replace(",", "."),
        f"{summary.get('stable_a_sku', summary.get('count_stable_a', 0)):,} SKU".replace(",", "."),
        f"{summary.get('upgraded_sku', summary.get('count_upgraded', 0)):,} SKU".replace(",", ".")
    ]
    
    for c_idx, (h, v) in enumerate(zip(headers_kpi, vals_kpi), start=1):
        cell_h = ws_summary.cell(row=5, column=c_idx, value=h)
        cell_h.font = Font(name="Segoe UI", size=9, bold=True, color="475569")
        cell_h.fill = sec_fill
        cell_h.alignment = Alignment(horizontal='center')
        cell_h.border = thin_border
        
        cell_v = ws_summary.cell(row=6, column=c_idx, value=v)
        cell_v.font = Font(name="Segoe UI", size=11, bold=True, color="0284C7" if c_idx <= 2 else "0F172A")
        cell_v.alignment = Alignment(horizontal='center')
        cell_v.border = thin_border

    # 3. PARETO BREAKDOWN TABLE (80 / 15 / 5)
    ws_summary['A8'] = "DISTRIBUSI KELAS PARETO KONSOLIDASI (80 / 15 / 5)"
    ws_summary['A8'].font = section_font
    
    pareto_headers = ["Kelas Pareto", "Definisi & Peran", "Kontribusi Omset (Rp)", "Porsi Omset (%)", "Jumlah SKU", "Porsi SKU (%)", "Rekomendasi Strategis"]
    for c_idx, h in enumerate(pareto_headers, start=1):
        c = ws_summary.cell(row=9, column=c_idx, value=h)
        c.font = table_head_font
        c.fill = th_fill
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border = thin_border
        
    pareto_rows = [
        ("Kelas A", "Produk Vital (80% Omset Toko)", summary.get('class_a_sales', 0), f"{summary.get('class_a_pct', 0):.1f}%", summary.get('class_a_sku', 0), f"{summary.get('class_a_sku_pct', 0):.1f}%", "Pertahankan ketersediaan stok 100%, hindari kehabisan stok, monitor pergerakan mingguan.", fill_a, font_a),
        ("Kelas B", "Produk Sekunder (15% Omset Toko)", summary.get('class_b_sales', 0), f"{summary.get('class_b_pct', 0):.1f}%", summary.get('class_b_sku', 0), f"{summary.get('class_b_sku_pct', 0):.1f}%", "Jaga persediaan moderat, dorong bundling atau display promosi agar berpotensi naik ke Kelas A.", fill_b, font_b),
        ("Kelas C", "Produk Pelengkap (5% Omset Toko)", summary.get('class_c_sales', 0), f"{summary.get('class_c_pct', 0):.1f}%", summary.get('class_c_sku', 0), f"{summary.get('class_c_sku_pct', 0):.1f}%", "Minimalisir modal tertahan, evaluasi barang slow moving, lakukan retur atau clearance sale.", fill_c, font_c),
    ]
    
    for r_offset, (cls, role, sales, s_pct, skus, sku_pct, strat, f_fill, f_font) in enumerate(pareto_rows, start=10):
        c1 = ws_summary.cell(row=r_offset, column=1, value=cls)
        c1.font = f_font
        c1.fill = f_fill
        c1.alignment = Alignment(horizontal='center')
        c1.border = thin_border
        
        c2 = ws_summary.cell(row=r_offset, column=2, value=role)
        c2.font = regular_font
        c2.border = thin_border
        
        c3 = ws_summary.cell(row=r_offset, column=3, value=sales)
        c3.number_format = '"Rp "#,##0'
        c3.font = bold_cell_font
        c3.alignment = Alignment(horizontal='right')
        c3.border = thin_border
        
        c4 = ws_summary.cell(row=r_offset, column=4, value=s_pct)
        c4.font = bold_cell_font
        c4.alignment = Alignment(horizontal='center')
        c4.border = thin_border
        
        c5 = ws_summary.cell(row=r_offset, column=5, value=skus)
        c5.font = regular_font
        c5.alignment = Alignment(horizontal='center')
        c5.border = thin_border
        
        c6 = ws_summary.cell(row=r_offset, column=6, value=sku_pct)
        c6.font = regular_font
        c6.alignment = Alignment(horizontal='center')
        c6.border = thin_border
        
        c7 = ws_summary.cell(row=r_offset, column=7, value=strat)
        c7.font = regular_font
        c7.border = thin_border

    # Baris Total
    tot_row = 13
    ws_summary.cell(row=tot_row, column=1, value="TOTAL PORTOFOLIO").font = bold_cell_font
    ws_summary.cell(row=tot_row, column=1).fill = sec_fill
    ws_summary.cell(row=tot_row, column=1).border = thin_border
    
    ws_summary.cell(row=tot_row, column=2, value="100% Seluruh Produk Terjual").font = regular_font
    ws_summary.cell(row=tot_row, column=2).fill = sec_fill
    ws_summary.cell(row=tot_row, column=2).border = thin_border
    
    c_tot_s = ws_summary.cell(row=tot_row, column=3, value=summary.get('total_sales', summary.get('total_omset', 0)))
    c_tot_s.number_format = '"Rp "#,##0'
    c_tot_s.font = Font(name="Segoe UI", size=10, bold=True, color="0369A1")
    c_tot_s.fill = sec_fill
    c_tot_s.alignment = Alignment(horizontal='right')
    c_tot_s.border = thin_border
    
    ws_summary.cell(row=tot_row, column=4, value="100.0%").font = bold_cell_font
    ws_summary.cell(row=tot_row, column=4).fill = sec_fill
    ws_summary.cell(row=tot_row, column=4).alignment = Alignment(horizontal='center')
    ws_summary.cell(row=tot_row, column=4).border = thin_border
    
    ws_summary.cell(row=tot_row, column=5, value=summary.get('total_sku', 0)).font = bold_cell_font
    ws_summary.cell(row=tot_row, column=5).fill = sec_fill
    ws_summary.cell(row=tot_row, column=5).alignment = Alignment(horizontal='center')
    ws_summary.cell(row=tot_row, column=5).border = thin_border
    
    ws_summary.cell(row=tot_row, column=6, value="100.0%").font = bold_cell_font
    ws_summary.cell(row=tot_row, column=6).fill = sec_fill
    ws_summary.cell(row=tot_row, column=6).alignment = Alignment(horizontal='center')
    ws_summary.cell(row=tot_row, column=6).border = thin_border
    
    ws_summary.cell(row=tot_row, column=7, value="Laporan diekspor secara otomatis dari Sistem Analisa Pareto Toko").font = regular_font
    ws_summary.cell(row=tot_row, column=7).fill = sec_fill
    ws_summary.cell(row=tot_row, column=7).border = thin_border

    # Atur lebar kolom sheet 1
    for col in ws_summary.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws_summary.column_dimensions[col_letter].width = max(max_len + 4, 15)
    ws_summary.column_dimensions['G'].width = 45

    # =========================================================================
    # Sheet 2: Detail Peringkat Konsolidasi
    # =========================================================================
    ws_detail = wb.create_sheet(title="Detail Peringkat Konsolidasi")
    ws_detail.views.sheetView[0].showGridLines = True
    
    # Kolom Dinamis berdasarkan jumlah periode
    month_headers = [f"Kelas ({p['period_label']})" for p in periods]
    detail_headers = [
        "Peringkat (#)", "Kode PLU", "Kategori PLU", "Nama Barang", "Departemen", "Kelas Rekap", 
        "Total Omset (Rp)", "Rata-rata Omset / Bln (Rp)", "Total Qty Terjual", "Rata-rata Qty / Bln", 
        "Harga Satuan Terakhir", "Bulan Aktif"
    ] + month_headers + ["Status Pergerakan"]
    
    # Header Row
    for c_idx, h in enumerate(detail_headers, start=1):
        c = ws_detail.cell(row=1, column=c_idx, value=h)
        c.font = table_head_font
        c.fill = th_fill
        c.alignment = Alignment(horizontal='center', vertical='center')
        c.border = thin_border
        
    for r_idx, (_, row) in enumerate(items_df.iterrows(), start=2):
        c_cls = row['pareto_class']
        f_fill = fill_a if c_cls == 'A' else (fill_b if c_cls == 'B' else fill_c)
        f_font = font_a if c_cls == 'A' else (font_b if c_cls == 'B' else font_c)
        dept_val = 'Umum'
        for cand in (row.get('category_label'), row.get('department')):
            if cand is None:
                continue
            try:
                if pd.isna(cand):
                    continue
            except (TypeError, ValueError):
                pass
            cand_str = str(cand).strip()
            if cand_str and cand_str.lower() not in ('nan', 'none', 'nat'):
                dept_val = cand_str
                break
        
        ws_detail.cell(row=r_idx, column=1, value=int(row['rank_no'])).alignment = Alignment(horizontal='center')
        ws_detail.cell(row=r_idx, column=2, value=str(row['plu'])).alignment = Alignment(horizontal='center')
        ws_detail.cell(row=r_idx, column=3, value=str(row['prefix_label']))
        ws_detail.cell(row=r_idx, column=4, value=str(row['name']))
        ws_detail.cell(row=r_idx, column=5, value=dept_val)
        
        c_p = ws_detail.cell(row=r_idx, column=6, value=c_cls)
        c_p.alignment = Alignment(horizontal='center')
        c_p.font = f_font
        c_p.fill = f_fill
        
        c_sales = ws_detail.cell(row=r_idx, column=7, value=float(row['total_sales']))
        c_sales.number_format = '"Rp "#,##0'
        c_sales.alignment = Alignment(horizontal='right')
        c_sales.font = bold_cell_font
        
        c_avg_s = ws_detail.cell(row=r_idx, column=8, value=float(row['avg_monthly_sales']))
        c_avg_s.number_format = '"Rp "#,##0'
        c_avg_s.alignment = Alignment(horizontal='right')
        
        c_qty = ws_detail.cell(row=r_idx, column=9, value=float(row['total_qty']))
        c_qty.number_format = '#,##0'
        c_qty.alignment = Alignment(horizontal='right')
        
        c_avg_q = ws_detail.cell(row=r_idx, column=10, value=float(row['avg_monthly_qty']))
        c_avg_q.number_format = '#,##0.0'
        c_avg_q.alignment = Alignment(horizontal='right')
        
        c_price = ws_detail.cell(row=r_idx, column=11, value=float(row['latest_unit_price']))
        c_price.number_format = '"Rp "#,##0'
        c_price.alignment = Alignment(horizontal='right')
        
        c_act = ws_detail.cell(row=r_idx, column=12, value=int(row['active_months']))
        c_act.alignment = Alignment(horizontal='center')
        
        # Monthly class columns
        col_cursor = 13
        history_classes = row.get('history_classes', [])
        for h_cls in history_classes:
            c_hist = ws_detail.cell(row=r_idx, column=col_cursor, value=h_cls)
            c_hist.alignment = Alignment(horizontal='center')
            if h_cls == 'A':
                c_hist.font = font_a
            elif h_cls == 'B':
                c_hist.font = font_b
            elif h_cls == 'C':
                c_hist.font = font_c
            col_cursor += 1
            
        c_stat = ws_detail.cell(row=r_idx, column=col_cursor, value=str(row['status_label']))
        c_stat.alignment = Alignment(horizontal='center')
        if row.get('status_code') == 'UP':
            c_stat.font = Font(name="Segoe UI", size=10, bold=True, color="047857")
        elif row.get('status_code') == 'DOWN':
            c_stat.font = Font(name="Segoe UI", size=10, bold=True, color="B91C1C")
            
        for c in range(1, col_cursor + 1):
            ws_detail.cell(row=r_idx, column=c).border = thin_border
            
    # Auto-width and freeze panes for detail sheet
    ws_detail.freeze_panes = 'F2'
    for col in ws_detail.columns:
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        max_l = max(len(str(cell.value or '')) for cell in col[:15]) # sample first 15 rows for speed
        ws_detail.column_dimensions[col_letter].width = max(max_l + 3, 12)
    ws_detail.column_dimensions['D'].width = 32

    # Save to disk
    dir_name = os.path.dirname(output_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    try:
        wb.save(output_path)
    finally:
        wb.close()
    return output_path
