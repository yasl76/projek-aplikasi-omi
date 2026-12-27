"""Custom product category and TTN jenis barang persistence and lookups."""

from typing import Any, Dict

from src.category_engine import (
    CATEGORY_ALIASES,
    CATEGORY_MAP,
    TTN_JENIS_BARANG_OPTIONS,
    classify_product,
    get_category_label,
    get_category_metadata,
    get_standard_categories,
    is_ttn_item,
)
from src.db.connection import (
    _call_get_connection,
    _call_init_db,
    _normalize_plu_nonempty,
    clean_plu_raw,
    normalize_plu,
)


def get_custom_product_categories():
    """Mengembalikan seluruh daftar kategori produk kustom yang dipetakan oleh pengguna."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM custom_product_categories ORDER BY updated_at DESC")
        return [dict(r) for r in cursor.fetchall()]
    finally:
        conn.close()


def get_custom_product_categories_map():
    """
    Mengembalikan mapping dictionary {plu: {'category_code': ..., 'category_label': ..., 'ttn_jenis': ..., 'name': ..., 'barcode': ...}}
    yang diindeks oleh plu_raw dan plu_norm untuk pencarian cepat lintas tabel.
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis "
            "FROM custom_product_categories"
        )
        rows = cursor.fetchall()
        mapping = {}
        for r in rows:
            p_raw = clean_plu_raw(r['plu'])
            p_norm = str(r['plu_norm'] or '').strip() or normalize_plu(p_raw)
            entry = {
                'plu': p_raw,
                'plu_raw': p_raw,
                'plu_norm': p_norm,
                'barcode': str(r['barcode'] or '').strip(),
                'name': str(r['name'] or '').strip(),
                'category_code': str(r['category_code'] or '').strip(),
                'category_label': str(r['category_label'] or '').strip(),
                'ttn_jenis': str(r['ttn_jenis'] or '').strip(),
            }
            if p_raw:
                mapping[p_raw] = entry
            if p_norm and p_norm not in mapping:
                mapping[p_norm] = entry
        return mapping
    finally:
        conn.close()


def _upsert_custom_category_row(
    cursor,
    plu_clean: str,
    plu_norm: str,
    bc_clean: str,
    name_clean: str,
    code_clean: str,
    label_clean: str,
    ttn_jenis_clean: str,
    is_ttn_jenis_only: bool,
):
    target_plu = plu_clean
    if plu_norm:
        cursor.execute(
            "SELECT plu FROM custom_product_categories WHERE plu = ? OR (plu_norm != '' AND plu_norm = ?) LIMIT 1",
            (plu_clean, plu_norm),
        )
        existing = cursor.fetchone()
        if existing:
            existing_plu = str(existing['plu'] or '').strip()
            if existing_plu and existing_plu != plu_clean:
                if len(plu_clean) > len(existing_plu):
                    cursor.execute(
                        "UPDATE custom_product_categories SET plu = ? WHERE plu = ?",
                        (plu_clean, existing_plu),
                    )
                    target_plu = plu_clean
                else:
                    target_plu = existing_plu

    if is_ttn_jenis_only:
        cursor.execute('''
        INSERT INTO custom_product_categories (plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(plu) DO UPDATE SET
            plu_norm = CASE WHEN excluded.plu_norm != '' THEN excluded.plu_norm ELSE custom_product_categories.plu_norm END,
            ttn_jenis = CASE WHEN excluded.ttn_jenis != '' THEN excluded.ttn_jenis ELSE custom_product_categories.ttn_jenis END,
            name = CASE WHEN excluded.name != '' THEN excluded.name ELSE custom_product_categories.name END,
            barcode = CASE WHEN excluded.barcode != '' THEN excluded.barcode ELSE custom_product_categories.barcode END,
            updated_at = CURRENT_TIMESTAMP
        ''', (target_plu, plu_norm, bc_clean, name_clean, code_clean, label_clean, ttn_jenis_clean))
    else:
        cursor.execute('''
        INSERT INTO custom_product_categories (plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
        ON CONFLICT(plu) DO UPDATE SET
            plu_norm = CASE WHEN excluded.plu_norm != '' THEN excluded.plu_norm ELSE custom_product_categories.plu_norm END,
            category_code = excluded.category_code,
            category_label = excluded.category_label,
            ttn_jenis = CASE WHEN excluded.ttn_jenis != '' THEN excluded.ttn_jenis ELSE custom_product_categories.ttn_jenis END,
            name = CASE WHEN excluded.name != '' THEN excluded.name ELSE custom_product_categories.name END,
            barcode = CASE WHEN excluded.barcode != '' THEN excluded.barcode ELSE custom_product_categories.barcode END,
            updated_at = CURRENT_TIMESTAMP
        ''', (target_plu, plu_norm, bc_clean, name_clean, code_clean, label_clean, ttn_jenis_clean))

        if plu_norm:
            cursor.execute(
                "UPDATE items SET category_code = ?, category_label = ? WHERE NORM_PLU(plu) = ?",
                (code_clean, label_clean, plu_norm),
            )
            cursor.execute(
                "UPDATE pb_session_items SET category_code = ?, category_label = ? WHERE NORM_PLU(plu) = ?",
                (code_clean, label_clean, plu_norm),
            )
            cursor.execute(
                "UPDATE lpp_snapshot_items SET category_code = ? WHERE plu_norm = ?",
                (code_clean, plu_norm),
            )


