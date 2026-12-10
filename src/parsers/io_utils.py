import csv
import math
import os
import re
from html.parser import HTMLParser

from src.database import clean_plu_raw

MONTH_MAP = {
    '01': (1, 'Januari'), '1': (1, 'Januari'), 'jan': (1, 'Januari'), 'januari': (1, 'Januari'), 'january': (1, 'Januari'),
    '02': (2, 'Februari'), '2': (2, 'Februari'), 'feb': (2, 'Februari'), 'februari': (2, 'Februari'), 'february': (2, 'Februari'),
    '03': (3, 'Maret'), '3': (3, 'Maret'), 'mar': (3, 'Maret'), 'maret': (3, 'Maret'), 'march': (3, 'Maret'),
    '04': (4, 'April'), '4': (4, 'April'), 'apr': (4, 'April'), 'april': (4, 'April'),
    '05': (5, 'Mei'), '5': (5, 'Mei'), 'mei': (5, 'Mei'), 'may': (5, 'Mei'),
    '06': (6, 'Juni'), '6': (6, 'Juni'), 'jun': (6, 'Juni'), 'juni': (6, 'Juni'), 'june': (6, 'Juni'),
    '07': (7, 'Juli'), '7': (7, 'Juli'), 'jul': (7, 'Juli'), 'juli': (7, 'Juli'), 'july': (7, 'Juli'),
    '08': (8, 'Agustus'), '8': (8, 'Agustus'), 'ags': (8, 'Agustus'), 'aug': (8, 'Agustus'), 'agustus': (8, 'Agustus'), 'august': (8, 'Agustus'),
    '09': (9, 'September'), '9': (9, 'September'), 'sep': (9, 'September'), 'september': (9, 'September'),
    '10': (10, 'Oktober'), 'okt': (10, 'Oktober'), 'oct': (10, 'Oktober'), 'oktober': (10, 'Oktober'), 'october': (10, 'Oktober'),
    '11': (11, 'November'), 'nov': (11, 'November'), 'november': (11, 'November'),
    '12': (12, 'Desember'), 'des': (12, 'Desember'), 'dec': (12, 'Desember'), 'desember': (12, 'Desember'), 'december': (12, 'Desember')
}

_LOCK_PHRASES = (
    "permission denied",
    "sharing violation",
    "winerror 32",
    "used by another process",
)

MONTH_NAMES_ID = (
    "", "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember"
)

MONTH_SHORT_ID = (
    "", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Ags", "Sep", "Okt", "Nov", "Des"
)


def _is_file_lock_exception(exc: Exception) -> bool:
    """
    Mendeteksi exception akibat file terkunci di Windows / dibuka Excel
    ([WinError 32], Errno 13/32, PermissionError, atau sharing violation).
    """
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, 'winerror', None)
    if winerr == 32:
        return True
    err_no = getattr(exc, 'errno', None)
    if err_no in (13, 32):
        return True
    msg = str(exc).lower()
    return any(p in msg for p in _LOCK_PHRASES)


def _file_lock_message(file_path: str) -> str:
    return (
        f"File '{os.path.basename(file_path)}' sedang dibuka di Microsoft Excel atau program lain.\n"
        f"Silakan tutup file tersebut di Microsoft Excel terlebih dahulu sebelum melanjutkan."
    )


def _resolve_input_path(file_path: str) -> str:
    if not file_path:
        return ""
    if os.path.exists(file_path):
        return file_path
    base_name = os.path.basename(file_path)
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    alt_paths = [
        os.path.join(base_dir, 'data pareto', base_name),
        os.path.join(base_dir, base_name),
        os.path.join(os.getcwd(), 'data pareto', base_name),
    ]
    for ap in alt_paths:
        if os.path.exists(ap):
            return ap
    return file_path


def _check_file_readable(file_path: str) -> None:
    try:
        with open(file_path, 'rb') as f:
            f.read(64)
    except (PermissionError, OSError) as e:
        if _is_file_lock_exception(e):
            raise PermissionError(_file_lock_message(file_path)) from e
        raise


