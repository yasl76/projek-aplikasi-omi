import os
import numpy as np
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

def calculate_pareto(df):
    """
    Computes Pareto 80/15/5 classification based on total sales amount (Omset).
    Top-selling items contributing to the first 80% cumulative revenue are strictly 
    classified as Class A, with boundary-crossing items preserved in Class A.
    Returns DataFrame with added columns: ['rank_no', 'cum_sales', 'cum_pct', 'pareto_class']
    """
    if df.empty:
        df_empty = df.copy()
        for col in ['rank_no', 'cum_sales', 'cum_pct', 'pareto_class']:
            if col not in df_empty.columns:
                df_empty[col] = []
        return df_empty
        
    df_calc = df.copy()
    
    # Ensure numeric types
    df_calc['sales_amount'] = pd.to_numeric(df_calc['sales_amount'], errors='coerce').fillna(0.0)
    df_calc['qty_sold'] = pd.to_numeric(df_calc['qty_sold'], errors='coerce').fillna(0.0)
    df_calc['qty_stock'] = pd.to_numeric(df_calc['qty_stock'], errors='coerce').fillna(0.0)
    df_calc['unit_price'] = pd.to_numeric(df_calc['unit_price'], errors='coerce').fillna(0.0)
    
    # Deterministic sorting: sales_amount DESC, then qty_sold DESC
    df_calc = df_calc.sort_values(by=['sales_amount', 'qty_sold'], ascending=[False, False]).reset_index(drop=True)
    
    total_sales = float(df_calc['sales_amount'].sum())
    df_calc['rank_no'] = range(1, len(df_calc) + 1)
    
    # Guard against zero or negative total sales
    if total_sales <= 0:
        df_calc['cum_sales'] = 0.0
        df_calc['cum_pct'] = 0.0
        df_calc['pareto_class'] = 'C'
        return df_calc
        
    df_calc['cum_sales'] = df_calc['sales_amount'].cumsum()
    df_calc['cum_pct'] = (df_calc['cum_sales'] / total_sales) * 100.0
    
    # Prior cumulative percentage before current item
    prev_cum_pct = df_calc['cum_pct'].shift(1).fillna(0.0)
    
    # Boundary crossing preservation logic:
    # 1. Class A: Items contributing to first 80% (including boundary crossing item where prev_cum_pct < 80.0)
    # 2. Class B: Items where prev_cum_pct >= 80.0 and prev_cum_pct < 95.0
    # 3. Class C: Items where prev_cum_pct >= 95.0 or zero/negative sales (sales_amount <= 0)
    conditions = [
        (df_calc['sales_amount'] > 0) & (prev_cum_pct < 80.0),
        (df_calc['sales_amount'] > 0) & (prev_cum_pct < 95.0)
    ]
    choices = ['A', 'B']
    df_calc['pareto_class'] = np.select(conditions, choices, default='C')
    return df_calc

