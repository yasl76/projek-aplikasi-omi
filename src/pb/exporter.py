import os
import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from src.pb.recommender import apply_pb_order_overrides


def generate_whatsapp_summary(pb_df, metrics, period_label="Periode Ini", store_name="OMI TITAN MART", category_label="Semua Kategori"):
    """
    Menghasilkan ringkasan teks terformat rapi untuk dikirim ke chat WhatsApp staf / supplier.
    """
    if pb_df.empty:
        return f"📋 *REKAP PURCHASE BOOKING (PB)*\n🏢 *{store_name}*\n📅 {period_label}\n🏷️ Kategori: {category_label}\n\n✅ Seluruh stok aman! Tidak ada item fast-moving di bawah batas kritis."

    lines = []
    lines.append("📋 *PURCHASE BOOKING (PB) HARI JUMAT*")
    lines.append(f"🏢 Toko: *{store_name}*")
    lines.append(f"📅 Periode: *{period_label}*")
    lines.append(f"🏷️ Kategori: *{category_label}*")
    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🔴 Habis Total (OOS): *{metrics.get('total_oos', 0)} Item*")
    lines.append(f"🏆 Pareto A Kritis: *{metrics.get('total_class_a_kritis', 0)} Item*")
    lines.append(f"📦 Total Unit Order: *{metrics.get('total_order_units', 0):,} Pcs*".replace(',', '.'))
    lines.append(f"💰 Est. Modal PB: *Rp {int(metrics.get('total_estimasi_budget', 0)):,}*".replace(',', '.'))
    lines.append("━━━━━━━━━━━━━━━━━━━━━━")
    lines.append("🔥 *DAFTAR ITEM FAST MOVING WAJIB INPUT POS:*")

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

    lines.append("\n_Data dihasilkan otomatis via Sistem Analisa Pareto OMI Titan_")
    return "\n".join(lines)


def export_pb_excel(pb_df, metrics, output_path, period_label="Periode Ini", store_info=None, category_label="Semua Kategori", channel_tab='ALL', order_overrides=None):
    """
    Mengekspor formulir cetak PB standar operasional toko OMI ke Excel (.xlsx).
    Mendukung format khusus Order DC Indogrosir vs Checklist Belanja Manual PLU 74.
    """
    if order_overrides:
        pb_df, metrics = apply_pb_order_overrides(pb_df, metrics, order_overrides)
    wb = openpyxl.Workbook()
    try:
        return _export_pb_excel_impl(wb, pb_df, metrics, output_path, period_label, store_info, category_label, channel_tab)
    finally:
        wb.close()


