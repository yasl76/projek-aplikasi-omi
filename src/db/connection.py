"""Database connection, path resolution, schema initialization, and core normalization helpers."""

import calendar
import datetime
import math
import os
import re
import shutil
import sqlite3
import stat
import sys
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from src.category_engine import (
    CATEGORY_ALIASES,
    CATEGORY_MAP,
    LPP_DIVISI_DEPT_MAP,
    MODIS_RACK_DEPT_MAP,
    NOT_TTN_SQL_CONDITION,
    NOT_YCG_SQL_CONDITION,
    TTN_JENIS_BARANG_OPTIONS,
    TTN_SQL_CONDITION,
    classify_item_type,
    classify_product,
    classify_product_code,
    get_category_icon,
    get_category_label,
    get_category_metadata,
    get_standard_categories,
    guess_ttn_jenis_barang,
    is_non_ritel_item,
    is_ttn_item,
    is_ycg_excluded,
    map_department,
)


def _resolve_facade(name: str, default: Any) -> Any:
    """Resolve a symbol from src.database if loaded, preserving monkey-patch compatibility."""
    facade = sys.modules.get('src.database')
    if facade is not None:
        return getattr(facade, name, default)
    return default


def _get_base_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    env_root = os.environ.get('PARETO_APP_ROOT')
    if env_root and str(env_root).strip():
        return os.path.abspath(str(env_root).strip())
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _is_dir_writable(path):
    """Memeriksa apakah direktori dapat dibuat dan memiliki izin tulis (writable)."""
    try:
        os.makedirs(path, exist_ok=True)
        test_file = os.path.join(path, f'.perm_test_{os.getpid()}')
        with open(test_file, 'w') as f:
            f.write('1')
        if os.path.exists(test_file):
            os.remove(test_file)
        return True
    except Exception:
        return False


def _is_file_writable(file_path):
    """Memeriksa apakah file yang sudah ada dapat dibuka untuk penulisan."""
    try:
        with open(file_path, 'a+b'):
            pass
        return True
    except Exception:
        return False


def get_db_path():
    facade = sys.modules.get('src.database')
    if facade is not None and hasattr(facade, 'DB_PATH'):
        facade_db_path = getattr(facade, 'DB_PATH')
        if facade_db_path and facade_db_path != DB_PATH:
            return facade_db_path

    custom_path = os.environ.get('PARETO_DB_PATH')
    if custom_path:
        return custom_path

    dir_writable_fn = (
        getattr(facade, '_is_dir_writable', _is_dir_writable)
        if facade is not None
        else _is_dir_writable
    )
    file_writable_fn = (
        getattr(facade, '_is_file_writable', _is_file_writable)
        if facade is not None
        else _is_file_writable
    )
    base_dir_fn = (
        getattr(facade, '_get_base_dir', _get_base_dir)
        if facade is not None
        else _get_base_dir
    )

    if getattr(sys, 'frozen', False):
        exe_dir = os.path.dirname(sys.executable)
        local_data_dir = os.path.join(exe_dir, 'data')
        local_db_path = os.path.join(local_data_dir, 'pareto_store.db')
        if dir_writable_fn(local_data_dir):
            if not os.path.exists(local_db_path) or file_writable_fn(local_db_path):
                return local_db_path

        # Fallback default Windows user AppData
        appdata = os.environ.get('APPDATA')
        if not appdata:
            appdata = os.path.join(
                os.environ.get('USERPROFILE', os.path.expanduser('~')),
                'AppData',
                'Roaming',
            )
        return os.path.join(appdata, 'SistemParetoToko', 'data', 'pareto_store.db')
    else:
        base_dir = base_dir_fn()
        return os.path.join(base_dir, 'data', 'pareto_store.db')


BASE_DIR = _get_base_dir()
DB_PATH: Optional[str] = None
DB_PATH = get_db_path()
_INITIALIZED_DB_PATHS = set()


def set_db_path(path=None):
    global DB_PATH
    _INITIALIZED_DB_PATHS.clear()
    if path:
        os.environ['PARETO_DB_PATH'] = path
    else:
        os.environ.pop('PARETO_DB_PATH', None)

    facade = sys.modules.get('src.database')
    if facade is not None and hasattr(facade, 'DB_PATH') and getattr(facade, 'DB_PATH') != DB_PATH:
        facade.DB_PATH = DB_PATH

    DB_PATH = get_db_path()

    if facade is not None:
        facade.DB_PATH = DB_PATH
    pkg = sys.modules.get('src.db')
    if pkg is not None:
        pkg.DB_PATH = DB_PATH
    return DB_PATH


