"""PB formula owner settings (pb_settings) and per-SKU overrides (pb_sku_rules) persistence."""

from typing import Any, Dict, Optional

from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_plu_nonempty,
    _safe_float,
    _safe_int,
    clean_plu_raw,
    normalize_plu,
)

VALID_PB_SORT_MODES = {
    'DISPLAY_EMPTY_FIRST',
    'PARETO_PRIORITY',
    'MODIS_ROUTE',
    'VELOCITY_DESC',
    'ORDER_DESC',
    'SALES_DESC',
    'QTY_DESC',
    'URGENCY_SALES',
}

VALID_TTN_SORT_MODES = {
    'STATUS_URGENCY',
    'DAYS_LEFT_ASC',
    'SALES_DESC',
    'SALES_ASC',
    'STOCK_ASC',
    'STOCK_DESC',
    'SOLD_DESC',
    'SOLD_ASC',
    'JENIS_ASC',
    'PARETO_ASC',
    'NAME_ASC',
    'NAME_DESC',
}

DEFAULT_PB_SETTINGS: Dict[str, Any] = {
    'default_pb_sort': 'DISPLAY_EMPTY_FIRST',
    'target_days_super_fast': 15.0,
    'target_days_fast': 12.0,
    'target_days_regular': 9.0,
    'buffer_days_super_fast': 5.0,
    'buffer_days_fast': 3.0,
    'buffer_days_regular': 1.5,
    'smart_pack_rounding': False,
    'ttn_hide_bkl_default': True,
    'ttn_low_stock_threshold': 3,
    'ttn_default_sort': 'STATUS_URGENCY',
    'ttn_stock_mode': 'AUTO',
    'ttn_safety_days': 7,
    'ttn_lead_days': 2,
    'ttn_fruit_safety_days': 5,
    'ttn_hide_service_default': True,
}


def _coerce_setting_value(key: str, raw_val: Any) -> Any:
    if key == 'default_pb_sort':
        s = str(raw_val or 'DISPLAY_EMPTY_FIRST').strip().upper()
        return s if s in VALID_PB_SORT_MODES else 'DISPLAY_EMPTY_FIRST'
    if key == 'ttn_default_sort':
        s = str(raw_val or 'STATUS_URGENCY').strip().upper()
        return s if s in VALID_TTN_SORT_MODES else 'STATUS_URGENCY'
    if key == 'ttn_stock_mode':
        s = str(raw_val or 'AUTO').strip().upper()
        return s if s in ('AUTO', 'MANUAL') else 'AUTO'
    if key in ('smart_pack_rounding', 'ttn_hide_bkl_default', 'ttn_hide_service_default'):
        if isinstance(raw_val, bool):
            return raw_val
        s = str(raw_val or '').strip().lower()
        return s in ('1', 'true', 'yes', 'on')
    if key == 'ttn_low_stock_threshold':
        iv = _safe_int(raw_val, int(DEFAULT_PB_SETTINGS[key]))
        return max(1, min(50, iv))
    if key == 'ttn_safety_days':
        v = _safe_float(raw_val, float(DEFAULT_PB_SETTINGS[key]))
        return max(3.0, min(21.0, round(v, 1)))
    if key == 'ttn_lead_days':
        v = _safe_float(raw_val, float(DEFAULT_PB_SETTINGS[key]))
        return max(1.0, min(5.0, round(v, 1)))
    if key == 'ttn_fruit_safety_days':
        v = _safe_float(raw_val, float(DEFAULT_PB_SETTINGS[key]))
        return max(2.0, min(14.0, round(v, 1)))
    if key in (
        'target_days_super_fast', 'target_days_fast', 'target_days_regular',
        'buffer_days_super_fast', 'buffer_days_fast', 'buffer_days_regular',
    ):
        default_f = float(DEFAULT_PB_SETTINGS[key])
        v = _safe_float(raw_val, default_f)
        if key.startswith('target_days'):
            return max(3.0, min(45.0, round(v, 1)))
        return max(0.5, min(14.0, round(v, 1)))
    return raw_val


def _serialize_setting_value(key: str, val: Any) -> str:
    coerced = _coerce_setting_value(key, val)
    if isinstance(coerced, bool):
        return '1' if coerced else '0'
    return str(coerced)


