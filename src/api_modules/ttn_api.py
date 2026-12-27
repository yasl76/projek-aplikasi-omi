"""TTN (PLU 74xxxx / Divisi 550) daily LPP import, stock tracking, and Excel export mixin for JsApi."""

import datetime
import json
import os
import pandas as pd

from src.api_modules.dialogs import (
    _file_lock_error_dict,
    _is_file_lock_exception,
    _resolve_api,
)
from src.category_engine import (
    guess_ttn_jenis_barang,
    is_non_ritel_item,
    is_ttn_item,
    is_ycg_excluded,
)
from src.database import (
    _normalize_iso_date,
    _safe_float,
    classify_stock_status,
    clean_plu_raw,
    find_matching_period_for_date,
    get_latest_items_lookup,
    get_ttn_stock_tracking_data,
    get_ycg_modis_plus,
    normalize_plu,
    save_ttn_stock_records_batch,
    set_ttn_bkl_override as db_set_ttn_bkl_override,
    set_ttn_service_override as db_set_ttn_service_override,
    sort_ttn_items,
)
from src.parser import (
    detect_report_type,
    parse_excel_file,
    parse_lpp_by_divisi,
)


class TtnApiMixin:
    """Gate 2 TTN daily LPP import, TTN stock tracking, and TTN shopping checklist Excel export."""

    def import_daily_pareto_dialog(self, file_path=None):
        """
        Gate 2 — Membuka file dialog untuk mengimpor laporan LPP harian di tab TTN.
        Otomatis mendeteksi LPP_BY_DIVISI (disimpan ke lpp_snapshots + pb_sessions + ttn_stock_history)
        maupun LPP_QTY (disimpan ke ttn_stock_history). Menolak tegas TITAN_PARETO dan MODIS.
        """
        is_lock_fn = _resolve_api("_is_file_lock_exception", _is_file_lock_exception)
        lock_dict_fn = _resolve_api("_file_lock_error_dict", _file_lock_error_dict)
        try:
            target_file, err_resp = self._resolve_open_file_path(file_path)
            if err_resp:
                return err_resp
            if not os.path.exists(target_file):
                return {"success": False, "error": "File tidak ditemukan."}

            try:
                with open(target_file, 'rb') as f:
                    f.read(1024)
            except (PermissionError, OSError) as e:
                if is_lock_fn(e):
                    return lock_dict_fn(target_file)
                return {"success": False, "error": f"Gagal membaca file: {str(e)}"}

            sig = _resolve_api("detect_report_type", detect_report_type)(target_file)
            if sig.get('is_locked'):
                return lock_dict_fn(target_file)
            if sig.get('report_type') == 'LPP_BY_DIVISI':
                lpp_res = _resolve_api("parse_lpp_by_divisi", parse_lpp_by_divisi)(target_file)
                if lpp_res.get('is_locked'):
                    return lock_dict_fn(target_file)
                if not lpp_res.get('success'):
                    return {"success": False, "error": lpp_res.get('error', 'Gagal mem-parsing LPP By Divisi.')}
                return self._sync_lpp_by_divisi_everywhere(target_file, lpp_res)

            try:
                parsed_data = _resolve_api("parse_excel_file", parse_excel_file)(target_file, mode='stock')
            except Exception as pe:
                if is_lock_fn(pe):
                    return lock_dict_fn(target_file)
                if isinstance(pe, ValueError):
                    return {"success": False, "error": str(pe)}
                return {"success": False, "error": f"Gagal memproses file Excel: {str(pe)}"}

            raw_df = parsed_data.get('df') if 'df' in parsed_data else parsed_data.get('items')
            if raw_df is None or (isinstance(raw_df, pd.DataFrame) and raw_df.empty):
                return {"success": False, "error": "Tidak ada data barang yang valid dalam file Excel."}

            raw_date = parsed_data.get('report_date') or parsed_data.get('period_end')
            iso_date = _normalize_iso_date(
                raw_date,
                fallback_year=parsed_data.get('year', 2026),
                fallback_month=parsed_data.get('month_no', 1),
            )

            period_id = None
            try:
                dt_obj = datetime.datetime.strptime(iso_date, '%Y-%m-%d').date()
                matching_period = _resolve_api("find_matching_period_for_date", find_matching_period_for_date)(dt_obj)
                period_id = matching_period['id'] if matching_period else None
            except Exception:
                pass

            plu_map, name_map = _resolve_api("get_latest_items_lookup", get_latest_items_lookup)()
            ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()
            excluded_ycg_count = 0
            ttn_records = []
            for _, r in raw_df.iterrows():
                plu_val = clean_plu_raw(r.get('plu', ''))
                plu_norm = normalize_plu(plu_val) if plu_val else ''
                name_val = str(r.get('name', '')).strip()
                cat_val = str(r.get('category_code', '')).strip()
                div_val = str(r.get('divisi_code', '')).strip()
                racks = ['YCGFO02026'] if plu_norm in ycg_modis_plus else None

                if is_ycg_excluded(plu_val, name_val, modis_racks=racks):
                    excluded_ycg_count += 1
                    continue
                if is_non_ritel_item(name_val, divisi_code=div_val):
                    continue

                if is_ttn_item(plu_val, name_val, cat_val, divisi_code=div_val):
                    stock_f = _safe_float(r.get('qty_stock', 0.0), 0.0)
                    sold_f = _safe_float(r.get('qty_sold', 0.0), 0.0)
                    price_f = _safe_float(r.get('unit_price', 0.0), 0.0)
                    sales_f = _safe_float(r.get('sales_amount', 0.0), 0.0)
                    pkm_f = _safe_float(r.get('pkm', 0.0), 0.0)
                    raw_class = r.get('pareto_class')
                    p_class = '' if (raw_class is None or pd.isna(raw_class)) else str(raw_class).strip().upper()

                    hist = (plu_map.get(plu_norm) if plu_norm else None) or plu_map.get(plu_val) or name_map.get(name_val.upper())
                    if hist:
                        if pkm_f <= 0 and float(hist.get('pkm', 0.0) or 0.0) > 0:
                            pkm_f = float(hist['pkm'])
                        if price_f <= 0 and float(hist.get('unit_price', 0.0) or 0.0) > 0:
                            price_f = float(hist['unit_price'])
                        if sold_f <= 0 and float(hist.get('qty_sold', 0.0) or 0.0) > 0:
                            sold_f = float(hist['qty_sold'])
                        if sales_f <= 0:
                            if sold_f > 0 and price_f > 0:
                                sales_f = sold_f * price_f
                            elif float(hist.get('sales_amount', 0.0) or 0.0) > 0:
                                sales_f = float(hist['sales_amount'])
                        if not p_class and hist.get('pareto_class') in ('A', 'B', 'C'):
                            p_class = str(hist['pareto_class'])

                    if sales_f == 0.0 and sold_f > 0.0 and price_f > 0.0:
                        sales_f = sold_f * price_f
                    if not p_class:
                        p_class = 'C'

                    status_meta = classify_stock_status(stock_f)
                    ttn_records.append({
                        'report_date': iso_date,
                        'period_id': period_id,
                        'plu': plu_val,
                        'name': name_val,
                        'qty_stock': stock_f,
                        'qty_sold': sold_f,
                        'unit_price': price_f,
                        'sales_amount': sales_f,
                        'pkm': pkm_f,
                        'pareto_class': p_class,
                        'status': status_meta['status'],
                        'category_code': 'GROSIR_74',
                        'divisi_code': div_val,
                    })

            saved_count = _resolve_api("save_ttn_stock_records_batch", save_ttn_stock_records_batch)(
                ttn_records,
                replace_report_dates=True,
                report_dates_to_replace=[iso_date],
            )
            return {
                "success": True,
                "report_date": iso_date,
                "ttn_count": len(ttn_records),
                "saved_count": saved_count,
                "total_items": len(raw_df),
                "excluded_ycg_count": excluded_ycg_count,
                "filename": os.path.basename(target_file),
                "message": f"Berhasil mengimpor {len(ttn_records)} barang TTN dari total {len(raw_df)} barang ({iso_date}).",
            }
        except Exception as se:
            return {"success": False, "error": f"Gagal menyimpan data TTN ke database: {str(se)}"}

    def get_ttn_stock_tracking(self, report_date=None, status_filter='ALL', search_query='', period_id=None, hide_bkl=False, hide_service=False):
        """
        Mengembalikan ringkasan KPI portofolio stok TTN dan daftar barang TTN
        beserta PKM, Jenis Barang (10 opsi), status BKL TTN, status Jasa TTN,
        Min/Safety Stock, Saran Beli + Kemasan, dan riwayat ketersediaan.
        """
        try:
            r_date = str(report_date).strip() if (report_date and str(report_date).strip() not in ('', 'ALL', 'null', 'undefined')) else None
            s_filter = str(status_filter or 'ALL').upper().strip()
            s_query = str(search_query or '').strip()
            hide_bkl_bool = (
                hide_bkl.strip().lower() in ('1', 'true', 'yes', 'on')
                if isinstance(hide_bkl, str)
                else bool(hide_bkl)
            )
            hide_service_bool = (
                hide_service.strip().lower() in ('1', 'true', 'yes', 'on')
                if isinstance(hide_service, str)
                else bool(hide_service)
            )
            if len(s_query) > 10000:
                return {
                    "success": False,
                    "error": "pattern too complex: search query too long (max 10000 karakter).",
                    "kpi": {
                        "total_sku": 0, "in_stock_sku": 0, "safe_stock_sku": 0, "low_stock_sku": 0,
                        "oos_sku": 0, "deficit_sku": 0, "service_sku": 0, "passive_oos_sku": 0,
                        "oos_rate_pct": 0.0, "total_sales": 0.0, "total_qty_sold": 0.0, "total_stock_qty": 0.0,
                    },
                    "dates": [],
                    "selected_date": None,
                    "items": [],
                }
            pid = int(period_id) if (period_id is not None and str(period_id).isdigit()) else None

            data = _resolve_api("get_ttn_stock_tracking_data", get_ttn_stock_tracking_data)(
                report_date=r_date,
                status_filter=s_filter,
                search_query=s_query,
                period_id=pid,
                hide_bkl=hide_bkl_bool,
                hide_service=hide_service_bool,
            )
            plu_map, name_map = _resolve_api("get_latest_items_lookup", get_latest_items_lookup)()
            if data.get('success') and data.get('items') and (plu_map or name_map):
                for it in data['items']:
                    if float(it.get('pkm', 0.0) or 0.0) <= 0:
                        p_norm = it.get('plu_norm') or normalize_plu(it.get('plu'))
                        hist = (plu_map.get(p_norm) if p_norm else None) or plu_map.get(it.get('plu')) or name_map.get(str(it.get('name', '')).upper())
                        if hist and float(hist.get('pkm', 0.0) or 0.0) > 0:
                            it['pkm'] = float(hist['pkm'])
            return data
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "kpi": {
                    "total_sku": 0, "in_stock_sku": 0, "safe_stock_sku": 0, "low_stock_sku": 0,
                    "oos_sku": 0, "deficit_sku": 0, "service_sku": 0, "passive_oos_sku": 0,
                    "oos_rate_pct": 0.0, "total_sales": 0.0, "total_qty_sold": 0.0, "total_stock_qty": 0.0,
                },
                "dates": [],
                "selected_date": None,
                "items": [],
            }

    def set_ttn_bkl_override(self, plu, is_bkl, name=''):
        """Menyimpan override manual status BKL khusus barang TTN (1-klik permanen di SQLite)."""
        try:
            plu_clean = clean_plu_raw(plu)
            ok = _resolve_api("db_set_ttn_bkl_override", db_set_ttn_bkl_override)(plu_clean, is_bkl, name=name)
            if not ok:
                return {"success": False, "error": "PLU barang TTN tidak valid."}
            is_bkl_bool = (
                is_bkl.strip().lower() in ('1', 'true', 'yes', 'y', 'bkl')
                if isinstance(is_bkl, str)
                else (None if is_bkl is None else bool(is_bkl))
            )
            return {
                "success": True,
                "plu": plu_clean,
                "is_ttn_bkl": is_bkl_bool,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def set_ttn_service_override(self, plu, is_service, name=''):
        """Menyimpan override manual status Jasa/Service khusus barang TTN (1-klik permanen di SQLite)."""
        try:
            plu_clean = clean_plu_raw(plu)
            ok = _resolve_api("db_set_ttn_service_override", db_set_ttn_service_override)(plu_clean, is_service, name=name)
            if not ok:
                return {"success": False, "error": "PLU barang TTN tidak valid."}
            if is_service is None or str(is_service).strip().lower() in ('none', 'null', 'auto', ''):
                is_service_bool = None
            elif isinstance(is_service, str):
                is_service_bool = is_service.strip().lower() in ('1', 'true', 'yes', 'y', 'jasa', 'service')
            else:
                is_service_bool = bool(is_service)
            return {
                "success": True,
                "plu": plu_clean,
                "is_ttn_service": is_service_bool,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_ttn_stock_excel(self, report_date=None, save_path=None, selected_plus=None, hide_bkl=False, sort_by=None, hide_service=False, qty_overrides=None):
        """
        Mengekspor tabel pelacakan & belanja barang TTN ke berkas Microsoft Excel (.xlsx).
        Mendukung kolom Min Stok, Safety Stock, Saran Beli (Pcs), Saran Beli (Kemasan),
        serta qty_overrides dari Modal Pratinjau Ekspor.
        """
        hide_bkl_bool = (
            hide_bkl.strip().lower() in ('1', 'true', 'yes', 'on')
            if isinstance(hide_bkl, str)
            else bool(hide_bkl)
        )
        hide_service_bool = (
            hide_service.strip().lower() in ('1', 'true', 'yes', 'on')
            if isinstance(hide_service, str)
            else bool(hide_service)
        )

        parsed_qty_raw = {}
        parsed_qty_norm = {}
        if qty_overrides is not None:
            q_obj = qty_overrides
            if isinstance(q_obj, str):
                q_trim = q_obj.strip()
                if q_trim.startswith('{'):
                    try:
                        q_obj = json.loads(q_trim)
                    except Exception:
                        q_obj = {}
                else:
                    q_obj = {}
            if isinstance(q_obj, dict):
                for k, v in q_obj.items():
                    k_raw = clean_plu_raw(k)
                    k_norm = normalize_plu(k) if k_raw else ''
                    if k_raw:
                        parsed_qty_raw[k_raw] = v
                    if k_norm:
                        parsed_qty_norm[k_norm] = v

        if selected_plus is not None:
            parsed_sel = selected_plus
            if isinstance(parsed_sel, str):
                s_trim = parsed_sel.strip()
                if s_trim.startswith('['):
                    try:
                        parsed_sel = json.loads(s_trim)
                    except Exception:
                        parsed_sel = [x.strip() for x in s_trim.split(',') if x.strip()]
                elif s_trim:
                    parsed_sel = [x.strip() for x in s_trim.split(',') if x.strip()]
                else:
                    parsed_sel = []
            if not isinstance(parsed_sel, (list, tuple, set)) or len(parsed_sel) == 0:
                return {
                    "success": False,
                    "error": "Pilih minimal 1 barang TTN (centang checkbox) sebelum mengekspor Excel.",
                }
            wanted_raw = {clean_plu_raw(p) for p in parsed_sel if clean_plu_raw(p)}
            wanted_norm = {normalize_plu(p) for p in parsed_sel if clean_plu_raw(p)}
        else:
            wanted_raw = None
            wanted_norm = None

        data = self.get_ttn_stock_tracking(
            report_date=report_date,
            hide_bkl=hide_bkl_bool,
            hide_service=hide_service_bool,
        )
        if not data.get('success'):
            return {"success": False, "error": data.get('error', 'Gagal memuat data TTN.')}

        items = data.get('items', [])
        if hide_bkl_bool:
            items = [it for it in items if not bool(it.get('is_ttn_bkl', False))]
        if hide_service_bool:
            items = [it for it in items if not bool(it.get('is_ttn_service', False))]
        if wanted_raw is not None:
            items = [
                it for it in items
                if clean_plu_raw(it.get('plu')) in wanted_raw
                or (it.get('plu_norm') or normalize_plu(it.get('plu'))) in wanted_norm
            ]

        if not items:
            return {"success": False, "error": "Tidak ada data barang TTN untuk diekspor."}

        low_thresh = int(data.get('ttn_low_stock_threshold', 3) or 3)
        stock_mode = str(data.get('ttn_stock_mode', 'AUTO') or 'AUTO').strip().upper()
        effective_sort = str(sort_by or data.get('ttn_default_sort') or 'STATUS_URGENCY').strip().upper()
        items = _resolve_api("sort_ttn_items", sort_ttn_items)(
            items, sort_by=effective_sort, low_thresh=low_thresh, stock_mode=stock_mode
        )

        selected_date = data.get('selected_date') or report_date or 'Snapshot'
        default_filename = f"Laporan_Stok_TTN_{str(selected_date).replace('-', '')}.xlsx"
        target_file, err_resp = self._resolve_save_file_path(save_path, default_filename)
        if err_resp:
            return err_resp

        def _coerce_qty_override(raw_v):
            if raw_v is None:
                return ""
            if isinstance(raw_v, bool):
                return ""
            if isinstance(raw_v, (int, float)):
                f_v = _safe_float(raw_v, 0.0)
                if str(raw_v).strip() == '':
                    return ""
                return int(f_v) if float(f_v).is_integer() else f_v
            s_v = str(raw_v).strip()
            if not s_v:
                return ""
            try:
                f_v = float(s_v.replace(',', '.'))
                return int(f_v) if f_v.is_integer() else f_v
            except Exception:
                return ""

        try:
            import openpyxl
            from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
            from openpyxl.utils import get_column_letter

            wb = openpyxl.Workbook()
            try:
                ws = wb.active
                ws.title = "Stok TTN"
                ws.views.sheetView[0].showGridLines = True

                kpi = data.get('kpi', {})

                title_font = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
                sub_font = Font(name="Calibri", size=10, italic=True, color="475569")
                kpi_hdr_font = Font(name="Calibri", size=9, bold=True, color="64748B")
                kpi_val_font = Font(name="Calibri", size=12, bold=True, color="0F172A")
                header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
                header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")

                kpi_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
                oos_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
                oos_font = Font(name="Calibri", size=10, bold=True, color="DC2626")
                low_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
                low_font = Font(name="Calibri", size=10, bold=True, color="B45309")
                avail_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
                avail_font = Font(name="Calibri", size=10, bold=True, color="16A34A")
                neutral_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
                neutral_font = Font(name="Calibri", size=10, bold=True, color="475569")

                border_thin = Border(
                    left=Side(style='thin', color='E2E8F0'),
                    right=Side(style='thin', color='E2E8F0'),
                    top=Side(style='thin', color='E2E8F0'),
                    bottom=Side(style='thin', color='E2E8F0'),
                )
                border_kpi = Border(
                    left=Side(style='medium', color='CBD5E1'),
                    right=Side(style='medium', color='CBD5E1'),
                    top=Side(style='medium', color='CBD5E1'),
                    bottom=Side(style='medium', color='CBD5E1'),
                )

                filter_parts = []
                if hide_bkl_bool:
                    filter_parts.append("Barang BKL Disembunyikan")
                if hide_service_bool:
                    filter_parts.append("Item Jasa Disembunyikan")
                filter_note = ("  |  Filter: " + ", ".join(filter_parts)) if filter_parts else ""
                ws["A1"] = "LAPORAN PELACAKAN STOK BARANG TTN & BELANJA (TITAN / GROSIR 74)"
                ws["A1"].font = title_font
                ws["A2"] = f"Tanggal Laporan: {selected_date}  |  Item Diekspor: {len(items)} SKU{filter_note}  |  Sistem Analisa Pareto Toko OMI"
                ws["A2"].font = sub_font

                kpi_cards = [
                    ("TOTAL SKU TTN", f"{kpi.get('total_sku', len(items)):,} SKU"),
                    ("STOK TERSEDIA", f"{kpi.get('safe_stock_sku', kpi.get('in_stock_sku', 0)):,} SKU"),
                    ("STOK HABIS (OOS)", f"{kpi.get('oos_sku', 0):,} SKU"),
                    ("STOK MENIPIS", f"{kpi.get('low_stock_sku', 0):,} SKU"),
                    ("TOTAL OMSET TTN", f"Rp {kpi.get('total_sales', 0.0):,.0f}"),
                ]
                for c_idx, (card_label, card_val) in enumerate(kpi_cards, 1):
                    h_cell = ws.cell(row=4, column=c_idx, value=card_label)
                    h_cell.font = kpi_hdr_font
                    h_cell.fill = kpi_fill
                    h_cell.alignment = Alignment(horizontal="center", vertical="center")
                    h_cell.border = border_kpi

                    v_cell = ws.cell(row=5, column=c_idx, value=card_val)
                    v_cell.font = kpi_val_font
                    v_cell.fill = kpi_fill
                    v_cell.alignment = Alignment(horizontal="center", vertical="center")
                    v_cell.border = border_kpi

                headers = [
                    "No", "Kode PLU", "Nama Barang TTN", "Jenis Barang", "Kelas", "Status Stok",
                    "Sisa Stok", "Min Stok", "Safety Stock", "Saran Beli (Pcs)", "Saran Beli (Kemasan)",
                    "Qty Terjual", "PKM", "Harga Satuan (Rp)", "Total Omset (Rp)",
                    "Qty Belanja (Isian)", "Realisasi / Catatan",
                ]
                header_row = 7
                for c_idx, h in enumerate(headers, 1):
                    c = ws.cell(row=header_row, column=c_idx, value=h)
                    c.font = header_font
                    c.fill = header_fill
                    c.alignment = Alignment(horizontal="center", vertical="center")
                    c.border = border_thin

                status_excel_map = {
                    'HABIS': ('HABIS (OOS)', oos_fill, oos_font),
                    'DEFISIT': ('CEK BPB', oos_fill, oos_font),
                    'MENIPIS': ('MENIPIS', low_fill, low_font),
                    'TERSEDIA': ('TERSEDIA', avail_fill, avail_font),
                    'KOSONG_PASIF': ('KOSONG PASIF', neutral_fill, neutral_font),
                    'JASA': ('JASA (UNLIMITED)', neutral_fill, neutral_font),
                }

                row_start = 8
                for idx, it in enumerate(items):
                    cur_row = row_start + idx
                    p_raw = clean_plu_raw(it.get('plu'))
                    p_norm = it.get('plu_norm') or normalize_plu(p_raw)
                    simple = str(it.get('stock_status_simple') or '').strip().upper()
                    if simple not in status_excel_map:
                        stk_f = float(it.get('qty_stock', 0.0) or 0.0)
                        if bool(it.get('is_ttn_service', False)):
                            simple = 'JASA'
                        elif stk_f < 0:
                            simple = 'DEFISIT'
                        elif bool(it.get('is_passive_empty', False)):
                            simple = 'KOSONG_PASIF'
                        elif bool(it.get('is_oos', False)) or stk_f <= 0:
                            simple = 'HABIS'
                        elif bool(it.get('is_low_stock', False)) or stk_f <= low_thresh:
                            simple = 'MENIPIS'
                        else:
                            simple = 'TERSEDIA'

                    status_label, st_fill, st_font = status_excel_map[simple]
                    jenis_barang = str(it.get('ttn_jenis') or it.get('category_label') or guess_ttn_jenis_barang(it.get('name', '')))

                    ws.cell(row=cur_row, column=1, value=idx + 1).alignment = Alignment(horizontal="center")
                    ws.cell(row=cur_row, column=2, value=str(it.get('plu', ''))).alignment = Alignment(horizontal="center")
                    ws.cell(row=cur_row, column=3, value=str(it.get('name', ''))).alignment = Alignment(horizontal="left")
                    ws.cell(row=cur_row, column=4, value=jenis_barang).alignment = Alignment(horizontal="center")
                    ws.cell(row=cur_row, column=5, value=str(it.get('pareto_class', 'C'))).alignment = Alignment(horizontal="center")

                    st_cell = ws.cell(row=cur_row, column=6, value=status_label)
                    st_cell.alignment = Alignment(horizontal="center")
                    st_cell.fill = st_fill
                    st_cell.font = st_font

                    stk_cell = ws.cell(row=cur_row, column=7, value=float(it.get('qty_stock', 0.0) or 0.0))
                    stk_cell.number_format = '#,##0.0'
                    stk_cell.alignment = Alignment(horizontal="right")

                    min_cell = ws.cell(row=cur_row, column=8, value=int(it.get('min_stock', 0) or 0))
                    min_cell.number_format = '#,##0'
                    min_cell.alignment = Alignment(horizontal="right")

                    safe_cell = ws.cell(row=cur_row, column=9, value=int(it.get('safety_stock', 0) or 0))
                    safe_cell.number_format = '#,##0'
                    safe_cell.alignment = Alignment(horizontal="right")

                    saran_pcs_cell = ws.cell(row=cur_row, column=10, value=int(it.get('saran_beli_pcs', 0) or 0))
                    saran_pcs_cell.number_format = '#,##0'
                    saran_pcs_cell.alignment = Alignment(horizontal="right")

                    ws.cell(row=cur_row, column=11, value=str(it.get('saran_beli_label') or '')).alignment = Alignment(horizontal="center")

                    sold_cell = ws.cell(row=cur_row, column=12, value=float(it.get('qty_sold', 0.0) or 0.0))
                    sold_cell.number_format = '#,##0.0'
                    sold_cell.alignment = Alignment(horizontal="right")

                    pkm_cell = ws.cell(row=cur_row, column=13, value=float(it.get('pkm', 0.0) or 0.0))
                    pkm_cell.number_format = '#,##0.0'
                    pkm_cell.alignment = Alignment(horizontal="right")

                    price_cell = ws.cell(row=cur_row, column=14, value=float(it.get('unit_price', 0.0) or 0.0))
                    price_cell.number_format = '#,##0'
                    price_cell.alignment = Alignment(horizontal="right")

                    sales_cell = ws.cell(row=cur_row, column=15, value=float(it.get('sales_amount', 0.0) or 0.0))
                    sales_cell.number_format = '#,##0'
                    sales_cell.alignment = Alignment(horizontal="right")

                    qty_val = ""
                    if p_raw in parsed_qty_raw:
                        qty_val = _coerce_qty_override(parsed_qty_raw[p_raw])
                    elif p_norm in parsed_qty_norm:
                        qty_val = _coerce_qty_override(parsed_qty_norm[p_norm])

                    qty_cell = ws.cell(row=cur_row, column=16, value=qty_val)
                    qty_cell.alignment = Alignment(horizontal="center" if qty_val == "" else "right")
                    if isinstance(qty_val, (int, float)):
                        qty_cell.number_format = '#,##0' if isinstance(qty_val, int) else '#,##0.0'

                    ws.cell(row=cur_row, column=17, value="").alignment = Alignment(horizontal="left")

                    for c in range(1, 18):
                        ws.cell(row=cur_row, column=c).border = border_thin

                for col in ws.columns:
                    col_letter = get_column_letter(col[0].column)
                    max_len = 0
                    for cell in col:
                        if cell.row < 7:
                            continue
                        v_str = str(cell.value or '')
                        if len(v_str) > max_len:
                            max_len = len(v_str)
                    ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

                dir_name = os.path.dirname(target_file)
                if dir_name:
                    os.makedirs(dir_name, exist_ok=True)

                wb.save(target_file)
                return {
                    "success": True,
                    "path": target_file,
                    "selected_date": selected_date,
                    "total_items": len(items),
                }
            finally:
                wb.close()
        except PermissionError:
            return {
                "success": False,
                "is_locked": True,
                "error": "File Excel tujuan sedang dibuka di Microsoft Excel. Silakan simpan dan tutup file tersebut di Microsoft Excel terlebih dahulu sebelum melanjutkan.",
            }
        except Exception as e:
            if _resolve_api("_is_file_lock_exception", _is_file_lock_exception)(e):
                return {
                    "success": False,
                    "is_locked": True,
                    "error": "File Excel tujuan sedang dibuka di Microsoft Excel. Silakan tutup file tersebut di Microsoft Excel terlebih dahulu.",
                }
            return {"success": False, "error": str(e)}
