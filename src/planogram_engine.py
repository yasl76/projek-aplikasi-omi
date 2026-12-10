"""
Mesin Audit Rak & Planogram MODIS (Pareto Studio v3.5).
Menggabungkan Master MODIS (29 Rak) x Riwayat Pareto Bulanan (MONTHLY_FULL) x LPP Terbaru (opsional)
tanpa memerlukan file upload jenis baru.

Klasifikasi 4 Status Aksi Ringkas:
  1. REMOVE_OR_CLEAR : SKU di MODIS dengan 0 penjualan sepanjang periode audit
                       (Sub-status: DEAD_WITH_STOCK vs GHOST_SLOT)
  2. SLOW_C          : SKU di MODIS yang konsisten Kelas C di seluruh bulan muncul
  3. ADD_TO_RACK     : SKU ritel reguler (non-TTN, non-YCG, non-NonRitel) Kelas A / >=2x B yang belum di MODIS
  4. PRODUCTIVE      : SKU di MODIS yang aktif terjual (Kelas A/B)
"""

from __future__ import annotations

import os
from collections import defaultdict
from typing import Any, Dict, List, Optional

from src.category_engine import is_non_ritel_item, is_ttn_item, is_ycg_excluded
from src.database import clean_plu_raw, normalize_plu

_SPECIAL_RACK_PREFIXES = (
    "YCG",
    "BAK",
    "RWS",
    "PPOB",
    "RPTKO",
    "RTAS",
    "R085",
    "MSANDAL",
    "R08000004",
)

_SPECIAL_RACK_KEYWORDS = (
    "Y/CHOCIE",
    "BAKERY",
    "WALLS",
    "MATERAI",
    "PAYMENT POINT",
    "PERLENGKAPAN OPERATIONAL",
    "TAS RAMAH",
    "WING RAK SANDAL",
    "FLOOR DISPLAY",
)


def is_special_modis_rack(kode_modis: str, nama_modis: str = "", total_sku: Optional[int] = None) -> bool:
    """Mengidentifikasi rak khusus (YCG, Bakery konsinyasi, Walls, Materai, atau modul operasional kosong)."""
    k = str(kode_modis or "").strip().upper()
    n = str(nama_modis or "").strip().upper()
    if any(k.startswith(pfx) for pfx in _SPECIAL_RACK_PREFIXES):
        return True
    if any(kw in n for kw in _SPECIAL_RACK_KEYWORDS):
        return True
    if total_sku is not None and int(total_sku) == 0:
        return True
    return False


def _format_shelf_loc(kode_modis: str, shelfing: Any, urut: Any) -> str:
    code = str(kode_modis or "").strip()
    try:
        sh = int(shelfing or 0)
    except (TypeError, ValueError):
        sh = 0
    try:
        ur = int(urut or 0)
    except (TypeError, ValueError):
        ur = 0
    if sh > 0 and ur > 0:
        return f"{code} • S{sh}-U{ur}"
    if sh > 0:
        return f"{code} • S{sh}"
    return code or "-"


