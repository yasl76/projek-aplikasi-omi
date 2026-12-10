"""
Mesin In-App 1-Klik Updater (Offline Hot-Patch + Rollback + Auto-Rollback Anti-Crash)
untuk Pareto Studio.

Keamanan ketat:
1. Hanya menerima arsip ZIP berformat manifest.json ('pareto_studio_patch').
2. Anti path-traversal & whitelist folder ketat (hanya manifest.json, src/, frontend/, assets/).
   TIDAK PERNAH menyentuh folder data/ atau pareto_store.db.
3. Verifikasi integritas ZIP (testzip), SHA-256 setiap file, py_compile setiap file .py,
   dan pemindaian 0 URL CDN eksternal pada aset frontend/.
4. Atomic swap dengan cadangan prev/ untuk Rollback 1-klik & Auto-Rollback otomatis jika gagal startup.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import py_compile
import re
import shutil
import socket
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import Any, Dict, List, Optional

from src.version import (
    APP_RELEASE_NOTES,
    APP_VERSION,
    BASE_RUNTIME_VERSION,
    GITHUB_REPO,
    is_runtime_compatible,
    is_version_newer,
)

PATCH_FORMAT_ID = "pareto_studio_patch"
ALLOWED_TOP_DIRS = ("src", "frontend", "assets")
MAX_GITHUB_PATCH_BYTES = 25 * 1024 * 1024
DEFAULT_GITHUB_CHECK_TIMEOUT = 15
DEFAULT_GITHUB_DOWNLOAD_TIMEOUT = 45

FORBIDDEN_CDN_RE = re.compile(
    r"(https?://(?!www\.w3\.org/)|//cdn\.|cdn\.tailwindcss\.com|fonts\.googleapis\.com|unpkg\.com|jsdelivr\.net)",
    re.IGNORECASE,
)


def _is_dir_writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, f".upd_probe_{os.getpid()}")
        with open(probe, "w", encoding="ascii") as f:
            f.write("ok")
        if os.path.exists(probe):
            os.remove(probe)
        return True
    except Exception:
        return False


def get_override_base_dir() -> str:
    """
    Menentukan direktori penyimpanan patch (app_override):
    1. PARETO_OVERRIDE_DIR env var (untuk isolasi tes / kustom)
    2. Frozen mode: <exe_dir>/app_override jika writable, fallback ke %APPDATA%/SistemParetoToko/app_override
    3. Dev mode: <project_root>/app_override
    """
    env_dir = os.environ.get("PARETO_OVERRIDE_DIR")
    if env_dir and str(env_dir).strip():
        return os.path.abspath(str(env_dir).strip())

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        local_override = os.path.join(exe_dir, "app_override")
        if _is_dir_writable(local_override):
            return local_override
        appdata = os.environ.get("APPDATA") or os.path.join(
            os.environ.get("USERPROFILE", os.path.expanduser("~")), "AppData", "Roaming"
        )
        return os.path.join(appdata, "SistemParetoToko", "app_override")

    env_root = os.environ.get("PARETO_APP_ROOT")
    if env_root and str(env_root).strip():
        return os.path.join(os.path.abspath(str(env_root).strip()), "app_override")
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(project_root, "app_override")


def get_active_override_dir(base_dir: Optional[str] = None) -> str:
    root = base_dir or get_override_base_dir()
    return os.path.join(root, "active")


def get_prev_override_dir(base_dir: Optional[str] = None) -> str:
    root = base_dir or get_override_base_dir()
    return os.path.join(root, "prev")


def get_pending_boot_path(base_dir: Optional[str] = None) -> str:
    root = base_dir or get_override_base_dir()
    return os.path.join(root, "pending_boot.json")


def compute_file_sha256(file_path: str) -> str:
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _read_json_safe(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _is_safe_patch_relpath(rel_path: str) -> bool:
    """
    Hanya mengizinkan file bersih: 'manifest.json', atau path di bawah src/, frontend/, assets/.
    Menolak path traversal ('..'), path absolut, drive letter, dan file di folder data/.
    """
    norm = str(rel_path or "").replace("\\", "/").strip()
    if not norm or norm.startswith("/") or ":" in norm:
        return False
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return False
    if parts == ["manifest.json"]:
        return True
    if parts[0] not in ALLOWED_TOP_DIRS:
        return False
    return True


def _validate_extracted_staging(staging_dir: str, manifest: Dict[str, Any]) -> None:
    files_map = manifest.get("files")
    if not isinstance(files_map, dict) or not files_map:
        raise ValueError("manifest.json tidak memiliki daftar 'files' yang valid.")

    # 1. Verifikasi SHA-256 setiap file yang terdaftar
    for rel_path, expected_sha in files_map.items():
        if not _is_safe_patch_relpath(rel_path) or rel_path == "manifest.json":
            raise ValueError(f"Path file tidak diizinkan dalam manifest: {rel_path}")
        abs_path = os.path.join(staging_dir, rel_path.replace("/", os.sep))
        if not os.path.isfile(abs_path):
            raise ValueError(f"File wajib hilang di dalam patch: {rel_path}")
        actual_sha = compute_file_sha256(abs_path)
        if actual_sha != str(expected_sha or "").strip().lower():
            raise ValueError(
                f"Checksum SHA-256 tidak cocok untuk '{rel_path}' (file rusak atau dimodifikasi)."
            )

    # 2. Verifikasi kompilasi sintaks setiap file Python (.py)
    src_dir = os.path.join(staging_dir, "src")
    if os.path.isdir(src_dir):
        if not os.path.isfile(os.path.join(src_dir, "api.py")):
            raise ValueError("Patch src/ tidak lengkap (src/api.py tidak ditemukan).")
        for root, _, files in os.walk(src_dir):
            for fn in files:
                if fn.lower().endswith(".py"):
                    fpath = os.path.join(root, fn)
                    try:
                        py_compile.compile(fpath, doraise=True)
                    except py_compile.PyCompileError as exc:
                        raise ValueError(f"Sintaks Python tidak valid pada {fn}: {exc}") from exc

    # 3. Verifikasi aset frontend offline (0 CDN & tailwind.min.css terkompilasi)
    fe_dir = os.path.join(staging_dir, "frontend")
    if os.path.isdir(fe_dir):
        idx_html = os.path.join(fe_dir, "index.html")
        tw_css = os.path.join(fe_dir, "css", "tailwind.min.css")
        if not os.path.isfile(idx_html):
            raise ValueError("Patch frontend/ tidak lengkap (frontend/index.html tidak ditemukan).")
        if not os.path.isfile(tw_css) or os.path.getsize(tw_css) < 2048:
            raise ValueError("Patch frontend/ kehilangan CSS offline tailwind.min.css yang valid.")
        with open(tw_css, "r", encoding="utf-8") as f:
            tw_txt = f.read()
        if "@tailwind base" in tw_txt or "@tailwind utilities" in tw_txt:
            raise ValueError("tailwind.min.css di dalam patch belum dikompilasi.")

        for root, _, files in os.walk(fe_dir):
            for fn in files:
                if not fn.lower().endswith((".html", ".css", ".js")):
                    continue
                fpath = os.path.join(root, fn)
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                m = FORBIDDEN_CDN_RE.search(txt)
                if m:
                    raise ValueError(
                        f"Patch ditolak: ditemukan URL eksternal ({m.group(0)}) di {fn}. Aplikasi harus 100% offline."
                    )


def validate_patch_zip(
    zip_path: str,
    base_runtime_version: str = BASE_RUNTIME_VERSION,
) -> Dict[str, Any]:
    """
    Memvalidasi arsip patch secara menyeluruh tanpa memodifikasi instalasi aktif.
    """
    if not zip_path or not os.path.isfile(zip_path):
        return {"valid": False, "error": "File update (.zip) tidak ditemukan."}

    if not zipfile.is_zipfile(zip_path):
        return {"valid": False, "error": "File yang dipilih bukan arsip ZIP yang valid."}

    with tempfile.TemporaryDirectory(prefix="pareto_patch_val_") as tmp_dir:
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                bad_crc = zf.testzip()
                if bad_crc is not None:
                    return {"valid": False, "error": f"Arsip ZIP korup pada file: {bad_crc}"}

                names = zf.namelist()
                if "manifest.json" not in names:
                    return {
                        "valid": False,
                        "error": (
                            "File ini bukan paket Patch Update Pareto Studio "
                            "(manifest.json tidak ditemukan). Pastikan Anda memilih file Pareto_Update_v*.zip."
                        ),
                    }

                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    if not _is_safe_patch_relpath(info.filename):
                        return {
                            "valid": False,
                            "error": f"Patch ditolak karena path tidak aman/di luar izin: {info.filename}",
                        }

                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                if not isinstance(manifest, dict) or manifest.get("format") != PATCH_FORMAT_ID:
                    return {
                        "valid": False,
                        "error": "Format manifest.json tidak dikenali sebagai Patch Pareto Studio.",
                    }

                patch_ver = str(manifest.get("version") or "").strip()
                if not patch_ver:
                    return {"valid": False, "error": "Versi patch pada manifest.json kosong."}

                min_rt = str(manifest.get("min_base_runtime") or "").strip()
                if min_rt and not is_runtime_compatible(min_rt, base_runtime_version):
                    return {
                        "valid": False,
                        "requires_full_installer": True,
                        "error": (
                            f"Patch v{patch_ver} membutuhkan runtime installer dasar minimal v{min_rt} "
                            f"(saat ini v{base_runtime_version}). Jalankan Full Installer terbaru 1x."
                        ),
                    }

                # Ekstrak manual hanya file aman (menghindari perilaku extractall pada path tak terduga)
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    rel_clean = info.filename.replace("\\", "/").lstrip("/")
                    dest_path = os.path.join(tmp_dir, rel_clean.replace("/", os.sep))
                    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                    with zf.open(info, "r") as src_f, open(dest_path, "wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)

            _validate_extracted_staging(tmp_dir, manifest)
            return {
                "valid": True,
                "manifest": manifest,
                "version": manifest["version"],
                "file_count": len(manifest.get("files", {})),
                "release_notes": str(manifest.get("release_notes") or ""),
            }
        except ValueError as ve:
            return {"valid": False, "error": str(ve)}
        except Exception as exc:
            return {"valid": False, "error": f"Gagal memvalidasi patch: {exc}"}


def apply_patch_zip(
    zip_path: str,
    override_base_dir: Optional[str] = None,
    base_runtime_version: str = BASE_RUNTIME_VERSION,
) -> Dict[str, Any]:
    """
    Memvalidasi dan menerapkan patch secara atomik ke app_override/active/
    dengan cadangan otomatis ke app_override/prev/ dan penanda pending_boot.json.
    TIDAK PERNAH menyentuh database pareto_store.db.
    """
    val = validate_patch_zip(zip_path, base_runtime_version=base_runtime_version)
    if not val.get("valid"):
        return {
            "success": False,
            "error": val.get("error", "Validasi patch gagal."),
            "requires_full_installer": bool(val.get("requires_full_installer", False)),
        }

    root = override_base_dir or get_override_base_dir()
    os.makedirs(root, exist_ok=True)
    active_dir = get_active_override_dir(root)
    prev_dir = get_prev_override_dir(root)
    staging_dir = os.path.join(root, "staging")

    if os.path.exists(staging_dir):
        shutil.rmtree(staging_dir, ignore_errors=True)
    os.makedirs(staging_dir, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel_clean = info.filename.replace("\\", "/").lstrip("/")
                if not _is_safe_patch_relpath(rel_clean):
                    raise ValueError(f"Path tidak aman: {rel_clean}")
                dest_path = os.path.join(staging_dir, rel_clean.replace("/", os.sep))
                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                with zf.open(info, "r") as src_f, open(dest_path, "wb") as dst_f:
                    shutil.copyfileobj(src_f, dst_f)

        manifest = val["manifest"]
        _validate_extracted_staging(staging_dir, manifest)

        # Catat waktu pemasangan pada manifest lokal
        applied_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        manifest_local = dict(manifest)
        manifest_local["applied_at"] = applied_at
        manifest_local["source_filename"] = os.path.basename(zip_path)
        with open(os.path.join(staging_dir, "manifest.json"), "w", encoding="utf-8") as mf:
            json.dump(manifest_local, mf, indent=2, ensure_ascii=False)

        prev_manifest = _read_json_safe(os.path.join(active_dir, "manifest.json"))
        prev_version = prev_manifest.get("version") if prev_manifest else os.environ.get("PARETO_BASE_VERSION", APP_VERSION)

        # Atomic backup active -> prev, lalu staging -> active
        if os.path.exists(prev_dir):
            shutil.rmtree(prev_dir, ignore_errors=True)
        if os.path.exists(active_dir):
            os.replace(active_dir, prev_dir)
        os.replace(staging_dir, active_dir)

        # Tulis penanda pending_boot.json untuk Auto-Rollback jika versi baru gagal boot
        pending_payload = {
            "version": manifest["version"],
            "previous_version": prev_version,
            "applied_at": applied_at,
            "attempts": 0,
        }
        with open(get_pending_boot_path(root), "w", encoding="utf-8") as pf:
            json.dump(pending_payload, pf, indent=2)

        return {
            "success": True,
            "new_version": manifest["version"],
            "previous_version": prev_version,
            "file_count": int(val.get("file_count", 0)),
            "release_notes": str(manifest.get("release_notes") or ""),
            "applied_at": applied_at,
            "override_dir": active_dir,
            "restart_required": True,
            "message": f"Update ke v{manifest['version']} siap! Aplikasi akan restart otomatis untuk menerapkan pembaruan.",
        }
    except Exception as exc:
        if os.path.exists(staging_dir):
            shutil.rmtree(staging_dir, ignore_errors=True)
        return {"success": False, "error": f"Gagal menerapkan patch: {exc}"}


def rollback_last_patch(override_base_dir: Optional[str] = None) -> Dict[str, Any]:
    """
    Mengembalikan versi aplikasi ke patch sebelumnya (prev/) atau ke versi bawaan installer (.exe).
    """
    root = override_base_dir or get_override_base_dir()
    active_dir = get_active_override_dir(root)
    prev_dir = get_prev_override_dir(root)
    pending_file = get_pending_boot_path(root)

    base_ver = os.environ.get("PARETO_BASE_VERSION", APP_VERSION)

    if os.path.exists(pending_file):
        try:
            os.remove(pending_file)
        except Exception:
            pass

    if os.path.isdir(prev_dir) and os.path.isfile(os.path.join(prev_dir, "manifest.json")):
        prev_manifest = _read_json_safe(os.path.join(prev_dir, "manifest.json")) or {}
        if os.path.exists(active_dir):
            shutil.rmtree(active_dir, ignore_errors=True)
        os.replace(prev_dir, active_dir)
        target_ver = str(prev_manifest.get("version") or base_ver)
        return {
            "success": True,
            "mode": "previous_patch",
            "rolled_back_to": target_ver,
            "restart_required": True,
            "message": f"Berhasil dikembalikan ke patch sebelumnya (v{target_ver}). Restart aplikasi untuk menerapkan.",
        }

    if os.path.exists(active_dir):
        shutil.rmtree(active_dir, ignore_errors=True)
        return {
            "success": True,
            "mode": "base_installer",
            "rolled_back_to": base_ver,
            "restart_required": True,
            "message": f"Patch dibersihkan. Aplikasi dikembalikan ke versi bawaan installer (v{base_ver}).",
        }

    return {
        "success": False,
        "error": "Saat ini aplikasi berjalan di versi bawaan installer (belum ada patch untuk dikembalikan).",
    }


def mark_boot_healthy(override_base_dir: Optional[str] = None) -> None:
    """Dipanggil setelah aplikasi & JsApi berhasil inisialisasi tanpa crash."""
    root = override_base_dir or get_override_base_dir()
    pending_file = get_pending_boot_path(root)
    if os.path.isfile(pending_file):
        try:
            os.remove(pending_file)
        except Exception:
            pass


def check_and_handle_pending_boot(override_base_dir: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Anti-Brick Auto-Rollback Guard saat startup (dipanggil oleh main.py SEBELUM memuat src.*):
    - Jika pending_boot.json ada dengan attempts == 0 -> naikkan attempts = 1 (percobaan boot pertama).
    - Jika pending_boot.json ada dengan attempts >= 1 -> artinya boot sebelumnya CRASH sebelum
      mark_boot_healthy() tercapai -> otomatis rollback ke versi sebelumnya / bawaan .exe!
    """
    root = override_base_dir or get_override_base_dir()
    pending_file = get_pending_boot_path(root)
    data = _read_json_safe(pending_file)
    if not data:
        return None

    attempts = int(data.get("attempts", 0) or 0)
    if attempts >= 1:
        # Boot sebelumnya gagal/crash! Rollback otomatis!
        rb = rollback_last_patch(root)
        return {"auto_rolled_back": True, "failed_version": data.get("version"), "rollback": rb}

    data["attempts"] = attempts + 1
    try:
        with open(pending_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass
    return {"auto_rolled_back": False, "verifying_version": data.get("version")}


def resolve_active_patch_dir(
    base_version: str,
    override_base_dir: Optional[str] = None,
) -> Optional[str]:
    """
    Mengembalikan path app_override/active/ JIKA ada manifest.json valid yang
    versinya > base_version (atau >= base_version saat ada patch eksplisit di dev/frozen).
    Jika full installer baru (base_version > patch_version) telah dipasang, patch lama diabaikan!
    """
    root = override_base_dir or get_override_base_dir()
    active_dir = get_active_override_dir(root)
    manifest = _read_json_safe(os.path.join(active_dir, "manifest.json"))
    if not manifest or manifest.get("format") != PATCH_FORMAT_ID:
        return None
    patch_ver = str(manifest.get("version") or "").strip()
    if not patch_ver:
        return None
    min_rt = str(manifest.get("min_base_runtime") or "").strip()
    if min_rt and not is_runtime_compatible(min_rt, BASE_RUNTIME_VERSION):
        return None
    # Jika base installer lebih baru daripada patch lama, abaikan patch usang
    if is_version_newer(base_version, patch_ver):
        return None
    return active_dir


def get_update_status(override_base_dir: Optional[str] = None) -> Dict[str, Any]:
    """Mengembalikan informasi lengkap status versi & patch untuk ditampilkan di Modal Update UI."""
    root = override_base_dir or get_override_base_dir()
    active_dir = get_active_override_dir(root)
    prev_dir = get_prev_override_dir(root)
    active_manifest = _read_json_safe(os.path.join(active_dir, "manifest.json"))
    prev_manifest = _read_json_safe(os.path.join(prev_dir, "manifest.json"))
    pending_boot = _read_json_safe(get_pending_boot_path(root))

    base_version = os.environ.get("PARETO_BASE_VERSION", APP_VERSION)
    running_override = os.environ.get("PARETO_ACTIVE_OVERRIDE_DIR", "")
    is_patched_running = bool(running_override and os.path.isdir(running_override))

    active_patch_ver = active_manifest.get("version") if active_manifest else None
    has_pending_restart = bool(
        active_patch_ver
        and (active_patch_ver != APP_VERSION or (pending_boot and int(pending_boot.get("attempts", 0)) == 0))
    )

    can_rollback = bool(
        (active_manifest is not None)
        or (prev_manifest is not None)
        or is_patched_running
    )

    return {
        "success": True,
        "current_version": APP_VERSION,
        "base_version": base_version,
        "base_runtime": BASE_RUNTIME_VERSION,
        "release_notes": APP_RELEASE_NOTES,
        "is_patched": is_patched_running,
        "active_patch_version": active_patch_ver,
        "active_patch_applied_at": active_manifest.get("applied_at") if active_manifest else None,
        "active_patch_notes": active_manifest.get("release_notes") if active_manifest else None,
        "previous_patch_version": prev_manifest.get("version") if prev_manifest else None,
        "has_pending_restart": has_pending_restart,
        "can_rollback": can_rollback,
        "override_root": root,
        "auto_rolled_back_from": os.environ.get("PARETO_AUTO_ROLLBACK_FROM") or None,
        "github_repo": get_github_repo(),
    }


# =============================================================================
# ON-DEMAND GITHUB RELEASES UPDATER (v3.5.3+, 100% OFFLINE-FIRST SAFE)
# =============================================================================


def get_github_repo(repo: Optional[str] = None) -> str:
    """Mengembalikan slug repository GitHub ('owner/repo') untuk sumber update online opsional."""
    raw = str(repo or os.environ.get("PARETO_GITHUB_REPO") or GITHUB_REPO or "").strip().strip("/")
    return raw or GITHUB_REPO


def _normalize_tag_version(tag: str) -> str:
    raw = str(tag or "").strip()
    if raw.lower().startswith("v"):
        raw = raw[1:].strip()
    return raw


def _is_allowed_github_url(url: str) -> bool:
    """
    Whitelist ketat HTTPS hanya untuk domain resmi GitHub & GitHub Release Assets.
    Menolak skema non-HTTPS, kredensial tertanam, dan host eksternal lain.
    """
    try:
        parsed = urllib.parse.urlparse(str(url or "").strip())
    except Exception:
        return False
    if parsed.scheme.lower() != "https":
        return False
    if parsed.username or parsed.password:
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    return host in ("api.github.com", "github.com") or host.endswith(".githubusercontent.com")


class _SafeGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Memastikan setiap loncatan HTTP redirect (301/302/307/308) tetap berada di domain resmi GitHub."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_allowed_github_url(newurl):
            raise ValueError(f"Redirect ke domain tidak diizinkan ditolak: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _select_patch_asset(assets: Any) -> Optional[Dict[str, Any]]:
    """Memilih aset ZIP patch Pareto Studio (prioritas Pareto_Update_*.zip) dari daftar aset GitHub Release."""
    if not isinstance(assets, list):
        return None
    preferred: List[Dict[str, Any]] = []
    fallback: List[Dict[str, Any]] = []
    for item in assets:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        dl_url = str(item.get("browser_download_url") or "").strip()
        if not name.lower().endswith(".zip") or not dl_url:
            continue
        if name.lower().startswith("pareto_update_"):
            preferred.append(item)
        elif "update" in name.lower() or "patch" in name.lower():
            fallback.append(item)
    if preferred:
        return preferred[0]
    if fallback:
        return fallback[0]
    return None


def _extract_asset_sha256(asset: Optional[Dict[str, Any]]) -> str:
    """Mengekstrak checksum SHA-256 jika GitHub API menyediakan field digest ('sha256:...')."""
    if not isinstance(asset, dict):
        return ""
    digest = str(asset.get("digest") or "").strip().lower()
    if digest.startswith("sha256:"):
        candidate = digest.split(":", 1)[1].strip()
        if re.fullmatch(r"[0-9a-f]{64}", candidate):
            return candidate
    return ""


def _build_github_ssl_context() -> ssl.SSLContext:
    """
    Membangun SSLContext HTTPS yang menggabungkan Windows OS certificate store
    dengan bundle CA Mozilla (certifi) agar koneksi ke GitHub selalu berhasil
    di komputer toko Windows (termasuk mode frozen PyInstaller .exe).
    """
    ctx = ssl.create_default_context()
    try:
        import certifi  # type: ignore

        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            ctx.load_verify_locations(cafile=cafile)
    except Exception:
        pass
    return ctx


def _build_github_opener() -> urllib.request.OpenerDirector:
    https_handler = urllib.request.HTTPSHandler(context=_build_github_ssl_context())
    return urllib.request.build_opener(https_handler, _SafeGitHubRedirectHandler())


def _is_ssl_error(exc: BaseException) -> bool:
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ssl.SSLError) or isinstance(exc, ssl.SSLError):
        return True
    txt = str(reason or exc).lower()
    return "certificate_verify_failed" in txt or "ssl:" in txt or "issuer certificate" in txt


def check_github_update(
    repo: Optional[str] = None,
    current_version: Optional[str] = None,
    timeout: int = DEFAULT_GITHUB_CHECK_TIMEOUT,
) -> Dict[str, Any]:
    """
    Memeriksa rilis terbaru secara on-demand dari GitHub Releases (tanpa menyentuh internet saat startup).
    Aman dipanggil saat komputer toko sedang offline — mengembalikan pesan Bahasa Indonesia yang jelas.
    """
    repo_slug = get_github_repo(repo)
    cur_ver = str(current_version or APP_VERSION).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo_slug):
        return {
            "success": False,
            "repo": repo_slug,
            "current_version": cur_ver,
            "error": f"Format repository GitHub tidak valid: '{repo_slug}'.",
        }

    api_url = f"https://api.github.com/repos/{repo_slug}/releases/latest"
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Pareto-Studio/{cur_ver}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )

    try:
        opener = _build_github_opener()
        with opener.open(req, timeout=timeout) as resp:
            raw_bytes = resp.read(2 * 1024 * 1024)
        release_data = json.loads(raw_bytes.decode("utf-8"))
        if not isinstance(release_data, dict):
            return {
                "success": False,
                "repo": repo_slug,
                "current_version": cur_ver,
                "error": "Respon GitHub Releases tidak valid.",
            }
    except urllib.error.HTTPError as he:
        if he.code == 404:
            return {
                "success": False,
                "repo": repo_slug,
                "current_version": cur_ver,
                "http_status": 404,
                "error": (
                    f"Belum ada rilis resmi di GitHub Releases ({repo_slug}). "
                    "Pastikan rilis patch sudah dipublikasikan atau gunakan tombol Pilih File Update (.zip)."
                ),
            }
        if he.code in (403, 429):
            return {
                "success": False,
                "repo": repo_slug,
                "current_version": cur_ver,
                "http_status": he.code,
                "error": (
                    "Batas permintaan GitHub API sementara penuh. "
                    "Coba lagi beberapa menit lagi atau pasang file update (.zip) secara manual."
                ),
            }
        return {
            "success": False,
            "repo": repo_slug,
            "current_version": cur_ver,
            "http_status": he.code,
            "error": f"Gagal memeriksa update dari GitHub (HTTP {he.code}).",
        }
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        if _is_ssl_error(exc):
            return {
                "success": False,
                "repo": repo_slug,
                "current_version": cur_ver,
                "ssl_error": True,
                "detail": str(reason),
                "error": (
                    f"Gagal verifikasi sertifikat HTTPS GitHub ({reason}). "
                    "Pastikan tanggal & jam Windows sudah benar, atau pasang update secara offline lewat Pilih File Update (.zip)."
                ),
            }
        return {
            "success": False,
            "repo": repo_slug,
            "current_version": cur_ver,
            "offline": True,
            "detail": str(reason),
            "error": (
                "Tidak dapat terhubung ke GitHub (komputer sedang offline atau koneksi internet tidak tersedia). "
                "Anda tetap bisa memasang update secara offline lewat tombol Pilih File Update (.zip)."
            ),
        }
    except Exception as exc:
        return {
            "success": False,
            "repo": repo_slug,
            "current_version": cur_ver,
            "error": f"Gagal membaca informasi rilis GitHub: {exc}",
        }

    tag_name = str(release_data.get("tag_name") or "").strip()
    latest_ver = _normalize_tag_version(tag_name)
    release_name = str(release_data.get("name") or tag_name or f"v{latest_ver}").strip()
    release_notes = str(release_data.get("body") or "").strip()
    if len(release_notes) > 1500:
        release_notes = release_notes[:1497] + "..."
    published_at = str(release_data.get("published_at") or "").strip()

    asset = _select_patch_asset(release_data.get("assets"))
    download_url = str(asset.get("browser_download_url") or "").strip() if asset else ""
    if download_url and not _is_allowed_github_url(download_url):
        asset = None
        download_url = ""

    asset_name = str(asset.get("name") or "").strip() if asset else ""
    asset_size_bytes = int(asset.get("size", 0) or 0) if asset else 0
    asset_size_kb = round(asset_size_bytes / 1024.0, 1) if asset_size_bytes > 0 else 0.0
    asset_sha256 = _extract_asset_sha256(asset)

    update_available = bool(latest_ver and is_version_newer(latest_ver, cur_ver))
    if update_available and asset:
        msg = (
            f"Tersedia versi baru v{latest_ver} di GitHub ({asset_name}, {asset_size_kb} KB). "
            "Klik Unduh & Pasang untuk memperbarui aplikasi."
        )
    elif update_available and not asset:
        msg = (
            f"Versi baru v{latest_ver} ditemukan di GitHub, namun file patch Pareto_Update_*.zip "
            "belum selesai dilampirkan. Tunggu 1-2 menit lalu cek ulang, atau pasang file .zip manual."
        )
    else:
        msg = f"Aplikasi Anda sudah menggunakan versi terbaru (v{cur_ver})."

    return {
        "success": True,
        "repo": repo_slug,
        "current_version": cur_ver,
        "latest_version": latest_ver,
        "tag_name": tag_name,
        "release_name": release_name,
        "release_notes": release_notes,
        "published_at": published_at,
        "update_available": update_available,
        "has_patch_asset": asset is not None,
        "asset_name": asset_name,
        "asset_size_bytes": asset_size_bytes,
        "asset_size_kb": asset_size_kb,
        "download_url": download_url,
        "asset_sha256": asset_sha256,
        "message": msg,
    }


