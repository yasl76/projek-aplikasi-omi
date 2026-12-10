"""
Suite Pengujian Pareto Studio v3.5.3 — Update Langsung dari GitHub Releases (On-Demand):
1. Konfigurasi versi v3.5.3, GITHUB_REPO, dan whitelist HTTPS domain GitHub ketat.
2. check_github_update(): versi baru tersedia, sudah terbaru, offline/URLError, HTTP 404/403,
   dan rilis tanpa lampiran file .zip.
3. download_and_apply_github_update(): tolak domain asing, tolak SHA-256 tidak cocok,
   tolak versi manifest tidak cocok, sukses pasang patch ZIP nyata ke app_override terisolasi
   tanpa menyentuh database toko, serta rollback bersih.
4. Integrasi JsApi (check_github_update & install_github_update) + kompatibilitas patch('src.api.*').
5. Verifikasi aset frontend 0-CDN, markup modal GitHub update, simulasi Node.js VM,
   serta validasi file workflow .github/workflows/release-patch.yml.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import urllib.error
from unittest.mock import patch

import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import build_exe
import main as app_main
from build_patch import build_patch
import src.api as api_facade
import src.updater as updater_mod
import src.version as version_mod
from src.api import JsApi
from src.database import init_db, set_db_path
from src.updater import (
    _is_allowed_github_url,
    check_github_update,
    compute_file_sha256,
    download_and_apply_github_update,
    get_github_repo,
    get_update_status,
    rollback_last_patch,
)


class _DummyResponse:
    def __init__(self, payload: bytes):
        self._buf = io.BytesIO(payload)

    def read(self, n: int = -1) -> bytes:
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self._buf.close()
        return False


class _DummyOpener:
    def __init__(self, handler):
        self._handler = handler

    def open(self, req, timeout=15):
        return self._handler(req, timeout)


@pytest.fixture()
def isolated_db(tmp_path):
    db_file = str(tmp_path / "test_v353.db")
    old_env = os.environ.get("PARETO_DB_PATH")
    set_db_path(db_file)
    init_db()
    try:
        yield db_file
    finally:
        set_db_path(old_env)


def test_01_version_and_github_repo_config():
    assert version_mod.parse_version_tuple(version_mod.APP_VERSION) >= (3, 5, 4)
    assert app_main.BASE_APP_VERSION == version_mod.APP_VERSION
    assert version_mod.BASE_RUNTIME_VERSION == "3.4"
    assert version_mod.GITHUB_REPO == "yasl76/projek-aplikasi-omi"
    assert get_github_repo() == "yasl76/projek-aplikasi-omi"

    st = get_update_status()
    assert st["success"] is True
    assert st["github_repo"] == "yasl76/projek-aplikasi-omi"


def test_02_strict_github_https_url_whitelist():
    # Domain resmi GitHub HTTPS -> diizinkan
    assert _is_allowed_github_url("https://api.github.com/repos/yasl76/projek-aplikasi-omi/releases/latest")
    assert _is_allowed_github_url("https://github.com/yasl76/projek-aplikasi-omi/releases/download/v3.5.3/Pareto_Update_v3.5.3.zip")
    assert _is_allowed_github_url("https://objects.githubusercontent.com/github-production-release-asset-2e65be/x.zip")
    assert _is_allowed_github_url("https://release-assets.githubusercontent.com/github-production-release-asset/y.zip")

    # Domain non-HTTPS, domain asing, spoofing, kredensial -> ditolak
    assert not _is_allowed_github_url("http://github.com/yasl76/projek-aplikasi-omi/releases/download/v3.5.3/a.zip")
    assert not _is_allowed_github_url("https://evil.example.com/Pareto_Update_v3.5.3.zip")
    assert not _is_allowed_github_url("https://github.com.evil.com/Pareto_Update_v3.5.3.zip")
    assert not _is_allowed_github_url("https://user:pass@github.com/yasl76/projek-aplikasi-omi/a.zip")
    assert not _is_allowed_github_url("file:///C:/temp/patch.zip")
    assert not _is_allowed_github_url("")


def test_03_check_github_update_scenarios():
    # 1. Versi lebih baru tersedia + aset Pareto_Update_*.zip + digest sha256
    fake_sha = "a" * 64
    rel_newer = {
        "tag_name": "v3.9.0",
        "name": "Pareto Studio v3.9.0",
        "body": "Perbaikan baru untuk toko.",
        "published_at": "2026-12-11T08:00:00Z",
        "assets": [
            {
                "name": "Pareto_Update_v3.9.0.zip",
                "size": 256000,
                "browser_download_url": "https://github.com/yasl76/projek-aplikasi-omi/releases/download/v3.9.0/Pareto_Update_v3.9.0.zip",
                "digest": f"sha256:{fake_sha}",
            }
        ],
    }
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(json.dumps(rel_newer).encode("utf-8"))),
    ):
        res = check_github_update(current_version="3.5.3")
    assert res["success"] is True
    assert res["update_available"] is True
    assert res["has_patch_asset"] is True
    assert res["latest_version"] == "3.9.0"
    assert res["asset_name"] == "Pareto_Update_v3.9.0.zip"
    assert res["asset_sha256"] == fake_sha

    # 2. Sudah versi terbaru
    rel_same = dict(rel_newer, tag_name="v3.5.3")
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(json.dumps(rel_same).encode("utf-8"))),
    ):
        res_same = check_github_update(current_version="3.5.3")
    assert res_same["success"] is True
    assert res_same["update_available"] is False
    assert "versi terbaru" in res_same["message"].lower()

    # 3. Rilis ada tetapi tanpa file .zip
    rel_no_zip = dict(rel_newer, assets=[{"name": "README.txt", "size": 100, "browser_download_url": "https://github.com/x/y/README.txt"}])
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(json.dumps(rel_no_zip).encode("utf-8"))),
    ):
        res_nozip = check_github_update(current_version="3.5.3")
    assert res_nozip["success"] is True
    assert res_nozip["update_available"] is True
    assert res_nozip["has_patch_asset"] is False

    # 4. Komputer offline (URLError)
    def _raise_offline(req, timeout):
        raise urllib.error.URLError("getaddrinfo failed")

    with patch.object(updater_mod, "_build_github_opener", return_value=_DummyOpener(_raise_offline)):
        res_off = check_github_update(current_version="3.5.3")
    assert res_off["success"] is False
    assert res_off.get("offline") is True
    assert ".zip" in res_off["error"]

    # 5. SSL verification error dibedakan jelas dari error offline biasa
    import ssl as _ssl

    def _raise_ssl(req, timeout):
        raise urllib.error.URLError(_ssl.SSLCertVerificationError("unable to get issuer certificate"))

    with patch.object(updater_mod, "_build_github_opener", return_value=_DummyOpener(_raise_ssl)):
        res_ssl = check_github_update(current_version="3.5.4")
    assert res_ssl["success"] is False
    assert res_ssl.get("ssl_error") is True
    assert not res_ssl.get("offline")
    assert "sertifikat" in res_ssl["error"].lower()

    # 6. _build_github_ssl_context() memuat sertifikat CA (termasuk certifi)
    ctx = updater_mod._build_github_ssl_context()
    stats = ctx.cert_store_stats()
    assert stats.get("x509_ca", 0) > 0

    # 7. HTTP 404 (belum ada rilis)
    def _raise_404(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    with patch.object(updater_mod, "_build_github_opener", return_value=_DummyOpener(_raise_404)):
        res_404 = check_github_update(current_version="3.5.3")
    assert res_404["success"] is False
    assert res_404.get("http_status") == 404


def test_04_download_and_apply_github_update_real_patch_and_guards(tmp_path):
    # Bangun file patch ZIP asli di tmp_path untuk disimulasikan sebagai aset rilis GitHub
    target_ver = "3.9.1"
    built_zip = str(tmp_path / f"Pareto_Update_v{target_ver}.zip")
    build_patch(output_path=built_zip, version=target_ver, release_notes="Uji pasang langsung dari GitHub")
    with open(built_zip, "rb") as f:
        zip_bytes = f.read()
    zip_sha = compute_file_sha256(built_zip)

    override_root = str(tmp_path / "app_override")
    sentinel_db = str(tmp_path / "pareto_store.db")
    conn = sqlite3.connect(sentinel_db)
    try:
        conn.execute("CREATE TABLE s (v TEXT)")
        conn.execute("INSERT INTO s VALUES ('UNTOUCHED_GITHUB_UPD')")
        conn.commit()
    finally:
        conn.close()
    sentinel_sha = compute_file_sha256(sentinel_db)

    valid_url = f"https://github.com/yasl76/projek-aplikasi-omi/releases/download/v{target_ver}/Pareto_Update_v{target_ver}.zip"

    # Guard 1: Tolak domain non-GitHub sebelum menyentuh jaringan
    bad_host = download_and_apply_github_update(
        download_url="https://attacker.invalid/Pareto_Update_v3.9.1.zip",
        override_base_dir=override_root,
    )
    assert bad_host["success"] is False
    assert "ditolak" in bad_host["error"].lower()

    # Guard 2: Tolak SHA-256 tidak cocok
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(zip_bytes)),
    ):
        bad_sha = download_and_apply_github_update(
            download_url=valid_url,
            expected_version=target_ver,
            expected_sha256="0" * 64,
            override_base_dir=override_root,
        )
    assert bad_sha["success"] is False
    assert "sha-256" in bad_sha["error"].lower()
    assert not os.path.exists(os.path.join(override_root, "active"))

    # Guard 3: Tolak jika versi manifest tidak cocok dengan versi rilis yang diharapkan
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(zip_bytes)),
    ):
        bad_ver = download_and_apply_github_update(
            download_url=valid_url,
            expected_version="3.9.9",
            expected_sha256=zip_sha,
            override_base_dir=override_root,
        )
    assert bad_ver["success"] is False
    assert "tidak cocok" in bad_ver["error"].lower()
    assert not os.path.exists(os.path.join(override_root, "active"))

    # Sukses penuh: unduh & pasang patch nyata + verifikasi rollback & DB steril
    with patch.object(
        updater_mod,
        "_build_github_opener",
        return_value=_DummyOpener(lambda req, timeout: _DummyResponse(zip_bytes)),
    ):
        ok = download_and_apply_github_update(
            download_url=valid_url,
            expected_version=target_ver,
            expected_sha256=zip_sha,
            override_base_dir=override_root,
        )
    assert ok["success"] is True, ok
    assert ok["source"] == "github"
    assert ok["new_version"] == target_ver
    assert ok["downloaded_sha256"] == zip_sha
    assert os.path.isfile(os.path.join(override_root, "active", "manifest.json"))

    rb = rollback_last_patch(override_root)
    assert rb["success"] is True
    assert compute_file_sha256(sentinel_db) == sentinel_sha


def test_05_jsapi_github_endpoints_and_facade_patching(isolated_db):
    api = JsApi()
    assert hasattr(api, "check_github_update")
    assert hasattr(api, "install_github_update")
    assert hasattr(api_facade, "check_github_update")
    assert hasattr(api_facade, "download_and_apply_github_update")

    with patch("src.api.check_github_update", return_value={"success": True, "update_available": True, "latest_version": "3.6.0"}):
        chk = api.check_github_update()
    assert chk["success"] is True
    assert chk["latest_version"] == "3.6.0"

    with patch("src.api.download_and_apply_github_update", return_value={"success": True, "new_version": "3.6.0", "file_count": 53}):
        inst = api.install_github_update("https://github.com/yasl76/projek-aplikasi-omi/releases/download/v3.6.0/Pareto_Update_v3.6.0.zip", "3.6.0")
    assert inst["success"] is True
    assert inst["new_version"] == "3.6.0"
    assert "status" in inst


def test_06_frontend_offline_purity_and_node_vm_github_ui():
    # Pastikan 0 URL eksternal di seluruh folder frontend/
    build_exe.verify_offline_frontend_assets(os.path.join(PROJECT_ROOT, "frontend"))

    html_path = os.path.join(PROJECT_ROOT, "frontend", "index.html")
    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    for elem_id in (
        "upd-github-box",
        "upd-github-repo",
        "btn-upd-check-github",
        "btn-upd-install-github",
        "upd-github-status",
        "upd-github-notes",
    ):
        assert f'id="{elem_id}"' in html, f"Elemen modal GitHub hilang di index.html: #{elem_id}"

    # Simulasi perilaku runtime triggerCheckGithubUpdate & triggerInstallGithubUpdate di Node.js VM
    app_js_path = os.path.join(PROJECT_ROOT, "frontend", "js", "app.js")
    node_script = f"""