def save_custom_product_category(plu, *args, **kwargs):
    """
    Menyimpan atau memperbarui pemetaan kategori kustom (8 Departemen) atau Jenis Barang TTN.
    Mendukung berbagai format pemanggilan:
    1. save_custom_product_category(plu, name, category_code, category_label)
    2. save_custom_product_category(plu, category_code, category_label=None, name=None, barcode=None, ttn_jenis=None)
    3. save_custom_product_category(plu, 'TTN_JENIS', 'Susu', name='...')
    """
    _call_init_db()

    plu_clean = clean_plu_raw(plu)
    plu_norm = _normalize_plu_nonempty(plu_clean)
    if not plu_clean or not plu_norm:
        return False

    name_clean = str(kwargs.get('name') or '').strip()
    bc_clean = str(kwargs.get('barcode') or '').strip()
    code_clean = str(kwargs.get('category_code') or '').strip().upper()
    label_clean = str(kwargs.get('category_label') or '').strip()
    ttn_jenis_clean = str(kwargs.get('ttn_jenis') or '').strip()

    if len(args) == 3:
        a0 = str(args[0] or '').strip()
        a1 = str(args[1] or '').strip()
        a2 = str(args[2] or '').strip()
        a0_up = a0.upper()
        a1_up = a1.upper()
        if (
            a0_up in CATEGORY_MAP
            or a0_up in CATEGORY_ALIASES
            or a0_up == 'TTN_JENIS'
            or a0 in TTN_JENIS_BARANG_OPTIONS
        ) and not (a1_up in CATEGORY_MAP or a1_up in CATEGORY_ALIASES):
            code_clean = a0_up
            label_clean = a1
            name_clean = a2
        else:
            name_clean = a0
            code_clean = a1_up
            label_clean = a2
    elif len(args) == 2:
        arg0_str = str(args[0] or '').strip()
        arg0_up = arg0_str.upper()
        if arg0_up in CATEGORY_MAP or arg0_up in CATEGORY_ALIASES or arg0_up == 'TTN_JENIS':
            code_clean = arg0_up
            label_clean = str(args[1] or '').strip()
        elif arg0_str in TTN_JENIS_BARANG_OPTIONS:
            code_clean = 'TTN_JENIS'
            label_clean = arg0_str
            ttn_jenis_clean = arg0_str
            name_clean = str(args[1] or '').strip()
        else:
            name_clean = arg0_str
            code_clean = str(args[1] or '').strip().upper()
    elif len(args) == 1:
        arg0_str = str(args[0] or '').strip()
        if arg0_str in TTN_JENIS_BARANG_OPTIONS:
            ttn_jenis_clean = arg0_str
            code_clean = 'TTN_JENIS'
            label_clean = arg0_str
        elif arg0_str.upper() in CATEGORY_MAP or arg0_str.upper() in CATEGORY_ALIASES or arg0_str.upper() == 'TTN_JENIS':
            code_clean = arg0_str.upper()
        else:
            name_clean = arg0_str

    if not ttn_jenis_clean:
        if label_clean in TTN_JENIS_BARANG_OPTIONS:
            ttn_jenis_clean = label_clean
        elif code_clean == 'TTN_JENIS' and label_clean:
            ttn_jenis_clean = label_clean
        elif is_ttn_item(plu_clean, name_clean) and label_clean:
            ttn_jenis_clean = label_clean

    is_ttn_jenis_only = bool(ttn_jenis_clean and code_clean in ('', 'TTN_JENIS', 'GROSIR_74', 'PLU_74'))
    if is_ttn_jenis_only:
        code_clean = 'GROSIR_74'
        label_clean = get_category_label('GROSIR_74')
    else:
        if code_clean in CATEGORY_ALIASES:
            code_clean = CATEGORY_ALIASES[code_clean]
        if not code_clean:
            code_clean = 'GENERAL'
        if not label_clean:
            label_clean = get_category_label(code_clean)

    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        _upsert_custom_category_row(
            cursor,
            plu_clean=plu_clean,
            plu_norm=plu_norm,
            bc_clean=bc_clean,
            name_clean=name_clean,
            code_clean=code_clean,
            label_clean=label_clean,
            ttn_jenis_clean=ttn_jenis_clean,
            is_ttn_jenis_only=is_ttn_jenis_only,
        )
        conn.commit()
        return True
    finally:
        conn.close()


