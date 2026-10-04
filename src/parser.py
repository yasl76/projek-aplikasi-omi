import os
import re
from datetime import datetime
import pandas as pd

MONTH_MAP = {
    '01': (1, 'Januari'), '1': (1, 'Januari'), 'jan': (1, 'Januari'), 'januari': (1, 'Januari'), 'january': (1, 'Januari'),
    '02': (2, 'Februari'), '2': (2, 'Februari'), 'feb': (2, 'Februari'), 'februari': (2, 'Februari'), 'february': (2, 'Februari'),
    '03': (3, 'Maret'), '3': (3, 'Maret'), 'mar': (3, 'Maret'), 'maret': (3, 'Maret'), 'march': (3, 'Maret'),
    '04': (4, 'April'), '4': (4, 'April'), 'apr': (4, 'April'), 'april': (4, 'April'),
    '05': (5, 'Mei'), '5': (5, 'Mei'), 'mei': (5, 'Mei'), 'may': (5, 'Mei'),
    '06': (6, 'Juni'), '6': (6, 'Juni'), 'jun': (6, 'Juni'), 'juni': (6, 'Juni'), 'june': (6, 'Juni'),
    '07': (7, 'Juli'), '7': (7, 'Juli'), 'jul': (7, 'Juli'), 'juli': (7, 'Juli'), 'july': (7, 'Juli'),
    '08': (8, 'Agustus'), '8': (8, 'Agustus'), 'ags': (8, 'Agustus'), 'aug': (8, 'Agustus'), 'agustus': (8, 'Agustus'), 'august': (8, 'Agustus'),
    '09': (9, 'September'), '9': (9, 'September'), 'sep': (9, 'September'), 'september': (9, 'September'),
    '10': (10, 'Oktober'), 'okt': (10, 'Oktober'), 'oct': (10, 'Oktober'), 'oktober': (10, 'Oktober'), 'october': (10, 'Oktober'),
    '11': (11, 'November'), 'nov': (11, 'November'), 'november': (11, 'November'),
    '12': (12, 'Desember'), 'des': (12, 'Desember'), 'dec': (12, 'Desember'), 'desember': (12, 'Desember'), 'december': (12, 'Desember')
}

def parse_excel_file(file_path):
    """
    Parses an Excel (.xls / .xlsx) or CSV file.
    Supports Titan Eksekutif Mart Pareto format as well as generic store formats.
    Returns:
        dict: {
            'store_name': str,
            'period_label': str,
            'period_start': str,
            'period_end': str,
            'year': int,
            'month_no': int,
            'df': pd.DataFrame,
            'total_rows': int,
            'total_sales': float
        }
    """
    if not os.path.exists(file_path):
        base_name = os.path.basename(file_path)
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        alt_paths = [
            os.path.join(base_dir, 'data pareto', base_name),
            os.path.join(base_dir, base_name),
            os.path.join(os.getcwd(), 'data pareto', base_name),
        ]
        for ap in alt_paths:
            if os.path.exists(ap):
                file_path = ap
                break

    ext = os.path.splitext(file_path)[1].lower()
    
    if ext == '.xls':
        try:
            import xlrd
            book = xlrd.open_workbook(file_path)
            sheet = book.sheet_by_index(0)
            raw_rows = [sheet.row_values(rx) for rx in range(sheet.nrows)]
        except Exception:
            df_raw = pd.read_excel(file_path, header=None, engine='xlrd')
            raw_rows = df_raw.fillna('').values.tolist()
    elif ext in ['.xlsx', '.xlsm']:
        df_raw = pd.read_excel(file_path, header=None, engine='openpyxl')
        raw_rows = df_raw.fillna('').values.tolist()
    elif ext == '.csv':
        try:
            df_raw = pd.read_csv(file_path, header=None, encoding='utf-8')
        except UnicodeDecodeError:
            df_raw = pd.read_csv(file_path, header=None, encoding='latin1')
        raw_rows = df_raw.fillna('').values.tolist()
    else:
        raise ValueError(f"Format file tidak didukung: {ext}")

    res = _extract_data(raw_rows, file_path)
    validate_parsed_sales_report(res, file_path)
    return res

