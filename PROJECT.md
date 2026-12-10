# Project: Sistem Analisa Pareto Toko (Production Distribution & Mobile Access)

## Architecture
- **Desktop Application**: Python 3.12 + PyWebView (Windows WebView2) + SQLite + Openpyxl.
- **Embedded Web & Mobile Server**: Built-in Bottle 0.13.4 WSGI server running on a daemon thread (`0.0.0.0:8080`), serving static assets and API endpoints over local Wi-Fi.
- **Client-Side Polyfill**: Transparent JS Proxy in `frontend/js/utils.js` routing `window.pywebview.api` calls to `/api/call/<method>` for mobile web browsers, allowing 100% code reuse of frontend modules (`dashboard.js`, `pareto.js`, `trend.js`, `recap.js`, `pb.js`).
- **Data Layer & Non-Admin Persistence**:
  - Development mode: uses `data/pareto_store.db` in workspace root.
  - Frozen (installed) mode: uses `%APPDATA%\SistemParetoToko\data\pareto_store.db`, automatically seeded on first launch from the bundled pristine template. Non-admin users without write access to `C:\Program Files` have full read/write access to AppData.
  - Installer upgrades replace program binaries in `{app}` without touching `%APPDATA%`, preserving store sales history.
- **Mobile Responsive Design**: CSS media queries (`@media (max-width: 768px)`) with a 5-tab Mobile Bottom Navigation Bar (Dashboard, Pareto, Tren 12 Bln, Rekap, Rekomendasi PB), 2-column KPI grid, `.table-responsive` horizontally scrollable tables, and touch-enabled SVG charts. Zero horizontal scroll on primary navigation.
- **Installer & Distribution**: Single-file `Setup.exe` built via PyInstaller 6.22.3 and Inno Setup 6.7.3 (`ISCC.exe`), registered in Windows Apps & Features, supporting unattended silent installation (`/VERYSILENT`).

## Feature Inventory
| # | Feature | Description | Milestone | Source |
|---|---------|-------------|-----------|--------|
| 1 | Pareto Excel Export Fix | Fix `TypeError: export_pareto_to_excel() got unexpected keyword argument 'store_name'` in `src/pareto_engine.py:196` | M1 | Survey Explorer 1 (BUG-01) |
| 2 | Production Database Sanitization | Remove test periods (ID 453 & 454) and clear test PB sessions from `data/pareto_store.db`, leaving exactly 3 official periods (Juni, Juli, Agustus 2026, 3,235 items) | M1 | Survey Explorer 1 & 2 (BUG-02) |
| 3 | Windows File Lock Mitigation | Add explicit `wb.close()` to all Excel export routines in `src/recap_engine.py`, `src/pareto_engine.py`, `src/pb_engine.py` to prevent `[WinError 32]` | M1 | Survey Explorer 1 (BUG-03) |
| 4 | Test Suite Isolation | Ensure all unit tests run against temporary/isolated databases via `set_db_path()` so test execution never mutates `data/pareto_store.db` | M1 | Survey Explorer 1 & 2 (BUG-04) |
| 5 | Min-Max / Safety Stock Guard | Confirm deferred Min-Max feature is not built and no broken stubs remain | M1 | Survey Explorer 1 & ORIGINAL_REQUEST |
| 6 | Embedded Bottle Daemon Server | Implement lightweight background HTTP server on `0.0.0.0:8080` in `src/server.py` serving static files & API | M2 | Survey Explorer 3 (R3) |
| 7 | LAN IP Discovery & Desktop Pairing Modal | Provide automatic Wi-Fi IP detection (`192.168.x.x`) and pairing modal/QR info on desktop UI for store staff | M2 | Survey Explorer 3 (R3) |
| 8 | Universal JS API Proxy Polyfill | Provide transparent JS Proxy in `frontend/js/utils.js` bridging PyWebView API calls to HTTP fetch for standard browsers | M2 | Survey Explorer 3 (R3) |
| 9 | Strict Read-Only Security Whitelist | Enforce read-only whitelist on server (HTTP 403 on upload/delete/export); hide upload/export buttons on mobile | M2 | Survey Explorer 3 (R3) |
| 10 | Mobile Viewport Responsiveness (390px) | Implement mobile bottom navigation bar (5 core tabs), 2-col KPI grid, responsive table cards, touch charts, zero JS errors | M2 | Survey Explorer 3 (R3) |
| 11 | Headless Mobile Automated Verification | Implement automated test using Edge headless CDP on 390x844 viewport verifying 5 pages and 0 console errors | M2 | Survey Explorer 3 (R3) |
| 12 | AppData Relocation & Template Seeding | In frozen mode, resolve DB to `%APPDATA%\SistemParetoToko\data\pareto_store.db` and seed on first run | M3 | Survey Explorer 2 (R2) |
| 13 | PyInstaller Spec & Build Script | Single build script compiling application to `dist\SistemParetoToko` bundling Bottle, templates, static, pristine DB | M3 | Survey Explorer 2 (R2) |
| 14 | Inno Setup 6 Script & Setup.exe | Create `installer.iss` and compile single-file `Setup.exe` with Next-Next-Finish wizard, shortcuts, uninstaller | M3 | Survey Explorer 2 (R2) |
| 15 | Silent Installation Support | Verify Setup.exe supports `/VERYSILENT /SUPPRESSMSGBOXES /DIR=...` for unattended deployment | M3 | Survey Explorer 2 (R2) |
| 16 | Non-Admin & Upgrade Data Preservation | Test that non-admin accounts can write/upload, and reinstalling Setup.exe preserves store sales history | M3 | Survey Explorer 2 (R2) |
| 17 | Clean Uninstallation | Verify uninstaller in Windows Apps & Features cleanly removes program files and shortcuts | M3 | Survey Explorer 2 (R2) |
| 18 | E2E Regression & Frozen Smoke Tests | Automated E2E verification of frozen binary: silent install, 3 periods display, upload Aug.xls, daily PB upload, Excel export | M4 | ORIGINAL_REQUEST Criteria |
| 19 | Comprehensive Indonesian Non-Technical Report | Author `LAPORAN_AUDIT_DAN_PANDUAN.md` covering all bugs found, reproduction steps, impacts, fixes, tests, risks, installation and Android guides | M5 | ORIGINAL_REQUEST R4 |

