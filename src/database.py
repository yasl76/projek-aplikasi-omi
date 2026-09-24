import os
import sys
import re
import sqlite3
import pandas as pd

def _get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BASE_DIR = _get_base_dir()
DB_PATH = os.path.join(BASE_DIR, 'data', 'pareto_store.db')

MONTH_NAMES = [
    'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun',
    'Jul', 'Ags', 'Sep', 'Okt', 'Nov', 'Des'
]

MONTH_FULL_NAMES = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
]

def get_connection():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def _auto_fix_periods_metadata(cursor):
    """
    Scans periods table and ensures month_no (1-12) and year are 100% accurate,
    fixing any historical rows that were defaulted to 1.
    """
    cursor.execute("SELECT id, period_label, period_start, period_end, year, month_no FROM periods")
    rows = cursor.fetchall()
    
    months_lookup = [
        (1, ['januari', 'january', 'jan', '-01-', '/01/']),
        (2, ['februari', 'february', 'feb', '-02-', '/02/']),
        (3, ['maret', 'march', 'mar', '-03-', '/03/']),
        (4, ['april', 'apr', '-04-', '/04/']),
        (5, ['mei', 'may', '-05-', '/05/']),
        (6, ['juni', 'june', 'jun', '-06-', '/06/']),
        (7, ['juli', 'july', 'jul', '-07-', '/07/']),
        (8, ['agustus', 'august', 'ags', 'aug', '-08-', '/08/']),
        (9, ['september', 'sep', '-09-', '/09/']),
        (10, ['oktober', 'october', 'okt', 'oct', '-10-', '/10/']),
        (11, ['november', 'nov', '-11-', '/11/']),
        (12, ['desember', 'december', 'des', 'dec', '-12-', '/12/'])
    ]
    
    for r in rows:
        pid = r['id']
        lbl_clean = str(r['period_label'] or '').lower()
        combined = f"{str(r['period_label'] or '')} {str(r['period_start'] or '')} {str(r['period_end'] or '')}".lower()
        
        detected_month = None
        # Check explicit month text in label first
        for m_num, patterns in months_lookup:
            text_pats = [p for p in patterns if not p.startswith(('-', '/'))]
            if any(p in lbl_clean for p in text_pats):
                detected_month = m_num
                break
                
        # Fall back to combined string
        if not detected_month:
            for m_num, patterns in months_lookup:
                if any(p in combined for p in patterns):
                    detected_month = m_num
                    break
                    
        y_match = re.search(r'(20\d\d)', combined)
        detected_year = int(y_match.group(1)) if y_match else 2026
        
        updates = []
        params = []
        if detected_month and detected_month != r['month_no']:
            updates.append("month_no = ?")
            params.append(detected_month)
        if detected_year and detected_year != r['year']:
            updates.append("year = ?")
            params.append(detected_year)
            
        if updates:
            params.append(pid)
            cursor.execute(f"UPDATE periods SET {', '.join(updates)} WHERE id = ?", params)

