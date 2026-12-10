"""Master Planogram MODIS (racks and placements) CRUD and lookup queries."""

from typing import Any, Dict, List

from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_plu_nonempty,
    _safe_int,
    _safe_str,
    clean_plu_raw,
)


def replace_modis_data(
    racks: List[Dict[str, Any]],
    placements: List[Dict[str, Any]],
) -> Dict[str, int]:
    """
    Mengganti seluruh data modis_racks dan modis_placements secara atomik (COMMIT/ROLLBACK).
    Mendukung relasi one-to-many (1 PLU di banyak rak) dan menormalisasi plu_norm.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN")
        cursor.execute("DELETE FROM modis_placements")
        cursor.execute("DELETE FROM modis_racks")

        registered_racks = set()
        rack_rows = []
        for r in (racks or []):
            kode = _safe_str(r.get('kode_modis')).upper()
            if not kode:
                continue
            nama = _safe_str(r.get('nama_modis'), kode)
            sheet = _safe_str(r.get('sheet_name'))
            raw_rak = r.get('kode_rak')
            kode_rak = _safe_int(raw_rak, 0) if raw_rak not in (None, '') else None
            registered_racks.add(kode)
            rack_rows.append((kode, nama, sheet, kode_rak))

        if rack_rows:
            cursor.executemany('''
            INSERT INTO modis_racks (kode_modis, nama_modis, sheet_name, kode_rak, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(kode_modis) DO UPDATE SET
                nama_modis = excluded.nama_modis,
                sheet_name = excluded.sheet_name,
                kode_rak = excluded.kode_rak,
                updated_at = CURRENT_TIMESTAMP
            ''', rack_rows)

        placement_rows = []
        extra_racks = []
        for p in (placements or []):
            kode = _safe_str(p.get('kode_modis')).upper()
            plu_raw = clean_plu_raw(p.get('plu_raw') if p.get('plu_raw') is not None else p.get('plu'))
            plu_norm = _normalize_plu_nonempty(plu_raw)
            if not kode or not plu_norm:
                continue
            if kode not in registered_racks:
                registered_racks.add(kode)
                extra_racks.append((kode, _safe_str(p.get('nama_modis'), kode), _safe_str(p.get('sheet_name')), None))

            name_str = _safe_str(p.get('name'))
            shelfing = max(1, _safe_int(p.get('shelfing', 1), 1))
            urut = max(1, _safe_int(p.get('urut', 1), 1))
            db_qty = _safe_int(p.get('db_qty', 1), 1)
            ab_qty = _safe_int(p.get('ab_qty', 1), 1)
            placement_rows.append((kode, plu_raw, plu_norm, name_str, shelfing, urut, db_qty, ab_qty))

        if extra_racks:
            cursor.executemany('''
            INSERT INTO modis_racks (kode_modis, nama_modis, sheet_name, kode_rak, updated_at)
            VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(kode_modis) DO NOTHING
            ''', extra_racks)

        if placement_rows:
            cursor.executemany('''
            INSERT INTO modis_placements (
                kode_modis, plu_raw, plu_norm, name, shelfing, urut, db_qty, ab_qty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(kode_modis, plu_norm, shelfing, urut) DO UPDATE SET
                plu_raw = excluded.plu_raw,
                name = CASE WHEN excluded.name != '' THEN excluded.name ELSE modis_placements.name END,
                db_qty = excluded.db_qty,
                ab_qty = excluded.ab_qty
            ''', placement_rows)

        # Sinkronkan penanda YCG pada lpp_snapshot_items & ttn_stock_history untuk rak YCGFO02026
        try:
            cursor.execute('''
            UPDATE lpp_snapshot_items
            SET item_type = 'YCG'
            WHERE plu_norm IN (
                SELECT DISTINCT plu_norm FROM modis_placements WHERE UPPER(TRIM(kode_modis)) = 'YCGFO02026'
            )
            ''')
            cursor.execute('''
            DELETE FROM ttn_stock_history
            WHERE NORM_PLU(plu) IN (
                SELECT DISTINCT plu_norm FROM modis_placements WHERE UPPER(TRIM(kode_modis)) = 'YCGFO02026'
            )
            ''')
        except Exception:
            pass

        racks_count = cursor.execute("SELECT COUNT(*) FROM modis_racks").fetchone()[0]
        placements_count = cursor.execute("SELECT COUNT(*) FROM modis_placements").fetchone()[0]
        unique_plu_count = cursor.execute("SELECT COUNT(DISTINCT plu_norm) FROM modis_placements").fetchone()[0]
        conn.commit()
        return {
            'racks_count': int(racks_count or 0),
            'placements_count': int(placements_count or 0),
            'unique_plu_count': int(unique_plu_count or 0),
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_modis_summary() -> Dict[str, Any]:
    """Mengembalikan ringkasan Master MODIS beserta statistik jumlah SKU per rak."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('''
        SELECT
            r.kode_modis,
            r.nama_modis,
            r.sheet_name,
            r.kode_rak,
            r.updated_at,
            COUNT(p.id) as placement_count,
            COUNT(DISTINCT p.plu_norm) as sku_count
        FROM modis_racks r
        LEFT JOIN modis_placements p ON r.kode_modis = p.kode_modis
        GROUP BY r.kode_modis
        ORDER BY COALESCE(r.kode_rak, 9999) ASC, r.kode_modis ASC
        ''')
        racks = []
        populated_racks = 0
        last_updated = None
        for r in cursor.fetchall():
            p_cnt = int(r['placement_count'] or 0)
            s_cnt = int(r['sku_count'] or 0)
            if p_cnt > 0:
                populated_racks += 1
            upd = r['updated_at']
            if upd and (last_updated is None or str(upd) > str(last_updated)):
                last_updated = str(upd)
            racks.append({
                'kode_modis': r['kode_modis'],
                'nama_modis': r['nama_modis'],
                'sheet_name': r['sheet_name'] or '',
                'kode_rak': r['kode_rak'],
                'placement_count': p_cnt,
                'sku_count': s_cnt,
                'updated_at': upd,
            })

        tot_placements = int(cursor.execute("SELECT COUNT(*) FROM modis_placements").fetchone()[0] or 0)
        uniq_skus = int(cursor.execute("SELECT COUNT(DISTINCT plu_norm) FROM modis_placements").fetchone()[0] or 0)
        total_racks = len(racks)
        return {
            'has_data': bool(total_racks > 0 or tot_placements > 0),
            'total_racks': total_racks,
            'populated_racks': populated_racks,
            'total_placements': tot_placements,
            'unique_sku_count': uniq_skus,
            'last_updated': last_updated,
            'racks': racks,
        }
    finally:
        conn.close()


def get_modis_placements_map() -> Dict[str, List[Dict[str, Any]]]:
    """
    Mengembalikan dictionary {plu_norm: [placement_dict, ...]} untuk join cepat
    lokasi rak MODIS (mendukung 1 PLU di lebih dari 1 rak).
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute('''
        SELECT
            p.kode_modis,
            COALESCE(r.nama_modis, p.kode_modis) as nama_modis,
            COALESCE(r.sheet_name, '') as sheet_name,
            r.kode_rak,
            p.plu_raw,
            p.plu_norm,
            p.name,
            p.shelfing,
            p.urut,
            p.db_qty,
            p.ab_qty
        FROM modis_placements p
        LEFT JOIN modis_racks r ON p.kode_modis = r.kode_modis
        ORDER BY COALESCE(r.kode_rak, 9999) ASC, p.kode_modis ASC, p.shelfing ASC, p.urut ASC
        ''')
        placements_map: Dict[str, List[Dict[str, Any]]] = {}
        for row in cursor.fetchall():
            p_norm = str(row['plu_norm'] or '').strip()
            if not p_norm:
                continue
            sheet_short = str(row['sheet_name'] or '').strip() or str(row['kode_modis'] or '').strip()
            shelfing = int(row['shelfing'] or 1)
            urut = int(row['urut'] or 1)
            entry = {
                'kode_modis': str(row['kode_modis'] or '').strip(),
                'nama_modis': str(row['nama_modis'] or '').strip(),
                'sheet_name': str(row['sheet_name'] or '').strip(),
                'kode_rak': row['kode_rak'],
                'plu_raw': str(row['plu_raw'] or '').strip(),
                'plu_norm': p_norm,
                'name': str(row['name'] or '').strip(),
                'shelfing': shelfing,
                'urut': urut,
                'db_qty': int(row['db_qty'] or 1),
                'ab_qty': int(row['ab_qty'] or 1),
                'rack_short': sheet_short,
                'location_label': f"{sheet_short} • S{shelfing}-U{urut}",
            }
            placements_map.setdefault(p_norm, []).append(entry)
        return placements_map
    finally:
        conn.close()


def get_ycg_modis_plus() -> set:
    """Mengembalikan himpunan plu_norm yang terdaftar pada rak MODIS YCGFO02026."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT DISTINCT plu_norm FROM modis_placements WHERE UPPER(TRIM(kode_modis)) = 'YCGFO02026'")
        return {str(r['plu_norm']).strip() for r in cursor.fetchall() if r['plu_norm']}
    finally:
        conn.close()