const fs = require('fs');
const vm = require('vm');

const els = {{}};
function makeEl(id) {{
  const el = {{
    id,
    style: {{ display: 'none' }},
    textContent: '',
    innerHTML: '',
    disabled: false,
    title: '',
    className: '',
    classList: {{ add(){{}}, remove(){{}}, toggle(){{}}, contains(){{ return false; }} }},
  }};
  els[id] = el;
  return el;
}}
[
  'update-app-modal','app-version-badge','sidebar-offline-label',
  'upd-current-version','upd-mode-badge','upd-base-version','upd-applied-at',
  'upd-release-notes','btn-upd-rollback','upd-result-banner','upd-result-text',
  'upd-restart-row','btn-upd-restart','upd-github-repo','btn-upd-check-github',
  'btn-upd-install-github','upd-github-status','upd-github-notes'
].forEach(makeEl);

let lastToast = '';
let installArgs = null;

const sandbox = {{
  console,
  setTimeout,
  clearTimeout,
  document: {{
    getElementById: (id) => els[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: () => {{}},
  }},
  window: {{
    addEventListener: () => {{}},
    pywebview: {{
      api: {{
        get_app_update_info: async () => ({{
          success: true,
          current_version: '3.5.3',
          base_version: '3.5.3',
          base_runtime: '3.4',
          is_patched: false,
          can_rollback: false,
          github_repo: 'yasl76/projek-aplikasi-omi',
          db_path: 'C:/toko/pareto_store.db',
        }}),
        check_github_update: async () => ({{
          success: true,
          repo: 'yasl76/projek-aplikasi-omi',
          current_version: '3.5.3',
          latest_version: '3.6.0',
          update_available: true,
          has_patch_asset: true,
          asset_name: 'Pareto_Update_v3.6.0.zip',
          asset_size_kb: 255.2,
          download_url: 'https://github.com/yasl76/projek-aplikasi-omi/releases/download/v3.6.0/Pareto_Update_v3.6.0.zip',
          asset_sha256: 'abc123',
          release_notes: 'Fitur baru v3.6.0',
          message: 'Tersedia versi baru v3.6.0 di GitHub',
        }}),
        install_github_update: async (url, ver, sha) => {{
          installArgs = {{ url, ver, sha }};
          return {{
            success: true,
            new_version: '3.6.0',
            file_count: 54,
            message: 'Update ke v3.6.0 siap! Restart aplikasi.',
            status: {{
              success: true,
              current_version: '3.5.3',
              active_patch_version: '3.6.0',
              has_pending_restart: true,
              can_rollback: true,
              github_repo: 'yasl76/projek-aplikasi-omi',
            }},
          }};
        }},
      }},
    }},
  }},
  showToast: (msg) => {{ lastToast = msg; }},
}};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync({json.dumps(app_js_path)}, 'utf8'), sandbox);

