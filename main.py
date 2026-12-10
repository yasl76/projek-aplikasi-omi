"""
Sistem Analisa Pareto & Tren Toko
Clean, Modern Desktop Application using Python and WebView2
Dengan In-App Hot-Patch Bootstrapper (v3.4+) dan Anti-Brick Auto-Rollback.
"""

import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import re
import shutil
import sys

# Versi runtime bawaan installer (.exe) — dijaga sinkron dengan src/version.py
BASE_APP_VERSION = "3.5.2"
BASE_RUNTIME_VERSION = "3.4"
PATCH_FORMAT_ID = "pareto_studio_patch"

ACTIVE_OVERRIDE_DIR = None
_BOOTSTRAP_OVERRIDE_ROOT = None
_BOOT_HEALTHY_MARKED = False


def _parse_ver_tuple(version_str):
    if not version_str:
        return (0, 0, 0)
    nums = [int(x) for x in re.findall(r"\d+", str(version_str))]
    if not nums:
        return (0, 0, 0)
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:4])


def _is_ver_newer(candidate, current):
    return _parse_ver_tuple(candidate) > _parse_ver_tuple(current)


def _is_runtime_ok(min_rt, current_rt=BASE_RUNTIME_VERSION):
    if not min_rt:
        return True
    return _parse_ver_tuple(current_rt) >= _parse_ver_tuple(min_rt)


def _read_json_safe(path):
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _resolve_override_base_dir():
    env_dir = os.environ.get("PARETO_OVERRIDE_DIR")
    if env_dir and str(env_dir).strip():
        return os.path.abspath(str(env_dir).strip())

    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        local_override = os.path.join(exe_dir, "app_override")
        if (
            os.path.isfile(os.path.join(local_override, "active", "manifest.json"))
            or os.path.isfile(os.path.join(local_override, "pending_boot.json"))
        ):
            return local_override

        appdata = os.environ.get("APPDATA") or os.path.join(
            os.environ.get("USERPROFILE", os.path.expanduser("~")), "AppData", "Roaming"
        )
        appdata_override = os.path.join(appdata, "SistemParetoToko", "app_override")
        if (
            os.path.isfile(os.path.join(appdata_override, "active", "manifest.json"))
            or os.path.isfile(os.path.join(appdata_override, "pending_boot.json"))
        ):
            return appdata_override
        return local_override

    app_root = os.environ.get("PARETO_APP_ROOT") or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.abspath(app_root), "app_override")


def _rollback_override_stdlib(root):
    """Rollback darurat murni stdlib jika boot patch baru mengalami crash."""
    active_dir = os.path.join(root, "active")
    prev_dir = os.path.join(root, "prev")
    pending_file = os.path.join(root, "pending_boot.json")

    if os.path.isfile(pending_file):
        try:
            os.remove(pending_file)
        except Exception:
            pass

    if os.path.isdir(prev_dir) and os.path.isfile(os.path.join(prev_dir, "manifest.json")):
        if os.path.exists(active_dir):
            shutil.rmtree(active_dir, ignore_errors=True)
        os.replace(prev_dir, active_dir)
        return "previous_patch"

    if os.path.exists(active_dir):
        shutil.rmtree(active_dir, ignore_errors=True)
        return "base_installer"

    return "none"


