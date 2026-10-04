import math
import pandas as pd
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

def classify_retail_category(name: str, plu: str) -> str:
    """
    Mengklasifikasikan barang ke dalam departemen ritel modern OMI
    menggunakan pola kata kunci nama barang dan prefiks PLU.
    """
    n = str(name).upper().strip()
    p = str(plu).strip()

    # 1. Fresh / Roti / Konsinyasi (PLU awalan 74 atau kata kunci ROTI)
    if p.startswith('74') or 'ROTI' in n or 'BREAD' in n:
        return 'FRESH_BAKERY'

    # 2. Rokok (Tobacco)
    tobacco_keys = [
        'ROKOK', 'SAMPOERNA', 'SURYA', 'GUDANG GARAM', 'DJI SAM SOE', 'MARLBORO',
        'MAGNUM', 'CAMEL', 'DUNHILL', 'ESSE', 'LA BOLD', 'LA LIGHTS', 'DJARUM',
        'CLAS MILD', 'APACHE', 'WINCHE', 'KRESNA', 'SEJATI', 'FILTER', 'KRETEK'
    ]
    if any(k in n for k in tobacco_keys):
        return 'TOBACCO'

    # 3. Minuman (Beverages)
    beverage_keys = [
        'AQUA', 'LE MINERALE', 'TEH', 'KOPI', 'SUSU', 'CLEO', 'POCARI', 'FLORIDINA',
        'LARUTAN', 'HYDRO', 'MINERAL', 'FRUIT', 'COCA', 'FANTA', 'SPRITE', 'BEAR BRAND',
        'MILO', 'ULTRA', 'INDOMILK', 'CIMORY', 'BUAVITA', 'ICHI OCHA', 'PUCUK',
        'GOOD DAY', 'NESCAFE', 'TORABIKA', 'KAPAL API', 'LUWAK', 'KRATINGDAENG',
        'YOU C', 'OVALTINE', 'NUTRIBOOST', 'FRISIAN FLAG', 'MINUMAN', 'WATER', 'JUICE'
    ]
    if any(k in n for k in beverage_keys):
        return 'BEVERAGES'

    # 4. Sembako & Kebutuhan Dapur (Staple Foods)
    sembako_keys = [
        'MINYAK', 'BERAS', 'GULA', 'TERIGU', 'MIE', 'INDOMIE', 'SEDAAP', 'TELUR',
        'GARAM', 'KECAP', 'SAOS', 'SAMBAL', 'BUMBU', 'MASAKO', 'ROYCO', 'SANTAN',
        'KARA', 'SASA', 'AJINOMOTO', 'BLUE BAND', 'MENTEGA', 'FILMA', 'BIMOLI',
        'SANIA', 'TROPICAL', 'FORTUNE', 'SUNCO', 'SOVIA', 'KUNCI MAS', 'ROSE BRAND',
        'SEGITIGA BIRU', 'GULAKU'
    ]
    if any(k in n for k in sembako_keys):
        return 'SEMBAKO'

    # 5. Snack, Biskuit & Confectionery
    snack_keys = [
        'SNACK', 'KERIPIK', 'CHIKI', 'CHITATO', 'TARO', 'LAYS', 'DORITOS', 'POTABEE',
        'KUSUKA', 'MISTER POTATO', 'WAFER', 'BISKUIT', 'ROMA', 'TANGO', 'NABATI',
        'OREO', 'SERENA', 'MONDE', 'KHONG GUAN', 'PERMEN', 'YUPI', 'KOPIKO',
        'RELAXA', 'MENTOS', 'FOX', 'CHACHA', 'SILVERQUEEN', 'CADBURY', 'BENG-BENG',
        'TOP', 'ASTOR', 'KACANG', 'GARUDA', 'DUA KELINCI', 'SUKRO', 'POP CORN'
    ]
    if any(k in n for k in snack_keys):
        return 'SNACK'

    # 6. Personal & Home Care (Sabun, Sampo, Deterjen, Tissue)
    care_keys = [
        'SABUN', 'SHAMPOO', 'PASTA GIGI', 'ODOL', 'SIKAT GIGI', 'PEPSODENT', 'CLOSE UP',
        'FORMULA', 'CIPTADENT', 'LIFEBUOY', 'DETTOL', 'BIORE', 'LUX', 'GIV', 'SHINZUI',
        'PANTENE', 'SUNSILK', 'CLEAR', 'HEAD & SHOULDERS', 'DOVE', 'EMERON', 'REJOICE',
        'DEODORANT', 'REXONA', 'AXE', 'POSH', 'PARFUM', 'TISSUE', 'PASEO', 'NICE',
        'TESSA', 'PEMBALUT', 'LAURIER', 'CHARM', 'POPOK', 'MAMY POKO', 'SWEETY',
        'MERRIES', 'RINSO', 'SO KLIN', 'DAIA', 'ATTACK', 'DOWNY', 'MOLTO', 'BAYCLIN',
        'WIPOL', 'SUPER PELL', 'MAMA LEMON', 'SUNLIGHT', 'VIXAL', 'HARPIC', 'HIT',
        'BAYGON', 'VAPE'
    ]
    if any(k in n for k in care_keys):
        return 'PERSONAL_CARE'

    return 'GENERAL'

