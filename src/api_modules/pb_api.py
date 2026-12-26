"""Purchase Booking (PB) Indogrosir, LPP By Divisi sync, daily PB sessions, and "Sudah Di-PB" checklist mixin."""

import datetime
import os
import sqlite3
import pandas as pd

from src.api_modules.dialogs import (
    _file_lock_error_dict,
    _is_file_lock_exception,
    _resolve_api,
)
from src.category_engine import (
    check_unclassified_items,
    classify_item_type,
    get_bkl_brand,
    get_category_label,
    is_non_ritel_item,
    is_ttn_item,
    is_ycg_excluded,
    map_department,
)
from src.database import (
    _normalize_iso_date,
    _safe_float,
    calculate_calendar_week_no,
    classify_stock_status,
    clean_plu_raw,
    deactivate_pb_session,
    find_matching_period_for_date,
    get_active_pb_session,
    get_all_periods,
    get_custom_product_categories_map,
    get_effective_live_stock_map,
    get_latest_items_lookup,
    get_lpp_snapshot_items_map,
    get_lpp_snapshots as db_get_lpp_snapshots,
    get_modis_placements_map,
    get_modis_summary as db_get_modis_summary,
    get_pareto_multi_period_lookup,
    get_pb_checked_items as db_get_pb_checked_items,
    get_pb_session_items,
    get_pb_settings as db_get_pb_settings,
    get_pb_sku_rules_map as db_get_pb_sku_rules_map,
    get_period_items,
    get_ycg_modis_plus,
    normalize_plu,
    reset_pb_checked_items as db_reset_pb_checked_items,
    save_lpp_snapshot,
    save_pb_session,
    save_pb_settings as db_save_pb_settings,
    save_pb_sku_rule as db_save_pb_sku_rule,
    save_ttn_stock_records_batch,
    set_pb_checked_item as db_set_pb_checked_item,
)
from src.pareto_engine import calculate_pareto
from src.parser import (
    detect_report_type,
    parse_excel_file,
    parse_lpp_by_divisi,
)
from src.pb_engine import (
    apply_pb_order_overrides,
    calculate_pb_recommendations,
    export_pb_excel,
)