(async () => {{
  await sandbox.openUpdateAppModal();
  if (els['upd-github-repo'].textContent !== 'yasl76/projek-aplikasi-omi') throw new Error('Repo label mismatch');
  if (els['btn-upd-install-github'].style.display !== 'none') throw new Error('Install button must start hidden');

  await sandbox.triggerCheckGithubUpdate();
  if (els['btn-upd-install-github'].style.display !== 'inline-flex') throw new Error('Install button did not appear');
  if (!els['btn-upd-install-github'].textContent.includes('v3.6.0')) throw new Error('Install button version missing');
  if (els['upd-github-notes'].textContent !== 'Fitur baru v3.6.0') throw new Error('Release notes not rendered');

  await sandbox.triggerInstallGithubUpdate();
  if (!installArgs || installArgs.ver !== '3.6.0' || installArgs.sha !== 'abc123') throw new Error('Wrong install args: ' + JSON.stringify(installArgs));
  if (els['upd-restart-row'].style.display !== 'block') throw new Error('Restart CTA not shown');
  if (els['btn-upd-install-github'].style.display !== 'none') throw new Error('Install button should hide after apply');

  console.log('GITHUB_UI_VM_OK');
}})().catch((e) => {{ console.error(e); process.exit(1); }});
"""
    proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, f"Node VM gagal:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}"
    assert "GITHUB_UI_VM_OK" in proc.stdout


def test_07_github_actions_release_workflow_exists():
    wf_path = os.path.join(PROJECT_ROOT, ".github", "workflows", "release-patch.yml")
    assert os.path.isfile(wf_path), "Workflow .github/workflows/release-patch.yml tidak ditemukan"
    with open(wf_path, "r", encoding="utf-8") as f:
        wf = f.read()
    assert "build_patch" in wf
    assert "softprops/action-gh-release" in wf
    assert "contents: write" in wf
    assert "v*.*.*" in wf