CATEGORY_CONFIG = {
    'BEVERAGES':     {'name': 'Minuman',       'min_str': 50.0, 'max_doh': 12.0, 'facing_min': 6, 'c_sold_min': 4, 'unit_pack': 24},
    'SEMBAKO':       {'name': 'Sembako',       'min_str': 40.0, 'max_doh': 14.0, 'facing_min': 3, 'c_sold_min': 3, 'unit_pack': 6},
    'SNACK':         {'name': 'Snack',         'min_str': 35.0, 'max_doh': 14.0, 'facing_min': 4, 'c_sold_min': 4, 'unit_pack': 10},
    'PERSONAL_CARE': {'name': 'Personal Care', 'min_str': 30.0, 'max_doh': 16.0, 'facing_min': 3, 'c_sold_min': 3, 'unit_pack': 1},
    'TOBACCO':       {'name': 'Rokok',         'min_str': 55.0, 'max_doh': 10.0, 'facing_min': 5, 'c_sold_min': 5, 'unit_pack': 10},
    'FRESH_BAKERY':  {'name': 'Fresh / Roti',  'min_str': 50.0, 'max_doh': 7.0,  'facing_min': 3, 'c_sold_min': 3, 'unit_pack': 1},
    'GENERAL':       {'name': 'Lain-lain',     'min_str': 40.0, 'max_doh': 14.0, 'facing_min': 3, 'c_sold_min': 4, 'unit_pack': 1},
}