def validate_parsed_sales_report(parsed_data, file_path):
    """
    Validasi ketat integritas laporan penjualan Pareto.
    Menolak file Excel non-penjualan (gaji, absensi, stok opname acak, template kosong).
    """
    df = parsed_data.get('df')
    base_name = os.path.basename(file_path)
    
    if df is None or not isinstance(df, pd.DataFrame) or df.empty or len(df) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan data transaksi penjualan barang yang valid.\n\n"
            f"Pastikan file yang diunggah adalah Laporan Penjualan/Pareto toko yang memuat nama barang, kuantitas, dan omset."
        )
        
    required_cols = ['name', 'qty_sold', 'sales_amount']
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise ValueError(
            f"File '{base_name}' ditolak: Struktur kolom tidak lengkap (kurang: {', '.join(missing)}).\n\n"
            f"Sistem mewajibkan kolom Nama Barang, Kuantitas Terjual (Qty), dan Nilai Penjualan (Omset)."
        )
        
    total_sales = float(pd.to_numeric(df['sales_amount'], errors='coerce').fillna(0).sum())
    total_qty = float(pd.to_numeric(df['qty_sold'], errors='coerce').fillna(0).sum())
    
    if total_sales <= 0 and total_qty <= 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Total nilai penjualan dan kuantitas bernilai Rp 0.\n\n"
            f"File ini bukan laporan transaksi penjualan aktif."
        )
        
    valid_names = [
        str(n).strip() for n in df['name'] 
        if str(n).strip() and not any(k in str(n).upper() for k in ['TOTAL', 'SUBTOTAL', 'HALAMAN', 'PAGE', 'PERIODE', 'LAPORAN', 'JUMLAH'])
    ]
    if len(valid_names) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan nama barang yang valid pada baris data."
        )
        
    return True

