import os
import re
from datetime import datetime
import pandas as pd

from src.database import clean_plu_raw, normalize_plu
from src.parsers.io_utils import (
    MONTH_MAP,
    _clean_numeric,
    _file_lock_message,
    _is_file_lock_exception,
    _parse_seq_no,
    _read_sheet_rows,
    _resolve_input_path,
    _split_plu_name,
    detect_report_type,
)

_LPP_METRIC_COL_INDICES = (5, 7, 8, 11, 13, 14, 15, 16, 18, 22)


def parse_lpp_by_divisi(file_path: str) -> dict:
    """
    Mem-parsing laporan LPP By Divisi (Dalam Qty. & Rupiah) secara deterministik:
    - Menolak LPP Qty-only, TITAN_PARETO, MODIS, dan UNKNOWN dengan pesan error spesifik.
    - Scan dinamis 25 baris awal untuk judul, nama toko, tanggal PERIODE S/D, dan penanda Qty & Rupiah.
    - Menangkap header divisi (XXX - NAMA dan NON DIVISI), melewati Sub Total & separator,
      berhenti di [ Total ], dan membaca 2 baris per SKU (Qty + Rp/HPP) pada 10 kolom metrik.
    """
    resolved_path = _resolve_input_path(file_path)
    if not resolved_path or not os.path.exists(resolved_path):
        return {
            'success': False,
            'report_type': 'UNKNOWN',
            'report_date': '',
            'store_name': '',
            'items': [],
            'summary': {},
            'error': f"File tidak ditemukan: {os.path.basename(file_path or '')}",
            'is_locked': False,
        }

    sig = detect_report_type(resolved_path)
    if sig.get('is_locked'):
        return {
            'success': False,
            'report_type': 'UNKNOWN',
            'report_date': '',
            'store_name': '',
            'items': [],
            'summary': {},
            'error': sig['reason'],
            'is_locked': True,
        }

    base_name = os.path.basename(resolved_path)
    rtype = sig.get('report_type', 'UNKNOWN')
    if rtype != 'LPP_BY_DIVISI':
        if rtype == 'LPP_QTY':
            err = (
                f"File '{base_name}' ditolak oleh parser LPP By Divisi: "
                f"File ini adalah LPP Harian Qty-only (Dalam Qty.), bukan LPP By Divisi (Dalam Qty. & Rupiah)."
            )
        elif rtype == 'TITAN_PARETO':
            err = f"File '{base_name}' ditolak oleh parser LPP By Divisi: File ini adalah Laporan Penjualan Pareto."
        elif rtype == 'MODIS':
            err = f"File '{base_name}' ditolak oleh parser LPP By Divisi: File ini adalah Master MODIS."
        else:
            err = f"File '{base_name}' ditolak oleh parser LPP By Divisi: {sig.get('reason', 'Format tidak dikenali.')}"
        return {
            'success': False,
            'report_type': rtype,
            'report_date': '',
            'store_name': '',
            'items': [],
            'summary': {},
            'error': err,
            'is_locked': False,
        }

    try:
        raw_rows = _read_sheet_rows(resolved_path)
    except Exception as e:
        if _is_file_lock_exception(e):
            return {
                'success': False,
                'report_type': 'UNKNOWN',
                'report_date': '',
                'store_name': '',
                'items': [],
                'summary': {},
                'error': _file_lock_message(resolved_path),
                'is_locked': True,
            }
        return {
            'success': False,
            'report_type': 'UNKNOWN',
            'report_date': '',
            'store_name': '',
            'items': [],
            'summary': {},
            'error': f"Gagal membaca file LPP By Divisi: {e}",
            'is_locked': False,
        }

    if not raw_rows:
        return {
            'success': False,
            'report_type': 'LPP_BY_DIVISI',
            'report_date': '',
            'store_name': '',
            'items': [],
            'summary': {},
            'error': f"File '{base_name}' kosong.",
            'is_locked': False,
        }

    store_name = "TITAN EKSEKUTIF MART"
    report_date = ""
    found_title = False
    found_qty_rp_marker = False
    divisi_header_row = -1

    for idx, row in enumerate(raw_rows[:25]):
        cells = [str(c).strip() for c in row if str(c).strip()]
        row_str = " ".join(cells)
        row_upper = row_str.upper()

        if "TITAN" in row_upper:
            for c in cells:
                if "TITAN" in c.upper():
                    store_name = c.strip()
                    break
        if "LAPORAN POSISI PERSEDIAAN" in row_upper:
            found_title = True
        if "(DALAM QTY. & RUPIAH)" in row_upper or "(DALAM QTY & RUPIAH)" in row_upper or re.search(r'\bQTY\.?\s*&\s*RUPIAH\b', row_upper):
            found_qty_rp_marker = True

        if not report_date:
            sd_match = re.search(
                r'Periode\s*(?:s[/\.]?d\.?|sampai(?:\s+dengan)?)\s*:?\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4})',
                row_str,
                re.IGNORECASE,
            )
            if sd_match:
                dt_str = sd_match.group(1).replace('/', '-')
                try:
                    d, m, y = [int(x) for x in dt_str.split('-')]
                    report_date = f"{y:04d}-{m:02d}-{d:02d}"
                except Exception:
                    pass

        if len(row) > 3 and str(row[3]).strip().upper() == 'DIVISI':
            divisi_header_row = idx

    if not found_title or (not found_qty_rp_marker and divisi_header_row < 0):
        return {
            'success': False,
            'report_type': 'UNKNOWN',
            'report_date': report_date,
            'store_name': store_name,
            'items': [],
            'summary': {},
            'error': f"File '{base_name}' tidak memenuhi header LPP By Divisi (Dalam Qty. & Rupiah).",
            'is_locked': False,
        }

    if not report_date:
        report_date = datetime.now().strftime('%Y-%m-%d')

    body_start = divisi_header_row + 1 if divisi_header_row >= 0 else 10
    current_divisi_code = ""
    current_divisi_name = ""
    items = []

    def _col_num(row_data, col_idx):
        if row_data is None or col_idx >= len(row_data):
            return 0.0
        return _clean_numeric(row_data[col_idx], 0.0)

    def _cell_has_val(row_data, col_idx) -> bool:
        if row_data is None or col_idx >= len(row_data):
            return False
        v = row_data[col_idx]
        if v is None:
            return False
        return str(v).strip() != ''

    # Deteksi dinamis layout kolom LPP (Dalam Qty. & Rupiah):
    # - Format A (By Divisi standar):  [5, 7, 8, 11, 13, 14, 15, 16, 18, 22]
    # - Format B (Non-Divisi / BARANG): [5, 7, 9, 11, 12, 13, 14, 15, 17, 21]
    col_map = {
        'awal': 5, 'in_sup': 7, 'refund': 8, 'in_lain': 11, 'out_sup': 13,
        'sales': 14, 'out_lain': 15, 'mpp': 16, 'selisih_hpp': 18, 'akhir': 22,
    }
    probe_c21 = 0
    probe_c22 = 0
    probe_seen = 0
    for pr in raw_rows[body_start:]:
        if probe_seen >= 30:
            break
        p_c1 = pr[1] if len(pr) > 1 else ''
        p_c3 = str(pr[3] if len(pr) > 3 else '').strip()
        if _parse_seq_no(p_c1) >= 1 and p_c3:
            probe_seen += 1
            if _cell_has_val(pr, 21):
                probe_c21 += 1
            if _cell_has_val(pr, 22):
                probe_c22 += 1
    if probe_c22 == 0 and probe_c21 > 0:
        col_map = {
            'awal': 5, 'in_sup': 7, 'refund': 9, 'in_lain': 11, 'out_sup': 12,
            'sales': 13, 'out_lain': 14, 'mpp': 15, 'selisih_hpp': 17, 'akhir': 21,
        }

    idx = body_start
    n_total_rows = len(raw_rows)
    while idx < n_total_rows:
        row = raw_rows[idx]
        c0 = str(row[0] if len(row) > 0 else '').strip()
        c1_raw = row[1] if len(row) > 1 else ''
        c1_str = str(c1_raw).strip()
        c3 = str(row[3] if len(row) > 3 else '').strip()

        # Grand Total footer bisa berada pada col[0] atau col[1]
        if re.search(r'\[\s*TOTAL\s*\]', f"{c0} {c1_str}", re.IGNORECASE):
            break

        # Lewati garis pemisah dan blok Sub Total
        if (
            c0.startswith('---')
            or c0.startswith('===')
            or c1_str.startswith('---')
            or c1_str.startswith('===')
            or 'SUB TOTAL' in c0.upper()
            or 'SUB TOTAL' in c1_str.upper()
        ):
            idx += 1
            continue

        # Header divisi pada kolom [0]
        m_div = re.match(r'^(\d{3})\s*-\s*(.+)$', c0)
        if m_div:
            current_divisi_code = m_div.group(1).strip()
            current_divisi_name = m_div.group(2).strip()
            idx += 1
            continue
        if c0.upper() == 'NON DIVISI':
            current_divisi_code = 'NON DIVISI'
            current_divisi_name = 'NON DIVISI'
            idx += 1
            continue

        seq_no = _parse_seq_no(c1_raw)
        if seq_no >= 1 and c3:
            plu_raw, item_name = _split_plu_name(c3)
            plu = clean_plu_raw(plu_raw)
            plu_norm = normalize_plu(plu) if plu else ''
            if not plu and not item_name:
                idx += 1
                continue

            rp_row = raw_rows[idx + 1] if (idx + 1) < n_total_rows else None
            has_rp_row = False
            if rp_row is not None:
                rp_c0 = str(rp_row[0] if len(rp_row) > 0 else '').strip()
                rp_c1 = str(rp_row[1] if len(rp_row) > 1 else '').strip()
                rp_c3 = str(rp_row[3] if len(rp_row) > 3 else '').strip()
                if (
                    not rp_c0.startswith('---')
                    and not rp_c0.startswith('===')
                    and not rp_c1
                    and not rp_c3
                    and not re.search(r'\[\s*TOTAL\s*\]', f"{rp_c0} {rp_c1}", re.IGNORECASE)
                ):
                    has_rp_row = True

            # Indeks kolom LPP adaptif (Format A col 22 vs Format B col 21)
            qty_awal = _col_num(row, col_map['awal'])
            qty_in_sup = _col_num(row, col_map['in_sup'])
            qty_refund = _col_num(row, col_map['refund'])
            qty_in_lain = _col_num(row, col_map['in_lain'])
            qty_out_sup = _col_num(row, col_map['out_sup'])
            qty_sales = _col_num(row, col_map['sales'])
            qty_out_lain = _col_num(row, col_map['out_lain'])
            qty_mpp = _col_num(row, col_map['mpp'])
            qty_akhir = _col_num(row, col_map['akhir'])

            rp_src = rp_row if has_rp_row else None
            rp_awal = _col_num(rp_src, col_map['awal'])
            rp_in_sup = _col_num(rp_src, col_map['in_sup'])
            rp_refund = _col_num(rp_src, col_map['refund'])
            rp_in_lain = _col_num(rp_src, col_map['in_lain'])
            rp_out_sup = _col_num(rp_src, col_map['out_sup'])
            rp_sales_hpp = _col_num(rp_src, col_map['sales'])
            rp_out_lain = _col_num(rp_src, col_map['out_lain'])
            rp_mpp = _col_num(rp_src, col_map['mpp'])
            rp_selisih_hpp = _col_num(rp_src, col_map['selisih_hpp'])
            rp_akhir = _col_num(rp_src, col_map['akhir'])

            items.append({
                'no': seq_no,
                'divisi_code': current_divisi_code,
                'divisi_name': current_divisi_name,
                'plu': plu,
                'plu_norm': plu_norm,
                'name': item_name,
                'qty_awal': qty_awal,
                'qty_in_sup': qty_in_sup,
                'qty_refund': qty_refund,
                'qty_in_lain': qty_in_lain,
                'qty_out_sup': qty_out_sup,
                'qty_sales': qty_sales,
                'qty_out_lain': qty_out_lain,
                'qty_mpp': qty_mpp,
                'qty_akhir': qty_akhir,
                'rp_awal': rp_awal,
                'rp_in_sup': rp_in_sup,
                'rp_refund': rp_refund,
                'rp_in_lain': rp_in_lain,
                'rp_out_sup': rp_out_sup,
                'rp_sales_hpp': rp_sales_hpp,
                'rp_out_lain': rp_out_lain,
                'rp_mpp': rp_mpp,
                'rp_selisih_hpp': rp_selisih_hpp,
                'rp_akhir': rp_akhir,
            })

            idx += 2 if has_rp_row else 1
            continue

        idx += 1

    if not items:
        return {
            'success': False,
            'report_type': 'LPP_BY_DIVISI',
            'report_date': report_date,
            'store_name': store_name,
            'items': [],
            'summary': {},
            'error': f"Tidak ditemukan baris SKU yang valid pada file LPP By Divisi '{base_name}'.",
            'is_locked': False,
        }

    divisions_seen = {it['divisi_code'] for it in items if it.get('divisi_code')}
    summary = {
        'total_sku': len(items),
        'division_count': len(divisions_seen),
        'divisions': sorted(divisions_seen),
        'total_rp_awal': sum(it['rp_awal'] for it in items),
        'total_rp_in_sup': sum(it['rp_in_sup'] for it in items),
        'total_rp_refund': sum(it['rp_refund'] for it in items),
        'total_rp_in_lain': sum(it['rp_in_lain'] for it in items),
        'total_rp_out_sup': sum(it['rp_out_sup'] for it in items),
        'total_rp_sales_hpp': sum(it['rp_sales_hpp'] for it in items),
        'total_rp_out_lain': sum(it['rp_out_lain'] for it in items),
        'total_rp_mpp': sum(it['rp_mpp'] for it in items),
        'total_rp_selisih_hpp': sum(it['rp_selisih_hpp'] for it in items),
        'total_rp_akhir': sum(it['rp_akhir'] for it in items),
        'oos_count': sum(1 for it in items if it['qty_akhir'] == 0),
        'neg_stock_count': sum(1 for it in items if it['qty_akhir'] < 0),
        'mpp_count': sum(1 for it in items if it['qty_mpp'] != 0 or it['rp_mpp'] != 0),
        'dead_stock_count': sum(1 for it in items if it['qty_akhir'] > 0 and it['qty_sales'] <= 0),
    }

    return {
        'success': True,
        'report_type': 'LPP_BY_DIVISI',
        'report_date': report_date,
        'store_name': store_name,
        'items': items,
        'summary': summary,
    }