MONTH_NAMES = [
    'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun',
    'Jul', 'Ags', 'Sep', 'Okt', 'Nov', 'Des',
]

MONTH_FULL_NAMES = [
    'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember',
]


def clean_plu_raw(val: Any) -> str:
    """
    Membersihkan PLU mentah dari spasi, apostrof Excel ('), dan akhiran float '.0'
    sambil mempertahankan leading zeros (mis. '0007770') untuk tampilan & Copy POS.
    """
    if val is None:
        return ""
    try:
        if pd.isna(val):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(val, float):
        if not math.isfinite(val):
            return ""
        s = str(int(val)) if val.is_integer() else str(val)
    else:
        s = str(val)
    s = s.strip().strip("'").strip()
    if re.match(r'^\d+\.0+$', s):
        s = s.split('.', 1)[0]
    return s.strip().strip("'").strip()


def normalize_plu(val: Any) -> str:
    """
    Kunci join lintas tabel (Pareto x LPP x MODIS):
    re.sub(r"[^0-9A-Za-z]", "", clean_plu_raw(val)).lstrip('0') or '0'
    """
    raw = clean_plu_raw(val)
    return re.sub(r"[^0-9A-Za-z]", "", raw).lstrip('0') or '0'


def _normalize_plu_nonempty(val: Any) -> str:
    raw = clean_plu_raw(val)
    if not raw:
        return ""
    alnum = re.sub(r"[^0-9A-Za-z]", "", raw)
    if not alnum:
        return ""
    return alnum.lstrip('0') or '0'


def get_connection():
    db_file = _resolve_facade('get_db_path', get_db_path)()
    db_dir = os.path.dirname(db_file)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(db_file, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.create_function("NORM_PLU", 1, _normalize_plu_nonempty)
    return conn


def _call_init_db():
    init_fn = _resolve_facade('init_db', init_db)
    if init_fn is init_db:
        db_file = _resolve_facade('get_db_path', get_db_path)()
        abs_db = os.path.abspath(db_file)
        if abs_db in _INITIALIZED_DB_PATHS and os.path.exists(abs_db) and os.path.getsize(abs_db) > 0:
            return None
    return init_fn()


def _call_get_connection():
    return _resolve_facade('get_connection', get_connection)()


def _safe_int(val, default=0):
    try:
        if pd.isna(val):
            return default
        return int(float(val))
    except (ValueError, TypeError):
        return default


def _safe_float(val, default=0.0):
    if val is None or val == "":
        return default
    try:
        if pd.isna(val):
            return default
        res = float(val)
        return res if math.isfinite(res) else default
    except (ValueError, TypeError):
        return default


def _safe_str(val, default=''):
    if val is None:
        return default
    try:
        if pd.isna(val):
            return default
    except (TypeError, ValueError):
        pass
    s = str(val).strip()
    return s if s else default


def _compute_period_days_span(period_start, period_end, year, month_no):
    """Menghitung jumlah hari inklusif dari period_start s/d period_end (fallback hari kalender bulan)."""
    def _parse_d(val):
        s = str(val or '').strip()
        m1 = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$', s)
        if m1:
            try:
                return datetime.date(int(m1.group(3)), int(m1.group(2)), int(m1.group(1)))
            except ValueError:
                return None
        m2 = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$', s)
        if m2:
            try:
                return datetime.date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
            except ValueError:
                return None
        return None

    sd = _parse_d(period_start)
    ed = _parse_d(period_end)
    if sd and ed and ed >= sd:
        return (ed - sd).days + 1
    safe_y = int(year or 2026)
    safe_m = int(month_no or 1)
    if safe_m < 1 or safe_m > 12:
        safe_m = 1
    return calendar.monthrange(safe_y, safe_m)[1]


def _auto_fix_periods_metadata(cursor):
    """
    Scans periods table and ensures month_no (1-12), year, period_type, and days_span
    are 100% accurate, fixing any historical rows cleanly.
    """
    cursor.execute("PRAGMA table_info(periods)")
    p_cols = {row['name'] for row in cursor.fetchall()}
    has_type = 'period_type' in p_cols
    has_span = 'days_span' in p_cols

    select_cols = "id, period_label, period_start, period_end, year, month_no"
    if has_type:
        select_cols += ", period_type"
    if has_span:
        select_cols += ", days_span"
    cursor.execute(f"SELECT {select_cols} FROM periods")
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
        (12, ['desember', 'december', 'des', 'dec', '-12-', '/12/']),
    ]

    for r in rows:
        pid = r['id']
        lbl_clean = str(r['period_label'] or '').lower()
        combined = f"{str(r['period_label'] or '')} {str(r['period_start'] or '')} {str(r['period_end'] or '')}".lower()

        detected_month = None
        for m_num, patterns in months_lookup:
            text_pats = [p for p in patterns if not p.startswith(('-', '/'))]
            if any(p in lbl_clean for p in text_pats):
                detected_month = m_num
                break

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

        eff_year = detected_year or r['year'] or 2026
        eff_month = detected_month or r['month_no'] or 1
        if has_span:
            cur_span = r['days_span'] if 'days_span' in r.keys() else None
            if cur_span is None or int(cur_span or 0) <= 0:
                calc_span = _compute_period_days_span(r['period_start'], r['period_end'], eff_year, eff_month)
                updates.append("days_span = ?")
                params.append(calc_span)
        if has_type:
            cur_type = str(r['period_type'] or '').strip() if 'period_type' in r.keys() else ''
            if not cur_type:
                m_days = calendar.monthrange(int(eff_year), int(eff_month) if 1 <= int(eff_month) <= 12 else 1)[1]
                calc_span = _compute_period_days_span(r['period_start'], r['period_end'], eff_year, eff_month)
                inferred_type = 'MONTHLY_FULL' if calc_span >= max(1, m_days - 3) else 'PARTIAL_MONTH'
                updates.append("period_type = ?")
                params.append(inferred_type)

        if updates:
            params.append(pid)
            cursor.execute(f"UPDATE periods SET {', '.join(updates)} WHERE id = ?", params)