def save_custom_product_categories_batch(mappings_list):
    """
    Menyimpan pemetaan kategori produk massal (8 Departemen maupun Jenis Barang TTN).
    mappings_list format: [{'plu': '...', 'category_code': '...', 'name': '...', 'barcode': '...', 'ttn_jenis': '...'}, ...]
    """
    if not mappings_list:
        return 0
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        count = 0
        for item in mappings_list:
            plu_clean = clean_plu_raw(item.get('plu'))
            plu_norm = _normalize_plu_nonempty(plu_clean)
            if not plu_clean or not plu_norm:
                continue
            raw_code = str(item.get('category_code') or '').upper().strip()
            raw_label = str(item.get('category_label') or '').strip()
            name_clean = str(item.get('name') or '').strip()
            bc_clean = str(item.get('barcode') or '').strip()
            ttn_jenis_clean = str(item.get('ttn_jenis') or '').strip()
            if not ttn_jenis_clean:
                if raw_label in TTN_JENIS_BARANG_OPTIONS:
                    ttn_jenis_clean = raw_label
                elif raw_code == 'TTN_JENIS' and raw_label:
                    ttn_jenis_clean = raw_label
                elif is_ttn_item(plu_clean, name_clean) and raw_label:
                    ttn_jenis_clean = raw_label

            is_ttn_jenis_only = bool(ttn_jenis_clean and raw_code in ('', 'TTN_JENIS', 'GROSIR_74', 'PLU_74'))
            if is_ttn_jenis_only:
                code_clean = 'GROSIR_74'
                label_clean = raw_label or get_category_label('GROSIR_74')
            else:
                norm_meta = get_category_metadata(raw_code or 'GENERAL')
                code_clean = norm_meta['code']
                label_clean = raw_label or (
                    get_category_label(code_clean) if code_clean in CATEGORY_MAP else norm_meta['label']
                )
            _upsert_custom_category_row(
                cursor,
                plu_clean=plu_clean,
                plu_norm=plu_norm,
                bc_clean=bc_clean,
                name_clean=name_clean,
                code_clean=code_clean,
                label_clean=label_clean,
                ttn_jenis_clean=ttn_jenis_clean,
                is_ttn_jenis_only=is_ttn_jenis_only,
            )
            count += 1

        conn.commit()
        return count
    finally:
        conn.close()


