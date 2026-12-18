# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the desktop app. Build with: pyinstaller --noconfirm desktop.spec

macOS: onedir .app bundle (dist/Download Web Media.app)
Windows: single-file exe (dist/Download Web Media.exe)
"""
import sys
import shutil

from PyInstaller.utils.hooks import collect_data_files, collect_all

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"

ejs_datas, ejs_binaries, ejs_imports = collect_all("yt_dlp_ejs")

deno_path = shutil.which("deno")
deno_binaries = [(deno_path, ".")] if deno_path else []

hiddenimports = ["imageio_ffmpeg"] + ejs_imports

if IS_MAC:
    hiddenimports.append("webview.platforms.cocoa")
elif IS_WIN:
    hiddenimports += ["webview.platforms.winforms", "webview.platforms.edgechromium"]

a = Analysis(
    ["desktop.py"],
    pathex=[],
    binaries=ejs_binaries + deno_binaries,
    datas=[("static", "static")] + collect_data_files("imageio_ffmpeg") + ejs_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)


pyz = PYZ(a.pure)

if IS_MAC:
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="Download Web Media",
        debug=False,
        strip=False,
        upx=False,
        console=False,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        name="Download Web Media",
    )
    app = BUNDLE(
        coll,
        name="Download Web Media.app",
        icon=None,
        bundle_identifier="com.videodownloadapp.desktop",
        info_plist={
            "NSHighResolutionCapable": True,
            "CFBundleShortVersionString": "1.0.0",
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="Download Web Media",
        debug=False,
        strip=False,
        upx=False,
        console=False,
    )
