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
        
    wb.save(output_path)

def export_pareto_to_excel(pareto_df, output_path, period_label=""):
    """
    Exports Pareto Analysis ranking and distribution to formatted Excel spreadsheet.
    """
    wb = openpyxl.Workbook()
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
    
    ws["A1"] = f"LAPORAN ANALISA PARETO PENJUALAN ({period_label})"
    ws["A1"].font = title_font
    ws["A2"] = "Distribusi Omset Toko Berdasarkan Klasifikasi Pareto ABC (80% / 15% / 5%)"
    ws["A2"].font = sub_font
    
    headers = [
        "Peringkat (#)", "Kode PLU", "Nama Barang", "Kelas Pareto", 
        "Qty Terjual", "Harga Satuan (Rp)", "Total Omset (Rp)", "Kontribusi Kumulatif (%)"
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
            
        for c in range(1, 9):
            ws.cell(row=curr_row, column=c).border = border_thin

    for col in ws.columns:
        max_len = max(len(str(cell.value or '')) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
        
    wb.save(output_path)