def _handle_pending_boot_stdlib(root):
    """Anti-Brick Auto-Rollback Guard sebelum modul src.* dimuat."""
    pending_file = os.path.join(root, "pending_boot.json")
    data = _read_json_safe(pending_file)
    if not data:
        return None

    attempts = int(data.get("attempts", 0) or 0)
    if attempts >= 1:
        failed_ver = str(data.get("version") or "unknown")
        _rollback_override_stdlib(root)
        os.environ["PARETO_AUTO_ROLLBACK_FROM"] = failed_ver
        return failed_ver

    data["attempts"] = attempts + 1
    try:
        with open(pending_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass
    return None


def _mark_boot_healthy_stdlib(root):
    global _BOOT_HEALTHY_MARKED
    _BOOT_HEALTHY_MARKED = True
    if not root:
        return
    pending_file = os.path.join(root, "pending_boot.json")
    if os.path.isfile(pending_file):
        try:
            os.remove(pending_file)
        except Exception:
            pass


class _OverrideSrcMetaFinder(importlib.abc.MetaPathFinder):
    """
    MetaPathFinder prioritas tertinggi (sys.meta_path[0]) agar file Python
    di app_override/active/src/*.py selalu mengungguli PyiFrozenImporter
    di dalam executable PyInstaller (.exe).
    """

    def __init__(self, active_dir):
        self.active_dir = os.path.abspath(active_dir)

    def find_spec(self, fullname, path, target=None):
        if fullname != "src" and not fullname.startswith("src."):
            return None

        parts = fullname.split(".")
        pkg_dir = os.path.join(self.active_dir, *parts)
        pkg_init = os.path.join(pkg_dir, "__init__.py")
        if os.path.isfile(pkg_init):
            return importlib.util.spec_from_file_location(
                fullname,
                pkg_init,
                submodule_search_locations=[pkg_dir],
            )

        mod_file = os.path.join(self.active_dir, *parts[:-1], parts[-1] + ".py")
        if os.path.isfile(mod_file):
            return importlib.util.spec_from_file_location(fullname, mod_file)

        if fullname == "src" and os.path.isdir(pkg_dir):
            spec = importlib.machinery.ModuleSpec("src", None, is_package=True)
            spec.submodule_search_locations = [pkg_dir]
            return spec

        return None


def _bootstrap_hot_patch(override_base_dir=None):
    """
    Mengaktifkan folder patch app_override/active/ (jika valid & kompatibel)
    SEBELUM import src.* atau pembacaan frontend/index.html.
    """
    global ACTIVE_OVERRIDE_DIR, _BOOTSTRAP_OVERRIDE_ROOT

    if not getattr(sys, "frozen", False):
        os.environ.setdefault("PARETO_APP_ROOT", os.path.dirname(os.path.abspath(__file__)))
    os.environ["PARETO_BASE_VERSION"] = BASE_APP_VERSION
    os.environ.pop("PARETO_AUTO_ROLLBACK_FROM", None)

    root = os.path.abspath(override_base_dir) if override_base_dir else _resolve_override_base_dir()
    _BOOTSTRAP_OVERRIDE_ROOT = root

    # Bersihkan finder lama agar idempoten
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, _OverrideSrcMetaFinder)]

    # 1. Jalankan anti-brick guard jika boot patch sebelumnya crash
    _handle_pending_boot_stdlib(root)

    # 2. Periksa manifest patch aktif
    active_dir = os.path.join(root, "active")
    manifest = _read_json_safe(os.path.join(active_dir, "manifest.json"))
    if (
        manifest
        and manifest.get("format") == PATCH_FORMAT_ID
        and str(manifest.get("version") or "").strip()
        and _is_runtime_ok(str(manifest.get("min_base_runtime") or "").strip(), BASE_RUNTIME_VERSION)
        and not _is_ver_newer(BASE_APP_VERSION, str(manifest.get("version") or "").strip())
    ):
        ACTIVE_OVERRIDE_DIR = active_dir
        os.environ["PARETO_ACTIVE_OVERRIDE_DIR"] = active_dir
        sys.meta_path.insert(0, _OverrideSrcMetaFinder(active_dir))
        return active_dir

    ACTIVE_OVERRIDE_DIR = None
    os.environ.pop("PARETO_ACTIVE_OVERRIDE_DIR", None)
    return None


def get_resource_path(relative_path):
    """
    Locates resource file with priority:
    1. Active hot-patch override (app_override/active/<relative_path>)
    2. PyInstaller _MEIPASS
    3. Installed executable directory & _internal
    4. Development project root
    """
    active_override = ACTIVE_OVERRIDE_DIR or os.environ.get("PARETO_ACTIVE_OVERRIDE_DIR")
    if active_override:
        p_override = os.path.join(active_override, relative_path)
        if os.path.exists(p_override):
            return p_override
    if hasattr(sys, "_MEIPASS"):
        p = os.path.join(sys._MEIPASS, relative_path)
        if os.path.exists(p):
            return p
    exe_dir = os.path.dirname(sys.executable)
    p = os.path.join(exe_dir, relative_path)
    if os.path.exists(p):
        return p
    p_internal = os.path.join(exe_dir, "_internal", relative_path)
    if os.path.exists(p_internal):
        return p_internal
    src_dir = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(src_dir, relative_path)
    if os.path.exists(p):
        return p
    return os.path.join(src_dir, relative_path)