def calculate_pb_recommendations(
    df, 
    threshold=10.0, 
    category_tab='ALL', 
    class_filter='ALL', 
    urgency_filter='ALL', 
    search_query='',
    min_str=75.0,
    max_budget=0.0
):
    """
    Menghitung rekomendasi Purchase Booking (PB) hari Jumat berbasis Multi-Kategori Smart Engine:
    
    5 Pilar Keunggulan:
    1. Normalisasi Kecepatan (DOH): Days on Hand = Sisa Stok / Daily Sales Velocity.
    2. Ambang STR Dinamis per Kategori: Minuman 50%, Sembako 40%, Snack 35%, Sabun 30%.
    3. Proteksi Pajangan Rak Minimum (Facing Min): Mengisi kembali display visual sebelum kosong.
    4. Jalur Seleksi Tri-Pathway:
       - Jalur 1 (OOS Darurat): Sisa stok <= 0 & Terjual >= 1 (Lost sales kritis).
       - Jalur 2 (Facing Rak): Sisa stok < Facing Min & Terjual >= 1.
       - Jalur 3 (Kecepatan & DOH): Sisa stok habis dalam <= 14 hari & lolos gerbang Pareto kategori.
    5. Anti-Dead-Stock: Seluruh barang terjual 0 otomatis dibuang.
    """
    empty_cols = [
        'no', 'plu', 'name', 'pareto_class', 'qty_stock', 'pkm', 'qty_sold', 
        'unit_price', 'sales_amount', 'str_pct', 'doh_days', 'retail_dept', 'category_type',
        'category_label', 'rekomendasi_order', 'status_urgensi', 'urgency_level', 'estimasi_biaya'
    ]
    empty_metrics = {
        'total_kritis': 0,
        'total_oos': 0,
        'total_class_a_kritis': 0,
        'total_reguler_dc': 0,
        'total_plu_74': 0,
        'total_estimasi_budget': 0.0,
        'total_order_units': 0
    }

    if df is None or df.empty:
        return pd.DataFrame(columns=empty_cols), empty_metrics

    df_calc = df.copy()

    # Pastikan tipe data numerik aman
    for col in ['qty_stock', 'pkm', 'qty_sold', 'unit_price', 'sales_amount']:
        if col not in df_calc.columns:
            df_calc[col] = 0.0
        else:
            df_calc[col] = pd.to_numeric(df_calc[col], errors='coerce').fillna(0.0)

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

    threshold_val = float(threshold)

    # 1. Klasifikasi Departemen Ritel & Segmentasi Tab
    df_calc['category_key'] = df_calc.apply(
        lambda r: classify_retail_category(r['name'], r['plu']), axis=1
    )
    df_calc['retail_dept'] = df_calc['category_key'].map(
        lambda k: CATEGORY_CONFIG.get(k, {}).get('name', 'Lain-lain')
    )

    df_calc['category_type'] = df_calc['plu'].apply(
        lambda x: 'PLU_74' if str(x).startswith('74') else 'REGULER_DC'
    )
    df_calc['category_label'] = df_calc['category_type'].map({
        'PLU_74': '🍞 Khusus PLU 74',
        'REGULER_DC': '🏢 Reguler Indogrosir'
    })

    # 2. Perhitungan Kecepatan: Daily Sales Velocity (DSV), DOH, dan STR
    df_calc['dsv'] = df_calc['qty_sold'] / 30.0
    total_avail = df_calc['qty_sold'] + df_calc['qty_stock']
    safe_denom = total_avail.replace(0, 1)
    df_calc['str_pct'] = (df_calc['qty_sold'] / safe_denom) * 100.0
    df_calc.loc[total_avail <= 0, 'str_pct'] = 0.0

    def calc_doh(r):
        stk = float(r['qty_stock'])
        dsv = float(r['dsv'])
        if stk <= 0:
            return 0.0
        if dsv > 0:
            return stk / dsv
        return 999.0

    df_calc['doh_days'] = df_calc.apply(calc_doh, axis=1)

    # 3. Seleksi Tri-Pathway Cerdas (Multi-Category Adaptive)
    def tri_pathway_selection(row):
        sold = float(row['qty_sold'])
        stk = float(row['qty_stock'])
        cls = str(row['pareto_class']).upper()
        cat = row['category_key']
        cfg = CATEGORY_CONFIG.get(cat, CATEGORY_CONFIG['GENERAL'])

        # Anti-Dead-Stock mutlak: Barang tanpa riwayat jual tidak boleh masuk PB
        if sold <= 0:
            return False, "DEAD_STOCK"

        # Gerbang Pareto Kategori
        gate_ok = True
        if cls in ['A', 'B']:
            gate_ok = (sold >= 2.0)
        elif cls == 'C':
            gate_ok = (sold >= cfg['c_sold_min'])

        # Jalur 1: OOS Darurat (Habis total di rak)
        if stk <= 0 and sold >= 1:
            if cls == 'C' and not gate_ok:
                pass
            else:
                return True, "OOS_EMERGENCY"

        # Jalur 2: Shelf Display Facing (Rak bolong / di bawah standar visual)
        if stk < cfg['facing_min'] and sold >= 1 and gate_ok:
            return True, "BELOW_FACING"

        # Cek apakah stok menipis (DOH <= batas kritis atau stok <= batas slider)
        stock_menipis = (stk <= threshold_val) or (row['pkm'] > 0 and stk < row['pkm']) or (row['doh_days'] <= cfg['max_doh'])

        # STR adaptif: gunakan konfigurasi kategori jika min_str default (75%), atau gunakan min_str user
        eff_min_str = cfg['min_str'] if min_str == 75.0 else float(min_str)
        str_pass = (row['str_pct'] >= eff_min_str)
        doh_pass = (row['doh_days'] <= cfg['max_doh'])

        if stock_menipis and (str_pass or doh_pass) and gate_ok:
            return True, "VELOCITY_DOH"

        return False, "HEALTHY_STOCK"

    eval_results = df_calc.apply(tri_pathway_selection, axis=1)
    df_calc['is_selected'] = [x[0] for x in eval_results]
    df_calc['select_reason'] = [x[1] for x in eval_results]

    candidate_df = df_calc[df_calc['is_selected']].copy()

    if candidate_df.empty:
        return pd.DataFrame(columns=empty_cols), empty_metrics

    # Catat statistik sebelum filter tab
    total_reguler_dc = int((candidate_df['category_type'] == 'REGULER_DC').sum())
    total_plu_74 = int((candidate_df['category_type'] == 'PLU_74').sum())

    # 4. Terapkan Filter Tab Kategori
    if category_tab == 'REGULER_DC':
        pb_df = candidate_df[candidate_df['category_type'] == 'REGULER_DC'].copy()
    elif category_tab == 'PLU_74':
        pb_df = candidate_df[candidate_df['category_type'] == 'PLU_74'].copy()
    elif category_tab in CATEGORY_CONFIG:
        pb_df = candidate_df[candidate_df['category_key'] == category_tab].copy()
    else:
        pb_df = candidate_df.copy()

    if pb_df.empty:
        empty_metrics['total_reguler_dc'] = total_reguler_dc
        empty_metrics['total_plu_74'] = total_plu_74
        return pd.DataFrame(columns=empty_cols), empty_metrics

    # 5. Klasifikasi Urgensi (3 Tier)
    def assign_urgency(row):
        stk = float(row['qty_stock'])
        doh = float(row['doh_days'])
        if stk <= 0:
            return 1, "🔴 HABIS (OOS)"
        elif stk <= 5 or doh <= 7.0:
            return 2, "🟠 SANGAT KRITIS"
        else:
            return 3, "🟡 MENIPIS"

    urgency_res = pb_df.apply(assign_urgency, axis=1)
    pb_df['urgency_level'] = [x[0] for x in urgency_res]
    pb_df['status_urgensi'] = [x[1] for x in urgency_res]

    # 6. Rekomendasi Kuantitas Pemesanan (Target DOH 14 Hari Buffer)
    def calc_rekomendasi(row):
        stk = float(row['qty_stock'])
        pkm = float(row['pkm'])
        cls = str(row['pareto_class']).upper()
        sales = float(row['qty_sold'])
        dsv = float(row['dsv'])
        cat = row['category_key']
        cfg = CATEGORY_CONFIG.get(cat, CATEGORY_CONFIG['GENERAL'])

        target_units = math.ceil(dsv * 14.0) + cfg['facing_min']

        if pkm > 0:
            calc = max(pkm, target_units) - stk
            return max(0, math.ceil(calc))
        else:
            if cls == 'A':
                calc = max(target_units - stk, math.ceil(1.5 * sales) - stk if sales > 0 else (10 - stk))
                return max(12, int(max(0, calc)))
            elif cls == 'B':
                calc = max(target_units - stk, math.ceil(1.0 * sales) - stk if sales > 0 else (6 - stk))
                return max(6, int(max(0, calc)))
            else:
                calc = max(target_units - stk, 5 - stk)
                return max(3, int(max(0, calc)))

    pb_df['rekomendasi_order'] = pb_df.apply(calc_rekomendasi, axis=1).astype(int)
    pb_df['estimasi_biaya'] = pb_df['rekomendasi_order'] * pb_df['unit_price']

    # 7. Filter Tambahan: Pareto Class & Urgency
    if class_filter in ['A', 'B', 'C']:
        pb_df = pb_df[pb_df['pareto_class'] == class_filter]

    if urgency_filter == 'OOS':
        pb_df = pb_df[pb_df['urgency_level'] == 1]
    elif urgency_filter == 'KRITIS':
        pb_df = pb_df[pb_df['urgency_level'] == 2]
    elif urgency_filter == 'MENIPIS':
        pb_df = pb_df[pb_df['urgency_level'] == 3]

    # 8. Filter Pencarian Teks
    if search_query:
        sq = str(search_query).strip().lower()
        pb_df = pb_df[
            pb_df['name'].astype(str).str.lower().str.contains(sq) | 
            pb_df['plu'].astype(str).str.lower().str.contains(sq)
        ]

    # 9. Pengurutan Cerdas (Sorting Prioritas Operasional)
    class_map = {'A': 1, 'B': 2, 'C': 3}
    pb_df['class_rank'] = pb_df['pareto_class'].map(class_map).fillna(4)

    pb_df = pb_df.sort_values(
        by=['urgency_level', 'class_rank', 'doh_days', 'str_pct'],
        ascending=[True, True, True, False]
    ).reset_index(drop=True)

    # 10. Plafon Anggaran (Budget Capping Opsional)
    if max_budget > 0:
        cum_cost = pb_df['estimasi_biaya'].cumsum()
        pb_df = pb_df[cum_cost <= float(max_budget)].copy()

    pb_df['no'] = range(1, len(pb_df) + 1)

    # 11. Summary Metrics
    metrics = {
        'total_kritis': int(len(pb_df)),
        'total_oos': int((pb_df['qty_stock'] <= 0).sum()),
        'total_class_a_kritis': int((pb_df['pareto_class'] == 'A').sum()),
        'total_reguler_dc': total_reguler_dc,
        'total_plu_74': total_plu_74,
        'total_estimasi_budget': float(pb_df['estimasi_biaya'].sum()),
        'total_order_units': int(pb_df['rekomendasi_order'].sum())
    }

    return pb_df, metrics

