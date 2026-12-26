import calendar
import os
import re
from datetime import date, datetime
import pandas as pd

from src.database import clean_plu_raw, normalize_plu
from src.parsers.io_utils import (
    MONTH_MAP,
    MONTH_NAMES_ID,
    MONTH_SHORT_ID,
    _clean_numeric,
    _file_lock_message,
    _is_artifact_name,
    _is_file_lock_exception,
    _map_generic_sales_columns,
    _parse_seq_no,
    _read_sheet_rows,
    _resolve_input_path,
    _split_plu_name,
    detect_report_type,
)
from src.parsers.lpp_parser import (
    _build_lpp_divisi_compat_result,
    parse_lpp_by_divisi,
)


def classify_pareto_period_range(
    period_start: str,
    period_end: str,
    fallback_year: int,
    fallback_month: int,
    fallback_label: str,
) -> dict:
    """
    Mengklasifikasikan rentang tanggal Laporan Pareto:
      - MONTHLY_FULL  : 1 bulan penuh (toleransi 3 hari libur toko: days_span >= month_days - 3)
      - PARTIAL_MONTH : parsial dalam 1 bulan (days_span < month_days - 3), label menyertakan tgl (01-14 Okt, 14 hr)
      - MULTI_MONTH   : lintas bulan (ditolak otomatis pada Pintu Upload Pareto Bulanan)
      - INVALID_RANGE : tanggal akhir < tanggal mulai
    """
    def _parse_dmy_or_iso(val: str):
        s = str(val or "").strip()
        if not s:
            return None
        m1 = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$', s)
        if m1:
            try:
                return date(int(m1.group(3)), int(m1.group(2)), int(m1.group(1)))
            except ValueError:
                return None
        m2 = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$', s)
        if m2:
            try:
                return date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
            except ValueError:
                return None
        return None

    s_dt = _parse_dmy_or_iso(period_start)
    e_dt = _parse_dmy_or_iso(period_end)

    if s_dt and e_dt:
        if e_dt < s_dt:
            return {
                "period_type": "INVALID_RANGE",
                "days_span": 0,
                "month_days": 30,
                "period_label": fallback_label,
                "year": fallback_year,
                "month_no": fallback_month,
            }
        days_span = (e_dt - s_dt).days + 1
        if (s_dt.year, s_dt.month) != (e_dt.year, e_dt.month):
            ms = MONTH_SHORT_ID[s_dt.month]
            me = MONTH_SHORT_ID[e_dt.month]
            yr_txt = f"{s_dt.year}–{e_dt.year}" if s_dt.year != e_dt.year else f"{e_dt.year}"
            return {
                "period_type": "MULTI_MONTH",
                "days_span": days_span,
                "month_days": calendar.monthrange(e_dt.year, e_dt.month)[1],
                "period_label": f"{ms}–{me} {yr_txt} ({days_span} hr)",
                "year": e_dt.year,
                "month_no": e_dt.month,
            }
        month_days = calendar.monthrange(e_dt.year, e_dt.month)[1]
        m_full = MONTH_NAMES_ID[e_dt.month]
        m_short = MONTH_SHORT_ID[e_dt.month]
        if days_span >= max(1, month_days - 3):
            return {
                "period_type": "MONTHLY_FULL",
                "days_span": days_span,
                "month_days": month_days,
                "period_label": f"{m_full} {e_dt.year}",
                "year": e_dt.year,
                "month_no": e_dt.month,
            }
        return {
            "period_type": "PARTIAL_MONTH",
            "days_span": days_span,
            "month_days": month_days,
            "period_label": f"{m_full} {e_dt.year} ({s_dt.day:02d}–{e_dt.day:02d} {m_short}, {days_span} hr)",
            "year": e_dt.year,
            "month_no": e_dt.month,
        }

    safe_y = int(fallback_year or datetime.now().year)
    safe_m = int(fallback_month or 1)
    if safe_m < 1 or safe_m > 12:
        safe_m = 1
    m_days = calendar.monthrange(safe_y, safe_m)[1]
    return {
        "period_type": "MONTHLY_FULL",
        "days_span": m_days,
        "month_days": m_days,
        "period_label": fallback_label or f"{MONTH_NAMES_ID[safe_m]} {safe_y}",
        "year": safe_y,
        "month_no": safe_m,
    }


