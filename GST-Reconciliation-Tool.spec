# -*- mode: python ; coding: utf-8 -*-

# webapp/web/ (HTML/CSS/JS/icons for the pywebview UI) isn't Python code, so
# PyInstaller's import-graph analysis can't discover it on its own -- walked
# and added explicitly. webapp/main.py's _web_dir() looks under
# sys._MEIPASS/web (NOT sys._MEIPASS/webapp/web) when frozen, so the dest dir
# below is rebased to 'web\...' rather than mirroring the source tree.
# pywebview/pythonnet's own native DLLs (WebView2Loader.dll etc.) are NOT
# listed here -- both ship an official PyInstaller hook (webview/__pyinstaller/
# hook-webview.py, pythonnet's own hook) that PyInstaller auto-discovers via
# their package entry points, so those are bundled automatically.
import os

webapp_web_datas = []
for _root, _dirs, _files in os.walk('webapp\\web'):
    _dest = os.path.join('web', os.path.relpath(_root, 'webapp\\web'))
    for _f in _files:
        webapp_web_datas.append((os.path.join(_root, _f), _dest))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('assets\\icon.ico', 'assets')] + webapp_web_datas,
    hiddenimports=[],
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
    name='GST-Reconciliation-Tool',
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
    icon=['assets\\icon.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='GST-Reconciliation-Tool',
)