def generate_whatsapp_summary(pb_df, metrics, period_label="Periode Ini", store_name="OMI TITAN MART", category_label="Semua Kategori"):
    """
    Menghasilkan ringkasan teks terformat rapi untuk dikirim ke chat WhatsApp staf / supplier.
    """
    if pb_df.empty:
        return f"📋 *REKAP PURCHASE BOOKING (PB)*\n🏢 *{store_name}*\n📅 {period_label}\n🏷️ Kategori: {category_label}\n\n✅ Seluruh stok aman! Tidak ada item fast-moving di bawah batas kritis."

    lines = []
    lines.append(f"📋 *PURCHASE BOOKING (PB) HARI JUMAT*")
    lines.append(f"🏢 Toko: *{store_name}*")
    lines.append(f"📅 Periode: *{period_label}*")
    lines.append(f"🏷️ Kategori: *{category_label}*")
    lines.append(f"━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🔴 Habis Total (OOS): *{metrics['total_oos']} Item*")
    lines.append(f"🏆 Pareto A Kritis: *{metrics['total_class_a_kritis']} Item*")
    lines.append(f"📦 Total Unit Order: *{metrics['total_order_units']:,} Pcs*".replace(',', '.'))
    lines.append(f"💰 Est. Modal PB: *Rp {int(metrics['total_estimasi_budget']):,}*".replace(',', '.'))
    lines.append(f"━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🔥 *DAFTAR ITEM FAST MOVING WAJIB INPUT POS:*")

    top_items = pb_df.head(20)
    for idx, r in top_items.iterrows():
        stk_str = f"{int(r['qty_stock'])}" if float(r['qty_stock']).is_integer() else f"{r['qty_stock']:.1f}"
        doh_str = f"{r['doh_days']:.0f}h" if r['doh_days'] < 90 else ">90h"
        dept_str = r.get('retail_dept', 'Umum')
        lines.append(
            f"{idx + 1}. [{r['pareto_class']}] *{r['name'][:20]}* ({dept_str} | Sisa: {stk_str} | DOH: {doh_str}) ➔ Order: *{r['rekomendasi_order']} pcs*"
        )

    if len(pb_df) > 20:
        lines.append(f"\n_...dan {len(pb_df) - 20} item fast-moving lainnya._")

    lines.append(f"\n_Data dihasilkan otomatis via Sistem Analisa Pareto OMI Titan_")
    return "\n".join(lines)

