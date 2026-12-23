"""Win32 helpers for exact frameless maximize/restore bounds and native dragging."""

from __future__ import annotations

import ctypes
import sys
from typing import Any

MONITOR_DEFAULTTONEAREST = 2
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2


def is_windows() -> bool:
    """Return True when running on Windows."""
    return sys.platform == "win32"


def compute_centered_bounds(
    work_left: int,
    work_top: int,
    work_right: int,
    work_bottom: int,
    width_px: int,
    height_px: int,
) -> tuple[int, int, int, int]:
    """Clamp requested size to a monitor work area and return centered (x, y, w, h)."""
    work_w = max(1, int(work_right) - int(work_left))
    work_h = max(1, int(work_bottom) - int(work_top))
    clamped_w = max(1, min(int(width_px), work_w))
    clamped_h = max(1, min(int(height_px), work_h))
    x = int(work_left) + (work_w - clamped_w) // 2
    y = int(work_top) + (work_h - clamped_h) // 2
    return (x, y, clamped_w, clamped_h)


def get_window_hwnd(window: Any) -> int | None:
    """Extract the native Win32 HWND integer from a pywebview window."""
    if window is None:
        return None
    native = getattr(window, "native", None)
    handle = getattr(native, "Handle", None)
    if handle is None:
        return None
    to_int64 = getattr(handle, "ToInt64", None)
    if to_int64 is None:
        return None
    try:
        hwnd = int(to_int64())
    except Exception:
        return None
    return hwnd if hwnd > 0 else None


def _get_user32() -> Any:
    return ctypes.windll.user32  # type: ignore[attr-defined]


def _make_rect_and_monitor_info() -> tuple[Any, Any]:
    from ctypes import wintypes

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    return wintypes.RECT, _MONITORINFO


def get_monitor_work_area(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return physical pixel rcWork (left, top, right, bottom) for the window's monitor."""
    if not is_windows() or not hwnd:
        return None
    try:
        from ctypes import wintypes

        user32 = _get_user32()
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HANDLE

        _, monitor_info_cls = _make_rect_and_monitor_info()
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(monitor_info_cls)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        monitor = user32.MonitorFromWindow(wintypes.HWND(hwnd), MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return None
        info = monitor_info_cls()
        info.cbSize = ctypes.sizeof(monitor_info_cls)
        if not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        rc = info.rcWork
        return (int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))
    except Exception:
        return None


def get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return current outer window bounds as (x, y, width, height)."""
    if not is_windows() or not hwnd:
        return None
    try:
        from ctypes import wintypes

        user32 = _get_user32()
        rect_cls, _ = _make_rect_and_monitor_info()
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(rect_cls)]
        user32.GetWindowRect.restype = wintypes.BOOL

        rect = rect_cls()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect)):
            return None
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width <= 0 or height <= 0:
            return None
        return (int(rect.left), int(rect.top), width, height)
    except Exception:
        return None


def get_window_dpi_scale(hwnd: int) -> float:
    """Return window DPI scaling factor (e.g. 1.0, 1.25, 1.5); defaults to 1.0."""
    if not is_windows() or not hwnd:
        return 1.0
    try:
        from ctypes import wintypes

        user32 = _get_user32()
        get_dpi = getattr(user32, "GetDpiForWindow", None)
        if get_dpi is None:
            return 1.0
        get_dpi.argtypes = [wintypes.HWND]
        get_dpi.restype = wintypes.UINT
        dpi = int(get_dpi(wintypes.HWND(hwnd)))
        return dpi / 96.0 if dpi > 0 else 1.0
    except Exception:
        return 1.0


def set_window_bounds(hwnd: int, x: int, y: int, width: int, height: int) -> bool:
    """Move and resize a Win32 window to exact physical pixel bounds."""
    if not is_windows() or not hwnd or width <= 0 or height <= 0:
        return False
    try:
        from ctypes import wintypes

        user32 = _get_user32()
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL
        ok = user32.SetWindowPos(
            wintypes.HWND(hwnd),
            None,
            int(x),
            int(y),
            int(width),
            int(height),
            SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
        )
        return bool(ok)
    except Exception:
        return False


def apply_maximized_bounds(window: Any) -> tuple[int, int, int, int] | None:
    """Resize and position a frameless window to exactly fill its active monitor rcWork."""
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return None
    work_area = get_monitor_work_area(hwnd)
    if work_area is None:
        return None
    left, top, right, bottom = work_area
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return None
    if not set_window_bounds(hwnd, left, top, width, height):
        return None
    return (left, top, width, height)


def apply_restored_bounds(
    window: Any,
    restore_bounds: tuple[int, int, int, int] | None,
    default_width_logical: int,
    default_height_logical: int,
) -> bool:
    """Restore saved bounds if valid, otherwise center default logical size in rcWork."""
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return False
    if restore_bounds is not None and restore_bounds[2] > 0 and restore_bounds[3] > 0:
        x, y, width, height = restore_bounds
        return set_window_bounds(hwnd, x, y, width, height)

    work_area = get_monitor_work_area(hwnd)
    if work_area is None:
        return False
    scale = get_window_dpi_scale(hwnd)
    target_w = max(1, round(int(default_width_logical) * scale))
    target_h = max(1, round(int(default_height_logical) * scale))
    x, y, width, height = compute_centered_bounds(*work_area, target_w, target_h)
    return set_window_bounds(hwnd, x, y, width, height)


def start_native_drag(window: Any) -> bool:
    """Initiate a native OS window drag via ReleaseCapture + WM_NCLBUTTONDOWN/HTCAPTION."""
    if not is_windows():
        return False
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return False

    def _begin_drag() -> None:
        from ctypes import wintypes

        user32 = _get_user32()
        user32.ReleaseCapture.argtypes = []
        user32.ReleaseCapture.restype = wintypes.BOOL
        user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.PostMessageW.restype = wintypes.BOOL
        user32.ReleaseCapture()
        user32.PostMessageW(wintypes.HWND(hwnd), WM_NCLBUTTONDOWN, HTCAPTION, 0)

    try:
        native = getattr(window, "native", None)
        if native is not None and getattr(native, "InvokeRequired", False):
            invoke = getattr(native, "Invoke", None)
            if callable(invoke):
                try:
                    from System import Action  # type: ignore[import-not-found]

                    invoke(Action(_begin_drag))
                    return True
                except Exception:
                    pass
        _begin_drag()
        return True
    except Exception:
        return False


__all__ = [
    "HTCAPTION",
    "MONITOR_DEFAULTTONEAREST",
    "SWP_FRAMECHANGED",
    "SWP_NOZORDER",
    "SWP_SHOWWINDOW",
    "WM_NCLBUTTONDOWN",
    "apply_maximized_bounds",
    "apply_restored_bounds",
    "compute_centered_bounds",
    "get_monitor_work_area",
    "get_window_dpi_scale",
    "get_window_hwnd",
    "get_window_rect",
    "is_windows",
    "set_window_bounds",
    "start_native_drag",
]
