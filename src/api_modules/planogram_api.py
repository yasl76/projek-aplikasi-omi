"""Master Planogram MODIS upload, summary, rack productivity audit, and Excel export mixin for JsApi."""

import os

from src.api_modules.dialogs import (
    _file_lock_error_dict,
    _is_file_lock_exception,
    _resolve_api,
)
from src.database import (
    get_all_periods,
    get_connection,
    get_effective_live_stock_map,
    get_modis_summary as db_get_modis_summary,
    init_db,
    replace_modis_data,
)
from src.parser import parse_modis_excel
from src.planogram_engine import (
    calculate_planogram_audit,
    export_planogram_audit_excel as _export_planogram_audit_xlsx,
)


class PlanogramApiMixin:
    """Gate 3 Master MODIS upload/summary and Sub-Tab 3 Rack & Planogram Audit endpoints."""

    def upload_modis_dialog(self, file_path=None):
        """
        Gate 3 — Pintu Master MODIS:
        Hanya menerima file .xlsx Master MODIS yang lolos verifikasi sheet 'MODIS'
        dan penanda 'Detail Modis :'. Menolak file LPP dan Laporan Pareto.
        """
        is_lock_fn = _resolve_api("_is_file_lock_exception", _is_file_lock_exception)
        lock_dict_fn = _resolve_api("_file_lock_error_dict", _file_lock_error_dict)
        try:
            target_file, err_resp = self._resolve_open_file_path(
                file_path,
                file_types=('Excel Files (*.xlsx;*.xlsm)', 'All Files (*.*)'),
            )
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

            parsed = _resolve_api("parse_modis_excel", parse_modis_excel)(target_file)
            if parsed.get('is_locked'):
                return lock_dict_fn(target_file)
            if not parsed.get('success'):
                return {
                    "success": False,
                    "is_locked": False,
                    "error": parsed.get('error', 'Format file Master MODIS tidak valid.'),
                }

            stats = _resolve_api("replace_modis_data", replace_modis_data)(parsed['racks'], parsed['placements'])
            return {
                "success": True,
                "filename": os.path.basename(target_file),
                "total_racks": stats['racks_count'],
                "racks_count": stats['racks_count'],
                "total_placements": stats['placements_count'],
                "placements_count": stats['placements_count'],
                "distinct_plu": stats['unique_plu_count'],
                "unique_sku_count": stats['unique_plu_count'],
            }
        except (PermissionError, OSError) as e:
            if is_lock_fn(e):
                return lock_dict_fn(file_path or "Master MODIS.xlsx")
            return {"success": False, "error": str(e)}
        except Exception as e:
            if is_lock_fn(e):
                return lock_dict_fn(file_path or "Master MODIS.xlsx")
            return {"success": False, "error": str(e)}

    def get_modis_summary(self):
        """Mengembalikan status ringkasan Master MODIS dan daftar 29 rak resmi."""
        try:
            summary = _resolve_api("db_get_modis_summary", db_get_modis_summary)()
            return {
                "success": True,
                "has_modis": summary.get('has_data', False),
                "has_data": summary.get('has_data', False),
                "total_racks": summary.get('total_racks', 0),
                "populated_racks": summary.get('populated_racks', 0),
                "total_placements": summary.get('total_placements', 0),
                "distinct_plu": summary.get('unique_sku_count', 0),
                "unique_sku_count": summary.get('unique_sku_count', 0),
                "last_updated": summary.get('last_updated'),
                "racks": summary.get('racks', []),
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "has_modis": False,
                "total_racks": 0,
                "total_placements": 0,
                "distinct_plu": 0,
                "racks": [],
            }

    def get_planogram_audit(self, period_scope='LAST_3', exclude_special_racks=False):
        """
        Mengevaluasi produktivitas & kesehatan 29 rak MODIS berbasis:
        Master MODIS x Riwayat Pareto Bulan Penuh (MONTHLY_FULL) x Snapshot LPP Terbaru (opsional).
        Tidak membutuhkan file upload jenis baru.
        """
        try:
            _resolve_api("init_db", init_db)()
            all_periods = _resolve_api("get_all_periods", get_all_periods)()
            full_periods = [
                p for p in all_periods
                if str(p.get('period_type') or 'MONTHLY_FULL').strip().upper() == 'MONTHLY_FULL'
            ]
            partial_only_warning = False
            if full_periods:
                source_periods = full_periods
            else:
                source_periods = all_periods
                partial_only_warning = bool(all_periods)

            scope = str(period_scope or 'LAST_3').strip().upper()
            if scope == 'ALL':
                selected_periods = source_periods
            elif scope in ('LATEST', 'SINGLE', 'LAST_1'):
                selected_periods = source_periods[-1:] if source_periods else []
            else:
                scope = 'LAST_3'
                selected_periods = source_periods[-3:] if source_periods else []

            conn = _resolve_api("get_connection", get_connection)()
            try:
                racks = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT kode_modis, nama_modis, kode_rak, updated_at FROM modis_racks ORDER BY kode_modis ASC"
                    ).fetchall()
                ]
                placements = [
                    dict(r)
                    for r in conn.execute(
                        """
                        SELECT mp.kode_modis, mr.nama_modis, mp.plu_raw, mp.plu_norm,
                               mp.name, mp.shelfing, mp.urut, mp.db_qty, mp.ab_qty
                        FROM modis_placements mp
                        LEFT JOIN modis_racks mr ON mr.kode_modis = mp.kode_modis
                        """
                    ).fetchall()
                ]
                period_items_rows = []
                if selected_periods:
                    pids = [int(p['id']) for p in selected_periods]
                    placeholders = ",".join("?" for _ in pids)
                    period_items_rows = [
                        dict(r)
                        for r in conn.execute(
                            f"SELECT period_id, plu, name, qty_sold, sales_amount, pareto_class FROM items WHERE period_id IN ({placeholders})",
                            pids,
                        ).fetchall()
                    ]
            finally:
                conn.close()

            lpp_map, live_stock_meta = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
            modis_updated_at = next((r.get('updated_at') for r in racks if r.get('updated_at')), None)

            res = _resolve_api("calculate_planogram_audit", calculate_planogram_audit)(
                modis_racks=racks,
                modis_placements=placements,
                period_items_rows=period_items_rows,
                periods_meta=selected_periods,
                lpp_items_map=lpp_map,
                exclude_special_racks=bool(exclude_special_racks),
            )
            res["period_scope"] = scope
            res["exclude_special_racks"] = bool(exclude_special_racks)
            res["latest_lpp_date"] = live_stock_meta.get('report_date')
            res["modis_updated_at"] = modis_updated_at
            res["partial_only_warning"] = partial_only_warning
            return res
        except Exception as e:
            return {"success": False, "error": f"Gagal menjalankan Audit Rak & Planogram: {e}", "items": [], "rack_scorecards": []}

    def export_planogram_audit_excel(
        self,
        period_scope='LAST_3',
        modis_rack='ALL',
        audit_tab='ALL',
        search_query='',
        exclude_special_racks=False,
        save_path=None,
    ):
        """Mengekspor Lembar Kerja Audit Rak & Planogram MODIS (2 Sheet Excel) sesuai filter aktif."""
        audit = self.get_planogram_audit(
            period_scope=period_scope,
            exclude_special_racks=exclude_special_racks,
        )
        if not audit.get('success'):
            return {"success": False, "error": audit.get('error', 'Gagal memuat data Audit Rak.')}

        rack_f = str(modis_rack or 'ALL').strip().upper()
        tab_f = str(audit_tab or 'ALL').strip().upper()
        q_raw = str(search_query or '').strip().lower()
        q_tokens = [t for t in q_raw.split() if t]

        items = []
        for it in audit.get('items', []):
            if tab_f not in ('', 'ALL') and str(it.get('audit_status') or '').upper() != tab_f:
                continue
            if rack_f not in ('', 'ALL'):
                all_r = [str(r).upper() for r in (it.get('all_racks') or [it.get('kode_modis', '')])]
                if rack_f not in all_r:
                    continue
            if q_tokens:
                hay = " ".join([
                    str(it.get('plu') or ''),
                    str(it.get('plu_norm') or ''),
                    str(it.get('name') or ''),
                    str(it.get('location_label') or ''),
                    str(it.get('nama_modis') or ''),
                    str(it.get('sub_label') or ''),
                ]).lower()
                if not all(tok in hay for tok in q_tokens):
                    continue
            items.append(it)

        if not items and not audit.get('rack_scorecards'):
            return {"success": False, "error": "Tidak ada data Audit Rak untuk diekspor."}

        rack_slug = f"_{rack_f}" if rack_f not in ('', 'ALL') else ""
        default_filename = f"Audit_Rak_Planogram_MODIS{rack_slug}.xlsx"
        target_file, err_resp = self._resolve_save_file_path(save_path, default_filename)
        if err_resp:
            return err_resp

        filtered_payload = dict(audit)
        filtered_payload['items'] = items

        try:
            return _resolve_api("_export_planogram_audit_xlsx", _export_planogram_audit_xlsx)(
                filtered_payload,
                target_file,
                filters_meta={
                    "period_scope": period_scope,
                    "modis_rack": modis_rack,
                    "audit_tab": audit_tab,
                    "search_query": search_query,
                    "exclude_special_racks": bool(exclude_special_racks),
                },
            )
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
