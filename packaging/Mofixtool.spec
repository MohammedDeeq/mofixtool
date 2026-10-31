# -*- mode: python ; coding: utf-8 -*-
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_submodules

hiddenimports = []
hiddenimports += collect_submodules('mofixtool')

# cryptography ships a compiled _rust module (AES-GCM backup) — bundle its
# binaries/data explicitly so the packaged app can import it.
crypto_datas, crypto_binaries, crypto_hidden = collect_all('cryptography')
hiddenimports += crypto_hidden

# This Python 3.15 build ships abi3t-compat/python3t.dll so free-threaded
# abi3 wheels (cryptography's _rust.pyd links python3t.dll) load on the GIL
# build. PyInstaller doesn't know about it, so bundle it next to the app.
for _cand in (os.path.join(sys.base_prefix, "abi3t-compat", "python3t.dll"),
              os.path.join(sys.base_prefix, "python3t.dll")):
    if os.path.isfile(_cand):
        crypto_binaries.append((_cand, "."))
        break


a = Analysis(
    ['mofixtool_gui.py'],
    pathex=[],
    binaries=crypto_binaries,
    datas=crypto_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'pytest'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Mofixtool',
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
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Mofixtool',
)