def get_pb_settings() -> Dict[str, Any]:
    """Mengembalikan seluruh pengaturan PB & TTN pemilik toko dengan nilai default aman."""
    _call_init_db()
    settings = dict(DEFAULT_PB_SETTINGS)
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT key, value FROM pb_settings")
        for r in cursor.fetchall():
            k = str(r['key'] or '').strip()
            if k in DEFAULT_PB_SETTINGS:
                settings[k] = _coerce_setting_value(k, r['value'])
    except Exception:
        pass
    finally:
        conn.close()
    return settings


def save_pb_settings(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Menyimpan sebagian atau seluruh pengaturan PB & TTN pemilik toko ke SQLite secara persisten."""
    _call_init_db()
    if not isinstance(updates, dict) or not updates:
        return get_pb_settings()

    payload = []
    for k, v in updates.items():
        key_clean = str(k or '').strip()
        if key_clean not in DEFAULT_PB_SETTINGS:
            continue
        payload.append((key_clean, _serialize_setting_value(key_clean, v)))

    if payload:
        conn = _call_get_connection()
        try:
            cursor = conn.cursor()
            cursor.executemany(
                """
                INSERT INTO pb_settings (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP
                """,
                payload,
            )
            conn.commit()
        finally:
            conn.close()

    return get_pb_settings()


def get_pb_sku_rules_map() -> Dict[str, Dict[str, Any]]:
    """
    Mengembalikan map override aturan per PLU dari tabel pb_sku_rules:
    {plu_norm: {'plu_raw': str, 'plu_norm': str, 'pack_size_override': int|None,
                'min_display_override': int|None, 'max_display_override': int|None}}
    """
    _call_init_db()
    conn = _call_get_connection()
    result: Dict[str, Dict[str, Any]] = {}
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT plu_norm, plu_raw, pack_size_override, min_display_override, max_display_override "
            "FROM pb_sku_rules"
        )
        for r in cursor.fetchall():
            p_norm = str(r['plu_norm'] or '').strip()
            if not p_norm:
                continue
            entry = {
                'plu_norm': p_norm,
                'plu_raw': str(r['plu_raw'] or '').strip(),
                'pack_size_override': int(r['pack_size_override']) if r['pack_size_override'] is not None else None,
                'min_display_override': int(r['min_display_override']) if r['min_display_override'] is not None else None,
                'max_display_override': int(r['max_display_override']) if r['max_display_override'] is not None else None,
            }
            result[p_norm] = entry
    except Exception:
        pass
    finally:
        conn.close()
    return result


def save_pb_sku_rule(
    plu: Any,
    pack_size_override: Optional[int] = None,
    min_display_override: Optional[int] = None,
    max_display_override: Optional[int] = None,
) -> bool:
    """
    Menyimpan override per PLU (isi dus manual, min pajangan, max pajangan).
    Jika semua nilai None / <= 0, menghapus baris override agar kembali ke deteksi otomatis.
    """
    plu_raw = clean_plu_raw(plu)
    plu_norm = _normalize_plu_nonempty(plu_raw)
    if not plu_raw or not plu_norm:
        return False
    plu_norm = normalize_plu(plu_raw)

    def _clean_opt_int(val, max_v=500):
        if val is None or val == '':
            return None
        iv = _safe_int(val, 0)
        if iv <= 0:
            return None
        return min(max_v, iv)

    pack_v = _clean_opt_int(pack_size_override, max_v=500)
    min_v = _clean_opt_int(min_display_override, max_v=500)
    max_v = _clean_opt_int(max_display_override, max_v=1000)

    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        if pack_v is None and min_v is None and max_v is None:
            cursor.execute("DELETE FROM pb_sku_rules WHERE plu_norm = ?", (plu_norm,))
        else:
            cursor.execute(
                """
                INSERT INTO pb_sku_rules (
                    plu_norm, plu_raw, pack_size_override, min_display_override, max_display_override, updated_at
                ) VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(plu_norm) DO UPDATE SET
                    plu_raw = CASE WHEN excluded.plu_raw != '' THEN excluded.plu_raw ELSE pb_sku_rules.plu_raw END,
                    pack_size_override = excluded.pack_size_override,
                    min_display_override = excluded.min_display_override,
                    max_display_override = excluded.max_display_override,
                    updated_at = CURRENT_TIMESTAMP
                """,
                (plu_norm, plu_raw, pack_v, min_v, max_v),
            )
        conn.commit()
        return True
    finally:
        conn.close()
