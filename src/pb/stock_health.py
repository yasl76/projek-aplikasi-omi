import math
import re
import pandas as pd

from src.category_engine import detect_pack_size, is_perishable_modis_rack, is_ttn_item


def _extract_mtd_days(report_date) -> int:
    """
    Mengekstrak hari berjalan bulan (1..31) dari report_date LPP (format ISO 'YYYY-MM-DD' atau 'DD-MM-YYYY').
    Jika tidak tersedia, default 30 hari (bulan penuh).
    """
    if not report_date:
        return 30
    s = str(report_date).strip()
    m_iso = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
    if m_iso:
        day = int(m_iso.group(3))
        if 1 <= day <= 31:
            return day
    m_dmy = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})', s)
    if m_dmy:
        day = int(m_dmy.group(1))
        if 1 <= day <= 31:
            return day
    return 30


def _norm_plu_query_token(val: str) -> str:
    alnum = re.sub(r'[^0-9A-Za-z]', '', str(val or ''))
    if not alnum:
        return ''
    return alnum.lstrip('0') or '0'


def classify_retail_category(name: str, plu: str) -> str:
    """
    Mengklasifikasikan barang ke dalam departemen ritel modern OMI
    menggunakan pola kata kunci nama barang dan prefiks PLU.
    """
    n = str(name).upper().strip()
    p = str(plu).strip()

    # 1. Fresh / Roti / Konsinyasi (PLU awalan 74 atau kata kunci ROTI atau nama awalan TITAN)
    if is_ttn_item(p, n) or 'ROTI' in n or 'BREAD' in n:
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
    # 8 Standar Departemen Keys
    'GROSIR_74':     {'name': 'Grosir & Fresh Titan', 'min_str': 50.0, 'max_doh': 7.0,  'facing_min': 3, 'c_sold_min': 3, 'unit_pack': 1},
    'ROKOK':         {'name': 'Rokok & Tembakau',     'min_str': 55.0, 'max_doh': 10.0, 'facing_min': 5, 'c_sold_min': 5, 'unit_pack': 10},
    'MINUMAN':       {'name': 'Minuman Kemasan',      'min_str': 50.0, 'max_doh': 12.0, 'facing_min': 6, 'c_sold_min': 4, 'unit_pack': 24},
    'HOME_CARE':     {'name': 'Kebersihan Rumah',     'min_str': 30.0, 'max_doh': 16.0, 'facing_min': 3, 'c_sold_min': 3, 'unit_pack': 1},
}


def classify_velocity_tier(dsv: float, pareto_class: str = 'C', lead_time: float = 3.0, pb_settings=None):
    """
    Klasifikasi Dual-Axis (Omzet Pareto x Kecepatan Qty/Hari — ambil tier tertinggi):
      - Tier 1 SUPER_FAST : dsv >= 3.0 pcs/hr (>= 90/bln) ATAU Kelas A -> SS 5.0 hr, Target 15.0 hr, Batas Berlebih 30 hr
      - Tier 2 FAST_QTY   : 1.0 <= dsv < 3.0 pcs/hr (30-89/bln) ATAU Kelas B -> SS 3.0 hr, Target 12.0 hr, Batas Berlebih 35 hr
      - Tier 3 REGULAR    : dsv < 1.0 pcs/hr (< 30/bln) DAN Kelas C -> SS 1.5 hr, Target 9.0 hr, Batas Berlebih 45 hr
    Mendukung penyesuaian parameter hari dari pb_settings pemilik toko.
    """
    cfg = pb_settings if isinstance(pb_settings, dict) else {}
    cls = str(pareto_class or 'C').strip().upper()
    d = max(0.0, float(dsv or 0.0))
    if d >= 3.0 or cls == 'A':
        ss_d = float(cfg.get('buffer_days_super_fast', 5.0) or 5.0)
        tgt_d = float(cfg.get('target_days_super_fast', 15.0) or 15.0)
        return 'SUPER_FAST', 'Super Fast', ss_d, max(tgt_d, ss_d + 2.0), 30.0
    if d >= 1.0 or cls == 'B':
        ss_d = float(cfg.get('buffer_days_fast', 3.0) or 3.0)
        tgt_d = float(cfg.get('target_days_fast', 12.0) or 12.0)
        return 'FAST_QTY', 'Fast Qty', ss_d, max(tgt_d, ss_d + 2.0), 35.0
    ss_d = float(cfg.get('buffer_days_regular', 1.5) or 1.5)
    tgt_d = float(cfg.get('target_days_regular', 9.0) or 9.0)
    return 'REGULAR', 'Reguler', ss_d, max(tgt_d, ss_d + 2.0), 45.0


