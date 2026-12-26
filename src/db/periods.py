"""Monthly Pareto periods, items, yearly trends, and multi-period lookups."""

import datetime

import pandas as pd

from src.category_engine import (
    CATEGORY_ALIASES,
    NOT_TTN_SQL_CONDITION,
    NOT_YCG_SQL_CONDITION,
    TTN_SQL_CONDITION,
    classify_item_type,
    classify_product,
    get_category_icon,
    is_ttn_item,
)
from src.db.categories import get_custom_product_categories_map
from src.db.connection import (
    MONTH_NAMES,
    _call_get_connection,
    _call_init_db,
    _compute_period_days_span,
    _normalize_iso_date,
    _normalize_plu_nonempty,
    _resolve_facade,
    _safe_float,
    _safe_int,
    _safe_str,
    clean_plu_raw,
    normalize_plu,
)
from src.db.lpp_snapshots import get_lpp_snapshot_items_map
from src.db.modis import get_modis_placements_map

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


def save_period_data(period_info, pareto_df):
    """
    Saves or updates a period and all its items.
    """
    _call_init_db()
    custom_map = _resolve_facade('get_custom_product_categories_map', get_custom_product_categories_map)()
    modis_map = _resolve_facade('get_modis_placements_map', get_modis_placements_map)()
    lpp_map = _resolve_facade('get_lpp_snapshot_items_map', get_lpp_snapshot_items_map)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()

        period_label = period_info['period_label']
        store_name = period_info.get('store_name', 'Toko')
        period_start = period_info.get('period_start', '')
        period_end = period_info.get('period_end', '')
        year = int(period_info.get('year', 2026))
        month_no = int(period_info.get('month_no', 1))
        period_type = str(period_info.get('period_type') or 'MONTHLY_FULL').strip().upper()
        if period_type == 'MULTI_MONTH':
            raise ValueError(
                f"Periode lintas bulan ({period_label}) ditolak otomatis. "
                f"Silakan unggah laporan Pareto per 1 bulan."
            )
        if period_type not in ('MONTHLY_FULL', 'PARTIAL_MONTH'):
            period_type = 'MONTHLY_FULL'
        days_span = int(period_info.get('days_span') or 0)
        if days_span <= 0:
            days_span = _compute_period_days_span(period_start, period_end, year, month_no)

        total_items = len(pareto_df)
        total_sales = float(pareto_df['sales_amount'].sum() if not pareto_df.empty else 0)

        # 1. Proteksi Bulan Penuh: jika bulan penuh sudah tersimpan, tolak upload parsial bulan yang sama
        if period_type == 'PARTIAL_MONTH':
            cursor.execute('''
                SELECT id, period_label FROM periods
                WHERE year = ? AND month_no = ?
                  AND COALESCE(period_type, 'MONTHLY_FULL') = 'MONTHLY_FULL'
                LIMIT 1
            ''', (year, month_no))
            existing_full = cursor.fetchone()
            if existing_full:
                raise ValueError(
                    f"Laporan bulan penuh '{existing_full['period_label']}' sudah tersimpan di sistem. "
                    f"File parsial '{period_label}' ditolak otomatis agar arsip bulan penuh tetap bersih dan aman."
                )

        # 2. Auto-Upgrade Parsial -> Penuh & Parsial Baru -> Parsial Lama (maks. 1 arsip per bulan)
        replaced_partials = []
        cursor.execute('''
            SELECT id, period_label FROM periods
            WHERE year = ? AND month_no = ?
              AND COALESCE(period_type, 'MONTHLY_FULL') = 'PARTIAL_MONTH'
              AND period_label != ?
        ''', (year, month_no, period_label))
        old_partials = cursor.fetchall()
        for op in old_partials:
            old_pid = op['id']
            replaced_partials.append(str(op['period_label']))
            cursor.execute('UPDATE ttn_stock_history SET period_id = NULL WHERE period_id = ?', (old_pid,))
            cursor.execute('UPDATE pb_sessions SET period_id = NULL WHERE period_id = ?', (old_pid,))
            cursor.execute('DELETE FROM items WHERE period_id = ?', (old_pid,))
            cursor.execute('DELETE FROM periods WHERE id = ?', (old_pid,))
        if replaced_partials:
            period_info['_replaced_partial_labels'] = replaced_partials

        cursor.execute('SELECT id FROM periods WHERE period_label = ?', (period_label,))
        row = cursor.fetchone()
        if row:
            period_id = row['id']
            cursor.execute('DELETE FROM items WHERE period_id = ?', (period_id,))
            cursor.execute('''
            UPDATE periods
            SET store_name = ?, period_start = ?, period_end = ?, year = ?, month_no = ?,
                period_type = ?, days_span = ?,
                total_items = ?, total_sales = ?, imported_at = CURRENT_TIMESTAMP
            WHERE id = ?
            ''', (
                store_name, period_start, period_end, year, month_no,
                period_type, days_span, total_items, total_sales, period_id,
            ))
        else:
            cursor.execute('''
            INSERT INTO periods (
                period_label, store_name, period_start, period_end, year, month_no,
                period_type, days_span, total_items, total_sales
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                period_label, store_name, period_start, period_end, year, month_no,
                period_type, days_span, total_items, total_sales,
            ))
            period_id = cursor.lastrowid

        records = []
        for _, r in pareto_df.iterrows():
            plu_val = clean_plu_raw(r.get('plu'))
            plu_norm = normalize_plu(plu_val) if plu_val else ''
            name_val = '' if pd.isna(r.get('name')) else str(r.get('name', '')).strip()
            cls_val = 'C' if pd.isna(r.get('pareto_class')) else str(r.get('pareto_class', 'C')).strip()

            cat_code = str(r.get('category_code') or '').strip()
            cat_label = str(r.get('category_label') or '').strip()
            if not cat_code or not cat_label:
                lpp_it = lpp_map.get(plu_norm) if plu_norm else None
                rack_entries = modis_map.get(plu_norm, []) if plu_norm else []
                div_code = str(lpp_it.get('divisi_code') or '') if lpp_it else ''
                rack_codes = [m['kode_modis'] for m in rack_entries]
                c_info = classify_product(
                    plu_val,
                    name_val,
                    custom_map,
                    divisi_code=div_code,
                    modis_racks=rack_codes,
                )
                cat_code = c_info['category_code']
                cat_label = c_info['category_label']

            records.append((
                period_id,
                _safe_int(r.get('no', 0)),
                plu_val,
                name_val,
                _safe_float(r.get('qty_sold', 0)),
                _safe_float(r.get('unit_price', 0)),
                _safe_float(r.get('sales_amount', 0)),
                _safe_float(r.get('qty_stock', 0)),
                _safe_float(r.get('pkm', 0)),
                cls_val,
                _safe_float(r.get('cum_pct', 0)),
                _safe_int(r.get('rank_no', 0)),
                cat_code,
                cat_label,
            ))

        cursor.executemany('''
        INSERT INTO items (
            period_id, no, plu, name, qty_sold, unit_price, sales_amount,
            qty_stock, pkm, pareto_class, cum_pct, rank_no, category_code, category_label
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', records)

        # Sync TTN items into ttn_stock_history (dengan validasi anti false-positive, YCG, & NON_RITEL)
        ycg_modis_plus = set()
        try:
            cursor.execute("SELECT DISTINCT plu_norm FROM modis_placements WHERE UPPER(TRIM(kode_modis)) = 'YCGFO02026'")
            ycg_modis_plus = {str(r['plu_norm']).strip() for r in cursor.fetchall() if r['plu_norm']}
        except Exception:
            ycg_modis_plus = set()

        date_iso = _normalize_iso_date(period_end, year, month_no)
        cursor.execute(f"""
            SELECT plu, name, qty_stock, qty_sold, unit_price, sales_amount, pkm, pareto_class, category_code
            FROM items
            WHERE period_id = ? AND {TTN_SQL_CONDITION} AND {NOT_YCG_SQL_CONDITION}
        """, (period_id,))
        ttn_rows = cursor.fetchall()
        if ttn_rows:
            batch_ttn = []
            for itm in ttn_rows:
                p_raw = clean_plu_raw(itm['plu'])
                p_norm = normalize_plu(p_raw)
                n_str = str(itm['name'] or '').strip()
                racks = ['YCGFO02026'] if p_norm in ycg_modis_plus else None
                if not p_raw or classify_item_type(p_raw, n_str, modis_racks=racks) != 'TTN':
                    continue
                stk = float(itm['qty_stock'] or 0.0)
                sold = float(itm['qty_sold'] or 0.0)
                price = float(itm['unit_price'] or 0.0)
                sales = float(itm['sales_amount'] or 0.0)
                if sales == 0.0 and sold > 0.0 and price > 0.0:
                    sales = sold * price
                pkm_val = float(itm['pkm'] or 0.0)
                status_val = 'AVAILABLE' if stk > 0.0 else 'OOS'
                batch_ttn.append((
                    date_iso, period_id, p_raw, n_str,
                    stk, sold, price, sales, pkm_val,
                    str(itm['pareto_class'] or 'C').strip().upper(), status_val,
                    'GROSIR_74',
                ))
            if batch_ttn:
                cursor.executemany("""
                    INSERT INTO ttn_stock_history (
                        report_date, period_id, plu, name, qty_stock, qty_sold,
                        unit_price, sales_amount, pkm, pareto_class, status, category_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(report_date, plu) DO UPDATE SET
                        name = excluded.name,
                        qty_stock = excluded.qty_stock,
                        qty_sold = excluded.qty_sold,
                        unit_price = excluded.unit_price,
                        sales_amount = excluded.sales_amount,
                        pkm = excluded.pkm,
                        pareto_class = excluded.pareto_class,
                        status = excluded.status,
                        category_code = excluded.category_code,
                        period_id = COALESCE(excluded.period_id, ttn_stock_history.period_id)
                """, batch_ttn)

        conn.commit()
        return period_id
    finally:
        conn.close()


def get_all_periods():
    """Returns list of all imported periods ordered by year and month."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM periods ORDER BY year ASC, month_no ASC, id ASC')
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()


def delete_period(period_id):
    """
    Menghapus periode dan seluruh item di dalamnya secara permanen (cascade).
    Mengembalikan True jika berhasil.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('UPDATE ttn_stock_history SET period_id = NULL WHERE period_id = ?', (period_id,))
        cursor.execute('UPDATE pb_sessions SET period_id = NULL WHERE period_id = ?', (period_id,))
        cursor.execute('DELETE FROM items WHERE period_id = ?', (period_id,))
        cursor.execute('DELETE FROM periods WHERE id = ?', (period_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def cleanup_corrupted_periods():
    """
    Membersihkan data periode kosong atau korup yang tidak memiliki item atau omset valid.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            'DELETE FROM items WHERE period_id IN (SELECT id FROM periods WHERE total_items <= 0 OR total_sales <= 0)'
        )
        cursor.execute('DELETE FROM periods WHERE total_items <= 0 OR total_sales <= 0')
        conn.commit()
    finally:
        conn.close()


def get_available_years():
    """Returns list of available years in database."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('SELECT DISTINCT year FROM periods ORDER BY year DESC')
        years = [int(r['year']) for r in cursor.fetchall() if r['year'] is not None]
        return years if years else [2026]
    finally:
        conn.close()


def get_period_items(period_id):
    """Returns DataFrame of all items for a given period."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        query = 'SELECT * FROM items WHERE period_id = ? ORDER BY rank_no ASC'
        df = pd.read_sql_query(query, conn, params=(period_id,))
    finally:
        conn.close()

    # Ensure numeric columns are strictly float/int
    numeric_cols = ['qty_sold', 'unit_price', 'sales_amount', 'qty_stock', 'pkm', 'cum_pct']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

    if not df.empty and all(c in df.columns for c in ('unit_price', 'qty_sold', 'sales_amount')):
        zero_price_mask = (df['unit_price'] <= 0) & (df['qty_sold'] > 0) & (df['sales_amount'] > 0)
        if zero_price_mask.any():
            df.loc[zero_price_mask, 'unit_price'] = (
                df.loc[zero_price_mask, 'sales_amount'] / df.loc[zero_price_mask, 'qty_sold']
            ).round(2)

    # Ensure category_code, category_label, and category_icon are populated
    if not df.empty:
        if 'category_code' not in df.columns:
            df['category_code'] = 'GENERAL'
        if 'category_label' not in df.columns:
            df['category_label'] = 'Perlengkapan Lainnya / ATK'
        if 'category_icon' not in df.columns:
            df['category_icon'] = '📦'

        custom_map = _resolve_facade('get_custom_product_categories_map', get_custom_product_categories_map)()
        for idx, r in df.iterrows():
            curr_c = str(r.get('category_code') or '').strip()
            p_val = clean_plu_raw(r.get('plu', ''))
            p_norm = normalize_plu(p_val)
            n_val = str(r.get('name', '')).strip()
            has_custom = (p_val in custom_map) or (p_norm in custom_map)
            is_stale_ttn = (curr_c in ('GROSIR_74', 'PLU_74') and not is_ttn_item(p_val, n_val))
            if has_custom or is_stale_ttn:
                c_info = classify_product(p_val, n_val, custom_map)
                df.at[idx, 'category_code'] = c_info['category_code']
                df.at[idx, 'category_label'] = c_info['category_label']
                df.at[idx, 'category_icon'] = c_info['icon']
            else:
                c_info = classify_product(p_val, n_val, custom_map)
                if not c_info.get('is_unclassified') and c_info['category_code'] != 'GENERAL':
                    df.at[idx, 'category_code'] = c_info['category_code']
                    df.at[idx, 'category_label'] = c_info['category_label']
                    df.at[idx, 'category_icon'] = c_info['icon']
                elif curr_c in ('', 'GENERAL', 'None') or pd.isna(r.get('category_code')):
                    df.at[idx, 'category_code'] = c_info['category_code']
                    df.at[idx, 'category_label'] = c_info['category_label']
                    df.at[idx, 'category_icon'] = c_info['icon']
                else:
                    df.at[idx, 'category_icon'] = get_category_icon(curr_c)

    return df


def get_item_yearly_trend(name_or_plu, year, plu=None):
    """
    Returns exactly 12 month points (Jan to Dec) for a given year and item.
    Supports matching by name, raw PLU, or normalized PLU (e.g. '0007770' <-> '7770').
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
            'pareto_class': '-',
        } for m in range(1, 13)]

    _call_init_db()
    conn = _call_get_connection()
    try:
        target_str = str(name_or_plu).strip() if name_or_plu else ""
        target_plu = clean_plu_raw(plu) if plu else clean_plu_raw(target_str)
        target_plu_norm = _normalize_plu_nonempty(target_plu)

        if target_plu_norm:
            query = '''
            SELECT p.month_no, p.year, i.qty_sold, i.sales_amount, i.qty_stock, i.pkm, i.pareto_class
            FROM items i
            JOIN periods p ON i.period_id = p.id
            WHERE (
                TRIM(i.name) = ? COLLATE NOCASE
                OR TRIM(i.plu) = ? COLLATE NOCASE
                OR TRIM(i.plu) = ? COLLATE NOCASE
                OR NORM_PLU(i.plu) = ?
            ) AND p.year = ?
              AND COALESCE(p.period_type, 'MONTHLY_FULL') = 'MONTHLY_FULL'
            ORDER BY p.month_no ASC
            '''
            params = (target_str, target_str, target_plu or target_str, target_plu_norm, year)
        else:
            query = '''
            SELECT p.month_no, p.year, i.qty_sold, i.sales_amount, i.qty_stock, i.pkm, i.pareto_class
            FROM items i
            JOIN periods p ON i.period_id = p.id
            WHERE (TRIM(i.name) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE)
              AND p.year = ?
              AND COALESCE(p.period_type, 'MONTHLY_FULL') = 'MONTHLY_FULL'
            ORDER BY p.month_no ASC
            '''
            params = (target_str, target_str, year)
        df = pd.read_sql_query(query, conn, params=params)
    finally:
        conn.close()

    month_data_map = {}
    for _, row in df.iterrows():
        try:
            m_num = int(row['month_no'])
            if m_num not in month_data_map:
                month_data_map[m_num] = row
            else:
                if (
                    float(pd.to_numeric(row.get('sales_amount', 0), errors='coerce') or 0)
                    > float(pd.to_numeric(month_data_map[m_num].get('sales_amount', 0), errors='coerce') or 0)
                ):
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
                'pareto_class': str(r['pareto_class']).strip(),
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
                'pareto_class': '-',
            })

    return result