def _extract_data(raw_rows, file_path):
    store_name = "Toko / Minimarket"
    base_name = os.path.splitext(os.path.basename(file_path))[0]
    
    period_start = ""
    period_end = ""
    year = datetime.now().year
    month_no = 1
    period_label = ""
    
    # 1. Scan header rows (first 15 rows) for store name and period
    for row in raw_rows[:15]:
        row_str = " ".join([str(cell).strip() for cell in row if str(cell).strip()])
        if "TITAN" in row_str.upper():
            store_name = "TITAN EKSEKUTIF MART"
        
        # Check Periode : DD-MM-YYYY s/d DD-MM-YYYY
        period_match = re.search(r'Periode\s*:\s*(\d{2}[-/]\d{2}[-/]\d{4})\s*s/?d\s*(\d{2}[-/]\d{2}[-/]\d{4})', row_str, re.IGNORECASE)
        if period_match:
            period_start = period_match.group(1)
            period_end = period_match.group(2)
            try:
                dt_part = period_start.replace('/', '-')
                d, m, y = dt_part.split('-')
                year = int(y)
                month_no = int(m)
                m_info = MONTH_MAP.get(m, (month_no, f"Bulan {m}"))
                period_label = f"{m_info[1]} {year}"
            except Exception:
                pass

    # If period not found in header, deduce from file name
    if not period_label:
        lower_name = base_name.lower()
        # Find year
        y_match = re.search(r'(20\d\d)', lower_name)
        if y_match:
            year = int(y_match.group(1))
            
        # Find month
        for key, (m_num, m_name) in MONTH_MAP.items():
            if re.search(rf'\b{key}\b', lower_name) or f"_{key}" in lower_name or f"-{key}" in lower_name or f" {key}" in lower_name:
                month_no = m_num
                period_label = f"{m_name} {year}"
                break
                
        if not period_label:
            period_label = f"{base_name} ({year})"

    # 2. Check Titan POS layout
    is_titan_format = False
    data_start_idx = -1
    
    for idx, row in enumerate(raw_rows[:30]):
        if len(row) > 7:
            no_val = str(row[0]).strip()
            name_val = str(row[3] if len(row) > 3 else "").strip()
            if (no_val in ["1", "1.0"]) and name_val != "":
                is_titan_format = True
                data_start_idx = idx
                break

    parsed_items = []
    
    if is_titan_format:
        for idx in range(data_start_idx, len(raw_rows)):
            row = raw_rows[idx]
            if len(row) < 8:
                continue
            no_raw = str(row[0]).strip()
            if "TOTAL" in str(row).upper() or "SALES TGL" in str(row).upper():
                break
            
            try:
                no = int(float(no_raw))
            except (ValueError, TypeError):
                continue
                
            plu = str(row[2]).strip().replace(".0", "") if len(row) > 2 else ""
            name = str(row[3]).strip() if len(row) > 3 else ""
            
            try:
                qty_sold = float(str(row[7]).replace(",", "").strip() or 0)
            except Exception:
                qty_sold = 0.0
                
            try:
                unit_price = float(str(row[14]).replace(",", "").strip() or 0) if len(row) > 14 else 0.0
            except Exception:
                unit_price = 0.0
                
            try:
                sales_amount = float(str(row[16]).replace(",", "").strip() or 0) if len(row) > 16 else 0.0
            except Exception:
                sales_amount = 0.0
                
            try:
                pkm = float(str(row[24]).replace(",", "").strip() or 0) if len(row) > 24 else 0.0
            except Exception:
                pkm = 0.0
                
            try:
                qty_stock = float(str(row[29]).replace(",", "").strip() or 0) if len(row) > 29 else 0.0
            except Exception:
                qty_stock = 0.0
                
            if name:
                parsed_items.append({
                    'no': no,
                    'plu': plu,
                    'name': name,
                    'qty_sold': qty_sold,
                    'unit_price': unit_price,
                    'sales_amount': sales_amount,
                    'qty_stock': qty_stock,
                    'pkm': pkm
                })
    else:
        # Generic format detection
        header_row_idx = -1
        col_indices = {}
        
        for idx, row in enumerate(raw_rows[:25]):
            row_lower = [str(c).strip().lower() for c in row]
            has_name = any(k in " ".join(row_lower) for k in ['nama', 'barang', 'item', 'product', 'deskripsi'])
            has_sales = any(k in " ".join(row_lower) for k in ['penjualan', 'omset', 'omzet', 'total', 'sales', 'qty', 'terjual'])
            if has_name and has_sales:
                header_row_idx = idx
                for c_idx, cell in enumerate(row_lower):
                    if any(k in cell for k in ['plu', 'sku', 'kode', 'barcode']):
                        col_indices['plu'] = c_idx
                    elif any(k in cell for k in ['nama', 'barang', 'item', 'product', 'deskripsi']):
                        col_indices['name'] = c_idx
                    elif any(k in cell for k in ['qty', 'jumlah', 'terjual', 'sales qty', 'volume']):
                        col_indices['qty_sold'] = c_idx
                    elif any(k in cell for k in ['penjualan', 'omset', 'omzet', 'total sales', 'revenue']):
                        col_indices['sales_amount'] = c_idx
                    elif any(k in cell for k in ['stock', 'stok', 'sisa stok', 'saldo akhir', 'inventory']):
                        col_indices['qty_stock'] = c_idx
                    elif any(k in cell for k in ['harga', 'hrg', 'price', 'harga jual']):
                        col_indices['unit_price'] = c_idx
                    elif any(k in cell for k in ['pkm', 'max stock', 'buffer']):
                        col_indices['pkm'] = c_idx
                break
                
        if header_row_idx != -1 and 'name' in col_indices:
            for idx in range(header_row_idx + 1, len(raw_rows)):
                row = raw_rows[idx]
                name_idx = col_indices.get('name')
                if name_idx >= len(row):
                    continue
                name = str(row[name_idx]).strip()
                if not name or "TOTAL" in name.upper():
                    continue
                    
                def get_val(key, default=0.0):
                    if key in col_indices and col_indices[key] < len(row):
                        try:
                            val_str = str(row[col_indices[key]]).replace(",", "").strip()
                            return float(val_str or 0)
                        except Exception:
                            return default
                    return default

                plu_idx = col_indices.get('plu')
                plu = str(row[plu_idx]).strip().replace(".0", "") if plu_idx is not None and plu_idx < len(row) else ""
                
                parsed_items.append({
                    'no': len(parsed_items) + 1,
                    'plu': plu,
                    'name': name,
                    'qty_sold': get_val('qty_sold'),
                    'unit_price': get_val('unit_price'),
                    'sales_amount': get_val('sales_amount'),
                    'qty_stock': get_val('qty_stock'),
                    'pkm': get_val('pkm')
                })

    df = pd.DataFrame(parsed_items)
    if not df.empty and 'sales_amount' in df.columns and 'qty_sold' in df.columns:
        mask = (df['sales_amount'] == 0) & (df['qty_sold'] > 0) & (df['unit_price'] > 0)
        df.loc[mask, 'sales_amount'] = df.loc[mask, 'qty_sold'] * df.loc[mask, 'unit_price']
            
    total_sales = float(df['sales_amount'].sum() if not df.empty else 0.0)

    return {
        'store_name': store_name,
        'period_label': period_label,
        'period_start': period_start,
        'period_end': period_end,
        'year': year,
        'month_no': month_no,
        'df': df,
        'total_rows': len(df),
        'total_sales': total_sales
    }