class _HTMLTableExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.current_row = []
        self.in_cell = False
        self.cell_data = []

    def handle_starttag(self, tag, attrs):
        if tag in ('td', 'th'):
            self.in_cell = True
            self.cell_data = []
        elif tag == 'tr':
            self.current_row = []

    def handle_endtag(self, tag):
        if tag in ('td', 'th'):
            self.in_cell = False
            self.current_row.append(''.join(self.cell_data).strip())
        elif tag == 'tr':
            if self.current_row:
                self.rows.append(self.current_row)

    def handle_data(self, data):
        if self.in_cell:
            self.cell_data.append(data)


def _parse_html_table(file_path: str):
    parser = _HTMLTableExtractor()
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            parser.feed(f.read())
    except (PermissionError, OSError) as e:
        if _is_file_lock_exception(e):
            raise PermissionError(_file_lock_message(file_path)) from e
        raise
    if parser.rows:
        return parser.rows
    raise ValueError(f"Tidak dapat membaca struktur data: {os.path.basename(file_path)}")


def _read_csv_rows(file_path: str, max_rows=None):
    for enc in ('utf-8-sig', 'utf-8', 'latin1'):
        try:
            with open(file_path, 'r', encoding=enc, newline='') as f:
                sample = f.read(4096)
                f.seek(0)
                try:
                    dialect = csv.Sniffer().sniff(sample, delimiters=',;\t|')
                    reader = csv.reader(f, dialect)
                except csv.Error:
                    reader = csv.reader(f)
                rows = []
                for idx, r in enumerate(reader):
                    rows.append([c if c is not None else '' for c in r])
                    if max_rows is not None and idx + 1 >= max_rows:
                        break
                return rows
        except UnicodeDecodeError:
            continue
        except (PermissionError, OSError) as e:
            if _is_file_lock_exception(e):
                raise PermissionError(_file_lock_message(file_path)) from e
            raise
    raise ValueError(f"Tidak dapat membaca file CSV: {os.path.basename(file_path)}")


def _read_sheet_rows(file_path: str, max_rows=None):
    """
    Membaca baris sheet pertama dari file .xls / .xlsx / .xlsm / .csv dengan
    penutupan handle workbook secara deterministik (try...finally).
    """
    _check_file_readable(file_path)
    ext = os.path.splitext(file_path)[1].lower()

    if ext == '.xls':
        book = None
        try:
            import xlrd
            book = xlrd.open_workbook(file_path)
            sheet = book.sheet_by_index(0)
            limit = min(sheet.nrows, max_rows) if max_rows is not None else sheet.nrows
            return [sheet.row_values(rx) for rx in range(limit)]
        except Exception as e:
            if _is_file_lock_exception(e):
                raise PermissionError(_file_lock_message(file_path)) from e
            try:
                rows = _parse_html_table(file_path)
                return rows[:max_rows] if max_rows is not None else rows
            except Exception as he:
                if _is_file_lock_exception(he):
                    raise PermissionError(_file_lock_message(file_path)) from he
                raise e
        finally:
            if book is not None:
                try:
                    book.release_resources()
                except Exception:
                    pass

    if ext in ('.xlsx', '.xlsm'):
        import openpyxl
        wb = None
        try:
            wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
            if not wb.sheetnames:
                return []
            ws = wb[wb.sheetnames[0]]
            rows = []
            kwargs = {'values_only': True}
            if max_rows is not None:
                kwargs['max_row'] = max_rows
            for row in ws.iter_rows(**kwargs):
                rows.append(['' if c is None else c for c in row])
            return rows
        except Exception as e:
            if _is_file_lock_exception(e):
                raise PermissionError(_file_lock_message(file_path)) from e
            raise
        finally:
            if wb is not None:
                try:
                    wb.close()
                except Exception:
                    pass

    if ext == '.csv':
        return _read_csv_rows(file_path, max_rows=max_rows)

    raise ValueError(f"Format file tidak didukung: {ext}")


