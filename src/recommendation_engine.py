"""
Smart Business Recommendation Engine
Analyzes sales trend direction (Jan to Dec), velocity, stock coverage, 
Pareto class transitions (e.g. B -> A upgrade, A -> B downgrade), and produces actionable procurement advice.
"""

def normalize_pareto_class(cls_str):
    """Normalizes any pareto class string into 'A', 'B', or 'C'."""
    if not cls_str:
        return 'C'
    cls_clean = str(cls_str).upper().replace('KELAS', '').strip()
    if 'A' in cls_clean:
        return 'A'
    elif 'B' in cls_clean:
        return 'B'
    elif 'C' in cls_clean:
        return 'C'
    return 'C'

CLASS_RANKS = {'A': 1, 'B': 2, 'C': 3}

def generate_trend_recommendation(yearly_trend, current_item_data=None):
    """
    Analyzes the 12-month trend array and generates actionable restock & business recommendation,
    including detection of Pareto class transitions (upgrades/downgrades).
    
    Args:
        yearly_trend: list of 12 dicts for Jan..Dec
        current_item_data: dict or Series with current item status (stock, pareto_class, pkm, etc.)
        
    Returns:
        dict: {
            'direction': str ('UP', 'DOWN', 'STABLE', 'VOLATILE', 'SINGLE', 'EMPTY'),
            'badge_text': str,
            'badge_color': str,
            'growth_pct': float or None,
            'stock_coverage_days': float or None,
            'headline': str,
            'action_advice': list of str,
            'class_transition': str or None ('UPGRADE', 'DOWNGRADE', 'STABLE', None),
            'prev_class': str or None,
            'curr_class': str or None
        }
    """
    # Extract only months with real data
    active_months = [m for m in yearly_trend if m.get('has_data')]
    
    if not active_months:
        empty_advice = ['Silakan unggah laporan penjualan bulanan untuk memulai analisis tren.']
        return {
            'direction': 'EMPTY',
            'trend_type': 'EMPTY',
            'badge_text': '⚪ BELUM ADA DATA',
            'badge_color': '#6B7280',
            'growth_pct': None,
            'stock_coverage_days': None,
            'headline': 'Menunggu Data Penjualan',
            'action': empty_advice[0],
            'action_advice': empty_advice,
            'class_transition': None,
            'prev_class': None,
            'curr_class': None
        }
        
    # Get latest active month info
    latest_month = active_months[-1]
    qty_sold = float(latest_month.get('qty_sold', 0.0) or 0.0)
    sales_amount = float(latest_month.get('sales_amount', 0.0) or 0.0)
    qty_stock = float(latest_month.get('qty_stock', 0.0) or 0.0)
    pareto_class = normalize_pareto_class(latest_month.get('pareto_class', 'C'))
    pkm = float(latest_month.get('pkm', 0.0) or 0.0)

    # Incorporate current_item_data if supplied
    if current_item_data is not None and (not hasattr(current_item_data, 'empty') or not current_item_data.empty):
        try:
            if 'qty_stock' in current_item_data and current_item_data['qty_stock'] is not None:
                if latest_month.get('qty_stock') is None:
                    qty_stock = float(current_item_data['qty_stock'])
            # Only use current_item_data pareto_class if latest_month doesn't have an authentic class
            if (not latest_month.get('pareto_class') or latest_month.get('pareto_class') == '-') and 'pareto_class' in current_item_data and current_item_data['pareto_class']:
                pareto_class = normalize_pareto_class(current_item_data['pareto_class'])
        except Exception:
            pass
    
    # Calculate daily burn rate (assuming 30 days per month) and stock coverage days
    daily_burn_rate = qty_sold / 30.0 if qty_sold > 0 else 0.0
    if qty_stock <= 0:
        coverage_days = 0.0
    elif daily_burn_rate > 0:
        coverage_days = max(0.0, qty_stock / daily_burn_rate)
    else:
        coverage_days = 999.0
        
    # Scenario 1: Only 1 month data available
    if len(active_months) == 1:
        direction = 'SINGLE'
        badge_text = f"DATA AKTIF ({latest_month['month_name']})"
        badge_color = '#3B82F6'
        
        advice = []
        if qty_stock <= 0:
            badge_color = '#EF4444'
            headline = f"STOK HABIS TOTAL (0 Pcs) - KELAS {pareto_class}"
            advice.append(f"Barang saat ini HABIS (0 Pcs). Penjualan bulan {latest_month['month_name']} mencapai {qty_sold:.0f} Pcs.")
            if pareto_class == 'A':
                advice.append("PRIORITAS UTAMA: Barang ini Kelas A (penyumbang 80% omset toko). Lakukan Purchase Order (PO) darurat hari ini untuk mencegah kerugian omset.")
            else:
                advice.append(f"Buat pesanan restock ulang sesuai estimasi kebutuhan bulanan ({qty_sold:.0f} Pcs).")
        elif qty_sold <= 0 and qty_stock > 0:
            badge_color = '#F59E0B'
            headline = f"DEAD STOCK: Tidak Ada Penjualan (Stok: {qty_stock:,.0f} Pcs)".replace(",", ".")
            advice.append(f"Tidak ada transaksi penjualan pada bulan {latest_month['month_name']}, sementara sisa stok mengendap {qty_stock:,.0f} Pcs.".replace(",", "."))
            advice.append("Prioritaskan strategi clearance atau promo bundling untuk mencairkan modal kerja toko dan cek tanggal kadaluarsa.")
        elif coverage_days < 7:
            badge_color = '#EF4444'
            headline = f"STOK KRITIS: Hanya Cukup Untuk ±{coverage_days:.0f} Hari!"
            advice.append(f"Sisa stok {qty_stock:.0f} Pcs diprediksi habis dalam waktu kurang dari seminggu (laju jual: {daily_burn_rate:.1f} pcs/hari).")
            if pareto_class == 'A':
                advice.append("Segera terbitkan PO restock minimal sebesar PKM atau 2-3 minggu penjualan.")
            else:
                advice.append("Jadwalkan restock reguler sebelum stok menyentuh angka 0.")
        elif coverage_days > 60:
            badge_color = '#F59E0B'
            headline = f"WASPADA OVERSTOCK: Stok Cukup Untuk ±{coverage_days:.0f} Hari"
            advice.append(f"Sisa stok ({qty_stock:.0f} Pcs) jauh melampaui penjualan bulanan ({qty_sold:.0f} Pcs).")
            advice.append("Tunda pengadaan baru sementara waktu untuk membebaskan modal kerja dan cek tanggal kadaluarsa.")
        else:
            headline = f"Stok Ideal: Ketahanan ±{coverage_days:.0f} Hari (Kelas {pareto_class})"
            advice.append(f"Rasio stok ({qty_stock:.0f} pcs) dan penjualan ({qty_sold:.0f} pcs) seimbang.")
            advice.append("Pertahankan pemesanan berkala sesuai Pola Kebutuhan Maksimum (PKM).")
            
        advice.append("Upload laporan bulan lain untuk mengaktifkan grafik garis tren multi-bulan otomatis.")
        
        action_str = " ".join(advice) if isinstance(advice, list) else str(advice)
        return {
            'direction': direction,
            'trend_type': direction,
            'badge_text': badge_text,
            'badge_color': badge_color,
            'growth_pct': None,
            'stock_coverage_days': coverage_days,
            'headline': headline,
            'action': action_str,
            'action_advice': advice,
            'class_transition': None,
            'prev_class': pareto_class,
            'curr_class': pareto_class
        }
        
    # Scenario 2: Multi-month data available -> Calculate Trend Velocity, Direction & Pareto Transitions
    first_month = active_months[0]
    prev_month = active_months[-2]
    
    prev_qty = float(prev_month.get('qty_sold', 0.0) or 0.0)
    prev_sales = float(prev_month.get('sales_amount', 0.0) or 0.0)
    curr_qty = qty_sold
    curr_sales = sales_amount
    
    prev_cls = normalize_pareto_class(prev_month.get('pareto_class', 'C'))
    curr_cls = pareto_class
    
    prev_rank = CLASS_RANKS.get(prev_cls, 3)
    curr_rank = CLASS_RANKS.get(curr_cls, 3)
    
    if prev_qty > 0:
        growth_pct = ((curr_qty - prev_qty) / prev_qty) * 100.0
    elif curr_qty > 0:
        growth_pct = 100.0
    else:
        growth_pct = 0.0

    history_str = " ➔ ".join([f"{m['month_name']}[{normalize_pareto_class(m.get('pareto_class'))}]" for m in active_months])

    # -------------------------------------------------------------
    # Case A: PARETO CLASS UPGRADE (e.g. B -> A, C -> B, C -> A)
    # -------------------------------------------------------------
    if curr_rank < prev_rank:
        class_transition = 'UPGRADE'
        direction = 'UP'
        badge_text = f"🚀 PRODUK NAIK KELAS ({prev_cls} -> {curr_cls})"
        badge_color = '#10B981'  # Emerald Green
        headline = f"🚀 PRODUK NAIK KELAS ({prev_cls} -> {curr_cls}): Lonjakan Performa di Bulan {latest_month['month_name']}"
        
        growth_text = f"bertumbuh {growth_pct:+.1f}%" if growth_pct >= 0 else f"perubahan {growth_pct:+.1f}%"
        advice = [
            f"📈 Peningkatan Kategori: Barang berhasil naik peringkat dari Kelas {prev_cls} ke Kelas {curr_cls} dengan penjualan {curr_qty:,.0f} Pcs (Rp {curr_sales:,.0f}), {growth_text} dari bulan {prev_month['month_name']}.",
            "🛒 Penambahan Kuota Display: Perluas ruang pajang (shelf space / facing display) di rak utama toko untuk memaksimalkan visibilitas produk dan menangkap lonjakan minat pembeli.",
            "🚨 Pencegahan Kehabisan Stok: Lakukan penambahan kuota safety stock sebesar 20-30% dan tinjau ulang Pola Kebutuhan Maksimum (PKM) agar pasokan tidak terputus di tengah tingginya perputaran barang."
        ]
        
        if qty_stock <= 0:
            advice.append("⚠️ PERINGATAN DARURAT: Stok saat ini 0 Pcs! Segera terbitkan Purchase Order (PO) darurat hari ini agar lonjakan omset tidak hilang.")
        elif coverage_days < 14:
            advice.append(f"⚠️ RISIKO STOCKOUT TINGGI: Sisa stok saat ini ({qty_stock:,.0f} Pcs) hanya cukup untuk ±{coverage_days:.0f} hari. Percepat jadwal pengiriman barang berikutnya.")
        else:
            advice.append(f"📦 Ketahanan stok fisik saat ini: ±{coverage_days:.0f} hari ({qty_stock:,.0f} Pcs tersisa).")
            
        if curr_cls == 'A':
            advice.append("⭐ Prioritas Vital: Produk kini resmi menjadi KELAS A (penyumbang 80% omset toko). Berikan pengawasan stok harian.")
            
        advice.append(f"📊 Riwayat Performa Kelas: {history_str}")

    # -------------------------------------------------------------
    # Case B: PARETO CLASS DOWNGRADE (e.g. A -> B, B -> C, A -> C)
    # -------------------------------------------------------------
    elif curr_rank > prev_rank:
        class_transition = 'DOWNGRADE'
        direction = 'DOWN'
        badge_text = f"⚠️ PRODUK TURUN KELAS ({prev_cls} -> {curr_cls})"
        badge_color = '#EF4444'  # Red
        headline = f"⚠️ PRODUK TURUN KELAS ({prev_cls} -> {curr_cls}): Evaluasi Penurunan Performa di Bulan {latest_month['month_name']}"
        
        advice = [
            f"📉 Penurunan Kategori: Kontribusi omset produk turun dari Kelas {prev_cls} ke Kelas {curr_cls} (penjualan: {curr_qty:,.0f} Pcs vs {prev_qty:,.0f} Pcs di bulan {prev_month['month_name']}, perubahan {growth_pct:+.1f}%).",
            "🔍 Evaluasi Kendala Produk: Lakukan audit toko untuk memastikan apakah penurunan dipicu oleh kekosongan stok di rak (Out-of-Stock), posisi display yang tersembunyi, atau kenaikan harga jual.",
            "📦 Rasionalisasi Pengadaan: Sesuaikan kuantitas restock berikutnya ke level realistis agar modal kerja toko tidak mengendap pada barang yang perputarannya melambat."
        ]
        
        if qty_stock <= 0:
            advice.append("⚠️ PERINGATAN OUT-OF-STOCK: Sisa stok saat ini KOSONG (0 Pcs). Penurunan kelas sangat mungkin dipicu oleh hilangnya omset akibat barang kosong di rak (Lost Sales). Segera restock untuk memulihkan performa.")
        elif daily_burn_rate <= 0 and qty_stock > 0:
            advice.append(f"⚠️ WASPADA DEAD STOCK: Sisa stok ({qty_stock:,.0f} Pcs) tidak bergerak (0 penjualan di bulan {latest_month['month_name']}). Tunda order baru dan buat strategi promosi bundling.".replace(",", "."))
        elif coverage_days > 45:
            advice.append(f"⚠️ WASPADA OVERSTOCK / DEAD STOCK: Sisa stok ({qty_stock:,.0f} Pcs) cukup untuk ±{coverage_days:.0f} hari. Tunda order baru dan buat strategi promosi bundling.".replace(",", "."))
        else:
            advice.append(f"📦 Ketahanan stok saat ini: ±{coverage_days:.0f} hari ({qty_stock:,.0f} Pcs tersisa).".replace(",", "."))
            
        advice.append(f"📊 Riwayat Performa Kelas: {history_str}")

    # -------------------------------------------------------------
    # Case C: PARETO CLASS STABLE (Same class between periods)
    # -------------------------------------------------------------
    else:
        class_transition = 'STABLE'
        if growth_pct > 15.0:
            direction = 'UP'
            badge_text = f"🟢 TREN NAIK (+{growth_pct:.1f}%)"
            badge_color = '#10B981'
            headline = f"📈 Permintaan Meningkat Signifikan di Bulan {latest_month['month_name']}"
            if qty_stock <= 0:
                stock_desc = "Status stok fisik saat ini: KOSONG (0 pcs)."
            elif daily_burn_rate <= 0:
                stock_desc = f"Status stok fisik saat ini: {qty_stock:.0f} pcs mengendap (0 penjualan)."
            else:
                stock_desc = f"Ketahanan stok fisik saat ini: ±{coverage_days:.0f} hari ({qty_stock:.0f} pcs tersisa)."
            advice = [
                f"Penjualan melonjak sebesar +{growth_pct:.1f}% dari bulan {prev_month['month_name']} ({prev_qty:.0f} pcs -> {curr_qty:.0f} pcs).",
                stock_desc
            ]
            if qty_stock <= 0:
                advice.append(f"🚨 PERINGATAN STOK HABIS: Stok saat ini KOSONG ({qty_stock:.0f} Pcs). Segera jadwalkan PO darurat agar tren positif tidak terhenti.")
            elif coverage_days < 14:
                advice.append("🚨 RISIKO STOCKOUT: Dengan tren naik ini, stok berisiko habis lebih cepat. Naikkan safety stock sebesar 20-30% pada PO berikutnya.")
            else:
                advice.append("Antisipasi tren positif berkelanjutan dengan menjaga ketersediaan stok di atas rata-rata bulanan.")
                
        elif growth_pct < -15.0:
            direction = 'DOWN'
            badge_text = f"🔴 TREN MENURUN ({growth_pct:.1f}%)"
            badge_color = '#EF4444'
            headline = f"📉 Penjualan Mengalami Penurunan di Bulan {latest_month['month_name']}"
            if qty_stock <= 0:
                stock_desc = "Sisa stok saat ini: KOSONG (0 pcs)."
            elif daily_burn_rate <= 0:
                stock_desc = f"Sisa stok saat ini: {qty_stock:.0f} pcs mengendap tanpa penjualan."
            else:
                stock_desc = f"Sisa stok saat ini: {qty_stock:.0f} pcs (Cukup untuk ±{coverage_days:.0f} hari pada laju saat ini)."
            advice = [
                f"Penjualan merosot sebesar {growth_pct:.1f}% dibanding bulan {prev_month['month_name']} ({prev_qty:.0f} pcs ➔ {curr_qty:.0f} pcs).",
                stock_desc
            ]
            if qty_stock <= 0:
                advice.append(f"⚠️ PERINGATAN OUT-OF-STOCK: Stok saat ini HABIS ({qty_stock:.0f} Pcs). Penurunan penjualan kemungkinan besar diakibatkan oleh kekosongan barang di toko.")
            elif coverage_days > 45:
                advice.append("⚠️ WASPADA PENUMPUKAN STOK (DEAD STOCK): Kurangi volume pesanan restock dan prioritaskan penjualan stok yang ada.")
                advice.append("Lakukan evaluasi: apakah ada pergantian ke produk substitusi atau perlu promo bundling.")
            else:
                advice.append("Sesuaikan kuantitas pemesanan berikutnya ke level yang lebih realistis mengikuti penurunan permintaan.")
                
        else:
            direction = 'STABLE'
            sign = "+" if growth_pct > 0 else ""
            badge_text = f"🔵 TREN STABIL ({sign}{growth_pct:.1f}%)"
            badge_color = '#3B82F6'
            headline = "⚖️ Performa Penjualan Stabil & Konsisten"
            if qty_stock <= 0:
                stock_desc = "Status stok saat ini: KOSONG (0 pcs)."
            elif daily_burn_rate <= 0:
                stock_desc = f"Status stok saat ini: {qty_stock:.0f} pcs (Barang tidak bergerak / 0 penjualan)."
            else:
                stock_desc = f"Ketahanan stok saat ini: ±{coverage_days:.0f} hari ({qty_stock:.0f} pcs)."
            advice = [
                f"Penjualan relatif stabil di kisaran {curr_qty:.0f} pcs per bulan ({sign}{growth_pct:.1f}% MoM).",
                stock_desc
            ]
            if qty_stock <= 0:
                advice.append(f"🚨 PERINGATAN: Stok saat ini KOSONG ({qty_stock:.0f} Pcs). Lakukan restock segera agar barang tetap tersedia.")
            elif daily_burn_rate <= 0:
                advice.append("⚠️ Evaluasi Barang Tidak Bergerak: Tidak ada penjualan pada periode ini. Tunda pengadaan tambahan.")
            else:
                advice.append("Lakukan restock rutin sesuai jadwal standar tanpa perlu perubahan drastis pada kuantitas pengadaan.")
            
        if curr_cls == 'A':
            advice.append("⭐ Catatan: Produk ini merupakan KELAS A (penyumbang omset vital toko). Berikan pengawasan stok harian.")

    action_str = " ".join(advice) if isinstance(advice, list) else str(advice)
    return {
        'direction': direction,
        'trend_type': direction,
        'badge_text': badge_text,
        'badge_color': badge_color,
        'growth_pct': growth_pct,
        'stock_coverage_days': coverage_days,
        'headline': headline,
        'action': action_str,
        'action_advice': advice,
        'class_transition': class_transition,
        'prev_class': prev_cls,
        'curr_class': curr_cls
    }
