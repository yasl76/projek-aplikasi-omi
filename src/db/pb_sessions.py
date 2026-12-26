"""Daily PB (Purchase Booking) sessions and "Sudah Di-PB" checklist CRUD."""

from typing import Any, Dict

import pandas as pd

from src.category_engine import (
    classify_product,
    get_category_icon,
    is_ttn_item,
)
from src.db.categories import get_custom_product_categories_map
from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_plu_nonempty,
    _safe_float,
    _safe_int,
    _safe_str,
    clean_plu_raw,
    normalize_plu,
)


def save_pb_session(session_info, items_df):
    """
    Menyimpan sesi laporan stok harian untuk Purchase Booking (PB) ke tabel terisolasi pb_sessions
    dan pb_session_items tanpa menyentuh atau mengotori tabel periods & items bulanan.
    """
    _call_init_db()
    custom_map = get_custom_product_categories_map()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()

        # Nonaktifkan sesi sebelumnya agar sesi baru menjadi sesi aktif
        cursor.execute("UPDATE pb_sessions SET is_active = 0 WHERE is_active = 1")

        session_label = session_info.get('session_label', 'Stok PB Harian')
        source_filename = session_info.get('source_filename', '')
        store_name = session_info.get('store_name', 'TITAN EKSEKUTIF MART')
        session_date = session_info.get('session_date', '')
        total_items = len(items_df) if items_df is not None else 0
        total_sales = (
            float(items_df['sales_amount'].sum())
            if items_df is not None and not items_df.empty and 'sales_amount' in items_df.columns
            else 0.0
        )

        snapshot_id = session_info.get('snapshot_id')
        period_id = session_info.get('period_id')
        week_no = session_info.get('week_no')

        cursor.execute('''
        INSERT INTO pb_sessions (
            session_label, source_filename, store_name, session_date, total_items, total_sales,
            is_active, snapshot_id, period_id, week_no
        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
        ''', (
            session_label,
            source_filename,
            store_name,
            session_date,
            total_items,
            total_sales,
            snapshot_id,
            period_id,
            week_no,
        ))
        session_id = cursor.lastrowid

        if items_df is not None and not items_df.empty:
            records = []
            for _, r in items_df.iterrows():
                plu_val = clean_plu_raw(r.get('plu'))
                name_val = '' if pd.isna(r.get('name')) else str(r.get('name', '')).strip()
                cls_val = 'C' if pd.isna(r.get('pareto_class')) else str(r.get('pareto_class', 'C')).strip()

                cat_code = str(r.get('category_code') or '').strip()
                cat_label = str(r.get('category_label') or '').strip()
                if not cat_code or not cat_label:
                    c_info = classify_product(plu_val, name_val, custom_map)
                    cat_code = c_info['category_code']
                    cat_label = c_info['category_label']

                records.append((
                    session_id,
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
                    _safe_float(r.get('qty_awal', r.get('saldo_awal', 0.0))),
                    _safe_float(r.get('qty_in_sup', 0.0)),
                    _safe_float(r.get('qty_refund', 0.0)),
                    _safe_float(r.get('qty_in_lain', 0.0)),
                    _safe_float(r.get('qty_out_sup', 0.0)),
                    _safe_float(r.get('qty_out_lain', 0.0)),
                    _safe_float(r.get('qty_mpp', 0.0)),
                ))
            cursor.executemany('''
            INSERT INTO pb_session_items (
                session_id, no, plu, name, qty_sold, unit_price, sales_amount,
                qty_stock, pkm, pareto_class, cum_pct, rank_no, category_code, category_label,
                qty_awal, qty_in_sup, qty_refund, qty_in_lain, qty_out_sup, qty_out_lain, qty_mpp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', records)

        conn.commit()
        return session_id
    finally:
        conn.close()


def get_active_pb_session():
    """Mengembalikan informasi sesi PB aktif terbaru dari tabel pb_sessions, atau None jika tidak ada."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM pb_sessions WHERE is_active = 1 ORDER BY id DESC LIMIT 1")
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_pb_session_items(session_id=None):
    """
    Mengembalikan DataFrame berisi seluruh item dari sesi stok harian PB tertentu.
    Jika session_id tidak diberikan, menggunakan sesi aktif saat ini.
    """
    _call_init_db()
    if session_id is None:
        active = get_active_pb_session()
        if not active:
            return pd.DataFrame()
        session_id = active['id']

    conn = _call_get_connection()
    try:
        query = 'SELECT * FROM pb_session_items WHERE session_id = ? ORDER BY rank_no ASC'
        df = pd.read_sql_query(query, conn, params=(session_id,))
    finally:
        conn.close()

    numeric_cols = ['qty_sold', 'unit_price', 'sales_amount', 'qty_stock', 'pkm', 'cum_pct']
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)

    # Ensure category_code, category_label, and category_icon are populated
    if not df.empty:
        has_cat_col = 'category_code' in df.columns
        needs_filling = (not has_cat_col) or df['category_code'].isnull().any() or (df['category_code'] == '').any()
        if needs_filling:
            custom_map = get_custom_product_categories_map()
            for idx, r in df.iterrows():
                curr_c = str(r.get('category_code') or '').strip()
                p_val = clean_plu_raw(r.get('plu', ''))
                n_val = str(r.get('name', '')).strip()
                if (
                    not curr_c
                    or curr_c == 'None'
                    or curr_c == 'GENERAL'
                    or (curr_c in ('GROSIR_74', 'PLU_74') and not is_ttn_item(p_val, n_val))
                ):
                    c_info = classify_product(p_val, n_val, custom_map)
                    df.at[idx, 'category_code'] = c_info['category_code']
                    df.at[idx, 'category_label'] = c_info['category_label']
                    df.at[idx, 'category_icon'] = c_info['icon']
        if 'category_icon' not in df.columns:
            df['category_icon'] = df['category_code'].apply(get_category_icon)

    return df


def deactivate_pb_session(session_id=None):
    """Menonaktifkan sesi PB aktif saat ini sehingga sistem kembali menggunakan data bulanan fallback."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        if session_id:
            cursor.execute("UPDATE pb_sessions SET is_active = 0 WHERE id = ?", (session_id,))
        else:
            cursor.execute("UPDATE pb_sessions SET is_active = 0 WHERE is_active = 1")
        conn.commit()
        return True
    finally:
        conn.close()


def delete_pb_session(session_id):
    """Menghapus sesi PB dan seluruh item di dalamnya secara permanen."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM pb_session_items WHERE session_id = ?", (session_id,))
        cursor.execute("DELETE FROM pb_sessions WHERE id = ?", (session_id,))
        cursor.execute("DELETE FROM pb_checked_items WHERE session_key = ?", (f"session:{session_id}",))
        conn.commit()
        return True
    finally:
        conn.close()


# ==============================================================================
# CHECKLIST "SUDAH DI-PB" (v3.5.2) CRUD
# ==============================================================================


def get_pb_checked_items(session_key: str) -> Dict[str, Dict[str, Any]]:
    """
    Mengembalikan map barang yang sudah dicentang "Sudah Di-PB" pada session_key tertentu.
    Format: {plu_norm: {'plu_raw': str, 'plu_norm': str, 'checked_order_qty': int, 'checked_at': str}}
    """
    sk = _safe_str(session_key, '')
    if not sk:
        return {}
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT plu_norm, plu_raw, checked_order_qty, checked_at
            FROM pb_checked_items
            WHERE session_key = ?
            ORDER BY checked_at ASC, id ASC
            """,
            (sk,),
        )
        result: Dict[str, Dict[str, Any]] = {}
        for r in cursor.fetchall():
            p_norm = _safe_str(r['plu_norm'], '')
            if not p_norm:
                continue
            result[p_norm] = {
                'plu_raw': _safe_str(r['plu_raw'], ''),
                'plu_norm': p_norm,
                'checked_order_qty': _safe_int(r['checked_order_qty'], 0),
                'checked_at': str(r['checked_at'] or ''),
            }
        return result
    finally:
        conn.close()


def set_pb_checked_item(session_key: str, plu: str, is_checked: bool, order_qty: int = 0) -> bool:
    """
    Menandai (is_checked=True -> UPSERT idempoten) atau menghapus centang (is_checked=False -> DELETE)
    untuk satu barang pada checklist "Sudah Di-PB" berdasarkan session_key & PLU ternormalisasi.
    """
    sk = _safe_str(session_key, '')
    plu_raw = clean_plu_raw(plu)
    plu_norm = _normalize_plu_nonempty(plu_raw)
    if not sk or not plu_norm:
        return False

    # Pastikan keselarasan dengan normalize_plu untuk PLU valid
    plu_norm = normalize_plu(plu_raw)
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        if bool(is_checked):
            qty_val = max(0, _safe_int(order_qty, 0))
            cursor.execute(
                """
                INSERT INTO pb_checked_items (session_key, plu_norm, plu_raw, checked_order_qty, checked_at)
                VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(session_key, plu_norm) DO UPDATE SET
                    plu_raw = CASE WHEN excluded.plu_raw != '' THEN excluded.plu_raw ELSE pb_checked_items.plu_raw END,
                    checked_order_qty = excluded.checked_order_qty,
                    checked_at = CURRENT_TIMESTAMP
                """,
                (sk, plu_norm, plu_raw, qty_val),
            )
        else:
            cursor.execute(
                "DELETE FROM pb_checked_items WHERE session_key = ? AND plu_norm = ?",
                (sk, plu_norm),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def reset_pb_checked_items(session_key: str) -> int:
    """Menghapus seluruh centang "Sudah Di-PB" pada session_key tertentu dan mengembalikan jumlah baris terhapus."""
    sk = _safe_str(session_key, '')
    if not sk:
        return 0
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM pb_checked_items WHERE session_key = ?", (sk,))
        deleted_count = int(cursor.rowcount) if cursor.rowcount is not None and cursor.rowcount >= 0 else 0
        conn.commit()
        return deleted_count
    finally:
        conn.close()