class PbApiMixin:
    """Gate 2 LPP sync, PB Indogrosir recommendations, Excel export, and v3.5.2 'Sudah Di-PB' checklist."""

    def _sync_lpp_by_divisi_everywhere(self, target_file: str, lpp_res: dict) -> dict:
        """
        Menyimpan hasil parse_lpp_by_divisi ke:
        1. lpp_snapshots & lpp_snapshot_items (Kesehatan Stok & Cek Rak)
        2. pb_sessions & pb_session_items (Basis stok PB Indogrosir)
        3. ttn_stock_history (Pantauan & Belanja TTN 74xxxx / Divisi 550)
        Tanpa pernah menyentuh tabel periods atau items.
        """
        filename = os.path.basename(target_file)
        report_date = _normalize_iso_date(lpp_res.get('report_date'))
        store_name = lpp_res.get('store_name', 'TITAN EKSEKUTIF MART')
        lpp_items = lpp_res.get('items', [])
        lpp_summary = lpp_res.get('summary', {})

        # 1. Simpan ke lpp_snapshots & lpp_snapshot_items
        snapshot_meta = {
            'report_date': report_date,
            'store_name': store_name,
            'source_filename': filename,
            'total_sku': lpp_summary.get('total_sku', len(lpp_items)),
            'total_rp_akhir': lpp_summary.get('total_rp_akhir'),
            'total_rp_sales_hpp': lpp_summary.get('total_rp_sales_hpp'),
            'total_rp_mpp': lpp_summary.get('total_rp_mpp'),
            'oos_count': lpp_summary.get('oos_count'),
            'neg_stock_count': lpp_summary.get('neg_stock_count'),
            'dead_stock_count': lpp_summary.get('dead_stock_count'),
        }
        snapshot_id = _resolve_api("save_lpp_snapshot", save_lpp_snapshot)(snapshot_meta, lpp_items)

        # 2. Ambil konteks MODIS, custom categories, dan riwayat Pareto bulanan
        modis_map = _resolve_api("get_modis_placements_map", get_modis_placements_map)()
        ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()
        custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
        plu_map, name_map = _resolve_api("get_latest_items_lookup", get_latest_items_lookup)()

        period_id = None
        matching_period = None
        try:
            dt_obj = datetime.datetime.strptime(report_date, '%Y-%m-%d').date()
            matching_period = _resolve_api("find_matching_period_for_date", find_matching_period_for_date)(dt_obj)
            period_id = matching_period['id'] if matching_period else None
        except Exception:
            dt_obj = datetime.date.today()

        week_no = calculate_calendar_week_no(dt_obj)

        pb_rows = []
        ttn_records = []
        excluded_ycg_count = 0

        for idx, it in enumerate(lpp_items, start=1):
            plu_raw = clean_plu_raw(it.get('plu'))
            plu_norm = normalize_plu(plu_raw) if plu_raw else ''
            name_val = str(it.get('name') or '').strip()
            div_code = str(it.get('divisi_code') or '').strip()
            rack_entries = modis_map.get(plu_norm, [])
            rack_codes = [m['kode_modis'] for m in rack_entries]
            if plu_norm in ycg_modis_plus and 'YCGFO02026' not in rack_codes:
                rack_codes.append('YCGFO02026')

            item_type = classify_item_type(plu_raw, name_val, divisi_code=div_code, modis_racks=rack_codes)
            if item_type == 'YCG':
                excluded_ycg_count += 1
                continue
            if item_type == 'NON_RITEL':
                continue

            qty_stock = _safe_float(it.get('qty_akhir', 0.0), 0.0)
            qty_sold = _safe_float(it.get('qty_sales', 0.0), 0.0)
            rp_sales_hpp = _safe_float(it.get('rp_sales_hpp', 0.0), 0.0)

            hist = (plu_map.get(plu_norm) if plu_norm else None) or plu_map.get(plu_raw) or name_map.get(name_val.upper())
            unit_price = 0.0
            pkm_val = 0.0
            pareto_class = 'C'
            sales_amount = 0.0

            if hist:
                unit_price = float(hist.get('unit_price', 0.0) or 0.0)
                pkm_val = float(hist.get('pkm', 0.0) or 0.0)
                if hist.get('pareto_class') in ('A', 'B', 'C'):
                    pareto_class = str(hist['pareto_class'])

            if unit_price <= 0 and qty_sold > 0 and rp_sales_hpp > 0:
                unit_price = round(rp_sales_hpp / qty_sold, 2)

            if qty_sold > 0:
                if unit_price > 0:
                    sales_amount = qty_sold * unit_price
                elif rp_sales_hpp > 0:
                    sales_amount = rp_sales_hpp
                elif hist and float(hist.get('sales_amount', 0.0) or 0.0) > 0:
                    sales_amount = float(hist['sales_amount'])

            cat_code, cat_label = map_department(
                plu_raw,
                name=name_val,
                divisi_code=div_code,
                modis_racks=rack_codes,
                custom_map=custom_map,
            )

            if item_type == 'TTN':
                status_meta = classify_stock_status(qty_stock)
                ttn_records.append({
                    'report_date': report_date,
                    'period_id': period_id,
                    'plu': plu_raw,
                    'name': name_val,
                    'qty_stock': qty_stock,
                    'qty_sold': qty_sold,
                    'unit_price': unit_price,
                    'sales_amount': sales_amount,
                    'pkm': pkm_val,
                    'pareto_class': pareto_class,
                    'status': status_meta['status'],
                    'category_code': 'GROSIR_74',
                    'divisi_code': div_code,
                })

            pb_rows.append({
                'no': idx,
                'plu': plu_raw,
                'name': name_val,
                'qty_sold': qty_sold,
                'unit_price': unit_price,
                'sales_amount': sales_amount,
                'qty_stock': qty_stock,
                'pkm': pkm_val,
                'pareto_class': pareto_class,
                'cum_pct': 0.0,
                'rank_no': idx,
                'category_code': cat_code,
                'category_label': cat_label,
                'divisi_code': div_code,
                'item_type': item_type,
            })

        saved_ttn_count = _resolve_api("save_ttn_stock_records_batch", save_ttn_stock_records_batch)(
            ttn_records,
            replace_report_dates=True,
            report_dates_to_replace=[report_date],
        )

        df_pb = pd.DataFrame(pb_rows)
        session_info = {
            'session_label': f"Closing LPP ({report_date})",
            'source_filename': filename,
            'store_name': store_name,
            'session_date': report_date,
            'snapshot_id': snapshot_id,
            'period_id': period_id,
            'week_no': week_no,
        }
        session_id = _resolve_api("save_pb_session", save_pb_session)(session_info, df_pb)

        return {
            "success": True,
            "report_type": "LPP_BY_DIVISI",
            "report_date": report_date,
            "snapshot_id": snapshot_id,
            "session_id": session_id,
            "week_no": week_no,
            "period_id": period_id,
            "period_label": matching_period.get('period_label', '') if matching_period else '',
            "session_label": session_info['session_label'],
            "store_name": store_name,
            "source_filename": filename,
            "filename": filename,
            "total_sku": len(lpp_items),
            "total_items": len(df_pb),
            "ttn_count": len(ttn_records),
            "saved_count": saved_ttn_count,
            "excluded_ycg_count": excluded_ycg_count,
            "oos_count": int(lpp_summary.get('oos_count', 0)),
            "neg_stock_count": int(lpp_summary.get('neg_stock_count', 0)),
            "mpp_count": int(lpp_summary.get('mpp_count', 0)),
            "dead_stock_count": int(lpp_summary.get('dead_stock_count', 0)),
            "total_sales": float(df_pb['sales_amount'].sum() if not df_pb.empty else 0.0),
            "has_unclassified": False,
            "unclassified_items": [],
            "message": f"Berhasil memuat LPP By Divisi ({report_date}): {len(lpp_items)} SKU ({len(ttn_records)} TTN).",
        }

    def upload_lpp_divisi_dialog(self, file_path=None):
        """
        Gate 2 — Mengunggah file LPP By Divisi (Dalam Qty. & Rupiah) ke lpp_snapshots,
        sekaligus memperbarui basis stok PB Indogrosir, TTN, dan Kesehatan Stok.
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
                    f.read(64)
            except (PermissionError, OSError) as e:
                if is_lock_fn(e):
                    return lock_dict_fn(target_file)
                return {"success": False, "error": f"Gagal membaca file: {str(e)}"}

            lpp_res = _resolve_api("parse_lpp_by_divisi", parse_lpp_by_divisi)(target_file)
            if lpp_res.get('is_locked'):
                return lock_dict_fn(target_file)
            if not lpp_res.get('success'):
                return {
                    "success": False,
                    "is_locked": False,
                    "error": lpp_res.get('error', 'Format file LPP By Divisi tidak valid.'),
                }

            return self._sync_lpp_by_divisi_everywhere(target_file, lpp_res)
        except (PermissionError, OSError) as e:
            if is_lock_fn(e):
                return lock_dict_fn(file_path or "LPP.xls")
            return {"success": False, "error": str(e)}
        except Exception as e:
            if is_lock_fn(e):
                return lock_dict_fn(file_path or "LPP.xls")
            return {"success": False, "error": str(e)}

    def get_lpp_snapshots(self):
        """Mengembalikan daftar seluruh snapshot LPP By Divisi yang tersimpan."""
        try:
            snaps = _resolve_api("db_get_lpp_snapshots", db_get_lpp_snapshots)()
            return {"success": True, "snapshots": snaps}
        except Exception as e:
            return {"success": False, "error": str(e), "snapshots": []}

    def upload_pb_session_dialog(self, file_path=None):
        """
        Gate 2 — Membuka file dialog untuk mengunggah laporan stok harian khusus PB Indogrosir.
        Otomatis mendeteksi LPP_BY_DIVISI (disimpan ke lpp_snapshots + pb_sessions + ttn_stock_history)
        maupun LPP_QTY (disimpan ke pb_sessions). Menolak tegas TITAN_PARETO dan MODIS.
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
            if raw_df is None or raw_df.empty:
                return {"success": False, "error": "Tidak ada data barang yang valid dalam file Excel."}

            ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()
            ycg_mask = raw_df.apply(
                lambda r: is_ycg_excluded(
                    r.get('plu'),
                    r.get('name'),
                    modis_racks=(['YCGFO02026'] if normalize_plu(r.get('plu')) in ycg_modis_plus else None),
                ),
                axis=1,
            )
            excluded_ycg_count = int(ycg_mask.sum())
            if excluded_ycg_count > 0:
                raw_df = raw_df[~ycg_mask].copy().reset_index(drop=True)
            else:
                raw_df = raw_df.copy().reset_index(drop=True)

            if not raw_df.empty:
                nr_mask = raw_df.apply(
                    lambda r: is_non_ritel_item(r.get('name'), divisi_code=r.get('divisi_code', '')),
                    axis=1,
                )
                if int(nr_mask.sum()) > 0:
                    raw_df = raw_df[~nr_mask].copy().reset_index(drop=True)

            if raw_df.empty:
                return {
                    "success": True,
                    "session_id": None,
                    "snapshot_id": None,
                    "week_no": calculate_calendar_week_no(),
                    "period_id": None,
                    "period_label": "",
                    "session_label": "",
                    "store_name": parsed_data.get('store_name', 'TITAN EKSEKUTIF MART'),
                    "source_filename": os.path.basename(target_file),
                    "total_items": 0,
                    "excluded_ycg_count": excluded_ycg_count,
                    "total_sales": 0.0,
                    "has_unclassified": False,
                    "unclassified_items": [],
                }

            try:
                has_orig_class = 'pareto_class' in raw_df.columns
                orig_class_by_key = {}
                if has_orig_class:
                    for _, rr in raw_df.iterrows():
                        kp = clean_plu_raw(rr.get('plu', ''))
                        kn = str(rr.get('name', '') or '').strip().upper()
                        raw_cls = rr.get('pareto_class')
                        orig_class_by_key[(kp, kn)] = '' if (raw_cls is None or pd.isna(raw_cls)) else str(raw_cls).strip().upper()

                df_pareto = _resolve_api("calculate_pareto", calculate_pareto)(raw_df)
                if 'pkm' not in df_pareto.columns:
                    df_pareto['pkm'] = 0.0

                plu_map, name_map = _resolve_api("get_latest_items_lookup", get_latest_items_lookup)()
                is_stock_only_upload = (float(pd.to_numeric(df_pareto['qty_sold'], errors='coerce').fillna(0.0).sum()) == 0.0)
                raw_rep_date = str(parsed_data.get('report_date') or '').strip()
                if plu_map or name_map:
                    for idx, r in df_pareto.iterrows():
                        p = clean_plu_raw(r.get('plu', ''))
                        p_norm = normalize_plu(p) if p else ''
                        n = str(r.get('name', '') or '').strip().upper()
                        hist = (plu_map.get(p_norm) if p_norm else None) or plu_map.get(p) or name_map.get(n)
                        if hist:
                            cur_pkm = _safe_float(r.get('pkm', 0.0), 0.0)
                            if cur_pkm <= 0 and float(hist.get('pkm', 0.0) or 0.0) > 0:
                                df_pareto.at[idx, 'pkm'] = float(hist['pkm'])

                            orig_price = _safe_float(r.get('unit_price', 0.0), 0.0)
                            orig_qty = _safe_float(r.get('qty_sold', 0.0), 0.0)
                            orig_sales = _safe_float(r.get('sales_amount', 0.0), 0.0)

                            if orig_price <= 0 and float(hist.get('unit_price', 0.0) or 0.0) > 0:
                                df_pareto.at[idx, 'unit_price'] = float(hist['unit_price'])
                            # Hanya backfill qty_sold bulanan untuk file stok murni tanpa tanggal MTD LPP
                            if is_stock_only_upload and not raw_rep_date and orig_qty <= 0 and float(hist.get('qty_sold', 0.0) or 0.0) > 0:
                                df_pareto.at[idx, 'qty_sold'] = float(hist['qty_sold'])

                            eff_price = _safe_float(df_pareto.at[idx, 'unit_price'], 0.0)
                            if orig_sales <= 0:
                                if orig_qty > 0 and eff_price > 0:
                                    df_pareto.at[idx, 'sales_amount'] = orig_qty * eff_price
                                elif orig_qty <= 0 and float(hist.get('sales_amount', 0.0) or 0.0) > 0:
                                    df_pareto.at[idx, 'sales_amount'] = float(hist['sales_amount'])

                            orig_cls = orig_class_by_key.get((p, n), '')
                            if (not orig_cls or orig_sales <= 0) and hist.get('pareto_class') in ('A', 'B', 'C'):
                                if str(r.get('pareto_class', 'C')).strip() == 'C' and hist['pareto_class'] in ('A', 'B'):
                                    df_pareto.at[idx, 'pareto_class'] = hist['pareto_class']
                                elif not orig_cls and orig_sales <= 0:
                                    df_pareto.at[idx, 'pareto_class'] = hist['pareto_class']

                filename = os.path.basename(target_file)
                if raw_rep_date:
                    rep_iso = _normalize_iso_date(raw_rep_date)
                    try:
                        session_dt = datetime.datetime.strptime(rep_iso, '%Y-%m-%d').date()
                    except Exception:
                        session_dt = datetime.date.today()
                        rep_iso = session_dt.strftime('%Y-%m-%d')
                    stored_session_date = rep_iso
                else:
                    session_dt = datetime.date.today()
                    rep_iso = session_dt.strftime('%Y-%m-%d')
                    stored_session_date = session_dt.strftime("%d-%m-%Y")

                display_date_str = session_dt.strftime("%d-%m-%Y")
                week_no = calculate_calendar_week_no(session_dt)
                matching_period = _resolve_api("find_matching_period_for_date", find_matching_period_for_date)(session_dt)
                period_id = matching_period['id'] if matching_period else None

                session_info = {
                    'session_label': f"Stok PB Minggu {week_no} ({display_date_str})",
                    'source_filename': filename,
                    'store_name': parsed_data.get('store_name', 'TITAN EKSEKUTIF MART'),
                    'session_date': stored_session_date,
                    'snapshot_id': None,
                    'period_id': period_id,
                    'week_no': week_no,
                }
                session_id = _resolve_api("save_pb_session", save_pb_session)(session_info, df_pareto)

                # Sinkronkan pula item TTN (PLU 74 / TITAN) dari LPP_QTY ke ttn_stock_history (tanpa menyentuh lpp_snapshots)
                ttn_records = []
                for _, rr in df_pareto.iterrows():
                    p_raw_t = clean_plu_raw(rr.get('plu', ''))
                    n_val_t = str(rr.get('name', '') or '').strip()
                    div_t = str(rr.get('divisi_code', '') or '').strip()
                    if is_ttn_item(p_raw_t, n_val_t, divisi_code=div_t):
                        stk_t = _safe_float(rr.get('qty_stock', 0.0), 0.0)
                        st_meta = classify_stock_status(stk_t)
                        ttn_records.append({
                            'report_date': rep_iso,
                            'period_id': period_id,
                            'plu': p_raw_t,
                            'name': n_val_t,
                            'qty_stock': stk_t,
                            'qty_sold': _safe_float(rr.get('qty_sold', 0.0), 0.0),
                            'unit_price': _safe_float(rr.get('unit_price', 0.0), 0.0),
                            'sales_amount': _safe_float(rr.get('sales_amount', 0.0), 0.0),
                            'pkm': _safe_float(rr.get('pkm', 0.0), 0.0),
                            'pareto_class': str(rr.get('pareto_class', 'C') or 'C').strip().upper(),
                            'status': st_meta['status'],
                            'category_code': 'GROSIR_74',
                            'divisi_code': div_t,
                        })
                if ttn_records:
                    _resolve_api("save_ttn_stock_records_batch", save_ttn_stock_records_batch)(
                        ttn_records,
                        replace_report_dates=True,
                        report_dates_to_replace=[rep_iso],
                    )

                custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
                unclassified = _resolve_api("check_unclassified_items", check_unclassified_items)(
                    df_pareto.to_dict('records'),
                    custom_map,
                )

                return {
                    "success": True,
                    "session_id": session_id,
                    "snapshot_id": None,
                    "week_no": week_no,
                    "period_id": period_id,
                    "period_label": matching_period.get('period_label', '') if matching_period else '',
                    "session_label": session_info['session_label'],
                    "store_name": session_info['store_name'],
                    "source_filename": filename,
                    "total_items": len(df_pareto),
                    "excluded_ycg_count": excluded_ycg_count,
                    "total_sales": float(df_pareto['sales_amount'].sum() if not df_pareto.empty else 0.0),
                    "has_unclassified": len(unclassified) > 0,
                    "unclassified_items": unclassified,
                }
            except (sqlite3.OperationalError, sqlite3.DatabaseError) as oe:
                return {"success": False, "is_locked": False, "error": f"Kesalahan Database SQLite: {str(oe)}"}
            except Exception as se:
                return {"success": False, "is_locked": False, "error": f"Gagal menyimpan data ke sistem: {str(se)}"}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_active_pb_session_info(self):
        """Mengembalikan informasi mengenai sesi stok PB harian aktif jika ada."""
        try:
            active = _resolve_api("get_active_pb_session", get_active_pb_session)()
            if active:
                return {
                    "success": True,
                    "has_session": True,
                    "session": {
                        "id": active['id'],
                        "session_label": active.get('session_label', ''),
                        "source_filename": active.get('source_filename', ''),
                        "store_name": active.get('store_name', ''),
                        "session_date": active.get('session_date', ''),
                        "total_items": active.get('total_items', 0),
                        "snapshot_id": active.get('snapshot_id'),
                        "created_at": active.get('created_at', ''),
                    },
                }
            return {"success": True, "has_session": False, "session": None}
        except Exception as e:
            return {"success": False, "error": str(e), "has_session": False}

    def clear_pb_session(self):
        """Menonaktifkan draf sesi stok PB harian agar sistem kembali ke data bulanan fallback."""
        try:
            _resolve_api("deactivate_pb_session", deactivate_pb_session)()
            return {"success": True}
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # SUB-TAB 1: PB INDOGROSIR (DC) & CHECKLIST "SUDAH DI-PB" (v3.5.2)
    # =========================================================================

    def _prepare_pb_dataframe_and_context(self, period_id=None, use_session=None):
        active_session = _resolve_api("get_active_pb_session", get_active_pb_session)()
        _, live_stock_meta = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
        latest_lpp = live_stock_meta.get('snapshot')
        use_daily = False

        if use_session is True or str(period_id).lower() in ['session', 'daily']:
            if active_session:
                use_daily = True
        elif use_session is False:
            use_daily = False
        else:
            if period_id is None or str(period_id).lower() in ['session', 'daily', 'auto']:
                if active_session:
                    use_daily = True
            else:
                use_daily = False

        is_lpp_divisi_basis = False
        # Sinkronkan lpp_map dengan snapshot_id milik sesi aktif (jika ada), fallback ke latest_lpp sebagai cache HPP
        session_snap_id = active_session.get('snapshot_id') if (use_daily and active_session) else None
        target_lpp_snap_id = session_snap_id or (latest_lpp['id'] if latest_lpp else None)
        lpp_map = (
            _resolve_api("get_lpp_snapshot_items_map", get_lpp_snapshot_items_map)(target_lpp_snap_id)
            if target_lpp_snap_id
            else {}
        )
        is_hpp_from_cache = bool(target_lpp_snap_id and not session_snap_id)
        modis_map = _resolve_api("get_modis_placements_map", get_modis_placements_map)()
        ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()
        custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
        pareto_plu_map, pareto_name_map, pareto_unique_items = _resolve_api(
            "get_pareto_multi_period_lookup",
            get_pareto_multi_period_lookup,
        )()

        def _resolve_hpp_unit(lpp_item, fallback_sell_price):
            if lpp_item:
                q_ak = _safe_float(lpp_item.get('qty_akhir', 0.0), 0.0)
                r_ak = _safe_float(lpp_item.get('rp_akhir', 0.0), 0.0)
                if q_ak > 0 and r_ak > 0:
                    return round(r_ak / q_ak, 2), ('LPP_CACHE' if is_hpp_from_cache else 'LPP_AKHIR')
                q_sl = _safe_float(lpp_item.get('qty_sales', 0.0), 0.0)
                r_sl = _safe_float(lpp_item.get('rp_sales_hpp', 0.0), 0.0)
                if q_sl > 0 and r_sl > 0:
                    return round(r_sl / q_sl, 2), ('LPP_CACHE' if is_hpp_from_cache else 'LPP_SALES_HPP')
                q_in = _safe_float(lpp_item.get('qty_in_sup', 0.0), 0.0)
                r_in = _safe_float(lpp_item.get('rp_in_sup', 0.0), 0.0)
                if q_in > 0 and r_in > 0:
                    return round(r_in / q_in, 2), ('LPP_CACHE' if is_hpp_from_cache else 'LPP_IN_SUP')
                q_aw = _safe_float(lpp_item.get('qty_awal', 0.0), 0.0)
                r_aw = _safe_float(lpp_item.get('rp_awal', 0.0), 0.0)
                if q_aw > 0 and r_aw > 0:
                    return round(r_aw / q_aw, 2), ('LPP_CACHE' if is_hpp_from_cache else 'LPP_AWAL')
            return float(fallback_sell_price or 0.0), 'PARETO_SELL_EST'

        report_date = None
        selected_period_id = None
        if use_daily and active_session:
            df = _resolve_api("get_pb_session_items", get_pb_session_items)(active_session['id'])
            period_label = active_session.get('session_label') or f"Stok Harian ({active_session.get('source_filename', '')})"
            store_name = active_session.get('store_name', 'TITAN EKSEKUTIF MART')
            is_daily_session = True
            selected_period_id = active_session.get('period_id')
            is_lpp_divisi_basis = bool(active_session.get('snapshot_id') and latest_lpp)
            raw_sess_date = str(active_session.get('session_date') or '').strip()
            has_real_lpp_report_date = bool(
                is_lpp_divisi_basis
                or (len(raw_sess_date) >= 10 and raw_sess_date[4] == '-' and raw_sess_date[7] == '-')
            )
            report_date = (
                (raw_sess_date or (latest_lpp.get('report_date') if is_lpp_divisi_basis and latest_lpp else None))
                if has_real_lpp_report_date
                else None
            )
            session_info = {
                "id": active_session['id'],
                "session_label": active_session.get('session_label', ''),
                "source_filename": active_session.get('source_filename', ''),
                "store_name": active_session.get('store_name', ''),
                "session_date": active_session.get('session_date', ''),
                "total_items": active_session.get('total_items', 0),
                "snapshot_id": active_session.get('snapshot_id'),
            }
        else:
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            if not all_periods:
                return None, "Belum ada periode bulanan di database."

            selected = None
            if period_id is not None and str(period_id).isdigit():
                pid = int(period_id)
                selected = next((p for p in all_periods if p['id'] == pid), None)
                if not selected:
                    return None, f"Periode ID {pid} tidak ditemukan."
            else:
                selected = all_periods[-1]

            selected_period_id = selected['id']
            df = _resolve_api("get_period_items", get_period_items)(selected['id'])
            period_label = selected['period_label']
            store_name = selected.get('store_name', 'TITAN EKSEKUTIF MART')
            is_daily_session = False
            session_info = None

        search_hints_index = []
        hint_seen_norms = set()

        def _build_modis_search_text(rack_entries):
            if not rack_entries:
                return ''
            parts = []
            for m in rack_entries:
                parts.append(str(m.get('kode_modis', '') or ''))
                parts.append(str(m.get('rack_short', '') or ''))
                parts.append(str(m.get('nama_modis', '') or ''))
            return ' '.join(p for p in parts if p).strip()

        enriched_records = []
        seen_norms = set()

        if df is not None and not df.empty:
            raw_records = df.to_dict('records')
            for r in raw_records:
                p_raw = clean_plu_raw(r.get('plu', ''))
                p_norm = normalize_plu(p_raw) if p_raw else ''
                n_str = str(r.get('name', '') or '').strip()

                lpp_it = lpp_map.get(p_norm) if p_norm else None
                rack_entries = modis_map.get(p_norm, []) if p_norm else []
                rack_codes = [m['kode_modis'] for m in rack_entries]
                if p_norm in ycg_modis_plus and 'YCGFO02026' not in rack_codes:
                    rack_codes.append('YCGFO02026')

                # Preserve 7-digit leading-zero PLU if available in LPP or MODIS
                if lpp_it and len(clean_plu_raw(lpp_it.get('plu'))) > len(p_raw):
                    p_raw = clean_plu_raw(lpp_it['plu'])
                elif rack_entries and len(clean_plu_raw(rack_entries[0].get('plu_raw'))) > len(p_raw):
                    p_raw = clean_plu_raw(rack_entries[0]['plu_raw'])

                if p_norm:
                    seen_norms.add(p_norm)

                div_code = str(r.get('divisi_code') or (lpp_it.get('divisi_code') if lpp_it else '') or '').strip()
                div_name = str(r.get('divisi_name') or (lpp_it.get('divisi_name') if lpp_it else '') or '').strip()
                hist = (pareto_plu_map.get(p_norm) if p_norm else None) or pareto_plu_map.get(p_raw) or pareto_name_map.get(n_str.upper())

                pkm_val = _safe_float(r.get('pkm', 0.0), 0.0)
                unit_price = _safe_float(r.get('unit_price', 0.0), 0.0)
                qty_sold = _safe_float(r.get('qty_sold', 0.0), 0.0)
                sales_amount = _safe_float(r.get('sales_amount', 0.0), 0.0)
                pareto_class = str(r.get('pareto_class') or 'C').strip().upper()
                if pareto_class not in ('A', 'B', 'C'):
                    pareto_class = 'C'

                pareto_avg_qty = 0.0
                pareto_avg_sales = 0.0
                pareto_active_months = 0
                weighted_dsv = 0.0
                is_outlier_spike = False

                if hist:
                    pareto_avg_qty = float(hist.get('avg_monthly_qty', 0.0) or 0.0)
                    pareto_avg_sales = float(hist.get('avg_monthly_sales', 0.0) or 0.0)
                    pareto_active_months = int(hist.get('active_months', 0) or 0)
                    weighted_dsv = float(hist.get('weighted_dsv', 0.0) or 0.0)
                    is_outlier_spike = bool(hist.get('is_outlier_spike', False))
                    if pkm_val <= 0 and float(hist.get('pkm', 0.0) or 0.0) > 0:
                        pkm_val = float(hist['pkm'])
                    if unit_price <= 0 and float(hist.get('unit_price', 0.0) or 0.0) > 0:
                        unit_price = float(hist['unit_price'])
                    if is_daily_session and hist.get('pareto_class') in ('A', 'B', 'C'):
                        pareto_class = str(hist['pareto_class'])
                    if qty_sold > 0 and sales_amount <= 0:
                        if unit_price > 0:
                            sales_amount = qty_sold * unit_price
                        elif float(hist.get('sales_amount', 0.0) or 0.0) > 0:
                            sales_amount = float(hist['sales_amount'])

                if unit_price <= 0 and qty_sold > 0 and sales_amount > 0:
                    unit_price = round(sales_amount / qty_sold, 2)

                hpp_unit_val, hpp_src_val = _resolve_hpp_unit(lpp_it, unit_price)
                primary_modis = rack_entries[0] if rack_entries else None

                source_origin = ('PARETO_LPP' if hist else 'LPP_ONLY') if is_daily_session else 'DIRECT'
                itype = classify_item_type(p_raw, n_str, divisi_code=div_code, modis_racks=rack_codes)
                bkl_brand = get_bkl_brand(p_raw, n_str, modis_racks=rack_codes) if itype == 'REGULER' else ''
                is_bkl_flag = bool(bkl_brand)

                if itype in ('TTN', 'YCG', 'NON_RITEL') and p_norm and p_norm not in hint_seen_norms:
                    hint_seen_norms.add(p_norm)
                    search_hints_index.append({
                        'plu': p_raw,
                        'plu_norm': p_norm,
                        'name': n_str,
                        'reason': itype,
                    })
                elif is_bkl_flag and p_norm and p_norm not in hint_seen_norms:
                    hint_seen_norms.add(p_norm)
                    search_hints_index.append({
                        'plu': p_raw,
                        'plu_norm': p_norm,
                        'name': n_str,
                        'reason': 'BKL',
                        'bkl_brand': bkl_brand,
                    })

                cat_code, cat_label = map_department(
                    p_raw,
                    name=n_str,
                    divisi_code=div_code,
                    modis_racks=rack_codes,
                    custom_map=custom_map,
                )

                rec = dict(r)
                rec['plu'] = p_raw
                rec['name'] = n_str
                rec['pkm'] = pkm_val
                rec['unit_price'] = unit_price
                rec['hpp_unit'] = hpp_unit_val
                rec['hpp_source'] = hpp_src_val
                rec['qty_sold'] = qty_sold
                rec['sales_amount'] = sales_amount
                rec['pareto_class'] = pareto_class
                rec['pareto_avg_qty'] = pareto_avg_qty
                rec['pareto_avg_sales'] = pareto_avg_sales
                rec['pareto_active_months'] = pareto_active_months
                rec['weighted_dsv'] = weighted_dsv
                rec['is_outlier_spike'] = is_outlier_spike
                rec['source_origin'] = source_origin
                rec['divisi_code'] = div_code
                rec['divisi_name'] = div_name
                rec['modis_racks'] = rack_codes
                rec['kode_modis'] = primary_modis['kode_modis'] if primary_modis else ''
                rec['nama_modis'] = primary_modis.get('nama_modis', '') if primary_modis else ''
                rec['modis_shelf'] = int(primary_modis.get('shelfing', 9999) or 9999) if primary_modis else 9999
                rec['modis_urut'] = int(primary_modis.get('urut', 9999) or 9999) if primary_modis else 9999
                rec['modis_search_text'] = _build_modis_search_text(rack_entries)
                rec['item_type'] = itype
                rec['is_bkl'] = is_bkl_flag
                rec['bkl_brand'] = bkl_brand
                rec['category_code'] = cat_code
                rec['category_label'] = cat_label
                enriched_records.append(rec)

        # FULL OUTER MERGE (Opsi 2A): Tambahkan SKU Reguler DC yang ada di Pareto historis namun tidak tercetak di LPP
        if is_daily_session and pareto_unique_items:
            for p_it in pareto_unique_items:
                p_norm = p_it.get('plu_norm', '')
                if not p_norm or p_norm in seen_norms:
                    continue
                p_raw = p_it.get('plu_raw') or p_it.get('plu') or ''
                n_str = str(p_it.get('name', '') or '').strip()
                rack_entries = modis_map.get(p_norm, [])
                rack_codes = [m['kode_modis'] for m in rack_entries]
                if p_norm in ycg_modis_plus and 'YCGFO02026' not in rack_codes:
                    rack_codes.append('YCGFO02026')
                if rack_entries and len(clean_plu_raw(rack_entries[0].get('plu_raw'))) > len(p_raw):
                    p_raw = clean_plu_raw(rack_entries[0]['plu_raw'])

                itype = classify_item_type(p_raw, n_str, divisi_code='', modis_racks=rack_codes)
                if itype != 'REGULER':
                    if p_norm not in hint_seen_norms:
                        hint_seen_norms.add(p_norm)
                        search_hints_index.append({
                            'plu': p_raw,
                            'plu_norm': p_norm,
                            'name': n_str,
                            'reason': itype,
                        })
                    continue

                seen_norms.add(p_norm)
                bkl_brand_po = get_bkl_brand(p_raw, n_str, modis_racks=rack_codes)
                is_bkl_po = bool(bkl_brand_po)
                if is_bkl_po and p_norm not in hint_seen_norms:
                    hint_seen_norms.add(p_norm)
                    search_hints_index.append({
                        'plu': p_raw,
                        'plu_norm': p_norm,
                        'name': n_str,
                        'reason': 'BKL',
                        'bkl_brand': bkl_brand_po,
                    })
                cat_code, cat_label = map_department(
                    p_raw,
                    name=n_str,
                    divisi_code='',
                    modis_racks=rack_codes,
                    custom_map=custom_map,
                )
                primary_modis_po = rack_entries[0] if rack_entries else None
                u_price_po = float(p_it.get('unit_price', 0.0) or 0.0)
                hpp_po, hpp_src_po = _resolve_hpp_unit(lpp_map.get(p_norm), u_price_po)
                enriched_records.append({
                    'no': len(enriched_records) + 1,
                    'plu': p_raw,
                    'name': n_str,
                    'qty_stock': 0.0,
                    'pkm': float(p_it.get('pkm', 0.0) or 0.0),
                    'qty_sold': 0.0,
                    'unit_price': u_price_po,
                    'hpp_unit': hpp_po,
                    'hpp_source': hpp_src_po,
                    'sales_amount': float(p_it.get('avg_monthly_sales', 0.0) or 0.0),
                    'pareto_class': str(p_it.get('pareto_class', 'C') or 'C'),
                    'pareto_avg_qty': float(p_it.get('avg_monthly_qty', 0.0) or 0.0),
                    'pareto_avg_sales': float(p_it.get('avg_monthly_sales', 0.0) or 0.0),
                    'pareto_active_months': int(p_it.get('active_months', 0) or 0),
                    'weighted_dsv': float(p_it.get('weighted_dsv', 0.0) or 0.0),
                    'is_outlier_spike': bool(p_it.get('is_outlier_spike', False)),
                    'source_origin': 'PARETO_ONLY',
                    'divisi_code': '',
                    'divisi_name': '',
                    'modis_racks': rack_codes,
                    'kode_modis': primary_modis_po['kode_modis'] if primary_modis_po else '',
                    'nama_modis': primary_modis_po.get('nama_modis', '') if primary_modis_po else '',
                    'modis_shelf': int(primary_modis_po.get('shelfing', 9999) or 9999) if primary_modis_po else 9999,
                    'modis_urut': int(primary_modis_po.get('urut', 9999) or 9999) if primary_modis_po else 9999,
                    'modis_search_text': _build_modis_search_text(rack_entries),
                    'item_type': 'REGULER',
                    'is_bkl': is_bkl_po,
                    'bkl_brand': bkl_brand_po,
                    'category_code': cat_code,
                    'category_label': cat_label,
                })

        df_enriched = pd.DataFrame(enriched_records) if enriched_records else pd.DataFrame()
        total_pareto_periods = int(pareto_unique_items[0].get('total_periods', 0)) if pareto_unique_items else 0

        return {
            'df': df_enriched,
            'period_label': period_label,
            'selected_period_id': selected_period_id,
            'store_name': store_name,
            'is_daily_session': is_daily_session,
            'is_lpp_divisi_basis': is_lpp_divisi_basis,
            'report_date': report_date,
            'session_info': session_info,
            'latest_lpp': latest_lpp,
            'modis_map': modis_map,
            'custom_map': custom_map,
            'search_hints_index': search_hints_index,
            'total_pareto_periods': total_pareto_periods,
        }, None

    def get_pb_data(
        self,
        period_id=None,
        category_tab='ALL',
        class_filter='ALL',
        urgency_filter='ALL',
        search_query='',
        max_budget=0.0,
        stock_filter='ALL',
        channel_tab='ALL',
        use_session=None,
        modis_rack='ALL',
        sort_by='PARETO_PRIORITY',
        source_filter='ALL',
        include_bkl=False,
    ):
        """
        Menghitung rekomendasi Purchase Booking (PB) Hybrid Pareto x LPP untuk periode aktif atau sesi stok LPP harian.
        Mendukung kalibrasi LPP awal bulan (tgl 1-10), FULL OUTER MERGE (PARETO_LPP / LPP_ONLY / PARETO_ONLY),
        konsistensi penuh status_sederhana, indeks pencarian lintas-channel, pill lokasi rak MODIS, 7-digit PLU Copy POS,
        serta checklist persisten "Sudah Di-PB" berbasis session_key.
        """
        try:
            if len(str(search_query or '').strip()) > 10000:
                return {
                    "success": False,
                    "error": "pattern too complex: search query too long (max 10000 karakter).",
                    "items": [],
                    "metrics": {
                        'total_kritis': 0, 'total_oos': 0, 'total_menipis': 0, 'total_aman': 0,
                        'total_restock': 0, 'total_pareto_only': 0, 'total_lost_sales_daily': 0.0,
                        'total_class_a_kritis': 0, 'total_fast_moving_kritis': 0, 'total_stok_menipis': 0,
                        'total_safety_kritis': 0, 'total_reorder': 0, 'total_overload': 0,
                        'total_overload_capital': 0.0,
                        'total_reguler_dc': 0, 'total_plu_74': 0, 'total_estimasi_budget': 0.0,
                        'total_order_units': 0, 'channel_tab': channel_tab or 'ALL', 'active_channel_sku': 0,
                        'excluded_ycg_count': 0,
                    },
                }
            ctx, err = self._prepare_pb_dataframe_and_context(period_id=period_id, use_session=use_session)
            if err:
                return {"success": False, "error": err}

            df = ctx['df']
            period_label = ctx['period_label']
            store_name = ctx['store_name']
            is_daily_session = ctx['is_daily_session']
            is_lpp_divisi_basis = ctx['is_lpp_divisi_basis']
            report_date = ctx.get('report_date')
            session_info = ctx['session_info']
            latest_lpp = ctx['latest_lpp']
            modis_map = ctx['modis_map']
            search_hints_index = ctx.get('search_hints_index', [])
            total_pareto_periods = ctx.get('total_pareto_periods', 0)
            modis_summary = _resolve_api("db_get_modis_summary", db_get_modis_summary)()

            if is_daily_session and session_info and session_info.get('id'):
                session_key = f"session:{session_info['id']}"
            else:
                sel_pid = ctx.get('selected_period_id')
                if sel_pid is not None:
                    session_key = f"period:{sel_pid}"
                elif period_id is not None and str(period_id).isdigit():
                    session_key = f"period:{int(period_id)}"
                else:
                    session_key = "period:latest"

            checked_items = _resolve_api("db_get_pb_checked_items", db_get_pb_checked_items)(session_key)
            pb_settings = _resolve_api("db_get_pb_settings", db_get_pb_settings)()
            sku_rules_map = _resolve_api("db_get_pb_sku_rules_map", db_get_pb_sku_rules_map)()

            if df.empty:
                return {
                    "success": True,
                    "metrics": {
                        'total_kritis': 0, 'total_oos': 0, 'total_menipis': 0, 'total_aman': 0,
                        'total_restock': 0, 'total_pareto_only': 0, 'total_lost_sales_daily': 0.0,
                        'total_class_a_kritis': 0, 'total_fast_moving_kritis': 0, 'total_stok_menipis': 0,
                        'total_safety_kritis': 0, 'total_reorder': 0, 'total_overload': 0,
                        'total_overload_capital': 0.0,
                        'total_reguler_dc': 0, 'total_plu_74': 0, 'total_estimasi_budget': 0.0,
                        'total_order_units': 0, 'channel_tab': channel_tab or 'ALL', 'active_channel_sku': 0,
                        'excluded_ycg_count': 0,
                    },
                    "items": [],
                    "search_hints_index": search_hints_index,
                    "excluded_ycg_count": 0,
                    "period_label": period_label,
                    "report_date": report_date,
                    "total_pareto_periods": total_pareto_periods,
                    "is_daily_session": is_daily_session,
                    "is_lpp_divisi_basis": is_lpp_divisi_basis,
                    "session_info": session_info,
                    "session_key": session_key,
                    "checked_items": checked_items,
                    "pb_settings": pb_settings,
                    "lpp_snapshot": latest_lpp,
                    "modis_racks": modis_summary.get('racks', []),
                    "store_name": store_name,
                }

            pb_df, metrics = _resolve_api("calculate_pb_recommendations", calculate_pb_recommendations)(
                df,
                category_tab=category_tab or 'ALL',
                class_filter=class_filter or 'ALL',
                urgency_filter=urgency_filter or 'ALL',
                search_query=search_query or '',
                max_budget=float(max_budget or 0.0),
                stock_filter=stock_filter or 'ALL',
                channel_tab=channel_tab or 'ALL',
                include_all_lpp=bool(is_daily_session),
                report_date=(report_date if is_daily_session else None),
                sort_by=sort_by or 'PARETO_PRIORITY',
                source_filter=source_filter or 'ALL',
                include_bkl=bool(include_bkl),
                pb_settings=pb_settings,
                sku_rules_map=sku_rules_map,
            )

            rack_filter = str(modis_rack or 'ALL').strip().upper()
            filter_by_rack = rack_filter not in ('', 'ALL', 'NONE', 'NULL')
            filter_non_modis = (rack_filter == 'NON_MODIS')

            items_list = []
            if not pb_df.empty:
                for r in pb_df.to_dict('records'):
                    plu_raw = clean_plu_raw(r.get('plu', ''))
                    plu_norm = normalize_plu(plu_raw) if plu_raw else ''
                    rack_entries = modis_map.get(plu_norm, []) if plu_norm else []
                    item_rack_codes = [m['kode_modis'].upper() for m in rack_entries]

                    if filter_non_modis:
                        if item_rack_codes:
                            continue
                    elif filter_by_rack and rack_filter not in item_rack_codes:
                        continue

                    if filter_by_rack and not filter_non_modis:
                        ordered_entries = (
                            [m for m in rack_entries if m['kode_modis'].upper() == rack_filter]
                            + [m for m in rack_entries if m['kode_modis'].upper() != rack_filter]
                        )
                    else:
                        ordered_entries = rack_entries

                    primary_kode = ordered_entries[0]['kode_modis'] if ordered_entries else ''
                    primary_short = (ordered_entries[0].get('rack_short') or primary_kode) if ordered_entries else ''
                    primary_nama_modis = ordered_entries[0].get('nama_modis', '') if ordered_entries else ''
                    primary_pill = (
                        f"{primary_short} • S{ordered_entries[0]['shelfing']}-U{ordered_entries[0]['urut']}"
                        if ordered_entries else ''
                    )
                    loc_labels = [
                        f"{m['kode_modis']} ({m['rack_short']}) • S{m['shelfing']}-U{m['urut']}"
                        if m.get('rack_short') and m.get('rack_short') != m.get('kode_modis')
                        else f"{m['kode_modis']} • S{m['shelfing']}-U{m['urut']}"
                        for m in ordered_entries
                    ]
                    modis_location_str = " | ".join(loc_labels) if loc_labels else ""
                    modis_search_text = str(r.get('modis_search_text', '') or '')

                    cat_code = str(r.get('category_code') or r.get('category_key') or 'GENERAL').strip()
                    dept_label = get_category_label(cat_code)

                    ratio_val = r.get('stock_pkm_ratio')
                    ratio_num = float(ratio_val) if (ratio_val is not None and not pd.isna(ratio_val)) else None

                    items_list.append({
                        "no": len(items_list) + 1,
                        "plu": plu_raw,
                        "plu_raw": plu_raw,
                        "plu_norm": plu_norm,
                        "name": str(r.get('name', '')),
                        "pareto_class": str(r.get('pareto_class', 'C')),
                        "source_origin": str(r.get('source_origin', 'DIRECT')),
                        "category_code": cat_code,
                        "category_label": dept_label,
                        "department": dept_label,
                        "retail_dept": dept_label,
                        "category_type": str(r.get('category_type', 'REGULER_DC')),
                        "divisi_code": str(r.get('divisi_code', '')),
                        "divisi_name": str(r.get('divisi_name', '')),
                        "kode_modis": primary_kode,
                        "rack_short": primary_short,
                        "nama_modis": primary_nama_modis,
                        "modis_shelf": int(ordered_entries[0].get('shelfing', 9999) or 9999) if ordered_entries else 9999,
                        "modis_urut": int(ordered_entries[0].get('urut', 9999) or 9999) if ordered_entries else 9999,
                        "rack_fast_tier": int(r.get('rack_fast_tier', 4) or 4),
                        "rack_fast_rank": int(r.get('rack_fast_rank', 99) or 99),
                        "modis_racks": item_rack_codes,
                        "modis_location": modis_location_str,
                        "modis_locations": loc_labels,
                        "modis_primary_pill": primary_pill,
                        "modis_extra_count": max(0, len(ordered_entries) - 1),
                        "has_modis": bool(ordered_entries),
                        "modis_search_text": modis_search_text,
                        "qty_stock": float(r.get('qty_stock', 0)),
                        "pkm": float(r.get('pkm', 0)),
                        "min_display": int(r.get('min_display', 3) or 3),
                        "safety_stock": int(r.get('safety_stock', 1)),
                        "min_stock": int(r.get('min_stock', 3)),
                        "max_stock": int(r.get('max_stock', 10)),
                        "stock_zone": str(r.get('stock_zone', 'OPTIMAL')),
                        "stock_zone_label": str(r.get('stock_zone_label', '')),
                        "stock_zone_desc": str(r.get('stock_zone_desc', '')),
                        "velocity_tier": str(r.get('velocity_tier', 'REGULAR')),
                        "velocity_label": str(r.get('velocity_label', 'Reguler')),
                        "ss_days": float(r.get('ss_days', 1.5)),
                        "target_days": float(r.get('target_days', 9.0)),
                        "pack_size": int(r.get('pack_size', 1)),
                        "pack_unit": str(r.get('pack_unit', 'pcs')),
                        "pack_size_override": (int(r.get('pack_size_override')) if (r.get('pack_size_override') is not None and not pd.isna(r.get('pack_size_override'))) else None),
                        "needs_physical_check": bool(r.get('needs_physical_check', False)),
                        "is_outlier_spike": bool(r.get('is_outlier_spike', False)),
                        "is_cross_month_oos": bool(r.get('is_cross_month_oos', False)),
                        "order_reason_text": str(r.get('order_reason_text', '')),
                        "is_bkl": bool(r.get('is_bkl', False)),
                        "bkl_brand": str(r.get('bkl_brand', '')),
                        "qty_sold": float(r.get('qty_sold', 0)),
                        "lpp_qty_sold": float(r.get('lpp_qty_sold', r.get('qty_sold', 0))),
                        "effective_qty_sold": float(r.get('effective_qty_sold', r.get('qty_sold', 0))),
                        "effective_dsv": round(float(r.get('effective_dsv', 0.0)), 3),
                        "pareto_avg_qty": float(r.get('pareto_avg_qty', 0.0)),
                        "pareto_avg_sales": float(r.get('pareto_avg_sales', 0.0)),
                        "pareto_active_months": int(r.get('pareto_active_months', 0)),
                        "est_lost_sales_daily": float(r.get('est_lost_sales_daily', 0.0)),
                        "stock_pkm_ratio": ratio_num,
                        "doh_days": round(float(r.get('doh_days', 0)), 1),
                        "str_pct": round(float(r.get('str_pct', 0)), 1),
                        "unit_price": float(r.get('unit_price', 0)),
                        "hpp_unit": float(r.get('hpp_unit', r.get('unit_price', 0))),
                        "hpp_source": str(r.get('hpp_source', 'PARETO_SELL_EST')),
                        "cost_unit": float(r.get('cost_unit', r.get('unit_price', 0))),
                        "sales_amount": float(r.get('sales_amount', 0)),
                        "rekomendasi_order": int(r.get('rekomendasi_order', 0)),
                        "estimasi_biaya": float(r.get('estimasi_biaya', 0)),
                        "status_urgensi": str(r.get('status_urgensi', '')),
                        "urgency_level": str(r.get('urgency_level', 'KRITIS' if urgency_filter == 'KRITIS' else 'SEDANG')),
                        "urgency_code": str(r.get('urgency_code', '')),
                        "urgency_rank": int(r.get('urgency_rank', 3)),
                        "urgency_desc": str(r.get('urgency_desc', '')),
                        "status_sederhana": str(r.get('status_sederhana', 'Aman')),
                    })

            if filter_by_rack:
                metrics = dict(metrics)
                metrics['total_kritis'] = len(items_list)
                metrics['active_channel_sku'] = len(items_list)
                metrics['total_oos'] = sum(1 for it in items_list if it.get('status_sederhana') == 'Habis')
                metrics['total_menipis'] = sum(1 for it in items_list if it.get('status_sederhana') == 'Menipis')
                metrics['total_aman'] = sum(1 for it in items_list if it.get('status_sederhana') == 'Aman')
                metrics['total_restock'] = metrics['total_oos'] + metrics['total_menipis']
                metrics['total_pareto_only'] = sum(1 for it in items_list if it.get('source_origin') == 'PARETO_ONLY')
                metrics['total_safety_kritis'] = metrics['total_menipis']
                metrics['total_stok_menipis'] = metrics['total_menipis']
                metrics['total_reorder'] = metrics['total_restock']
                metrics['total_overload'] = sum(1 for it in items_list if it.get('status_sederhana') == 'Berlebih')
                metrics['total_overload_capital'] = float(sum(
                    float(it.get('qty_stock', 0) or 0) * float(it.get('unit_price', 0) or 0)
                    for it in items_list if it.get('status_sederhana') == 'Berlebih'
                ))
                metrics['total_lost_sales_daily'] = float(sum(
                    float(it.get('est_lost_sales_daily', 0) or 0)
                    for it in items_list if it.get('status_sederhana') == 'Habis'
                ))
                metrics['total_class_a_kritis'] = sum(
                    1 for it in items_list
                    if it.get('pareto_class') == 'A' and it.get('status_sederhana') in ('Habis', 'Menipis')
                )
                metrics['total_fast_moving_kritis'] = sum(
                    1 for it in items_list if int(it.get('urgency_rank', 3)) == 2
                )
                metrics['total_order_units'] = sum(int(it['rekomendasi_order']) for it in items_list)
                metrics['total_estimasi_budget'] = sum(float(it['estimasi_biaya']) for it in items_list)

            effective_hints = (
                [h for h in search_hints_index if h.get('reason') != 'BKL']
                if bool(include_bkl)
                else search_hints_index
            )
            return {
                "success": True,
                "metrics": metrics,
                "items": items_list,
                "search_hints_index": effective_hints,
                "excluded_ycg_count": int(metrics.get('excluded_ycg_count', 0)),
                "excluded_bkl_count": int(metrics.get('excluded_bkl_count', 0)),
                "total_bkl_count": int(metrics.get('total_bkl_count', 0)),
                "include_bkl": bool(include_bkl),
                "period_label": period_label,
                "report_date": report_date,
                "total_pareto_periods": total_pareto_periods,
                "is_daily_session": is_daily_session,
                "is_lpp_divisi_basis": is_lpp_divisi_basis,
                "session_info": session_info,
                "session_key": session_key,
                "checked_items": checked_items,
                "pb_settings": pb_settings,
                "lpp_snapshot": latest_lpp,
                "modis_racks": modis_summary.get('racks', []),
                "store_name": store_name,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def get_pb_checked_items(self, session_key):
        """Mengembalikan map barang yang sudah dicentang 'Sudah Di-PB' untuk session_key tertentu."""
        try:
            sk = str(session_key or '').strip()
            if not sk:
                return {"success": True, "session_key": "", "checked_items": {}}
            checked_map = _resolve_api("db_get_pb_checked_items", db_get_pb_checked_items)(sk)
            return {
                "success": True,
                "session_key": sk,
                "checked_items": checked_map,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "session_key": str(session_key or ''),
                "checked_items": {},
            }

    def set_pb_checked_item(self, session_key, plu, is_checked, order_qty=0):
        """Menyimpan atau menghapus tanda centang 'Sudah Di-PB' untuk satu PLU pada session_key aktif."""
        try:
            sk = str(session_key or '').strip()
            plu_clean = clean_plu_raw(plu)
            if isinstance(is_checked, str):
                checked_bool = is_checked.strip().lower() in ('true', '1', 'yes', 'y')
            else:
                checked_bool = bool(is_checked)
            try:
                qty_int = max(0, int(float(order_qty or 0)))
            except (TypeError, ValueError):
                qty_int = 0

            ok = _resolve_api("db_set_pb_checked_item", db_set_pb_checked_item)(
                sk,
                plu_clean,
                checked_bool,
                qty_int,
            )
            if not ok:
                return {
                    "success": False,
                    "error": "Session key atau PLU tidak valid.",
                    "session_key": sk,
                    "plu": plu_clean,
                    "is_checked": checked_bool,
                    "checked_order_qty": 0,
                }
            return {
                "success": True,
                "session_key": sk,
                "plu": plu_clean,
                "is_checked": checked_bool,
                "checked_order_qty": qty_int if checked_bool else 0,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "session_key": str(session_key or ''),
                "plu": clean_plu_raw(plu),
                "is_checked": False,
                "checked_order_qty": 0,
            }

    def reset_pb_checked_items(self, session_key):
        """Menghapus seluruh centang 'Sudah Di-PB' pada session_key tertentu."""
        try:
            sk = str(session_key or '').strip()
            if not sk:
                return {"success": True, "session_key": "", "deleted_count": 0}
            deleted = int(_resolve_api("db_reset_pb_checked_items", db_reset_pb_checked_items)(sk) or 0)
            return {
                "success": True,
                "session_key": sk,
                "deleted_count": deleted,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "session_key": str(session_key or ''),
                "deleted_count": 0,
            }

    def get_pb_settings(self):
        """Mengembalikan seluruh pengaturan PB & TTN pemilik toko yang tersimpan di SQLite."""
        try:
            settings = _resolve_api("db_get_pb_settings", db_get_pb_settings)()
            return {"success": True, "settings": settings}
        except Exception as e:
            return {"success": False, "error": str(e), "settings": {}}

    def save_pb_settings(self, settings_dict=None):
        """Menyimpan pengaturan PB & TTN pemilik toko (mode urut default, target hari, smart pack, dll.)."""
        try:
            if not isinstance(settings_dict, dict):
                return {"success": False, "error": "Format pengaturan tidak valid."}
            updated = _resolve_api("db_save_pb_settings", db_save_pb_settings)(settings_dict)
            return {"success": True, "settings": updated}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_pb_sku_rule(self, plu, pack_size_override=None, min_display_override=None, max_display_override=None):
        """Menyimpan override aturan per PLU (isi per dus / min-max pajangan) ke pb_sku_rules."""
        try:
            plu_clean = clean_plu_raw(plu)
            ok = _resolve_api("db_save_pb_sku_rule", db_save_pb_sku_rule)(
                plu_clean,
                pack_size_override=pack_size_override,
                min_display_override=min_display_override,
                max_display_override=max_display_override,
            )
            if not ok:
                return {"success": False, "error": "PLU tidak valid."}
            return {
                "success": True,
                "plu": plu_clean,
                "pack_size_override": pack_size_override,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_pb_excel(
        self,
        period_id=None,
        category_tab='ALL',
        class_filter='ALL',
        urgency_filter='ALL',
        search_query='',
        stock_filter='ALL',
        channel_tab='ALL',
        use_session=None,
        order_overrides=None,
        modis_rack='ALL',
        save_path=None,
        sort_by='PARETO_PRIORITY',
        source_filter='ALL',
        include_bkl=False,
    ):
        """
        Mengekspor formulir cetak PB standar operasional toko ke Excel (.xlsx).
        Mendukung inline order_overrides, filter modis_rack (termasuk NON_MODIS), sort_by, source_filter, dan 7-digit PLU.
        """
        try:
            if len(str(search_query or '').strip()) > 10000:
                return {"success": False, "error": "pattern too complex: search query too long (max 10000 karakter)."}
            ctx, err = self._prepare_pb_dataframe_and_context(period_id=period_id, use_session=use_session)
            if err:
                return {"success": False, "error": err}

            df = ctx['df']
            period_label = ctx['period_label']
            store_name = ctx['store_name']
            is_daily = ctx['is_daily_session']
            report_date = ctx.get('report_date')
            modis_map = ctx['modis_map']

            if df.empty:
                return {"success": False, "error": "Data periode kosong."}

            calc_pb_fn = _resolve_api("calculate_pb_recommendations", calculate_pb_recommendations)
            pb_settings = _resolve_api("db_get_pb_settings", db_get_pb_settings)()
            sku_rules_map = _resolve_api("db_get_pb_sku_rules_map", db_get_pb_sku_rules_map)()
            pb_df, metrics = calc_pb_fn(
                df,
                category_tab=category_tab or 'ALL',
                class_filter=class_filter or 'ALL',
                urgency_filter=urgency_filter or 'ALL',
                search_query=search_query or '',
                stock_filter=stock_filter or 'ALL',
                channel_tab=channel_tab or 'ALL',
                include_all_lpp=bool(is_daily),
                report_date=(report_date if is_daily else None),
                sort_by=sort_by or 'PARETO_PRIORITY',
                source_filter=source_filter or 'ALL',
                include_bkl=bool(include_bkl),
                pb_settings=pb_settings,
                sku_rules_map=sku_rules_map,
            )
            if not is_daily and order_overrides and isinstance(order_overrides, dict):
                override_norms = {normalize_plu(k) for k in order_overrides.keys() if k}
                existing_norms = {normalize_plu(p) for p in pb_df['plu']} if not pb_df.empty else set()
                missing_norms = override_norms - existing_norms
                if missing_norms:
                    full_df, _ = calc_pb_fn(
                        df,
                        category_tab=category_tab or 'ALL',
                        class_filter=class_filter or 'ALL',
                        urgency_filter=urgency_filter or 'ALL',
                        search_query=search_query or '',
                        stock_filter=stock_filter or 'ALL',
                        channel_tab=channel_tab or 'ALL',
                        include_all_lpp=True,
                        report_date=(report_date if is_daily else None),
                        sort_by=sort_by or 'PARETO_PRIORITY',
                        source_filter=source_filter or 'ALL',
                        include_bkl=bool(include_bkl),
                    )
                    extra_rows = full_df[full_df['plu'].apply(lambda p: normalize_plu(p) in missing_norms)]
                    if not extra_rows.empty:
                        pb_df = pd.concat([pb_df, extra_rows], ignore_index=True)
                        sort_spec = [
                            ('class_rank', True),
                            ('status_urg_rank', True),
                            ('urgency_rank', True),
                            ('pareto_priority_sales', False),
                            ('effective_qty_sold', False),
                        ]
                        avail_sort = [(c, asc) for c, asc in sort_spec if c in pb_df.columns]
                        if avail_sort:
                            pb_df = pb_df.sort_values(
                                by=[c for c, _ in avail_sort],
                                ascending=[asc for _, asc in avail_sort],
                            ).reset_index(drop=True)
                        pb_df['no'] = range(1, len(pb_df) + 1)

            rack_filter = str(modis_rack or 'ALL').strip().upper()
            if rack_filter not in ('', 'ALL', 'NONE', 'NULL'):
                if not pb_df.empty:
                    if rack_filter == 'NON_MODIS':
                        keep_mask = pb_df['plu'].apply(lambda p: len(modis_map.get(normalize_plu(p), [])) == 0)
                    else:
                        keep_mask = pb_df['plu'].apply(
                            lambda p: rack_filter in [m['kode_modis'].upper() for m in modis_map.get(normalize_plu(p), [])]
                        )
                    pb_df = pb_df[keep_mask].copy().reset_index(drop=True)
                    if not pb_df.empty:
                        pb_df['no'] = range(1, len(pb_df) + 1)
                metrics = dict(metrics)
                metrics['total_kritis'] = len(pb_df)
                metrics['active_channel_sku'] = len(pb_df)
                metrics['total_oos'] = int((pb_df['status_sederhana'] == 'Habis').sum()) if not pb_df.empty else 0
                metrics['total_menipis'] = int((pb_df['status_sederhana'] == 'Menipis').sum()) if not pb_df.empty else 0
                metrics['total_safety_kritis'] = metrics['total_menipis']
                metrics['total_stok_menipis'] = metrics['total_menipis']
                metrics['total_reorder'] = metrics['total_oos'] + metrics['total_menipis']
                if not pb_df.empty and 'status_sederhana' in pb_df.columns:
                    ov_df = pb_df[pb_df['status_sederhana'] == 'Berlebih']
                    metrics['total_overload'] = int(len(ov_df))
                    metrics['total_overload_capital'] = float((ov_df['qty_stock'] * ov_df['unit_price']).sum()) if not ov_df.empty else 0.0
                else:
                    metrics['total_overload'] = 0
                    metrics['total_overload_capital'] = 0.0
                metrics['total_class_a_kritis'] = int(((pb_df['pareto_class'] == 'A') & (pb_df['status_sederhana'].isin(['Habis', 'Menipis']))).sum()) if not pb_df.empty else 0
                metrics['total_fast_moving_kritis'] = int((pb_df['urgency_rank'] == 2).sum()) if not pb_df.empty else 0
                metrics['total_order_units'] = int(pb_df['rekomendasi_order'].sum()) if not pb_df.empty else 0
                metrics['total_estimasi_budget'] = float(pb_df['estimasi_biaya'].sum()) if not pb_df.empty else 0.0

            if order_overrides:
                pb_df, metrics = _resolve_api("apply_pb_order_overrides", apply_pb_order_overrides)(
                    pb_df,
                    metrics,
                    order_overrides,
                )

            label_slug = period_label.replace(' ', '_').replace('/', '-').replace(':', '-')
            is_plu_74 = (channel_tab == 'PLU_74') or (category_tab == 'PLU_74')
            prefix_file = "Checklist_Belanja_PLU74" if is_plu_74 else "Formulir_PB_Indogrosir"
            default_filename = f"{prefix_file}_Harian_{label_slug}.xlsx" if is_daily else f"{prefix_file}_{label_slug}.xlsx"

            out_path, err_resp = self._resolve_save_file_path(save_path, default_filename)
            if err_resp:
                return err_resp

            store_info = {'storeName': store_name, 'storeCode': 'O8BM'}
            _resolve_api("export_pb_excel", export_pb_excel)(
                pb_df,
                metrics,
                out_path,
                period_label=period_label,
                store_info=store_info,
                channel_tab=(channel_tab if channel_tab != 'ALL' else category_tab),
            )
            return {"success": True, "path": out_path}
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
