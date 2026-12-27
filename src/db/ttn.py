"""TTN (Titan / Grosir 74) stock tracking history, KPIs, and status classification."""

import datetime
import math
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.category_engine import (
    NOT_YCG_SQL_CONDITION,
    classify_item_type,
    classify_ttn_shelf_profile,
    get_ttn_bkl_supplier,
    guess_ttn_jenis_barang,
    guess_ttn_pack_size,
    is_ttn_service_item,
)
from src.db.categories import (
    get_ttn_bkl_override_map,
    get_ttn_jenis_map,
    get_ttn_service_override_map,
)
from src.db.pb_settings import (
    VALID_TTN_SORT_MODES,
    get_pb_settings,
    get_pb_sku_rules_map,
)
from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _compute_period_days_span,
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


def _resolve_ttn_service_info(
    plu_raw: str,
    plu_norm: str,
    name_str: str,
    override_map: Dict[str, int],
) -> Dict[str, Any]:
    """
    Menentukan status Jasa/Layanan khusus barang TTN
    (prioritas: override manual 1-klik -> deteksi otomatis is_ttn_service_item).
    """
    if plu_norm in override_map:
        is_svc = bool(override_map[plu_norm] == 1)
        return {
            'is_ttn_service': is_svc,
            'ttn_service_source': 'CUSTOM',
        }
    if is_ttn_service_item(plu_raw, name_str):
        return {
            'is_ttn_service': True,
            'ttn_service_source': 'AUTO',
        }
    return {
        'is_ttn_service': False,
        'ttn_service_source': 'NONE',
    }


def _item_simple_status(it: Dict[str, Any], thresh: int = 3) -> str:
    s = str(it.get('stock_status_simple') or '').strip().upper()
    if s in ('HABIS', 'DEFISIT', 'MENIPIS', 'TERSEDIA', 'KOSONG_PASIF', 'JASA'):
        return s
    if bool(it.get('is_ttn_service', False)) or str(it.get('status', '')).upper() == 'JASA':
        return 'JASA'
    stk = _safe_float(it.get('qty_stock', 0.0), 0.0)
    if stk < 0.0:
        return 'DEFISIT'
    if bool(it.get('is_passive_empty', False)):
        return 'KOSONG_PASIF'
    if bool(it.get('is_oos', False)) or stk <= 0.0 or str(it.get('status', '')).upper() == 'OOS':
        return 'HABIS'
    if bool(it.get('is_low_stock', False)) or stk <= float(thresh):
        return 'MENIPIS'
    return 'TERSEDIA'


def sort_ttn_items(
    items: List[Dict[str, Any]],
    sort_by: str = 'STATUS_URGENCY',
    low_thresh: Any = 3,
    stock_mode: str = 'AUTO',
) -> List[Dict[str, Any]]:
    """
    Mengurutkan daftar item TTN secara deterministik (selaras 100% dengan frontend/js/ttn.js).
    Mendukung pemanggilan 2-arg, 3-arg (`low_thresh` atau `stock_mode`), maupun keyword.
    """
    if not items:
        return []
    raw_mode = str(sort_by or 'STATUS_URGENCY').strip().upper()
    mode = raw_mode if raw_mode in VALID_TTN_SORT_MODES else 'STATUS_URGENCY'

    if isinstance(low_thresh, str) and low_thresh.strip().upper() in ('AUTO', 'MANUAL'):
        eff_stock_mode = low_thresh.strip().upper()
        thresh = 3
    else:
        thresh = max(1, min(50, int(low_thresh or 3)))
        eff_stock_mode = str(stock_mode or 'AUTO').strip().upper()
        if eff_stock_mode not in ('AUTO', 'MANUAL'):
            eff_stock_mode = 'AUTO'

    pareto_rank = {'A': 0, 'B': 1, 'C': 2}

    _urgency_bucket_map = {
        'HABIS': 0,
        'DEFISIT': 0,
        'MENIPIS': 1,
        'TERSEDIA': 2,
        'KOSONG_PASIF': 3,
        'JASA': 4,
    }
    _days_left_bucket_map = {
        'HABIS': 0,
        'DEFISIT': 0,
        'MENIPIS': 1,
        'TERSEDIA': 1,
        'KOSONG_PASIF': 2,
        'JASA': 3,
    }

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
        simple = _item_simple_status(it, thresh=thresh)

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
            return (jenis, _urgency_bucket_map.get(simple, 2), -sales, name)
        if mode == 'PARETO_ASC':
            return (p_rank, -sales, name)
        if mode == 'NAME_ASC':
            return (name, -sales)
        if mode == 'DAYS_LEFT_ASC':
            b = _days_left_bucket_map.get(simple, 1)
            if b == 1:
                vel = _safe_float(it.get('velocity_daily', 0.0), 0.0)
                dl_raw = it.get('days_left')
                eff_dl = 999.0 if (dl_raw is None or vel <= 0.0) else _safe_float(dl_raw, 999.0)
                return (1, eff_dl, -sales, name)
            return (b, 0.0, -sales, name)

        # Default STATUS_URGENCY
        b = _urgency_bucket_map.get(simple, 2)
        if b == 1:
            if eff_stock_mode == 'MANUAL':
                tie_val = stk
            else:
                dl_raw = it.get('days_left')
                tie_val = 999.0 if dl_raw is None else _safe_float(dl_raw, 999.0)
            return (1, tie_val, -sales, name)
        return (b, 0.0, -sales, name)

    return sorted(items, key=_sort_key)


def _parse_iso_date_safe(date_str: Any) -> Optional[datetime.date]:
    if not date_str:
        return None
    try:
        iso = _normalize_iso_date(date_str)
        return datetime.datetime.strptime(iso, '%Y-%m-%d').date()
    except Exception:
        return None