def _clean_numeric(val, default=0.0):
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return default if (isinstance(val, float) and math.isnan(val)) else float(val)
    s = str(val).strip()
    if not s or s.lower() in ('-', 'n/a', 'nan', 'none', '.'):
        return default
    is_negative = False
    if s.startswith('(') and s.endswith(')'):
        is_negative = True
        s = s[1:-1].strip()
    elif s.startswith('-'):
        is_negative = True
        s = s[1:].strip()
    s = s.replace(',', '')
    try:
        num = float(s)
        return -num if is_negative else num
    except (ValueError, TypeError):
        return default


def _split_plu_name(val):
    if val is None:
        return '', ''
    s = str(val).strip()
    if not s or s.lower() in ('none', 'nan'):
        return '', ''
    if ' - ' in s:
        parts = s.split(' - ', 1)
        return clean_plu_raw(parts[0]), parts[1].strip()
    m = re.match(r'^(\d+)\s*[-:]\s*(.+)$', s)
    if m:
        return clean_plu_raw(m.group(1)), m.group(2).strip()
    if s.isdigit():
        return clean_plu_raw(s), ''
    return '', s


def _parse_seq_no(val) -> int:
    if val is None or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        if isinstance(val, float) and (math.isnan(val) or not val.is_integer()):
            return 0
        iv = int(val)
        return iv if iv >= 1 else 0
    s = str(val).strip()
    if not s:
        return 0
    if re.match(r'^\d+(?:\.0+)?$', s):
        iv = int(float(s))
        return iv if iv >= 1 else 0
    return 0


def _is_artifact_name(name_str: str) -> bool:
    s = str(name_str or '').strip().upper()
    if not s:
        return True
    if s in ('TOTAL', 'SUBTOTAL', 'SUB TOTAL', 'JUMLAH', 'HALAMAN', 'PAGE', 'PERIODE', 'LAPORAN'):
        return True
    return bool(re.match(r'^(?:TOTAL|SUB\s*TOTAL|HALAMAN|PAGE|PERIODE|LAPORAN|JUMLAH)\b', s))


def _map_generic_sales_columns(row_lower):
    col_indices = {}
    for c_idx, cell in enumerate(row_lower):
        if any(k in cell for k in ('pkm', 'max stock', 'buffer')):
            col_indices.setdefault('pkm', c_idx)
        elif any(k in cell for k in ('stock', 'stok', 'sisa stok', 'saldo akhir', 'inventory')):
            col_indices.setdefault('qty_stock', c_idx)
        elif any(k in cell for k in ('harga', 'hrg', 'price', 'unit price', 'harga jual')):
            col_indices.setdefault('unit_price', c_idx)
        elif any(k in cell for k in ('sales_amount', 'total sales', 'total omset', 'omset', 'omzet', 'penjualan', 'revenue', 'amount')) or cell == 'sales':
            col_indices.setdefault('sales_amount', c_idx)
        elif any(k in cell for k in ('qty', 'quantity', 'jumlah', 'terjual', 'sales qty', 'volume')):
            col_indices.setdefault('qty_sold', c_idx)
        elif any(k in cell for k in ('plu', 'sku', 'kode', 'code', 'barcode')):
            col_indices.setdefault('plu', c_idx)
        elif any(k in cell for k in ('nama', 'name', 'barang', 'item', 'product', 'deskripsi', 'description')):
            col_indices.setdefault('name', c_idx)
    return col_indices


def _has_generic_sales_table(raw_rows) -> bool:
    for idx, row in enumerate(raw_rows[:25]):
        row_lower = [str(c).strip().lower() for c in row]
        col_indices = _map_generic_sales_columns(row_lower)
        has_identity = ('name' in col_indices or 'plu' in col_indices)
        has_qty = ('qty_sold' in col_indices)
        has_sales_col = ('sales_amount' in col_indices)
        if not (has_identity and has_qty and has_sales_col):
            continue
        name_idx = col_indices.get('name', col_indices.get('plu'))
        sales_idx = col_indices['sales_amount']
        qty_idx = col_indices['qty_sold']
        price_idx = col_indices.get('unit_price')
        for dr in raw_rows[idx + 1:]:
            nm = str(dr[name_idx]).strip() if name_idx < len(dr) else ''
            if not nm or re.match(r'^(TOTAL|SUB\s*TOTAL|JUMLAH)\b', nm.upper()):
                continue
            sales_val = _clean_numeric(dr[sales_idx] if sales_idx < len(dr) else 0.0, 0.0)
            if sales_val <= 0 and price_idx is not None:
                qty_val = _clean_numeric(dr[qty_idx] if qty_idx < len(dr) else 0.0, 0.0)
                price_val = _clean_numeric(dr[price_idx] if price_idx < len(dr) else 0.0, 0.0)
                sales_val = qty_val * price_val
            if sales_val > 0:
                return True
    return False