def validate_parsed_stock_report(parsed_data, file_path):
    """
    Validasi laporan stok harian / PB (Purchase Booking).
    Hanya menerima LPP_BY_DIVISI / LPP_QTY (atau dict kompatibel tanpa report_type non-LPP)
    serta memvalidasi keberadaan baris barang dengan nama atau PLU yang valid.
    """
    base_name = os.path.basename(file_path)
    rtype = str(parsed_data.get('report_type', '') or '').strip().upper()
    if rtype in ('TITAN_PARETO', 'MODIS', 'UNKNOWN'):
        raise ValueError(
            f"File '{base_name}' ditolak: Tipe laporan '{rtype}' tidak valid untuk laporan stok LPP."
        )

    df = parsed_data.get('df')
    if df is None or not isinstance(df, pd.DataFrame) or df.empty or len(df) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan data barang yang valid.\n\n"
            f"Pastikan file yang diunggah memuat daftar barang dengan nama barang atau PLU."
        )

    has_name = 'name' in df.columns
    has_plu = 'plu' in df.columns
    if not (has_name or has_plu):
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan kolom Nama Barang atau PLU.\n\n"
            f"Sistem mewajibkan kolom Nama Barang atau PLU untuk laporan stok."
        )

    col_to_check = 'name' if has_name else 'plu'
    valid_items = [str(val).strip() for val in df[col_to_check] if not _is_artifact_name(str(val))]
    if len(valid_items) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan baris data barang yang valid pada file stok."
        )

    return True


def validate_parsed_sales_report(parsed_data, file_path):
    """
    Validasi ketat integritas laporan penjualan Pareto.
    Menolak file LPP, MODIS, maupun file Excel non-penjualan (omset <= 0, gaji, stok opname).
    """
    base_name = os.path.basename(file_path)
    rtype = str(parsed_data.get('report_type', '') or '').strip().upper()
    if rtype in ('LPP', 'LPP_QTY', 'LPP_BY_DIVISI', 'MODIS', 'UNKNOWN'):
        raise ValueError(
            f"File '{base_name}' ditolak: Tipe laporan '{rtype}' bukan Laporan Penjualan Pareto."
        )

    df = parsed_data.get('df')
    if df is None or not isinstance(df, pd.DataFrame) or df.empty or len(df) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan data transaksi penjualan barang yang valid.\n\n"
            f"Pastikan file yang diunggah adalah Laporan Penjualan/Pareto toko yang memuat nama barang, kuantitas, dan omset."
        )

    required_cols = ['name', 'qty_sold', 'sales_amount']
    missing = [c for c in required_cols if c not in df.columns]
    if missing:
        raise ValueError(
            f"File '{base_name}' ditolak: Struktur kolom tidak lengkap (kurang: {', '.join(missing)}).\n\n"
            f"Sistem mewajibkan kolom Nama Barang, Kuantitas Terjual (Qty), dan Nilai Penjualan (Omset)."
        )

    total_sales = float(pd.to_numeric(df['sales_amount'], errors='coerce').fillna(0).sum())
    if total_sales <= 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Total nilai penjualan (omset) bernilai Rp 0.\n\n"
            f"File ini bukan laporan transaksi penjualan aktif."
        )

    valid_names = [str(n).strip() for n in df['name'] if not _is_artifact_name(str(n))]
    if len(valid_names) == 0:
        raise ValueError(
            f"File '{base_name}' ditolak: Tidak ditemukan nama barang yang valid pada baris data."
        )

    p_type = str(parsed_data.get('period_type') or 'MONTHLY_FULL').strip().upper()
    if p_type == 'INVALID_RANGE':
        raise ValueError(
            f"File '{base_name}' ditolak: Rentang tanggal periode tidak valid "
            f"({parsed_data.get('period_start', '')} s/d {parsed_data.get('period_end', '')})."
        )
    if p_type == 'MULTI_MONTH':
        p_start = parsed_data.get('period_start', '')
        p_end = parsed_data.get('period_end', '')
        d_span = int(parsed_data.get('days_span', 0) or 0)
        raise ValueError(
            f"File '{base_name}' ditolak: Rentang tanggal mencakup lintas bulan "
            f"({p_start} s/d {p_end}, {d_span} hari).\n\n"
            f"Agar grafik Tren 12 Bulan, Dashboard MoM, Order PB, dan Audit Rak selalu akurat, "
            f"silakan tarik laporan Pareto per 1 bulan di POS lalu unggah (Anda bisa pilih banyak file bulanan sekaligus)."
        )

    return True