## Milestones
| # | Name | Scope | Dependencies | Status |
|---|------|-------|-------------|--------|
| M1 | Desktop Core Audit, Bug Fixes & DB Sanitization | Features 1, 2, 3, 4, 5 (BUG-01 to BUG-04, DB cleanup, test isolation) | none | IN_PROGRESS |
| M2 | Android Read-Only Access & Mobile Viewport UI | Features 6, 7, 8, 9, 10, 11 (Bottle server, JS Proxy, 390px CSS, Read-Only enforcement, Edge CDP test) | M1 | PLANNED |
| M3 | Windows Packaging, Non-Admin Persistence & Setup.exe | Features 12, 13, 14, 15, 16, 17 (AppData DB path, PyInstaller build, Inno Setup Setup.exe, uninstaller) | M1, M2 | PLANNED |
| M4 | E2E Testing Track & Frozen Smoke Verification | Feature 18 (Full test suite 100% pass, silent install, frozen binary smoke test, non-admin simulation, upgrade test) | M1, M2, M3 | PLANNED |
| M5 | Comprehensive Indonesian Non-Technical Report (R4) | Feature 19 (Author authoritative non-technical report with bug ledger, risk analysis, Windows & Android user guides) | M4 | PLANNED |

## Interface Contracts
### Desktop Backend ↔ Mobile Client
- **Protocol**: HTTP/1.1 REST over local network (`http://<LAN_IP>:8080`).
- **Endpoint**: `POST /api/call/<method_name>` with JSON body `{"args": [...]}`.
- **Response**: JSON `{"result": ...}` or `{"error": ...}`.
- **Allowed Methods (Whitelist)**:
  `get_periods`, `get_period_data`, `get_available_years`, `get_item_trend`, `search_trend_items`, `get_active_pb_session_info`, `get_multi_period_recap`, `get_pb_data`.
- **Blocked Methods (HTTP 403 Forbidden)**:
  `upload_excel_dialog`, `upload_pb_session_dialog`, `clear_pb_session`, `delete_period_by_id`, `export_pareto_excel`, `export_recap_excel`, `export_pb_excel`.

### Database Path Resolution Contract
- `get_db_path()`:
  - If `os.environ.get('PARETO_DB_PATH')` is set: returns that path (used by all automated tests).
  - If `getattr(sys, 'frozen', False)`: returns `os.path.join(os.environ['APPDATA'], 'SistemParetoToko', 'data', 'pareto_store.db')`.
  - Else (development): returns `c:\projek aplikasi omi\data\pareto_store.db`.
- `init_db()`:
  - If target db file does not exist, copies from bundled template `data/pareto_store.db`.

## Code Layout
```
c:\projek aplikasi omi\
├── .agents\
│   └── teamwork\
│       ├── orchestrator_1\
│       └── ...
├── data\
│   └── pareto_store.db        # Production template DB (must have strictly 3 periods: Juni, Juli, Agustus 2026, 3235 items)
├── frontend\
│   ├── css\
│   │   ├── style.css          # Desktop styles + @media (max-width: 768px) mobile responsive styles
│   │   └── mobile.css         # Dedicated mobile navigation & viewport styles (if modular)
│   ├── js\
│   │   ├── utils.js           # waitForBridge + transparent JS Proxy polyfill
│   │   ├── app.js, dashboard.js, pareto.js, trend.js, recap.js, pb.js
│   └── index.html
├── src\
│   ├── app.py                 # Application bootstrap & pywebview launcher
│   ├── server.py              # Embedded Bottle server for local network & mobile access
│   ├── database.py            # SQLite database manager & AppData path resolution
│   ├── pareto_engine.py       # Pareto calculation & Excel export (with store_name fix & wb.close)
│   ├── recap_engine.py        # Multi-period recap engine (with wb.close)
│   ├── pb_engine.py           # PB recommendation engine (with wb.close)
│   ├── chart_engine.py        # Trend charts & SVG generators
│   └── excel_parser.py        # Excel file parser for period & PB uploads
├── tests\
│   ├── test_core.py
│   ├── test_full_features.py
│   ├── test_edge_cases.py
│   ├── test_installer_and_upload_fixes.py
│   ├── test_mobile_api_and_responsive.py   # New M2 test suite (Bottle server, read-only 403, Edge CDP)
│   └── test_frozen_binary_smoke.py         # New M4 frozen smoke test suite
├── build_installer.py         # PyInstaller + Inno Setup build automation script
├── installer.iss              # Inno Setup 6 configuration script
├── LAPORAN_AUDIT_DAN_PANDUAN.md # Final R4 non-technical Indonesian report
└── main.py
```
