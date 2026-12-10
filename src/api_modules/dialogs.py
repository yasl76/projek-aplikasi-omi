"""File dialog helpers, lock detection, offline DB info, and in-app updater mixin for JsApi."""

import os
import subprocess
import sys
import threading
import webview

from src.database import get_db_path
from src.updater import (
    apply_patch_zip,
    check_github_update,
    download_and_apply_github_update,
    get_update_status,
    rollback_last_patch,
)


def _resolve_api(name: str, default):
    """Resolve symbol from src.api facade if loaded, preserving unittest.mock.patch('src.api.<name>')."""
    api_mod = sys.modules.get("src.api")
    if api_mod is not None:
        return getattr(api_mod, name, default)
    return default


def _is_file_lock_exception(exc: Exception) -> bool:
    """
    Identifies whether an exception is caused by Windows file locking / contention
    ([WinError 32], Errno 13 Permission Denied, or sharing violation).
    """
    if isinstance(exc, PermissionError):
        return True
    winerr = getattr(exc, 'winerror', None)
    if winerr == 32:
        return True
    errno_val = getattr(exc, 'errno', None)
    if errno_val in (13, 32):
        return True
    msg = str(exc).lower()
    return any(p in msg for p in ("permission denied", "sharing violation", "winerror 32", "used by another process"))


def _file_lock_error_dict(file_path: str) -> dict:
    return {
        "success": False,
        "is_locked": True,
        "error": (
            f"File Excel '{os.path.basename(file_path)}' sedang dibuka di Microsoft Excel atau program lain.\n"
            f"Silakan tutup file tersebut di Microsoft Excel terlebih dahulu sebelum melanjutkan."
        ),
    }