def calculate_planogram_audit(
    modis_racks: List[Dict[str, Any]],
    modis_placements: List[Dict[str, Any]],
    period_items_rows: List[Dict[str, Any]],
    periods_meta: List[Dict[str, Any]],
    lpp_items_map: Optional[Dict[str, Dict[str, Any]]] = None,
    exclude_special_racks: bool = False,
) -> Dict[str, Any]:
    """
    Menghitung Rapor Produktivitas per Rak MODIS, KPI global, dan daftar SKU aksi.
    """
    lpp_map = lpp_items_map or {}
    has_lpp = bool(lpp_map)
    has_modis = bool(modis_racks or modis_placements)

    # Urutkan periode secara kronologis (lama -> baru) agar riwayat kelas terbaca alami (mis. B-A-A)
    periods_sorted = sorted(
        periods_meta or [],
        key=lambda p: (int(p.get("year") or 0), int(p.get("month_no") or 0), int(p.get("id") or 0)),
    )
    period_order = {int(p["id"]): idx for idx, p in enumerate(periods_sorted) if p.get("id") is not None}
    total_audit_days = sum(max(1, int(p.get("days_span") or 30)) for p in periods_sorted)
    num_audit_periods = len(periods_sorted)

    # 1. Index rak MODIS
    rack_meta_map: Dict[str, Dict[str, Any]] = {}
    for r in (modis_racks or []):
        code = str(r.get("kode_modis") or "").strip().upper()
        if not code:
            continue
        rack_meta_map[code] = {
            "kode_modis": code,
            "nama_modis": str(r.get("nama_modis") or code).strip(),
            "kode_rak": str(r.get("kode_rak") or "").strip(),
        }

    # 2. Group penempatan MODIS per PLU & per rak
    all_modis_plus_set = set()
    by_modis_plu: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_rack_plus: Dict[str, set] = defaultdict(set)

    for mp in (modis_placements or []):
        code = str(mp.get("kode_modis") or "").strip().upper()
        p_raw = clean_plu_raw(mp.get("plu_raw") or mp.get("plu") or "")
        p_norm = str(mp.get("plu_norm") or normalize_plu(p_raw)).strip()
        if not p_norm or not code:
            continue
        all_modis_plus_set.add(p_norm)
        if code not in rack_meta_map:
            rack_meta_map[code] = {
                "kode_modis": code,
                "nama_modis": str(mp.get("nama_modis") or code).strip(),
                "kode_rak": "",
            }
        rec = {
            "kode_modis": code,
            "nama_modis": rack_meta_map[code]["nama_modis"],
            "plu_raw": p_raw or p_norm,
            "plu_norm": p_norm,
            "name": str(mp.get("name") or "").strip(),
            "shelfing": int(mp.get("shelfing") or 0),
            "urut": int(mp.get("urut") or 0),
            "db_qty": int(mp.get("db_qty") or 1),
            "ab_qty": int(mp.get("ab_qty") or 1),
        }
        by_modis_plu[p_norm].append(rec)
        by_rack_plus[code].add(p_norm)

    # Tandai rak khusus
    special_racks = set()
    for code, rm in rack_meta_map.items():
        cnt = len(by_rack_plus.get(code, set()))
        if is_special_modis_rack(code, rm["nama_modis"], total_sku=cnt):
            special_racks.add(code)

    # 3. Agregasi riwayat Pareto per PLU
    by_pareto_plu: Dict[str, Dict[str, Any]] = {}
    for row in (period_items_rows or []):
        pid = int(row.get("period_id") or 0)
        if period_order and pid not in period_order:
            continue
        p_raw = clean_plu_raw(row.get("plu") or "")
        p_norm = normalize_plu(p_raw) if p_raw else ""
        if not p_norm:
            continue
        sales = float(row.get("sales_amount") or 0.0)
        qty = float(row.get("qty_sold") or 0.0)
        cls = str(row.get("pareto_class") or "C").strip().upper()
        if cls not in ("A", "B", "C"):
            cls = "C"
        name = str(row.get("name") or "").strip()

        entry = by_pareto_plu.get(p_norm)
        if entry is None:
            entry = {
                "plu_raw": p_raw,
                "name": name,
                "total_sales": 0.0,
                "total_qty": 0.0,
                "per_period": [],
            }
            by_pareto_plu[p_norm] = entry
        else:
            if len(p_raw) > len(entry["plu_raw"]):
                entry["plu_raw"] = p_raw
            if name:
                entry["name"] = name

        entry["total_sales"] += max(0.0, sales)
        entry["total_qty"] += max(0.0, qty)
        entry["per_period"].append((period_order.get(pid, 0), cls, sales, qty))

    for entry in by_pareto_plu.values():
        entry["per_period"].sort(key=lambda x: x[0])
        entry["class_history"] = [x[1] for x in entry["per_period"]]
        entry["months_sold"] = sum(1 for x in entry["per_period"] if x[2] > 0 or x[3] > 0)

    # 4. Evaluasi setiap SKU MODIS
    items_out: List[Dict[str, Any]] = []
    sku_status_map: Dict[str, Dict[str, Any]] = {}

    for p_norm, placements in by_modis_plu.items():
        # Filter penempatan jika exclude_special_racks aktif
        active_placements = [p for p in placements if (not exclude_special_racks or p["kode_modis"] not in special_racks)]
        if not active_placements:
            continue

        # Urutkan penempatan deterministik (kode_modis, shelfing, urut)
        active_placements.sort(key=lambda x: (x["kode_modis"], x["shelfing"], x["urut"]))
        p0 = active_placements[0]
        unique_racks = list(dict.fromkeys(p["kode_modis"] for p in active_placements))
        is_multi_rack = len(unique_racks) > 1
        primary_loc = _format_shelf_loc(p0["kode_modis"], p0["shelfing"], p0["urut"])
        if is_multi_rack:
            primary_loc = f"{primary_loc} (+{len(unique_racks) - 1} rak)"

        pareto = by_pareto_plu.get(p_norm)
        tot_sales = float(pareto["total_sales"]) if pareto else 0.0
        tot_qty = float(pareto["total_qty"]) if pareto else 0.0
        cls_hist = list(pareto["class_history"]) if pareto else []
        pareto_str = "-".join(cls_hist) if cls_hist else "0 bln"

        lpp = lpp_map.get(p_norm)
        stk_lpp = float(lpp.get("qty_akhir") or 0.0) if lpp else 0.0
        rp_akhir = max(0.0, float(lpp.get("rp_akhir") or 0.0)) if lpp else 0.0
        has_lpp_row = lpp is not None

        display_name = (pareto["name"] if pareto and pareto.get("name") else "") or p0["name"] or (str(lpp.get("name") or "") if lpp else "")
        plu_raw = (pareto["plu_raw"] if pareto and len(pareto["plu_raw"]) >= len(p0["plu_raw"]) else p0["plu_raw"])
        is_special_item = all(r in special_racks for r in unique_racks)

        if tot_sales <= 0:
            audit_status = "REMOVE_OR_CLEAR"
            if has_lpp_row and stk_lpp > 0:
                sub_status = "DEAD_WITH_STOCK"
                sub_label = "💀 Mati + Ada Stok"
                dead_capital = rp_akhir
                action = "Cek fisik, obral habiskan stok, atau retur supplier"
            else:
                sub_status = "GHOST_SLOT"
                sub_label = "👻 Slot Hantu"
                dead_capital = 0.0
                action = "Cabut price tag & kosongkan slot untuk barang laris"
            if is_multi_rack:
                action += f" (Dipajang di {len(unique_racks)} rak!)"
        elif all(c == "C" for c in cls_hist):
            audit_status = "SLOW_C"
            sub_status = "SLOW_C"
            sub_label = "🐢 Kelas C Kronis"
            dead_capital = 0.0
            action = "Batasi stok pajangan; calon ganti bila rak penuh"
            if is_multi_rack:
                action += f" (Cukup 1 rak dari {len(unique_racks)} rak)"
        else:
            audit_status = "PRODUCTIVE"
            sub_status = "PRODUCTIVE"
            sub_label = "✅ Produktif A/B"
            dead_capital = 0.0
            action = "Pertahankan slot & jaga ketersediaan stok"

        item_dict = {
            "plu": plu_raw,
            "plu_norm": p_norm,
            "name": display_name,
            "kode_modis": p0["kode_modis"],
            "nama_modis": p0["nama_modis"],
            "all_racks": unique_racks,
            "location_label": primary_loc,
            "shelfing": p0["shelfing"],
            "urut": p0["urut"],
            "is_multi_rack": is_multi_rack,
            "is_special_rack": is_special_item,
            "pareto_history": pareto_str,
            "class_history": cls_hist,
            "months_sold": int(pareto["months_sold"]) if pareto else 0,
            "total_sales": round(tot_sales, 2),
            "total_qty": round(tot_qty, 2),
            "qty_stock": round(stk_lpp, 2),
            "has_lpp_row": has_lpp_row,
            "dead_capital_rp": round(dead_capital, 2),
            "audit_status": audit_status,
            "sub_status": sub_status,
            "sub_label": sub_label,
            "action_suggestion": action,
        }
        items_out.append(item_dict)
        sku_status_map[p_norm] = item_dict

    # 5. Identifikasi Bintang Non-MODIS (ADD_TO_RACK)
    star_count = 0
    for p_norm, pareto in by_pareto_plu.items():
        if p_norm in all_modis_plus_set:
            continue
        plu_raw = pareto["plu_raw"]
        name = pareto["name"]
        lpp = lpp_map.get(p_norm)
        div_code = str(lpp.get("divisi_code") or "").strip() if lpp else ""
        if (
            is_ttn_item(plu_raw, name, divisi_code=div_code)
            or is_ycg_excluded(plu_raw, name)
            or is_non_ritel_item(name, divisi_code=div_code)
        ):
            continue
        cls_hist = pareto["class_history"]
        if not cls_hist or pareto["total_sales"] <= 0:
            continue
        is_star = ("A" in cls_hist) or (cls_hist.count("B") >= 2)
        if not is_star:
            continue

        stk_lpp = float(lpp.get("qty_akhir") or 0.0) if lpp else 0.0
        div_name = str(lpp.get("divisi_name") or "").strip() if lpp else ""
        loc_label = f"Non-MODIS ({div_name})" if div_name else "Non-MODIS / Floor Display"

        star_count += 1
        items_out.append({
            "plu": plu_raw,
            "plu_norm": p_norm,
            "name": name,
            "kode_modis": "NON_MODIS",
            "nama_modis": loc_label,
            "all_racks": ["NON_MODIS"],
            "location_label": loc_label,
            "shelfing": 0,
            "urut": 0,
            "is_multi_rack": False,
            "is_special_rack": False,
            "pareto_history": "-".join(cls_hist),
            "class_history": cls_hist,
            "months_sold": int(pareto["months_sold"]),
            "total_sales": round(float(pareto["total_sales"]), 2),
            "total_qty": round(float(pareto["total_qty"]), 2),
            "qty_stock": round(stk_lpp, 2),
            "has_lpp_row": lpp is not None,
            "dead_capital_rp": 0.0,
            "audit_status": "ADD_TO_RACK",
            "sub_status": "ADD_TO_RACK",
            "sub_label": "⭐ Bintang Non-MODIS",
            "action_suggestion": f"Beri slot rak MODIS permanen{(' (' + div_name + ')') if div_name else ''} — tukar dengan Slot Hantu",
        })

    # 6. Susun Rapor per Rak MODIS
    rack_scorecards: List[Dict[str, Any]] = []
    for code, rm in rack_meta_map.items():
        is_spec = code in special_racks
        if exclude_special_racks and is_spec:
            continue
        r_plus = by_rack_plus.get(code, set())
        tot_sku = len(r_plus)
        prod_cnt = 0
        slow_cnt = 0
        dead_cnt = 0
        dead_stk_cnt = 0
        ghost_cnt = 0
        r_sales = 0.0
        r_dead_cap = 0.0

        for pn in r_plus:
            st = sku_status_map.get(pn)
            if not st:
                continue
            r_sales += float(st["total_sales"])
            if st["audit_status"] == "PRODUCTIVE":
                prod_cnt += 1
            elif st["audit_status"] == "SLOW_C":
                slow_cnt += 1
            elif st["audit_status"] == "REMOVE_OR_CLEAR":
                dead_cnt += 1
                if st["sub_status"] == "DEAD_WITH_STOCK":
                    dead_stk_cnt += 1
                    r_dead_cap += float(st["dead_capital_rp"])
                else:
                    ghost_cnt += 1

        if tot_sku == 0:
            eff_pct = 0.0
            dead_pct = 0.0
            sales_per_sku = 0.0
            grade = "KOSONG"
            grade_label = "Kosong (0 SKU)"
        else:
            eff_pct = round((prod_cnt / tot_sku) * 100.0, 1)
            dead_pct = round((dead_cnt / tot_sku) * 100.0, 1)
            sales_per_sku = round(r_sales / tot_sku, 0)
            if dead_pct >= 50.0:
                grade = "KRITIS"
                grade_label = "🔴 Kritis"
            elif dead_pct >= 25.0:
                grade = "EVALUASI"
                grade_label = "🟡 Evaluasi"
            else:
                grade = "SEHAT"
                grade_label = "🟢 Sehat"

        rack_scorecards.append({
            "kode_modis": code,
            "nama_modis": rm["nama_modis"],
            "kode_rak": rm["kode_rak"],
            "is_special": is_spec,
            "total_sku": tot_sku,
            "productive_count": prod_cnt,
            "slow_c_count": slow_cnt,
            "dead_count": dead_cnt,
            "dead_with_stock_count": dead_stk_cnt,
            "ghost_slot_count": ghost_cnt,
            "efficiency_pct": eff_pct,
            "dead_pct": dead_pct,
            "total_sales": round(r_sales, 2),
            "sales_per_sku": sales_per_sku,
            "dead_capital_rp": round(r_dead_cap, 2),
            "rack_grade": grade,
            "rack_grade_label": grade_label,
        })

    # Urutkan rapor rak: rak berisi SKU paling kritis dulu, rak kosong di paling bawah
    rack_scorecards.sort(
        key=lambda r: (
            1 if r["total_sku"] == 0 else 0,
            -r["dead_pct"],
            -r["dead_capital_rp"],
            -r["total_sku"],
            r["kode_modis"],
        )
    )

    # 7. Urutkan daftar SKU aksi secara deterministik
    status_rank = {
        "REMOVE_OR_CLEAR": 0,
        "SLOW_C": 1,
        "ADD_TO_RACK": 2,
        "PRODUCTIVE": 3,
    }
    items_out.sort(
        key=lambda it: (
            status_rank.get(it["audit_status"], 9),
            0 if it["sub_status"] == "DEAD_WITH_STOCK" else 1,
            -it["dead_capital_rp"] if it["audit_status"] == "REMOVE_OR_CLEAR" else 0.0,
            it["total_sales"] if it["audit_status"] == "SLOW_C" else -it["total_sales"],
            it["kode_modis"],
            it["shelfing"],
            it["urut"],
            it["name"],
        )
    )

    # 8. Hitung KPI Global
    modis_evaluated = [it for it in items_out if it["audit_status"] != "ADD_TO_RACK"]
    tot_modis_sku = len(modis_evaluated)
    prod_total = sum(1 for it in modis_evaluated if it["audit_status"] == "PRODUCTIVE")
    slow_total = sum(1 for it in modis_evaluated if it["audit_status"] == "SLOW_C")
    dead_total = sum(1 for it in modis_evaluated if it["audit_status"] == "REMOVE_OR_CLEAR")
    dead_with_stock_total = sum(1 for it in modis_evaluated if it["sub_status"] == "DEAD_WITH_STOCK")
    ghost_slot_total = sum(1 for it in modis_evaluated if it["sub_status"] == "GHOST_SLOT")
    total_dead_capital = round(sum(float(it["dead_capital_rp"]) for it in modis_evaluated), 2)
    eff_global = round((prod_total / tot_modis_sku) * 100.0, 1) if tot_modis_sku > 0 else 0.0

    kpi = {
        "total_modis_sku": tot_modis_sku,
        "total_racks": len(rack_scorecards),
        "active_racks": sum(1 for r in rack_scorecards if r["total_sku"] > 0),
        "productive_count": prod_total,
        "efficiency_pct": eff_global,
        "dead_count": dead_total,
        "dead_with_stock_count": dead_with_stock_total,
        "ghost_slot_count": ghost_slot_total,
        "total_dead_capital_rp": total_dead_capital,
        "slow_c_count": slow_total,
        "star_non_modis_count": star_count,
    }

    return {
        "success": True,
        "has_modis": has_modis,
        "has_lpp": has_lpp,
        "periods_used": [
            {
                "id": p.get("id"),
                "period_label": p.get("period_label"),
                "days_span": int(p.get("days_span") or 30),
                "period_type": p.get("period_type") or "MONTHLY_FULL",
            }
            for p in periods_sorted
        ],
        "num_audit_periods": num_audit_periods,
        "total_audit_days": total_audit_days,
        "kpi": kpi,
        "rack_scorecards": rack_scorecards,
        "items": items_out,
    }


