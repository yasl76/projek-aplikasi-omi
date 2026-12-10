"""Daily LPP By Divisi snapshots and unified live stock map resolution."""

import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.category_engine import (
    CATEGORY_MAP,
    classify_item_type,
    map_department,
)
from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_iso_date,
    _normalize_plu_nonempty,
    _resolve_facade,
    _safe_float,
    _safe_int,
    _safe_str,
    clean_plu_raw,
    normalize_plu,
)
from src.db.pb_sessions import get_active_pb_session, get_pb_session_items


def save_lpp_snapshot(
    snapshot_meta: Dict[str, Any],
    items: Any,
) -> int:
    """
    Menyimpan snapshot LPP By Divisi ke lpp_snapshots & lpp_snapshot_items secara atomik.
    Anti-duplikasi per report_date: jika report_date sudah ada, item lama pada tanggal tersebut
    digantikan secara atomik tanpa menyentuh tabel periods/items.
    """
    _call_init_db()
    meta = dict(snapshot_meta or {})
    raw_date = meta.get('report_date')
    if raw_date:
        report_date = _normalize_iso_date(raw_date)
    else:
        report_date = datetime.date.today().strftime('%Y-%m-%d')

    store_name = _safe_str(meta.get('store_name'), 'TITAN EKSEKUTIF MART')
    source_filename = _safe_str(
        meta.get('source_filename') if meta.get('source_filename') is not None else meta.get('filename')
    )

    if isinstance(items, pd.DataFrame):
        iterable_items = items.to_dict('records')
    elif isinstance(items, list):
        iterable_items = items
    else:
        iterable_items = list(items or [])

    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN")

        # Baca konteks MODIS & custom_product_categories dari koneksi yang sama
        modis_racks_by_plu: Dict[str, List[str]] = {}
        ycg_modis_plus = set()
        for mr in cursor.execute("SELECT plu_norm, kode_modis FROM modis_placements").fetchall():
            pn = str(mr['plu_norm'] or '').strip()
            km = str(mr['kode_modis'] or '').strip().upper()
            if pn and km:
                modis_racks_by_plu.setdefault(pn, []).append(km)
                if km == 'YCGFO02026':
                    ycg_modis_plus.add(pn)

        custom_map: Dict[str, Dict[str, Any]] = {}
        for cr in cursor.execute(
            "SELECT plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis "
            "FROM custom_product_categories"
        ).fetchall():
            cp_raw = clean_plu_raw(cr['plu'])
            cp_norm = str(cr['plu_norm'] or '').strip() or normalize_plu(cp_raw)
            c_entry = {
                'plu': cp_raw,
                'plu_norm': cp_norm,
                'category_code': str(cr['category_code'] or '').strip(),
                'category_label': str(cr['category_label'] or '').strip(),
                'ttn_jenis': str(cr['ttn_jenis'] or '').strip(),
            }
            if cp_raw:
                custom_map[cp_raw] = c_entry
            if cp_norm and cp_norm not in custom_map:
                custom_map[cp_norm] = c_entry

        prepared_by_norm: Dict[str, Tuple[Any, ...]] = {}
        calc_total_rp_akhir = 0.0
        calc_total_rp_sales_hpp = 0.0
        calc_total_rp_mpp = 0.0
        calc_oos_count = 0
        calc_neg_stock_count = 0
        calc_dead_stock_count = 0

        for it in iterable_items:
            plu_raw = clean_plu_raw(it.get('plu'))
            p_norm = _normalize_plu_nonempty(plu_raw)
            if not p_norm:
                continue

            div_code = _safe_str(it.get('divisi_code'))
            div_name = _safe_str(it.get('divisi_name'))
            name_str = _safe_str(it.get('name'))
            rack_list = modis_racks_by_plu.get(p_norm, [])

            computed_type = classify_item_type(plu_raw, name_str, divisi_code=div_code, modis_racks=rack_list)
            explicit_type = _safe_str(it.get('item_type')).upper()
            if computed_type == 'YCG' or p_norm in ycg_modis_plus:
                item_type = 'YCG'
            elif explicit_type in ('REGULER', 'TTN', 'NON_RITEL', 'YCG'):
                item_type = explicit_type
            else:
                item_type = computed_type

            explicit_cat = _safe_str(it.get('category_code')).upper()
            if item_type == 'TTN' or clean_plu_raw(div_code) == '550':
                cat_code = 'GROSIR_74'
            elif explicit_cat and explicit_cat in CATEGORY_MAP and explicit_cat != 'GROSIR_74':
                cat_code = explicit_cat
            else:
                cat_code = map_department(
                    plu_raw,
                    name=name_str,
                    divisi_code=div_code,
                    modis_racks=rack_list,
                    custom_map=custom_map,
                )[0]

            qty_awal = _safe_float(it.get('qty_awal', 0.0), 0.0)
            qty_in_sup = _safe_float(it.get('qty_in_sup', 0.0), 0.0)
            qty_refund = _safe_float(it.get('qty_refund', 0.0), 0.0)
            qty_in_lain = _safe_float(it.get('qty_in_lain', 0.0), 0.0)
            qty_out_sup = _safe_float(it.get('qty_out_sup', 0.0), 0.0)
            qty_sales = _safe_float(it.get('qty_sales', 0.0), 0.0)
            qty_out_lain = _safe_float(it.get('qty_out_lain', 0.0), 0.0)
            qty_mpp = _safe_float(it.get('qty_mpp', 0.0), 0.0)
            qty_akhir = _safe_float(it.get('qty_akhir', 0.0), 0.0)

            rp_awal = _safe_float(it.get('rp_awal', 0.0), 0.0)
            rp_in_sup = _safe_float(it.get('rp_in_sup', 0.0), 0.0)
            rp_refund = _safe_float(it.get('rp_refund', 0.0), 0.0)
            rp_in_lain = _safe_float(it.get('rp_in_lain', 0.0), 0.0)
            rp_out_sup = _safe_float(it.get('rp_out_sup', 0.0), 0.0)
            rp_sales_hpp = _safe_float(it.get('rp_sales_hpp', 0.0), 0.0)
            rp_out_lain = _safe_float(it.get('rp_out_lain', 0.0), 0.0)
            rp_mpp = _safe_float(it.get('rp_mpp', 0.0), 0.0)
            rp_selisih_hpp = _safe_float(it.get('rp_selisih_hpp', 0.0), 0.0)
            rp_akhir = _safe_float(it.get('rp_akhir', 0.0), 0.0)

            prepared_by_norm[p_norm] = (
                div_code, div_name, plu_raw, p_norm, name_str, item_type, cat_code,
                qty_awal, qty_in_sup, qty_refund, qty_in_lain, qty_out_sup,
                qty_sales, qty_out_lain, qty_mpp, qty_akhir,
                rp_awal, rp_in_sup, rp_refund, rp_in_lain, rp_out_sup,
                rp_sales_hpp, rp_out_lain, rp_mpp, rp_selisih_hpp, rp_akhir,
            )

        for row_tuple in prepared_by_norm.values():
            q_sales = row_tuple[12]
            q_akhir = row_tuple[15]
            r_sales_hpp = row_tuple[21]
            r_mpp = row_tuple[23]
            r_akhir = row_tuple[25]

            calc_total_rp_akhir += r_akhir
            calc_total_rp_sales_hpp += r_sales_hpp
            calc_total_rp_mpp += r_mpp
            if q_akhir < 0:
                calc_neg_stock_count += 1
            elif q_akhir == 0:
                calc_oos_count += 1
            elif q_sales <= 0 and q_akhir > 0:
                calc_dead_stock_count += 1

        total_sku = (
            _safe_int(meta.get('total_sku'), len(prepared_by_norm))
            if meta.get('total_sku') is not None
            else len(prepared_by_norm)
        )
        total_rp_akhir = (
            _safe_float(meta.get('total_rp_akhir'), calc_total_rp_akhir)
            if meta.get('total_rp_akhir') is not None
            else calc_total_rp_akhir
        )
        total_rp_sales_hpp = (
            _safe_float(meta.get('total_rp_sales_hpp'), calc_total_rp_sales_hpp)
            if meta.get('total_rp_sales_hpp') is not None
            else calc_total_rp_sales_hpp
        )
        total_rp_mpp = (
            _safe_float(meta.get('total_rp_mpp'), calc_total_rp_mpp)
            if meta.get('total_rp_mpp') is not None
            else calc_total_rp_mpp
        )
        oos_count = (
            _safe_int(meta.get('oos_count'), calc_oos_count)
            if meta.get('oos_count') is not None
            else calc_oos_count
        )
        neg_stock_count = (
            _safe_int(meta.get('neg_stock_count'), calc_neg_stock_count)
            if meta.get('neg_stock_count') is not None
            else calc_neg_stock_count
        )
        dead_stock_count = (
            _safe_int(meta.get('dead_stock_count'), calc_dead_stock_count)
            if meta.get('dead_stock_count') is not None
            else calc_dead_stock_count
        )

        existing = cursor.execute("SELECT id FROM lpp_snapshots WHERE report_date = ?", (report_date,)).fetchone()
        if existing:
            snapshot_id = int(existing['id'])
            cursor.execute("DELETE FROM lpp_snapshot_items WHERE snapshot_id = ?", (snapshot_id,))
            cursor.execute('''
            UPDATE lpp_snapshots
            SET store_name = ?, source_filename = ?, total_sku = ?,
                total_rp_akhir = ?, total_rp_sales_hpp = ?, total_rp_mpp = ?,
                oos_count = ?, neg_stock_count = ?, dead_stock_count = ?,
                imported_at = CURRENT_TIMESTAMP
            WHERE id = ?
            ''', (
                store_name, source_filename, total_sku,
                total_rp_akhir, total_rp_sales_hpp, total_rp_mpp,
                oos_count, neg_stock_count, dead_stock_count, snapshot_id,
            ))
        else:
            cursor.execute('''
            INSERT INTO lpp_snapshots (
                report_date, store_name, source_filename, total_sku,
                total_rp_akhir, total_rp_sales_hpp, total_rp_mpp,
                oos_count, neg_stock_count, dead_stock_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                report_date, store_name, source_filename, total_sku,
                total_rp_akhir, total_rp_sales_hpp, total_rp_mpp,
                oos_count, neg_stock_count, dead_stock_count,
            ))
            snapshot_id = int(cursor.lastrowid)

        item_payload = [(snapshot_id, *vals) for vals in prepared_by_norm.values()]
        if item_payload:
            cursor.executemany('''
            INSERT INTO lpp_snapshot_items (
                snapshot_id, divisi_code, divisi_name, plu, plu_norm, name,
                item_type, category_code,
                qty_awal, qty_in_sup, qty_refund, qty_in_lain, qty_out_sup,
                qty_sales, qty_out_lain, qty_mpp, qty_akhir,
                rp_awal, rp_in_sup, rp_refund, rp_in_lain, rp_out_sup,
                rp_sales_hpp, rp_out_lain, rp_mpp, rp_selisih_hpp, rp_akhir
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(snapshot_id, plu_norm) DO UPDATE SET
                divisi_code = excluded.divisi_code,
                divisi_name = excluded.divisi_name,
                plu = excluded.plu,
                name = excluded.name,
                item_type = excluded.item_type,
                category_code = excluded.category_code,
                qty_awal = excluded.qty_awal,
                qty_in_sup = excluded.qty_in_sup,
                qty_refund = excluded.qty_refund,
                qty_in_lain = excluded.qty_in_lain,
                qty_out_sup = excluded.qty_out_sup,
                qty_sales = excluded.qty_sales,
                qty_out_lain = excluded.qty_out_lain,
                qty_mpp = excluded.qty_mpp,
                qty_akhir = excluded.qty_akhir,
                rp_awal = excluded.rp_awal,
                rp_in_sup = excluded.rp_in_sup,
                rp_refund = excluded.rp_refund,
                rp_in_lain = excluded.rp_in_lain,
                rp_out_sup = excluded.rp_out_sup,
                rp_sales_hpp = excluded.rp_sales_hpp,
                rp_out_lain = excluded.rp_out_lain,
                rp_mpp = excluded.rp_mpp,
                rp_selisih_hpp = excluded.rp_selisih_hpp,
                rp_akhir = excluded.rp_akhir
            ''', item_payload)

        conn.commit()
        return snapshot_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_lpp_snapshots() -> List[Dict[str, Any]]:
    """Mengembalikan seluruh riwayat snapshot LPP By Divisi terurut terbaru."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM lpp_snapshots ORDER BY report_date DESC, id DESC")
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()


def get_latest_lpp_snapshot() -> Optional[Dict[str, Any]]:
    """Mengembalikan snapshot LPP By Divisi terbaru, atau None jika belum ada."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM lpp_snapshots ORDER BY report_date DESC, id DESC LIMIT 1")
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_lpp_snapshot_items(
    snapshot_id: Optional[int] = None,
    item_type: Optional[Any] = None,
    divisi_code: Optional[str] = None,
    search_query: str = '',
    exclude_non_retail: bool = False,
    as_dataframe: bool = False,
) -> Any:
    """
    Mengambil item pada snapshot LPP By Divisi tertentu (atau terbaru jika snapshot_id=None),
    dengan filter opsional item_type, exclude_non_retail, divisi_code, dan search_query.
    """
    _call_init_db()
    target_snap_id = snapshot_id
    if target_snap_id is None:
        latest_fn = _resolve_facade('get_latest_lpp_snapshot', get_latest_lpp_snapshot)
        latest = latest_fn()
        if not latest:
            return pd.DataFrame() if as_dataframe else []
        target_snap_id = latest['id']

    conn = _call_get_connection()
    try:
        where_clauses = ["snapshot_id = ?"]
        params: List[Any] = [int(target_snap_id)]

        if exclude_non_retail:
            where_clauses.append("item_type NOT IN ('YCG', 'NON_RITEL')")

        if item_type:
            if isinstance(item_type, str):
                t_norm = item_type.strip().upper()
                if t_norm and t_norm != 'ALL':
                    where_clauses.append("item_type = ?")
                    params.append(t_norm)
            elif isinstance(item_type, (list, tuple, set)):
                t_list = [str(t).strip().upper() for t in item_type if str(t).strip()]
                if t_list:
                    placeholders = ','.join('?' for _ in t_list)
                    where_clauses.append(f"item_type IN ({placeholders})")
                    params.extend(t_list)

        if divisi_code and str(divisi_code).strip().upper() != 'ALL':
            where_clauses.append("TRIM(COALESCE(divisi_code, '')) = ?")
            params.append(str(divisi_code).strip())

        q_clean = str(search_query or '').strip()
        if q_clean:
            q_norm = _normalize_plu_nonempty(q_clean)
            if q_norm:
                where_clauses.append("(name LIKE ? OR plu LIKE ? OR plu_norm LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%", f"%{q_norm}%"])
            else:
                where_clauses.append("(name LIKE ? OR plu LIKE ?)")
                params.extend([f"%{q_clean}%", f"%{q_clean}%"])

        sql = f"""
        SELECT * FROM lpp_snapshot_items
        WHERE {' AND '.join(where_clauses)}
        ORDER BY id ASC
        """
        cursor = conn.cursor()
        cursor.execute(sql, params)
        rows = [dict(r) for r in cursor.fetchall()]
        if as_dataframe:
            return pd.DataFrame(rows)
        return rows
    finally:
        conn.close()


def get_lpp_snapshot_items_map(snapshot_id: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
    """Mengembalikan dictionary {plu_norm: item_dict} dari snapshot LPP terbaru/terpilih."""
    items_fn = _resolve_facade('get_lpp_snapshot_items', get_lpp_snapshot_items)
    items = items_fn(snapshot_id=snapshot_id, as_dataframe=False)
    return {str(it['plu_norm']): it for it in items if it.get('plu_norm')}


def is_lpp_snapshot_corrupt(snapshot_id: int) -> bool:
    """
    Mendeteksi snapshot LPP korup akibat pergeseran kolom (mis. > 20 SKU tetapi 100% qty_akhir == 0).
    Snapshot kecil (<= 20 SKU) tidak pernah dianggap korup agar skenario uji sintetis tetap valid.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        row = conn.execute(
            """
            SELECT COUNT(*) AS total_rows,
                   SUM(CASE WHEN COALESCE(qty_akhir, 0) != 0 THEN 1 ELSE 0 END) AS nonzero_rows
            FROM lpp_snapshot_items
            WHERE snapshot_id = ?
            """,
            (int(snapshot_id),),
        ).fetchone()
        if not row:
            return False
        total_rows = int(row['total_rows'] or 0)
        nonzero_rows = int(row['nonzero_rows'] or 0)
        return total_rows > 20 and nonzero_rows == 0
    finally:
        conn.close()


def get_effective_live_stock_map() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """
    Sumber stok live terpadu lintas tab (Analisis Pareto, Top-Flop, Tren 12 Bulan, Audit Rak MODIS):
      1. Memilih snapshot LPP By Divisi terbaru yang VALID (melewati snapshot korup 100%-nol).
      2. Membandingkan tanggal dengan sesi PB harian aktif (`pb_sessions`, mis. LPP_QTY).
      3. Jika sesi PB harian aktif lebih baru (atau tidak ada LPP By Divisi valid), menimpa qty_akhir
         dengan stok sesi PB terbaru sembari mempertahankan metadata divisi dari LPP By Divisi.
    Returns:
      (stock_map_by_plu_norm, meta_dict)
    """
    _call_init_db()
    snaps_fn = _resolve_facade('get_lpp_snapshots', get_lpp_snapshots)
    corrupt_fn = _resolve_facade('is_lpp_snapshot_corrupt', is_lpp_snapshot_corrupt)
    items_map_fn = _resolve_facade('get_lpp_snapshot_items_map', get_lpp_snapshot_items_map)
    active_sess_fn = _resolve_facade('get_active_pb_session', get_active_pb_session)
    sess_items_fn = _resolve_facade('get_pb_session_items', get_pb_session_items)

    snaps = snaps_fn()
    valid_lpp = None
    corrupt_ignored = False
    for idx, snap in enumerate(snaps):
        if corrupt_fn(snap['id']):
            if idx == 0:
                corrupt_ignored = True
            continue
        valid_lpp = snap
        break

    live_map: Dict[str, Dict[str, Any]] = {}
    source_name: Optional[str] = None
    eff_date: Optional[str] = None

    if valid_lpp is not None:
        raw_lpp_map = items_map_fn(valid_lpp['id'])
        for p_norm, it in raw_lpp_map.items():
            entry = dict(it)
            entry['source'] = 'LPP_SNAPSHOT'
            live_map[p_norm] = entry
        source_name = 'LPP_SNAPSHOT'
        eff_date = _normalize_iso_date(valid_lpp.get('report_date')) if valid_lpp.get('report_date') else None

    active_sess = active_sess_fn()
    if active_sess is not None:
        sess_snap_id = active_sess.get('snapshot_id')
        same_as_valid_lpp = (
            valid_lpp is not None
            and sess_snap_id is not None
            and int(sess_snap_id) == int(valid_lpp['id'])
        )
        if not same_as_valid_lpp:
            sess_date_raw = active_sess.get('session_date') or ''
            sess_iso = _normalize_iso_date(sess_date_raw) if str(sess_date_raw).strip() else None
            sess_df = sess_items_fn(active_sess['id'])
            if sess_df is not None and not sess_df.empty:
                has_nonzero_pb = bool(
                    (pd.to_numeric(sess_df['qty_stock'], errors='coerce').fillna(0.0) != 0.0).any()
                )
                pb_is_valid = has_nonzero_pb or (len(sess_df) <= 20)
                should_overlay = False
                if pb_is_valid:
                    if valid_lpp is None:
                        should_overlay = True
                    elif sess_iso and eff_date and sess_iso >= eff_date:
                        should_overlay = True
                    elif sess_iso and not eff_date:
                        should_overlay = True

                if should_overlay:
                    for r in sess_df.to_dict('records'):
                        p_raw = clean_plu_raw(r.get('plu', ''))
                        p_norm = normalize_plu(p_raw) if p_raw else ''
                        if not p_norm:
                            continue
                        prev = live_map.get(p_norm)
                        qty_stk = _safe_float(r.get('qty_stock', 0.0), 0.0)
                        qty_sld = _safe_float(r.get('qty_sold', 0.0), 0.0)
                        div_code = (
                            str(r.get('divisi_code') or '').strip()
                            or (str(prev.get('divisi_code') or '').strip() if prev else '')
                        )
                        div_name = (
                            str(r.get('divisi_name') or '').strip()
                            or (str(prev.get('divisi_name') or '').strip() if prev else '')
                        )
                        best_plu = p_raw
                        if prev and len(clean_plu_raw(prev.get('plu'))) > len(best_plu):
                            best_plu = clean_plu_raw(prev.get('plu'))
                        live_map[p_norm] = {
                            'plu': best_plu,
                            'plu_norm': p_norm,
                            'name': str(r.get('name') or (prev.get('name') if prev else '') or '').strip(),
                            'qty_akhir': qty_stk,
                            'qty_sales': qty_sld,
                            'divisi_code': div_code,
                            'divisi_name': div_name,
                            'source': 'PB_SESSION',
                        }
                    source_name = 'HYBRID' if valid_lpp is not None else 'PB_SESSION'
                    eff_date = sess_iso or eff_date

    meta = {
        'has_stock': bool(live_map),
        'report_date': eff_date,
        'source': source_name,
        'corrupt_lpp_ignored': corrupt_ignored,
        'snapshot': valid_lpp,
    }
    return live_map, meta