def calculate_stock_health(row, threshold_val=10.0, is_stock_only=False, pb_settings=None):
    """
    Menghitung Safety Stock, Min Stock (ROP), Max Stock, dan Zona Kesehatan Stok (5 Zona)
    berbasis Dual-Axis (Omzet Pareto x Kecepatan Qty/Hari) + Proteksi Anti-Expired & Anti-Minus:
    1. OOS (🔴 Habis Total): qty_stock <= 0
    2. KRITIS (🟠 Dibawah Safety Stock): 0 < qty_stock <= safety_stock
    3. REORDER (🟡 Mendekati Min Stock / ROP): safety_stock < qty_stock <= min_stock
    4. OPTIMAL (🟢 Stok Sehat / Optimal): min_stock < qty_stock <= max_stock
    5. OVERLOAD (🟣 Kelebihan Stok / Modal Tertahan): Stok melimpah melebihi batas ideal & kemasan karton
    """
    stk = float(row.get('qty_stock', 0.0) or 0.0)
    pkm = float(row.get('pkm', 0.0) or 0.0)
    sold = float(row.get('qty_sold', 0.0) or 0.0)
    cls = str(row.get('pareto_class', 'C')).upper()
    cat = row.get('category_key', row.get('category_code', 'GENERAL'))
    cfg = CATEGORY_CONFIG.get(cat, CATEGORY_CONFIG['GENERAL'])
    facing_min = int(cfg.get('facing_min', 3))
    lead_time = 1.0 if str(row.get('category_type', '')).startswith('PLU_74') else 3.0

    # Override min/max pajangan per barang (opsional dari pb_sku_rules)
    raw_min_disp = row.get('min_display_override', None)
    raw_max_disp = row.get('max_display_override', None)
    min_display = int(raw_min_disp) if (raw_min_disp is not None and not pd.isna(raw_min_disp) and int(raw_min_disp) > 0) else facing_min
    max_display = int(raw_max_disp) if (raw_max_disp is not None and not pd.isna(raw_max_disp) and int(raw_max_disp) > 0) else None

    is_perishable = (
        cat in ('FRESH_BAKERY', 'GROSIR_74')
        or is_perishable_modis_rack(row.get('modis_racks'), row.get('nama_modis', ''))
    )

    raw_eff_dsv = row.get('effective_dsv', None)
    if raw_eff_dsv is not None and not pd.isna(raw_eff_dsv):
        dsv = max(0.0, float(raw_eff_dsv))
    else:
        dsv = sold / 30.0 if sold > 0 else 0.0

    # 1. Dual-Axis Velocity Tier (Omzet Pareto x Kecepatan Qty/Hari)
    tier, _, ss_days, target_days, ov_doh_limit = classify_velocity_tier(
        dsv, cls, lead_time=lead_time, pb_settings=pb_settings
    )
    raw_pack_ov = row.get('pack_size_override', None)
    if raw_pack_ov is not None and not pd.isna(raw_pack_ov) and int(raw_pack_ov) > 0:
        pack_size = int(raw_pack_ov)
    else:
        pack_size, _ = detect_pack_size(row.get('name', ''), cat)

    if dsv > 0:
        safety_stock = max(1, math.ceil(dsv * ss_days))
        min_stock = max(safety_stock, min_display, math.ceil(dsv * (lead_time + ss_days)))
        target_units = max(min_stock + 1, math.ceil(dsv * target_days))

        # Anti-Expired Perishable Cap: barang mudah basi dibatasi keras maksimal 7 hari jual
        if is_perishable:
            perishable_cap = max(min_display, math.ceil(dsv * 7.0))
            safety_stock = min(safety_stock, max(1, math.ceil(dsv * 2.0)))
            min_stock = min(min_stock, max(min_display, math.ceil(dsv * 4.0)))
            target_units = min(target_units, perishable_cap)
            max_stock = max(min_stock, target_units)
        else:
            # Penjaga PKM Cerdas: hormati PKM POS hanya bila wajar (<= 2x target kebutuhan)
            pkm_reasonable = (pkm > 0 and pkm <= max(target_units * 2.0, min_display * 3))
            max_stock = max(target_units, int(pkm)) if pkm_reasonable else target_units
            # Anti-Expired max_display: barang lambat (dsv * target_days < max_display) TIDAK dipaksa naik ke max_display
            if max_display is not None:
                slow_cap = min(max_display, max(min_display, math.ceil(dsv * target_days)))
                if (dsv * target_days) < max_display:
                    max_stock = min(max_stock, max(min_stock, slow_cap))
    else:
        safety_stock = 1
        min_stock = max(1, min_display, int(math.ceil(pkm * 0.5)) if pkm > 0 else 0)
        target_units = max(min_display * 2, 5)
        max_stock = int(pkm) if pkm > 0 else target_units
        if max_display is not None:
            max_stock = min(max_stock, max(min_stock, max_display))

    min_stock = max(safety_stock, min_stock)
    max_stock = max(min_stock, max_stock)

    if 'doh_days' in row and row['doh_days'] is not None and not pd.isna(row['doh_days']):
        doh = float(row['doh_days'])
    else:
        if stk <= 0:
            doh = 0.0
        elif dsv > 0:
            doh = stk / dsv
        else:
            doh = 999.0

    # 2. Evaluasi 5 Zona Kesehatan Stok (Anti false-overload pada kemasan karton / barang fast-moving)
    min_ov_qty = max(max_stock, pack_size if pack_size > 1 else min_display * 2)
    is_overload = False
    if not is_stock_only:
        if dsv > 0:
            if stk > max(min_ov_qty, math.ceil(max_stock * 1.4)) and doh >= ov_doh_limit:
                is_overload = True
            elif doh >= 60.0 and stk > min_ov_qty:
                is_overload = True
        else:
            if pkm > 0 and stk > max(1.5 * pkm, min_ov_qty):
                is_overload = True
    else:
        # Pada sesi laporan stok murni (tanpa angka penjualan), overload jika melebihi 150% PKM
        if pkm > 0 and stk > 1.5 * pkm:
            is_overload = True

    if stk <= 0:
        zone = "OOS"
        zone_label = "🔴 HABIS (OOS)"
        zone_desc = "Stok kosong total di rak (Kehilangan potensi omset)"
    elif is_overload:
        zone = "OVERLOAD"
        zone_label = "🟣 OVERLOAD (Modal Tertahan)"
        zone_desc = "Stok melimpah melebihi batas (STOP ORDER - Dana kas tertahan)"
    elif stk <= safety_stock:
        zone = "KRITIS"
        zone_label = "🟠 KRITIS (< Safety Stock)"
        zone_desc = "Stok di bawah batas aman akhir pekan (Risiko rak kosong)"
    elif stk <= min_stock or (pkm > 0 and stk < pkm and (is_stock_only or dsv <= 0 or doh < target_days)):
        zone = "REORDER"
        zone_label = "🟡 REORDER (< Min Stock)"
        zone_desc = "Mendekati Reorder Point (Perlu dipesan hari Jumat)"
    else:
        zone = "OPTIMAL"
        zone_label = "🟢 OPTIMAL (Stok Sehat)"
        zone_desc = "Stok berada di rentang ideal (Aman hingga kiriman berikutnya)"

    return safety_stock, min_stock, max_stock, zone, zone_label, zone_desc