def _extract_data(raw_rows, file_path, detected_type=None):
    store_name = "Toko / Minimarket"
    base_name = os.path.splitext(os.path.basename(file_path))[0]

    period_start = ""
    period_end = ""
    report_date = ""
    year = datetime.now().year
    month_no = 1
    period_label = ""
    report_type = detected_type or "GENERIC"

    # 1. Scan header rows (first 25 rows) for store name, report type, and period
    for row in raw_rows[:25]:
        row_str = " ".join([str(cell).strip() for cell in row if str(cell).strip()])
        row_upper = row_str.upper()
        if "TITAN" in row_upper:
            store_name = "TITAN EKSEKUTIF MART"
        if not detected_type:
            if "LAPORAN POSISI PERSEDIAAN" in row_upper:
                report_type = "LPP_QTY"
            elif "LAPORAN PARETO" in row_upper or "SALES PER TANGGAL" in row_upper:
                report_type = "TITAN_PARETO"

        # Range pattern: Periode : DD-MM-YYYY s/d DD-MM-YYYY
        range_match = re.search(
            r'Periode\s*:\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4})\s*s/?d\s*(\d{1,2}[-/]\d{1,2}[-/]\d{4})',
            row_str,
            re.IGNORECASE,
        )
        if range_match:
            p_s = range_match.group(1).replace('/', '-')
            p_e = range_match.group(2).replace('/', '-')
            try:
                d_s, m_s, y_s = [int(x) for x in p_s.split('-')]
                d_e, m_e, y_e = [int(x) for x in p_e.split('-')]
                period_start = f"{d_s:02d}-{m_s:02d}-{y_s:04d}"
                period_end = f"{d_e:02d}-{m_e:02d}-{y_e:04d}"
                year = y_e
                month_no = m_e
                report_date = f"{y_e:04d}-{m_e:02d}-{d_e:02d}"
                m_info = MONTH_MAP.get(f"{m_e:02d}", (month_no, f"Bulan {m_e}"))
                period_label = f"{m_info[1]} {year}"
            except Exception:
                pass

        # Single snapshot pattern: Periode s/d : DD-MM-YYYY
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
                    period_start = f"{d:02d}-{m:02d}-{y:04d}"
                    period_end = f"{d:02d}-{m:02d}-{y:04d}"
                    year = y
                    month_no = m
                    report_date = f"{y:04d}-{m:02d}-{d:02d}"
                    m_info = MONTH_MAP.get(f"{m:02d}", (month_no, f"Bulan {m}"))
                    period_label = f"{d:02d} {m_info[1]} {year}"
                except Exception:
                    pass

    # If period not found in header, deduce from file name
    if not period_label:
        lower_name = base_name.lower()
        y_match = re.search(r'(20\d\d)', lower_name)
        if y_match:
            year = int(y_match.group(1))

        for key, (m_num, m_name) in MONTH_MAP.items():
            if re.search(rf'\b{key}\b', lower_name) or f"_{key}" in lower_name or f"-{key}" in lower_name or f" {key}" in lower_name:
                month_no = m_num
                period_label = f"{m_name} {year}"
                break

        if not period_label:
            period_label = f"{base_name} ({year})"

    if not report_date and period_end:
        try:
            d_e, m_e, y_e = [int(x) for x in period_end.split('-')]
            report_date = f"{y_e:04d}-{m_e:02d}-{d_e:02d}"
        except Exception:
            pass

    # 2. Check layout format
    is_lpp_format = (report_type in ("LPP", "LPP_QTY"))
    is_titan_format = False
    data_start_idx = -1

    for idx, row in enumerate(raw_rows[:35]):
        if len(row) >= 20:
            c0_str = str(row[0]).strip()
            c1_str = str(row[1]).strip()
            c3_str = str(row[3] if len(row) > 3 else "").strip()

            if not is_titan_format and c1_str in ("1", "1.0") and (" - " in c3_str or is_lpp_format):
                is_lpp_format = True
                if report_type not in ("LPP_QTY", "LPP_BY_DIVISI"):
                    report_type = "LPP_QTY"
                data_start_idx = idx
                break
            if c0_str in ("1", "1.0") and c3_str != "":
                is_titan_format = True
                report_type = "TITAN_PARETO"
                data_start_idx = idx
                break

    parsed_items = []

    if is_lpp_format and data_start_idx >= 0:
        # Deteksi dinamis 10 kolom LPP_QTY berdasarkan baris data aktual (Layout-21 vs Layout-22)
        lpp_col_map = {
            'awal': 5, 'in_sup': 7, 'refund': 9, 'in_lain': 11, 'out_sup': 12,
            'sales': 13, 'out_lain': 14, 'mpp': 15, 'selisih': 17, 'akhir': 21,
        }
        p_c21, p_c22, p_seen = 0, 0, 0
        for pr in raw_rows[data_start_idx:]:
            if p_seen >= 30:
                break
            if _parse_seq_no(pr[1] if len(pr) > 1 else '') >= 1:
                p_seen += 1
                if len(pr) > 21 and str(pr[21]).strip() != '':
                    p_c21 += 1
                if len(pr) > 22 and str(pr[22]).strip() != '':
                    p_c22 += 1
        if p_c21 == 0 and p_c22 > 0:
            lpp_col_map = {
                'awal': 5, 'in_sup': 7, 'refund': 8, 'in_lain': 11, 'out_sup': 13,
                'sales': 14, 'out_lain': 15, 'mpp': 16, 'selisih': 18, 'akhir': 22,
            }

        def _lpp_num(r_row, key):
            c_idx = lpp_col_map[key]
            return _clean_numeric(r_row[c_idx] if len(r_row) > c_idx else 0.0)

        for idx in range(data_start_idx, len(raw_rows)):
            row = raw_rows[idx]
            c0_str = str(row[0] if len(row) > 0 else "").strip()
            c1_raw = row[1] if len(row) > 1 else ""
            c1_str = str(c1_raw).strip()

            if re.search(r'\[\s*TOTAL\s*\]|====', f"{c0_str} {c1_str}", re.IGNORECASE):
                break

            no = _parse_seq_no(c1_raw)
            if no <= 0:
                continue

            c3_raw = row[3] if len(row) > 3 else ""
            plu, name = _split_plu_name(c3_raw)
            plu = clean_plu_raw(plu)
            plu_norm = normalize_plu(plu)
            if not name and not plu:
                continue

            qty_awal = _lpp_num(row, 'awal')
            qty_in_sup = _lpp_num(row, 'in_sup')
            qty_refund = _lpp_num(row, 'refund')
            qty_in_lain = _lpp_num(row, 'in_lain')
            qty_out_sup = _lpp_num(row, 'out_sup')
            qty_sold = _lpp_num(row, 'sales')
            qty_out_lain = _lpp_num(row, 'out_lain')
            qty_mpp = _lpp_num(row, 'mpp')
            qty_stock = _lpp_num(row, 'akhir')

            parsed_items.append({
                'no': no,
                'plu': plu,
                'plu_norm': plu_norm,
                'name': name,
                'qty_sold': qty_sold,
                'unit_price': 0.0,
                'sales_amount': 0.0,
                'qty_stock': qty_stock,
                'saldo_awal': qty_awal,
                'qty_awal': qty_awal,
                'qty_in_sup': qty_in_sup,
                'qty_refund': qty_refund,
                'qty_in_lain': qty_in_lain,
                'qty_out_sup': qty_out_sup,
                'qty_out_lain': qty_out_lain,
                'qty_mpp': qty_mpp,
                'pkm': 0.0,
            })
    elif is_titan_format and data_start_idx >= 0:
        for idx in range(data_start_idx, len(raw_rows)):
            row = raw_rows[idx]
            if len(row) < 8:
                continue
            no_raw = row[0]
            no = _parse_seq_no(no_raw)
            if no <= 0:
                lead_str = " ".join(str(c).strip() for c in row[:4] if str(c).strip()).upper()
                if re.search(r'\bTOTAL\b|\bJUMLAH\b|SALES\s+TGL', lead_str):
                    break
                continue

            plu = clean_plu_raw(row[2] if len(row) > 2 else "")
            plu_norm = normalize_plu(plu)
            name = str(row[3]).strip() if len(row) > 3 else ""
            qty_sold = _clean_numeric(row[7] if len(row) > 7 else 0.0)
            unit_price = _clean_numeric(row[14] if len(row) > 14 else 0.0)
            sales_amount = _clean_numeric(row[16] if len(row) > 16 else 0.0)
            pkm = _clean_numeric(row[24] if len(row) > 24 else 0.0)
            qty_stock = _clean_numeric(row[29] if len(row) > 29 else 0.0)

            if name:
                parsed_items.append({
                    'no': no,
                    'plu': plu,
                    'plu_norm': plu_norm,
                    'name': name,
                    'qty_sold': qty_sold,
                    'unit_price': unit_price,
                    'sales_amount': sales_amount,
                    'qty_stock': qty_stock,
                    'pkm': pkm,
                })
    else:
        # Generic format detection
        header_row_idx = -1
        col_indices = {}

        for idx, row in enumerate(raw_rows[:25]):
            row_lower = [str(c).strip().lower() for c in row]
            row_joined = " ".join(row_lower)
            has_name = any(k in row_joined for k in ('nama', 'name', 'barang', 'item', 'product', 'deskripsi', 'description', 'plu', 'sku'))
            has_sales = any(k in row_joined for k in ('penjualan', 'omset', 'omzet', 'total', 'sales', 'qty', 'terjual', 'amount', 'revenue', 'stock', 'stok', 'pkm', 'sisa', 'saldo'))
            if has_name and has_sales:
                header_row_idx = idx
                col_indices = _map_generic_sales_columns(row_lower)
                break

        if header_row_idx != -1 and ('name' in col_indices or 'plu' in col_indices):
            for idx in range(header_row_idx + 1, len(raw_rows)):
                row = raw_rows[idx]
                name_idx = col_indices.get('name')
                plu_idx = col_indices.get('plu')
                name = ""
                if name_idx is not None and name_idx < len(row):
                    name = str(row[name_idx]).strip()
                elif plu_idx is not None and plu_idx < len(row):
                    name = str(row[plu_idx]).strip()

                if not name or _is_artifact_name(name):
                    continue

                def get_val(key, default=0.0):
                    if key in col_indices and col_indices[key] < len(row):
                        return _clean_numeric(row[col_indices[key]], default)
                    return default

                plu = clean_plu_raw(row[plu_idx] if plu_idx is not None and plu_idx < len(row) else "")
                if not plu and name:
                    plu = f"PLU{len(parsed_items) + 1}"
                plu_norm = normalize_plu(plu)

                parsed_items.append({
                    'no': len(parsed_items) + 1,
                    'plu': plu,
                    'plu_norm': plu_norm,
                    'name': name,
                    'qty_sold': get_val('qty_sold'),
                    'unit_price': get_val('unit_price'),
                    'sales_amount': get_val('sales_amount'),
                    'qty_stock': get_val('qty_stock'),
                    'pkm': get_val('pkm'),
                })

    df = pd.DataFrame(parsed_items)
    if not df.empty and 'sales_amount' in df.columns and 'qty_sold' in df.columns and 'unit_price' in df.columns:
        mask = (df['sales_amount'] == 0) & (df['qty_sold'] > 0) & (df['unit_price'] > 0)
        df.loc[mask, 'sales_amount'] = df.loc[mask, 'qty_sold'] * df.loc[mask, 'unit_price']
        # Bug 2 Fix: Fallback harga jual jika POS mengekspor HRG JUAL = 0 padahal omset & qty > 0
        price_mask = (df['unit_price'] <= 0) & (df['qty_sold'] > 0) & (df['sales_amount'] > 0)
        df.loc[price_mask, 'unit_price'] = (df.loc[price_mask, 'sales_amount'] / df.loc[price_mask, 'qty_sold']).round(2)

    total_sales = float(df['sales_amount'].sum() if not df.empty else 0.0)

    # Klasifikasi durasi periode untuk laporan penjualan Pareto (tidak mengubah LPP snapshot)
    is_lpp_report = report_type in ("LPP", "LPP_QTY", "LPP_BY_DIVISI")
    if not is_lpp_report and period_start and period_end and period_start != period_end:
        range_meta = classify_pareto_period_range(
            period_start, period_end, year, month_no, period_label
        )
        period_type = range_meta["period_type"]
        days_span = range_meta["days_span"]
        month_days = range_meta["month_days"]
        period_label = range_meta["period_label"]
        year = range_meta["year"]
        month_no = range_meta["month_no"]
    else:
        safe_m = month_no if 1 <= int(month_no or 1) <= 12 else 1
        month_days = calendar.monthrange(int(year or datetime.now().year), int(safe_m))[1]
        if not is_lpp_report and period_start and period_end and period_start == period_end:
            range_meta = classify_pareto_period_range(
                period_start, period_end, year, month_no, period_label
            )
            period_type = range_meta["period_type"]
            days_span = range_meta["days_span"]
            month_days = range_meta["month_days"]
            period_label = range_meta["period_label"]
        else:
            period_type = "MONTHLY_FULL"
            days_span = month_days

    return {
        'store_name': store_name,
        'report_type': report_type,
        'report_date': report_date,
        'period_label': period_label,
        'period_start': period_start,
        'period_end': period_end,
        'period_type': period_type,
        'days_span': int(days_span),
        'month_days': int(month_days),
        'year': year,
        'month_no': month_no,
        'df': df,
        'items': df,
        'total_rows': len(df),
        'total_sales': total_sales,
    }


