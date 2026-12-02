# -*- mode: python ; coding: utf-8 -*-
#
# PyInstaller spec for the PocketCinema ingestion tool.
#   Build:  pyinstaller build_exe.spec
#   Output: dist/PocketCinemaIngest.exe  (single-file, windowed)
#
# To bundle ffmpeg/ffprobe inside the exe, drop ffmpeg.exe and ffprobe.exe into
# an `ffmpeg/` folder next to this spec before building. If absent, the tool
# falls back to ffmpeg/ffprobe on the system PATH (or the folder chosen in the UI).

import os
from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

here = os.path.abspath(os.getcwd())
binaries = []
ffdir = os.path.join(here, "ffmpeg")
for exe in ("ffmpeg.exe", "ffprobe.exe"):
    p = os.path.join(ffdir, exe)
    if os.path.isfile(p):
        binaries.append((p, "ffmpeg"))

# guessit ships data files it loads at runtime; collect them to be safe.
hiddenimports = collect_submodules("guessit") + collect_submodules("babelfish")

a = Analysis(
    ["main.py"],
    pathex=[here],
    binaries=binaries,
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz, a.scripts, a.binaries, a.zipfiles, a.datas, [],
    name="PocketCinemaIngest",
    debug=False,
    strip=False,
    upx=True,
    console=False,          # windowed (GUI) app
    disable_windowed_traceback=False,
)