def _build_order_reason_text(row) -> str:
    """Menyusun penjelasan 1-2 kalimat bahasa sehari-hari untuk popover 'Kenapa segini?'."""
    origin = str(row.get('source_origin', 'DIRECT') or 'DIRECT').upper()
    stk = float(row.get('qty_stock', 0.0) or 0.0)
    dsv = float(row.get('effective_dsv', 0.0) or 0.0)
    order_qty = int(row.get('rekomendasi_order', 0) or 0)
    min_s = int(row.get('min_stock', 0) or 0)
    max_s = int(row.get('max_stock', 0) or 0)
    tgt_d = float(row.get('target_days', 9.0) or 9.0)
    doh = float(row.get('doh_days', 0.0) or 0.0)
    pack_sz = int(row.get('pack_size', 1) or 1)
    pack_unit = str(row.get('pack_unit', 'dus') or 'dus')
    is_minus = bool(row.get('needs_physical_check', stk < 0))
    is_spike = bool(row.get('is_outlier_spike', False))
    is_cross_oos = bool(row.get('is_cross_month_oos', False))
    status_s = str(row.get('status_sederhana', 'Aman') or 'Aman')

    dsv_str = f"{dsv:.1f}".replace('.', ',')
    stk_str = f"{int(stk)}" if float(stk).is_integer() else f"{stk:.1f}".replace('.', ',')

    if origin == 'PARETO_ONLY':
        return "Barang ini laku di catatan Pareto bulanan tapi belum muncul di LPP terbaru. Cek fisik di rak dulu sebelum pesan."

    notes = []
    if is_minus:
        notes.append(f"Stok tercatat minus ({stk_str} pcs) — cek fisik rak / BPB dulu (dihitung dari stok 0 agar tidak dobel pesan).")
    elif stk <= 0:
        notes.append("Stok di rak sedang habis (0 pcs).")
    elif status_s == 'Berlebih':
        doh_txt = f"±{int(round(doh))} hari" if doh < 900 else "sangat lama"
        return f"Stok masih banyak ({stk_str} pcs, cukup untuk {doh_txt}). Tunda pesan dulu supaya modal tidak tertahan."
    elif status_s == 'Aman' and order_qty <= 0:
        doh_txt = f"±{int(round(doh))} hari" if (dsv > 0 and doh < 900) else "cukup lama"
        return f"Stok tersisa {stk_str} pcs masih aman untuk {doh_txt} (di atas batas min. {min_s} pcs), belum perlu pesan."
    else:
        notes.append(f"Stok sisa {stk_str} pcs (sudah di bawah batas aman {min_s} pcs).")

    if dsv > 0:
        tgt_int = int(round(tgt_d))
        pack_note = ""
        if pack_sz > 1 and order_qty >= pack_sz * 0.5:
            approx = f"{order_qty / pack_sz:.1f}".replace('.', ',').replace(',0', '')
            pack_note = f" (≈ {approx} {pack_unit} isi {pack_sz})"
        notes.append(f"Laku rata-rata {dsv_str} pcs/hari → disarankan pesan {order_qty} pcs{pack_note} agar stok aman ±{tgt_int} hari (target {max_s} pcs).")
    elif order_qty > 0:
        notes.append(f"Disarankan pesan {order_qty} pcs untuk menjaga pajangan tetap terisi (target {max_s} pcs).")
    else:
        notes.append("Belum ada penjualan aktif terbaru sehingga disarankan 0 pcs.")

    if is_cross_oos:
        notes.append("Catatan: stok habis lintas bulan, perhitungan mengacu rata-rata Pareto.")
    if is_spike:
        notes.append("Catatan: ada lonjakan borongan bulan lalu, angka otomatis diratakan agar tidak kelebihan order.")

    return " ".join(notes)


