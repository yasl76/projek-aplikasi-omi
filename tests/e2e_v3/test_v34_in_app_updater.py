"""
Suite Pengujian E2E Pareto Studio v3.4 — In-App 1-Klik Offline Updater,
Rollback 1-Klik, Anti-Brick Auto-Rollback, & Hot-Patch MetaPathFinder.
"""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import main as app_main
from build_patch import build_patch
from src import version as app_version_mod
from src.api import JsApi
from src.database import init_db, set_db_path
from src.updater import (
    PATCH_FORMAT_ID,
    apply_patch_zip,
    check_and_handle_pending_boot,
    compute_file_sha256,
    get_pending_boot_path,
    get_update_status,
    mark_boot_healthy,
    resolve_active_patch_dir,
    rollback_last_patch,
    validate_patch_zip,
)


def _rewrite_patch_zip(src_zip: str, dst_zip: str, replacements: dict = None, extra_files: dict = None, manifest_overrides: dict = None):
    """Helper untuk membuat variasi patch ZIP (sah maupun korup/berbahaya) untuk pengujian."""
    replacements = replacements or {}
    extra_files = extra_files or {}
    manifest_overrides = manifest_overrides or {}

    with zipfile.ZipFile(src_zip, "r") as zin:
        manifest = json.loads(zin.read("manifest.json").decode("utf-8"))
        entries = {}
        for info in zin.infolist():
            if info.is_dir() or info.filename == "manifest.json":
                continue
            entries[info.filename] = zin.read(info.filename)

    for rel, content in replacements.items():
        raw = content.encode("utf-8") if isinstance(content, str) else content
        entries[rel] = raw
        if rel in manifest.get("files", {}):
            import hashlib
            manifest["files"][rel] = hashlib.sha256(raw).hexdigest().lower()

    for rel, content in extra_files.items():
        raw = content.encode("utf-8") if isinstance(content, str) else content
        entries[rel] = raw

    for k, v in manifest_overrides.items():
        manifest[k] = v

    with zipfile.ZipFile(dst_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        zout.writestr("manifest.json", json.dumps(manifest, indent=2).encode("utf-8"))
        for rel, raw in sorted(entries.items()):
            zout.writestr(rel, raw)


class TestV34InAppUpdater(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="pareto_v34_upd_")
        self.override_dir = os.path.join(self.tmp_dir, "app_override")
        self.db_path = os.path.join(self.tmp_dir, "data", "pareto_store.db")
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._orig_env = {
            "PARETO_OVERRIDE_DIR": os.environ.get("PARETO_OVERRIDE_DIR"),
            "PARETO_DB_PATH": os.environ.get("PARETO_DB_PATH"),
            "PARETO_DISABLE_RESTART_EXEC": os.environ.get("PARETO_DISABLE_RESTART_EXEC"),
            "PARETO_ACTIVE_OVERRIDE_DIR": os.environ.get("PARETO_ACTIVE_OVERRIDE_DIR"),
            "PARETO_AUTO_ROLLBACK_FROM": os.environ.get("PARETO_AUTO_ROLLBACK_FROM"),
        }
        os.environ["PARETO_OVERRIDE_DIR"] = self.override_dir
        os.environ["PARETO_DISABLE_RESTART_EXEC"] = "1"
        set_db_path(self.db_path)
        init_db()

    def tearDown(self):
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        set_db_path(self._orig_env.get("PARETO_DB_PATH"))
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_version_sync_between_main_and_src_version(self):
        self.assertEqual(app_main.BASE_APP_VERSION, app_version_mod.APP_VERSION)
        self.assertEqual(app_main.BASE_RUNTIME_VERSION, app_version_mod.BASE_RUNTIME_VERSION)

    def test_02_build_patch_creates_compact_verified_zip(self):
        patch_zip = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.1.zip")
        res = build_patch(output_path=patch_zip, version="3.4.1", release_notes="Test patch 3.4.1")
        self.assertTrue(res["success"])
        self.assertTrue(os.path.isfile(patch_zip))
        # Patch ringan harus jauh di bawah 1 MB
        self.assertLess(res["size_bytes"], 512 * 1024)
        self.assertGreaterEqual(res["file_count"], 18)

        with zipfile.ZipFile(patch_zip, "r") as zf:
            names = zf.namelist()
            self.assertIn("manifest.json", names)
            self.assertIn("src/api.py", names)
            self.assertIn("src/version.py", names)
            self.assertIn("frontend/index.html", names)
            self.assertIn("frontend/css/tailwind.min.css", names)
            # Database TIDAK PERNAH boleh masuk ke dalam patch!
            for n in names:
                self.assertFalse(n.startswith("data/"), f"Folder data tidak boleh ada di patch: {n}")
                self.assertFalse(n.endswith(".db"), f"File .db tidak boleh ada di patch: {n}")

        val = validate_patch_zip(patch_zip)
        self.assertTrue(val["valid"], val.get("error"))
        self.assertEqual(val["version"], "3.4.1")

    def test_03_security_rejections_do_not_touch_active_override(self):
        base_zip = os.path.join(self.tmp_dir, "base.zip")
        build_patch(output_path=base_zip, version="3.4.1")

        # 1. ZIP biasa tanpa manifest.json
        plain_zip = os.path.join(self.tmp_dir, "plain.zip")
        with zipfile.ZipFile(plain_zip, "w") as zf:
            zf.writestr("readme.txt", "bukan patch")
        self.assertFalse(apply_patch_zip(plain_zip, self.override_dir)["success"])

        # 2. Checksum SHA-256 korup (isi file diubah tanpa update hash)
        corrupt_sha_zip = os.path.join(self.tmp_dir, "corrupt_sha.zip")
        with zipfile.ZipFile(base_zip, "r") as zin, zipfile.ZipFile(corrupt_sha_zip, "w") as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                if info.filename == "src/version.py":
                    data = data + b"\n# tampered\n"
                zout.writestr(info.filename, data)
        r_sha = apply_patch_zip(corrupt_sha_zip, self.override_dir)
        self.assertFalse(r_sha["success"])
        self.assertIn("SHA-256", r_sha["error"])

        # 3. Path traversal (../evil.py)
        trav_zip = os.path.join(self.tmp_dir, "traversal.zip")
        _rewrite_patch_zip(base_zip, trav_zip, extra_files={"../evil.py": "print('boom')"})
        r_trav = apply_patch_zip(trav_zip, self.override_dir)
        self.assertFalse(r_trav["success"])

        # 4. Penyelundupan data/pareto_store.db
        db_smuggle_zip = os.path.join(self.tmp_dir, "db_smuggle.zip")
        _rewrite_patch_zip(base_zip, db_smuggle_zip, extra_files={"data/pareto_store.db": b"FAKE"})
        r_db = apply_patch_zip(db_smuggle_zip, self.override_dir)
        self.assertFalse(r_db["success"])

        # 5. Sintaks Python rusak
        bad_py_zip = os.path.join(self.tmp_dir, "bad_py.zip")
        _rewrite_patch_zip(base_zip, bad_py_zip, replacements={"src/version.py": "def broken(:\n  pass\n"})
        r_py = apply_patch_zip(bad_py_zip, self.override_dir)
        self.assertFalse(r_py["success"])
        self.assertIn("Sintaks Python", r_py["error"])

        # 6. URL CDN eksternal di frontend
        cdn_zip = os.path.join(self.tmp_dir, "cdn_leak.zip")
        _rewrite_patch_zip(
            base_zip,
            cdn_zip,
            replacements={"frontend/index.html": "<html><script src='https://cdn.tailwindcss.com'></script></html>"},
        )
        r_cdn = apply_patch_zip(cdn_zip, self.override_dir)
        self.assertFalse(r_cdn["success"])
        self.assertIn("offline", r_cdn["error"].lower())

        # 7. Runtime dasar tidak kompatibel (min_base_runtime = 9.9)
        incompat_zip = os.path.join(self.tmp_dir, "incompat.zip")
        _rewrite_patch_zip(base_zip, incompat_zip, manifest_overrides={"min_base_runtime": "9.9"})
        r_rt = apply_patch_zip(incompat_zip, self.override_dir)
        self.assertFalse(r_rt["success"])
        self.assertTrue(r_rt.get("requires_full_installer"))

        # Pastikan folder active/ tetap kosong/tidak tercipta setelah seluruh penolakan
        self.assertFalse(os.path.exists(os.path.join(self.override_dir, "active")))

    def test_04_apply_patch_rollback_and_db_sha256_immutability(self):
        # Sisipkan baris penanda ke database untuk membuktikan DB 100% tidak tersentuh
        conn = sqlite3.connect(self.db_path)
        conn.execute("CREATE TABLE IF NOT EXISTS _test_sentinel (id INTEGER PRIMARY KEY, note TEXT)")
        conn.execute("INSERT INTO _test_sentinel (note) VALUES ('DATA_TOKO_AMAN_100')")
        conn.commit()
        conn.close()
        db_sha_before = compute_file_sha256(self.db_path)

        p1 = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.1.zip")
        p2 = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.2.zip")
        build_patch(output_path=p1, version="3.4.1", release_notes="Patch 1")
        build_patch(output_path=p2, version="3.4.2", release_notes="Patch 2")

        # Apply v3.4.1
        r1 = apply_patch_zip(p1, self.override_dir)
        self.assertTrue(r1["success"], r1.get("error"))
        self.assertEqual(r1["new_version"], "3.4.1")
        self.assertTrue(r1["restart_required"])
        self.assertTrue(os.path.isfile(get_pending_boot_path(self.override_dir)))

        # Apply v3.4.2 -> v3.4.1 otomatis pindah ke prev/
        r2 = apply_patch_zip(p2, self.override_dir)
        self.assertTrue(r2["success"], r2.get("error"))
        self.assertEqual(r2["new_version"], "3.4.2")
        self.assertEqual(r2["previous_version"], "3.4.1")

        st = get_update_status(self.override_dir)
        self.assertEqual(st["active_patch_version"], "3.4.2")
        self.assertEqual(st["previous_patch_version"], "3.4.1")
        self.assertTrue(st["can_rollback"])

        # Rollback 1 -> kembali ke v3.4.1
        rb1 = rollback_last_patch(self.override_dir)
        self.assertTrue(rb1["success"])
        self.assertEqual(rb1["mode"], "previous_patch")
        self.assertEqual(rb1["rolled_back_to"], "3.4.1")

        # Rollback 2 -> kembali ke versi bawaan installer
        rb2 = rollback_last_patch(self.override_dir)
        self.assertTrue(rb2["success"])
        self.assertEqual(rb2["mode"], "base_installer")
        self.assertFalse(os.path.exists(os.path.join(self.override_dir, "active")))

        # Rollback 3 -> sudah di versi bawaan, kembalikan pesan sopan
        rb3 = rollback_last_patch(self.override_dir)
        self.assertFalse(rb3["success"])

        # Bukti integritas DB: SHA-256 IDENTIK 100%!
        db_sha_after = compute_file_sha256(self.db_path)
        self.assertEqual(db_sha_before, db_sha_after)

    def test_05_anti_brick_auto_rollback_on_crash_loop(self):
        p5 = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.5.zip")
        build_patch(output_path=p5, version="3.4.5")
        self.assertTrue(apply_patch_zip(p5, self.override_dir)["success"])

        # Boot pertama: attempts 0 -> 1 (sedang diverifikasi)
        b1 = check_and_handle_pending_boot(self.override_dir)
        self.assertIsNotNone(b1)
        self.assertFalse(b1["auto_rolled_back"])
        self.assertEqual(b1["verifying_version"], "3.4.5")

        # Simulasi crash sebelum mark_boot_healthy() -> Boot kedua harus AUTO-ROLLBACK!
        b2 = check_and_handle_pending_boot(self.override_dir)
        self.assertIsNotNone(b2)
        self.assertTrue(b2["auto_rolled_back"])
        self.assertEqual(b2["failed_version"], "3.4.5")
        self.assertFalse(os.path.exists(os.path.join(self.override_dir, "active")))

        # Simulasi boot sehat: mark_boot_healthy() menghapus pending_boot.json
        p6 = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.6.zip")
        build_patch(output_path=p6, version="3.4.6")
        self.assertTrue(apply_patch_zip(p6, self.override_dir)["success"])
        self.assertFalse(check_and_handle_pending_boot(self.override_dir)["auto_rolled_back"])
        mark_boot_healthy(self.override_dir)
        self.assertFalse(os.path.isfile(get_pending_boot_path(self.override_dir)))
        self.assertIsNone(check_and_handle_pending_boot(self.override_dir))
        self.assertTrue(os.path.isdir(os.path.join(self.override_dir, "active")))

    def test_06_live_bootstrap_meta_finder_and_stale_patch_ignored(self):
        base_zip = os.path.join(self.tmp_dir, "base_live.zip")
        target_ver = "3.99.88"
        live_zip = os.path.join(self.tmp_dir, f"Pareto_Update_v{target_ver}.zip")
        build_patch(output_path=base_zip, version=target_ver)

        with open(os.path.join(PROJECT_ROOT, "src", "version.py"), "r", encoding="utf-8") as vf:
            patched_ver_py = vf.read().replace(
                f'APP_VERSION = "{app_version_mod.APP_VERSION}"',
                f'APP_VERSION = "{target_ver}"',
            )
        with open(os.path.join(PROJECT_ROOT, "frontend", "index.html"), "r", encoding="utf-8") as hf:
            patched_html = hf.read().replace("</body>", "<!-- PATCH_LIVE_3_99_88 -->\n</body>")

        _rewrite_patch_zip(
            base_zip,
            live_zip,
            replacements={
                "src/version.py": patched_ver_py,
                "frontend/index.html": patched_html,
            },
            manifest_overrides={"version": target_ver},
        )
        self.assertTrue(apply_patch_zip(live_zip, self.override_dir)["success"])

        # Jalankan subprocess main.py --print-version-json -> harus memuat versi target_ver dari override!
        env = dict(os.environ)
        env["PARETO_OVERRIDE_DIR"] = self.override_dir
        env["PARETO_DB_PATH"] = self.db_path
        proc = subprocess.run(
            [sys.executable, os.path.join(PROJECT_ROOT, "main.py"), "--print-version-json"],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["app_version"], target_ver)
        self.assertEqual(data["base_version"], app_main.BASE_APP_VERSION)
        self.assertTrue(data["active_override_dir"].endswith(os.path.join("app_override", "active")))
        self.assertTrue(data["html_file"].startswith(os.path.abspath(self.override_dir)))
        self.assertTrue(data["update_status"]["is_patched"])
        # pending_boot.json sudah dihapus karena boot sehat
        self.assertFalse(os.path.isfile(get_pending_boot_path(self.override_dir)))

        # Patch usang (lebih tua dari base installer) harus diabaikan oleh resolve_active_patch_dir
        old_zip = os.path.join(self.tmp_dir, "Pareto_Update_v3.3.9.zip")
        build_patch(output_path=old_zip, version="3.3.9")
        self.assertTrue(apply_patch_zip(old_zip, self.override_dir)["success"])
        self.assertIsNone(resolve_active_patch_dir(app_version_mod.APP_VERSION, self.override_dir))

    def test_07_js_api_updater_methods_and_simulated_restart(self):
        api = JsApi()
        info = api.get_app_update_info()
        self.assertTrue(info["success"])
        self.assertEqual(info["current_version"], app_version_mod.APP_VERSION)
        self.assertEqual(info["db_path"], self.db_path)
        self.assertFalse(info["can_rollback"])

        patch_zip = os.path.join(self.tmp_dir, "Pareto_Update_v3.4.7.zip")
        build_patch(output_path=patch_zip, version="3.4.7", release_notes="API Test Patch")

        inst = api.install_patch_dialog(file_path=patch_zip)
        self.assertTrue(inst["success"], inst.get("error"))
        self.assertEqual(inst["new_version"], "3.4.7")
        self.assertTrue(inst["status"]["can_rollback"])

        rst = api.restart_application()
        self.assertTrue(rst["success"])
        self.assertTrue(rst.get("simulated"))

        rb = api.rollback_app_update()
        self.assertTrue(rb["success"], rb.get("error"))
        self.assertEqual(rb["mode"], "base_installer")


if __name__ == "__main__":
    unittest.main()