def calculate_top_flop_pareto(df, metric='sales', top_n=50, flop_n=50, flop_sort='desc'):
    """
    Computes Top N and Flop N dual-metric performance ranking.
    
    Parameters:
    -----------
    df : pd.DataFrame
        Input DataFrame containing item sales records.
    metric : str, default 'sales'
        Ranking metric: 'sales' (Omzet Rp) or 'qty' (Kuantitas Penjualan Pcs).
    top_n : int, default 50
        Number of top performers to select.
    flop_n : int, default 50
        Number of lowest performers to select.
    flop_sort : str, default 'desc'
        Sort order for Flop group: 'desc' (monotonic descending) or 'asc' (worst-first).
        
    Returns:
    --------
    pd.DataFrame
        DataFrame of up to (top_n + flop_n) items with added columns:
        - 'rank': int, 1-based continuous row index (1..100)
        - 'performance_group': 'TOP_50' or 'FLOP_50'
        - 'perf_rank': int, rank within group (1..top_n or 1..flop_n)
        - 'perf_badge': str, visual badge label ('Top #1'..'Top #50', 'Flop #1'..'Flop #50')
    """
    # 1. Metric normalization and validation
    metric_str = 'sales' if metric is None else str(metric).strip()
    metric_clean = metric_str.lower()

    if metric_clean in ('sales', 'omzet', 'value', 'rupiah', 'sales_amount'):
        primary_col = 'sales_amount'
        secondary_col = 'qty_sold'
    elif metric_clean in ('qty', 'quantity', 'kuantitas', 'terjual', 'qty_sold', 'volume'):
        primary_col = 'qty_sold'
        secondary_col = 'sales_amount'
    else:
        raise ValueError(f"Metrik tidak valid: '{metric}'. Gunakan 'sales' atau 'qty'.")

    if df is None or df.empty:
        df_empty = pd.DataFrame() if df is None else df.copy()
        for col in ['rank', 'performance_group', 'perf_rank', 'perf_badge']:
            if col not in df_empty.columns:
                df_empty[col] = []
        return df_empty

    df_calc = df.copy()

    # 2. Defensive numeric coercion
    numeric_targets = ['sales_amount', 'qty_sold', 'qty_stock', 'unit_price', 'pkm']
    for col in numeric_targets:
        if col in df_calc.columns:
            if pd.api.types.is_numeric_dtype(df_calc[col]):
                df_calc[col] = pd.to_numeric(df_calc[col], errors='coerce').fillna(0.0)
            else:
                df_calc[col] = pd.to_numeric(
                    df_calc[col].astype(str).str.replace(',', '', regex=False).str.strip(),
                    errors='coerce'
                ).fillna(0.0)
        else:
            df_calc[col] = 0.0

    # 3. String sanitation
    if 'name' in df_calc.columns:
        df_calc['name'] = df_calc['name'].fillna('').astype(str)
    else:
        df_calc['name'] = ''

    if 'plu' in df_calc.columns:
        df_calc['plu'] = df_calc['plu'].fillna('').astype(str).str.replace(r'\.0$', '', regex=True)
    else:
        df_calc['plu'] = ''

    # Ensure pareto_class exists
    if 'pareto_class' not in df_calc.columns:
        df_calc['pareto_class'] = 'C'

    # 4. 3-tier deterministic sorting: Primary DESC, Secondary DESC, Name ASC (+ PLU ASC fallback)
    sort_cols = [primary_col, secondary_col, 'name']
    ascending_list = [False, False, True]
    if 'plu' in df_calc.columns:
        sort_cols.append('plu')
        ascending_list.append(True)

    df_sorted = df_calc.sort_values(by=sort_cols, ascending=ascending_list).reset_index(drop=True)

    total_rows = len(df_sorted)
    top_n = max(0, int(top_n))
    flop_n = max(0, int(flop_n))
    target_total = top_n + flop_n

    # Early return when target_total == 0 or no items requested
    if target_total == 0:
        df_empty = df_sorted.iloc[0:0].copy()
        for col in ['rank', 'performance_group', 'perf_rank', 'perf_badge']:
            if col not in df_empty.columns:
                df_empty[col] = []
        return df_empty

    # 5. Slicing with proportional split for datasets <= target_total
    if total_rows <= target_total:
        actual_top = int(total_rows * (top_n / target_total) + 0.5) if target_total > 0 else 0
        actual_top = min(total_rows, max(0, actual_top))
        actual_flop = total_rows - actual_top
        top_df = df_sorted.iloc[:actual_top].copy()
        flop_df = df_sorted.iloc[actual_top:].copy()
    else:
        top_df = df_sorted.iloc[:top_n].copy() if top_n > 0 else df_sorted.iloc[0:0].copy()
        flop_df = df_sorted.iloc[-flop_n:].copy() if flop_n > 0 else df_sorted.iloc[0:0].copy()

    # 6. Flop sorting option
    if str(flop_sort).lower() == 'asc' and not flop_df.empty:
        flop_ascending = [True] * len(sort_cols)
        flop_df = flop_df.sort_values(by=sort_cols, ascending=flop_ascending).reset_index(drop=True)

    # 7. Badge & Rank assignment
    top_df['performance_group'] = 'TOP_50'
    top_df['perf_rank'] = list(range(1, len(top_df) + 1))
    top_df['perf_badge'] = [f'Top #{r}' for r in top_df['perf_rank']]

    flop_df['performance_group'] = 'FLOP_50'
    flop_df['perf_rank'] = list(range(1, len(flop_df) + 1))
    flop_df['perf_badge'] = [f'Flop #{r}' for r in flop_df['perf_rank']]

    combined = pd.concat([top_df, flop_df], ignore_index=True)
    combined['rank'] = list(range(1, len(combined) + 1))
    return combined