def get_item_history(name_or_plu):
    """Returns historical records as DataFrame for a given item across all periods."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        target_str = str(name_or_plu).strip()
        target_norm = _normalize_plu_nonempty(target_str)
        if target_norm:
            query = '''
            SELECT p.period_label, p.year, p.month_no, i.*
            FROM items i
            JOIN periods p ON i.period_id = p.id
            WHERE (TRIM(i.name) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE OR NORM_PLU(i.plu) = ?)
            ORDER BY p.year ASC, p.month_no ASC
            '''
            return pd.read_sql_query(query, conn, params=(target_str, target_str, target_norm))
        query = '''
        SELECT p.period_label, p.year, p.month_no, i.*
        FROM items i
        JOIN periods p ON i.period_id = p.id
        WHERE (TRIM(i.name) = ? COLLATE NOCASE OR TRIM(i.plu) = ? COLLATE NOCASE)
        ORDER BY p.year ASC, p.month_no ASC
        '''
        return pd.read_sql_query(query, conn, params=(target_str, target_str))
    finally:
        conn.close()


def get_periods_in_range(start_id, end_id, full_only=False):
    """
    Returns list of periods between start_id and end_id (inclusive) in chronological order.
    Automatically handles reverse selection (start_id later than end_id).
    When full_only=True, excludes PARTIAL_MONTH periods so multi-month MoM charts remain accurate.
    """
    all_periods = _resolve_facade('get_all_periods', get_all_periods)()
    if full_only:
        full_periods = [
            p for p in all_periods if str(p.get('period_type') or 'MONTHLY_FULL').upper() == 'MONTHLY_FULL'
        ]
        if full_periods:
            all_periods = full_periods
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
    _call_init_db()
    conn = _call_get_connection()
    try:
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
    finally:
        conn.close()

    result = []
    for r in rows:
        pfx = str(r['pfx']).strip().zfill(2)
        cnt = int(r['sku_count'])
        desc = PREFIX_CATEGORY_MAP.get(pfx, f'Kategori Produk PLU {pfx}')
        result.append({
            'prefix': pfx,
            'count': cnt,
            'label': f"Awalan {pfx}: {desc} ({cnt} SKU)",
        })
    return result


def search_trend_products(query='', pareto_class='ALL', category='ALL', period_id=None, limit=25):
    """
    Mencari produk untuk modul Tren 12 Bulan dengan autocomplete cepat,
    mendukung filter kelas Pareto (A/B/C) dan kategori (Awalan 74 Fresh vs Reguler Indogrosir).
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()

        target_period_id = period_id
        if not target_period_id:
            cursor.execute("SELECT id FROM periods ORDER BY year DESC, month_no DESC, id DESC LIMIT 1")
            row = cursor.fetchone()
            if row:
                target_period_id = row['id']

        where_clauses = []
        params = []

        if target_period_id:
            where_clauses.append("period_id = ?")
            params.append(target_period_id)

        q_clean = str(query or '').strip()
        q_norm = _normalize_plu_nonempty(q_clean)
        if q_clean:
            if q_norm:
                where_clauses.append("(name LIKE ? OR plu LIKE ? OR NORM_PLU(plu) LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_norm}%"])
            else:
                where_clauses.append("(name LIKE ? OR plu LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%"])

        cls = str(pareto_class or 'ALL').upper().strip()
        if cls in ['A', 'B', 'C']:
            where_clauses.append("pareto_class = ?")
            params.append(cls)

        cat = str(category or 'ALL').upper().strip()
        norm_cat = CATEGORY_ALIASES.get(cat, cat)
        if norm_cat in ['PLU_74', '74', 'FRESH', 'GROSIR_74']:
            where_clauses.append(TTN_SQL_CONDITION)
        elif norm_cat in ['REGULER', 'REGULER_DC', 'DC']:
            where_clauses.append(NOT_TTN_SQL_CONDITION)
        elif norm_cat in ['ROKOK', 'MINUMAN', 'SEMBAKO', 'SNACK', 'PERSONAL_CARE', 'HOME_CARE', 'GENERAL']:
            where_clauses.append("category_code = ?")
            params.append(norm_cat)

        where_sql = " AND ".join(where_clauses)
        if where_sql:
            where_sql = "WHERE " + where_sql

        lim = max(1, min(100, int(limit or 25)))
        params.append(lim)

        sql = f"""
        SELECT plu, name, pareto_class, qty_sold, sales_amount, qty_stock, pkm, rank_no, category_code, category_label
        FROM items
        {where_sql}
        ORDER BY rank_no ASC, sales_amount DESC
        LIMIT ?
        """
        cursor.execute(sql, params)
        rows = cursor.fetchall()

        # Jika query spesifik tidak ditemukan di periode aktif, cari secara lintas periode
        if not rows and q_clean:
            if q_norm:
                fallback_clauses = ["(name LIKE ? OR plu LIKE ? OR NORM_PLU(plu) LIKE ?)"]
                fallback_params = [f"%{q_clean}%", f"%{q_clean}%", f"%{q_norm}%"]
            else:
                fallback_clauses = ["(name LIKE ? OR plu LIKE ?)"]
                fallback_params = [f"%{q_clean}%", f"%{q_clean}%"]
            if cls in ['A', 'B', 'C']:
                fallback_clauses.append("pareto_class = ?")
                fallback_params.append(cls)
            if norm_cat in ['PLU_74', '74', 'FRESH', 'GROSIR_74']:
                fallback_clauses.append(TTN_SQL_CONDITION)
            elif norm_cat in ['REGULER', 'REGULER_DC', 'DC']:
                fallback_clauses.append(NOT_TTN_SQL_CONDITION)
            elif norm_cat in ['ROKOK', 'MINUMAN', 'SEMBAKO', 'SNACK', 'PERSONAL_CARE', 'HOME_CARE', 'GENERAL']:
                fallback_clauses.append("category_code = ?")
                fallback_params.append(norm_cat)

            fallback_sql = "WHERE " + " AND ".join(fallback_clauses)
            fallback_params.append(lim)
            sql_fallback = f"""
            SELECT MAX(plu) as plu, MAX(name) as name, pareto_class, MAX(qty_sold) as qty_sold, MAX(sales_amount) as sales_amount,
                   MAX(qty_stock) as qty_stock, MAX(pkm) as pkm, MIN(rank_no) as rank_no,
                   MAX(category_code) as category_code, MAX(category_label) as category_label
            FROM items
            {fallback_sql}
            GROUP BY NORM_PLU(plu)
            ORDER BY sales_amount DESC
            LIMIT ?
            """
            cursor.execute(sql_fallback, fallback_params)
            rows = cursor.fetchall()
    finally:
        conn.close()

    custom_map = _resolve_facade('get_custom_product_categories_map', get_custom_product_categories_map)()
    modis_map = _resolve_facade('get_modis_placements_map', get_modis_placements_map)()
    results = []
    for r in rows:
        p_str = clean_plu_raw(r['plu'])
        p_norm = normalize_plu(p_str)
        n_str = str(r['name']).strip()
        rack_list = modis_map.get(p_norm, [])
        c_info = classify_product(p_str, n_str, custom_map, modis_racks=rack_list)
        c_code = c_info['category_code']
        c_label = c_info['category_label']
        is_fresh = is_ttn_item(p_str, n_str, c_code)
        results.append({
            'plu': p_str,
            'plu_norm': p_norm,
            'name': n_str,
            'pareto_class': str(r['pareto_class']).strip(),
            'qty_sold': float(r['qty_sold'] or 0),
            'sales_amount': float(r['sales_amount'] or 0),
            'qty_stock': float(r['qty_stock'] or 0),
            'pkm': float(r['pkm'] or 0),
            'rank_no': int(r['rank_no'] or 0),
            'category_code': c_code,
            'category_icon': c_info['icon'],
            'category_type': 'PLU_74' if is_fresh else 'REGULER_DC',
            'is_74': is_fresh,
            'category_label': c_label,
        })
    return results


