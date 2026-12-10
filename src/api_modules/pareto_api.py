"""Monthly Pareto periods, Top/Flop 50, multi-period recap, and Pareto export mixin for JsApi."""

import os
import sqlite3
import pandas as pd

from src.api_modules.dialogs import (
    _file_lock_error_dict,
    _is_file_lock_exception,
    _resolve_api,
)
from src.category_engine import (
    classify_item_type,
    classify_product,
    get_category_icon,
    get_category_label,
    get_category_metadata,
    guess_ttn_jenis_barang,
    is_ttn_item,
)
from src.database import (
    _safe_float,
    clean_plu_raw,
    delete_period,
    get_all_periods,
    get_custom_product_categories_map,
    get_effective_live_stock_map,
    get_modis_placements_map,
    get_modis_summary as db_get_modis_summary,
    get_period_items,
    get_periods_in_range,
    get_ycg_modis_plus,
    normalize_plu,
    save_period_data,
)
from src.pareto_engine import (
    calculate_pareto,
    calculate_top_flop_pareto,
    export_pareto_to_excel,
)
from src.parser import parse_excel_file
from src.recap_engine import (
    calculate_multi_period_recap,
    export_multi_period_recap_excel,
)


class ParetoApiMixin:
    """Gate 1 monthly Pareto periods, Top/Flop 50, multi-period recap, and Excel export endpoints."""

    def get_periods(self):
        """Mengembalikan seluruh daftar periode laporan yang ada di database."""
        try:
            periods = _resolve_api("get_all_periods", get_all_periods)()
            return {"success": True, "periods": periods}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _enrich_pareto_row(
        self,
        r,
        custom_map,
        modis_map,
        lpp_map,
        ycg_modis_plus,
    ):
        plu_val = clean_plu_raw(r.get('plu', ''))
        plu_norm = normalize_plu(plu_val) if plu_val else ''
        name_val = str(r.get('name', '') or '').strip()

        lpp_it = lpp_map.get(plu_norm) if plu_norm else None
        rack_entries = modis_map.get(plu_norm, []) if plu_norm else []
        rack_codes = [m['kode_modis'].upper() for m in rack_entries]
        if plu_norm in ycg_modis_plus and 'YCGFO02026' not in rack_codes:
            rack_codes.append('YCGFO02026')

        if lpp_it and len(clean_plu_raw(lpp_it.get('plu'))) > len(plu_val):
            plu_val = clean_plu_raw(lpp_it['plu'])
        elif rack_entries and len(clean_plu_raw(rack_entries[0].get('plu_raw'))) > len(plu_val):
            plu_val = clean_plu_raw(rack_entries[0]['plu_raw'])

        div_code = str(lpp_it.get('divisi_code') or '') if lpp_it else ''
        div_name = str(lpp_it.get('divisi_name') or '') if lpp_it else ''

        cat_info = classify_product(
            plu_val,
            name_val,
            custom_map,
            divisi_code=div_code,
            modis_racks=rack_entries,
        )
        stored_code = str(r.get('category_code') or '').strip().upper()
        if cat_info.get('rule_source') == 'FALLBACK_UNCLASSIFIED' and stored_code and stored_code != 'GENERAL':
            s_meta = get_category_metadata(stored_code)
            cat_code = s_meta['code']
            cat_label = str(r.get('category_label') or s_meta['label']).strip()
            cat_icon = str(r.get('category_icon') or s_meta['icon']).strip()
        else:
            cat_code = cat_info['category_code']
            cat_label = cat_info['category_label']
            cat_icon = cat_info['icon']

        loc_labels = [
            f"{m['kode_modis']} ({m['rack_short']}) \u2022 S{m['shelfing']}-U{m['urut']}"
            if m.get('rack_short') and m.get('rack_short') != m.get('kode_modis')
            else f"{m['kode_modis']} \u2022 S{m['shelfing']}-U{m['urut']}"
            for m in rack_entries
        ]
        primary_kode = rack_entries[0]['kode_modis'] if rack_entries else ''
        primary_short = (rack_entries[0].get('rack_short') or primary_kode) if rack_entries else ''
        primary_nama = (rack_entries[0].get('nama_modis') or primary_kode) if rack_entries else ''
        primary_pill = (
            f"{primary_short} \u2022 S{rack_entries[0]['shelfing']}-U{rack_entries[0]['urut']}"
            if rack_entries else ''
        )
        modis_location_str = ' | '.join(loc_labels) if loc_labels else ''

        itype = classify_item_type(plu_val, name_val, divisi_code=div_code, modis_racks=rack_codes)
        ttn_jenis_val = ''
        if itype == 'TTN':
            c_entry = custom_map.get(plu_val) or custom_map.get(plu_norm)
            if isinstance(c_entry, dict):
                ttn_jenis_val = str(c_entry.get('ttn_jenis') or '').strip()
            if not ttn_jenis_val:
                ttn_jenis_val = guess_ttn_jenis_barang(name_val)
        lpp_qty_akhir = None
        lpp_status = None
        if lpp_it is not None:
            lpp_qty_akhir = _safe_float(lpp_it.get('qty_akhir', 0.0), 0.0)
            if lpp_qty_akhir < 0:
                lpp_status = 'DEFICIT'
            elif lpp_qty_akhir <= 0:
                lpp_status = 'OOS'
            else:
                lpp_status = 'AVAILABLE'

        return {
            "plu": plu_val,
            "plu_norm": plu_norm,
            "name": name_val,
            "category_code": cat_code,
            "category_label": cat_label,
            "department": cat_label,
            "category_icon": cat_icon,
            "is_custom_category": (plu_val in custom_map) or (plu_norm in custom_map),
            "divisi_code": div_code,
            "divisi_name": div_name,
            "ttn_jenis": ttn_jenis_val,
            "kode_modis": primary_kode,
            "rack_short": primary_short,
            "nama_modis": primary_nama,
            "modis_racks": rack_codes,
            "modis_location": modis_location_str,
            "modis_locations": loc_labels,
            "modis_primary_pill": primary_pill,
            "modis_extra_count": max(0, len(rack_entries) - 1),
            "has_modis": bool(rack_entries),
            "item_type": itype,
            "lpp_qty_akhir": lpp_qty_akhir,
            "lpp_status": lpp_status,
        }

    def get_period_data(self, period_id):
        """
        Mengembalikan ringkasan eksekutif KPI dan seluruh daftar item
        untuk periode laporan yang dipilih (diperkaya otomatis dengan MODIS & LPP).
        """
        try:
            pid = int(period_id)
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            selected_period = next((p for p in all_periods if p['id'] == pid), None)
            if not selected_period:
                return {"success": False, "error": f"Periode ID {pid} tidak ditemukan."}

            modis_summary = _resolve_api("db_get_modis_summary", db_get_modis_summary)()
            lpp_map, live_stock_meta = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
            df = _resolve_api("get_period_items", get_period_items)(pid)
            if df.empty:
                empty_kpi = {
                    "total_sales": 0.0,
                    "total_qty": 0.0,
                    "total_sku": 0,
                    "class_a_sales": 0.0, "class_a_pct": 0.0, "class_a_sku": 0, "class_a_sku_pct": 0.0,
                    "class_b_sales": 0.0, "class_b_pct": 0.0, "class_b_sku": 0, "class_b_sku_pct": 0.0,
                    "class_c_sales": 0.0, "class_c_pct": 0.0, "class_c_sku": 0, "class_c_sku_pct": 0.0,
                }
                return {
                    "success": True,
                    "period": selected_period,
                    "kpi": empty_kpi,
                    "summary": empty_kpi,
                    "has_modis": bool(modis_summary.get('has_data', False)),
                    "has_lpp": bool(live_stock_meta.get('has_stock', False)),
                    "lpp_report_date": live_stock_meta.get('report_date'),
                    "modis_racks": modis_summary.get('racks', []),
                    "rack_summary": [],
                    "items": [],
                }

            total_sales = float(df['sales_amount'].sum())
            total_qty = float(df['qty_sold'].sum())
            total_sku = len(df)

            df_a = df[df['pareto_class'] == 'A']
            df_b = df[df['pareto_class'] == 'B']
            df_c = df[df['pareto_class'] == 'C']

            sales_a = float(df_a['sales_amount'].sum())
            sales_b = float(df_b['sales_amount'].sum())
            sales_c = float(df_c['sales_amount'].sum())

            pct_a = (sales_a / total_sales * 100.0) if total_sales > 0 else 0
            pct_b = (sales_b / total_sales * 100.0) if total_sales > 0 else 0
            pct_c = (sales_c / total_sales * 100.0) if total_sales > 0 else 0

            sku_pct_a = (len(df_a) / total_sku * 100.0) if total_sku > 0 else 0
            sku_pct_b = (len(df_b) / total_sku * 100.0) if total_sku > 0 else 0
            sku_pct_c = (len(df_c) / total_sku * 100.0) if total_sku > 0 else 0

            kpi = {
                "total_sales": total_sales,
                "total_qty": total_qty,
                "total_sku": total_sku,
                "class_a_sales": sales_a,
                "class_a_pct": round(pct_a, 1),
                "class_a_sku": len(df_a),
                "class_a_sku_pct": round(sku_pct_a, 1),
                "class_b_sales": sales_b,
                "class_b_pct": round(pct_b, 1),
                "class_b_sku": len(df_b),
                "class_b_sku_pct": round(sku_pct_b, 1),
                "class_c_sales": sales_c,
                "class_c_pct": round(pct_c, 1),
                "class_c_sku": len(df_c),
                "class_c_sku_pct": round(sku_pct_c, 1),
            }

            custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
            modis_map = _resolve_api("get_modis_placements_map", get_modis_placements_map)()
            ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()

            rack_buckets = {}
            items_records = []
            for r in df.to_dict('records'):
                enr = self._enrich_pareto_row(r, custom_map, modis_map, lpp_map, ycg_modis_plus)
                p_cls = str(r.get('pareto_class', 'C') or 'C').strip()
                s_amt = float(r.get('sales_amount', 0.0) or 0.0)
                q_sold = float(r.get('qty_sold', 0.0) or 0.0)
                u_price = float(r.get('unit_price', 0.0) or 0.0)
                if u_price <= 0 and q_sold > 0 and s_amt > 0:
                    u_price = round(s_amt / q_sold, 2)
                rec = {
                    "rank_no": int(r.get('rank_no', 0) or 0),
                    "pareto_class": p_cls,
                    "qty_sold": q_sold,
                    "unit_price": u_price,
                    "sales_amount": s_amt,
                    "cum_pct": round(float(r.get('cum_pct', 0.0) or 0.0), 2),
                    "qty_stock": float(r.get('qty_stock', 0.0) or 0.0),
                    "pkm": float(r.get('pkm', 0.0) or 0.0),
                    **enr,
                }
                items_records.append(rec)

                b_key = enr['kode_modis'] if enr['has_modis'] else 'NON_MODIS'
                if b_key not in rack_buckets:
                    rack_buckets[b_key] = {
                        "kode_modis": b_key,
                        "rack_short": enr['rack_short'] if enr['has_modis'] else 'Non-MODIS',
                        "nama_modis": enr['nama_modis'] if enr['has_modis'] else 'Belum Ada di MODIS',
                        "total_sales": 0.0,
                        "total_qty": 0.0,
                        "sku_count": 0,
                        "class_a_sku": 0,
                        "class_b_sku": 0,
                        "class_c_sku": 0,
                        "oos_sku": 0,
                    }
                bk = rack_buckets[b_key]
                bk['total_sales'] += s_amt
                bk['total_qty'] += q_sold
                bk['sku_count'] += 1
                if p_cls == 'A':
                    bk['class_a_sku'] += 1
                elif p_cls == 'B':
                    bk['class_b_sku'] += 1
                else:
                    bk['class_c_sku'] += 1
                if enr['lpp_status'] in ('OOS', 'DEFICIT'):
                    bk['oos_sku'] += 1

            rack_list = [v for k, v in rack_buckets.items() if k != 'NON_MODIS']
            rack_list.sort(key=lambda x: (x['total_sales'], x['sku_count']), reverse=True)
            if 'NON_MODIS' in rack_buckets:
                rack_list.append(rack_buckets['NON_MODIS'])
            for rk in rack_list:
                rk['sales_pct'] = round((rk['total_sales'] / total_sales * 100.0), 1) if total_sales > 0 else 0.0

            return {
                "success": True,
                "period": selected_period,
                "kpi": kpi,
                "summary": kpi,
                "has_modis": bool(modis_summary.get('has_data', False)),
                "has_lpp": bool(live_stock_meta.get('has_stock', False)),
                "lpp_report_date": live_stock_meta.get('report_date'),
                "lpp_stock_source": live_stock_meta.get('source'),
                "modis_racks": modis_summary.get('racks', []),
                "rack_summary": rack_list,
                "items": items_records,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def _import_single_pareto_file(self, target_file):
        if not os.path.exists(target_file):
            return {"success": False, "error": "File tidak ditemukan."}

        is_lock_fn = _resolve_api("_is_file_lock_exception", _is_file_lock_exception)
        lock_dict_fn = _resolve_api("_file_lock_error_dict", _file_lock_error_dict)

        try:
            with open(target_file, 'rb') as f:
                f.read(1024)
        except (PermissionError, OSError) as e:
            if is_lock_fn(e):
                return lock_dict_fn(target_file)
            return {"success": False, "error": f"Gagal membaca file: {str(e)}"}

        try:
            parsed_data = _resolve_api("parse_excel_file", parse_excel_file)(target_file, mode='sales')
        except Exception as pe:
            if is_lock_fn(pe):
                return lock_dict_fn(target_file)
            if isinstance(pe, ValueError):
                return {"success": False, "error": str(pe)}
            return {"success": False, "error": f"Gagal memproses file Excel: {str(pe)}"}

        raw_df = parsed_data.get('df') if 'df' in parsed_data else parsed_data.get('items')
        if raw_df is None or raw_df.empty:
            return {"success": False, "error": "Tidak ada data barang yang valid dalam file Excel."}

        try:
            df_pareto = _resolve_api("calculate_pareto", calculate_pareto)(raw_df)
            period_id = _resolve_api("save_period_data", save_period_data)(parsed_data, df_pareto)

            p_type = str(parsed_data.get('period_type') or 'MONTHLY_FULL')
            d_span = int(parsed_data.get('days_span') or 30)
            m_days = int(parsed_data.get('month_days') or 30)
            replaced_partials = parsed_data.get('_replaced_partial_labels') or []

            notice = ""
            if replaced_partials:
                notice = f"Arsip parsial lama ({', '.join(replaced_partials)}) otomatis diperbarui."
            elif p_type == 'PARTIAL_MONTH':
                notice = f"Tersimpan sebagai periode parsial ({d_span}/{m_days} hari). Grafik MoM & Order PB tetap memakai bulan penuh."

            return {
                "success": True,
                "period_id": period_id,
                "period_label": parsed_data.get('period_label', ''),
                "period_type": p_type,
                "days_span": d_span,
                "month_days": m_days,
                "replaced_partials": replaced_partials,
                "duration_notice": notice,
                "store_name": parsed_data.get('store_name', 'TITAN EKSEKUTIF MART'),
                "total_items": len(df_pareto),
                "total_sales": float(df_pareto['sales_amount'].sum()),
                "has_unclassified": False,
                "unclassified_items": [],
            }
        except ValueError as ve:
            return {"success": False, "error": str(ve)}
        except (sqlite3.OperationalError, sqlite3.DatabaseError) as oe:
            return {"success": False, "is_locked": False, "error": f"Kesalahan Database SQLite: {str(oe)}"}
        except Exception as se:
            return {"success": False, "is_locked": False, "error": f"Gagal menyimpan data ke sistem: {str(se)}"}

    def upload_excel_dialog(self, file_path=None):
        """
        Gate 1 — Pintu Arsip Bulanan Resmi (v3.5 Smart Duration + Multi-Select Batch Upload):
        - Hanya menerima Laporan Penjualan Pareto (TITAN_PARETO) dengan omset > 0.
        - Menolak otomatis file lintas-bulan (multi-bulan), LPP, maupun MODIS.
        - Mendukung pilih banyak file bulanan sekaligus (allow_multiple=True).
        """
        try:
            target_files, err_resp = self._resolve_open_file_paths(file_path, allow_multiple=True)
            if err_resp:
                return err_resp

            if len(target_files) == 1:
                return self._import_single_pareto_file(target_files[0])

            succeeded = []
            failed = []
            for fp in target_files:
                res = self._import_single_pareto_file(fp)
                if res.get("success"):
                    succeeded.append(res)
                else:
                    failed.append({
                        "filename": os.path.basename(fp),
                        "error": res.get("error", "Gagal mengimpor file."),
                        "is_locked": bool(res.get("is_locked", False)),
                    })

            if not succeeded:
                return {
                    "success": False,
                    "batch": True,
                    "uploaded_count": 0,
                    "failed_count": len(failed),
                    "is_locked": any(f.get("is_locked") for f in failed),
                    "errors": failed,
                    "error": "\n".join(f"• {f['filename']}: {f['error']}" for f in failed),
                }

            return {
                "success": True,
                "batch": True,
                "uploaded_count": len(succeeded),
                "failed_count": len(failed),
                "results": succeeded,
                "errors": failed,
                "period_id": succeeded[-1]["period_id"],
                "period_label": ", ".join(r["period_label"] for r in succeeded),
                "total_items": sum(int(r.get("total_items", 0)) for r in succeeded),
                "total_sales": sum(float(r.get("total_sales", 0.0)) for r in succeeded),
                "has_unclassified": False,
                "unclassified_items": [],
                "error": "\n".join(f"• {f['filename']}: {f['error']}" for f in failed) if failed else None,
            }
        except Exception as e:
            if _resolve_api("_is_file_lock_exception", _is_file_lock_exception)(e):
                return {"success": False, "is_locked": True, "error": "File Excel sedang dibuka di Microsoft Excel. Tutup terlebih dahulu."}
            return {"success": False, "error": str(e)}

    def delete_period_by_id(self, period_id):
        """Menghapus periode dan seluruh item di dalamnya secara permanen."""
        try:
            pid = int(period_id)
            _resolve_api("delete_period", delete_period)(pid)
            return {"success": True, "period_id": pid}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_pareto_excel(
        self,
        period_id,
        category_filter='ALL',
        save_path=None,
        modis_rack='ALL',
        class_filter='ALL',
        hide_non_retail=False,
    ):
        """
        Mengekspor data tabel Pareto bulanan ke file Excel (.xlsx), mendukung filter
        Departemen Ritel, Rak MODIS (termasuk NON_MODIS), Kelas Pareto, dan Non-Ritel/YCG.
        """
        try:
            pid = int(period_id)
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            selected = next((p for p in all_periods if p['id'] == pid), None)
            if not selected:
                return {"success": False, "error": "Periode tidak ditemukan."}

            period_payload = self.get_period_data(pid)
            if not period_payload.get('success'):
                return {"success": False, "error": period_payload.get('error', 'Data periode kosong.')}

            items_list = period_payload.get('items', [])
            if not items_list:
                return {"success": False, "error": "Data periode kosong."}

            cat_clean = str(category_filter or 'ALL').upper().strip()
            rack_clean = str(modis_rack or 'ALL').upper().strip()
            cls_clean = str(class_filter or 'ALL').upper().strip()
            hide_nr = bool(hide_non_retail)

            filtered = []
            for it in items_list:
                if hide_nr and it.get('item_type') in ('YCG', 'NON_RITEL'):
                    continue
                if cat_clean and cat_clean != 'ALL':
                    c_code = str(it.get('category_code') or '').upper().strip()
                    if cat_clean == 'GROSIR_74':
                        if not is_ttn_item(it.get('plu'), it.get('name'), c_code, divisi_code=it.get('divisi_code')):
                            continue
                    elif c_code != cat_clean:
                        continue
                if rack_clean and rack_clean not in ('ALL', 'NONE', 'NULL'):
                    if rack_clean == 'TTN_74':
                        if it.get('item_type') != 'TTN' and not is_ttn_item(it.get('plu'), it.get('name'), it.get('category_code'), divisi_code=it.get('divisi_code')):
                            continue
                    elif rack_clean == 'NON_MODIS_REG':
                        if it.get('has_modis') or it.get('item_type') == 'TTN':
                            continue
                    elif rack_clean == 'NON_MODIS':
                        if it.get('has_modis'):
                            continue
                    else:
                        item_racks = [str(rc).upper() for rc in (it.get('modis_racks') or [])]
                        if rack_clean not in item_racks:
                            continue
                if cls_clean and cls_clean not in ('ALL', ''):
                    if str(it.get('pareto_class') or '').upper().strip() != cls_clean:
                        continue
                filtered.append(it)

            if not filtered:
                return {"success": False, "error": "Tidak ada data barang yang sesuai kriteria filter ekspor."}

            df = pd.DataFrame(filtered)
            cat_label = ""
            category_slug = ""
            if cat_clean and cat_clean != 'ALL':
                cat_meta = get_category_metadata(cat_clean)
                cat_label = cat_meta['label']
                category_slug = f"_{cat_clean}"

            modis_rack_label = ""
            rack_slug = ""
            if rack_clean and rack_clean not in ('ALL', 'NONE', 'NULL'):
                if rack_clean == 'TTN_74':
                    modis_rack_label = "Produk TTN / Grosir 74"
                    rack_slug = "_TTN_74"
                elif rack_clean == 'NON_MODIS_REG':
                    modis_rack_label = "Non-MODIS / Floor Display"
                    rack_slug = "_NON_MODIS_FLOOR"
                elif rack_clean == 'NON_MODIS':
                    modis_rack_label = "Belum Ada di MODIS"
                    rack_slug = "_NON_MODIS"
                else:
                    modis_rack_label = rack_clean
                    rack_slug = f"_{rack_clean}"

            label_slug = selected['period_label'].replace(' ', '_')
            default_filename = f"Laporan_Pareto_{label_slug}{category_slug}{rack_slug}.xlsx"
            out_path, err_resp = self._resolve_save_file_path(save_path, default_filename)
            if err_resp:
                return err_resp

            _resolve_api("export_pareto_to_excel", export_pareto_to_excel)(
                df,
                out_path,
                period_label=selected['period_label'],
                store_name=selected.get('store_name', 'TITAN EKSEKUTIF MART'),
                category_label=cat_label,
                modis_rack_label=modis_rack_label,
            )
            return {"success": True, "path": out_path, "total_items": len(df)}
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

    # =========================================================================
    # TOP 50 & FLOP 50 DUAL METRIC
    # =========================================================================

    def get_top_flop_pareto_data(self, period_id, metric='sales'):
        """
        Mengembalikan data Top 50 dan Flop 50 (total 100 barang) untuk periode laporan tertentu.
        """
        try:
            if period_id is None or not str(period_id).isdigit():
                return {"success": False, "error": f"ID periode tidak valid atau belum dipilih: {period_id}"}

            pid = int(period_id)
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            selected_period = next((p for p in all_periods if p['id'] == pid), None)
            if not selected_period:
                return {"success": False, "error": f"Periode ID {pid} tidak ditemukan."}

            norm_metric = str(metric or 'sales').lower().strip()
            if norm_metric in ('sales', 'omzet', 'value', 'rupiah', 'sales_amount'):
                canonical_metric = 'sales'
            elif norm_metric in ('qty', 'quantity', 'kuantitas', 'terjual', 'qty_sold'):
                canonical_metric = 'qty'
            else:
                canonical_metric = 'sales'

            df = _resolve_api("get_period_items", get_period_items)(pid)
            if df.empty:
                return {
                    "success": True,
                    "period": selected_period,
                    "metric": canonical_metric,
                    "total_count": 0,
                    "top_count": 0,
                    "flop_count": 0,
                    "items": [],
                }

            top_flop_df = _resolve_api("calculate_top_flop_pareto", calculate_top_flop_pareto)(df, metric=canonical_metric)
            custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
            modis_map = _resolve_api("get_modis_placements_map", get_modis_placements_map)()
            lpp_map, _ = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
            ycg_modis_plus = _resolve_api("get_ycg_modis_plus", get_ycg_modis_plus)()

            items_records = []
            top_count = 0
            flop_count = 0
            for idx, r in top_flop_df.iterrows():
                perf_group = str(r.get('performance_group', 'TOP_50')).strip()
                if perf_group == 'TOP_50':
                    top_count += 1
                else:
                    flop_count += 1

                p_rank = int(r.get('perf_rank', top_count if perf_group == 'TOP_50' else flop_count))
                badge = str(r.get('perf_badge') or (f"Top #{p_rank}" if perf_group == 'TOP_50' else f"Flop #{p_rank}"))
                enr = self._enrich_pareto_row(r.to_dict(), custom_map, modis_map, lpp_map, ycg_modis_plus)

                items_records.append({
                    "rank": idx + 1,
                    "perf_rank": p_rank,
                    "performance_group": perf_group,
                    "perf_badge": badge,
                    "sales_amount": float(r.get('sales_amount', 0.0) or 0.0),
                    "qty_sold": float(r.get('qty_sold', 0.0) or 0.0),
                    "unit_price": float(r.get('unit_price', 0.0) or 0.0),
                    "pareto_class": str(r.get('pareto_class', 'C') or 'C').strip(),
                    "cum_pct": round(float(r.get('cum_pct', 0.0) or 0.0), 2),
                    **enr,
                })

            return {
                "success": True,
                "period": selected_period,
                "metric": canonical_metric,
                "total_count": len(items_records),
                "top_count": top_count,
                "flop_count": flop_count,
                "items": items_records,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    # =========================================================================
    # REKAP MULTI-PERIODE & TOP/FLOP 50
    # =========================================================================

    def get_multi_period_recap(self, start_period_id=None, end_period_id=None, metric='sales'):
        """
        Mengagregasikan laporan multi-bulan, menghitung Pareto konsolidasi,
        menganalisis stabilitas pergeseran kelas produk, dan menyertakan Top 50 & Flop 50.
        Jika start_period_id / end_period_id tidak diberikan, otomatis mencakup seluruh periode.
        """
        try:
            m_raw = str(metric or 'sales').strip().lower()
            canonical_metric = 'qty' if m_raw in ('qty', 'quantity', 'kuantitas', 'terjual', 'qty_sold') else 'sales'

            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            if not all_periods:
                if start_period_id is not None or end_period_id is not None:
                    return {"success": False, "error": "Periode yang dipilih tidak valid atau tidak ditemukan."}
                empty_res = _resolve_api("calculate_multi_period_recap", calculate_multi_period_recap)([])
                return {
                    "success": True,
                    "metric": canonical_metric,
                    "summary": empty_res['summary'],
                    "periods": [],
                    "items": [],
                    "top_50": [],
                    "flop_50": [],
                }

            p_ids_all = {p['id'] for p in all_periods}
            s_id = int(start_period_id) if start_period_id is not None else int(all_periods[0]['id'])
            e_id = int(end_period_id) if end_period_id is not None else int(all_periods[-1]['id'])

            if s_id not in p_ids_all or e_id not in p_ids_all:
                return {"success": False, "error": "Periode yang dipilih tidak valid atau tidak ditemukan."}

            is_multi_scope = (start_period_id is None and end_period_id is None) or (s_id != e_id)
            get_range_fn = _resolve_api("get_periods_in_range", get_periods_in_range)
            selected_periods = get_range_fn(s_id, e_id, full_only=is_multi_scope)
            if not selected_periods:
                selected_periods = get_range_fn(s_id, e_id, full_only=False)
            if not selected_periods:
                return {"success": False, "error": "Tidak ada periode dalam rentang yang dipilih."}

            p_ids = [p['id'] for p in selected_periods]
            recap_result = _resolve_api("calculate_multi_period_recap", calculate_multi_period_recap)(p_ids)

            raw_summary = recap_result.get('summary', {})
            periods = recap_result.get('periods', [])
            df_items = recap_result.get('items_df', pd.DataFrame())

            tot_omset = float(raw_summary.get('total_omset') or 0.0)
            avg_omset = float(raw_summary.get('avg_monthly_omset') or 0.0)
            c_stable_a = int(raw_summary.get('count_stable_a') or 0)
            c_upgraded = int(raw_summary.get('count_upgraded') or 0)
            c_downgraded = int(raw_summary.get('count_downgraded') or 0)

            summary = {
                "total_omset": tot_omset,
                "avg_monthly_omset": avg_omset,
                "count_stable_a": c_stable_a,
                "count_upgraded": c_upgraded,
                "count_downgraded": c_downgraded,
                "total_sales": float(raw_summary.get('total_sales') if raw_summary.get('total_sales') is not None else tot_omset),
                "avg_monthly_sales": float(raw_summary.get('avg_monthly_sales') if raw_summary.get('avg_monthly_sales') is not None else avg_omset),
                "stable_a_sku": int(raw_summary.get('stable_a_sku') if raw_summary.get('stable_a_sku') is not None else c_stable_a),
                "upgraded_sku": int(raw_summary.get('upgraded_sku') if raw_summary.get('upgraded_sku') is not None else c_upgraded),
                "downgraded_sku": int(raw_summary.get('downgraded_sku') if raw_summary.get('downgraded_sku') is not None else c_downgraded),
                "total_qty": float(raw_summary.get('total_qty') or 0.0),
                "avg_monthly_qty": float(raw_summary.get('avg_monthly_qty') or 0.0),
                "num_periods": int(raw_summary.get('num_periods') or len(periods)),
                "total_sku": int(raw_summary.get('total_sku') or 0),
                "class_a_sales": float(raw_summary.get('class_a_sales') or 0.0),
                "class_a_pct": float(raw_summary.get('class_a_pct') or 0.0),
                "class_a_sku": int(raw_summary.get('class_a_sku') or 0),
                "class_a_sku_pct": float(raw_summary.get('class_a_sku_pct') or 0.0),
                "class_b_sales": float(raw_summary.get('class_b_sales') or 0.0),
                "class_b_pct": float(raw_summary.get('class_b_pct') or 0.0),
                "class_b_sku": int(raw_summary.get('class_b_sku') or 0),
                "class_b_sku_pct": float(raw_summary.get('class_b_sku_pct') or 0.0),
                "class_c_sales": float(raw_summary.get('class_c_sales') or 0.0),
                "class_c_pct": float(raw_summary.get('class_c_pct') or 0.0),
                "class_c_sku": int(raw_summary.get('class_c_sku') or 0),
                "class_c_sku_pct": float(raw_summary.get('class_c_sku_pct') or 0.0),
            }

            items_list = []
            if not df_items.empty:
                lpp_dash_map, _ = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
                for _, r in df_items.iterrows():
                    t_sales = float(r.get('total_sales', 0.0))
                    t_qty = float(r.get('total_qty', 0.0))
                    c_pct = round(float(r.get('cum_pct', 0.0)), 2)
                    cat_code = str(r.get('category_code') or 'GENERAL').strip()
                    cat_label = str(r.get('category_label') or get_category_label(cat_code)).strip()
                    cat_icon = str(r.get('category_icon') or get_category_icon(cat_code)).strip()
                    plu_str = str(r.get('plu', '')).strip()
                    plu_norm_str = str(r.get('plu_norm', '')).strip() or normalize_plu(plu_str)
                    name_str = str(r.get('name', '')).strip()
                    lpp_hit = lpp_dash_map.get(plu_norm_str) if plu_norm_str else None
                    div_name = str(lpp_hit.get('divisi_name') or '').strip() if lpp_hit else ''
                    items_list.append({
                        "rank_no": int(r.get('rank_no', 0)),
                        "plu": plu_str,
                        "plu_norm": plu_norm_str,
                        "name": name_str,
                        "plu_prefix": str(r.get('plu_prefix', '')),
                        "prefix_label": str(r.get('prefix_label', '')),
                        "category_code": cat_code,
                        "category_label": cat_label,
                        "category_icon": cat_icon,
                        "department": cat_label,
                        "is_ttn": bool(is_ttn_item(plu_str, name_str)),
                        "divisi_name": div_name,
                        "kode_modis": str(r.get('kode_modis') or ''),
                        "modis_racks": r.get('modis_racks') if isinstance(r.get('modis_racks'), list) else [],
                        "modis_location": str(r.get('modis_location') or ''),
                        "modis_locations": r.get('modis_locations') if isinstance(r.get('modis_locations'), list) else [],
                        "modis_primary_pill": str(r.get('modis_primary_pill') or ''),
                        "modis_extra_count": int(r.get('modis_extra_count') or 0),
                        "has_modis": bool(r.get('has_modis', False)),
                        "pareto_class": str(r.get('pareto_class', 'C')).strip(),
                        "total_sales": t_sales,
                        "sales_amount": t_sales,
                        "avg_monthly_sales": float(r.get('avg_monthly_sales', 0.0)),
                        "total_qty": t_qty,
                        "qty_sold": t_qty,
                        "avg_monthly_qty": float(r.get('avg_monthly_qty', 0.0)),
                        "cum_pct": c_pct,
                        "latest_unit_price": float(r.get('latest_unit_price', 0.0)),
                        "unit_price": float(r.get('latest_unit_price', 0.0)),
                        "active_months": int(r.get('active_months', 0)),
                        "history_classes": r.get('history_classes', []),
                        "history_display": r.get('history_display', ''),
                        "status_code": r.get('status_code', 'STABLE'),
                        "status_label": r.get('status_label', 'Stabil'),
                    })

            if canonical_metric == 'qty':
                metric_items = sorted(items_list, key=lambda x: (x['total_qty'], x['total_sales']), reverse=True)
            else:
                metric_items = items_list

            top_50 = metric_items[:50]
            flop_50 = list(reversed(metric_items[-50:])) if metric_items else []

            return {
                "success": True,
                "metric": canonical_metric,
                "summary": summary,
                "periods": periods,
                "items": items_list,
                "top_50": top_50,
                "flop_50": flop_50,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def export_recap_excel(self, start_period_id=None, end_period_id=None, save_path=None):
        """
        Mengekspor laporan konsolidasi multi-bulan ke file Excel (.xlsx) dengan 2 sheet.
        """
        try:
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            if not all_periods:
                return {"success": False, "error": "Tidak ada periode dalam rentang."}
            s_id = int(start_period_id) if start_period_id is not None else int(all_periods[0]['id'])
            e_id = int(end_period_id) if end_period_id is not None else int(all_periods[-1]['id'])
            selected_periods = _resolve_api("get_periods_in_range", get_periods_in_range)(s_id, e_id)
            if not selected_periods:
                return {"success": False, "error": "Tidak ada periode dalam rentang."}

            p_ids = [p['id'] for p in selected_periods]
            default_filename = f"Rekap_Pareto_{len(selected_periods)}_Bulan.xlsx"
            out_path, err_resp = self._resolve_save_file_path(save_path, default_filename)
            if err_resp:
                return err_resp

            recap_data = _resolve_api("calculate_multi_period_recap", calculate_multi_period_recap)(p_ids)
            _resolve_api("export_multi_period_recap_excel", export_multi_period_recap_excel)(recap_data, out_path)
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