def export_planogram_audit_excel(
    audit_data: Dict[str, Any],
    output_path: str,
    filters_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Mengekspor hasil Audit Rak & Planogram MODIS ke Excel 2 Sheet siap cetak:
      - Sheet 1: Rapor Rak MODIS
      - Sheet 2: Lembar Aksi Audit Rak
    """
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    meta = filters_meta or {}
    kpi = audit_data.get("kpi") or {}
    racks = audit_data.get("rack_scorecards") or []
    items = audit_data.get("items") or []

    wb = openpyxl.Workbook()
    try:
        c_navy = "1B365D"
        border_thin = Border(
            left=Side(style="thin", color="CBD5E1"),
            right=Side(style="thin", color="CBD5E1"),
            top=Side(style="thin", color="CBD5E1"),
            bottom=Side(style="thin", color="CBD5E1"),
        )
        hdr_font = Font(name="Segoe UI", size=9, bold=True, color="FFFFFF")
        hdr_fill = PatternFill(start_color=c_navy, fill_type="solid")

        # ==================== SHEET 1: RAPOR RAK MODIS ====================
        ws1 = wb.active
        ws1.title = "Rapor Rak MODIS"
        ws1.views.sheetView[0].showGridLines = True

        periods_txt = ", ".join(p.get("period_label", "") for p in (audit_data.get("periods_used") or [])) or "-"
        ws1["A1"] = "LAPORAN AUDIT RAK & PLANOGRAM MODIS (PARETO STUDIO v3.5)"
        ws1["A1"].font = Font(name="Segoe UI", size=14, bold=True, color=c_navy)
        ws1["A2"] = (
            f"Periode Audit: {periods_txt} ({audit_data.get('total_audit_days', 0)} hari)  |  "
            f"Efisiensi Global: {kpi.get('efficiency_pct', 0)}%  |  "
            f"Modal Tertahan di Barang Mati: Rp {int(kpi.get('total_dead_capital_rp', 0)):,}".replace(",", ".")
        )
        ws1["A2"].font = Font(name="Segoe UI", size=10, bold=True, color="475569")

        headers_r = [
            "No", "Kode MODIS", "Nama Rak MODIS", "Total SKU", "Aktif A/B",
            "Lambat (C)", "Mati (0 Jual)", "% Efisiensi", "% Slot Mati",
            "Omset Total (Rp)", "Omset / SKU (Rp)", "Modal Mati (Rp)", "Grade Rak"
        ]
        for ci, h in enumerate(headers_r, 1):
            c = ws1.cell(row=4, column=ci, value=h)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border_thin

        for idx, r in enumerate(racks, 1):
            row_i = 4 + idx
            ws1.cell(row=row_i, column=1, value=idx).alignment = Alignment(horizontal="center")
            ws1.cell(row=row_i, column=2, value=r.get("kode_modis", "")).alignment = Alignment(horizontal="left")
            ws1.cell(row=row_i, column=3, value=r.get("nama_modis", "")).alignment = Alignment(horizontal="left")
            ws1.cell(row=row_i, column=4, value=int(r.get("total_sku", 0))).alignment = Alignment(horizontal="right")
            ws1.cell(row=row_i, column=5, value=int(r.get("productive_count", 0))).alignment = Alignment(horizontal="right")
            ws1.cell(row=row_i, column=6, value=int(r.get("slow_c_count", 0))).alignment = Alignment(horizontal="right")
            ws1.cell(row=row_i, column=7, value=int(r.get("dead_count", 0))).alignment = Alignment(horizontal="right")
            c_eff = ws1.cell(row=row_i, column=8, value=float(r.get("efficiency_pct", 0.0)) / 100.0)
            c_eff.number_format = "0.0%"
            c_eff.alignment = Alignment(horizontal="right")
            c_dead = ws1.cell(row=row_i, column=9, value=float(r.get("dead_pct", 0.0)) / 100.0)
            c_dead.number_format = "0.0%"
            c_dead.alignment = Alignment(horizontal="right")
            c_tot = ws1.cell(row=row_i, column=10, value=float(r.get("total_sales", 0.0)))
            c_tot.number_format = "Rp #,##0"
            c_tot.alignment = Alignment(horizontal="right")
            c_avg = ws1.cell(row=row_i, column=11, value=float(r.get("sales_per_sku", 0.0)))
            c_avg.number_format = "Rp #,##0"
            c_avg.alignment = Alignment(horizontal="right")
            c_cap = ws1.cell(row=row_i, column=12, value=float(r.get("dead_capital_rp", 0.0)))
            c_cap.number_format = "Rp #,##0"
            c_cap.alignment = Alignment(horizontal="right")
            ws1.cell(row=row_i, column=13, value=r.get("rack_grade", "")).alignment = Alignment(horizontal="center")
            for ci in range(1, 14):
                ws1.cell(row=row_i, column=ci).border = border_thin

        for col in ws1.columns:
            col_letter = get_column_letter(col[0].column)
            max_len = max((len(str(cell.value or "")) for cell in col if cell.row >= 4), default=10)
            ws1.column_dimensions[col_letter].width = max(min(max_len + 4, 42), 11)

        # ==================== SHEET 2: LEMBAR AKSI AUDIT RAK ====================
        ws2 = wb.create_sheet(title="Lembar Aksi Audit Rak")
        ws2.views.sheetView[0].showGridLines = True

        ws2["A1"] = "LEMBAR KERJA AKSI AUDIT RAK & PLANOGRAM MODIS"
        ws2["A1"].font = Font(name="Segoe UI", size=14, bold=True, color=c_navy)
        ws2["A2"] = (
            f"Filter Tab: {meta.get('audit_tab', 'ALL')}  |  Filter Rak: {meta.get('modis_rack', 'ALL')}  |  "
            f"Pencarian: {meta.get('search_query') or '-'}  |  Total SKU: {len(items)}"
        )
        ws2["A2"].font = Font(name="Segoe UI", size=10, bold=True, color="475569")

        headers_i = [
            "No", "Lokasi Rak (Shelf-Urut)", "Kode PLU", "Nama Barang",
            "Riwayat Pareto", "Total Omset (Rp)", "Stok LPP", "Modal Tertahan (Rp)",
            "Status Audit", "Saran Aksi", "Tindakan / Paraf"
        ]
        for ci, h in enumerate(headers_i, 1):
            c = ws2.cell(row=4, column=ci, value=h)
            c.font = hdr_font
            c.fill = hdr_fill
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = border_thin

        for idx, it in enumerate(items, 1):
            row_i = 4 + idx
            ws2.cell(row=row_i, column=1, value=idx).alignment = Alignment(horizontal="center")
            ws2.cell(row=row_i, column=2, value=str(it.get("location_label") or "-")).alignment = Alignment(horizontal="left")
            ws2.cell(row=row_i, column=3, value=str(it.get("plu") or "")).alignment = Alignment(horizontal="center")
            ws2.cell(row=row_i, column=4, value=str(it.get("name") or "")).alignment = Alignment(horizontal="left")
            ws2.cell(row=row_i, column=5, value=str(it.get("pareto_history") or "-")).alignment = Alignment(horizontal="center")
            c_sal = ws2.cell(row=row_i, column=6, value=float(it.get("total_sales", 0.0)))
            c_sal.number_format = "Rp #,##0"
            c_sal.alignment = Alignment(horizontal="right")
            c_stk = ws2.cell(row=row_i, column=7, value=float(it.get("qty_stock", 0.0)))
            c_stk.number_format = "#,##0"
            c_stk.alignment = Alignment(horizontal="right")
            c_cap = ws2.cell(row=row_i, column=8, value=float(it.get("dead_capital_rp", 0.0)))
            c_cap.number_format = "Rp #,##0"
            c_cap.alignment = Alignment(horizontal="right")
            ws2.cell(row=row_i, column=9, value=str(it.get("sub_label") or it.get("audit_status") or "")).alignment = Alignment(horizontal="center")
            ws2.cell(row=row_i, column=10, value=str(it.get("action_suggestion") or "")).alignment = Alignment(horizontal="left")
            ws2.cell(row=row_i, column=11, value="").alignment = Alignment(horizontal="center")
            for ci in range(1, 12):
                ws2.cell(row=row_i, column=ci).border = border_thin

        for col in ws2.columns:
            col_letter = get_column_letter(col[0].column)
            max_len = max((len(str(cell.value or "")) for cell in col if cell.row >= 4), default=10)
            ws2.column_dimensions[col_letter].width = max(min(max_len + 4, 42), 11)

        dir_name = os.path.dirname(output_path)
        if dir_name:
            os.makedirs(dir_name, exist_ok=True)
        wb.save(output_path)
        return {
            "success": True,
            "path": output_path,
            "total_racks": len(racks),
            "total_items": len(items),
        }
    finally:
        wb.close()