def get_latest_items_lookup():
    """
    Mengembalikan tuple dictionary lookup (plu_map, name_map) berisi data terbaru setiap item
    lintas periode (diurutkan berdasarkan periode paling baru terlebih dahulu)
    untuk memperkaya data sesi stok harian dengan kelas Pareto, harga, dan riwayat penjualan toko.
    plu_map diindeks oleh plu_norm dan plu_raw untuk kompatibilitas lintas tabel.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        query = """
        SELECT i.plu, i.name, i.unit_price, i.pareto_class, i.qty_sold, i.sales_amount, i.pkm
        FROM items i
        JOIN periods p ON i.period_id = p.id
        ORDER BY p.year DESC, p.month_no DESC, p.id DESC
        """
        df = pd.read_sql_query(query, conn)
    finally:
        conn.close()

    plu_map = {}
    name_map = {}
    for _, r in df.iterrows():
        p_raw = clean_plu_raw(r['plu'])
        p_norm = normalize_plu(p_raw)
        n = '' if pd.isna(r['name']) else str(r['name']).strip().upper()
        q_sold_val = _safe_float(r['qty_sold'], 0.0)
        s_amt_val = _safe_float(r['sales_amount'], 0.0)
        u_price_val = _safe_float(r['unit_price'], 0.0)
        if u_price_val <= 0 and q_sold_val > 0 and s_amt_val > 0:
            u_price_val = round(s_amt_val / q_sold_val, 2)
        item_info = {
            'plu': p_raw,
            'plu_raw': p_raw,
            'plu_norm': p_norm,
            'unit_price': u_price_val,
            'pareto_class': str(r['pareto_class'] or 'C').strip(),
            'qty_sold': q_sold_val,
            'sales_amount': s_amt_val,
            'pkm': _safe_float(r['pkm'], 0.0),
        }
        if p_norm and p_norm not in plu_map:
            plu_map[p_norm] = item_info
        if p_raw and p_raw not in plu_map:
            plu_map[p_raw] = item_info
        if n and n not in name_map:
            name_map[n] = item_info
    return plu_map, name_map


def get_pareto_multi_period_lookup():
    """
    Mengagregasi performa penjualan lintas periode Pareto resmi (MONTHLY_FULL) di SQLite
    (1 query cepat) untuk memberi sinyal performa Pareto ke Engine Order PB:
      - Memprioritaskan hanya periode MONTHLY_FULL (stabil; parsial tidak mengacak kecepatan jual PB)
      - Menggunakan pembagi hari aktual (days_span) dinormalisasi ke basis 30 hari
      - Fallback ke seluruh periode hanya jika DB belum memiliki satupun MONTHLY_FULL
    Mengembalikan tuple: (plu_map, name_map, unique_pareto_items).
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        full_count_row = conn.execute(
            "SELECT COUNT(*) FROM periods WHERE COALESCE(period_type, 'MONTHLY_FULL') = 'MONTHLY_FULL'"
        ).fetchone()
        full_count = int(full_count_row[0]) if full_count_row else 0

        if full_count > 0:
            total_periods = full_count
            query = """
            SELECT i.period_id, i.plu, i.name, i.unit_price, i.pareto_class,
                   i.qty_sold, i.sales_amount, i.pkm, i.qty_stock, i.category_code,
                   COALESCE(p.days_span, 30) AS days_span,
                   p.period_start, p.period_end, p.year, p.month_no
            FROM items i
            JOIN periods p ON i.period_id = p.id
            WHERE COALESCE(p.period_type, 'MONTHLY_FULL') = 'MONTHLY_FULL'
            ORDER BY p.year DESC, p.month_no DESC, p.id DESC
            """
        else:
            total_periods_row = conn.execute("SELECT COUNT(*) FROM periods").fetchone()
            total_periods = int(total_periods_row[0]) if total_periods_row else 0
            if total_periods == 0:
                return {}, {}, []
            query = """
            SELECT i.period_id, i.plu, i.name, i.unit_price, i.pareto_class,
                   i.qty_sold, i.sales_amount, i.pkm, i.qty_stock, i.category_code,
                   COALESCE(p.days_span, 30) AS days_span,
                   p.period_start, p.period_end, p.year, p.month_no
            FROM items i
            JOIN periods p ON i.period_id = p.id
            ORDER BY p.year DESC, p.month_no DESC, p.id DESC
            """
        rows = conn.execute(query).fetchall()
    finally:
        conn.close()

    by_norm = {}
    for r in rows:
        p_raw = clean_plu_raw(r['plu'])
        p_norm = normalize_plu(p_raw) if p_raw else ''
        if not p_norm:
            continue
        name_val = _safe_str(r['name'], '')
        qty_sold = _safe_float(r['qty_sold'], 0.0)
        sales_amt = _safe_float(r['sales_amount'], 0.0)
        unit_price = _safe_float(r['unit_price'], 0.0)
        if unit_price <= 0 and qty_sold > 0 and sales_amt > 0:
            unit_price = round(sales_amt / qty_sold, 2)
        pkm_val = _safe_float(r['pkm'], 0.0)
        cls_val = str(r['pareto_class'] or 'C').strip().upper()
        if cls_val not in ('A', 'B', 'C'):
            cls_val = 'C'
        cat_code = _safe_str(r['category_code'], '')
        pid = int(r['period_id']) if r['period_id'] is not None else 0
        # Gunakan jumlah hari kalender nyata (mis. Jul=31, Ags=31, Jun=30) jika period_start/end tersedia
        calc_days = _compute_period_days_span(
            r['period_start'], r['period_end'], r['year'], r['month_no']
        )
        p_days = max(1, int(calc_days or _safe_float(r['days_span'], 30.0)))

        entry = by_norm.get(p_norm)
        if entry is None:
            entry = {
                'plu': p_raw,
                'plu_raw': p_raw,
                'plu_norm': p_norm,
                'name': name_val,
                'pareto_class': cls_val,
                'unit_price': unit_price,
                'pkm': pkm_val,
                'latest_qty_sold': qty_sold,
                'latest_sales_amount': sales_amt,
                'total_qty': 0.0,
                'total_sales': 0.0,
                'period_days': {},
                'period_records': [],  # urut dari periode terbaru -> terlama
                'period_ids': set(),
                'active_period_ids': set(),
                'category_code': cat_code,
                'total_periods': total_periods,
            }
            by_norm[p_norm] = entry
        else:
            if len(p_raw) > len(entry['plu_raw']):
                entry['plu_raw'] = p_raw
                entry['plu'] = p_raw
            if not entry['name'] and name_val:
                entry['name'] = name_val
            if entry['unit_price'] <= 0 and unit_price > 0:
                entry['unit_price'] = unit_price
            if entry['pkm'] <= 0 and pkm_val > 0:
                entry['pkm'] = pkm_val
            if not entry['category_code'] and cat_code:
                entry['category_code'] = cat_code

        entry['total_qty'] += max(0.0, qty_sold)
        entry['total_sales'] += max(0.0, sales_amt)
        if pid:
            entry['period_ids'].add(pid)
            entry['period_days'][pid] = p_days
            entry['period_records'].append((pid, max(0.0, qty_sold), p_days))
            if qty_sold > 0 or sales_amt > 0:
                entry['active_period_ids'].add(pid)

    plu_map = {}
    name_map = {}
    unique_items = []

    for p_norm, entry in by_norm.items():
        active_months = len(entry['active_period_ids'])
        periods_seen = len(entry['period_ids'])
        total_days = sum(entry['period_days'].values()) if entry['period_days'] else max(periods_seen, 1) * 30
        denom_months = max(total_days / 30.0, 1.0 / 30.0)
        avg_qty = round(entry['total_qty'] / denom_months, 2)
        avg_sales = round(entry['total_sales'] / denom_months, 2)

        # Weighted DSV (50% / 30% / 20% pada 3 bulan terbaru) + Deteksi Lonjakan Borongan (Outlier)
        recs = entry['period_records']
        dsv_series = [(q / max(d, 1)) for _, q, d in recs]
        if len(dsv_series) == 1:
            weighted_dsv = dsv_series[0]
        elif len(dsv_series) == 2:
            weighted_dsv = (0.60 * dsv_series[0]) + (0.40 * dsv_series[1])
        elif len(dsv_series) >= 3:
            weighted_dsv = (0.50 * dsv_series[0]) + (0.30 * dsv_series[1]) + (0.20 * dsv_series[2])
        else:
            weighted_dsv = avg_qty / 30.0

        sorted_dsvs = sorted(dsv_series)
        n_d = len(sorted_dsvs)
        if n_d == 0:
            median_dsv = 0.0
        elif n_d % 2 == 1:
            median_dsv = sorted_dsvs[n_d // 2]
        else:
            median_dsv = 0.5 * (sorted_dsvs[n_d // 2 - 1] + sorted_dsvs[n_d // 2])

        is_outlier_spike = False
        spike_ratio = 1.0
        if len(recs) >= 3 and median_dsv > 0:
            newest_qty = recs[0][1]
            newest_dsv = dsv_series[0]
            spike_ratio = newest_dsv / median_dsv
            if spike_ratio > 2.5 and newest_qty >= 20.0:
                is_outlier_spike = True
                weighted_dsv = min(weighted_dsv, median_dsv * 1.5)

        final_info = {
            'plu': entry['plu_raw'],
            'plu_raw': entry['plu_raw'],
            'plu_norm': p_norm,
            'name': entry['name'],
            'pareto_class': entry['pareto_class'],
            'unit_price': entry['unit_price'],
            'pkm': entry['pkm'],
            'qty_sold': entry['latest_qty_sold'],
            'sales_amount': entry['latest_sales_amount'],
            'avg_monthly_qty': avg_qty,
            'avg_monthly_sales': avg_sales,
            'weighted_dsv': round(weighted_dsv, 4),
            'median_dsv': round(median_dsv, 4),
            'is_outlier_spike': is_outlier_spike,
            'spike_ratio': round(spike_ratio, 2),
            'total_pareto_qty': round(entry['total_qty'], 2),
            'total_pareto_sales': round(entry['total_sales'], 2),
            'active_months': active_months,
            'periods_seen': periods_seen,
            'total_periods': total_periods,
            'category_code': entry['category_code'],
        }
        unique_items.append(final_info)
        plu_map[p_norm] = final_info
        if entry['plu_raw'] and entry['plu_raw'] not in plu_map:
            plu_map[entry['plu_raw']] = final_info
        n_key = entry['name'].strip().upper()
        if n_key and n_key not in name_map:
            name_map[n_key] = final_info

    return plu_map, name_map, unique_items


def find_matching_period_for_date(date_obj=None):
    """
    Mencari periode bulanan di tabel periods yang cocok dengan tanggal (berdasarkan tahun dan bulan).
    Jika tidak ada periode bulan tersebut, menggunakan periode terbaru di database sebagai fallback.
    """
    target_date = None
    if date_obj is None:
        target_date = datetime.date.today()
    elif isinstance(date_obj, datetime.date):
        target_date = date_obj
    elif isinstance(date_obj, str):
        parts = date_obj.strip().split('-')
        if len(parts) == 3:
            try:
                if len(parts[0]) == 4:
                    target_date = datetime.date(int(parts[0]), int(parts[1]), int(parts[2]))
                else:
                    target_date = datetime.date(int(parts[2]), int(parts[1]), int(parts[0]))
            except Exception:
                target_date = datetime.date.today()
        else:
            target_date = datetime.date.today()
    else:
        target_date = datetime.date.today()

    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM periods WHERE year = ? AND month_no = ? LIMIT 1",
            (target_date.year, target_date.month),
        )
        row = cursor.fetchone()
        if not row:
            cursor.execute("SELECT * FROM periods ORDER BY year DESC, month_no DESC, id DESC LIMIT 1")
            row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