def save_ttn_jenis_barang(plu: Any, ttn_jenis: Any, name: Any = '') -> bool:
    """Menyimpan pilihan Jenis Barang TTN secara permanen per PLU ke custom_product_categories."""
    jenis_str = str(ttn_jenis or '').strip()
    if not jenis_str:
        return False
    return save_custom_product_category(
        plu,
        category_code='TTN_JENIS',
        category_label=jenis_str,
        name=str(name or '').strip(),
        ttn_jenis=jenis_str,
    )


def get_ttn_jenis_map() -> Dict[str, str]:
    """Mengembalikan dictionary {plu_norm: ttn_jenis} dari custom_product_categories."""
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT plu, plu_norm, ttn_jenis FROM custom_product_categories "
            "WHERE ttn_jenis IS NOT NULL AND TRIM(ttn_jenis) != ''"
        )
        res: Dict[str, str] = {}
        for r in cursor.fetchall():
            p_norm = str(r['plu_norm'] or '').strip() or normalize_plu(r['plu'])
            j_val = str(r['ttn_jenis'] or '').strip()
            if p_norm and j_val:
                res[p_norm] = j_val
        return res
    finally:
        conn.close()


def get_ttn_bkl_override_map() -> Dict[str, int]:
    """
    Mengembalikan map override manual BKL khusus TTN dari custom_product_categories:
    {plu_norm: 1 (dipaksa BKL) | 0 (dipaksa Non-BKL)}. Baris bernilai NULL tidak disertakan (ikut deteksi otomatis).
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT plu, plu_norm, is_ttn_bkl FROM custom_product_categories "
            "WHERE is_ttn_bkl IS NOT NULL"
        )
        res: Dict[str, int] = {}
        for r in cursor.fetchall():
            p_norm = str(r['plu_norm'] or '').strip() or normalize_plu(r['plu'])
            if p_norm:
                res[p_norm] = 1 if int(r['is_ttn_bkl']) != 0 else 0
        return res
    except Exception:
        return {}
    finally:
        conn.close()


def set_ttn_bkl_override(plu: Any, is_bkl: Any, name: Any = '') -> bool:
    """
    Menyimpan override manual status BKL khusus barang TTN secara permanen di custom_product_categories.
    - is_bkl = True / 1  -> tandai sebagai BKL TTN (disembunyikan saat toggle aktif)
    - is_bkl = False / 0 -> tandai sebagai Non-BKL TTN (selalu tampil)
    - is_bkl = None      -> reset ke deteksi otomatis (Sari Roti)
    """
    plu_clean = clean_plu_raw(plu)
    plu_norm = _normalize_plu_nonempty(plu_clean)
    if not plu_clean or not plu_norm:
        return False

    if is_bkl is None or str(is_bkl).strip().lower() in ('none', 'null', 'auto', ''):
        bkl_val = None
    elif isinstance(is_bkl, str):
        bkl_val = 1 if is_bkl.strip().lower() in ('1', 'true', 'yes', 'y', 'bkl') else 0
    else:
        bkl_val = 1 if bool(is_bkl) else 0

    name_clean = str(name or '').strip()
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        target_plu = plu_clean
        cursor.execute(
            "SELECT plu FROM custom_product_categories WHERE plu = ? OR (plu_norm != '' AND plu_norm = ?) LIMIT 1",
            (plu_clean, plu_norm),
        )
        existing = cursor.fetchone()
        if existing:
            target_plu = str(existing['plu'] or '').strip() or plu_clean
            cursor.execute(
                """
                UPDATE custom_product_categories
                SET is_ttn_bkl = ?,
                    plu_norm = CASE WHEN plu_norm IS NULL OR plu_norm = '' THEN ? ELSE plu_norm END,
                    name = CASE WHEN ? != '' THEN ? ELSE name END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE plu = ?
                """,
                (bkl_val, plu_norm, name_clean, name_clean, target_plu),
            )
        else:
            cursor.execute(
                """
                INSERT INTO custom_product_categories (
                    plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis, is_ttn_bkl, updated_at
                ) VALUES (?, ?, '', ?, 'GROSIR_74', ?, '', ?, CURRENT_TIMESTAMP)
                """,
                (target_plu, plu_norm, name_clean, get_category_label('GROSIR_74'), bkl_val),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def get_ttn_service_override_map() -> Dict[str, int]:
    """
    Mengembalikan map override manual Jasa/Service khusus TTN dari custom_product_categories:
    {plu_norm: 1 (dipaksa Jasa) | 0 (dipaksa Non-Jasa)}. Baris bernilai NULL tidak disertakan (ikut deteksi otomatis).
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT plu, plu_norm, is_ttn_service FROM custom_product_categories "
            "WHERE is_ttn_service IS NOT NULL"
        )
        res: Dict[str, int] = {}
        for r in cursor.fetchall():
            p_norm = str(r['plu_norm'] or '').strip() or normalize_plu(r['plu'])
            if p_norm:
                res[p_norm] = 1 if int(r['is_ttn_service']) != 0 else 0
        return res
    except Exception:
        return {}
    finally:
        conn.close()


