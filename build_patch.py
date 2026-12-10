"""
Packager Patch Update 1-Detik (~150 KB) untuk Pareto Studio v3.4+.
Menghasilkan file ringan dist/Pareto_Update_v<APP_VERSION>.zip berisi:
  - manifest.json (format, versi, min_base_runtime, release_notes, SHA-256 setiap file)
  - src/*.py (terverifikasi py_compile)
  - frontend/**/* (terverifikasi 0 CDN & tailwind.min.css terkompilasi)

TIDAK PERNAH menyertakan folder data/ atau database pareto_store.db.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import py_compile
import sys
import zipfile
from typing import Dict, Optional

from src.updater import (
    FORBIDDEN_CDN_RE,
    PATCH_FORMAT_ID,
    compute_file_sha256,
    validate_patch_zip,
)
from src.version import APP_RELEASE_NOTES, APP_VERSION, BASE_RUNTIME_VERSION

EXCLUDED_FRONTEND_REL = {
    "frontend/css/input.css",
}


def _collect_patch_files(workspace: str) -> Dict[str, str]:
    """Mengumpulkan daftar pasangan {rel_posix_path: abs_path} untuk src/ dan frontend/."""
    collected: Dict[str, str] = {}

    src_dir = os.path.join(workspace, "src")
    if not os.path.isdir(src_dir):
        raise FileNotFoundError(f"Folder src/ tidak ditemukan di {workspace}")

    for root, dirs, files in os.walk(src_dir):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__" and not d.startswith("."))
        for fname in sorted(files):
            if not fname.lower().endswith(".py"):
                continue
            abs_p = os.path.join(root, fname)
            py_compile.compile(abs_p, doraise=True)
            rel_p = os.path.relpath(abs_p, workspace).replace("\\", "/")
            collected[rel_p] = abs_p

    fe_dir = os.path.join(workspace, "frontend")
    if not os.path.isdir(fe_dir):
        raise FileNotFoundError(f"Folder frontend/ tidak ditemukan di {workspace}")

    tw_css = os.path.join(fe_dir, "css", "tailwind.min.css")
    if not os.path.isfile(tw_css) or os.path.getsize(tw_css) < 2048:
        raise RuntimeError(f"frontend/css/tailwind.min.css hilang atau tidak valid: {tw_css}")
    with open(tw_css, "r", encoding="utf-8") as f:
        tw_txt = f.read()
    if "@tailwind base" in tw_txt or "@tailwind utilities" in tw_txt:
        raise RuntimeError("frontend/css/tailwind.min.css belum dikompilasi.")

    for root, dirs, files in os.walk(fe_dir):
        dirs[:] = sorted(d for d in dirs if d not in ("node_modules", "__pycache__") and not d.startswith("."))
        for fname in sorted(files):
            if fname.startswith(".") or fname.lower().endswith(".map"):
                continue
            abs_p = os.path.join(root, fname)
            rel_p = os.path.relpath(abs_p, workspace).replace("\\", "/")
            if rel_p in EXCLUDED_FRONTEND_REL:
                continue
            if fname.lower().endswith((".html", ".css", ".js")):
                with open(abs_p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                m = FORBIDDEN_CDN_RE.search(txt)
                if m:
                    raise RuntimeError(
                        f"URL eksternal terdeteksi di {rel_p}: {m.group(0)} (harus 100% offline!)."
                    )
            collected[rel_p] = abs_p

    return collected


def build_patch(
    output_path: Optional[str] = None,
    version: Optional[str] = None,
    release_notes: Optional[str] = None,
    min_base_runtime: Optional[str] = None,
    workspace: Optional[str] = None,
) -> Dict[str, object]:
    ws = os.path.abspath(workspace or os.path.dirname(os.path.abspath(__file__)))
    ver = str(version or APP_VERSION).strip()
    notes = str(release_notes if release_notes is not None else APP_RELEASE_NOTES).strip()
    min_rt = str(min_base_runtime or BASE_RUNTIME_VERSION).strip()

    if not output_path:
        dist_dir = os.path.join(ws, "dist")
        os.makedirs(dist_dir, exist_ok=True)
        output_path = os.path.join(dist_dir, f"Pareto_Update_v{ver}.zip")
    else:
        output_path = os.path.abspath(output_path)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

    file_map = _collect_patch_files(ws)
    sha_map = {rel: compute_file_sha256(abs_p) for rel, abs_p in sorted(file_map.items())}

    manifest = {
        "format": PATCH_FORMAT_ID,
        "version": ver,
        "min_base_runtime": min_rt,
        "built_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "release_notes": notes,
        "files": sha_map,
    }

    tmp_zip = output_path + ".tmp"
    if os.path.exists(tmp_zip):
        os.remove(tmp_zip)

    with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8"))
        for rel, abs_p in sorted(file_map.items()):
            zf.write(abs_p, rel)

    # Self-validasi menyeluruh (CRC, SHA-256, py_compile, 0-CDN, kompatibilitas runtime)
    val = validate_patch_zip(tmp_zip, base_runtime_version=min_rt)
    if not val.get("valid"):
        if os.path.exists(tmp_zip):
            os.remove(tmp_zip)
        raise RuntimeError(f"Self-validasi patch gagal: {val.get('error')}")

    os.replace(tmp_zip, output_path)
    size_bytes = os.path.getsize(output_path)

    return {
        "success": True,
        "output_path": output_path,
        "version": ver,
        "min_base_runtime": min_rt,
        "file_count": len(file_map),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
    }


def main():
    parser = argparse.ArgumentParser(description="Buat file Patch Update ringan Pareto Studio (.zip).")
    parser.add_argument("--version", default=None, help="Override versi patch (default dari src/version.py)")
    parser.add_argument("--notes", default=None, help="Catatan rilis patch")
    parser.add_argument("--min-runtime", default=None, help="Minimum versi runtime base installer")
    parser.add_argument("--output", default=None, help="Path file output .zip")
    args = parser.parse_args()

    res = build_patch(
        output_path=args.output,
        version=args.version,
        release_notes=args.notes,
        min_base_runtime=args.min_runtime,
    )
    print("=" * 64)
    print(f" PATCH UPDATE PARETO STUDIO v{res['version']} BERHASIL DIBUAT!")
    print("=" * 64)
    print(f" File Patch       : {res['output_path']}")
    print(f" Total File       : {res['file_count']} file (SHA-256 + py_compile + 0-CDN: OK)")
    print(f" Ukuran File      : {res['size_kb']} KB ({res['size_bytes']:,} bytes)")
    print(f" Min Base Runtime : v{res['min_base_runtime']}")
    print(" Cara Pasang Toko : Buka aplikasi -> klik 'Update' -> pilih file .zip ini!")
    print("=" * 64)


if __name__ == "__main__":
    main()
