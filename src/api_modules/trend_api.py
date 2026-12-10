"""12-month item trend, autocomplete search, and custom category / TTN classification mixin for JsApi."""

from src.api_modules.dialogs import _resolve_api
from src.category_engine import (
    check_unclassified_items,
    classify_product,
    get_standard_categories,
)
from src.database import (
    classify_stock_status,
    clean_plu_raw,
    get_available_years,
    get_connection,
    get_custom_product_categories,
    get_custom_product_categories_map,
    get_effective_live_stock_map,
    get_item_yearly_trend,
    get_modis_placements_map,
    normalize_plu,
    save_custom_product_categories_batch,
    save_custom_product_category,
    search_trend_products,
)
from src.recommendation_engine import generate_trend_recommendation


class TrendApiMixin:
    """12-month trend analytics, trend search autocomplete, and retail category mapping endpoints."""

    def get_available_years(self):
        """Mengembalikan daftar tahun yang tersedia dalam database untuk filter tren 12 bulan."""
        try:
            years = _resolve_api("get_available_years", get_available_years)()
            return {"success": True, "years": years}
        except Exception as e:
            return {"success": False, "error": str(e), "years": [2026]}

    def get_item_trend(self, plu_or_name, year=2026):
        """
        Mengembalikan data 12 bulan, rekomendasi strategi, badge departemen,
        lokasi rak MODIS, dan status stok aktual LPP untuk barang tertentu.
        """
        try:
            target = str(plu_or_name or '').strip()
            y = int(year) if year else 2026
            points = _resolve_api("get_item_yearly_trend", get_item_yearly_trend)(target, y)
            rec = _resolve_api("generate_trend_recommendation", generate_trend_recommendation)(points, target)

            plu_val = clean_plu_raw(target) or target
            plu_norm = normalize_plu(plu_val) if clean_plu_raw(target) else ''
            item_name_val = target

            conn = None
            try:
                conn = _resolve_api("get_connection", get_connection)()
                cursor = conn.cursor()
                if plu_norm:
                    cursor.execute(
                        "SELECT plu, name FROM items WHERE TRIM(plu) = ? COLLATE NOCASE OR NORM_PLU(plu) = ? OR TRIM(name) = ? COLLATE NOCASE ORDER BY id DESC LIMIT 1",
                        (target, plu_norm, target),
                    )
                else:
                    cursor.execute(
                        "SELECT plu, name FROM items WHERE TRIM(plu) = ? COLLATE NOCASE OR TRIM(name) = ? COLLATE NOCASE ORDER BY id DESC LIMIT 1",
                        (target, target),
                    )
                item_row = cursor.fetchone()
                if item_row:
                    found_plu = clean_plu_raw(item_row['plu'])
                    if len(found_plu) >= len(plu_val) or not clean_plu_raw(target).isdigit():
                        plu_val = found_plu
                    plu_norm = normalize_plu(found_plu) if found_plu else plu_norm
                    item_name_val = str(item_row['name']).strip()
            except Exception:
                pass
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

            modis_map = _resolve_api("get_modis_placements_map", get_modis_placements_map)()
            lpp_map, _ = _resolve_api("get_effective_live_stock_map", get_effective_live_stock_map)()
            custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()

            lpp_entry = lpp_map.get(plu_norm) if plu_norm else None
            if lpp_entry:
                if len(clean_plu_raw(lpp_entry.get('plu'))) > len(plu_val):
                    plu_val = clean_plu_raw(lpp_entry['plu'])
                if item_name_val == target and lpp_entry.get('name'):
                    item_name_val = str(lpp_entry['name']).strip()

            placements = modis_map.get(plu_norm, []) if plu_norm else []
            if placements:
                if len(clean_plu_raw(placements[0].get('plu_raw'))) > len(plu_val):
                    plu_val = clean_plu_raw(placements[0]['plu_raw'])
                if item_name_val == target and placements[0].get('name'):
                    item_name_val = str(placements[0]['name']).strip()

            rack_codes = [p['kode_modis'] for p in placements]
            modis_locations = [
                f"{p['kode_modis']} ({p['rack_short']}) • S{p['shelfing']}-U{p['urut']}"
                if p.get('rack_short') and p.get('rack_short') != p.get('kode_modis')
                else f"{p['kode_modis']} • S{p['shelfing']}-U{p['urut']}"
                for p in placements
            ]
            modis_location_str = " | ".join(modis_locations) if modis_locations else "-"

            divisi_code = lpp_entry.get('divisi_code', '') if lpp_entry else ''
            dept_info = classify_product(
                plu_val,
                item_name_val,
                custom_map,
                divisi_code=divisi_code,
                modis_racks=rack_codes,
            )

            if lpp_entry is not None:
                lpp_qty = float(lpp_entry.get('qty_akhir', 0.0) or 0.0)
                st_meta = classify_stock_status(lpp_qty)
                lpp_stock_status = f"Stok LPP: {lpp_qty:g} Pcs ({st_meta['status_label']})"
            else:
                lpp_qty = None
                lpp_stock_status = "Belum ada snapshot LPP"

            return {
                "success": True,
                "target": target,
                "plu": plu_val,
                "plu_norm": plu_norm,
                "item_name": item_name_val,
                "year": y,
                "department": dept_info['category_label'],
                "category_code": dept_info['category_code'],
                "category_label": dept_info['category_label'],
                "category_icon": dept_info['icon'],
                "modis_location": modis_location_str,
                "modis_locations": modis_locations,
                "modis_racks": rack_codes,
                "lpp_stock_status": lpp_stock_status,
                "lpp_qty_akhir": lpp_qty,
                "actual_stock": lpp_qty,
                "points": points,
                "recommendation": rec,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def search_trend_items(self, query='', pareto_class='ALL', category='ALL', period_id=None, limit=25):
        """
        Mencari produk untuk modul Tren 12 Bulan dengan autocomplete cepat,
        mendukung filter kelas Pareto (A/B/C), leading-zero PLU, dan kategori.
        """
        try:
            q_str = str(query or '').strip()
            if len(q_str) > 10000:
                return {"success": False, "error": "pattern too complex: search query too long (max 10000 karakter).", "items": []}
            pid = int(period_id) if (period_id and str(period_id).isdigit()) else None
            items = _resolve_api("search_trend_products", search_trend_products)(
                query=query or '',
                pareto_class=pareto_class or 'ALL',
                category=category or 'ALL',
                period_id=pid,
                limit=int(limit or 25),
            )
            return {"success": True, "items": items, "total": len(items)}
        except Exception as e:
            return {"success": False, "error": str(e), "items": []}

    # =========================================================================
    # KATEGORI KUSTOM & JENIS BARANG TTN
    # =========================================================================

    def get_standard_categories(self):
        """Mengembalikan daftar 8 Departemen Ritel Standar Minimarket Indonesia."""
        try:
            return {"success": True, "categories": _resolve_api("get_standard_categories", get_standard_categories)()}
        except Exception as e:
            return {"success": False, "error": str(e), "categories": []}

    def check_unclassified_items(self, items):
        """Mengecek item-item yang jatuh ke kategori default (unclassified/GENERAL)."""
        try:
            if not isinstance(items, list):
                return {"success": False, "error": "Input items harus berupa list.", "has_unclassified": False, "unclassified_items": []}
            custom_map = _resolve_api("get_custom_product_categories_map", get_custom_product_categories_map)()
            unclass = _resolve_api("check_unclassified_items", check_unclassified_items)(items, custom_map)
            return {"success": True, "has_unclassified": len(unclass) > 0, "unclassified_items": unclass}
        except Exception as e:
            return {"success": False, "error": str(e), "has_unclassified": False, "unclassified_items": []}

    def save_custom_category(self, plu, *args, **kwargs):
        """Menyimpan pemetaan kategori produk tunggal atau pilihan Jenis Barang TTN secara permanen."""
        try:
            ok = _resolve_api("save_custom_product_category", save_custom_product_category)(plu, *args, **kwargs)
            if not ok:
                return {"success": False, "error": "PLU tidak valid."}
            return {"success": True, "saved_count": 1, "plu": clean_plu_raw(plu)}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_custom_categories(self, mappings):
        """Menyimpan pemetaan kategori produk kustom dari staf ke database SQLite."""
        try:
            if not isinstance(mappings, list):
                return {"success": False, "error": "Format mappings harus berupa list."}
            count = _resolve_api("save_custom_product_categories_batch", save_custom_product_categories_batch)(mappings)
            return {"success": True, "saved_count": count}
        except Exception as e:
            return {"success": False, "error": str(e)}

    def save_custom_categories_batch(self, mappings):
        """Alias batch untuk menyimpan pemetaan kategori produk / Jenis Barang TTN."""
        return self.save_custom_categories(mappings)

    def get_custom_categories(self):
        """Mengembalikan seluruh daftar kategori kustom produk yang sudah disimpan staf."""
        try:
            cats = _resolve_api("get_custom_product_categories", get_custom_product_categories)()
            return {"success": True, "custom_categories": cats}
        except Exception as e:
            return {"success": False, "error": str(e), "custom_categories": []}