def export_pb_excel(pb_df, metrics, output_path, period_label="Periode Ini", store_info=None, category_label="Semua Kategori"):
    """
    Mengekspor formulir cetak PB standar operasional toko OMI ke Excel (.xlsx).
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Formulir PB Toko"
    ws.views.sheetView[0].showGridLines = True

    store_name = store_info.get('storeName', 'OMI TITAN EKSEKUTIF MART') if store_info else 'OMI TITAN EKSEKUTIF MART'
    store_code = store_info.get('storeCode', 'O8BM') if store_info else 'O8BM'

    c_navy = "1B365D"
    c_border = "CBD5E1"
    c_zebra = "F8FAFC"

    border_thin = Border(
        left=Side(style='thin', color=c_border),
        right=Side(style='thin', color=c_border),
        top=Side(style='thin', color=c_border),
        bottom=Side(style='thin', color=c_border)
    )

    # 1. Header Judul
    ws["A1"] = f"FORMULIR PURCHASE BOOKING (PB) HARI JUMAT"
    ws["A1"].font = Font(name="Segoe UI", size=14, bold=True, color=c_navy)
    
    ws["A2"] = f"Toko: {store_name} ({store_code})  |  Periode: {period_label}  |  Kategori: {category_label}"
    ws["A2"].font = Font(name="Segoe UI", size=10, bold=True, color="475569")

    # 2. KPI Summary Banner
    summary_labels = [
        ("TOTAL ITEM PB", f"{metrics['total_kritis']} SKU", "0284C7"),
        ("HABIS / OOS", f"{metrics['total_oos']} SKU", "DC2626"),
        ("PARETO A KRITIS", f"{metrics['total_class_a_kritis']} SKU", "D97706"),
        ("TOTAL UNIT ORDER", f"{metrics['total_order_units']} Pcs", "059669"),
        ("ESTIMASI MODAL PB", f"Rp {int(metrics['total_estimasi_budget']):,}".replace(',', '.'), "1B365D")
    ]

    for col_idx, (title, val, color_hex) in enumerate(summary_labels, 1):
        cell_t = ws.cell(row=4, column=col_idx, value=title)
        cell_t.font = Font(name="Segoe UI", size=8, bold=True, color="64748B")
        cell_t.alignment = Alignment(horizontal="center")
        
        cell_v = ws.cell(row=5, column=col_idx, value=val)
        cell_v.font = Font(name="Segoe UI", size=11, bold=True, color=color_hex)
        cell_v.alignment = Alignment(horizontal="center")
        cell_v.fill = PatternFill(start_color="F1F5F9", fill_type="solid")
        cell_v.border = border_thin
        cell_t.border = border_thin

    # 3. Header Tabel
    headers = [
        "No.", "Kode PLU", "Deskripsi Barang", "Departemen", "Kelas", "Kategori", "Sisa Stok", 
        "PKM", "Terjual", "DOH (Hari)", "STR (%)", "Harga (Rp)", "Rekomendasi Order (Pcs)", 
        "Est. Biaya (Rp)", "Status", "Cek Fisik Rak", "Realisasi POS", "Paraf"
    ]
    
    header_row = 7
    for col_idx, h in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=col_idx, value=h)
        c.font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
        c.fill = PatternFill(start_color=c_navy, fill_type="solid")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border_thin
    ws.row_dimensions[header_row].height = 28

    # 4. Baris Data
    data_start = 8
    for i, r in pb_df.iterrows():
        curr_row = data_start + i
        bg_color = c_zebra if (i % 2 == 1) else "FFFFFF"
        row_fill = PatternFill(start_color=bg_color, fill_type="solid")

        ws.cell(row=curr_row, column=1, value=i + 1).alignment = Alignment(horizontal="center")
        ws.cell(row=curr_row, column=2, value=str(r['plu'])).alignment = Alignment(horizontal="center")
        ws.cell(row=curr_row, column=3, value=str(r['name'])).alignment = Alignment(horizontal="left")
        ws.cell(row=curr_row, column=4, value=str(r.get('retail_dept', 'Umum'))).alignment = Alignment(horizontal="center")
        
        # Kelas Pareto
        c_cls = ws.cell(row=curr_row, column=5, value=f"Kelas {r['pareto_class']}")
        c_cls.alignment = Alignment(horizontal="center")
        if r['pareto_class'] == 'A':
            c_cls.font = Font(name="Segoe UI", size=9, bold=True, color="B91C1C")
        elif r['pareto_class'] == 'B':
            c_cls.font = Font(name="Segoe UI", size=9, bold=True, color="B45309")
        else:
            c_cls.font = Font(name="Segoe UI", size=9, color="475569")

        # Kategori
        c_cat = ws.cell(row=curr_row, column=6, value="PLU 74 (Fresh)" if r['category_type'] == 'PLU_74' else "Reguler DC")
        c_cat.alignment = Alignment(horizontal="center")

        # Stok
        c_stk = ws.cell(row=curr_row, column=7, value=float(r['qty_stock']))
        c_stk.number_format = '#,##0'
        c_stk.alignment = Alignment(horizontal="right")
        if float(r['qty_stock']) <= 0:
            c_stk.font = Font(name="Segoe UI", size=9, bold=True, color="DC2626")

        ws.cell(row=curr_row, column=8, value=float(r['pkm'])).number_format = '#,##0'
        ws.cell(row=curr_row, column=9, value=float(r['qty_sold'])).number_format = '#,##0'
        
        # DOH
        c_doh = ws.cell(row=curr_row, column=10, value=float(r.get('doh_days', 0)))
        c_doh.number_format = '#,##0.0'
        c_doh.alignment = Alignment(horizontal="right")

        # STR %
        c_str = ws.cell(row=curr_row, column=11, value=float(r['str_pct']) / 100.0)
        c_str.number_format = '0.0%'
        c_str.alignment = Alignment(horizontal="right")
        c_str.font = Font(name="Segoe UI", size=9, bold=True, color="047857")

        # Harga
        ws.cell(row=curr_row, column=12, value=float(r['unit_price'])).number_format = 'Rp #,##0'

        # Rekomendasi Order
        c_order = ws.cell(row=curr_row, column=13, value=int(r['rekomendasi_order']))
        c_order.number_format = '#,##0'
        c_order.alignment = Alignment(horizontal="right")
        c_order.font = Font(name="Segoe UI", size=9, bold=True, color="047857")

        # Est Biaya
        ws.cell(row=curr_row, column=14, value=float(r['estimasi_biaya'])).number_format = 'Rp #,##0'

        # Status
        ws.cell(row=curr_row, column=15, value=str(r['status_urgensi'])).alignment = Alignment(horizontal="center")

        # Kolom Checklist Manual Kasir
        ws.cell(row=curr_row, column=16, value="[   ]").alignment = Alignment(horizontal="center")
        ws.cell(row=curr_row, column=17, value="")
        ws.cell(row=curr_row, column=18, value="")

        for c_idx in range(1, 19):
            cell = ws.cell(row=curr_row, column=c_idx)
            cell.border = border_thin
            if c_idx not in [5, 7, 11, 13]:
                cell.font = Font(name="Segoe UI", size=9)
            if c_idx > 15:
                cell.fill = PatternFill(start_color="FFFFFF", fill_type="solid")
            else:
                if (i % 2 == 1):
                    cell.fill = row_fill

    # Auto-fit Column Widths
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        if col[0].column in [1, 5, 6, 10, 11, 15, 16, 18]:
            ws.column_dimensions[col_letter].width = 13
        elif col[0].column in [2, 4]:
            ws.column_dimensions[col_letter].width = 15
        elif col[0].column == 3:
            ws.column_dimensions[col_letter].width = 32
        elif col[0].column in [7, 8, 9, 12, 13, 14, 17]:
            ws.column_dimensions[col_letter].width = 16
        else:
            ws.column_dimensions[col_letter].width = 14

    ws.freeze_panes = "A8"
    wb.save(output_path)
    return output_path
