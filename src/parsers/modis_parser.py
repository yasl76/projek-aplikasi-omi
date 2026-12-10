import os
import re

from src.database import clean_plu_raw, normalize_plu
from src.parsers.io_utils import (
    _clean_numeric,
    _file_lock_message,
    _is_file_lock_exception,
    _resolve_input_path,
    detect_report_type,
)


def _extract_modis_header_map(row_cells, start_col: int):
    col_map = {}
    end_col = min(len(row_cells), start_col + 8)
    for ci in range(max(0, start_col - 1), end_col):
        txt = str(row_cells[ci] if row_cells[ci] is not None else '').strip().lower()
        if not txt:
            continue
        if txt == 'plu' or txt.startswith('plu '):
            col_map.setdefault('plu', ci)
        elif 'nama' in txt:
            col_map.setdefault('name', ci)
        elif 'shelf' in txt:
            col_map.setdefault('shelfing', ci)
        elif 'urut' in txt:
            col_map.setdefault('urut', ci)
        elif txt == 'db' or txt.startswith('db '):
            col_map.setdefault('db', ci)
        elif txt == 'ab' or txt.startswith('ab '):
            col_map.setdefault('ab', ci)
    return col_map


def parse_modis_excel(file_path: str) -> dict:
    """
    Mem-parsing Master Planogram MODIS (.xlsx / .xlsm):
    1. Memvalidasi signature MODIS (menolak LPP/Pareto/file acak via Gate 3).
    2. Membaca sheet 'MODIS' terlebih dahulu untuk mendaftarkan seluruh 29 rak resmi.
    3. Memindai setiap sel (r, c) di seluruh sheet detail untuk marker 'Detail Modis :',
       mendukung blok horizontal (mis. BAK) maupun vertikal bertumpuk (mis. R(Cashier)),
       serta melindungi rak terisi dari sheet template kosong (PPOB, RAK).
    """
    empty_stats = {'rack_count': 0, 'placement_count': 0, 'unique_plu_count': 0}
    resolved_path = _resolve_input_path(file_path)
    if not resolved_path or not os.path.exists(resolved_path):
        return {
            'success': False,
            'racks': [],
            'placements': [],
            'stats': empty_stats,
            'error': f"File tidak ditemukan: {os.path.basename(file_path or '')}",
            'is_locked': False,
        }

    sig = detect_report_type(resolved_path)
    if sig.get('is_locked'):
        return {
            'success': False,
            'racks': [],
            'placements': [],
            'stats': empty_stats,
            'error': sig['reason'],
            'is_locked': True,
        }

    base_name = os.path.basename(resolved_path)
    rtype = sig.get('report_type', 'UNKNOWN')
    if rtype != 'MODIS':
        if rtype == 'LPP_BY_DIVISI':
            err = f"File '{base_name}' ditolak di pintu Master MODIS: File ini adalah LPP By Divisi (Qty & Rupiah), bukan Master MODIS (.xlsx)."
        elif rtype == 'LPP_QTY':
            err = f"File '{base_name}' ditolak di pintu Master MODIS: File ini adalah LPP Harian (Qty), bukan Master MODIS (.xlsx)."
        elif rtype == 'TITAN_PARETO':
            err = f"File '{base_name}' ditolak di pintu Master MODIS: File ini adalah Laporan Penjualan Pareto, bukan Master MODIS (.xlsx)."
        else:
            err = f"File '{base_name}' ditolak di pintu Master MODIS: {sig.get('reason', 'Format tidak valid.')}"
        return {
            'success': False,
            'racks': [],
            'placements': [],
            'stats': empty_stats,
            'error': err,
            'is_locked': False,
        }

    import openpyxl
    wb = None
    try:
        wb = openpyxl.load_workbook(resolved_path, data_only=True)
        sheet_names = list(wb.sheetnames)
        modis_sheet_name = next((s for s in sheet_names if s.strip().upper() == 'MODIS'), None)
        if modis_sheet_name is None:
            return {
                'success': False,
                'racks': [],
                'placements': [],
                'stats': empty_stats,
                'error': f"File '{base_name}' tidak memiliki sheet 'MODIS'.",
                'is_locked': False,
            }

        # 1. Baca sheet MODIS terlebih dahulu (daftar resmi seluruh rak)
        racks_by_kode = {}
        ws_modis = wb[modis_sheet_name]
        modis_rows = [list(r) for r in ws_modis.iter_rows(values_only=True)]

        hdr_idx = -1
        idx_kode, idx_nama, idx_rak = 1, 2, 3
        for r_i, row in enumerate(modis_rows[:15]):
            row_low = [str(c).strip().lower() if c is not None else '' for c in row]
            if any('kode modis' in x for x in row_low) and any('nama modis' in x for x in row_low):
                hdr_idx = r_i
                for c_i, cell_l in enumerate(row_low):
                    if 'kode modis' in cell_l:
                        idx_kode = c_i
                    elif 'nama modis' in cell_l:
                        idx_nama = c_i
                    elif 'kode rak' in cell_l:
                        idx_rak = c_i
                break

        start_rack_row = hdr_idx + 1 if hdr_idx >= 0 else 0
        for row in modis_rows[start_rack_row:]:
            if idx_kode >= len(row):
                continue
            kode_val = str(row[idx_kode] if row[idx_kode] is not None else '').strip().upper()
            if not kode_val or kode_val == 'KODE MODIS':
                continue
            nama_val = str(row[idx_nama] if idx_nama < len(row) and row[idx_nama] is not None else '').strip()
            raw_rak = row[idx_rak] if idx_rak < len(row) else None
            kode_rak = None
            if raw_rak not in (None, ''):
                try:
                    kode_rak = int(round(float(raw_rak)))
                except (ValueError, TypeError):
                    kode_rak = None
            racks_by_kode[kode_val] = {
                'kode_modis': kode_val,
                'nama_modis': nama_val or kode_val,
                'sheet_name': '',
                'kode_rak': kode_rak,
            }

        # 2. Pindai seluruh sheet detail untuk marker 'Detail Modis :'
        placements = []
        for sname in sheet_names:
            if sname == modis_sheet_name:
                continue
            ws = wb[sname]
            grid = [list(r) for r in ws.iter_rows(values_only=True)]
            n_rows = len(grid)

            for r in range(n_rows):
                row_vals = grid[r]
                n_cols = len(row_vals)
                for c in range(n_cols):
                    cell_val = row_vals[c]
                    if not (isinstance(cell_val, str) and 'detail modis' in cell_val.lower()):
                        continue

                    if ':' in cell_val:
                        kode_modis = cell_val.split(':', 1)[1].strip().upper()
                    else:
                        m_km = re.search(r'detail\s*modis\s*:?\s*([A-Za-z0-9_-]+)', cell_val, re.IGNORECASE)
                        kode_modis = m_km.group(1).strip().upper() if m_km else ''
                    if not kode_modis:
                        continue

                    nama_modis_blk = ''
                    for cc in range(c + 1, min(n_cols, c + 6)):
                        adj = row_vals[cc]
                        if isinstance(adj, str) and 'nama modis' in adj.lower():
                            nama_modis_blk = adj.split(':', 1)[1].strip() if ':' in adj else adj.strip()
                            break

                    # Cari baris header tabel blok (PLU | Nama Barang | Shelfing | Urut | DB | AB)
                    hdr_row_idx = -1
                    col_map = {}
                    for rr in range(r + 1, min(n_rows, r + 4)):
                        cand_map = _extract_modis_header_map(grid[rr], c)
                        if 'plu' in cand_map:
                            hdr_row_idx = rr
                            col_map = cand_map
                            break
                    if hdr_row_idx < 0:
                        continue

                    col_plu = col_map['plu']
                    col_name = col_map.get('name', col_plu + 1)
                    col_shelfing = col_map.get('shelfing', col_plu + 2)
                    col_urut = col_map.get('urut', col_plu + 3)
                    col_db = col_map.get('db', col_plu + 4)
                    col_ab = col_map.get('ab', col_plu + 5)

                    block_placements = []
                    for rr in range(hdr_row_idx + 1, n_rows):
                        cur_row = grid[rr]
                        # Hentikan jika bertemu blok Detail Modis berikutnya pada kolom yang sama
                        check_marker_cols = {c, col_plu}
                        hit_next_block = False
                        for mc in check_marker_cols:
                            if 0 <= mc < len(cur_row) and isinstance(cur_row[mc], str) and 'detail modis' in cur_row[mc].lower():
                                hit_next_block = True
                                break
                        if hit_next_block:
                            break

                        raw_plu = cur_row[col_plu] if col_plu < len(cur_row) else None
                        raw_name = cur_row[col_name] if col_name < len(cur_row) else None
                        plu_raw = clean_plu_raw(raw_plu)
                        name_str = str(raw_name).strip() if raw_name is not None else ''

                        if not plu_raw and not name_str:
                            break
                        if not plu_raw:
                            continue

                        plu_norm = normalize_plu(plu_raw)

                        shelfing_raw = cur_row[col_shelfing] if col_shelfing < len(cur_row) else 1
                        urut_raw = cur_row[col_urut] if col_urut < len(cur_row) else 1
                        db_raw = cur_row[col_db] if col_db < len(cur_row) else 1
                        ab_raw = cur_row[col_ab] if col_ab < len(cur_row) else 1

                        shelfing = max(1, int(round(_clean_numeric(shelfing_raw, 1.0))))
                        urut = max(1, int(round(_clean_numeric(urut_raw, 1.0))))
                        db_qty = int(round(_clean_numeric(db_raw, 1.0)))
                        ab_qty = int(round(_clean_numeric(ab_raw, 1.0)))

                        block_placements.append({
                            'kode_modis': kode_modis,
                            'plu_raw': plu_raw,
                            'plu_norm': plu_norm,
                            'name': name_str,
                            'shelfing': shelfing,
                            'urut': urut,
                            'db_qty': db_qty,
                            'ab_qty': ab_qty,
                        })

                    # Empty-template guard: sheet kosong (PPOB, RAK) tidak boleh menimpa rak terisi (BFD)
                    if block_placements:
                        placements.extend(block_placements)
                        if kode_modis in racks_by_kode:
                            if not racks_by_kode[kode_modis]['sheet_name']:
                                racks_by_kode[kode_modis]['sheet_name'] = sname
                            if not racks_by_kode[kode_modis]['nama_modis'] and nama_modis_blk:
                                racks_by_kode[kode_modis]['nama_modis'] = nama_modis_blk
                        else:
                            racks_by_kode[kode_modis] = {
                                'kode_modis': kode_modis,
                                'nama_modis': nama_modis_blk or kode_modis,
                                'sheet_name': sname,
                                'kode_rak': None,
                            }

        if not placements:
            return {
                'success': False,
                'racks': list(racks_by_kode.values()),
                'placements': [],
                'stats': {'rack_count': len(racks_by_kode), 'placement_count': 0, 'unique_plu_count': 0},
                'error': f"File '{base_name}' tidak memiliki baris penempatan PLU pada blok Detail Modis.",
                'is_locked': False,
            }

        racks = list(racks_by_kode.values())
        unique_plu_norm = {p['plu_norm'] for p in placements if p.get('plu_norm')}
        return {
            'success': True,
            'racks': racks,
            'placements': placements,
            'stats': {
                'rack_count': len(racks),
                'placement_count': len(placements),
                'unique_plu_count': len(unique_plu_norm),
            },
        }
    except Exception as e:
        if _is_file_lock_exception(e):
            return {
                'success': False,
                'racks': [],
                'placements': [],
                'stats': empty_stats,
                'error': _file_lock_message(resolved_path),
                'is_locked': True,
            }
        return {
            'success': False,
            'racks': [],
            'placements': [],
            'stats': empty_stats,
            'error': f"Gagal mem-parsing Master MODIS: {e}",
            'is_locked': False,
        }
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:
                pass