def parse_excel_file(file_path, mode='sales'):
    """
    Mem-parsing file Excel (.xls / .xlsx / .xlsm) atau CSV dengan validasi 3 Pintu ketat.
    Modes:
        'sales' (Gate 1): hanya menerima TITAN_PARETO (omset > 0); menolak MODIS, LPP_BY_DIVISI, LPP_QTY.
        'stock' / 'pb' (Gate 2): menerima LPP_BY_DIVISI (didelegasikan ke parse_lpp_by_divisi)
                                 atau LPP_QTY; menolak TITAN_PARETO, MODIS, UNKNOWN.
    """
    resolved_path = _resolve_input_path(file_path)
    if not resolved_path or not os.path.exists(resolved_path):
        raise FileNotFoundError(f"File tidak ditemukan: {file_path}")

    sig = detect_report_type(resolved_path)
    if sig.get('is_locked'):
        raise PermissionError(sig['reason'])

    base_name = os.path.basename(resolved_path)
    rtype = sig.get('report_type', 'UNKNOWN')
    mode_norm = str(mode or 'sales').strip().lower()

    if mode_norm in ('stock', 'pb'):
        if rtype == 'TITAN_PARETO':
            raise ValueError(
                f"File '{base_name}' ditolak di pintu Stok/LPP: "
                f"Ini adalah Laporan Penjualan Pareto, bukan file LPP (Laporan Posisi Persediaan)."
            )
        if rtype == 'MODIS':
            raise ValueError(
                f"File '{base_name}' ditolak di pintu Stok/LPP: "
                f"Ini adalah file Master MODIS, bukan file LPP (Laporan Posisi Persediaan)."
            )
        if rtype == 'UNKNOWN':
            raise ValueError(
                f"File '{base_name}' ditolak di pintu Stok/LPP: "
                f"Format file bukan LPP By Divisi maupun LPP Qty POS. ({sig.get('reason', '')})"
            )
        if rtype == 'LPP_BY_DIVISI':
            lpp_res = parse_lpp_by_divisi(resolved_path)
            if lpp_res.get('is_locked'):
                raise PermissionError(lpp_res.get('error') or _file_lock_message(resolved_path))
            if not lpp_res.get('success'):
                raise ValueError(lpp_res.get('error') or f"Gagal mem-parsing LPP By Divisi: {base_name}")
            res = _build_lpp_divisi_compat_result(lpp_res)
            validate_parsed_stock_report(res, resolved_path)
            return res

        # LPP_QTY
        try:
            raw_rows = _read_sheet_rows(resolved_path)
        except Exception as e:
            if _is_file_lock_exception(e):
                raise PermissionError(_file_lock_message(resolved_path)) from e
            raise
        res = _extract_data(raw_rows, resolved_path, detected_type='LPP_QTY')
        validate_parsed_stock_report(res, resolved_path)
        return res

    # Gate 1: mode == 'sales'
    if rtype == 'MODIS':
        raise ValueError(
            f"File '{base_name}' ditolak di pintu Arsip Penjualan: "
            f"Ini adalah file Master MODIS, bukan Laporan Penjualan Pareto."
        )
    if rtype == 'LPP_BY_DIVISI':
        raise ValueError(
            f"File '{base_name}' ditolak di pintu Arsip Penjualan: "
            f"Ini adalah file LPP By Divisi (Stok), bukan Laporan Penjualan Pareto."
        )
    if rtype == 'LPP_QTY':
        raise ValueError(
            f"File '{base_name}' ditolak di pintu Arsip Penjualan: "
            f"Ini adalah file LPP Harian (Qty), bukan Laporan Penjualan Pareto."
        )
    if rtype == 'UNKNOWN':
        raise ValueError(
            f"File '{base_name}' ditolak di pintu Arsip Penjualan: "
            f"{sig.get('reason', 'Bukan Laporan Penjualan Pareto yang valid.')}"
        )

    try:
        raw_rows = _read_sheet_rows(resolved_path)
    except Exception as e:
        if _is_file_lock_exception(e):
            raise PermissionError(_file_lock_message(resolved_path)) from e
        raise

    res = _extract_data(raw_rows, resolved_path, detected_type=rtype)
    validate_parsed_sales_report(res, resolved_path)
    return res