def _build_lpp_divisi_compat_result(lpp_res: dict) -> dict:
    report_date = lpp_res.get('report_date') or datetime.now().strftime('%Y-%m-%d')
    try:
        dt = datetime.strptime(report_date, '%Y-%m-%d')
        year = dt.year
        month_no = dt.month
        period_start = dt.strftime('%d-%m-%Y')
        period_end = period_start
        m_info = MONTH_MAP.get(f"{month_no:02d}", (month_no, f"Bulan {month_no}"))
        period_label = f"{dt.day:02d} {m_info[1]} {year}"
    except Exception:
        year = datetime.now().year
        month_no = 1
        period_start = ""
        period_end = ""
        period_label = report_date

    compat_rows = []
    for it in lpp_res.get('items', []):
        compat_rows.append({
            'no': it.get('no', 0),
            'plu': it.get('plu', ''),
            'plu_norm': it.get('plu_norm', ''),
            'name': it.get('name', ''),
            'divisi_code': it.get('divisi_code', ''),
            'divisi_name': it.get('divisi_name', ''),
            'qty_sold': float(it.get('qty_sales', 0.0) or 0.0),
            'unit_price': 0.0,
            'sales_amount': 0.0,
            'qty_stock': float(it.get('qty_akhir', 0.0) or 0.0),
            'saldo_awal': float(it.get('qty_awal', 0.0) or 0.0),
            'pkm': 0.0,
            'qty_awal': it.get('qty_awal', 0.0),
            'qty_in_sup': it.get('qty_in_sup', 0.0),
            'qty_refund': it.get('qty_refund', 0.0),
            'qty_in_lain': it.get('qty_in_lain', 0.0),
            'qty_out_sup': it.get('qty_out_sup', 0.0),
            'qty_sales': it.get('qty_sales', 0.0),
            'qty_out_lain': it.get('qty_out_lain', 0.0),
            'qty_mpp': it.get('qty_mpp', 0.0),
            'qty_akhir': it.get('qty_akhir', 0.0),
            'rp_awal': it.get('rp_awal', 0.0),
            'rp_in_sup': it.get('rp_in_sup', 0.0),
            'rp_refund': it.get('rp_refund', 0.0),
            'rp_in_lain': it.get('rp_in_lain', 0.0),
            'rp_out_sup': it.get('rp_out_sup', 0.0),
            'rp_sales_hpp': it.get('rp_sales_hpp', 0.0),
            'rp_out_lain': it.get('rp_out_lain', 0.0),
            'rp_mpp': it.get('rp_mpp', 0.0),
            'rp_selisih_hpp': it.get('rp_selisih_hpp', 0.0),
            'rp_akhir': it.get('rp_akhir', 0.0),
        })

    df = pd.DataFrame(compat_rows)
    return {
        'store_name': lpp_res.get('store_name', 'TITAN EKSEKUTIF MART'),
        'report_type': 'LPP_BY_DIVISI',
        'report_date': report_date,
        'period_label': period_label,
        'period_start': period_start,
        'period_end': period_end,
        'year': year,
        'month_no': month_no,
        'df': df,
        'items': df,
        'total_rows': len(df),
        'total_sales': 0.0,
        'lpp_items': lpp_res.get('items', []),
        'lpp_summary': lpp_res.get('summary', {}),
    }