def detect_report_type(file_path: str) -> dict:
    """
    Mendeteksi tipe laporan Excel/CSV secara ketat berdasarkan struktur sheet dan
    signature isi sel (TIDAK pernah berdasarkan nama file).
    Returns:
        {
            'report_type': 'TITAN_PARETO' | 'LPP_BY_DIVISI' | 'LPP_QTY' | 'MODIS' | 'UNKNOWN',
            'reason': str,
            'is_locked': bool,
        }
    """
    if not file_path:
        return {'report_type': 'UNKNOWN', 'reason': 'Path file kosong.', 'is_locked': False}

    resolved_path = _resolve_input_path(file_path)
    if not os.path.exists(resolved_path):
        return {
            'report_type': 'UNKNOWN',
            'reason': f"File tidak ditemukan: {os.path.basename(file_path)}",
            'is_locked': False,
        }

    ext = os.path.splitext(resolved_path)[1].lower()
    if ext not in ('.xls', '.xlsx', '.xlsm', '.csv'):
        return {
            'report_type': 'UNKNOWN',
            'reason': f"Format file tidak didukung: {ext or '(tanpa ekstensi)'}",
            'is_locked': False,
        }

    try:
        _check_file_readable(resolved_path)
    except Exception as e:
        if _is_file_lock_exception(e):
            return {'report_type': 'UNKNOWN', 'reason': _file_lock_message(resolved_path), 'is_locked': True}
        return {'report_type': 'UNKNOWN', 'reason': f"Gagal membaca file: {e}", 'is_locked': False}

    probe_rows = []
    if ext in ('.xlsx', '.xlsm'):
        import openpyxl
        wb = None
        try:
            wb = openpyxl.load_workbook(resolved_path, read_only=True, data_only=True)
            sheet_names = list(wb.sheetnames)
            if not sheet_names:
                return {'report_type': 'UNKNOWN', 'reason': 'Workbook kosong (tidak memiliki sheet).', 'is_locked': False}

            has_modis_sheet = any(s.strip().upper() == 'MODIS' for s in sheet_names)
            has_detail_modis_marker = False
            if has_modis_sheet:
                for sname in sheet_names:
                    if sname.strip().upper() == 'MODIS':
                        continue
                    ws_check = wb[sname]
                    for row in ws_check.iter_rows(values_only=True):
                        for cell in row:
                            if isinstance(cell, str) and 'detail modis' in cell.lower():
                                has_detail_modis_marker = True
                                break
                        if has_detail_modis_marker:
                            break
                    if has_detail_modis_marker:
                        break

                if has_detail_modis_marker:
                    return {
                        'report_type': 'MODIS',
                        'reason': "Terdeteksi Master Planogram MODIS (sheet 'MODIS' + marker 'Detail Modis :').",
                        'is_locked': False,
                    }

            ws0 = wb[sheet_names[0]]
            for row in ws0.iter_rows(max_row=100, values_only=True):
                probe_rows.append(['' if c is None else c for c in row])

            if has_modis_sheet and not has_detail_modis_marker:
                # Tetap periksa jika sheet 0 bukan LPP/Pareto
                header_text = " ".join(
                    str(c).strip().upper()
                    for r in probe_rows[:25]
                    for c in r
                    if str(c).strip()
                )
                if "LAPORAN POSISI PERSEDIAAN" not in header_text and "LAPORAN PARETO" not in header_text:
                    return {
                        'report_type': 'UNKNOWN',
                        'reason': "Sheet 'MODIS' ditemukan tetapi tidak ada marker 'Detail Modis :' pada sheet rak.",
                        'is_locked': False,
                    }
        except Exception as e:
            if _is_file_lock_exception(e):
                return {'report_type': 'UNKNOWN', 'reason': _file_lock_message(resolved_path), 'is_locked': True}
            return {'report_type': 'UNKNOWN', 'reason': f"Gagal memeriksa workbook Excel: {e}", 'is_locked': False}
        finally:
            if wb is not None:
                try:
                    wb.close()
                except Exception:
                    pass
    else:
        try:
            probe_rows = _read_sheet_rows(resolved_path, max_rows=100)
        except Exception as e:
            if _is_file_lock_exception(e):
                return {'report_type': 'UNKNOWN', 'reason': _file_lock_message(resolved_path), 'is_locked': True}
            return {'report_type': 'UNKNOWN', 'reason': f"Gagal membaca isi file: {e}", 'is_locked': False}

    if not probe_rows:
        return {'report_type': 'UNKNOWN', 'reason': 'File tidak berisi data baris apa pun.', 'is_locked': False}

    header_lines = []
    for r in probe_rows[:25]:
        joined = " ".join(str(c).strip() for c in r if str(c).strip())
        if joined:
            header_lines.append(joined.upper())
    header_block_upper = "\n".join(header_lines)

    # 1. Signature LPP (LPP By Divisi vs LPP Qty-only)
    if "LAPORAN POSISI PERSEDIAAN" in header_block_upper:
        has_qty_rp_marker = (
            "(DALAM QTY. & RUPIAH)" in header_block_upper
            or "(DALAM QTY & RUPIAH)" in header_block_upper
            or bool(re.search(r'\bQTY\.?\s*&\s*RUPIAH\b', header_block_upper))
        )
        has_divisi_header = any(
            len(r) > 3 and str(r[3]).strip().upper() == 'DIVISI'
            for r in probe_rows[:25]
        )
        has_qty_only_marker = bool(re.search(r'\(\s*DALAM\s+QTY\.?\s*\)', header_block_upper))
        has_divisi_group_row = any(
            len(r) > 0 and (
                bool(re.match(r'^\d{3}\s*-\s*.+$', str(r[0]).strip()))
                or str(r[0]).strip().upper() == 'NON DIVISI'
            )
            for r in probe_rows[15:45]
        )
        if has_qty_rp_marker or (has_divisi_header and has_divisi_group_row and not has_qty_only_marker):
            return {
                'report_type': 'LPP_BY_DIVISI',
                'reason': "Terdeteksi LPP By Divisi (LAPORAN POSISI PERSEDIAAN + Dalam Qty. & Rupiah / struktur DIVISI).",
                'is_locked': False,
            }
        return {
            'report_type': 'LPP_QTY',
            'reason': "Terdeteksi LPP Harian Qty-only (LAPORAN POSISI PERSEDIAAN tanpa penanda Qty. & Rupiah).",
            'is_locked': False,
        }

    # 2. Signature TITAN_PARETO
    if "LAPORAN PARETO" in header_block_upper or "SALES PER TANGGAL" in header_block_upper:
        return {
            'report_type': 'TITAN_PARETO',
            'reason': "Terdeteksi Laporan Penjualan Pareto (LAPORAN PARETO / SALES PER TANGGAL).",
            'is_locked': False,
        }

    # 3. Fallback tabel penjualan Pareto generik yang valid (wajib ada qty & sales > 0)
    if _has_generic_sales_table(probe_rows):
        return {
            'report_type': 'TITAN_PARETO',
            'reason': "Terdeteksi tabel laporan penjualan dengan kolom nama/PLU, kuantitas, dan omset > 0.",
            'is_locked': False,
        }

    return {
        'report_type': 'UNKNOWN',
        'reason': "Struktur isi file tidak cocok dengan signature Laporan Pareto, LPP By Divisi, LPP Qty, maupun Master MODIS.",
        'is_locked': False,
    }