def get_restock_recommendations(df, threshold=10.0, class_filter='ALL'):
    """
    Filters items with stock below threshold and sorts by Pareto Priority:
    Class A -> Class B -> Class C, then lowest stock first.
    """
    if df.empty:
        return df
        
    df_calc = df.copy()
    
    # Strictly cast to numeric
    df_calc['qty_stock'] = pd.to_numeric(df_calc['qty_stock'], errors='coerce').fillna(0.0)
    df_calc['sales_amount'] = pd.to_numeric(df_calc['sales_amount'], errors='coerce').fillna(0.0)
    df_calc['qty_sold'] = pd.to_numeric(df_calc['qty_sold'], errors='coerce').fillna(0.0)
    df_calc['unit_price'] = pd.to_numeric(df_calc['unit_price'], errors='coerce').fillna(0.0)
    
    threshold_val = float(threshold)
    
    # Filter stock < threshold
    restock_df = df_calc[df_calc['qty_stock'] < threshold_val].copy()
    
    if class_filter != 'ALL':
        restock_df = restock_df[restock_df['pareto_class'] == class_filter]
        
    # Sort order: Class A (1), Class B (2), Class C (3), then qty_stock ASC, then sales_amount DESC
    class_order = {'A': 1, 'B': 2, 'C': 3}
    restock_df['class_priority'] = restock_df['pareto_class'].map(class_order).fillna(4)
    
    restock_df = restock_df.sort_values(
        by=['class_priority', 'qty_stock', 'sales_amount'], 
        ascending=[True, True, False]
    ).reset_index(drop=True)
    
    def make_status(row):
        cls = row['pareto_class']
        stk = float(row['qty_stock'])
        if cls == 'A':
            return "HABIS (KRITIS UTAMA)" if stk <= 0 else "KRITIS (Prioritas A)"
        elif cls == 'B':
            return "HABIS (Prioritas B)" if stk <= 0 else "PERINGATAN (Prioritas B)"
        else:
            return "HABIS (Prioritas C)" if stk <= 0 else "STOK MENIPIS (Prioritas C)"
            
    restock_df['status_label'] = restock_df.apply(make_status, axis=1)
    return restock_df

