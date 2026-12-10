import json
import math
import re
import pandas as pd

from src.category_engine import (
    clean_plu_raw,
    detect_pack_size,
    get_bkl_brand,
    is_non_ritel_item,
    is_ttn_item,
    is_ycg_excluded,
    normalize_plu,
)
from src.pb.stock_health import (
    CATEGORY_CONFIG,
    _extract_mtd_days,
    _norm_plu_query_token,
    calculate_stock_health,
    classify_retail_category,
    classify_velocity_tier,
)


def calculate_pb_recommendations(
    df,
    threshold=10.0,
    category_tab='ALL',
    class_filter='ALL',
    urgency_filter='ALL',
    search_query='',
    min_str=75.0,
    max_budget=0.0,
    stock_filter='ALL',
    channel_tab='ALL',
    include_all_lpp=False,
    report_date=None,
    sort_by='PARETO_PRIORITY',
    source_filter='ALL',
    include_bkl=False,
):
    """
    Menghitung rekomendasi Purchase Booking (PB) hari Jumat berbasis Multi-Kategori Smart Engine:

    5 Pilar Keunggulan:
    1. Pemisahan Jalur Pengadaan (Supplier Channels):
       - DC Indogrosir: Barang reguler/grosir (non-PLU 74) dipesan ke DC Indogrosir.
       - Belanja Manual PLU 74: Produk fresh, in-house, roti, telur di-restock mandiri oleh staff/owner.
    2. Buffer Akhir Pekan (Friday-to-Monday Weekend Lead Time):
       - Mengantisipasi lonjakan sales Sabtu-Minggu hingga kiriman tiba Senin.
       - Barang Fast-Moving (Kelas A/B) dengan stok < 50% PKM diprioritaskan kritis.
    3. Safety Stock & Min-Max System:
       - 5 Zona Kesehatan Stok (OOS, Kritis < Safety, Reorder < Min, Optimal, Overload Modal Tertahan).
    4. Rasio Stok vs PKM (Stock/PKM Ratio) & Facing Pajangan Rak.
    5. Anti-Dead-Stock & Stop-Order Overload:
       - Seluruh barang terjual 0 disaring keluar. Barang Overload otomatis Stop Order (Order = 0).
    """
    empty_cols = [
        'no', 'plu', 'name', 'pareto_class', 'qty_stock', 'pkm',
        'safety_stock', 'min_stock', 'max_stock', 'stock_zone', 'stock_zone_label', 'stock_zone_desc',
        'velocity_tier', 'velocity_label', 'ss_days', 'target_days', 'pack_size', 'pack_unit',
        'is_bkl', 'bkl_brand',
        'qty_sold', 'lpp_qty_sold', 'effective_qty_sold', 'effective_dsv',
        'pareto_avg_qty', 'pareto_avg_sales', 'pareto_active_months', 'source_origin',
        'est_lost_sales_daily', 'unit_price', 'sales_amount', 'stock_pkm_ratio', 'str_pct', 'doh_days',
        'retail_dept', 'category_type', 'category_label', 'rekomendasi_order',
        'status_urgensi', 'urgency_level', 'urgency_code', 'urgency_rank',
        'urgency_desc', 'estimasi_biaya', 'status_sederhana'
    ]
    empty_metrics = {
        'total_kritis': 0,
        'total_oos': 0,
        'total_menipis': 0,
        'total_aman': 0,
        'total_restock': 0,
        'total_pareto_only': 0,
        'total_lost_sales_daily': 0.0,
        'total_class_a_kritis': 0,
        'total_fast_moving_kritis': 0,
        'total_stok_menipis': 0,
        'total_safety_kritis': 0,
        'total_reorder': 0,
        'total_overload': 0,
        'total_overload_capital': 0.0,
        'total_reguler_dc': 0,
        'total_plu_74': 0,
        'total_estimasi_budget': 0.0,
        'total_order_units': 0,
        'channel_tab': channel_tab or 'ALL',
        'active_channel_sku': 0,
        'excluded_ycg_count': 0,
        'excluded_bkl_count': 0,
        'total_bkl_count': 0,
        'include_bkl': bool(include_bkl),
        'mtd_days': _extract_mtd_days(report_date),
        'is_early_month': 1 <= _extract_mtd_days(report_date) <= 10,
    }

    if df is None or df.empty:
        return pd.DataFrame(columns=empty_cols), empty_metrics

    df_calc = df.copy()

    # Pastikan tipe data numerik aman
    for col in ['qty_stock', 'pkm', 'qty_sold', 'unit_price', 'sales_amount', 'pareto_avg_qty', 'pareto_avg_sales']:
        if col not in df_calc.columns:
            df_calc[col] = 0.0
        else:
            df_calc[col] = pd.to_numeric(df_calc[col], errors='coerce').fillna(0.0)

    if 'pareto_active_months' not in df_calc.columns:
        df_calc['pareto_active_months'] = 0
    else:
        df_calc['pareto_active_months'] = pd.to_numeric(df_calc['pareto_active_months'], errors='coerce').fillna(0).astype(int)

    if 'source_origin' not in df_calc.columns:
        df_calc['source_origin'] = df_calc['pareto_avg_qty'].apply(
            lambda q: 'PARETO_LPP' if float(q) > 0 else 'DIRECT'
        )
    else:
        df_calc['source_origin'] = df_calc['source_origin'].fillna('DIRECT').astype(str).str.strip().str.upper()

    df_calc['lpp_qty_sold'] = df_calc['qty_sold'].astype(float)

    if 'pareto_class' not in df_calc.columns:
        df_calc['pareto_class'] = 'C'
    else:
        df_calc['pareto_class'] = df_calc['pareto_class'].astype(str).str.upper().fillna('C')

    if 'plu' not in df_calc.columns:
        df_calc['plu'] = ''
    else:
        df_calc['plu'] = df_calc['plu'].astype(str).str.strip()

    if 'name' not in df_calc.columns:
        df_calc['name'] = ''
    else:
        df_calc['name'] = df_calc['name'].fillna('').astype(str)

    # Filter mutlak item YCG & NON_RITEL sebelum klasifikasi / perhitungan metrik PB
    ycg_mask = df_calc.apply(
        lambda r: (
            str(r.get('item_type') or '').strip().upper() == 'YCG'
            or is_ycg_excluded(r.get('plu'), r.get('name'), modis_racks=r.get('modis_racks'))
        ),
        axis=1
    )
    excluded_ycg_count = int(ycg_mask.sum())
    if excluded_ycg_count > 0:
        df_calc = df_calc[~ycg_mask].copy().reset_index(drop=True)

    if not df_calc.empty:
        non_ritel_mask = df_calc.apply(
            lambda r: (
                str(r.get('item_type') or '').strip().upper() == 'NON_RITEL'
                or is_non_ritel_item(r.get('name'), divisi_code=r.get('divisi_code', ''))
            ),
            axis=1
        )
        if int(non_ritel_mask.sum()) > 0:
            df_calc = df_calc[~non_ritel_mask].copy().reset_index(drop=True)

    if df_calc.empty:
        empty_metrics['excluded_ycg_count'] = excluded_ycg_count
        return pd.DataFrame(columns=empty_cols), empty_metrics

    threshold_val = float(threshold)

    # 1. Klasifikasi Departemen Ritel & Segmentasi Jalur Pengadaan
    def _determine_category(r):
        code = str(r.get('category_code') or '').strip().upper()
        if code and code in CATEGORY_CONFIG:
            return code
        return classify_retail_category(r['name'], r['plu'])

    df_calc['category_key'] = df_calc.apply(_determine_category, axis=1)
    df_calc['retail_dept'] = df_calc['category_key'].map(
        lambda k: CATEGORY_CONFIG.get(k, {}).get('name', 'Lain-lain')
    )
    if 'category_code' not in df_calc.columns:
        df_calc['category_code'] = df_calc['category_key']
    else:
        df_calc['category_code'] = df_calc['category_code'].replace('', None).fillna(df_calc['category_key'])

    df_calc['category_type'] = df_calc.apply(
        lambda r: 'PLU_74' if (
            str(r.get('item_type') or '').strip().upper() == 'TTN'
            or is_ttn_item(r.get('plu'), r.get('name'), r.get('category_code'), divisi_code=r.get('divisi_code'))
        ) else 'REGULER_DC',
        axis=1
    )
    df_calc['category_label'] = df_calc['category_type'].map({
        'PLU_74': '🛒 Belanja Manual PLU 74',
        'REGULER_DC': '🏢 Reguler Indogrosir'
    })

    # Deteksi Barang BKL (Supplier Langsung: Mr. Bread, Arnon, Wall's, Yakult) pada jalur DC
    def _eval_bkl(r):
        if r.get('category_type') == 'PLU_74':
            return False, ''
        brand = str(r.get('bkl_brand') or '').strip()
        if not brand:
            brand = get_bkl_brand(r.get('plu'), r.get('name'), modis_racks=r.get('modis_racks'))
        return bool(brand), brand

    bkl_eval = df_calc.apply(_eval_bkl, axis=1)
    df_calc['is_bkl'] = [x[0] for x in bkl_eval]
    df_calc['bkl_brand'] = [x[1] for x in bkl_eval]
    total_bkl_count = int(df_calc['is_bkl'].sum())
    excluded_bkl_count = 0
    if not include_bkl and total_bkl_count > 0:
        excluded_bkl_count = total_bkl_count
        df_calc = df_calc[~df_calc['is_bkl']].copy().reset_index(drop=True)
        if df_calc.empty:
            empty_metrics['excluded_ycg_count'] = excluded_ycg_count
            empty_metrics['excluded_bkl_count'] = excluded_bkl_count
            empty_metrics['total_bkl_count'] = total_bkl_count
            return pd.DataFrame(columns=empty_cols), empty_metrics

    # 2. Perhitungan Kecepatan Adaptif Hybrid Pareto x LPP MTD (v3.5.1 Dual-Axis Terkalibrasi)
    mtd_days = _extract_mtd_days(report_date)
    is_early_month = (report_date is not None and 1 <= mtd_days <= 10)
    is_stock_only_session = (float(df_calc['lpp_qty_sold'].sum()) == 0.0)

    eff_dsv_list = []
    eff_qty_list = []
    doh_list = []
    lost_sales_list = []
    priority_sales_list = []
    vel_tier_list = []
    vel_label_list = []
    ss_days_list = []
    target_days_list = []
    pack_size_list = []
    pack_unit_list = []

    for r in df_calc.itertuples(index=False):
        lpp_sold = float(getattr(r, 'lpp_qty_sold', 0.0) or 0.0)
        p_avg_qty = float(getattr(r, 'pareto_avg_qty', 0.0) or 0.0)
        p_avg_sales = float(getattr(r, 'pareto_avg_sales', 0.0) or 0.0)
        sales_amt = float(getattr(r, 'sales_amount', 0.0) or 0.0)
        stk = float(getattr(r, 'qty_stock', 0.0) or 0.0)
        price = float(getattr(r, 'unit_price', 0.0) or 0.0)
        cls = str(getattr(r, 'pareto_class', 'C') or 'C').upper()
        origin = str(getattr(r, 'source_origin', 'DIRECT') or 'DIRECT').upper()
        cat_k = str(getattr(r, 'category_key', 'GENERAL') or 'GENERAL')
        cat_t = str(getattr(r, 'category_type', 'REGULER_DC') or 'REGULER_DC')
        nm = str(getattr(r, 'name', '') or '')
        lt = 1.0 if cat_t.startswith('PLU_74') else 3.0

        pareto_dsv = (p_avg_qty / 30.0) if p_avg_qty > 0 else 0.0
        mtd_denom = max(float(mtd_days), 5.0)
        lpp_mtd_dsv = (lpp_sold / mtd_denom) if lpp_sold > 0 else 0.0

        if origin == 'PARETO_ONLY':
            eff_dsv = pareto_dsv
            eff_qty = p_avg_qty
        elif origin == 'PARETO_LPP' and p_avg_qty > 0:
            if is_stock_only_session:
                eff_dsv = pareto_dsv
                eff_qty = p_avg_qty
            elif is_early_month:
                # Awal bulan (tgl 1-10): tidak pernah turun di bawah Pareto, responsif 65% terhadap lonjakan aktual
                eff_dsv = max(pareto_dsv, (0.35 * pareto_dsv) + (0.65 * lpp_mtd_dsv))
                eff_qty = max(p_avg_qty, round(eff_dsv * 30.0, 2))
            elif lpp_sold > 0:
                # Pertengahan/akhir bulan & ada penjualan aktual -> blend 50% Pareto historis + 50% MTD aktual
                lpp_actual_dsv = lpp_sold / max(float(mtd_days), 1.0)
                eff_dsv = (0.5 * pareto_dsv) + (0.5 * lpp_actual_dsv)
                eff_qty = max(lpp_sold, round(eff_dsv * 30.0, 2))
            elif stk <= 0 and (cls in ('A', 'B') or pareto_dsv >= 1.0):
                # Stok 0 untuk produk vital / fast-moving qty -> tidak bisa laku karena rak kosong, acuan ke Pareto
                eff_dsv = pareto_dsv
                eff_qty = p_avg_qty
            else:
                # Pertengahan/akhir bulan, stok masih ada di rak namun lpp_sold == 0 -> tahan Order = 0
                eff_dsv = 0.0
                eff_qty = 0.0
        elif origin == 'LPP_ONLY':
            if lpp_sold > 0:
                eff_dsv = lpp_mtd_dsv if is_early_month else (lpp_sold / max(float(mtd_days), 1.0))
                eff_qty = lpp_sold
            else:
                eff_dsv = 0.0
                eff_qty = 0.0
        else:
            # Mode DIRECT (periode bulanan resmi atau caller unit test langsung tanpa LPP hybrid)
            eff_dsv = (lpp_sold / 30.0) if lpp_sold > 0 else 0.0
            eff_qty = lpp_sold

        v_tier, v_label, v_ss_days, v_tgt_days, _ = classify_velocity_tier(eff_dsv, cls, lead_time=lt)
        p_sz, p_unit = detect_pack_size(nm, cat_k)

        eff_dsv_list.append(eff_dsv)
        eff_qty_list.append(eff_qty)
        vel_tier_list.append(v_tier)
        vel_label_list.append(v_label)
        ss_days_list.append(v_ss_days)
        target_days_list.append(v_tgt_days)
        pack_size_list.append(p_sz)
        pack_unit_list.append(p_unit)

        if stk <= 0:
            doh_list.append(0.0)
        elif eff_dsv > 0:
            doh_list.append(stk / eff_dsv)
        else:
            doh_list.append(999.0)

        lost_sales_list.append(round(eff_dsv * price, 0) if (stk <= 0 and eff_dsv > 0 and price > 0) else 0.0)
        priority_sales_list.append(max(p_avg_sales, sales_amt))

    df_calc['effective_dsv'] = eff_dsv_list
    df_calc['dsv'] = eff_dsv_list
    df_calc['effective_qty_sold'] = eff_qty_list
    df_calc['velocity_tier'] = vel_tier_list
    df_calc['velocity_label'] = vel_label_list
    df_calc['ss_days'] = ss_days_list
    df_calc['target_days'] = target_days_list
    df_calc['pack_size'] = pack_size_list
    df_calc['pack_unit'] = pack_unit_list
    df_calc['doh_days'] = doh_list
    df_calc['est_lost_sales_daily'] = lost_sales_list
    df_calc['pareto_priority_sales'] = priority_sales_list

    total_avail = df_calc['effective_qty_sold'] + df_calc['qty_stock'].clip(lower=0.0)
    safe_denom = total_avail.replace(0, 1)
    df_calc['str_pct'] = (df_calc['effective_qty_sold'] / safe_denom) * 100.0
    df_calc.loc[total_avail <= 0, 'str_pct'] = 0.0

    # Rasio Stok vs PKM (%)
    def calc_stock_pkm_ratio(r):
        pkm = float(r['pkm'])
        stk = float(r['qty_stock'])
        if pkm > 0:
            return round((stk / pkm) * 100.0, 1)
        return None

    df_calc['stock_pkm_ratio'] = df_calc.apply(calc_stock_pkm_ratio, axis=1)

    # 2.5. Evaluasi Min-Max & Zona Kesehatan Stok (5 Zona) menggunakan effective_dsv terkalibrasi
    health_results = df_calc.apply(
        lambda r: calculate_stock_health(r, threshold_val, is_stock_only_session), axis=1
    )
    df_calc['safety_stock'] = [x[0] for x in health_results]
    df_calc['min_stock'] = [x[1] for x in health_results]
    df_calc['max_stock'] = [x[2] for x in health_results]
    df_calc['stock_zone'] = [x[3] for x in health_results]
    df_calc['stock_zone_label'] = [x[4] for x in health_results]
    df_calc['stock_zone_desc'] = [x[5] for x in health_results]

    # 3. Seleksi Tri-Pathway Cerdas (Multi-Category Adaptive)
    eff_stock_filter = str(stock_filter or 'ALL').strip().upper()
    if eff_stock_filter == 'ALL' and urgency_filter and str(urgency_filter).strip().upper() != 'ALL':
        eff_stock_filter = str(urgency_filter).strip().upper()

    def tri_pathway_selection(row):
        sold = float(row['effective_qty_sold'])
        stk = float(row['qty_stock'])
        pkm = float(row['pkm'])
        cls = str(row['pareto_class']).upper()
        cat = row['category_key']
        cfg = CATEGORY_CONFIG.get(cat, CATEGORY_CONFIG['GENERAL'])

        if is_stock_only_session:
            if stk <= 0:
                return True, "OOS_EMERGENCY"
            if pkm > 0 and stk < pkm:
                return True, "BELOW_PKM"
            if stk <= threshold_val:
                return True, "BELOW_THRESHOLD"
            if stk < cfg['facing_min']:
                return True, "BELOW_FACING"
            return False, "HEALTHY_STOCK"

        if sold <= 0:
            return False, "DEAD_STOCK"

        gate_ok = True
        if cls in ['A', 'B']:
            gate_ok = (sold >= 2.0)
        elif cls == 'C':
            gate_ok = (sold >= cfg['c_sold_min'])

        if stk <= 0 and sold >= 1:
            if cls == 'C' and not gate_ok:
                pass
            else:
                return True, "OOS_EMERGENCY"

        if stk < cfg['facing_min'] and sold >= 1 and gate_ok:
            return True, "BELOW_FACING"

        if cls in ['A', 'B'] and pkm > 0 and (stk / pkm) < 0.5:
            return True, "WEEKEND_FAST_MOVING_BUFFER"

        stock_menipis = (stk <= threshold_val) or (pkm > 0 and stk < pkm) or (row['doh_days'] <= cfg['max_doh'])

        eff_min_str = cfg['min_str'] if min_str == 75.0 else float(min_str)
        str_pass = (row['str_pct'] >= eff_min_str)
        doh_pass = (row['doh_days'] <= cfg['max_doh'])

        if stock_menipis and (str_pass or doh_pass) and gate_ok:
            return True, "VELOCITY_DOH"

        return False, "HEALTHY_STOCK"

    if eff_stock_filter in ('OVERLOAD', 'BERLEBIH'):
        candidate_df = df_calc[
            (df_calc['stock_zone'] == 'OVERLOAD') & (df_calc['source_origin'] != 'PARETO_ONLY')
        ].copy()
        candidate_df['is_selected'] = True
        candidate_df['select_reason'] = "OVERLOAD_STOCK"
    elif include_all_lpp:
        candidate_df = df_calc.copy()
        candidate_df['is_selected'] = True
        candidate_df['select_reason'] = "LPP_BASIS"
    else:
        eval_results = df_calc.apply(tri_pathway_selection, axis=1)
        df_calc['is_selected'] = [x[0] for x in eval_results]
        df_calc['select_reason'] = [x[1] for x in eval_results]
        candidate_df = df_calc[df_calc['is_selected']].copy()

    if candidate_df.empty:
        channel_scope_df = df_calc
        if channel_tab in ['DC', 'REGULER', 'REGULER_DC']:
            channel_scope_df = df_calc[df_calc['category_type'] == 'REGULER_DC']
        elif channel_tab == 'PLU_74':
            channel_scope_df = df_calc[df_calc['category_type'] == 'PLU_74']
        empty_metrics['total_overload'] = int((channel_scope_df['stock_zone'] == 'OVERLOAD').sum())
        empty_metrics['total_safety_kritis'] = int((channel_scope_df['stock_zone'] == 'KRITIS').sum())
        empty_metrics['total_reorder'] = int((channel_scope_df['stock_zone'] == 'REORDER').sum())
        empty_metrics['total_overload_capital'] = float((channel_scope_df[channel_scope_df['stock_zone'] == 'OVERLOAD']['qty_stock'] * channel_scope_df[channel_scope_df['stock_zone'] == 'OVERLOAD']['unit_price']).sum())
        empty_metrics['total_reguler_dc'] = int((df_calc['category_type'] == 'REGULER_DC').sum())
        empty_metrics['total_plu_74'] = int((df_calc['category_type'] == 'PLU_74').sum())
        empty_metrics['excluded_ycg_count'] = excluded_ycg_count
        empty_metrics['excluded_bkl_count'] = excluded_bkl_count
        empty_metrics['total_bkl_count'] = total_bkl_count
        return pd.DataFrame(columns=empty_cols), empty_metrics

    # Catat statistik kandidat sebelum filter channel/tab
    total_reguler_dc = int((candidate_df['category_type'] == 'REGULER_DC').sum())
    total_plu_74 = int((candidate_df['category_type'] == 'PLU_74').sum())

    # 4. Terapkan Filter Tab Jalur Pengadaan (Channel) & Kategori Departemen
    eff_channel = channel_tab if channel_tab != 'ALL' else 'ALL'
    if eff_channel == 'ALL':
        if category_tab in ['REGULER', 'REGULER_DC', 'DC']:
            eff_channel = 'DC'
        elif category_tab == 'PLU_74':
            eff_channel = 'PLU_74'

    if eff_channel in ['DC', 'REGULER', 'REGULER_DC']:
        pb_df = candidate_df[candidate_df['category_type'] == 'REGULER_DC'].copy()
    elif eff_channel == 'PLU_74':
        pb_df = candidate_df[candidate_df['category_type'] == 'PLU_74'].copy()
    else:
        pb_df = candidate_df.copy()

    # Filter Kategori Departemen jika spesifik (misal BEVERAGES, SEMBAKO, MINUMAN, ROKOK, dll)
    if category_tab in CATEGORY_CONFIG:
        aliases = {
            'MINUMAN': ['MINUMAN', 'BEVERAGES'],
            'BEVERAGES': ['MINUMAN', 'BEVERAGES'],
            'ROKOK': ['ROKOK', 'TOBACCO'],
            'TOBACCO': ['ROKOK', 'TOBACCO'],
            'GROSIR_74': ['GROSIR_74', 'FRESH_BAKERY'],
            'FRESH_BAKERY': ['GROSIR_74', 'FRESH_BAKERY'],
            'SEMBAKO': ['SEMBAKO'],
            'SNACK': ['SNACK'],
            'PERSONAL_CARE': ['PERSONAL_CARE'],
            'HOME_CARE': ['HOME_CARE'],
            'GENERAL': ['GENERAL']
        }
        allowed = aliases.get(category_tab, [category_tab])
        pb_df = pb_df[pb_df['category_key'].isin(allowed)].copy()

    if pb_df.empty:
        empty_metrics['total_reguler_dc'] = total_reguler_dc
        empty_metrics['total_plu_74'] = total_plu_74
        empty_metrics['channel_tab'] = eff_channel
        channel_scope_df = df_calc
        if eff_channel in ['DC', 'REGULER', 'REGULER_DC']:
            channel_scope_df = df_calc[df_calc['category_type'] == 'REGULER_DC']
        elif eff_channel == 'PLU_74':
            channel_scope_df = df_calc[df_calc['category_type'] == 'PLU_74']
        empty_metrics['total_overload'] = int((channel_scope_df['stock_zone'] == 'OVERLOAD').sum())
        empty_metrics['total_safety_kritis'] = int((channel_scope_df['stock_zone'] == 'KRITIS').sum())
        empty_metrics['total_reorder'] = int((channel_scope_df['stock_zone'] == 'REORDER').sum())
        empty_metrics['total_overload_capital'] = float((channel_scope_df[channel_scope_df['stock_zone'] == 'OVERLOAD']['qty_stock'] * channel_scope_df[channel_scope_df['stock_zone'] == 'OVERLOAD']['unit_price']).sum())
        empty_metrics['excluded_ycg_count'] = excluded_ycg_count
        empty_metrics['excluded_bkl_count'] = excluded_bkl_count
        empty_metrics['total_bkl_count'] = total_bkl_count
        return pd.DataFrame(columns=empty_cols), empty_metrics

    # 5. Klasifikasi Urgensi & Status Stok (Friday Weekend Buffer)
    def assign_urgency_and_status(row):
        stk = float(row['qty_stock'])
        pkm = float(row['pkm'])
        cls = str(row['pareto_class']).upper()
        doh = float(row['doh_days'])
        ratio = (stk / pkm * 100.0) if pkm > 0 else (0.0 if stk <= 0 else 999.0)

        # Tier 1: Habis Total (OOS)
        if stk <= 0:
            return 1, "🔴 HABIS (OOS)", "OOS", "KRITIS", "Stok kosong total di rak (Kehilangan potensi omset)"

        # Tier 2: Fast Moving Kritis (<50% PKM atau stok <= 5 untuk Kelas A/B)
        if (cls in ['A', 'B'] and pkm > 0 and ratio < 50.0) or (cls == 'A' and stk <= 5) or (cls in ['A', 'B'] and doh <= 4.0) or (pkm > 0 and ratio < 50.0):
            return 2, "🟠 FAST MOVING KRITIS (<50% PKM)", "FAST_MOVING_50", "KRITIS", "Kritis jelang lonjakan transaksi akhir pekan"

        # Tier 3: Stok Menipis (<75% PKM atau DOH <= 7 hari)
        if (pkm > 0 and ratio < 75.0) or (stk <= 10) or (doh <= 7.0):
            return 3, "🟡 STOK MENIPIS (<75% PKM)", "LOW_STOCK_75", "MENIPIS", "Sisa stok menipis sebelum pengiriman tiba Senin"

        # Tier 4: Reguler Restock
        return 4, "🟢 REGULER RESTOCK", "REGULER", "SEDANG", "Restock berkala menjaga kapasitas PKM"

    # 6. Rekomendasi Kuantitas Pemesanan (Konsisten 100% dengan Max Stock Dual-Axis: SUPER_FAST 15h, FAST_QTY 12h, REGULAR 9h)
    def calc_rekomendasi(row):
        origin = str(row.get('source_origin', 'DIRECT') or 'DIRECT').upper()
        # Opsi 2A: Barang Hanya di Pareto (tidak tercetak di LPP) default Order = 0 hingga staf cek rak fisik
        if origin == 'PARETO_ONLY':
            return 0

        eff_sales = float(row.get('effective_qty_sold', 0.0) or 0.0)
        if not is_stock_only_session and eff_sales <= 0:
            return 0

        stk = float(row['qty_stock'])
        pkm = float(row['pkm'])
        zone = str(row.get('stock_zone', ''))

        # Jika item OVERLOAD atau OPTIMAL (aman), order strictly 0
        if zone in ('OVERLOAD', 'OPTIMAL'):
            return 0

        max_s = float(row.get('max_stock', 0.0) or 0.0)
        cat = row['category_key']
        cfg = CATEGORY_CONFIG.get(cat, CATEGORY_CONFIG['GENERAL'])

        if is_stock_only_session and eff_sales <= 0:
            if pkm > 0:
                return max(0, math.ceil(pkm - stk))
            calc = max(threshold_val - stk, cfg['facing_min'] - stk)
            return max(1, int(max(0, calc)))

        if max_s > 0:
            return max(0, math.ceil(max_s - stk))
        if pkm > 0:
            return max(0, math.ceil(pkm - stk))
        return max(1, int(max(0, cfg['facing_min'] - stk)))

    if eff_stock_filter in ('OVERLOAD', 'BERLEBIH'):
        pb_df['urgency_rank'] = 5
        pb_df['status_urgensi'] = "🟣 OVERLOAD (MODAL TERTAHAN)"
        pb_df['urgency_code'] = "OVERLOAD"
        pb_df['urgency_level'] = "OVERLOAD"
        pb_df['urgency_desc'] = "Stok melimpah melebihi batas (STOP ORDER - Dana kas tertahan)"
        pb_df['rekomendasi_order'] = 0
        pb_df['estimasi_biaya'] = 0.0
    else:
        urgency_res = pb_df.apply(assign_urgency_and_status, axis=1)
        pb_df['urgency_rank'] = [x[0] for x in urgency_res]
        pb_df['status_urgensi'] = [x[1] for x in urgency_res]
        pb_df['urgency_code'] = [x[2] for x in urgency_res]
        pb_df['urgency_level'] = [x[3] for x in urgency_res]
        pb_df['urgency_desc'] = [x[4] for x in urgency_res]

        pb_df['rekomendasi_order'] = pb_df.apply(calc_rekomendasi, axis=1).astype(int)
        pb_df['estimasi_biaya'] = pb_df['rekomendasi_order'] * pb_df['unit_price']

    def assign_status_sederhana(row):
        origin = str(row.get('source_origin', 'DIRECT') or 'DIRECT').upper()
        if origin == 'PARETO_ONLY':
            return 'Cek LPP'
        stk = float(row.get('qty_stock', 0.0) or 0.0)
        zone = str(row.get('stock_zone', '') or '').upper()

        if stk <= 0:
            return 'Habis'
        if zone == 'OVERLOAD':
            return 'Berlebih'
        if zone in ('KRITIS', 'REORDER'):
            return 'Menipis'
        return 'Aman'

    pb_df['status_sederhana'] = pb_df.apply(assign_status_sederhana, axis=1)

    # Snapshot metrik per channel SEBELUM filter status_sederhana / search agar KPI konsisten dengan status_sederhana
    pre_status_df = pb_df

    # 7. Filter Sensitivitas Stok & Urgensi (100% sinkron dengan status_sederhana)
    sf_norm = str(stock_filter or 'ALL').strip().upper()
    if sf_norm == 'RESTOCK':
        pb_df = pb_df[pb_df['status_sederhana'].isin(['Habis', 'Menipis'])]
    elif sf_norm == 'OOS':
        pb_df = pb_df[pb_df['status_sederhana'] == 'Habis']
    elif sf_norm in ('MENIPIS', 'SAFETY'):
        pb_df = pb_df[pb_df['status_sederhana'] == 'Menipis']
    elif sf_norm in ('OVERLOAD', 'BERLEBIH'):
        pb_df = pb_df[pb_df['status_sederhana'] == 'Berlebih']
    elif sf_norm == 'PARETO_ONLY':
        pb_df = pb_df[pb_df['source_origin'] == 'PARETO_ONLY']
    elif sf_norm == 'KRITIS':
        pb_df = pb_df[pb_df['stock_zone'].isin(['OOS', 'KRITIS']) & (pb_df['source_origin'] != 'PARETO_ONLY')]
    elif sf_norm in ('FAST_MOVING_50', 'FAST_MOVING'):
        pb_df = pb_df[pb_df['urgency_rank'] <= 2]
    elif sf_norm in ('REORDER', 'MIN'):
        pb_df = pb_df[pb_df['stock_zone'].isin(['OOS', 'KRITIS', 'REORDER']) & (pb_df['source_origin'] != 'PARETO_ONLY')]
    elif sf_norm == 'LOW_STOCK_75':
        pb_df = pb_df[pb_df['urgency_rank'] <= 3]
    elif urgency_filter in ['KRITIS', 'FAST_MOVING_50']:
        pb_df = pb_df[pb_df['urgency_rank'] <= 2]
    elif urgency_filter in ['MENIPIS', 'LOW_STOCK_75']:
        pb_df = pb_df[pb_df['urgency_rank'] <= 3]

    # Filter Sumber Data (PARETO_LPP / LPP_ONLY / PARETO_ONLY)
    src_f = str(source_filter or 'ALL').strip().upper()
    if src_f in ('PARETO_LPP', 'LPP_ONLY', 'PARETO_ONLY'):
        pb_df = pb_df[pb_df['source_origin'] == src_f]

    # Filter Kelas Pareto
    cls_f = str(class_filter or 'ALL').strip().upper()
    if cls_f in ['A', 'B', 'C']:
        pb_df = pb_df[pb_df['pareto_class'] == cls_f]
    elif cls_f == 'LPP_ONLY':
        pb_df = pb_df[pb_df['source_origin'] == 'LPP_ONLY']

    # Pastikan jika urgency_filter == 'KRITIS', field urgency_level adalah 'KRITIS'
    if urgency_filter == 'KRITIS':
        pb_df['urgency_level'] = 'KRITIS'

    # 8. Filter Pencarian Teks Cerdas (Token multi-kata + normalisasi leading-zero PLU + MODIS + Departemen)
    if search_query and not pb_df.empty:
        sq_raw = str(search_query).strip().lower()
        tokens = [t for t in re.split(r'\s+', sq_raw) if t]
        q_norm = _norm_plu_query_token(sq_raw).lower() if len(tokens) == 1 else ''
        is_leading_zero_plu_query = bool(len(tokens) == 1 and re.match(r"^'?0+[0-9]+$", sq_raw))
        if tokens:
            def _matches_query(r):
                p_raw = str(r.get('plu', '') or '').lower()
                p_norm = _norm_plu_query_token(p_raw).lower()
                if is_leading_zero_plu_query:
                    clean_sq = sq_raw.lstrip("'")
                    return (clean_sq in p_raw) or (bool(q_norm) and p_norm == q_norm)
                hay = f"{str(r.get('name', '') or '').lower()} {p_raw} {p_norm} {str(r.get('modis_search_text', '') or '').lower()} {str(r.get('retail_dept', '') or '').lower()} {str(r.get('category_label', '') or '').lower()}"
                if all(tok in hay for tok in tokens):
                    return True
                if q_norm and p_norm and q_norm in p_norm:
                    return True
                return False

            pb_df = pb_df[pb_df.apply(_matches_query, axis=1)]

    # 9. Pengurutan Cerdas Berbasis Performa Pareto x Urgensi Stok
    class_map = {'A': 1, 'B': 2, 'C': 3}
    status_urg_map = {'Habis': 1, 'Menipis': 2, 'Cek LPP': 3, 'Aman': 4, 'Berlebih': 5}
    pb_df['class_rank'] = pb_df['pareto_class'].map(class_map).fillna(4)
    pb_df['status_urg_rank'] = pb_df['status_sederhana'].map(status_urg_map).fillna(4)

    sort_mode = str(sort_by or 'PARETO_PRIORITY').strip().upper()
    if eff_stock_filter in ('OVERLOAD', 'BERLEBIH'):
        pb_df['modal_tertahan'] = pb_df['qty_stock'] * pb_df['unit_price']
        pb_df = pb_df.sort_values(
            by=['modal_tertahan', 'doh_days', 'qty_stock'],
            ascending=[False, False, False]
        ).reset_index(drop=True)
    elif sort_mode == 'URGENCY_SALES':
        pb_df = pb_df.sort_values(
            by=['status_urg_rank', 'class_rank', 'pareto_priority_sales', 'effective_qty_sold'],
            ascending=[True, True, False, False]
        ).reset_index(drop=True)
    elif sort_mode == 'SALES_DESC':
        pb_df = pb_df.sort_values(
            by=['pareto_priority_sales', 'effective_qty_sold', 'status_urg_rank'],
            ascending=[False, False, True]
        ).reset_index(drop=True)
    elif sort_mode == 'QTY_DESC':
        pb_df = pb_df.sort_values(
            by=['effective_qty_sold', 'pareto_priority_sales', 'status_urg_rank'],
            ascending=[False, False, True]
        ).reset_index(drop=True)
    elif sort_mode == 'ORDER_DESC':
        pb_df = pb_df.sort_values(
            by=['rekomendasi_order', 'pareto_priority_sales', 'class_rank'],
            ascending=[False, False, True]
        ).reset_index(drop=True)
    else:
        # Default PARETO_PRIORITY: Kelas (A->B->C) -> Urgensi (Habis->Menipis->Cek LPP->Aman->Berlebih) -> Omset Pareto DESC -> Qty DESC
        pb_df = pb_df.sort_values(
            by=['class_rank', 'status_urg_rank', 'urgency_rank', 'pareto_priority_sales', 'effective_qty_sold'],
            ascending=[True, True, True, False, False]
        ).reset_index(drop=True)

    # 10. Plafon Anggaran (Budget Capping Opsional)
    if max_budget > 0 and not pb_df.empty:
        cum_cost = pb_df['estimasi_biaya'].cumsum()
        pb_df = pb_df[cum_cost <= float(max_budget)].copy().reset_index(drop=True)

    pb_df['no'] = range(1, len(pb_df) + 1)

    # 11. Summary Metrics (100% selaras dengan status_sederhana)
    channel_scope_df = df_calc
    if eff_channel in ['DC', 'REGULER', 'REGULER_DC']:
        channel_scope_df = df_calc[df_calc['category_type'] == 'REGULER_DC']
    elif eff_channel == 'PLU_74':
        channel_scope_df = df_calc[df_calc['category_type'] == 'PLU_74']

    overload_items = channel_scope_df[
        (channel_scope_df['stock_zone'] == 'OVERLOAD') & (channel_scope_df['source_origin'] != 'PARETO_ONLY')
    ]
    total_overload = int(len(overload_items))
    total_overload_capital = float((overload_items['qty_stock'] * overload_items['unit_price']).sum())

    total_oos_all = int((pre_status_df['status_sederhana'] == 'Habis').sum()) if not pre_status_df.empty else 0
    total_menipis_all = int((pre_status_df['status_sederhana'] == 'Menipis').sum()) if not pre_status_df.empty else 0
    total_aman_all = int((pre_status_df['status_sederhana'] == 'Aman').sum()) if not pre_status_df.empty else 0
    total_pareto_only_all = int((pre_status_df['source_origin'] == 'PARETO_ONLY').sum()) if not pre_status_df.empty else 0

    oos_in_view = int((pb_df['status_sederhana'] == 'Habis').sum()) if not pb_df.empty else 0
    menipis_in_view = int((pb_df['status_sederhana'] == 'Menipis').sum()) if not pb_df.empty else 0
    lost_sales_daily_total = float(
        pb_df[pb_df['status_sederhana'] == 'Habis']['est_lost_sales_daily'].sum()
    ) if not pb_df.empty else 0.0

    metrics = {
        'total_kritis': int(len(pb_df)),
        'total_oos': oos_in_view if sf_norm not in ('OVERLOAD', 'BERLEBIH') else total_oos_all,
        'total_menipis': menipis_in_view if sf_norm not in ('OVERLOAD', 'BERLEBIH', 'OOS') else total_menipis_all,
        'total_aman': total_aman_all,
        'total_restock': total_oos_all + total_menipis_all,
        'total_pareto_only': total_pareto_only_all,
        'total_lost_sales_daily': round(lost_sales_daily_total, 0),
        'total_class_a_kritis': int(((pb_df['pareto_class'] == 'A') & (pb_df['status_sederhana'].isin(['Habis', 'Menipis']))).sum()) if not pb_df.empty else 0,
        'total_fast_moving_kritis': int((pb_df['urgency_rank'] == 2).sum()) if not pb_df.empty else 0,
        'total_stok_menipis': menipis_in_view if sf_norm not in ('OVERLOAD', 'BERLEBIH', 'OOS') else total_menipis_all,
        'total_safety_kritis': menipis_in_view if sf_norm not in ('OVERLOAD', 'BERLEBIH', 'OOS') else total_menipis_all,
        'total_reorder': total_oos_all + total_menipis_all,
        'total_overload': total_overload,
        'total_overload_capital': total_overload_capital,
        'total_reguler_dc': total_reguler_dc,
        'total_plu_74': total_plu_74,
        'total_estimasi_budget': float(pb_df['estimasi_biaya'].sum()) if not pb_df.empty else 0.0,
        'total_order_units': int(pb_df['rekomendasi_order'].sum()) if not pb_df.empty else 0,
        'channel_tab': eff_channel,
        'active_channel_sku': int(len(pb_df)),
        'excluded_ycg_count': excluded_ycg_count,
        'excluded_bkl_count': excluded_bkl_count,
        'total_bkl_count': total_bkl_count,
        'include_bkl': bool(include_bkl),
        'mtd_days': mtd_days,
        'is_early_month': is_early_month,
    }

    return pb_df, metrics