def set_ttn_service_override(plu: Any, is_service: Any, name: Any = '') -> bool:
    """
    Menyimpan override manual status Jasa/Service khusus barang TTN secara permanen di custom_product_categories.
    - is_service = True / 1  -> tandai sebagai Jasa TTN (unlimited, tanpa Min/Safety & disembunyikan saat toggle aktif)
    - is_service = False / 0 -> tandai sebagai Non-Jasa TTN (barang fisik)
    - is_service = None      -> reset ke deteksi otomatis (is_ttn_service_item)
    """
    plu_clean = clean_plu_raw(plu)
    plu_norm = _normalize_plu_nonempty(plu_clean)
    if not plu_clean or not plu_norm:
        return False

    if is_service is None or str(is_service).strip().lower() in ('none', 'null', 'auto', ''):
        service_val = None
    elif isinstance(is_service, str):
        service_val = 1 if is_service.strip().lower() in ('1', 'true', 'yes', 'y', 'jasa', 'service') else 0
    else:
        service_val = 1 if bool(is_service) else 0

    name_clean = str(name or '').strip()
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        target_plu = plu_clean
        cursor.execute(
            "SELECT plu FROM custom_product_categories WHERE plu = ? OR (plu_norm != '' AND plu_norm = ?) LIMIT 1",
            (plu_clean, plu_norm),
        )
        existing = cursor.fetchone()
        if existing:
            target_plu = str(existing['plu'] or '').strip() or plu_clean
            cursor.execute(
                """
                UPDATE custom_product_categories
                SET is_ttn_service = ?,
                    plu_norm = CASE WHEN plu_norm IS NULL OR plu_norm = '' THEN ? ELSE plu_norm END,
                    name = CASE WHEN ? != '' THEN ? ELSE name END,
                    updated_at = CURRENT_TIMESTAMP
                WHERE plu = ?
                """,
                (service_val, plu_norm, name_clean, name_clean, target_plu),
            )
        else:
            cursor.execute(
                """
                INSERT INTO custom_product_categories (
                    plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis, is_ttn_service, updated_at
                ) VALUES (?, ?, '', ?, 'GROSIR_74', ?, '', ?, CURRENT_TIMESTAMP)
                """,
                (target_plu, plu_norm, name_clean, get_category_label('GROSIR_74'), service_val),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def get_product_category(plu, name=None):
    """
    Mengembalikan dict kategori lengkap untuk satu produk, mengecek pemetaan kustom terlebih dahulu.
    Jika name kosong/None, otomatis mencari nama dan kategori tersimpan dari database.
    """
    _call_init_db()
    plu_clean = clean_plu_raw(plu)
    plu_norm = normalize_plu(plu_clean)
    custom_map = get_custom_product_categories_map()
    custom_entry = custom_map.get(plu_clean) or custom_map.get(plu_norm)
    if custom_entry and str(custom_entry.get('category_code') or '').upper() not in ('', 'TTN_JENIS'):
        return classify_product(plu_clean, name or custom_entry.get('name'), custom_map)

    # Jika nama tidak diberikan, cek di database items, lpp_snapshot_items, atau pb_session_items
    if not name and plu_norm:
        conn = _call_get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name, category_code, category_label FROM items "
                "WHERE NORM_PLU(plu) = ? AND (name IS NOT NULL AND name != '') ORDER BY id DESC LIMIT 1",
                (plu_norm,),
            )
            row = cursor.fetchone()
            if not row:
                cursor.execute(
                    "SELECT name, category_code, category_label FROM pb_session_items "
                    "WHERE NORM_PLU(plu) = ? AND (name IS NOT NULL AND name != '') ORDER BY id DESC LIMIT 1",
                    (plu_norm,),
                )
                row = cursor.fetchone()
            if not row:
                cursor.execute(
                    "SELECT name, category_code, '' as category_label FROM lpp_snapshot_items "
                    "WHERE plu_norm = ? AND (name IS NOT NULL AND name != '') ORDER BY id DESC LIMIT 1",
                    (plu_norm,),
                )
                row = cursor.fetchone()
        finally:
            conn.close()

        if row:
            discovered_name = row['name']
            stored_code = str(row['category_code'] or '').strip()
            if stored_code and stored_code != 'GENERAL' and not (
                stored_code in ('GROSIR_74', 'PLU_74') and not is_ttn_item(plu_clean, discovered_name)
            ):
                meta = get_category_metadata(stored_code)
                return {
                    'category_code': meta['code'],
                    'category_label': row['category_label'] or meta['label'],
                    'icon': meta['icon'],
                    'confidence': 1.0,
                    'rule_source': 'DATABASE_EXISTING_RECORD',
                    'is_unclassified': False,
                }
            return classify_product(plu_clean, discovered_name, custom_map)

    return classify_product(plu_clean, name, custom_map)


