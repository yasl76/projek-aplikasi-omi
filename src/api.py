"""
Zero-Break Facade untuk JsApi Pareto Studio v3.5.2.
Menggabungkan 6 mixin domain dari `src.api_modules` serta mengekspor ulang seluruh
simbol modul-level lama agar import & `unittest.mock.patch('src.api.*')` tetap 100% kompatibel.
"""

import os
import sys
import json
import sqlite3
import datetime
import subprocess
import threading
import pandas as pd
import webview

from src.database import (
    init_db, get_db_path, get_all_periods, get_period_items, delete_period,
    get_item_yearly_trend, get_periods_in_range,
    save_period_data,
    save_pb_session, get_active_pb_session, get_pb_session_items,
    deactivate_pb_session, delete_pb_session, search_trend_products,
    get_connection, get_available_years, get_latest_items_lookup,
    get_pareto_multi_period_lookup,
    calculate_calendar_week_no, find_matching_period_for_date,
    get_custom_product_categories, get_custom_product_categories_map,
    save_custom_product_category, save_custom_product_categories_batch,
    save_ttn_jenis_barang, get_product_category,
    get_ttn_stock_tracking_data, save_ttn_stock_records_batch,
    classify_stock_status, _normalize_iso_date, _safe_float,
    clean_plu_raw, normalize_plu, _normalize_plu_nonempty,
    replace_modis_data, get_modis_summary as db_get_modis_summary,
    get_modis_placements_map, get_ycg_modis_plus,
    save_lpp_snapshot, get_lpp_snapshots as db_get_lpp_snapshots,
    get_latest_lpp_snapshot, get_lpp_snapshot_items, get_lpp_snapshot_items_map,
    get_effective_live_stock_map,
    get_pb_checked_items as db_get_pb_checked_items,
    set_pb_checked_item as db_set_pb_checked_item,
    reset_pb_checked_items as db_reset_pb_checked_items,
    get_pb_settings as db_get_pb_settings,
    save_pb_settings as db_save_pb_settings,
    get_pb_sku_rules_map as db_get_pb_sku_rules_map,
    save_pb_sku_rule as db_save_pb_sku_rule,
    get_ttn_bkl_override_map as db_get_ttn_bkl_override_map,
    set_ttn_bkl_override as db_set_ttn_bkl_override,
    get_ttn_service_override_map,
    set_ttn_service_override,
)
from src.parser import (
    parse_excel_file, parse_modis_excel, parse_lpp_by_divisi, detect_report_type,
)
from src.pareto_engine import (
    calculate_pareto, export_pareto_to_excel, calculate_top_flop_pareto,
)
from src.recap_engine import (
    calculate_multi_period_recap, export_multi_period_recap_excel,
)
from src.recommendation_engine import generate_trend_recommendation
from src.pb_engine import (
    calculate_pb_recommendations, export_pb_excel, apply_pb_order_overrides,
)
from src.planogram_engine import (
    calculate_planogram_audit,
    export_planogram_audit_excel as _export_planogram_audit_xlsx,
)
from src.category_engine import (
    get_standard_categories, check_unclassified_items, classify_product,
    get_category_label, get_category_icon, get_category_metadata,
    is_ttn_item, is_ycg_excluded, is_non_ritel_item, is_bkl_item,
    get_bkl_brand, is_ttn_bkl_item, get_ttn_bkl_supplier,
    is_ttn_service_item, classify_ttn_shelf_profile, guess_ttn_pack_size,
    classify_item_type, map_department,
    TTN_JENIS_BARANG_OPTIONS, guess_ttn_jenis_barang,
)
from src.updater import (
    apply_patch_zip, check_github_update, download_and_apply_github_update,
    get_update_status, rollback_last_patch,
)
from src.api_modules import (
    DialogsUpdaterMixin,
    ParetoApiMixin,
    PbApiMixin,
    PlanogramApiMixin,
    TrendApiMixin,
    TtnApiMixin,
    _file_lock_error_dict,
    _is_file_lock_exception,
)


class JsApi(
    DialogsUpdaterMixin,
    ParetoApiMixin,
    PbApiMixin,
    TtnApiMixin,
    PlanogramApiMixin,
    TrendApiMixin,
):
    """
    Jembatan API aman antara Antarmuka Desktop Webview (JS) dan Mesin Python (Pareto Studio v3).
    """

    def __init__(self, window=None):
        self._window = window
        init_db()

    def set_window(self, window):
        self._window = window