def _run_version_probe_if_requested():
    """
    Flag diagnostik headless (--print-version-json / --write-version-json <path>)
    untuk memverifikasi hot-patch secara langsung di dalam SistemParetoToko.exe.
    """
    print_mode = "--print-version-json" in sys.argv
    write_path = None
    if "--write-version-json" in sys.argv:
        idx = sys.argv.index("--write-version-json")
        if idx + 1 < len(sys.argv):
            write_path = sys.argv[idx + 1]

    if not print_mode and not write_path:
        return False

    from src.version import APP_VERSION, BASE_RUNTIME_VERSION as LOADED_RT
    from src.updater import get_update_status

    status = get_update_status(_BOOTSTRAP_OVERRIDE_ROOT)
    html_file = get_resource_path(os.path.join("frontend", "index.html"))
    payload = {
        "app_version": APP_VERSION,
        "base_version": BASE_APP_VERSION,
        "base_runtime": LOADED_RT,
        "frozen": bool(getattr(sys, "frozen", False)),
        "active_override_dir": ACTIVE_OVERRIDE_DIR,
        "html_file": os.path.abspath(html_file),
        "auto_rolled_back_from": os.environ.get("PARETO_AUTO_ROLLBACK_FROM") or None,
        "update_status": status,
    }
    _mark_boot_healthy_stdlib(_BOOTSTRAP_OVERRIDE_ROOT)
    encoded = json.dumps(payload, indent=2, ensure_ascii=False)
    if write_path:
        with open(write_path, "w", encoding="utf-8") as wf:
            wf.write(encoded)
    if print_mode and sys.stdout is not None:
        print(encoded)
        sys.stdout.flush()
    return True


def main():
    _bootstrap_hot_patch()

    if _run_version_probe_if_requested():
        return

    import webview
    from src.api import JsApi

    # Setup working directory and paths (mengutamakan app_override/active/ jika ada)
    html_file = get_resource_path(os.path.join("frontend", "index.html"))
    icon_path = get_resource_path(os.path.join("assets", "icon.ico"))

    if not os.path.exists(html_file):
        raise FileNotFoundError(f"Frontend entry file not found: {html_file}")

    # Initialize JS Bridge API
    api = JsApi()

    # Boot berhasil tanpa error -> hapus pending_boot.json agar patch dinyatakan sehat
    _mark_boot_healthy_stdlib(_BOOTSTRAP_OVERRIDE_ROOT)

    # Create native WebView window
    window = webview.create_window(
        title="Sistem Analisa Pareto & Tren Toko",
        url=html_file,
        js_api=api,
        width=1320,
        height=840,
        min_size=(1024, 680),
        background_color="#FAFAFA",
        text_select=True,
    )

    api.set_window(window)

    # Launch application
    is_debug = "--debug" in sys.argv
    if os.path.exists(icon_path):
        webview.start(icon=icon_path, debug=is_debug)
    else:
        webview.start(debug=is_debug)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Jika crash terjadi saat memverifikasi patch baru, segera rollback agar buka ulang langsung sehat
        auto_rb_msg = ""
        if _BOOTSTRAP_OVERRIDE_ROOT and not _BOOT_HEALTHY_MARKED:
            pending_p = os.path.join(_BOOTSTRAP_OVERRIDE_ROOT, "pending_boot.json")
            if os.path.isfile(pending_p):
                mode = _rollback_override_stdlib(_BOOTSTRAP_OVERRIDE_ROOT)
                auto_rb_msg = (
                    f"\n\n[AUTO-ROLLBACK AKTIF]\n"
                    f"Patch terbaru gagal dimuat dan sudah dikembalikan otomatis ({mode}).\n"
                    f"Silakan buka kembali aplikasi."
                )

        import traceback

        error_msg = f"Fatal Error Starting Application:\n{e}{auto_rb_msg}\n\n{traceback.format_exc()}"
        if sys.stderr is not None:
            print(error_msg, file=sys.stderr)
        # Fallback error box on Windows using ctypes
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, error_msg, "Error Sistem Pareto", 0x10)
        except Exception:
            pass
        sys.exit(1)