def _compute_median(values: List[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    n = len(s)
    if n % 2 == 1:
        return float(s[n // 2])
    return 0.5 * (float(s[n // 2 - 1]) + float(s[n // 2]))


def compute_ttn_stock_metrics(
    raw_items: List[Dict[str, Any]],
    target_date: str,
    pb_cfg: Optional[Dict[str, Any]] = None,
    pb_sku_rules: Optional[Dict[str, Dict[str, Any]]] = None,
    service_override_map: Optional[Dict[str, int]] = None,
    ttn_jenis_map: Optional[Dict[str, str]] = None,
    ycg_modis_plus: Optional[set] = None,
    conn: Any = None,
) -> Dict[str, Dict[str, Any]]:
    """
    Mesin internal perhitungan kecepatan jual (all-months 0.65^k + outlier guard + koreksi OOS +35%
    + bobot dinamis hari kalender + spike shift), cold-start 4-level, profil umur simpan,
    Min/Safety Stock (pcs), status v3.6.2, gap ke safety, & konversi kemasan saran beli.
    Mengembalikan mapping {plu_norm: metrics_dict}.
    """
    if not raw_items:
        return {}

    own_conn = conn is None
    if own_conn:
        _call_init_db()
        conn = _call_get_connection()

    try:
        cfg = pb_cfg if pb_cfg is not None else _resolve_facade('get_pb_settings', get_pb_settings)()
        sku_rules = pb_sku_rules if pb_sku_rules is not None else _resolve_facade('get_pb_sku_rules_map', get_pb_sku_rules_map)()
        svc_map = service_override_map if service_override_map is not None else _resolve_facade('get_ttn_service_override_map', get_ttn_service_override_map)()
        jenis_map = ttn_jenis_map if ttn_jenis_map is not None else _resolve_facade('get_ttn_jenis_map', get_ttn_jenis_map)()
        ycg_set = ycg_modis_plus if ycg_modis_plus is not None else _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()

        target_iso = _normalize_iso_date(target_date)
        target_dt = _parse_iso_date_safe(target_iso) or datetime.date.today()
        target_year = target_dt.year
        target_month = target_dt.month
        d_cal = max(1, target_dt.day)
        ym_prefix = target_iso[:7]
        month_start_str = f"{ym_prefix}-01"

        stock_mode = str(cfg.get('ttn_stock_mode', 'AUTO') or 'AUTO').strip().upper()
        if stock_mode not in ('AUTO', 'MANUAL'):
            stock_mode = 'AUTO'
        low_thresh = max(1, min(50, int(cfg.get('ttn_low_stock_threshold', 3) or 3)))
        lead_days = float(cfg.get('ttn_lead_days', 2) or 2)
        safety_days_reg = float(cfg.get('ttn_safety_days', 7) or 7)
        fruit_safety_days = float(cfg.get('ttn_fruit_safety_days', 5) or 5)

        target_norms = set()
        for it in raw_items:
            pn = str(it.get('plu_norm') or normalize_plu(it.get('plu'))).strip()
            if pn:
                target_norms.add(pn)

        cursor = conn.cursor()

        # ------------------------------------------------------------------
        # 1. All-Months Historical Velocity (MONTHLY_FULL prior to target YM)
        # ------------------------------------------------------------------
        hist_dsv_map: Dict[str, float] = {}
        periods_seen_map: Dict[str, int] = {}
        outlier_clamped_map: Dict[str, bool] = {}

        try:
            cursor.execute("PRAGMA table_info(periods)")
            p_cols = {r[1] for r in cursor.fetchall()}
            has_ptype = 'period_type' in p_cols
            has_dspan = 'days_span' in p_cols
            ptype_expr = "COALESCE(period_type, 'MONTHLY_FULL')" if has_ptype else "'MONTHLY_FULL'"
            dspan_expr = "COALESCE(days_span, 30)" if has_dspan else "30"

            cursor.execute(f"SELECT COUNT(*) FROM periods WHERE {ptype_expr} = 'MONTHLY_FULL'")
            full_cnt_row = cursor.fetchone()
            has_any_full = bool(full_cnt_row and int(full_cnt_row[0] or 0) > 0)

            where_period = "(p.year < ? OR (p.year = ? AND p.month_no < ?))"
            if has_any_full and has_ptype:
                where_period += f" AND {ptype_expr.replace('period_type', 'p.period_type')} = 'MONTHLY_FULL'"

            cursor.execute(
                f"""
                SELECT i.period_id, i.plu, i.qty_sold,
                       p.period_start, p.period_end, p.year, p.month_no,
                       {dspan_expr.replace('days_span', 'p.days_span')} AS days_span
                FROM items i
                JOIN periods p ON i.period_id = p.id
                WHERE {where_period}
                ORDER BY p.year DESC, p.month_no DESC, p.id DESC
                """,
                (target_year, target_year, target_month),
            )
            p_rows = cursor.fetchall()

            # Group by plu_norm -> ordered list of (period_id, qty_sold_sum, days_m)
            sku_period_order: Dict[str, List[int]] = {}
            sku_period_qty: Dict[Tuple[str, int], float] = {}
            period_days_cache: Dict[int, int] = {}

            for pr in p_rows:
                p_norm = normalize_plu(clean_plu_raw(pr[1]))
                if not p_norm or p_norm not in target_norms:
                    continue
                pid = int(pr[0])
                q_sold = max(0.0, _safe_float(pr[2], 0.0))
                if pid not in period_days_cache:
                    calc_d = _compute_period_days_span(pr[3], pr[4], pr[5], pr[6])
                    period_days_cache[pid] = max(1, int(calc_d or _safe_float(pr[7], 30.0) or 30))
                key = (p_norm, pid)
                if key not in sku_period_qty:
                    sku_period_order.setdefault(p_norm, []).append(pid)
                    sku_period_qty[key] = q_sold
                else:
                    sku_period_qty[key] += q_sold

            for p_norm, pids in sku_period_order.items():
                dsv_list: List[float] = []
                for pid in pids:
                    days_m = period_days_cache[pid]
                    q_m = sku_period_qty[(p_norm, pid)]
                    dsv_list.append(max(0.0, q_m) / float(days_m))

                periods_seen_map[p_norm] = len(dsv_list)
                active_dsvs = sorted(d for d in dsv_list if d > 0.0)
                dsv_clamped = list(dsv_list)
                clamped_flag = False
                if len(active_dsvs) >= 3:
                    med = _compute_median(active_dsvs)
                    if med > 0.0:
                        for idx, d_val in enumerate(dsv_clamped):
                            if d_val > 2.5 * med:
                                dsv_clamped[idx] = 2.0 * med
                                clamped_flag = True

                w_sum = 0.0
                wd_sum = 0.0
                for k, d_c in enumerate(dsv_clamped):
                    w_k = 0.65 ** k
                    w_sum += w_k
                    wd_sum += w_k * d_c
                hist_dsv_map[p_norm] = (wd_sum / w_sum) if w_sum > 0.0 else 0.0
                outlier_clamped_map[p_norm] = clamped_flag
        except Exception:
            pass

        # ------------------------------------------------------------------
        # 2. Corrupt Snapshot Detection, Valid MTD Snapshots, first_seen_ever
        # ------------------------------------------------------------------
        corrupt_dates: set = set()
        try:
            cursor.execute(
                """
                SELECT ls.report_date,
                       COUNT(li.id) AS total_rows,
                       SUM(CASE WHEN COALESCE(li.qty_akhir, 0) != 0 THEN 1 ELSE 0 END) AS nonzero_rows
                FROM lpp_snapshots ls
                LEFT JOIN lpp_snapshot_items li ON li.snapshot_id = ls.id
                GROUP BY ls.id
                """
            )
            for cr in cursor.fetchall():
                tot_r = int(cr[1] or 0)
                nz_r = int(cr[2] or 0)
                if tot_r > 20 and nz_r == 0 and cr[0]:
                    corrupt_dates.add(_normalize_iso_date(cr[0]))
        except Exception:
            pass

        try:
            cursor.execute(
                f"""
                SELECT report_date,
                       COUNT(*) AS total_rows,
                       SUM(CASE WHEN COALESCE(qty_stock, 0) != 0 THEN 1 ELSE 0 END) AS nonzero_rows
                FROM ttn_stock_history
                WHERE report_date <= ? AND {NOT_YCG_SQL_CONDITION}
                GROUP BY report_date
                """,
                (target_iso,),
            )
            for tr in cursor.fetchall():
                tot_r = int(tr[1] or 0)
                nz_r = int(tr[2] or 0)
                if tot_r > 20 and nz_r == 0 and tr[0]:
                    corrupt_dates.add(str(tr[0]))
        except Exception:
            pass

        first_seen_ever_map: Dict[str, str] = {}
        month_snapshots_set: set = set()
        # {plu_norm: {date_str: (qty_stock, qty_sold)}}
        mtd_sku_snaps: Dict[str, Dict[str, Tuple[float, float]]] = {}

        try:
            cursor.execute(
                f"""
                SELECT report_date, plu, name, qty_stock, qty_sold, COALESCE(divisi_code, '') AS divisi_code
                FROM ttn_stock_history
                WHERE report_date <= ? AND {NOT_YCG_SQL_CONDITION}
                ORDER BY report_date ASC
                """,
                (target_iso,),
            )
            for hr in cursor.fetchall():
                r_date = str(hr[0] or '').strip()
                if not r_date or r_date in corrupt_dates:
                    continue
                p_raw = clean_plu_raw(hr[1])
                p_norm = normalize_plu(p_raw)
                if not p_norm or p_norm not in target_norms:
                    continue
                if not _is_valid_ttn_row(p_raw, hr[2], hr[5], ycg_set):
                    continue

                if p_norm not in first_seen_ever_map or r_date < first_seen_ever_map[p_norm]:
                    first_seen_ever_map[p_norm] = r_date

                if r_date.startswith(f"{ym_prefix}-"):
                    month_snapshots_set.add(r_date)
                    stk_h = _safe_float(hr[3], 0.0)
                    sld_h = _safe_float(hr[4], 0.0)
                    mtd_sku_snaps.setdefault(p_norm, {})[r_date] = (stk_h, sld_h)
        except Exception:
            pass

        month_snapshots = sorted(month_snapshots_set)
        month_snap_idx = {d: idx for idx, d in enumerate(month_snapshots)}

        # ------------------------------------------------------------------
        # 3. qty_awal Lookup for target_date (lpp_snapshot_items -> pb_session_items)
        # ------------------------------------------------------------------
        qty_awal_map: Dict[str, float] = {}
        try:
            if target_iso not in corrupt_dates:
                cursor.execute(
                    """
                    SELECT li.plu_norm, li.plu, li.qty_awal
                    FROM lpp_snapshot_items li
                    JOIN lpp_snapshots ls ON li.snapshot_id = ls.id
                    WHERE ls.report_date = ?
                    """,
                    (target_iso,),
                )
                for qr in cursor.fetchall():
                    pn = str(qr[0] or '').strip() or normalize_plu(clean_plu_raw(qr[1]))
                    if pn and pn in target_norms:
                        qty_awal_map[pn] = _safe_float(qr[2], 0.0)
        except Exception:
            pass

        try:
            cursor.execute("PRAGMA table_info(pb_session_items)")
            pbs_cols = {r[1] for r in cursor.fetchall()}
            if 'qty_awal' in pbs_cols:
                cursor.execute(
                    "SELECT id, session_date FROM pb_sessions ORDER BY is_active DESC, id DESC"
                )
                matching_sess_ids = []
                for sr in cursor.fetchall():
                    s_date = sr[1]
                    if s_date and _normalize_iso_date(s_date) == target_iso:
                        matching_sess_ids.append(int(sr[0]))
                for sid in matching_sess_ids:
                    cursor.execute(
                        "SELECT plu, qty_awal FROM pb_session_items WHERE session_id = ?",
                        (sid,),
                    )
                    for pr in cursor.fetchall():
                        pn = normalize_plu(clean_plu_raw(pr[0]))
                        if pn and pn in target_norms and pn not in qty_awal_map:
                            qty_awal_map[pn] = _safe_float(pr[1], 0.0)
        except Exception:
            pass

        # ------------------------------------------------------------------
        # 4. Compute Metrics Per Item
        # ------------------------------------------------------------------
        metrics_by_norm: Dict[str, Dict[str, Any]] = {}

        for it in raw_items:
            p_raw = clean_plu_raw(it.get('plu'))
            p_norm = str(it.get('plu_norm') or normalize_plu(p_raw)).strip()
            if not p_norm:
                continue
            n_str = str(it.get('name') or '').strip()
            stk_val = _safe_float(it.get('qty_stock', 0.0), 0.0)
            sold_mtd = max(0.0, _safe_float(it.get('qty_sold', 0.0), 0.0))

            saved_jenis = jenis_map.get(p_norm, '')
            jenis_val = saved_jenis if saved_jenis else guess_ttn_jenis_barang(n_str)

            svc_info = _resolve_ttn_service_info(p_raw, p_norm, n_str, svc_map)
            is_service = svc_info['is_ttn_service']
            shelf_profile = classify_ttn_shelf_profile(
                p_raw, n_str, ttn_jenis=jenis_val, is_service=is_service
            )
            if is_service:
                shelf_profile = 'JASA'

            # Historical velocity
            hist_dsv = float(hist_dsv_map.get(p_norm, 0.0))
            periods_seen = int(periods_seen_map.get(p_norm, 0))

            # MTD snapshot stats
            sku_snaps = mtd_sku_snaps.get(p_norm, {})
            snap_count = len(sku_snaps)
            oos_snap_count = sum(1 for stk_s, _ in sku_snaps.values() if stk_s <= 0.0)
            if sku_snaps:
                first_seen_in_month = min(sku_snaps.keys())
                first_seen_sold = max(0.0, sku_snaps[first_seen_in_month][1])
                fs_idx = month_snap_idx.get(first_seen_in_month, 0)
                prev_snap_before_first = month_snapshots[fs_idx - 1] if fs_idx > 0 else None
            else:
                first_seen_in_month = None
                first_seen_sold = 0.0
                prev_snap_before_first = None

            first_seen_ever = first_seen_ever_map.get(p_norm)
            qty_awal = float(qty_awal_map.get(p_norm, 0.0))

            # 4-Level Cold-Start Active Days (gated strictly on truly new SKUs)
            is_truly_new_candidate = (
                periods_seen == 0
                and (first_seen_ever is None or first_seen_ever >= month_start_str)
            )

            is_new_item = False
            is_new_estimate = False
            is_new_cold_start = False

            if not is_truly_new_candidate:
                active_days = float(max(1, d_cal))
                cold_start_level = 0
            else:
                if qty_awal > 0.0:
                    active_days = float(max(1, d_cal))
                    cold_start_level = 1
                    is_new_item = False
                    is_new_estimate = False
                elif prev_snap_before_first is not None and first_seen_in_month is not None:
                    fs_dt = _parse_iso_date_safe(first_seen_in_month) or target_dt
                    prev_dt = _parse_iso_date_safe(prev_snap_before_first) or target_dt
                    age_min = max(1, (target_dt - fs_dt).days + 1)
                    age_max = max(age_min, (target_dt - prev_dt).days)
                    if first_seen_sold > 0.0:
                        active_days = (age_min + age_max) / 2.0
                    else:
                        active_days = float(max(4, min(age_max, age_min + 1)))
                    cold_start_level = 2
                    is_new_item = active_days <= 30.0
                    is_new_estimate = False
                else:
                    active_days = float(max(4.0, min(14.0, d_cal / 2.0)))
                    cold_start_level = 3
                    is_new_item = True
                    is_new_estimate = True

                if sold_mtd == 0.0 and active_days <= 14.0:
                    cold_start_level = 4
                    is_new_cold_start = True
                    is_new_item = True

                # Self-correction after > 30 days or once Pareto history exists
                if first_seen_ever is not None:
                    fse_dt = _parse_iso_date_safe(first_seen_ever)
                    if fse_dt is not None and (target_dt - fse_dt).days > 30:
                        is_new_item = False
                        is_new_estimate = False

            # OOS Zero-Day Adjustment (capped at +35%)
            if sold_mtd > 0.0 and snap_count >= 2 and 0 < oos_snap_count < snap_count:
                oos_ratio = oos_snap_count / float(snap_count)
                oos_adj_factor = min(1.35, 1.0 / (1.0 - oos_ratio))
            else:
                oos_adj_factor = 1.0

            raw_mtd_dsv = sold_mtd / max(1.0, active_days)
            mtd_dsv = raw_mtd_dsv * oos_adj_factor

            # Dynamic Snapshot-Day Weighting + Spike Shift
            if hist_dsv > 0.0:
                if sold_mtd == 0.0 and stk_val <= 0.0:
                    effective_dsv = hist_dsv
                else:
                    if d_cal <= 5:
                        w_mtd, w_hist = 0.20, 0.80
                    elif d_cal <= 14:
                        w_mtd, w_hist = 0.40, 0.60
                    else:
                        w_mtd, w_hist = 0.60, 0.40

                    if d_cal >= 7 and mtd_dsv > 1.5 * hist_dsv:
                        w_mtd, w_hist = 0.75, 0.25

                    effective_dsv = (w_mtd * mtd_dsv) + (w_hist * hist_dsv)
            else:
                effective_dsv = mtd_dsv

            # SKU Manual Rules
            rule = sku_rules.get(p_norm) or {}
            min_ovr = rule.get('min_display_override')
            max_ovr = rule.get('max_display_override')
            pack_ovr = rule.get('pack_size_override')
            has_custom_stock_rule = (
                min_ovr is not None or max_ovr is not None or pack_ovr is not None
            )

            # Shelf-life multipliers, Slow/Dead tier, Min/Safety Stock
            if is_service:
                velocity_tier = 'JASA'
                is_dead = False
                min_days = 0.0
                safety_days = 0.0
                auto_min_stock = 0
                auto_safety_stock = 0
                min_stock = 0
                safety_stock = 0
            else:
                if shelf_profile == 'BUAH_POTONG':
                    min_days = 1.0
                    safety_days = 2.0
                elif shelf_profile == 'BUAH_UTUH':
                    min_days = 2.0
                    safety_days = fruit_safety_days
                else:
                    min_days = lead_days + 1.0
                    safety_days = safety_days_reg

                if is_new_cold_start:
                    velocity_tier = 'NEW'
                    is_dead = False
                    auto_min_stock = 1
                    auto_safety_stock = 2
                else:
                    monthly_vel = effective_dsv * 30.0
                    if monthly_vel < 2.0 and sold_mtd < 2.0:
                        velocity_tier = 'DEAD'
                        is_dead = True
                        auto_min_stock = 0
                        auto_safety_stock = 0
                    elif monthly_vel < 5.0:
                        velocity_tier = 'SLOW'
                        is_dead = False
                        auto_min_stock = max(1, int(round(effective_dsv * min_days)))
                        auto_safety_stock = max(auto_min_stock + 1, int(round(effective_dsv * safety_days)))
                    else:
                        velocity_tier = 'ACTIVE'
                        is_dead = False
                        auto_min_stock = max(1, int(round(effective_dsv * min_days)))
                        auto_safety_stock = max(auto_min_stock + 1, int(round(effective_dsv * safety_days)))

                # Apply pb_sku_rules overrides (preserving 0 < min_stock < safety_stock)
                if min_ovr is not None and max_ovr is not None:
                    min_stock = max(1, int(min_ovr))
                    safety_stock = max(min_stock + 1, int(max_ovr))
                    is_dead = False
                elif min_ovr is not None:
                    min_stock = max(1, int(min_ovr))
                    safety_stock = max(min_stock + 1, auto_safety_stock)
                    is_dead = False
                elif max_ovr is not None:
                    safety_stock = max(2, int(max_ovr))
                    min_stock = max(1, min(auto_min_stock, safety_stock - 1))
                    is_dead = False
                else:
                    min_stock = auto_min_stock
                    safety_stock = auto_safety_stock

                if stock_mode == 'MANUAL':
                    min_stock = low_thresh
                    safety_stock = (
                        max(min_stock + 1, auto_safety_stock)
                        if max_ovr is None
                        else max(min_stock + 1, int(max_ovr))
                    )

            # Status classification
            is_passive_empty = False
            if is_service:
                simple_status = 'JASA'
                status_str = 'JASA'
                status_label = 'Jasa (Unlimited)'
                stock_substatus = 'JASA'
                is_oos = False
                is_low_stock = False
                is_deficit = False
            elif stk_val < 0.0:
                simple_status = 'DEFISIT'
                status_str = 'OOS'
                status_label = f'Cek BPB ({stk_val:g})'
                stock_substatus = 'DEFICIT'
                is_oos = True
                is_low_stock = False
                is_deficit = True
            elif stock_mode == 'MANUAL':
                if stk_val == 0.0:
                    simple_status = 'HABIS'
                    status_str = 'OOS'
                    status_label = 'Habis (OOS)'
                    stock_substatus = 'ZERO_STOCK'
                    is_oos = True
                    is_low_stock = False
                    is_deficit = False
                elif stk_val <= float(min_stock):
                    simple_status = 'MENIPIS'
                    status_str = 'AVAILABLE'
                    status_label = 'Menipis'
                    stock_substatus = 'LOW_STOCK'
                    is_oos = False
                    is_low_stock = True
                    is_deficit = False
                else:
                    simple_status = 'TERSEDIA'
                    status_str = 'AVAILABLE'
                    status_label = 'Tersedia'
                    stock_substatus = 'NORMAL'
                    is_oos = False
                    is_low_stock = False
                    is_deficit = False
            else:
                # AUTO mode
                if stk_val == 0.0 and is_dead and not is_new_cold_start:
                    simple_status = 'KOSONG_PASIF'
                    status_str = 'AVAILABLE'
                    status_label = 'Kosong Pasif'
                    stock_substatus = 'PASSIVE_EMPTY'
                    is_oos = False
                    is_low_stock = False
                    is_deficit = False
                    is_passive_empty = True
                elif stk_val == 0.0:
                    simple_status = 'HABIS'
                    status_str = 'OOS'
                    status_label = 'Habis (OOS)'
                    stock_substatus = 'ZERO_STOCK'
                    is_oos = True
                    is_low_stock = False
                    is_deficit = False
                elif stk_val > 0.0 and min_stock > 0 and stk_val <= float(min_stock):
                    simple_status = 'MENIPIS'
                    status_str = 'AVAILABLE'
                    status_label = 'Menipis'
                    stock_substatus = 'LOW_STOCK'
                    is_oos = False
                    is_low_stock = True
                    is_deficit = False
                else:
                    simple_status = 'TERSEDIA'
                    status_str = 'AVAILABLE'
                    status_label = 'Tersedia'
                    stock_substatus = 'NORMAL'
                    is_oos = False
                    is_low_stock = False
                    is_deficit = False

            velocity_daily = round(effective_dsv, 3)
            if is_service:
                days_left: Optional[float] = None
            elif stk_val <= 0.0:
                days_left = 0.0
            elif velocity_daily <= 0.0:
                days_left = 999.0
            else:
                days_left = round(stk_val / velocity_daily, 1)

            # Gap to safety & Saran Beli
            if is_service or (stock_mode == 'AUTO' and is_dead):
                gap_to_safety_pcs = 0
            else:
                gap_to_safety_pcs = max(0, int(math.ceil(safety_stock - max(0.0, stk_val))))

            if simple_status in ('HABIS', 'MENIPIS'):
                saran_beli_pcs = gap_to_safety_pcs
            else:
                saran_beli_pcs = 0

            # Pack conversion on saran_beli_pcs ONLY
            auto_pack_size, auto_pack_unit = guess_ttn_pack_size(n_str)
            if pack_ovr is not None and int(pack_ovr) > 0:
                pack_size = int(pack_ovr)
                pack_unit = auto_pack_unit if auto_pack_unit != 'pcs' else 'dus'
            else:
                pack_size = int(auto_pack_size)
                pack_unit = auto_pack_unit

            if saran_beli_pcs > 0 and pack_size > 1:
                saran_beli_packs = int(math.ceil(saran_beli_pcs / float(pack_size)))
                saran_beli_pack_pcs = int(saran_beli_packs * pack_size)
                saran_beli_label = f"{saran_beli_packs} {pack_unit} ({saran_beli_pack_pcs} pcs)"
            elif saran_beli_pcs > 0:
                saran_beli_packs = int(saran_beli_pcs)
                saran_beli_pack_pcs = int(saran_beli_pcs)
                saran_beli_label = f"+{saran_beli_pcs} pcs"
            else:
                saran_beli_packs = 0
                saran_beli_pack_pcs = 0
                saran_beli_label = ""

            # Plain-language stock_reason_text
            profile_human = {
                'JASA': 'Jasa (Unlimited)',
                'BUAH_POTONG': 'Buah Potong (2 hr)',
                'BUAH_UTUH': f'Buah Utuh ({safety_days:g} hr)',
                'REGULER': f'Reguler ({safety_days:g} hr)',
            }.get(shelf_profile, 'Reguler')

            if is_service:
                reason_text = "Item Jasa/Layanan (Unlimited) — dikecualikan dari batas stok fisik dan saran belanja."
            elif simple_status == 'DEFISIT':
                reason_text = (
                    f"Stok minus ({stk_val:g} pcs). Segera cek BPB/penerimaan yang belum masuk. "
                    f"Target aman toko: {safety_stock} pcs."
                )
            elif simple_status == 'KOSONG_PASIF':
                reason_text = (
                    f"Stok 0 pcs dan barang pasif/mati (laku {effective_dsv:.2f} pcs/hr). "
                    "Tidak diprioritaskan untuk restok otomatis."
                )
            elif is_new_cold_start:
                reason_text = (
                    f"Barang baru (usia ~{active_days:.0f} hari, belum ada penjualan). "
                    f"Diberi batas awal ringan Min {min_stock} pcs / Aman {safety_stock} pcs."
                )
            elif stock_mode == 'AUTO' and is_dead:
                reason_text = (
                    f"Perputaran sangat lambat/mati ({effective_dsv:.2f} pcs/hr). "
                    f"Stok masih ada {stk_val:g} pcs dengan batas 0/0."
                )
            else:
                adj_note = (
                    f" (koreksi OOS +{(oos_adj_factor - 1.0) * 100.0:.0f}%)"
                    if oos_adj_factor > 1.005
                    else ""
                )
                mode_note = " [Mode Manual]" if stock_mode == 'MANUAL' else f" [{profile_human}]"
                if saran_beli_pcs > 0:
                    buy_note = f" Saran beli {saran_beli_label}."
                elif gap_to_safety_pcs > 0:
                    buy_note = f" Stok di atas Min, kurang {gap_to_safety_pcs} pcs ke Aman."
                else:
                    buy_note = " Stok aman di atas target Safety."
                reason_text = (
                    f"Laku ~{effective_dsv:.2f} pcs/hr{adj_note}{mode_note}. "
                    f"Min {min_stock} pcs · Aman {safety_stock} pcs.{buy_note}"
                )

            metrics_by_norm[p_norm] = {
                'is_ttn_service': is_service,
                'ttn_service_source': svc_info['ttn_service_source'],
                'shelf_profile': shelf_profile,
                'velocity_tier': velocity_tier,
                'velocity_daily': velocity_daily,
                'hist_velocity_daily': round(hist_dsv, 3),
                'mtd_velocity_daily': round(mtd_dsv, 3),
                'oos_snap_count': oos_snap_count,
                'snap_count': snap_count,
                'oos_adj_factor': round(oos_adj_factor, 3),
                'active_days': round(active_days, 2),
                'cold_start_level': cold_start_level,
                'is_new_item': is_new_item,
                'is_new_estimate': is_new_estimate,
                'min_stock': int(min_stock),
                'safety_stock': int(safety_stock),
                'has_custom_stock_rule': has_custom_stock_rule,
                'min_display_override': min_ovr,
                'max_display_override': max_ovr,
                'pack_size': pack_size,
                'pack_unit': pack_unit,
                'pack_size_override': pack_ovr,
                'days_left': days_left,
                'saran_beli_pcs': int(saran_beli_pcs),
                'gap_to_safety_pcs': int(gap_to_safety_pcs),
                'saran_beli_packs': int(saran_beli_packs),
                'saran_beli_pack_pcs': int(saran_beli_pack_pcs),
                'saran_beli_label': saran_beli_label,
                'is_passive_empty': is_passive_empty,
                'stock_reason_text': reason_text,
                'status': status_str,
                'is_oos': is_oos,
                'is_low_stock': is_low_stock,
                'stock_status_simple': simple_status,
                'is_deficit': is_deficit,
                'stock_substatus': stock_substatus,
                'status_label': status_label,
                'ttn_jenis': jenis_val,
                'is_ttn_jenis_custom': bool(saved_jenis),
            }

        return metrics_by_norm
    finally:
        if own_conn:
            conn.close()


def get_ttn_stock_tracking_data(
    report_date: Optional[str] = None,
    status_filter: str = 'ALL',
    search_query: str = '',
    period_id: Optional[int] = None,
    hide_bkl: bool = False,
    hide_service: bool = False,
) -> Dict[str, Any]:
    """
    Retrieves aggregated TTN stock tracking data for frontend API bridge.
    Joins plu_norm against custom_product_categories.ttn_jenis (fallback guess_ttn_jenis_barang),
    is_ttn_bkl (override 1-klik + deteksi otomatis Sari Roti),
    is_ttn_service (override 1-klik + deteksi otomatis Es Batu/Air Panas/Top Up E-Money),
    pb_sku_rules, all-months velocity (0.65^k), 4-level cold-start, modis_placements, and ttn_stock_history;
    excludes YCG (incl. YCGFO02026), NON_RITEL, and regular 074xxxx false positives.
    """
    _call_init_db()
    ycg_modis_plus = _resolve_facade('get_ycg_modis_plus', get_ycg_modis_plus)()
    ttn_jenis_map = _resolve_facade('get_ttn_jenis_map', get_ttn_jenis_map)()
    ttn_bkl_map = _resolve_facade('get_ttn_bkl_override_map', get_ttn_bkl_override_map)()
    ttn_service_map = _resolve_facade('get_ttn_service_override_map', get_ttn_service_override_map)()
    pb_cfg = _resolve_facade('get_pb_settings', get_pb_settings)()
    pb_sku_rules = _resolve_facade('get_pb_sku_rules_map', get_pb_sku_rules_map)()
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
        stock_mode = str(pb_cfg.get('ttn_stock_mode', 'AUTO') or 'AUTO').strip().upper()
        if stock_mode not in ('AUTO', 'MANUAL'):
            stock_mode = 'AUTO'
        safety_days = float(pb_cfg.get('ttn_safety_days', 7.0) or 7.0)
        lead_days = float(pb_cfg.get('ttn_lead_days', 2.0) or 2.0)
        fruit_safety_days = float(pb_cfg.get('ttn_fruit_safety_days', 5.0) or 5.0)
        hide_service_default = bool(pb_cfg.get('ttn_hide_service_default', True))

        if not available_dates:
            return {
                'success': True,
                'kpi': {
                    'total_sku': 0, 'in_stock_sku': 0, 'safe_stock_sku': 0,
                    'low_stock_sku': 0, 'oos_sku': 0,
                    'deficit_sku': 0, 'oos_rate_pct': 0.0, 'total_sales': 0.0,
                    'total_qty_sold': 0.0, 'total_stock_qty': 0.0, 'ttn_bkl_sku': 0,
                    'service_sku': 0, 'passive_oos_sku': 0,
                },
                'dates': [],
                'selected_date': None,
                'ttn_bkl_count': 0,
                'ttn_hide_bkl_default': bool(pb_cfg.get('ttn_hide_bkl_default', True)),
                'ttn_service_count': 0,
                'ttn_hide_service_default': hide_service_default,
                'ttn_stock_mode': stock_mode,
                'ttn_safety_days': safety_days,
                'ttn_lead_days': lead_days,
                'ttn_fruit_safety_days': fruit_safety_days,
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

        valid_date_items: List[Dict[str, Any]] = []
        ttn_bkl_count = 0
        for r in all_date_rows:
            p_raw = clean_plu_raw(r[0])
            p_norm = normalize_plu(p_raw)
            n_str = str(r[1] or '').strip()
            d_code = str(r[10] or '').strip()
            if not p_norm or not _is_valid_ttn_row(p_raw, n_str, d_code, ycg_modis_plus):
                continue

            bkl_info = _resolve_ttn_bkl_info(p_raw, p_norm, n_str, ttn_bkl_map)
            if bkl_info['is_ttn_bkl']:
                ttn_bkl_count += 1
                if hide_bkl:
                    continue

            valid_date_items.append({
                'plu': p_raw,
                'plu_norm': p_norm,
                'name': n_str,
                'qty_stock': float(r[2] or 0.0),
                'qty_sold': float(r[3] or 0.0),
                'unit_price': float(r[4] or 0.0),
                'sales_amount': float(r[5] or 0.0),
                'pkm': float(r[6] or 0.0),
                'pareto_class': str(r[7] or 'C'),
                'db_status': str(r[8] or '').strip().upper(),
                'category_code': str(r[9] or 'GROSIR_74'),
                'divisi_code': d_code,
                'bkl_info': bkl_info,
            })

        metrics_map = compute_ttn_stock_metrics(
            valid_date_items,
            target_date=target_date,
            pb_cfg=pb_cfg,
            pb_sku_rules=pb_sku_rules,
            service_override_map=ttn_service_map,
            ttn_jenis_map=ttn_jenis_map,
            ycg_modis_plus=ycg_modis_plus,
            conn=conn,
        )

        status_norm = str(status_filter or 'ALL').upper().strip()
        q_clean = str(search_query or '').strip().lower()
        q_norm = _normalize_plu_nonempty(q_clean).lower() if q_clean else ''

        in_stk = 0
        safe_stk = 0
        low_stk = 0
        oos_sku = 0
        def_sku = 0
        passive_oos_sku = 0
        ttn_service_count = 0
        tot_sales = 0.0
        tot_qty = 0.0
        tot_stock = 0.0
        items = []

        for row_it in valid_date_items:
            p_raw = row_it['plu']
            p_norm = row_it['plu_norm']
            n_str = row_it['name']
            stk_val = row_it['qty_stock']
            sold_val = row_it['qty_sold']
            sales_val = row_it['sales_amount']
            bkl_info = row_it['bkl_info']
            m = metrics_map.get(p_norm, {})

            is_service = bool(m.get('is_ttn_service', False))
            simple_status = str(m.get('stock_status_simple') or 'TERSEDIA')

            if is_service:
                ttn_service_count += 1
                if hide_service:
                    continue
            else:
                # Physical KPI aggregation (JASA always excluded; KOSONG_PASIF excluded from active in-stock/OOS)
                tot_sales += sales_val
                tot_qty += sold_val
                tot_stock += stk_val
                if simple_status in ('HABIS', 'DEFISIT'):
                    oos_sku += 1
                    if simple_status == 'DEFISIT':
                        def_sku += 1
                elif simple_status == 'KOSONG_PASIF':
                    passive_oos_sku += 1
                elif simple_status == 'MENIPIS':
                    low_stk += 1
                    in_stk += 1
                else:
                    safe_stk += 1
                    in_stk += 1

            # status_filter contract (§3.4.1)
            if status_norm in ('AVAILABLE', 'TERSEDIA', 'IN_STOCK', 'SAFE') and simple_status != 'TERSEDIA':
                continue
            if status_norm in ('MENIPIS', 'LOW_STOCK', 'LOW') and simple_status != 'MENIPIS':
                continue
            if status_norm in ('OOS', 'HABIS', 'KOSONG', 'OUT_OF_STOCK') and simple_status not in ('HABIS', 'DEFISIT'):
                continue
            if status_norm == 'DEFISIT' and simple_status != 'DEFISIT':
                continue
            if status_norm == 'JASA' and simple_status != 'JASA':
                continue
            if status_norm == 'KOSONG_PASIF' and simple_status != 'KOSONG_PASIF':
                continue

            if q_clean:
                match_name = q_clean in n_str.lower()
                match_plu = q_clean in p_raw.lower() or (q_norm and q_norm in p_norm.lower())
                if not (match_name or match_plu):
                    continue

            jenis_val = m.get('ttn_jenis') or guess_ttn_jenis_barang(n_str)
            rack_entries = modis_map.get(p_norm, [])

            items.append({
                'plu': p_raw,
                'plu_norm': p_norm,
                'name': n_str,
                'qty_stock': stk_val,
                'qty_sold': sold_val,
                'unit_price': row_it['unit_price'],
                'sales_amount': sales_val,
                'pkm': row_it['pkm'],
                'pareto_class': row_it['pareto_class'],
                'status': m.get('status', 'AVAILABLE'),
                'is_oos': bool(m.get('is_oos', False)),
                'is_low_stock': bool(m.get('is_low_stock', False)),
                'stock_status_simple': simple_status,
                'is_deficit': bool(m.get('is_deficit', False)),
                'stock_substatus': m.get('stock_substatus', 'NORMAL'),
                'status_label': m.get('status_label', 'Tersedia'),
                'category_code': row_it['category_code'],
                'category_label': jenis_val,
                'divisi_code': row_it['divisi_code'],
                'ttn_jenis': jenis_val,
                'is_ttn_jenis_custom': bool(m.get('is_ttn_jenis_custom', False)),
                'is_ttn_bkl': bkl_info['is_ttn_bkl'],
                'ttn_bkl_supplier': bkl_info['ttn_bkl_supplier'],
                'ttn_bkl_source': bkl_info['ttn_bkl_source'],
                'modis_locations': [loc['location_label'] for loc in rack_entries],
                'history': hist_map.get(p_norm, []),
                # v3.6.2 payload fields (§4.1)
                'is_ttn_service': is_service,
                'ttn_service_source': m.get('ttn_service_source', 'NONE'),
                'shelf_profile': m.get('shelf_profile', 'REGULER'),
                'velocity_tier': m.get('velocity_tier', 'ACTIVE'),
                'velocity_daily': float(m.get('velocity_daily', 0.0)),
                'hist_velocity_daily': float(m.get('hist_velocity_daily', 0.0)),
                'mtd_velocity_daily': float(m.get('mtd_velocity_daily', 0.0)),
                'oos_snap_count': int(m.get('oos_snap_count', 0)),
                'snap_count': int(m.get('snap_count', 0)),
                'oos_adj_factor': float(m.get('oos_adj_factor', 1.0)),
                'active_days': float(m.get('active_days', 1.0)),
                'cold_start_level': int(m.get('cold_start_level', 0)),
                'is_new_item': bool(m.get('is_new_item', False)),
                'is_new_estimate': bool(m.get('is_new_estimate', False)),
                'min_stock': int(m.get('min_stock', 0)),
                'safety_stock': int(m.get('safety_stock', 0)),
                'has_custom_stock_rule': bool(m.get('has_custom_stock_rule', False)),
                'min_display_override': m.get('min_display_override'),
                'max_display_override': m.get('max_display_override'),
                'pack_size': int(m.get('pack_size', 1)),
                'pack_unit': str(m.get('pack_unit', 'pcs')),
                'pack_size_override': m.get('pack_size_override'),
                'days_left': m.get('days_left'),
                'saran_beli_pcs': int(m.get('saran_beli_pcs', 0)),
                'gap_to_safety_pcs': int(m.get('gap_to_safety_pcs', 0)),
                'saran_beli_packs': int(m.get('saran_beli_packs', 0)),
                'saran_beli_pack_pcs': int(m.get('saran_beli_pack_pcs', 0)),
                'saran_beli_label': str(m.get('saran_beli_label', '')),
                'is_passive_empty': bool(m.get('is_passive_empty', False)),
                'stock_reason_text': str(m.get('stock_reason_text', '')),
            })

        tot_sku = safe_stk + low_stk + oos_sku + passive_oos_sku
        oos_rate = round((oos_sku / tot_sku * 100.0), 2) if tot_sku > 0 else 0.0
        items = sort_ttn_items(items, sort_by=default_sort, low_thresh=low_thresh, stock_mode=stock_mode)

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
                'service_sku': ttn_service_count,
                'passive_oos_sku': passive_oos_sku,
            },
            'dates': available_dates,
            'selected_date': target_date,
            'ttn_bkl_count': ttn_bkl_count,
            'ttn_hide_bkl_default': bool(pb_cfg.get('ttn_hide_bkl_default', True)),
            'ttn_service_count': ttn_service_count,
            'ttn_hide_service_default': hide_service_default,
            'ttn_stock_mode': stock_mode,
            'ttn_safety_days': safety_days,
            'ttn_lead_days': lead_days,
            'ttn_fruit_safety_days': fruit_safety_days,
            'ttn_low_stock_threshold': low_thresh,
            'ttn_default_sort': default_sort,
            'items': items,
        }
    finally:
        conn.close()