def init_db():
    """Initializes SQLite tables, handles schema upgrades, and repairs metadata."""
    conn = get_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS periods (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        period_label TEXT UNIQUE,
        store_name TEXT,
        period_start TEXT,
        period_end TEXT,
        year INTEGER DEFAULT 2026,
        month_no INTEGER DEFAULT 1,
        total_items INTEGER,
        total_sales REAL,
        imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    ''')
    
    # Auto-migration
    cursor.execute("PRAGMA table_info(periods)")
    columns = [row['name'] for row in cursor.fetchall()]
    if 'year' not in columns:
        cursor.execute("ALTER TABLE periods ADD COLUMN year INTEGER DEFAULT 2026")
    if 'month_no' not in columns:
        cursor.execute("ALTER TABLE periods ADD COLUMN month_no INTEGER DEFAULT 1")
    
    # Auto-repair existing periods
    _auto_fix_periods_metadata(cursor)
    
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        period_id INTEGER,
        no INTEGER,
        plu TEXT,
        name TEXT,
        qty_sold REAL,
        unit_price REAL,
        sales_amount REAL,
        qty_stock REAL,
        pkm REAL,
        pareto_class TEXT,
        cum_pct REAL,
        rank_no INTEGER,
        FOREIGN KEY (period_id) REFERENCES periods (id) ON DELETE CASCADE
    )
    ''')
    
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_items_period ON items(period_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_items_name ON items(name)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_items_plu ON items(plu)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_periods_year ON periods(year)')
    
    conn.commit()
    conn.close()

def save_period_data(period_info, pareto_df):
    """
    Saves or updates a period and all its items.
    """
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    
    period_label = period_info['period_label']
    store_name = period_info.get('store_name', 'Toko')
    period_start = period_info.get('period_start', '')
    period_end = period_info.get('period_end', '')
    year = int(period_info.get('year', 2026))
    month_no = int(period_info.get('month_no', 1))
    total_items = len(pareto_df)
    total_sales = float(pareto_df['sales_amount'].sum() if not pareto_df.empty else 0)
    
    cursor.execute('SELECT id FROM periods WHERE period_label = ?', (period_label,))
    row = cursor.fetchone()
    if row:
        period_id = row['id']
        cursor.execute('DELETE FROM items WHERE period_id = ?', (period_id,))
        cursor.execute('''
        UPDATE periods 
        SET store_name = ?, period_start = ?, period_end = ?, year = ?, month_no = ?,
            total_items = ?, total_sales = ?, imported_at = CURRENT_TIMESTAMP
        WHERE id = ?
        ''', (store_name, period_start, period_end, year, month_no, total_items, total_sales, period_id))
    else:
        cursor.execute('''
        INSERT INTO periods (period_label, store_name, period_start, period_end, year, month_no, total_items, total_sales)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ''', (period_label, store_name, period_start, period_end, year, month_no, total_items, total_sales))
        period_id = cursor.lastrowid
        
    records = []
    for _, r in pareto_df.iterrows():
        records.append((
            period_id,
            int(r.get('no', 0)),
            str(r.get('plu', '')),
            str(r.get('name', '')),
            float(pd.to_numeric(r.get('qty_sold', 0), errors='coerce') or 0),
            float(pd.to_numeric(r.get('unit_price', 0), errors='coerce') or 0),
            float(pd.to_numeric(r.get('sales_amount', 0), errors='coerce') or 0),
            float(pd.to_numeric(r.get('qty_stock', 0), errors='coerce') or 0),
            float(pd.to_numeric(r.get('pkm', 0), errors='coerce') or 0),
            str(r.get('pareto_class', 'C')),
            float(pd.to_numeric(r.get('cum_pct', 0), errors='coerce') or 0),
            int(r.get('rank_no', 0))
        ))
        
    cursor.executemany('''
    INSERT INTO items (
        period_id, no, plu, name, qty_sold, unit_price, sales_amount, 
        qty_stock, pkm, pareto_class, cum_pct, rank_no
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', records)
    
    conn.commit()
    conn.close()
    return period_id

def get_all_periods():
    """Returns list of all imported periods ordered by year and month."""
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM periods ORDER BY year ASC, month_no ASC, id ASC')
    rows = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return rows

def delete_period(period_id):
    """
    Menghapus periode dan seluruh item di dalamnya secara permanen (cascade).
    Mengembalikan True jika berhasil.
    """
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM items WHERE period_id = ?', (period_id,))
    cursor.execute('DELETE FROM periods WHERE id = ?', (period_id,))
    conn.commit()
    conn.close()
    return True

def cleanup_corrupted_periods():
    """
    Membersihkan data periode kosong atau korup yang tidak memiliki item atau omset valid.
    """
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM items WHERE period_id IN (SELECT id FROM periods WHERE total_items <= 0 OR total_sales <= 0)')
    cursor.execute('DELETE FROM periods WHERE total_items <= 0 OR total_sales <= 0')
    conn.commit()
    conn.close()

def get_available_years():
    """Returns list of available years in database."""
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT DISTINCT year FROM periods ORDER BY year DESC')
    years = [int(r['year']) for r in cursor.fetchall() if r['year'] is not None]
    conn.close()
    if not years:
        years = [2026]
    return years

def get_period_items(period_id):
    """Returns DataFrame of all items for a given period."""
    init_db()
    conn = get_connection()
    query = 'SELECT * FROM items WHERE period_id = ? ORDER BY rank_no ASC'
    df = pd.read_sql_query(query, conn, params=(period_id,))
    conn.close()
    
    # Ensure numeric columns are strictly float/int
    numeric_cols = ['qty_sold', 'unit_price', 'sales_amount', 'qty_stock', 'pkm', 'cum_pct']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
            
    return df

def get_item_yearly_trend(name_or_plu, year, plu=None):
    """
    Returns exactly 12 month points (Jan to Dec) for a given year and item.
    Supports matching by name, PLU, or both.
    """
    if not name_or_plu and not plu:
        return [{
            'month_no': m,
            'month_name': MONTH_NAMES[m - 1],
            'has_data': False,
            'qty_sold': 0.0,
            'sales_amount': 0.0,
            'qty_stock': 0.0,
            'pkm': 0.0,
            'pareto_class': '-'
        } for m in range(1, 13)]

    init_db()
    conn = get_connection()
    target_str = str(name_or_plu).strip() if name_or_plu else ""
    target_plu = str(plu).strip() if plu else target_str
    
    query = '''
    SELECT p.month_no, p.year, i.qty_sold, i.sales_amount, i.qty_stock, i.pkm, i.pareto_class
    FROM items i
    JOIN periods p ON i.period_id = p.id
    WHERE (TRIM(i.name) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE) AND p.year = ?
    ORDER BY p.month_no ASC
    '''
    df = pd.read_sql_query(query, conn, params=(target_str, target_str, target_plu, year))
    conn.close()
    
    month_data_map = {}
    for _, row in df.iterrows():
        try:
            m_num = int(row['month_no'])
            if m_num not in month_data_map:
                month_data_map[m_num] = row
            else:
                if float(pd.to_numeric(row.get('sales_amount', 0), errors='coerce') or 0) > \
                   float(pd.to_numeric(month_data_map[m_num].get('sales_amount', 0), errors='coerce') or 0):
                    month_data_map[m_num] = row
        except Exception:
            pass
        
    result = []
    for m in range(1, 13):
        m_short = MONTH_NAMES[m - 1]
        if m in month_data_map:
            r = month_data_map[m]
            result.append({
                'month_no': m,
                'month_name': m_short,
                'has_data': True,
                'qty_sold': float(pd.to_numeric(r['qty_sold'], errors='coerce') or 0),
                'sales_amount': float(pd.to_numeric(r['sales_amount'], errors='coerce') or 0),
                'qty_stock': float(pd.to_numeric(r['qty_stock'], errors='coerce') or 0),
                'pkm': float(pd.to_numeric(r['pkm'], errors='coerce') or 0),
                'pareto_class': str(r['pareto_class']).strip()
            })
        else:
            result.append({
                'month_no': m,
                'month_name': m_short,
                'has_data': False,
                'qty_sold': 0.0,
                'sales_amount': 0.0,
                'qty_stock': 0.0,
                'pkm': 0.0,
                'pareto_class': '-'
            })
            
    return result

def get_item_history(name_or_plu):
    """Returns historical records as DataFrame for a given item across all periods."""
    init_db()
    conn = get_connection()
    target_str = str(name_or_plu).strip()
    query = '''
    SELECT p.period_label, p.year, p.month_no, i.*
    FROM items i
    JOIN periods p ON i.period_id = p.id
    WHERE (TRIM(i.name) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE)
    ORDER BY p.year ASC, p.month_no ASC
    '''
    df = pd.read_sql_query(query, conn, params=(target_str, target_str))
    conn.close()
    return df

PREFIX_CATEGORY_MAP = {
    '74': 'Titan Fresh & In-House',
    '13': 'Minuman & Groceries',
    '15': 'Makanan Pokok & Sembako',
    '14': 'Perawatan & Produk Khusus',
    '12': 'Kebutuhan Harian & Snack',
    '00': 'FMCG Utama & Fast Moving',
    '16': 'Bumbu Dapur & Kebersihan',
    '11': 'Minuman Ringan & Dairy',
    '03': 'Rokok & Tembakau',
    '10': 'Minuman Isotonik & Energi',
    '17': 'Air Mineral & Dairy Dingin',
    '04': 'Ice Cream & Air Mineral',
    '18': 'Makanan Olahan & Beras',
    '02': 'Susu, Kopi & Tisu',
    '08': 'Biskuit & Minuman Sehat',
    '19': 'Minyak Goreng & Tisu',
    '01': 'Kecap, Margarin & Cokelat',
    '07': 'Mie Instan & Rokok',
    '91': 'Galon Air & Deterjen',
    '05': 'Gula & Pasta Gigi',
    '06': 'Santan & Camilan',
    '90': 'Tisu Toilet & Kapas',
    '20': 'Roti & Es Krim',
}

def get_prefix_category_label(prefix):
    """Returns friendly category label for a 2-digit PLU prefix."""
    pfx = str(prefix).strip().zfill(2)
    desc = PREFIX_CATEGORY_MAP.get(pfx, f'Kategori Produk PLU {pfx}')
    return f"Awalan {pfx}: {desc}"

def get_periods_in_range(start_id, end_id):
    """
    Returns list of periods between start_id and end_id (inclusive) in chronological order.
    Automatically handles reverse selection (start_id later than end_id).
    """
    all_periods = get_all_periods()
    if not all_periods:
        return []
    
    id_to_idx = {p['id']: idx for idx, p in enumerate(all_periods)}
    
    idx_start = id_to_idx.get(start_id)
    idx_end = id_to_idx.get(end_id)
    
    if idx_start is None and idx_end is None:
        return all_periods
    if idx_start is None:
        return [p for p in all_periods if p['id'] == end_id]
    if idx_end is None:
        return [p for p in all_periods if p['id'] == start_id]
        
    if idx_start > idx_end:
        idx_start, idx_end = idx_end, idx_start
        
    return all_periods[idx_start:idx_end + 1]

def get_distinct_plu_prefixes(period_id=None):
    """
    Returns list of distinct 2-digit PLU prefixes with SKU count and friendly descriptions.
    Format: [{'prefix': '74', 'count': 135, 'label': 'Awalan 74: Titan Fresh & In-House (135 SKU)'}, ...]
    """
    init_db()
    conn = get_connection()
    cursor = conn.cursor()
    
    if period_id:
        query = '''
            SELECT SUBSTR(TRIM(plu), 1, 2) as pfx, COUNT(DISTINCT plu) as sku_count
            FROM items
            WHERE period_id = ? AND LENGTH(TRIM(plu)) >= 2
            GROUP BY pfx
            ORDER BY sku_count DESC, pfx ASC
        '''
        cursor.execute(query, (period_id,))
    else:
        query = '''
            SELECT SUBSTR(TRIM(plu), 1, 2) as pfx, COUNT(DISTINCT plu) as sku_count
            FROM items
            WHERE LENGTH(TRIM(plu)) >= 2
            GROUP BY pfx
            ORDER BY sku_count DESC, pfx ASC
        '''
        cursor.execute(query)
        
    rows = cursor.fetchall()
    conn.close()
    
    result = []
    for r in rows:
        pfx = str(r['pfx']).strip().zfill(2)
        cnt = int(r['sku_count'])
        desc = PREFIX_CATEGORY_MAP.get(pfx, f'Kategori Produk PLU {pfx}')
        result.append({
            'prefix': pfx,
            'count': cnt,
            'label': f"Awalan {pfx}: {desc} ({cnt} SKU)"
        })
    return result
