"""Cross-platform native application icon resolution and OS window/dock hooks."""

from __future__ import annotations

import ctypes
import inspect
import sys
from pathlib import Path
from typing import Any

APP_USER_MODEL_ID = "Alchemix.Desktop"

_IMAGE_ICON = 1
_LR_LOADFROMFILE = 0x0010
_WM_SETICON = 0x0080
_ICON_SMALL = 0
_ICON_BIG = 1
_SM_CXICON = 11
_SM_CYICON = 12
_SM_CXSMICON = 49
_SM_CYSMICON = 50

# Retain and cache loaded HICON handles for the process lifetime to avoid GDI leaks.
_LOADED_ICON_HANDLES: list[int] = []
_ICON_HANDLE_CACHE: dict[tuple[str, int, int], int] = {}


def _icon_filename_for_platform(platform_name: str) -> str:
    if platform_name == "win32":
        return "alchemix.ico"
    if platform_name == "darwin":
        return "alchemix.icns"
    return "alchemix.png"


def resolve_app_icon_path(platform_name: str | None = None) -> Path | None:
    """Resolve the bundled native app icon path for the target platform."""
    target_platform = sys.platform if platform_name is None else platform_name
    filename = _icon_filename_for_platform(target_platform)

    candidates: list[Path] = [Path(__file__).resolve().parents[1] / "assets" / filename]
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str) and meipass:
        candidates.append(Path(meipass) / "src" / "alchemix" / "assets" / filename)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def set_windows_app_user_model_id(app_id: str = APP_USER_MODEL_ID) -> bool:
    """Set the Windows AppUserModelID before creating windows so taskbar uses our icon."""
    if sys.platform != "win32":
        return False
    try:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        shell32 = windll.shell32
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
        result = int(shell32.SetCurrentProcessExplicitAppUserModelID(app_id))
        return result == 0
    except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError):
        return False


def apply_windows_window_icon(hwnd: int, icon_path: Path) -> bool:
    """Apply small and large HICON handles from an .ico file to a Windows HWND."""
    if sys.platform != "win32" or hwnd <= 0 or not icon_path.is_file():
        return False
    try:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
        user32 = windll.user32

        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LoadImageW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_wchar_p,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.LoadImageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint,
            ctypes.c_size_t,
            ctypes.c_void_p,
        ]
        user32.SendMessageW.restype = ctypes.c_void_p

        small_w = int(user32.GetSystemMetrics(_SM_CXSMICON)) or 16
        small_h = int(user32.GetSystemMetrics(_SM_CYSMICON)) or 16
        big_w = int(user32.GetSystemMetrics(_SM_CXICON)) or 32
        big_h = int(user32.GetSystemMetrics(_SM_CYICON)) or 32

        icon_key = str(icon_path)

        def _load_or_get_icon(width: int, height: int) -> int:
            cache_key = (icon_key, width, height)
            cached = _ICON_HANDLE_CACHE.get(cache_key)
            if cached:
                return cached
            handle = user32.LoadImageW(
                None,
                icon_key,
                _IMAGE_ICON,
                width,
                height,
                _LR_LOADFROMFILE,
            )
            if handle:
                handle_int = int(handle)
                _ICON_HANDLE_CACHE[cache_key] = handle_int
                _LOADED_ICON_HANDLES.append(handle_int)
                return handle_int
            return 0

        h_small = _load_or_get_icon(small_w, small_h)
        h_big = _load_or_get_icon(big_w, big_h)

        applied = False
        if h_small:
            user32.SendMessageW(
                ctypes.c_void_p(hwnd),
                _WM_SETICON,
                _ICON_SMALL,
                ctypes.c_void_p(h_small),
            )
            applied = True
        if h_big:
            user32.SendMessageW(
                ctypes.c_void_p(hwnd),
                _WM_SETICON,
                _ICON_BIG,
                ctypes.c_void_p(h_big),
            )
            applied = True
        return applied
    except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError):
        return False


def apply_macos_dock_icon(icon_path: Path) -> bool:
    """Apply the macOS Dock icon via AppKit when available."""
    if sys.platform != "darwin" or not icon_path.is_file():
        return False
    try:
        import AppKit  # type: ignore[import-not-found]

        ns_image = AppKit.NSImage.alloc().initWithContentsOfFile_(str(icon_path))
        if ns_image is None:
            return False
        AppKit.NSApplication.sharedApplication().setApplicationIconImage_(ns_image)
        return True
    except Exception:
        return False


def build_webview_start_kwargs(
    dev_url: str | None,
    icon_path: Path | None,
    webview_start_fn: Any,
) -> dict[str, Any]:
    """Build kwargs for webview.start(), passing icon only if supported and present."""
    kwargs: dict[str, Any] = {"debug": bool(dev_url)}
    if icon_path is None or not icon_path.is_file():
        return kwargs
    try:
        sig = inspect.signature(webview_start_fn)
    except (TypeError, ValueError):
        return kwargs
    icon_param = sig.parameters.get("icon")
    if icon_param is not None and icon_param.kind in (
        inspect.Parameter.POSITIONAL_OR_KEYWORD,
        inspect.Parameter.KEYWORD_ONLY,
    ):
        kwargs["icon"] = str(icon_path)
    return kwargs


__all__ = [
    "APP_USER_MODEL_ID",
    "apply_macos_dock_icon",
    "apply_windows_window_icon",
    "build_webview_start_kwargs",
    "resolve_app_icon_path",
    "set_windows_app_user_model_id",
]