def _export_pb_excel_impl(wb, pb_df, metrics, output_path, period_label="Periode Ini", store_info=None, category_label="Semua Kategori", channel_tab='ALL'):
    ws = wb.active
    ws.views.sheetView[0].showGridLines = True

    is_plu_74 = (channel_tab == 'PLU_74') or ('74' in str(category_label))
    is_dc = (channel_tab in ['DC', 'REGULER', 'REGULER_DC']) or ('Reguler' in str(category_label)) or ('Indogrosir' in str(category_label))

    if is_plu_74:
        ws.title = "Belanja Manual PLU 74"
    elif is_dc:
        ws.title = "Formulir PB Indogrosir"
    else:
        ws.title = "Formulir PB Toko"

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
    if is_plu_74:
        ws["A1"] = "CHECKLIST BELANJA MANUAL FRESH & IN-HOUSE (PLU 74)"
        ws["A2"] = f"Toko: {store_name} ({store_code})  |  Periode: {period_label}  |  Pengadaan Mandiri Staff / Owner (Bukan Indogrosir)"
    elif is_dc:
        ws["A1"] = "FORMULIR PURCHASE BOOKING (PB) DC INDOGROSIR"
        ws["A2"] = f"Toko: {store_name} ({store_code})  |  Periode: {period_label}  |  Pemesanan DC Indogrosir Hari Jumat (Lead Time s/d Senin)"
    else:
        ws["A1"] = "FORMULIR PURCHASE BOOKING (PB) HARI JUMAT"
        ws["A2"] = f"Toko: {store_name} ({store_code})  |  Periode: {period_label}  |  Kategori: {category_label}"

    ws["A1"].font = Font(name="Segoe UI", size=14, bold=True, color=c_navy)
    ws["A2"].font = Font(name="Segoe UI", size=10, bold=True, color="475569")

    # 2. KPI Summary Banner
    summary_labels = [
        ("TOTAL ITEM PB", f"{metrics.get('total_kritis', len(pb_df))} SKU", "0284C7"),
        ("HABIS / OOS", f"{metrics.get('total_oos', 0)} SKU", "DC2626"),
        ("PARETO A KRITIS", f"{metrics.get('total_class_a_kritis', 0)} SKU", "D97706"),
        ("TOTAL UNIT ORDER", f"{metrics.get('total_order_units', 0):,} Pcs".replace(',', '.'), "059669"),
        ("ESTIMASI MODAL PB", f"Rp {int(metrics.get('total_estimasi_budget', 0)):,}".replace(',', '.'), "1B365D"),
        ("OVERLOAD / STOP", f"{metrics.get('total_overload', 0)} SKU", "7C3AED")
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
        "No.", "Kode PLU", "Deskripsi Barang", "Departemen", "Kelas", "Jalur Pengadaan", "Sisa Stok",
        "PKM", "Safety Stock", "Min Stock", "Max Stock", "Terjual", "Rasio Stok/PKM", "DOH (Hari)", "STR (%)", "HPP / Harga (Rp)", "Rekomendasi Order (Pcs)",
        "Est. Biaya (Rp)", "Status & Zona Stok", "Cek Fisik Rak", "Realisasi POS", "Paraf"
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
    for row_idx, (_, r) in enumerate(pb_df.iterrows()):
        curr_row = data_start + row_idx
        bg_color = c_zebra if (row_idx % 2 == 1) else "FFFFFF"
        row_fill = PatternFill(start_color=bg_color, fill_type="solid")

        ws.cell(row=curr_row, column=1, value=row_idx + 1).alignment = Alignment(horizontal="center")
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

        # Kategori Jalur Pengadaan
        c_cat = ws.cell(row=curr_row, column=6, value="Belanja Manual PLU 74" if r['category_type'] == 'PLU_74' else "DC Indogrosir")
        c_cat.alignment = Alignment(horizontal="center")

        # Stok
        c_stk = ws.cell(row=curr_row, column=7, value=float(r['qty_stock']))
        c_stk.number_format = '#,##0'
        c_stk.alignment = Alignment(horizontal="right")
        if float(r['qty_stock']) <= 0:
            c_stk.font = Font(name="Segoe UI", size=9, bold=True, color="DC2626")
        elif str(r.get('stock_zone', '')) == 'OVERLOAD':
            c_stk.font = Font(name="Segoe UI", size=9, bold=True, color="7C3AED")

        ws.cell(row=curr_row, column=8, value=float(r['pkm'])).number_format = '#,##0'
        ws.cell(row=curr_row, column=9, value=int(r.get('safety_stock', 1))).number_format = '#,##0'
        ws.cell(row=curr_row, column=10, value=int(r.get('min_stock', 3))).number_format = '#,##0'
        ws.cell(row=curr_row, column=11, value=int(r.get('max_stock', 10))).number_format = '#,##0'
        ws.cell(row=curr_row, column=12, value=float(r['qty_sold'])).number_format = '#,##0'

        # Rasio Stok/PKM (%)
        stk_pkm = r.get('stock_pkm_ratio')
        if stk_pkm is not None and not pd.isna(stk_pkm):
            c_ratio = ws.cell(row=curr_row, column=13, value=float(stk_pkm) / 100.0)
            c_ratio.number_format = '0.0%'
            c_ratio.alignment = Alignment(horizontal="right")
            if float(stk_pkm) < 50.0:
                c_ratio.font = Font(name="Segoe UI", size=9, bold=True, color="D97706")
        else:
            c_ratio = ws.cell(row=curr_row, column=13, value="-")
            c_ratio.alignment = Alignment(horizontal="center")

        # DOH
        c_doh = ws.cell(row=curr_row, column=14, value=float(r.get('doh_days', 0)))
        c_doh.number_format = '#,##0.0'
        c_doh.alignment = Alignment(horizontal="right")

        # STR %
        c_str = ws.cell(row=curr_row, column=15, value=float(r['str_pct']) / 100.0)
        c_str.number_format = '0.0%'
        c_str.alignment = Alignment(horizontal="right")
        c_str.font = Font(name="Segoe UI", size=9, bold=True, color="047857")

        # Harga Modal / HPP (fallback harga jual)
        raw_cost = float(r.get('cost_unit', 0.0) or 0.0)
        raw_hpp = float(r.get('hpp_unit', 0.0) or 0.0)
        disp_cost = raw_cost if raw_cost > 0 else (raw_hpp if raw_hpp > 0 else float(r['unit_price']))
        ws.cell(row=curr_row, column=16, value=disp_cost).number_format = 'Rp #,##0'

        # Rekomendasi Order
        c_order = ws.cell(row=curr_row, column=17, value=int(r['rekomendasi_order']))
        c_order.number_format = '#,##0'
        c_order.alignment = Alignment(horizontal="right")
        if int(r['rekomendasi_order']) > 0:
            c_order.font = Font(name="Segoe UI", size=9, bold=True, color="047857")
        else:
            c_order.font = Font(name="Segoe UI", size=9, color="64748B")

        # Est Biaya
        ws.cell(row=curr_row, column=18, value=float(r['estimasi_biaya'])).number_format = 'Rp #,##0'

        # Status & Zona Stok
        status_text = str(r.get('stock_zone_label') or r.get('status_urgensi', ''))
        ws.cell(row=curr_row, column=19, value=status_text).alignment = Alignment(horizontal="center")

        # Kolom Checklist Manual Kasir/Staf
        ws.cell(row=curr_row, column=20, value="[   ]").alignment = Alignment(horizontal="center")
        ws.cell(row=curr_row, column=21, value="")
        ws.cell(row=curr_row, column=22, value="")

        for c_idx in range(1, 23):
            cell = ws.cell(row=curr_row, column=c_idx)
            cell.border = border_thin
            if c_idx not in [5, 7, 13, 15, 17]:
                cell.font = Font(name="Segoe UI", size=9)
            if c_idx > 19:
                cell.fill = PatternFill(start_color="FFFFFF", fill_type="solid")
            else:
                if (row_idx % 2 == 1):
                    cell.fill = row_fill

    # Auto-fit Column Widths
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        if col[0].column in [1, 5, 8, 9, 10, 11, 13, 14, 15, 20, 22]:
            ws.column_dimensions[col_letter].width = 13
        elif col[0].column in [2, 4, 6, 19]:
            ws.column_dimensions[col_letter].width = 18
        elif col[0].column == 3:
            ws.column_dimensions[col_letter].width = 34
        elif col[0].column in [7, 12, 16, 17, 18, 21]:
            ws.column_dimensions[col_letter].width = 16
        else:
            ws.column_dimensions[col_letter].width = 14

    ws.freeze_panes = "A8"
    dir_name = os.path.dirname(output_path)
    if dir_name:
        os.makedirs(dir_name, exist_ok=True)
    wb.save(output_path)
    return output_path
