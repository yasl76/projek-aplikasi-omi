"""TTN (Titan / Grosir 74) stock tracking history, KPIs, and status classification."""

import math
from typing import Any, Dict, List, Optional

import pandas as pd

from src.category_engine import (
    NOT_YCG_SQL_CONDITION,
    classify_item_type,
    get_ttn_bkl_supplier,
    guess_ttn_jenis_barang,
)
from src.db.categories import get_ttn_bkl_override_map, get_ttn_jenis_map
from src.db.pb_settings import VALID_TTN_SORT_MODES, get_pb_settings
from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_iso_date,
    _normalize_plu_nonempty,
    _resolve_facade,
    _safe_float,
    clean_plu_raw,
    normalize_plu,
)
from src.db.modis import get_modis_placements_map, get_ycg_modis_plus


def classify_stock_status(qty_stock: float) -> Dict[str, Any]:
    """
    Classifies inventory stock level into primary status, OOS flag, and deficit substatus.
    """
    val = _safe_float(qty_stock, 0.0)
    if math.isnan(val):
        val = 0.0
    if val > 0:
        return {
            'status': 'AVAILABLE',
            'is_oos': False,
            'is_deficit': False,
            'substatus': 'NORMAL',
            'status_label': 'Tersedia',
            'badge_variant': 'success',
        }
    elif val == 0:
        return {
            'status': 'OOS',
            'is_oos': True,
            'is_deficit': False,
            'substatus': 'ZERO_STOCK',
            'status_label': 'Habis (0)',
            'badge_variant': 'danger',
        }
    else:  # val < 0
        return {
            'status': 'OOS',
            'is_oos': True,
            'is_deficit': True,
            'substatus': 'DEFICIT',
            'status_label': f'Defisit ({val:g})',
            'badge_variant': 'critical',
        }


def save_ttn_stock_record(
    report_date,
    plu,
    name,
    qty_stock=0.0,
    qty_sold=0.0,
    unit_price=0.0,
    sales_amount=0.0,
    pkm=0.0,
    pareto_class='C',
    period_id=None,
    category_code='GROSIR_74',
    status=None,
    divisi_code='',
):
    """
    Inserts or updates a single TTN stock record into ttn_stock_history.
    Guarantees connection closure via try...finally.
    """
    _call_init_db()
    plu_clean = clean_plu_raw(plu)
    stock_f = _safe_float(qty_stock, 0.0)
    sold_f = _safe_float(qty_sold, 0.0)
    price_f = _safe_float(unit_price, 0.0)
    sales_f = _safe_float(sales_amount, 0.0)
    if sales_f == 0.0 and sold_f > 0.0 and price_f > 0.0:
        sales_f = sold_f * price_f
    pkm_f = _safe_float(pkm, 0.0)

    if status is None:
        calc_status = 'AVAILABLE' if stock_f > 0.0 else 'OOS'
    else:
        calc_status = 'OOS' if (str(status).upper() in ('OOS', 'HABIS', 'KOSONG') or stock_f <= 0.0) else 'AVAILABLE'

    date_iso = _normalize_iso_date(report_date)
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        sql = """
        INSERT INTO ttn_stock_history (
            report_date, period_id, plu, name, qty_stock, qty_sold,
            unit_price, sales_amount, pkm, pareto_class, status, category_code, divisi_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            divisi_code = CASE WHEN excluded.divisi_code != '' THEN excluded.divisi_code ELSE ttn_stock_history.divisi_code END,
            period_id = COALESCE(excluded.period_id, ttn_stock_history.period_id)
        """
        cursor.execute(sql, (
            date_iso, period_id, plu_clean, str(name).strip(),
            stock_f, sold_f, price_f, sales_f, pkm_f,
            str(pareto_class or 'C').strip().upper(), calc_status,
            str(category_code or 'GROSIR_74').strip(), str(divisi_code or '').strip(),
        ))
        conn.commit()
        return True
    finally:
        conn.close()