def _normalize_iso_date(date_str, fallback_year=2026, fallback_month=1):
    """
    Normalizes various date representations ('31-08-2026', '31/08/2026', '2026-08-31',
    timestamps, and datetime/date objects) into canonical ISO 'YYYY-MM-DD'.
    """
    is_empty = date_str is None
    if not is_empty:
        try:
            is_empty = bool(pd.isna(date_str))
        except (TypeError, ValueError):
            is_empty = False

    if not is_empty:
        if isinstance(date_str, datetime.datetime):
            return date_str.date().strftime('%Y-%m-%d')
        if isinstance(date_str, datetime.date):
            return date_str.strftime('%Y-%m-%d')
        s = str(date_str).strip()
        if s:
            m_iso = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:$|[\sT].*)', s)
            if m_iso:
                y, m, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
                try:
                    return datetime.date(y, m, d).strftime('%Y-%m-%d')
                except ValueError:
                    pass

            m_dmy = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?:$|[\sT].*)', s)
            if m_dmy:
                d, m, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
                try:
                    return datetime.date(y, m, d).strftime('%Y-%m-%d')
                except ValueError:
                    pass

    try:
        fy = int(fallback_year or 2026)
        fm = int(fallback_month or 1)
        last_day = calendar.monthrange(fy, fm)[1]
        return f"{fy:04d}-{fm:02d}-{last_day:02d}"
    except Exception:
        return f"{int(fallback_year or 2026):04d}-01-31"


def calculate_calendar_week_no(day_or_date=None):
    """
    Menghitung nomor minggu kalender bulan berjalan (1-5):
    Minggu 1: Tanggal 1-7
    Minggu 2: Tanggal 8-14
    Minggu 3: Tanggal 15-21
    Minggu 4: Tanggal 22-28
    Minggu 5: Tanggal 29-31
    """
    if day_or_date is None:
        day = datetime.date.today().day
    elif isinstance(day_or_date, int):
        day = day_or_date
    elif hasattr(day_or_date, 'day'):
        day = day_or_date.day
    elif isinstance(day_or_date, str):
        parts = day_or_date.strip().split('-')
        if len(parts) == 3:
            if len(parts[0]) == 4:  # YYYY-MM-DD
                try:
                    day = int(parts[2])
                except ValueError:
                    day = datetime.date.today().day
            else:  # DD-MM-YYYY
                try:
                    day = int(parts[0])
                except ValueError:
                    day = datetime.date.today().day
        else:
            day = datetime.date.today().day
    else:
        day = datetime.date.today().day

    if day <= 7:
        return 1
    elif day <= 14:
        return 2
    elif day <= 21:
        return 3
    elif day <= 28:
        return 4
    else:
        return 5


