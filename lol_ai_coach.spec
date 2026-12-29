# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for packaging LOL AI Coach on Windows."""

from pathlib import Path

project_root = Path.cwd()

datas = [
    (str(project_root / "config"), "config"),
]

hiddenimports = [
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "backend.overlay.qt_runner",
]

a = Analysis(
    ["main.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LOL-AI-Coach",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="LOL-AI-Coach",
)