def evaluate_class_aware_stock_qualification(row, is_stock_only=False):
    """
    Evaluasi Kualifikasi Stok Berbasis Kelas Pareto (Class-Aware Qualification Matrix):
    Sesuai PRD Keputusan 5 & Bagian 8:
    1. Kelas A (Vital 80% Omset Toko):
       - Availability Maksimal & Toleransi Nol Stockout.
       - Stok <= 0 -> OOS (🔴 OOS Darurat)
       - Stok <= Safety Stock -> CRITICAL (🟠 Kritis < Safety)
       - Overload -> OVERLOAD (⚠️ Kapasitas Berlebih)
       - Stok > Safety Stock -> OPTIMAL (🟢 Ready Vital)
    2. Kelas B (Penopang 15% Omset Toko):
       - Kestabilan Aliran Pemesanan Rutin.
       - Stok <= 0 -> OOS (🔴 Habis)
       - Overload -> OVERLOAD (🟣 Overload Modal)
       - Stok <= Min Stock -> REORDER (🟡 Reorder)
       - Stok > Min Stock -> OPTIMAL (🟢 Sehat)
    3. Kelas C (Slow Moving 5% Omset Toko):
       - Efisiensi Kas Toko & Pencegahan Dead Stock.
       - Overload -> OVERLOAD (🟣 Overload Kas Mandek / STOP ORDER)
       - Stok <= 0 & Penjualan <= 0 -> IGNORE (⚪ Slow Moving Alami)
       - Stok <= 0 & Penjualan > 0 -> REORDER (⚪ Restock Selektif)
       - Stok > 0 -> OPTIMAL (🟢 Ramping Optimal)
    """
    safety_stock, min_stock, max_stock, base_zone, _, _ = calculate_stock_health(row, is_stock_only=is_stock_only)

    stk = float(row.get('qty_stock', 0.0) or 0.0)
    sold = float(row.get('qty_sold', 0.0) or 0.0)
    price = float(row.get('unit_price', 0.0) or 0.0)
    cls = str(row.get('pareto_class', 'C')).upper().strip()
    is_overload = (base_zone == 'OVERLOAD')

    lost_sales_amount = 0.0

    if cls == 'A':
        if stk <= 0:
            qual_status = 'OOS'
            status_label = '🔴 OOS Darurat'
            status_desc = 'Stok kosong total - Lost sales akhir pekan fatal'
            deficit = max(1.0, float(safety_stock))
            lost_sales_amount = deficit * price if price > 0 else 0.0
        elif stk <= safety_stock:
            qual_status = 'CRITICAL'
            status_label = '🟠 Kritis < Safety'
            status_desc = 'Di bawah Safety Stock - Risiko tinggi rak kosong'
            deficit = max(1.0, float(safety_stock - stk))
            lost_sales_amount = deficit * price if price > 0 else 0.0
        elif is_overload:
            qual_status = 'OVERLOAD'
            status_label = '⚠️ Kapasitas Berlebih'
            status_desc = 'Stok melebihi kapasitas pajangan rak'
        else:
            qual_status = 'OPTIMAL'
            status_label = '🟢 Ready Vital'
            status_desc = 'Ketersediaan rak terisi optimal & buffer aman'
    elif cls == 'B':
        if stk <= 0:
            qual_status = 'OOS'
            status_label = '🔴 Habis'
            status_desc = 'Stok habis, segera restock'
        elif is_overload:
            qual_status = 'OVERLOAD'
            status_label = '🟣 Overload Modal'
            status_desc = 'Stok melimpah, tunda pemesanan (Modal tertahan)'
        elif stk <= min_stock:
            qual_status = 'REORDER'
            status_label = '🟡 Reorder'
            status_desc = 'Mendekati Reorder Point, perlu dipesan Jumat'
        else:
            qual_status = 'OPTIMAL'
            status_label = '🟢 Sehat'
            status_desc = 'Stok berada di rentang normal'
    else:  # Kelas C
        if is_overload:
            qual_status = 'OVERLOAD'
            status_label = '🟣 Overload Kas Mandek'
            status_desc = 'STOP ORDER - Modal tertahan / Dead stock'
        elif stk <= 0 and sold <= 0:
            qual_status = 'IGNORE'
            status_label = '⚪ Slow Moving Alami'
            status_desc = 'Tanpa penjualan, tidak perlu restock'
        elif stk <= 0 and sold > 0:
            qual_status = 'REORDER'
            status_label = '⚪ Restock Selektif'
            status_desc = 'Pesan secukupnya hanya jika pajangan kosong'
        else:
            qual_status = 'OPTIMAL'
            status_label = '🟢 Ramping Optimal'
            status_desc = 'Kuantitas minim dan perputaran modal ramping'

    notes = ""
    if qual_status in ('OOS', 'CRITICAL') and cls == 'A':
        notes = "LOST SALES ALERT"
    elif qual_status == 'OVERLOAD' and cls == 'C':
        notes = "STOP ORDER"
    elif qual_status == 'REORDER':
        notes = "RESTOCK JUMAT"

    return {
        'safety_stock': float(safety_stock),
        'min_stock': float(min_stock),
        'max_stock': float(max_stock),
        'target_min_max_label': f"{int(min_stock)} - {int(max_stock)}",
        'qualification_status': qual_status,
        'status_label': status_label,
        'status_desc': status_desc,
        'lost_sales_amount': round(lost_sales_amount, 2),
        'notes': notes
    }
