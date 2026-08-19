# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

import os

datas = [('icon.ico', '.'), ('autotrivo_theme.json', '.')]
binaries = []
hiddenimports = ['PIL._tkinter_finder']

# The FB Engine page matches Facebook's UI against reference screenshots, so the
# template PNGs have to ship with the EXE. Skipped silently when absent - that
# page still loads, only the image-driven tasks are unavailable.
if os.path.isdir(os.path.join('fbtool', 'assets')):
    datas += [(os.path.join('fbtool', 'assets'), 'assets')]

# customtkinter ships theme/asset JSON that must be bundled; praw has dynamic bits.
# selenium/cv2 are pulled in by the FB Engine page.
for pkg in ('customtkinter', 'praw', 'prawcore', 'CTkMessagebox', 'selenium', 'cv2'):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception:
        pass

hiddenimports += ['fbtool', 'fbtool.fbengine', 'numpy']

a = Analysis(
    ['run_gui.py'],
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
    a.binaries,
    a.datas,
    [],
    name='AutoTrivoSocial',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='icon.ico',
)