class DialogsUpdaterMixin:
    """Native pywebview file dialog helpers, offline DB status, and in-app 1-click updater."""

    def _get_active_window(self):
        if self._window is not None:
            return self._window
        wv = _resolve_api("webview", webview)
        wins = getattr(wv, 'windows', None)
        if wins and len(wins) > 0:
            return wins[0]
        return None

    def _resolve_open_file_path(self, file_path=None, file_types=('Excel Files (*.xlsx;*.xls)', 'All Files (*.*)')):
        if file_path is not None and str(file_path).strip() != "":
            return str(file_path).strip(), None
        win = self._get_active_window()
        if not win:
            return None, {"success": False, "error": "Jendela aplikasi belum siap."}
        wv = _resolve_api("webview", webview)
        if hasattr(wv, 'FileDialog') and hasattr(wv.FileDialog, 'OPEN'):
            dialog_type = wv.FileDialog.OPEN
        else:
            dialog_type = getattr(wv, 'OPEN_DIALOG', 10)
        default_dir = os.path.expanduser('~') or os.environ.get('USERPROFILE', 'C:\\')
        res = win.create_file_dialog(
            dialog_type,
            directory=default_dir,
            allow_multiple=False,
            file_types=file_types,
        )
        if not res:
            return None, {"success": False, "cancelled": True, "error": "Pemilihan file dibatalkan."}
        target = res if isinstance(res, str) else (res[0] if len(res) > 0 else "")
        if not target:
            return None, {"success": False, "cancelled": True, "error": "Pemilihan file dibatalkan."}
        return target, None

    def _resolve_open_file_paths(
        self,
        file_path=None,
        allow_multiple=False,
        file_types=('Excel Files (*.xlsx;*.xls)', 'All Files (*.*)'),
    ):
        if file_path is not None:
            if isinstance(file_path, (list, tuple)):
                paths = [str(p).strip() for p in file_path if str(p).strip()]
                if not paths:
                    return None, {"success": False, "cancelled": True, "error": "Pemilihan file dibatalkan."}
                return paths, None
            if str(file_path).strip() != "":
                return [str(file_path).strip()], None
        win = self._get_active_window()
        if not win:
            return None, {"success": False, "error": "Jendela aplikasi belum siap."}
        wv = _resolve_api("webview", webview)
        if hasattr(wv, 'FileDialog') and hasattr(wv.FileDialog, 'OPEN'):
            dialog_type = wv.FileDialog.OPEN
        else:
            dialog_type = getattr(wv, 'OPEN_DIALOG', 10)
        default_dir = os.path.expanduser('~') or os.environ.get('USERPROFILE', 'C:\\')
        res = win.create_file_dialog(
            dialog_type,
            directory=default_dir,
            allow_multiple=bool(allow_multiple),
            file_types=file_types,
        )
        if not res:
            return None, {"success": False, "cancelled": True, "error": "Pemilihan file dibatalkan."}
        if isinstance(res, str):
            paths = [res.strip()] if res.strip() else []
        else:
            paths = [str(p).strip() for p in res if str(p).strip()]
        if not paths:
            return None, {"success": False, "cancelled": True, "error": "Pemilihan file dibatalkan."}
        return paths, None

    def _resolve_save_file_path(self, save_path=None, default_filename="Export.xlsx"):
        if save_path is not None and str(save_path).strip() != "":
            return str(save_path).strip(), None
        win = self._get_active_window()
        if not win:
            return None, {"success": False, "error": "Jendela aplikasi belum siap."}
        wv = _resolve_api("webview", webview)
        if hasattr(wv, 'FileDialog') and hasattr(wv.FileDialog, 'SAVE'):
            save_dialog_type = wv.FileDialog.SAVE
        else:
            save_dialog_type = getattr(wv, 'SAVE_DIALOG', 30)
        default_dir = os.path.expanduser('~') or os.environ.get('USERPROFILE', 'C:\\')
        res = win.create_file_dialog(
            save_dialog_type,
            directory=default_dir,
            save_filename=default_filename,
            file_types=('Excel Files (*.xlsx)', 'All Files (*.*)'),
        )
        if not res:
            return None, {"success": False, "cancelled": True}
        out_path = res if isinstance(res, str) else (res[0] if len(res) > 0 else "")
        if not out_path:
            return None, {"success": False, "cancelled": True}
        return out_path, None

    # =========================================================================
    # OFFLINE DB INFO & IN-APP 1-KLIK OFFLINE UPDATER / ROLLBACK (v3.4+)
    # =========================================================================

    def get_db_info(self):
        """Mengembalikan jalur database SQLite lokal & status mode 100% offline."""
        try:
            db_path = _resolve_api("get_db_path", get_db_path)()
            return {
                "success": True,
                "db_path": db_path,
                "offline": True,
            }
        except Exception as e:
            return {
                "success": False,
                "error": str(e),
                "db_path": "",
                "offline": True,
            }

    def get_app_update_info(self):
        """Mengembalikan versi aplikasi aktif, status patch, & jalur database lokal."""
        try:
            info = _resolve_api("get_update_status", get_update_status)()
            info["db_path"] = _resolve_api("get_db_path", get_db_path)()
            return info
        except Exception as e:
            return {"success": False, "error": f"Gagal membaca status versi aplikasi: {e}"}

    def install_patch_dialog(self, file_path=None):
        """Memilih file Pareto_Update_v*.zip, memvalidasi SHA-256 + offline check, lalu memasang patch."""
        target_file, err_resp = self._resolve_open_file_path(
            file_path,
            file_types=('Pareto Update Patch (*.zip)', 'All Files (*.*)'),
        )
        if err_resp:
            return err_resp

        try:
            res = _resolve_api("apply_patch_zip", apply_patch_zip)(target_file)
            if res.get("success"):
                res["status"] = _resolve_api("get_update_status", get_update_status)()
            return res
        except Exception as e:
            if _resolve_api("_is_file_lock_exception", _is_file_lock_exception)(e):
                return {
                    "success": False,
                    "is_locked": True,
                    "error": (
                        f"File update '{os.path.basename(target_file)}' sedang digunakan oleh program lain. "
                        f"Tutup program tersebut lalu coba lagi."
                    ),
                }
            return {"success": False, "error": f"Gagal menerapkan file update: {e}"}

    def check_github_update(self):
        """Memeriksa versi terbaru secara on-demand dari GitHub Releases tanpa memengaruhi mode offline."""
        try:
            return _resolve_api("check_github_update", check_github_update)()
        except Exception as e:
            return {"success": False, "error": f"Gagal memeriksa update dari GitHub: {e}"}

    def install_github_update(self, download_url=None, expected_version=None, expected_sha256=None):
        """Mengunduh patch resmi dari GitHub Releases, memvalidasi keamanan, lalu memasangnya secara atomik."""
        try:
            res = _resolve_api("download_and_apply_github_update", download_and_apply_github_update)(
                download_url=download_url,
                expected_version=expected_version,
                expected_sha256=expected_sha256,
            )
            if res.get("success"):
                res["status"] = _resolve_api("get_update_status", get_update_status)()
            return res
        except Exception as e:
            return {"success": False, "error": f"Gagal mengunduh & memasang update dari GitHub: {e}"}

    def rollback_app_update(self):
        """Mengembalikan aplikasi 1-klik ke patch sebelumnya atau versi bawaan installer (.exe)."""
        try:
            res = _resolve_api("rollback_last_patch", rollback_last_patch)()
            if res.get("success"):
                res["status"] = _resolve_api("get_update_status", get_update_status)()
            return res
        except Exception as e:
            return {"success": False, "error": f"Gagal mengembalikan versi sebelumnya: {e}"}

    def restart_application(self):
        """Memulai ulang aplikasi secara otomatis setelah patch dipasang atau di-rollback."""
        try:
            if getattr(sys, "frozen", False):
                cmd = [sys.executable]
                cwd = os.path.dirname(sys.executable)
            else:
                app_root = os.environ.get("PARETO_APP_ROOT") or os.path.dirname(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                )
                cmd = [sys.executable, os.path.join(app_root, "main.py")]
                cwd = app_root

            if os.environ.get("PARETO_DISABLE_RESTART_EXEC") == "1":
                return {"success": True, "restarting": False, "simulated": True, "command": cmd}

            win = self._get_active_window()

            def _spawn_and_close():
                try:
                    creationflags = 0
                    if os.name == "nt":
                        creationflags = (
                            getattr(subprocess, "DETACHED_PROCESS", 0)
                            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                        )
                    subprocess.Popen(
                        cmd,
                        cwd=cwd,
                        close_fds=True,
                        creationflags=creationflags,
                    )
                except Exception:
                    pass
                if win is not None:
                    try:
                        win.destroy()
                    except Exception:
                        pass

            timer = threading.Timer(0.35, _spawn_and_close)
            timer.daemon = True
            timer.start()
            return {"success": True, "restarting": True}
        except Exception as e:
            return {"success": False, "error": f"Gagal memulai ulang aplikasi secara otomatis: {e}"}