def save_ttn_stock_records_batch(records_list, replace_report_dates=False, report_dates_to_replace=None):
    """
    High-performance batch upsert for TTN stock snapshots (e.g. daily LPP import).
    Executes in a single atomic transaction. When replace_report_dates=True,
    atomically deletes existing ttn_stock_history rows for the affected report_date(s)
    inside the same transaction before inserting/upserting the new records.
    """
    if not records_list and not (replace_report_dates and report_dates_to_replace):
        return 0
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN")
        sql = """
        INSERT INTO ttn_stock_history (
            report_date, period_id, plu, name, qty_stock, qty_sold,
            unit_price, sales_amount, pkm, pareto_class, status, category_code, divisi_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
            divisi_code = CASE WHEN excluded.divisi_code != '' THEN excluded.divisi_code ELSE ttn_stock_history.divisi_code END,
            period_id = COALESCE(excluded.period_id, ttn_stock_history.period_id)
        """
        payload = []
        dates_to_clear = set()
        if replace_report_dates and report_dates_to_replace:
            for d in report_dates_to_replace:
                if d:
                    dates_to_clear.add(_normalize_iso_date(d))

        for r in (records_list or []):
            plu_clean = clean_plu_raw(r.get('plu'))
            if not plu_clean:
                continue
            stock_f = _safe_float(r.get('qty_stock', 0.0), 0.0)
            sold_f = _safe_float(r.get('qty_sold', 0.0), 0.0)
            price_f = _safe_float(r.get('unit_price', 0.0), 0.0)
            sales_f = _safe_float(r.get('sales_amount', 0.0), 0.0)
            if sales_f == 0.0 and sold_f > 0.0 and price_f > 0.0:
                sales_f = sold_f * price_f
            pkm_f = _safe_float(r.get('pkm', 0.0), 0.0)
            status_param = r.get('status')
            if status_param is None:
                calc_status = 'AVAILABLE' if stock_f > 0.0 else 'OOS'
            else:
                calc_status = (
                    'OOS'
                    if (str(status_param).upper() in ('OOS', 'HABIS', 'KOSONG') or stock_f <= 0.0)
                    else 'AVAILABLE'
                )
            date_iso = _normalize_iso_date(r.get('report_date'))
            if replace_report_dates and date_iso:
                dates_to_clear.add(date_iso)
            payload.append((
                date_iso, r.get('period_id'), plu_clean, str(r.get('name', '')).strip(),
                stock_f, sold_f, price_f, sales_f, pkm_f,
                str(r.get('pareto_class', 'C')).strip().upper(), calc_status,
                str(r.get('category_code', 'GROSIR_74')).strip(),
                str(r.get('divisi_code', '')).strip(),
            ))
        if replace_report_dates and dates_to_clear:
            for d_iso in sorted(dates_to_clear):
                cursor.execute("DELETE FROM ttn_stock_history WHERE report_date = ?", (d_iso,))
        if payload:
            cursor.executemany(sql, payload)
        conn.commit()
        return len(payload)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def save_ttn_stock_snapshot(records_data):
    """Adapter function for list or DataFrame of TTN stock snapshots."""
    if isinstance(records_data, pd.DataFrame):
        records_list = records_data.to_dict('records')
    elif isinstance(records_data, list):
        records_list = records_data
    else:
        return 0
    return save_ttn_stock_records_batch(records_list)


def _is_valid_ttn_row(plu_val: Any, name_val: Any, divisi_code: Any, ycg_modis_plus: set) -> bool:
    p_raw = clean_plu_raw(plu_val)
    p_norm = normalize_plu(p_raw)
    n_str = str(name_val or '').strip()
    d_code = str(divisi_code or '').strip()
    racks = ['YCGFO02026'] if p_norm in ycg_modis_plus else None
    return classify_item_type(p_raw, n_str, divisi_code=d_code, modis_racks=racks) == 'TTN'


