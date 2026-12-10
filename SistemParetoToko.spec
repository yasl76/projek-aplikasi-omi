# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_all

datas = [('frontend', 'frontend'), ('assets', 'assets')]
binaries = []
hiddenimports = ['certifi', 'webview', 'pandas', 'numpy', 'openpyxl', 'xlrd', 'bottle', 'sqlite3', 'html.parser', 'src.api', 'src.api_modules', 'src.api_modules.dialogs', 'src.api_modules.pareto_api', 'src.api_modules.pb_api', 'src.api_modules.planogram_api', 'src.api_modules.trend_api', 'src.api_modules.ttn_api', 'src.category_engine', 'src.database', 'src.db', 'src.db.categories', 'src.db.connection', 'src.db.lpp_snapshots', 'src.db.modis', 'src.db.pb_sessions', 'src.db.periods', 'src.db.ttn', 'src.pareto_engine', 'src.parser', 'src.parsers', 'src.parsers.io_utils', 'src.parsers.lpp_parser', 'src.parsers.modis_parser', 'src.parsers.pareto_parser', 'src.pb_engine', 'src.pb', 'src.pb.exporter', 'src.pb.recommender', 'src.pb.stock_health', 'src.planogram_engine', 'src.recap_engine', 'src.recommendation_engine', 'src.updater', 'src.version']
datas += collect_data_files('certifi')
tmp_ret = collect_all('pywebview')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('clr_loader')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('pythonnet')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('bottle')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SistemParetoToko',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['C:/projek aplikasi omi/assets/icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='SistemParetoToko',
)