def init_db():
    """Initializes SQLite tables, handles schema upgrades, and repairs metadata."""
    db_file = _resolve_facade('get_db_path', get_db_path)()
    db_dir = os.path.dirname(db_file)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)

    # Auto-copy template database jika file di tujuan belum ada atau kosong
    if not os.path.exists(db_file) or os.path.getsize(db_file) == 0:
        template_candidates = []
        if getattr(sys, 'frozen', False):
            exe_dir = os.path.dirname(sys.executable)
            template_candidates.extend([
                os.path.join(exe_dir, '_internal', 'data', 'pareto_store.db'),
                os.path.join(exe_dir, 'data', 'pareto_store.db'),
            ])
        else:
            base_dir = _resolve_facade('_get_base_dir', _get_base_dir)()
            template_candidates.extend([
                os.path.join(base_dir, '_internal', 'data', 'pareto_store.db'),
                os.path.join(base_dir, 'data', 'pareto_store.db'),
            ])

        for cand in template_candidates:
            if os.path.exists(cand) and os.path.getsize(cand) > 0:
                try:
                    if os.path.abspath(cand) != os.path.abspath(db_file):
                        if not os.environ.get('PARETO_DB_PATH') or getattr(sys, '_force_copy_template_db', False):
                            shutil.copy2(cand, db_file)
                            try:
                                os.chmod(db_file, stat.S_IWRITE | stat.S_IREAD)
                            except Exception:
                                pass
                            break
                except Exception:
                    pass

    conn = _call_get_connection()
    try:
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
            period_type TEXT DEFAULT 'MONTHLY_FULL',
            days_span INTEGER DEFAULT 30,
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
        if 'period_type' not in columns:
            cursor.execute("ALTER TABLE periods ADD COLUMN period_type TEXT DEFAULT 'MONTHLY_FULL'")
        if 'days_span' not in columns:
            cursor.execute("ALTER TABLE periods ADD COLUMN days_span INTEGER DEFAULT 30")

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

        # Auto-migration for items
        cursor.execute("PRAGMA table_info(items)")
        item_cols = [row['name'] for row in cursor.fetchall()]
        if 'category_code' not in item_cols:
            cursor.execute("ALTER TABLE items ADD COLUMN category_code TEXT DEFAULT 'GENERAL'")
        if 'category_label' not in item_cols:
            cursor.execute("ALTER TABLE items ADD COLUMN category_label TEXT DEFAULT 'Perlengkapan Lainnya / ATK'")

        # Tabel Terisolasi untuk Rekomendasi PB Harian (Steril dari data bulanan)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pb_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_label TEXT,
            source_filename TEXT,
            store_name TEXT,
            session_date TEXT,
            total_items INTEGER DEFAULT 0,
            total_sales REAL DEFAULT 0.0,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')

        # Auto-migration for pb_sessions
        cursor.execute("PRAGMA table_info(pb_sessions)")
        pb_cols = [row['name'] for row in cursor.fetchall()]
        if 'snapshot_id' not in pb_cols:
            cursor.execute("ALTER TABLE pb_sessions ADD COLUMN snapshot_id INTEGER DEFAULT NULL")
        if 'period_id' not in pb_cols:
            cursor.execute("ALTER TABLE pb_sessions ADD COLUMN period_id INTEGER DEFAULT NULL")
        if 'week_no' not in pb_cols:
            cursor.execute("ALTER TABLE pb_sessions ADD COLUMN week_no INTEGER DEFAULT NULL")

        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pb_session_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER,
            no INTEGER,
            plu TEXT,
            name TEXT,
            qty_sold REAL DEFAULT 0.0,
            unit_price REAL DEFAULT 0.0,
            sales_amount REAL DEFAULT 0.0,
            qty_stock REAL DEFAULT 0.0,
            pkm REAL DEFAULT 0.0,
            pareto_class TEXT DEFAULT 'C',
            cum_pct REAL DEFAULT 0.0,
            rank_no INTEGER DEFAULT 0,
            FOREIGN KEY (session_id) REFERENCES pb_sessions (id) ON DELETE CASCADE
        )
        ''')

        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pb_items_session ON pb_session_items(session_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pb_items_name ON pb_session_items(name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pb_items_plu ON pb_session_items(plu)')

        # Auto-migration for pb_session_items
        cursor.execute("PRAGMA table_info(pb_session_items)")
        pb_item_cols = [row['name'] for row in cursor.fetchall()]
        if 'category_code' not in pb_item_cols:
            cursor.execute("ALTER TABLE pb_session_items ADD COLUMN category_code TEXT DEFAULT 'GENERAL'")
        if 'category_label' not in pb_item_cols:
            cursor.execute("ALTER TABLE pb_session_items ADD COLUMN category_label TEXT DEFAULT 'Perlengkapan Lainnya / ATK'")
        for extra_qty_col in (
            'qty_awal', 'qty_in_sup', 'qty_refund', 'qty_in_lain',
            'qty_out_sup', 'qty_out_lain', 'qty_mpp',
        ):
            if extra_qty_col not in pb_item_cols:
                cursor.execute(f"ALTER TABLE pb_session_items ADD COLUMN {extra_qty_col} REAL DEFAULT 0.0")

        # Tabel v3.5.2: Checklist "Sudah Di-PB" terisolasi per session_key
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pb_checked_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_key TEXT NOT NULL,
            plu_norm TEXT NOT NULL,
            plu_raw TEXT DEFAULT '',
            checked_order_qty INTEGER DEFAULT 0,
            checked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_key, plu_norm)
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_pb_checked_session ON pb_checked_items(session_key)')

        # Tabel v3.6.0: Pengaturan Pemilik Toko (pb_settings) & Override per PLU (pb_sku_rules)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pb_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS pb_sku_rules (
            plu_norm TEXT PRIMARY KEY,
            plu_raw TEXT DEFAULT '',
            pack_size_override INTEGER DEFAULT NULL,
            min_display_override INTEGER DEFAULT NULL,
            max_display_override INTEGER DEFAULT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')

        # Hapus tabel legacy weekly_stock_* (digantikan oleh lpp_snapshots & lpp_snapshot_items)
        cursor.execute('DROP TABLE IF EXISTS weekly_stock_items')
        cursor.execute('DROP TABLE IF EXISTS weekly_stock_snapshots')

        # Tabel v3: Master Planogram MODIS (Rak & Penempatan SKU 1-to-many)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS modis_racks (
            kode_modis TEXT PRIMARY KEY,
            nama_modis TEXT NOT NULL,
            sheet_name TEXT,
            kode_rak INTEGER,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')

        cursor.execute('''
        CREATE TABLE IF NOT EXISTS modis_placements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kode_modis TEXT NOT NULL,
            plu_raw TEXT NOT NULL,
            plu_norm TEXT NOT NULL,
            name TEXT,
            shelfing INTEGER DEFAULT 1,
            urut INTEGER DEFAULT 1,
            db_qty INTEGER DEFAULT 1,
            ab_qty INTEGER DEFAULT 1,
            FOREIGN KEY (kode_modis) REFERENCES modis_racks(kode_modis) ON DELETE CASCADE,
            CONSTRAINT uq_modis_plu_pos UNIQUE (kode_modis, plu_norm, shelfing, urut)
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_modis_plu_norm ON modis_placements(plu_norm)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_modis_kode ON modis_placements(kode_modis)')

        # Tabel v3: Snapshot Harian LPP By Divisi (Qty & Rp/HPP terisolasi dari periods/items)
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS lpp_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_date TEXT UNIQUE NOT NULL,
            store_name TEXT,
            source_filename TEXT,
            total_sku INTEGER DEFAULT 0,
            total_rp_akhir REAL DEFAULT 0,
            total_rp_sales_hpp REAL DEFAULT 0,
            total_rp_mpp REAL DEFAULT 0,
            oos_count INTEGER DEFAULT 0,
            neg_stock_count INTEGER DEFAULT 0,
            dead_stock_count INTEGER DEFAULT 0,
            imported_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')

        cursor.execute('''
        CREATE TABLE IF NOT EXISTS lpp_snapshot_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            snapshot_id INTEGER NOT NULL,
            divisi_code TEXT,
            divisi_name TEXT,
            plu TEXT NOT NULL,
            plu_norm TEXT NOT NULL,
            name TEXT NOT NULL,
            item_type TEXT DEFAULT 'REGULER',
            category_code TEXT,
            qty_awal REAL DEFAULT 0,
            qty_in_sup REAL DEFAULT 0,
            qty_refund REAL DEFAULT 0,
            qty_in_lain REAL DEFAULT 0,
            qty_out_sup REAL DEFAULT 0,
            qty_sales REAL DEFAULT 0,
            qty_out_lain REAL DEFAULT 0,
            qty_mpp REAL DEFAULT 0,
            qty_akhir REAL DEFAULT 0,
            rp_awal REAL DEFAULT 0,
            rp_in_sup REAL DEFAULT 0,
            rp_refund REAL DEFAULT 0,
            rp_in_lain REAL DEFAULT 0,
            rp_out_sup REAL DEFAULT 0,
            rp_sales_hpp REAL DEFAULT 0,
            rp_out_lain REAL DEFAULT 0,
            rp_mpp REAL DEFAULT 0,
            rp_selisih_hpp REAL DEFAULT 0,
            rp_akhir REAL DEFAULT 0,
            FOREIGN KEY (snapshot_id) REFERENCES lpp_snapshots(id) ON DELETE CASCADE,
            CONSTRAINT uq_lpp_snap_plu UNIQUE (snapshot_id, plu_norm)
        )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_lpp_items_snap ON lpp_snapshot_items(snapshot_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_lpp_items_plu ON lpp_snapshot_items(plu_norm)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_lpp_items_type ON lpp_snapshot_items(item_type)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_lpp_items_divisi ON lpp_snapshot_items(divisi_code)')

        # Auto-migration for lpp_snapshot_items (memastikan seluruh 19 kolom Qty/Rp tersedia)
        cursor.execute("PRAGMA table_info(lpp_snapshot_items)")
        lpp_item_cols = [row['name'] for row in cursor.fetchall()]
        for opt_col in (
            'qty_refund', 'qty_in_lain', 'qty_out_lain',
            'rp_refund', 'rp_in_lain', 'rp_out_sup', 'rp_out_lain',
        ):
            if opt_col not in lpp_item_cols:
                cursor.execute(f"ALTER TABLE lpp_snapshot_items ADD COLUMN {opt_col} REAL DEFAULT 0")

        # Tabel Pembelajaran Permanen: Kategori Kustom Produk & Jenis Barang TTN
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS custom_product_categories (
            plu TEXT PRIMARY KEY,
            plu_norm TEXT DEFAULT '',
            barcode TEXT,
            name TEXT,
            category_code TEXT NOT NULL,
            category_label TEXT NOT NULL,
            ttn_jenis TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        ''')
        cursor.execute("PRAGMA table_info(custom_product_categories)")
        custom_cat_cols = [row['name'] for row in cursor.fetchall()]
        if 'plu_norm' not in custom_cat_cols:
            cursor.execute("ALTER TABLE custom_product_categories ADD COLUMN plu_norm TEXT DEFAULT ''")
        if 'ttn_jenis' not in custom_cat_cols:
            cursor.execute("ALTER TABLE custom_product_categories ADD COLUMN ttn_jenis TEXT DEFAULT ''")
        if 'is_ttn_bkl' not in custom_cat_cols:
            cursor.execute("ALTER TABLE custom_product_categories ADD COLUMN is_ttn_bkl INTEGER DEFAULT NULL")
        if 'is_ttn_service' not in custom_cat_cols:
            cursor.execute("ALTER TABLE custom_product_categories ADD COLUMN is_ttn_service INTEGER DEFAULT NULL")
        cursor.execute(
            "UPDATE custom_product_categories SET plu_norm = NORM_PLU(plu) WHERE plu_norm IS NULL OR plu_norm = ''"
        )
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_custom_cat_code ON custom_product_categories(category_code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_custom_cat_plu_norm ON custom_product_categories(plu_norm)')

        # Tabel Pelacakan Stok TTN (Titan / Grosir 74) Harian & Periode
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS ttn_stock_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            report_date TEXT NOT NULL,
            period_id INTEGER DEFAULT NULL,
            plu TEXT NOT NULL,
            name TEXT NOT NULL,
            qty_stock REAL DEFAULT 0.0,
            qty_sold REAL DEFAULT 0.0,
            unit_price REAL DEFAULT 0.0,
            sales_amount REAL DEFAULT 0.0,
            pkm REAL DEFAULT 0.0,
            pareto_class TEXT DEFAULT 'C',
            status TEXT DEFAULT 'AVAILABLE',
            category_code TEXT DEFAULT 'GROSIR_74',
            divisi_code TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_ttn_date_plu UNIQUE (report_date, plu),
            FOREIGN KEY (period_id) REFERENCES periods(id) ON DELETE CASCADE
        )
        ''')
        cursor.execute("PRAGMA table_info(ttn_stock_history)")
        ttn_cols = [row['name'] for row in cursor.fetchall()]
        if 'divisi_code' not in ttn_cols:
            cursor.execute("ALTER TABLE ttn_stock_history ADD COLUMN divisi_code TEXT DEFAULT ''")

        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ttn_date ON ttn_stock_history(report_date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ttn_plu ON ttn_stock_history(plu)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ttn_status ON ttn_stock_history(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ttn_name ON ttn_stock_history(name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ttn_date_status ON ttn_stock_history(report_date, status)')

        # Ambil himpunan plu_norm pada rak YCGFO02026 (jika data MODIS sudah ada)
        ycg_modis_plus = set()
        try:
            cursor.execute("SELECT DISTINCT plu_norm FROM modis_placements WHERE UPPER(TRIM(kode_modis)) = 'YCGFO02026'")
            ycg_modis_plus = {str(r['plu_norm']).strip() for r in cursor.fetchall() if r['plu_norm']}
        except Exception:
            ycg_modis_plus = set()

        # Auto-backfill existing items that are unclassified, default GENERAL, or false-positive GROSIR_74
        try:
            cursor.execute(f"""
                SELECT COUNT(*) as cnt FROM items
                WHERE category_code IS NULL OR category_code = 'GENERAL'
                   OR (category_code IN ('GROSIR_74', 'PLU_74') AND {NOT_TTN_SQL_CONDITION})
            """)
            row = cursor.fetchone()
            unclass_items_cnt = row['cnt'] if row else 0
            if unclass_items_cnt > 0:
                cursor.execute(f"""
                    SELECT id, plu, name FROM items
                    WHERE category_code IS NULL OR category_code = 'GENERAL'
                       OR (category_code IN ('GROSIR_74', 'PLU_74') AND {NOT_TTN_SQL_CONDITION})
                """)
                items_rows = cursor.fetchall()

                custom_map = {}
                try:
                    cursor.execute(
                        "SELECT plu, plu_norm, barcode, name, category_code, category_label, ttn_jenis "
                        "FROM custom_product_categories"
                    )
                    for cr in cursor.fetchall():
                        cp_raw = clean_plu_raw(cr['plu'])
                        cp_norm = str(cr['plu_norm'] or '').strip() or normalize_plu(cp_raw)
                        entry = {
                            'plu': cp_raw,
                            'plu_norm': cp_norm,
                            'category_code': str(cr['category_code'] or '').strip(),
                            'category_label': str(cr['category_label'] or '').strip(),
                            'ttn_jenis': str(cr['ttn_jenis'] or '').strip(),
                        }
                        if cp_raw:
                            custom_map[cp_raw] = entry
                        if cp_norm and cp_norm not in custom_map:
                            custom_map[cp_norm] = entry
                except Exception:
                    pass

                batch_item_updates = []
                for r in items_rows:
                    p_val = clean_plu_raw(r['plu'])
                    n_val = str(r['name'] or '').strip()
                    c_res = classify_product(p_val, n_val, custom_map)
                    if c_res['category_code'] != 'GENERAL':
                        lbl = (
                            'Makanan Pokok & Dapur'
                            if c_res['category_code'] == 'SEMBAKO' and p_val == '9910'
                            else c_res['category_label']
                        )
                        batch_item_updates.append((c_res['category_code'], lbl, r['id']))

                if batch_item_updates:
                    cursor.executemany(
                        "UPDATE items SET category_code = ?, category_label = ? WHERE id = ?",
                        batch_item_updates,
                    )

                # Auto-backfill pb_session_items
                cursor.execute(f"""
                    SELECT id, plu, name FROM pb_session_items
                    WHERE category_code IS NULL OR category_code = 'GENERAL'
                       OR (category_code IN ('GROSIR_74', 'PLU_74') AND {NOT_TTN_SQL_CONDITION})
                """)
                pb_rows = cursor.fetchall()
                batch_pb_updates = []
                for r in pb_rows:
                    p_val = clean_plu_raw(r['plu'])
                    n_val = str(r['name'] or '').strip()
                    c_res = classify_product(p_val, n_val, custom_map)
                    if c_res['category_code'] != 'GENERAL':
                        batch_pb_updates.append((c_res['category_code'], c_res['category_label'], r['id']))
                if batch_pb_updates:
                    cursor.executemany(
                        "UPDATE pb_session_items SET category_code = ?, category_label = ? WHERE id = ?",
                        batch_pb_updates,
                    )

            # Sinkronisasi otomatis barang yang sempat salah terklasifikasi di versi terdahulu
            cursor.execute(
                "UPDATE items SET category_code = 'SEMBAKO', category_label = 'Makanan Pokok & Bumbu Dapur' "
                "WHERE plu = '0057690' AND category_code != 'SEMBAKO'"
            )
            cursor.execute(
                "UPDATE items SET category_code = 'PERSONAL_CARE', category_label = 'Perawatan Tubuh & Kesehatan' "
                "WHERE plu = '1529420' AND category_code != 'PERSONAL_CARE'"
            )
            cursor.execute(
                "UPDATE pb_session_items SET category_code = 'SEMBAKO', category_label = 'Makanan Pokok & Bumbu Dapur' "
                "WHERE plu = '0057690' AND category_code != 'SEMBAKO'"
            )
            cursor.execute(
                "UPDATE pb_session_items SET category_code = 'PERSONAL_CARE', category_label = 'Perawatan Tubuh & Kesehatan' "
                "WHERE plu = '1529420' AND category_code != 'PERSONAL_CARE'"
            )
        except Exception:
            pass

        # Bersihkan false-positive / YCG / NON_RITEL lama di ttn_stock_history
        try:
            cursor.execute("SELECT id, plu, name, divisi_code FROM ttn_stock_history")
            invalid_ttn_ids = []
            for tr in cursor.fetchall():
                p_raw = clean_plu_raw(tr['plu'])
                p_norm = normalize_plu(p_raw)
                n_str = str(tr['name'] or '').strip()
                d_code = str(tr['divisi_code'] or '').strip()
                racks = ['YCGFO02026'] if p_norm in ycg_modis_plus else None
                if classify_item_type(p_raw, n_str, divisi_code=d_code, modis_racks=racks) != 'TTN':
                    invalid_ttn_ids.append((tr['id'],))
            if invalid_ttn_ids:
                cursor.executemany("DELETE FROM ttn_stock_history WHERE id = ?", invalid_ttn_ids)
        except Exception:
            pass

        # Auto-backfill ttn_stock_history dari items yang sudah ada di periods (tanpa menimpa LPP harian)
        try:
            cursor.execute("SELECT id, period_label, period_end, year, month_no FROM periods")
            p_rows = cursor.fetchall()
            for p in p_rows:
                p_id = p['id']
                date_iso = _normalize_iso_date(p['period_end'], p['year'], p['month_no'])
                cursor.execute(f"""
                    SELECT plu, name, qty_stock, qty_sold, unit_price, sales_amount, pkm, pareto_class, category_code
                    FROM items
                    WHERE period_id = ? AND {TTN_SQL_CONDITION} AND {NOT_YCG_SQL_CONDITION}
                """, (p_id,))
                ttn_items = cursor.fetchall()

                batch_ttn = []
                for itm in ttn_items:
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
                        date_iso, p_id, p_raw, n_str,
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
                        ON CONFLICT(report_date, plu) DO NOTHING
                    """, batch_ttn)
        except Exception:
            pass

        # Auto-heal dangling period_id foreign keys (e.g., after a period is deleted)
        try:
            cursor.execute("""
                UPDATE ttn_stock_history
                SET period_id = NULL
                WHERE period_id IS NOT NULL AND period_id NOT IN (SELECT id FROM periods)
            """)
            cursor.execute("""
                UPDATE pb_sessions
                SET period_id = NULL
                WHERE period_id IS NOT NULL AND period_id NOT IN (SELECT id FROM periods)
            """)
        except Exception:
            pass

        conn.commit()
        _INITIALIZED_DB_PATHS.add(os.path.abspath(db_file))
    finally:
        conn.close()