def get_ttn_available_dates():
    """Returns list of distinct snapshot dates in ttn_stock_history sorted descending."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT DISTINCT report_date FROM ttn_stock_history WHERE {NOT_YCG_SQL_CONDITION} ORDER BY report_date DESC"
        )
        return [r['report_date'] for r in cursor.fetchall()]
    finally:
        conn.close()


def _resolve_ttn_bkl_info(plu_raw: str, plu_norm: str, name_str: str, override_map: Dict[str, int]) -> Dict[str, Any]:
    """
    Menentukan status BKL khusus barang TTN (prioritas: override manual 1-klik -> deteksi otomatis Sari Roti).
    """
    auto_supplier = get_ttn_bkl_supplier(plu_raw, name_str)
    if plu_norm in override_map:
        is_bkl = bool(override_map[plu_norm] == 1)
        return {
            'is_ttn_bkl': is_bkl,
            'ttn_bkl_supplier': (auto_supplier or 'Manual BKL') if is_bkl else '',
            'ttn_bkl_source': 'CUSTOM',
        }
    if auto_supplier:
        return {
            'is_ttn_bkl': True,
            'ttn_bkl_supplier': auto_supplier,
            'ttn_bkl_source': 'AUTO',
        }
    return {
        'is_ttn_bkl': False,
        'ttn_bkl_supplier': '',
        'ttn_bkl_source': 'NONE',
    }


def get_ttn_stock_items(report_date=None, status_filter='ALL', search_query='', order_by='sales_desc'):
    """Queries TTN stock records for a specific date (or latest date if None)."""
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    ttn_jenis_map = _resolve_facade('get_ttn_jenis_map', get_ttn_jenis_map)()
    ttn_bkl_map = _resolve_facade('get_ttn_bkl_override_map', get_ttn_bkl_override_map)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        target_date = report_date
        if not target_date:
            cursor.execute(f"SELECT MAX(report_date) as max_d FROM ttn_stock_history WHERE {NOT_YCG_SQL_CONDITION}")
            r = cursor.fetchone()
            target_date = r['max_d'] if r else None

        if not target_date:
            return []

        where_clauses = ["report_date = ?", NOT_YCG_SQL_CONDITION]
        params = [target_date]

        status_norm = str(status_filter or 'ALL').upper().strip()
        if status_norm in ('OOS', 'HABIS', 'KOSONG', 'OUT_OF_STOCK'):
            where_clauses.append("(UPPER(COALESCE(status, '')) = 'OOS' OR qty_stock <= 0)")
        elif status_norm in ('AVAILABLE', 'TERSEDIA', 'IN_STOCK'):
            where_clauses.append("(UPPER(COALESCE(status, 'AVAILABLE')) != 'OOS' AND qty_stock > 0)")

        q_clean = str(search_query or '').strip()
        if q_clean:
            q_norm = _normalize_plu_nonempty(q_clean)
            if q_norm:
                where_clauses.append("(plu LIKE ? OR name LIKE ? OR NORM_PLU(plu) LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_norm}%"])
            else:
                where_clauses.append("(plu LIKE ? OR name LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%"])

        order_clause = "ORDER BY CASE WHEN qty_stock <= 0 THEN 0 ELSE 1 END ASC, sales_amount DESC, qty_sold DESC, name ASC"
        if order_by == 'stock_asc':
            order_clause = "ORDER BY qty_stock ASC, sales_amount DESC"
        elif order_by == 'stock_desc':
            order_clause = "ORDER BY qty_stock DESC, sales_amount DESC"
        elif order_by == 'name_asc':
            order_clause = "ORDER BY name ASC"
        elif order_by == 'plu_asc':
            order_clause = "ORDER BY plu ASC"

        sql = f"""
        SELECT id, report_date, period_id, plu, name, qty_stock, qty_sold,
               unit_price, sales_amount, pkm, pareto_class, status, category_code,
               COALESCE(divisi_code, '') as divisi_code
        FROM ttn_stock_history
        WHERE {" AND ".join(where_clauses)}
        {order_clause}
        """
        cursor.execute(sql, params)
        rows = cursor.fetchall()

        results = []
        for r in rows:
            p_raw = clean_plu_raw(r['plu'])
            p_norm = normalize_plu(p_raw)
            n_str = str(r['name'] or '').strip()
            d_code = str(r['divisi_code'] or '').strip()
            if not _is_valid_ttn_row(p_raw, n_str, d_code, ycg_modis_plus):
                continue
            stk = float(r['qty_stock'] or 0.0)
            status_meta = classify_stock_status(stk)
            db_status = str(r['status'] or '').strip().upper()
            effective_oos = status_meta['is_oos'] or (db_status == 'OOS')
            saved_jenis = ttn_jenis_map.get(p_norm, '')
            jenis_val = saved_jenis if saved_jenis else guess_ttn_jenis_barang(n_str)
            bkl_info = _resolve_ttn_bkl_info(p_raw, p_norm, n_str, ttn_bkl_map)
            results.append({
                'id': r['id'],
                'report_date': r['report_date'],
                'period_id': r['period_id'],
                'plu': p_raw,
                'plu_norm': p_norm,
                'name': n_str,
                'qty_stock': stk,
                'qty_sold': float(r['qty_sold'] or 0.0),
                'unit_price': float(r['unit_price'] or 0.0),
                'sales_amount': float(r['sales_amount'] or 0.0),
                'pkm': float(r['pkm'] or 0.0),
                'pareto_class': r['pareto_class'],
                'status': 'OOS' if effective_oos else 'AVAILABLE',
                'is_oos': effective_oos,
                'is_deficit': status_meta['is_deficit'],
                'stock_substatus': status_meta['substatus'],
                'status_label': status_meta['status_label'],
                'category_code': r['category_code'],
                'divisi_code': d_code,
                'ttn_jenis': jenis_val,
                'is_ttn_jenis_custom': bool(saved_jenis),
                'is_ttn_bkl': bkl_info['is_ttn_bkl'],
                'ttn_bkl_supplier': bkl_info['ttn_bkl_supplier'],
                'ttn_bkl_source': bkl_info['ttn_bkl_source'],
            })
        return results
    finally:
        conn.close()


def get_ttn_item_history(plu):
    """Returns chronological stock snapshots for a given SKU (by PLU, normalized PLU, or name)."""
    p_clean = clean_plu_raw(plu)
    p_norm = normalize_plu(p_clean)
    if not p_clean:
        return []
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        p_esc = p_clean.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        if p_clean.strip('%_\\ ') and p_norm:
            cursor.execute(f"""
            SELECT report_date, period_id, plu, name, qty_stock, qty_sold,
                   unit_price, sales_amount, pkm, pareto_class, status,
                   COALESCE(divisi_code, '') as divisi_code
            FROM ttn_stock_history
            WHERE (plu = ? OR NORM_PLU(plu) = ? OR name LIKE ? ESCAPE '\\') AND {NOT_YCG_SQL_CONDITION}
            ORDER BY report_date ASC
            """, (p_clean, p_norm, f"%{p_esc}%"))
        else:
            cursor.execute(f"""
            SELECT report_date, period_id, plu, name, qty_stock, qty_sold,
                   unit_price, sales_amount, pkm, pareto_class, status,
                   COALESCE(divisi_code, '') as divisi_code
            FROM ttn_stock_history
            WHERE plu = ? AND {NOT_YCG_SQL_CONDITION}
            ORDER BY report_date ASC
            """, (p_clean,))
        rows = cursor.fetchall()

        results = []
        for r in rows:
            p_raw = clean_plu_raw(r['plu'])
            n_str = str(r['name'] or '').strip()
            d_code = str(r['divisi_code'] or '').strip()
            if not _is_valid_ttn_row(p_raw, n_str, d_code, ycg_modis_plus):
                continue
            stk = float(r['qty_stock'] or 0.0)
            status_meta = classify_stock_status(stk)
            db_status = str(r['status'] or '').strip().upper()
            effective_oos = status_meta['is_oos'] or (db_status == 'OOS')
            results.append({
                'report_date': r['report_date'],
                'period_id': r['period_id'],
                'plu': p_raw,
                'plu_norm': normalize_plu(p_raw),
                'name': n_str,
                'qty_stock': stk,
                'qty_sold': float(r['qty_sold'] or 0.0),
                'unit_price': float(r['unit_price'] or 0.0),
                'sales_amount': float(r['sales_amount'] or 0.0),
                'pkm': float(r['pkm'] or 0.0),
                'pareto_class': r['pareto_class'],
                'status': 'OOS' if effective_oos else 'AVAILABLE',
                'is_oos': effective_oos,
                'is_deficit': status_meta['is_deficit'],
                'stock_substatus': status_meta['substatus'],
                'status_label': status_meta['status_label'],
            })
        return results
    finally:
        conn.close()


def get_ttn_items_history_map(plu_list):
    """Batch helper returning dictionary {plu: [{'date': ..., 'stock': ..., 'status': ...}, ...]}."""
    if not plu_list:
        return {}
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        clean_norms = [_normalize_plu_nonempty(p) for p in plu_list if _normalize_plu_nonempty(p)]
        if not clean_norms:
            return {}
        placeholders = ','.join('?' for _ in clean_norms)
        cursor.execute(f"""
        SELECT plu, name, report_date, qty_stock, qty_sold, status, COALESCE(divisi_code, '') as divisi_code
        FROM ttn_stock_history
        WHERE NORM_PLU(plu) IN ({placeholders}) AND {NOT_YCG_SQL_CONDITION}
        ORDER BY report_date ASC
        """, clean_norms)
        rows = cursor.fetchall()

        history_map = {}
        for r in rows:
            p_raw = clean_plu_raw(r['plu'])
            p_norm = normalize_plu(p_raw)
            if not _is_valid_ttn_row(p_raw, r['name'], r['divisi_code'], ycg_modis_plus):
                continue
            entry = {
                'date': r['report_date'],
                'stock': float(r['qty_stock'] or 0.0),
                'qty_sold': float(r['qty_sold'] or 0.0),
                'status': r['status'],
            }
            history_map.setdefault(p_raw, []).append(entry)
            if p_norm and p_norm != p_raw:
                history_map.setdefault(p_norm, []).append(entry)
        return history_map
    finally:
        conn.close()


def get_ttn_kpi_summary(report_date=None):
    """Calculates KPI metrics for valid TTN items on a specific report date."""
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        target_date = report_date
        if not target_date:
            cursor.execute(f"SELECT MAX(report_date) as max_d FROM ttn_stock_history WHERE {NOT_YCG_SQL_CONDITION}")
            r = cursor.fetchone()
            target_date = r['max_d'] if r else None

        if not target_date:
            return {
                'report_date': None,
                'total_sku': 0,
                'in_stock_sku': 0,
                'oos_sku': 0,
                'deficit_sku': 0,
                'oos_rate_pct': 0.0,
                'total_sales': 0.0,
                'total_stock_qty': 0.0,
            }

        cursor.execute(f"""
        SELECT plu, name, qty_stock, sales_amount, status, COALESCE(divisi_code, '') as divisi_code
        FROM ttn_stock_history
        WHERE report_date = ? AND {NOT_YCG_SQL_CONDITION}
        """, (target_date,))
        rows = cursor.fetchall()

        total_sku = 0
        in_stock_sku = 0
        oos_sku = 0
        deficit_sku = 0
        total_sales = 0.0
        total_stock = 0.0
        for row in rows:
            if not _is_valid_ttn_row(row['plu'], row['name'], row['divisi_code'], ycg_modis_plus):
                continue
            total_sku += 1
            stk = float(row['qty_stock'] or 0.0)
            db_status = str(row['status'] or '').strip().upper()
            is_oos = (stk <= 0.0) or (db_status == 'OOS')
            if is_oos:
                oos_sku += 1
            else:
                in_stock_sku += 1
            if stk < 0.0:
                deficit_sku += 1
            total_sales += float(row['sales_amount'] or 0.0)
            total_stock += stk

        oos_rate = round((oos_sku / total_sku * 100.0), 2) if total_sku > 0 else 0.0
        return {
            'report_date': target_date,
            'total_sku': total_sku,
            'in_stock_sku': in_stock_sku,
            'oos_sku': oos_sku,
            'deficit_sku': deficit_sku,
            'oos_rate_pct': oos_rate,
            'total_sales': total_sales,
            'total_stock_qty': total_stock,
        }
    finally:
        conn.close()


def sort_ttn_items(
    items: List[Dict[str, Any]],
    sort_by: str = 'STATUS_URGENCY',
    low_thresh: int = 3,
) -> List[Dict[str, Any]]:
    """
    Mengurutkan daftar item TTN secara deterministik (selaras 100% dengan frontend/js/ttn.js).
    """
    if not items:
        return []
    raw_mode = str(sort_by or 'STATUS_URGENCY').strip().upper()
    mode = raw_mode if raw_mode in VALID_TTN_SORT_MODES else 'STATUS_URGENCY'
    thresh = max(1, min(50, int(low_thresh or 3)))
    pareto_rank = {'A': 0, 'B': 1, 'C': 2}

    def _status_bucket(it: Dict[str, Any]) -> int:
        stk = _safe_float(it.get('qty_stock', 0.0), 0.0)
        is_oos = bool(it.get('is_oos', False)) or stk <= 0.0 or str(it.get('status', '')).upper() == 'OOS'
        if is_oos:
            return 0
        if bool(it.get('is_low_stock', False)) or stk <= float(thresh):
            return 1
        return 2

    if mode == 'NAME_DESC':
        out = sorted(items, key=lambda it: -_safe_float(it.get('sales_amount', 0.0), 0.0))
        out.sort(key=lambda it: str(it.get('name', '') or '').strip().lower(), reverse=True)
        return out

    def _sort_key(it: Dict[str, Any]):
        stk = _safe_float(it.get('qty_stock', 0.0), 0.0)
        sales = _safe_float(it.get('sales_amount', 0.0), 0.0)
        sold = _safe_float(it.get('qty_sold', 0.0), 0.0)
        name = str(it.get('name', '') or '').strip().lower()
        jenis = str(it.get('ttn_jenis') or it.get('category_label') or 'ATK / Lainnya').strip().lower()
        p_rank = pareto_rank.get(str(it.get('pareto_class', 'C') or 'C').strip().upper(), 3)
        st = _status_bucket(it)

        if mode == 'SALES_DESC':
            return (-sales, -sold, name)
        if mode == 'SALES_ASC':
            return (sales, sold, name)
        if mode == 'STOCK_ASC':
            return (stk, -sales, name)
        if mode == 'STOCK_DESC':
            return (-stk, -sales, name)
        if mode == 'SOLD_DESC':
            return (-sold, -sales, name)
        if mode == 'SOLD_ASC':
            return (sold, sales, name)
        if mode == 'JENIS_ASC':
            return (jenis, st, -sales, name)
        if mode == 'PARETO_ASC':
            return (p_rank, -sales, name)
        if mode == 'NAME_ASC':
            return (name, -sales)
        # Default STATUS_URGENCY: Habis -> Menipis (stok terkecil) -> Tersedia (omzet terbesar)
        return (st, stk if st == 1 else 0.0, -sales, name)

    return sorted(items, key=_sort_key)


def get_ttn_stock_tracking_data(
    report_date: Optional[str] = None,
    status_filter: str = 'ALL',
    search_query: str = '',
    period_id: Optional[int] = None,
    hide_bkl: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves aggregated TTN stock tracking data for frontend API bridge.
    Joins plu_norm against custom_product_categories.ttn_jenis (fallback guess_ttn_jenis_barang),
    is_ttn_bkl (override 1-klik + deteksi otomatis Sari Roti), modis_placements, and ttn_stock_history;
    excludes YCG (incl. YCGFO02026), NON_RITEL, and regular 074xxxx false positives.
    """
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    ttn_jenis_map = _resolve_facade('get_ttn_jenis_map', get_ttn_jenis_map)()
    ttn_bkl_map = _resolve_facade('get_ttn_bkl_override_map', get_ttn_bkl_override_map)()
    pb_cfg = _resolve_facade('get_pb_settings', get_pb_settings)()
    modis_map = _resolve_facade('get_modis_placements_map', get_modis_placements_map)()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"SELECT DISTINCT report_date FROM ttn_stock_history WHERE {NOT_YCG_SQL_CONDITION} ORDER BY report_date DESC"
        )
        date_rows = cursor.fetchall()
        available_dates = [r[0] for r in date_rows]

        low_thresh = max(1, min(50, int(pb_cfg.get('ttn_low_stock_threshold', 3) or 3)))
        default_sort = str(pb_cfg.get('ttn_default_sort', 'STATUS_URGENCY') or 'STATUS_URGENCY').strip().upper()
        if default_sort not in VALID_TTN_SORT_MODES:
            default_sort = 'STATUS_URGENCY'

        if not available_dates:
            return {
                'success': True,
                'kpi': {
                    'total_sku': 0, 'in_stock_sku': 0, 'safe_stock_sku': 0,
                    'low_stock_sku': 0, 'oos_sku': 0,
                    'deficit_sku': 0, 'oos_rate_pct': 0.0, 'total_sales': 0.0,
                    'total_qty_sold': 0.0, 'total_stock_qty': 0.0, 'ttn_bkl_sku': 0,
                },
                'dates': [],
                'selected_date': None,
                'ttn_bkl_count': 0,
                'ttn_hide_bkl_default': bool(pb_cfg.get('ttn_hide_bkl_default', True)),
                'ttn_low_stock_threshold': low_thresh,
                'ttn_default_sort': default_sort,
                'items': [],
            }

        target_date = None
        if report_date and report_date in available_dates:
            target_date = report_date
        elif period_id is not None:
            cursor.execute(
                f"SELECT MAX(report_date) FROM ttn_stock_history WHERE period_id = ? AND {NOT_YCG_SQL_CONDITION}",
                (int(period_id),),
            )
            p_row = cursor.fetchone()
            if p_row and p_row[0] and p_row[0] in available_dates:
                target_date = p_row[0]
            else:
                cursor.execute("SELECT year, month_no FROM periods WHERE id = ?", (int(period_id),))
                per_row = cursor.fetchone()
                if per_row and per_row[0] and per_row[1]:
                    ym_prefix = f"{int(per_row[0]):04d}-{int(per_row[1]):02d}-"
                    for d in available_dates:
                        if str(d).startswith(ym_prefix):
                            target_date = d
                            break
        if not target_date:
            target_date = available_dates[0]

        cursor.execute(f"""
        SELECT plu, name, qty_stock, qty_sold, unit_price, sales_amount, pkm, pareto_class, status, category_code,
               COALESCE(divisi_code, '') as divisi_code
        FROM ttn_stock_history
        WHERE report_date = ? AND {NOT_YCG_SQL_CONDITION}
        ORDER BY CASE WHEN qty_stock <= 0 THEN 0 ELSE 1 END ASC, sales_amount DESC, qty_sold DESC, name ASC
        """, (target_date,))
        all_date_rows = cursor.fetchall()

        cursor.execute(f"""
        SELECT plu, name, report_date, qty_stock, qty_sold, status, COALESCE(divisi_code, '') as divisi_code
        FROM ttn_stock_history
        WHERE {NOT_YCG_SQL_CONDITION}
        ORDER BY report_date ASC
        """)
        all_hist = cursor.fetchall()
        hist_map: Dict[str, List[Dict[str, Any]]] = {}
        for r in all_hist:
            p_raw = clean_plu_raw(r[0])
            p_norm = normalize_plu(p_raw)
            if not p_norm or not _is_valid_ttn_row(p_raw, r[1], r[6], ycg_modis_plus):
                continue
            hist_map.setdefault(p_norm, []).append({
                'date': str(r[2]),
                'stock': float(r[3] or 0.0),
                'qty_sold': float(r[4] or 0.0),
                'status': str(r[5]),
            })

        status_norm = str(status_filter or 'ALL').upper().strip()
        q_clean = str(search_query or '').strip().lower()
        q_norm = _normalize_plu_nonempty(q_clean).lower() if q_clean else ''

        tot_sku = 0
        in_stk = 0
        safe_stk = 0
        low_stk = 0
        oos_sku = 0
        def_sku = 0
        tot_sales = 0.0
        tot_qty = 0.0
        tot_stock = 0.0
        ttn_bkl_count = 0
        items = []

        for r in all_date_rows:
            p_raw = clean_plu_raw(r[0])
            p_norm = normalize_plu(p_raw)
            n_str = str(r[1] or '').strip()
            d_code = str(r[10] or '').strip()
            if not _is_valid_ttn_row(p_raw, n_str, d_code, ycg_modis_plus):
                continue

            bkl_info = _resolve_ttn_bkl_info(p_raw, p_norm, n_str, ttn_bkl_map)
            if bkl_info['is_ttn_bkl']:
                ttn_bkl_count += 1
                if hide_bkl:
                    continue

            stk_val = float(r[2] or 0.0)
            sold_val = float(r[3] or 0.0)
            sales_val = float(r[5] or 0.0)
            status_meta = classify_stock_status(stk_val)
            db_status = str(r[8] or '').strip().upper()
            effective_oos = status_meta['is_oos'] or (db_status == 'OOS')
            is_low_stock = (not effective_oos) and (0.0 < stk_val <= float(low_thresh))
            simple_status = 'HABIS' if effective_oos else ('MENIPIS' if is_low_stock else 'TERSEDIA')

            tot_sku += 1
            if effective_oos:
                oos_sku += 1
            else:
                in_stk += 1
                if is_low_stock:
                    low_stk += 1
                else:
                    safe_stk += 1
            if stk_val < 0:
                def_sku += 1
            tot_sales += sales_val
            tot_qty += sold_val
            tot_stock += stk_val

            if status_norm in ('AVAILABLE', 'TERSEDIA', 'IN_STOCK') and effective_oos:
                continue
            if status_norm in ('SAFE',) and (effective_oos or is_low_stock):
                continue
            if status_norm in ('MENIPIS', 'LOW_STOCK', 'LOW') and not is_low_stock:
                continue
            if status_norm in ('OOS', 'HABIS', 'KOSONG', 'OUT_OF_STOCK') and not effective_oos:
                continue
            if q_clean:
                match_name = q_clean in n_str.lower()
                match_plu = q_clean in p_raw.lower() or (q_norm and q_norm in p_norm.lower())
                if not (match_name or match_plu):
                    continue

            saved_jenis = ttn_jenis_map.get(p_norm, '')
            jenis_val = saved_jenis if saved_jenis else guess_ttn_jenis_barang(n_str)
            rack_entries = modis_map.get(p_norm, [])

            items.append({
                'plu': p_raw,
                'plu_norm': p_norm,
                'name': n_str,
                'qty_stock': stk_val,
                'qty_sold': sold_val,
                'unit_price': float(r[4] or 0.0),
                'sales_amount': sales_val,
                'pkm': float(r[6] or 0.0),
                'pareto_class': str(r[7] or 'C'),
                'status': 'OOS' if effective_oos else 'AVAILABLE',
                'is_oos': effective_oos,
                'is_low_stock': is_low_stock,
                'stock_status_simple': simple_status,
                'is_deficit': status_meta['is_deficit'],
                'stock_substatus': 'LOW_STOCK' if is_low_stock else status_meta['substatus'],
                'status_label': 'Menipis' if is_low_stock else status_meta['status_label'],
                'category_code': str(r[9] or 'GROSIR_74'),
                'category_label': jenis_val,
                'divisi_code': d_code,
                'ttn_jenis': jenis_val,
                'is_ttn_jenis_custom': bool(saved_jenis),
                'is_ttn_bkl': bkl_info['is_ttn_bkl'],
                'ttn_bkl_supplier': bkl_info['ttn_bkl_supplier'],
                'ttn_bkl_source': bkl_info['ttn_bkl_source'],
                'modis_locations': [m['location_label'] for m in rack_entries],
                'history': hist_map.get(p_norm, []),
            })

        oos_rate = round((oos_sku / tot_sku * 100.0), 2) if tot_sku > 0 else 0.0
        return {
            'success': True,
            'kpi': {
                'total_sku': tot_sku,
                'in_stock_sku': in_stk,
                'safe_stock_sku': safe_stk,
                'low_stock_sku': low_stk,
                'oos_sku': oos_sku,
                'deficit_sku': def_sku,
                'oos_rate_pct': oos_rate,
                'total_sales': tot_sales,
                'total_qty_sold': tot_qty,
                'total_stock_qty': tot_stock,
                'ttn_bkl_sku': ttn_bkl_count,
            },
            'dates': available_dates,
            'selected_date': target_date,
            'ttn_bkl_count': ttn_bkl_count,
            'ttn_hide_bkl_default': bool(pb_cfg.get('ttn_hide_bkl_default', True)),
            'ttn_low_stock_threshold': low_thresh,
            'ttn_default_sort': default_sort,
            'items': items,
        }
    finally:
        conn.close()