def download_and_apply_github_update(
    download_url: Optional[str] = None,
    expected_version: Optional[str] = None,
    expected_sha256: Optional[str] = None,
    repo: Optional[str] = None,
    override_base_dir: Optional[str] = None,
    base_runtime_version: str = BASE_RUNTIME_VERSION,
    timeout: int = DEFAULT_GITHUB_DOWNLOAD_TIMEOUT,
) -> Dict[str, Any]:
    """
    Mengunduh arsip Pareto_Update_v*.zip resmi dari GitHub Releases ke direktori sementara,
    memverifikasi integritasnya (SHA-256, py_compile, 0-CDN, kompatibilitas runtime),
    lalu menerapkannya secara atomik melalui apply_patch_zip() tanpa menyentuh pareto_store.db.
    """
    repo_slug = get_github_repo(repo)
    target_url = str(download_url or "").strip()
    target_ver = _normalize_tag_version(expected_version or "")
    target_sha = str(expected_sha256 or "").strip().lower()

    if not target_url:
        chk = check_github_update(repo=repo_slug)
        if not chk.get("success"):
            return chk
        if not chk.get("has_patch_asset") or not chk.get("download_url"):
            return {
                "success": False,
                "repo": repo_slug,
                "error": (
                    "Rilis terbaru di GitHub belum memiliki lampiran file Pareto_Update_*.zip. "
                    "Tunggu proses rilis selesai atau gunakan tombol Pilih File Update (.zip)."
                ),
            }
        target_url = str(chk["download_url"])
        if not target_ver:
            target_ver = str(chk.get("latest_version") or "")
        if not target_sha:
            target_sha = str(chk.get("asset_sha256") or "")

    if not _is_allowed_github_url(target_url):
        return {
            "success": False,
            "repo": repo_slug,
            "error": "URL unduhan ditolak: hanya domain resmi HTTPS GitHub yang diizinkan.",
        }

    req = urllib.request.Request(
        target_url,
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": f"Pareto-Studio/{APP_VERSION}",
        },
        method="GET",
    )

    with tempfile.TemporaryDirectory(prefix="pareto_gh_upd_") as tmp_dir:
        filename = os.path.basename(urllib.parse.urlparse(target_url).path) or "Pareto_Update_github.zip"
        if not filename.lower().endswith(".zip"):
            filename += ".zip"
        zip_path = os.path.join(tmp_dir, filename)

        try:
            opener = _build_github_opener()
            hasher = hashlib.sha256()
            total_bytes = 0
            with opener.open(req, timeout=timeout) as resp, open(zip_path, "wb") as out_f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_GITHUB_PATCH_BYTES:
                        return {
                            "success": False,
                            "repo": repo_slug,
                            "error": "Ukuran file update melebihi batas aman (25 MB) dan dibatalkan.",
                        }
                    hasher.update(chunk)
                    out_f.write(chunk)
        except urllib.error.HTTPError as he:
            return {
                "success": False,
                "repo": repo_slug,
                "http_status": he.code,
                "error": f"Gagal mengunduh file patch dari GitHub (HTTP {he.code}).",
            }
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if _is_ssl_error(exc):
                return {
                    "success": False,
                    "repo": repo_slug,
                    "ssl_error": True,
                    "detail": str(reason),
                    "error": (
                        f"Gagal verifikasi sertifikat HTTPS saat mengunduh dari GitHub ({reason}). "
                        "Pastikan tanggal & jam Windows benar atau gunakan update offline (.zip)."
                    ),
                }
            return {
                "success": False,
                "repo": repo_slug,
                "offline": True,
                "detail": str(reason),
                "error": (
                    "Unduhan terputus atau komputer sedang offline. "
                    "Periksa koneksi internet atau gunakan update offline (.zip)."
                ),
            }
        except ValueError as ve:
            return {"success": False, "repo": repo_slug, "error": str(ve)}
        except Exception as exc:
            return {"success": False, "repo": repo_slug, "error": f"Gagal mengunduh patch dari GitHub: {exc}"}

        actual_zip_sha = hasher.hexdigest().lower()
        if target_sha and actual_zip_sha != target_sha:
            return {
                "success": False,
                "repo": repo_slug,
                "error": "Checksum SHA-256 file ZIP dari GitHub tidak cocok (unduhan korup). Coba unduh ulang.",
            }

        if target_ver:
            val = validate_patch_zip(zip_path, base_runtime_version=base_runtime_version)
            if not val.get("valid"):
                return {
                    "success": False,
                    "repo": repo_slug,
                    "error": val.get("error", "Validasi patch gagal."),
                    "requires_full_installer": bool(val.get("requires_full_installer", False)),
                }
            if _normalize_tag_version(str(val.get("version") or "")) != target_ver:
                return {
                    "success": False,
                    "repo": repo_slug,
                    "error": (
                        f"Versi di dalam manifest patch (v{val.get('version')}) tidak cocok "
                        f"dengan versi rilis GitHub (v{target_ver})."
                    ),
                }

        res = apply_patch_zip(
            zip_path,
            override_base_dir=override_base_dir,
            base_runtime_version=base_runtime_version,
        )
        res["source"] = "github"
        res["repo"] = repo_slug
        res["downloaded_bytes"] = total_bytes
        res["downloaded_sha256"] = actual_zip_sha
        return res