def get_distinct_product_categories(period_id=None):
    """
    Mengembalikan daftar kategori produk ritel standar (8 Departemen) beserta jumlah SKU dan total omset.
    Format: [{'code': 'ROKOK', 'label': 'Rokok & Tembakau', 'icon': '🚬', 'sku_count': 150, 'sales_amount': 25000000}, ...]
    """
    _call_init_db()
    conn = _call_get_connection()
    try:
        cursor = conn.cursor()
        if period_id:
            query = '''
                SELECT category_code, category_label, COUNT(DISTINCT NORM_PLU(plu)) as sku_count, SUM(sales_amount) as total_sales
                FROM items
                WHERE period_id = ?
                GROUP BY category_code
            '''
            cursor.execute(query, (period_id,))
        else:
            query = '''
                SELECT category_code, category_label, COUNT(DISTINCT NORM_PLU(plu)) as sku_count, SUM(sales_amount) as total_sales
                FROM items
                GROUP BY category_code
            '''
            cursor.execute(query)

        rows = cursor.fetchall()
    finally:
        conn.close()

    row_map = {r['category_code']: r for r in rows if r['category_code']}

    results = []
    for cat in get_standard_categories():
        code = cat['code']
        matched = row_map.get(code)
        sku_count = int(matched['sku_count']) if matched else 0
        total_sales = float(matched['total_sales'] or 0.0) if matched else 0.0
        results.append({
            'code': code,
            'label': cat['label'],
            'icon': cat['icon'],
            'description': cat['description'],
            'sku_count': sku_count,
            'sales_amount': total_sales,
        })
    return results
