# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Alchemix Thin Bootstrapper.

Reads environment variables provided by scripts/build_local.py:
  ALCHEMIX_STAGED_PAYLOAD  Directory containing staged app files (excludes ui_graphics/, tests/).
  ALCHEMIX_UV_BINARY       Path to the bundled uv / uv.exe binary.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

REPO_ROOT = Path(SPECPATH).resolve().parents[1]  # type: ignore[name-defined]
STAGED_PAYLOAD = os.environ.get("ALCHEMIX_STAGED_PAYLOAD", "").strip()
UV_BINARY = os.environ.get("ALCHEMIX_UV_BINARY", "").strip()

datas: list[tuple[str, str]] = []
if STAGED_PAYLOAD:
    payload_path = Path(STAGED_PAYLOAD).resolve()
    if not payload_path.is_dir():
        raise FileNotFoundError(f"ALCHEMIX_STAGED_PAYLOAD does not exist: {payload_path}")
    datas.append((str(payload_path), "payload"))

binaries: list[tuple[str, str]] = []
if UV_BINARY:
    uv_path = Path(UV_BINARY).resolve()
    if not uv_path.is_file():
        raise FileNotFoundError(f"ALCHEMIX_UV_BINARY does not exist: {uv_path}")
    binaries.append((str(uv_path), "."))

if sys.platform == "win32":
    icon_file: str | None = str(REPO_ROOT / "src" / "alchemix" / "assets" / "alchemix.ico")
elif sys.platform == "darwin":
    icon_file = str(REPO_ROOT / "src" / "alchemix" / "assets" / "alchemix.icns")
else:
    icon_file = str(REPO_ROOT / "src" / "alchemix" / "assets" / "alchemix.png")

if icon_file and not Path(icon_file).is_file():
    icon_file = None

a = Analysis(  # type: ignore[name-defined]
    [str(REPO_ROOT / "launcher" / "entrypoint.py")],
    pathex=[str(REPO_ROOT), str(REPO_ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "launcher",
        "launcher.bootstrap",
        "launcher.progress_window",
        "alchemix.platform",
        "alchemix.platform.hardware",
        "alchemix.platform.logging_base",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "ui_graphics",
        "tests",
        "torch",
        "torchaudio",
        "numpy",
        "scipy",
        "onnxruntime",
        "openvino",
        "fastapi",
        "uvicorn",
        "webview",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)  # type: ignore[name-defined]

exe = EXE(  # type: ignore[name-defined]
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Alchemix",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=sys.platform not in {"win32", "darwin"},
    icon=icon_file,
)

coll = COLLECT(  # type: ignore[name-defined]
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="Alchemix",
)

if sys.platform == "darwin":
    app = BUNDLE(  # type: ignore[name-defined]
        coll,
        name="Alchemix.app",
        icon=icon_file,
        bundle_identifier="com.alchemix.desktop",
        info_plist={
            "CFBundleDisplayName": "Alchemix",
            "CFBundleIconFile": "alchemix.icns",
            "NSHighResolutionCapable": True,
        },
    )