def export_restock_to_excel(restock_df, output_path, period_label=""):
    """
    Exports restock recommendations to formatted Excel spreadsheet.
    """
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = "Rekomendasi Restock"
        
        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        
        border_thin = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )
        
        ws["A1"] = f"LAPORAN REKOMENDASI RESTOCK BARANG ({period_label})"
        ws["A1"].font = title_font
        ws["A2"] = f"Prioritas pengadaan barang berdasarkan klasifikasi Pareto 80/20"
        ws["A2"].font = sub_font
        
        headers = [
            "No.", "Kode PLU", "Nama Barang", "Kelas Pareto", "Sisa Stok", 
            "Qty Terjual", "Harga Jual (Rp)", "Total Penjualan (Rp)", "PKM", "Status Rekomendasi"
        ]
        
        header_row_idx = 4
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=header_row_idx, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            
        row_start = 5
        for i, r in restock_df.iterrows():
            curr_row = row_start + i
            ws.cell(row=curr_row, column=1, value=i + 1).alignment = Alignment(horizontal="center")
            ws.cell(row=curr_row, column=2, value=str(r.get('plu', ''))).alignment = Alignment(horizontal="center")
            ws.cell(row=curr_row, column=3, value=str(r.get('name', ''))).alignment = Alignment(horizontal="left")
            
            p_cell = ws.cell(row=curr_row, column=4, value=f"Kelas {r.get('pareto_class', '')}")
            p_cell.alignment = Alignment(horizontal="center")
            p_cls = r.get('pareto_class', '')
            if p_cls == 'A':
                p_cell.fill = PatternFill(start_color="FCE4D6", fill_type="solid")
                p_cell.font = Font(bold=True, color="C00000")
            elif p_cls == 'B':
                p_cell.fill = PatternFill(start_color="FFF2CC", fill_type="solid")
                p_cell.font = Font(bold=True, color="B25900")
                
            stk_cell = ws.cell(row=curr_row, column=5, value=float(r.get('qty_stock', 0)))
            stk_cell.alignment = Alignment(horizontal="right")
            stk_cell.number_format = '#,##0'
            if float(r.get('qty_stock', 0)) <= 0:
                stk_cell.font = Font(bold=True, color="FF0000")
                
            qty_cell = ws.cell(row=curr_row, column=6, value=float(r.get('qty_sold', 0)))
            qty_cell.alignment = Alignment(horizontal="right")
            qty_cell.number_format = '#,##0'
            
            hrg_cell = ws.cell(row=curr_row, column=7, value=float(r.get('unit_price', 0)))
            hrg_cell.alignment = Alignment(horizontal="right")
            hrg_cell.number_format = '#,##0'
            
            sales_cell = ws.cell(row=curr_row, column=8, value=float(r.get('sales_amount', 0)))
            sales_cell.alignment = Alignment(horizontal="right")
            sales_cell.number_format = '#,##0'
            
            pkm_cell = ws.cell(row=curr_row, column=9, value=float(r.get('pkm', 0)))
            pkm_cell.alignment = Alignment(horizontal="right")
            pkm_cell.number_format = '#,##0'
            
            status_cell = ws.cell(row=curr_row, column=10, value=str(r.get('status_label', '')))
            status_cell.alignment = Alignment(horizontal="left")
            if "KRITIS" in str(r.get('status_label', '')):
                status_cell.font = Font(bold=True, color="C00000")
                
            for c in range(1, 11):
                ws.cell(row=curr_row, column=c).border = border_thin

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
            
        dir_name = os.path.dirname(output_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        wb.save(output_path)
        return output_path
    finally:
        wb.close()

def export_pareto_to_excel(pareto_df, output_path, period_label="", store_name="TITAN EKSEKUTIF MART", category_label="", modis_rack_label=""):
    """
    Exports Pareto Analysis ranking and distribution to formatted Excel spreadsheet.
    """
    wb = openpyxl.Workbook()
    try:
        ws = wb.active
        ws.title = "Analisa Pareto"
        
        title_font = Font(name="Calibri", size=14, bold=True, color="1F497D")
        sub_font = Font(name="Calibri", size=10, italic=True, color="595959")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1F497D", end_color="1F497D", fill_type="solid")
        
        border_thin = Border(
            left=Side(style='thin', color='D9D9D9'),
            right=Side(style='thin', color='D9D9D9'),
            top=Side(style='thin', color='D9D9D9'),
            bottom=Side(style='thin', color='D9D9D9')
        )
        
        ws["A1"] = f"LAPORAN ANALISA PARETO PENJUALAN ({period_label})" if period_label else "LAPORAN ANALISA PARETO PENJUALAN"
        ws["A1"].font = title_font
        cat_info = f"  |  Departemen: {category_label}" if category_label else ""
        rack_info = f"  |  Rak MODIS: {modis_rack_label}" if modis_rack_label else ""
        if store_name:
            ws["A2"] = f"Toko: {store_name}{cat_info}{rack_info}  |  Distribusi Omset Toko Berdasarkan Klasifikasi Pareto ABC (80% / 15% / 5%)"
        else:
            ws["A2"] = f"Distribusi Omset Toko{cat_info}{rack_info} Berdasarkan Klasifikasi Pareto ABC (80% / 15% / 5%)"
        ws["A2"].font = sub_font
        
        headers = [
            "Peringkat (#)", "Kode PLU", "Nama Barang", "Kelas Pareto", 
            "Qty Terjual", "Harga Satuan (Rp)", "Total Omset (Rp)", "Kontribusi Kumulatif (%)",
            "Departemen", "Lokasi Rak MODIS"
        ]
        
        header_row_idx = 4
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=header_row_idx, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            
        row_start = 5
        for i, (_, r) in enumerate(pareto_df.iterrows()):
            curr_row = row_start + i
            rank = r.get('rank_no', i + 1)
            ws.cell(row=curr_row, column=1, value=int(rank)).alignment = Alignment(horizontal="center")
            ws.cell(row=curr_row, column=2, value=str(r.get('plu', ''))).alignment = Alignment(horizontal="center")
            ws.cell(row=curr_row, column=3, value=str(r.get('name', ''))).alignment = Alignment(horizontal="left")
            
            p_cell = ws.cell(row=curr_row, column=4, value=f"Kelas {r.get('pareto_class', '')}")
            p_cell.alignment = Alignment(horizontal="center")
            p_cls = str(r.get('pareto_class', ''))
            if p_cls == 'A':
                p_cell.fill = PatternFill(start_color="FCE4D6", fill_type="solid")
                p_cell.font = Font(bold=True, color="C00000")
            elif p_cls == 'B':
                p_cell.fill = PatternFill(start_color="FFF2CC", fill_type="solid")
                p_cell.font = Font(bold=True, color="B25900")
            else:
                p_cell.fill = PatternFill(start_color="F2F2F2", fill_type="solid")
                p_cell.font = Font(bold=True, color="595959")
                
            qty_cell = ws.cell(row=curr_row, column=5, value=float(r.get('qty_sold', 0)))
            qty_cell.alignment = Alignment(horizontal="right")
            qty_cell.number_format = '#,##0'
            
            hrg_cell = ws.cell(row=curr_row, column=6, value=float(r.get('unit_price', 0)))
            hrg_cell.alignment = Alignment(horizontal="right")
            hrg_cell.number_format = '#,##0'
            
            sales_cell = ws.cell(row=curr_row, column=7, value=float(r.get('sales_amount', 0)))
            sales_cell.alignment = Alignment(horizontal="right")
            sales_cell.number_format = '#,##0'
            
            cum_cell = ws.cell(row=curr_row, column=8, value=float(r.get('cum_pct', 0)) / 100.0)
            cum_cell.alignment = Alignment(horizontal="right")
            cum_cell.number_format = '0.00%'

            dept_val = str(r.get('category_label') or r.get('category_code') or 'Umum')
            dept_cell = ws.cell(row=curr_row, column=9, value=dept_val)
            dept_cell.alignment = Alignment(horizontal="center")

            modis_raw = r.get('modis_location', '')
            if modis_raw is None or (isinstance(modis_raw, float) and pd.isna(modis_raw)):
                modis_val = '-'
            else:
                modis_val = str(modis_raw).strip() or '-'
            modis_cell = ws.cell(row=curr_row, column=10, value=modis_val)
            modis_cell.alignment = Alignment(horizontal="left")
                
            for c in range(1, 11):
                ws.cell(row=curr_row, column=c).border = border_thin

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = openpyxl.utils.get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
            
        dir_name = os.path.dirname(output_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        wb.save(output_path)
        return output_path
    finally:
        wb.close()