def apply_pb_order_overrides(pb_df, metrics, order_overrides=None):
    """
    Menerapkan edit jumlah order manual (Order Pcs) per PLU pada DataFrame hasil PB
    serta menghitung ulang estimasi biaya baris dan ringkasan total budget/unit.
    """
    metrics_out = dict(metrics) if isinstance(metrics, dict) else {}
    if pb_df is None or pb_df.empty:
        return pb_df, metrics_out

    parsed_overrides = order_overrides
    if isinstance(parsed_overrides, str):
        try:
            parsed_overrides = json.loads(parsed_overrides)
        except Exception:
            parsed_overrides = None

    if not isinstance(parsed_overrides, dict) or not parsed_overrides:
        return pb_df, metrics_out

    norm_overrides = {}
    for k, v in parsed_overrides.items():
        plu_key = clean_plu_raw(k)
        if not plu_key or v is None or v == '':
            continue
        try:
            qty_val = max(0, int(float(v)))
            norm_overrides[plu_key] = qty_val
            p_norm = normalize_plu(plu_key)
            if p_norm and p_norm not in norm_overrides:
                norm_overrides[p_norm] = qty_val
        except (ValueError, TypeError):
            continue

    if not norm_overrides:
        return pb_df, metrics_out

    df_out = pb_df.copy()
    if 'plu' not in df_out.columns:
        return df_out, metrics_out

    for idx, row in df_out.iterrows():
        plu_val = clean_plu_raw(row.get('plu', ''))
        p_norm = normalize_plu(plu_val) if plu_val else ''
        matched_qty = None
        if plu_val in norm_overrides:
            matched_qty = norm_overrides[plu_val]
        elif p_norm and p_norm in norm_overrides:
            matched_qty = norm_overrides[p_norm]
        if matched_qty is not None:
            unit_price = float(row.get('unit_price', 0.0) or 0.0)
            df_out.at[idx, 'rekomendasi_order'] = matched_qty
            df_out.at[idx, 'estimasi_biaya'] = float(matched_qty) * unit_price

    if 'rekomendasi_order' in df_out.columns:
        metrics_out['total_order_units'] = int(pd.to_numeric(df_out['rekomendasi_order'], errors='coerce').fillna(0).sum())
    if 'estimasi_biaya' in df_out.columns:
        metrics_out['total_estimasi_budget'] = float(pd.to_numeric(df_out['estimasi_biaya'], errors='coerce').fillna(0.0).sum())

    return df_out, metrics_out
