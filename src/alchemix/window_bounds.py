"""Win32 helpers for exact frameless maximize/restore bounds and native dragging."""

from __future__ import annotations

import contextlib
import ctypes
import sys
import threading
from collections.abc import Callable
from typing import Any, Literal, TypeVar

_T = TypeVar("_T")

MONITOR_DEFAULTTONEAREST = 2
DEFAULT_RESTORE_MAX_RATIO = 0.80
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
WM_NCLBUTTONDOWN = 0x00A1
HTCAPTION = 2
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
VK_LBUTTON = 0x01

ResizeEdge = Literal[
    "left",
    "right",
    "top",
    "bottom",
    "top-left",
    "top-right",
    "bottom-left",
    "bottom-right",
]

RESIZE_EDGE_HITTEST: dict[str, int] = {
    "left": HTLEFT,
    "right": HTRIGHT,
    "top": HTTOP,
    "top-left": HTTOPLEFT,
    "top-right": HTTOPRIGHT,
    "bottom": HTBOTTOM,
    "bottom-left": HTBOTTOMLEFT,
    "bottom-right": HTBOTTOMRIGHT,
}

_WIN32_LOCK = threading.Lock()
_win32_cache: tuple[Any, Any, Any, Any] | None = None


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


def compute_default_restored_bounds(
    work_left: int,
    work_top: int,
    work_right: int,
    work_bottom: int,
    width_px: int,
    height_px: int,
    max_ratio: float = DEFAULT_RESTORE_MAX_RATIO,
) -> tuple[int, int, int, int]:
    """Cap default restored size to at most max_ratio of rcWork and center it."""
    work_w = max(1, int(work_right) - int(work_left))
    work_h = max(1, int(work_bottom) - int(work_top))
    ratio = max(0.0, min(float(max_ratio), 1.0))
    max_w = max(1, int(work_w * ratio))
    max_h = max(1, int(work_h * ratio))
    capped_w = min(max(1, int(width_px)), max_w)
    capped_h = min(max(1, int(height_px)), max_h)
    return compute_centered_bounds(
        work_left,
        work_top,
        work_right,
        work_bottom,
        capped_w,
        capped_h,
    )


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


def _get_win32_api() -> tuple[Any, Any, Any, Any]:
    """Lazily initialize cached Win32 user32 bindings and struct classes once."""
    global _win32_cache
    if _win32_cache is not None:
        return _win32_cache
    with _WIN32_LOCK:
        if _win32_cache is not None:
            return _win32_cache
        from ctypes import wintypes

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            raise OSError("ctypes.windll is only available on Windows")
        user32 = windll.user32
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = wintypes.HANDLE

        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL

        get_dpi = getattr(user32, "GetDpiForWindow", None)
        if get_dpi is not None:
            get_dpi.argtypes = [wintypes.HWND]
            get_dpi.restype = wintypes.UINT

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

        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short

        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL

        user32.ReleaseCapture.argtypes = []
        user32.ReleaseCapture.restype = wintypes.BOOL

        user32.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.PostMessageW.restype = wintypes.BOOL

        _win32_cache = (user32, wintypes.RECT, _MONITORINFO, wintypes.POINT)
        return _win32_cache


def get_monitor_work_area(hwnd: int) -> tuple[int, int, int, int] | None:
    """Return physical pixel rcWork (left, top, right, bottom) for the window's monitor."""
    if not is_windows() or not hwnd:
        return None
    try:
        from ctypes import wintypes

        user32, _, monitor_info_cls, _ = _get_win32_api()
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

        user32, rect_cls, _, _ = _get_win32_api()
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

        user32, _, _, _ = _get_win32_api()
        get_dpi = getattr(user32, "GetDpiForWindow", None)
        if get_dpi is None:
            return 1.0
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

        user32, _, _, _ = _get_win32_api()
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


def clamp_bounds_to_work_area(
    bounds: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    """Clamp (x, y, width, height) so it fits completely inside work_area (l, t, r, b)."""
    x, y, width, height = int(bounds[0]), int(bounds[1]), int(bounds[2]), int(bounds[3])
    work_left = int(work_area[0])
    work_top = int(work_area[1])
    work_right = int(work_area[2])
    work_bottom = int(work_area[3])
    work_w = max(1, work_right - work_left)
    work_h = max(1, work_bottom - work_top)
    clamped_w = max(1, min(width, work_w))
    clamped_h = max(1, min(height, work_h))
    clamped_x = max(work_left, min(x, work_right - clamped_w))
    clamped_y = max(work_top, min(y, work_bottom - clamped_h))
    return (clamped_x, clamped_y, clamped_w, clamped_h)


def bounds_overflow_work_area(
    rect: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
) -> bool:
    """Return True if rect (x, y, w, h) extends outside work_area (l, t, r, b)."""
    x, y, w, h = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
    work_left = int(work_area[0])
    work_top = int(work_area[1])
    work_right = int(work_area[2])
    work_bottom = int(work_area[3])
    work_w = work_right - work_left
    work_h = work_bottom - work_top
    if work_w <= 0 or work_h <= 0:
        return False
    if w <= 0 or h <= 0:
        return True
    return (
        x < work_left
        or y < work_top
        or (x + w) > work_right
        or (y + h) > work_bottom
        or w > work_w
        or h > work_h
    )


def _invoke_on_ui_thread(native: Any, fn: Callable[[], _T]) -> tuple[bool, _T | None]:
    """Run fn on the WinForms UI thread when InvokeRequired is True (never falls back)."""
    try:
        if getattr(native, "IsDisposed", False) or getattr(native, "Disposing", False):
            return (False, None)
        invoke_required = bool(getattr(native, "InvokeRequired", False))
    except Exception:
        return (False, None)
    if invoke_required:
        try:
            invoke = getattr(native, "Invoke", None)
        except Exception:
            return (False, None)
        if not callable(invoke):
            return (False, None)
        result: list[_T | None] = [None]

        def _run() -> None:
            result[0] = fn()

        try:
            from System import Action  # type: ignore[import-not-found]

            invoke(Action(_run))
            return (True, result[0])
        except Exception:
            return (False, None)
    try:
        return (True, fn())
    except Exception:
        return (False, None)


def is_native_window_maximized(window: Any) -> bool:
    """Return True when the native WinForms WindowState is FormWindowState.Maximized."""
    if not is_windows() or window is None:
        return False
    native = getattr(window, "native", None)
    if native is None:
        return False

    def _check() -> bool:
        from System.Windows.Forms import FormWindowState  # type: ignore[import-not-found]

        return bool(getattr(native, "WindowState", None) == FormWindowState.Maximized)

    ok, result = _invoke_on_ui_thread(native, _check)
    return bool(result) if ok else False


def _is_native_window_minimized(window: Any) -> bool:
    """Return True when the native WinForms WindowState is FormWindowState.Minimized."""
    if not is_windows() or window is None:
        return False
    native = getattr(window, "native", None)
    if native is None:
        return False

    def _check() -> bool:
        from System.Windows.Forms import FormWindowState

        return bool(getattr(native, "WindowState", None) == FormWindowState.Minimized)

    ok, result = _invoke_on_ui_thread(native, _check)
    return bool(result) if ok else False


def reset_native_window_state_normal(window: Any) -> bool:
    """Reset native WinForms WindowState from Maximized to Normal on the UI thread."""
    if not is_windows() or window is None:
        return False
    native = getattr(window, "native", None)
    if native is None:
        return False

    def _reset() -> bool:
        from System.Windows.Forms import FormWindowState

        if getattr(native, "WindowState", None) == FormWindowState.Maximized:
            native.WindowState = FormWindowState.Normal
            return True
        return False

    ok, result = _invoke_on_ui_thread(native, _reset)
    return bool(result) if ok else False


def reconcile_window_bounds(
    window: Any,
    *,
    is_maximized: bool,
    restore_bounds: tuple[int, int, int, int] | None = None,
    default_width_logical: int = 1280,
    default_height_logical: int = 800,
) -> dict[str, Any]:
    """Ensure a frameless Windows window stays strictly inside rcWork without flicker."""
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return {
            "action": "unavailable",
            "hwnd": None,
            "before_rect": None,
            "after_rect": None,
            "work_area": None,
            "dpi_scale": 1.0,
            "native_maximized": False,
            "native_reset": False,
            "effective_maximized": bool(is_maximized),
        }

    if _is_native_window_minimized(window):
        return {
            "action": "skipped_minimized",
            "hwnd": hwnd,
            "before_rect": None,
            "after_rect": None,
            "work_area": None,
            "dpi_scale": get_window_dpi_scale(hwnd),
            "native_maximized": False,
            "native_reset": False,
            "effective_maximized": bool(is_maximized),
        }

    native_maximized = is_native_window_maximized(window)
    work_area = get_monitor_work_area(hwnd)
    before_rect = get_window_rect(hwnd)
    dpi_scale = get_window_dpi_scale(hwnd)
    effective_maximized = bool(is_maximized or native_maximized)

    base: dict[str, Any] = {
        "action": "noop",
        "hwnd": hwnd,
        "before_rect": before_rect,
        "after_rect": before_rect,
        "work_area": work_area,
        "dpi_scale": dpi_scale,
        "native_maximized": native_maximized,
        "native_reset": False,
        "effective_maximized": effective_maximized,
    }

    if work_area is None:
        base["action"] = "unavailable"
        return base

    work_w = int(work_area[2]) - int(work_area[0])
    work_h = int(work_area[3]) - int(work_area[1])
    if work_w <= 0 or work_h <= 0:
        base["action"] = "unavailable"
        return base

    target_max = (int(work_area[0]), int(work_area[1]), work_w, work_h)

    if effective_maximized:
        native_reset = False
        if native_maximized:
            native_reset = reset_native_window_state_normal(window)
            base["native_reset"] = native_reset
        if not native_maximized and before_rect == target_max:
            return base
        applied = apply_maximized_bounds(window)
        if applied is not None:
            base["action"] = "maximized"
            base["after_rect"] = applied
        return base

    if before_rect is not None and bounds_overflow_work_area(before_rect, work_area):
        clamped = clamp_bounds_to_work_area(before_rect, work_area)
        if clamped != before_rect and set_window_bounds(hwnd, *clamped):
            base["action"] = "clamped"
            base["after_rect"] = clamped
        return base

    if (
        before_rect is None
        and restore_bounds is not None
        and restore_bounds[2] > 0
        and restore_bounds[3] > 0
    ):
        clamped = clamp_bounds_to_work_area(restore_bounds, work_area)
        if set_window_bounds(hwnd, *clamped):
            base["action"] = "clamped"
            base["after_rect"] = clamped
        return base

    return base


class WindowSystemEventsWatcher:
    """Subscribes to Windows SystemEvents for wake, unlock, and display changes."""

    def __init__(self, on_change: Callable[[str], None]) -> None:
        self._on_change = on_change
        self._attached = False
        self._system_events: Any = None
        self._power_handler: Any = None
        self._display_handler: Any = None
        self._session_handler: Any = None
        self._lock = threading.Lock()

    @property
    def attached(self) -> bool:
        """Return True while handlers are actively subscribed."""
        return self._attached

    def _safe_notify(self, reason: str) -> None:
        with contextlib.suppress(Exception):
            self._on_change(reason)

    def attach(self) -> bool:
        """Attach SystemEvents handlers once; returns False on non-Windows or error."""
        if not is_windows():
            return False
        with self._lock:
            if self._attached:
                return True
            try:
                from Microsoft.Win32 import (  # type: ignore[import-not-found]
                    PowerModes,
                    SessionSwitchReason,
                    SystemEvents,
                )
            except Exception:
                return False

            def _on_power_mode_changed(_sender: Any, args: Any) -> None:
                with contextlib.suppress(Exception):
                    if getattr(args, "Mode", None) == PowerModes.Resume:
                        self._safe_notify("power_resume")

            def _on_display_settings_changed(_sender: Any, _args: Any) -> None:
                self._safe_notify("display_settings_changed")

            def _on_session_switch(_sender: Any, args: Any) -> None:
                with contextlib.suppress(Exception):
                    if getattr(args, "Reason", None) == SessionSwitchReason.SessionUnlock:
                        self._safe_notify("session_unlock")

            power_handler: Any = _on_power_mode_changed
            display_handler: Any = _on_display_settings_changed
            session_handler: Any = _on_session_switch

            with contextlib.suppress(Exception):
                from Microsoft.Win32 import (
                    PowerModeChangedEventHandler,
                    SessionSwitchEventHandler,
                )

                power_handler = PowerModeChangedEventHandler(_on_power_mode_changed)
                session_handler = SessionSwitchEventHandler(_on_session_switch)

            with contextlib.suppress(Exception):
                from System import EventHandler

                display_handler = EventHandler(_on_display_settings_changed)

            attached_power = False
            attached_display = False
            attached_session = False
            try:
                SystemEvents.PowerModeChanged += power_handler
                attached_power = True
                SystemEvents.DisplaySettingsChanged += display_handler
                attached_display = True
                SystemEvents.SessionSwitch += session_handler
                attached_session = True
            except Exception:
                if attached_session:
                    with contextlib.suppress(Exception):
                        SystemEvents.SessionSwitch -= session_handler
                if attached_display:
                    with contextlib.suppress(Exception):
                        SystemEvents.DisplaySettingsChanged -= display_handler
                if attached_power:
                    with contextlib.suppress(Exception):
                        SystemEvents.PowerModeChanged -= power_handler
                return False

            self._system_events = SystemEvents
            self._power_handler = power_handler
            self._display_handler = display_handler
            self._session_handler = session_handler
            self._attached = True
            return True

    def detach(self) -> None:
        """Idempotently unsubscribe all attached SystemEvents handlers."""
        with self._lock:
            system_events = self._system_events
            power_handler = self._power_handler
            display_handler = self._display_handler
            session_handler = self._session_handler

            self._system_events = None
            self._power_handler = None
            self._display_handler = None
            self._session_handler = None
            self._attached = False

            if system_events is None:
                return
            if power_handler is not None:
                with contextlib.suppress(Exception):
                    system_events.PowerModeChanged -= power_handler
            if display_handler is not None:
                with contextlib.suppress(Exception):
                    system_events.DisplaySettingsChanged -= display_handler
            if session_handler is not None:
                with contextlib.suppress(Exception):
                    system_events.SessionSwitch -= session_handler


def attach_windows_display_listeners(
    window: Any,
    on_change: Callable[[str], None],
) -> WindowSystemEventsWatcher:
    """Attach Windows SystemEvents listeners and return a watcher with detach()."""
    watcher = WindowSystemEventsWatcher(on_change)
    if window is not None:
        watcher.attach()
    return watcher


def apply_restored_bounds(
    window: Any,
    restore_bounds: tuple[int, int, int, int] | None,
    default_width_logical: int,
    default_height_logical: int,
) -> bool:
    """Restore saved bounds (clamped to rcWork if available) or center default logical size."""
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return False
    work_area = get_monitor_work_area(hwnd)
    if restore_bounds is not None and restore_bounds[2] > 0 and restore_bounds[3] > 0:
        target = (
            clamp_bounds_to_work_area(restore_bounds, work_area)
            if work_area is not None
            else restore_bounds
        )
        x, y, width, height = target
        return set_window_bounds(hwnd, x, y, width, height)

    if work_area is None:
        return False
    scale = get_window_dpi_scale(hwnd)
    target_w = max(1, round(int(default_width_logical) * scale))
    target_h = max(1, round(int(default_height_logical) * scale))
    x, y, width, height = compute_default_restored_bounds(*work_area, target_w, target_h)
    return set_window_bounds(hwnd, x, y, width, height)


def _post_nclbuttondown(window: Any, hit_test: int) -> bool:
    """Post WM_NCLBUTTONDOWN with the given Win32 hit-test code on the UI thread."""
    if not is_windows():
        return False
    hwnd = get_window_hwnd(window)
    if hwnd is None:
        return False

    def _begin_action() -> bool:
        from ctypes import wintypes

        user32, _, _, point_cls = _get_win32_api()
        if (user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) == 0:
            return False
        pt = point_cls()
        lparam = (
            ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)
            if user32.GetCursorPos(ctypes.byref(pt))
            else 0
        )
        user32.ReleaseCapture()
        return bool(user32.PostMessageW(wintypes.HWND(hwnd), WM_NCLBUTTONDOWN, hit_test, lparam))

    native = getattr(window, "native", None)
    if native is not None:
        ok, result = _invoke_on_ui_thread(native, _begin_action)
        return bool(result) if ok else False
    try:
        return _begin_action()
    except Exception:
        return False


def start_native_drag(window: Any) -> bool:
    """Initiate a native OS window drag via ReleaseCapture + WM_NCLBUTTONDOWN/HTCAPTION."""
    return _post_nclbuttondown(window, HTCAPTION)


def start_native_resize(window: Any, edge: str) -> bool:
    """Initiate a native OS window resize for the given edge or corner."""
    hit_test = RESIZE_EDGE_HITTEST.get(edge)
    if hit_test is None:
        return False
    return _post_nclbuttondown(window, hit_test)


def set_window_min_size(
    window: Any,
    min_width_logical: int,
    min_height_logical: int,
) -> bool:
    """Update the native WinForms MinimumSize using DPI scale clamped to rcWork."""
    if not is_windows():
        return False
    native = getattr(window, "native", None) if window is not None else None
    hwnd = get_window_hwnd(window)
    if native is None or hwnd is None:
        return False

    scale = get_window_dpi_scale(hwnd)
    target_w = max(1, round(int(min_width_logical) * scale))
    target_h = max(1, round(int(min_height_logical) * scale))

    work_area = get_monitor_work_area(hwnd)
    if work_area is not None:
        work_w = max(1, int(work_area[2]) - int(work_area[0]))
        work_h = max(1, int(work_area[3]) - int(work_area[1]))
        target_w = min(target_w, work_w)
        target_h = min(target_h, work_h)

    def _apply_min_size() -> bool:
        from System.Drawing import Size  # type: ignore[import-not-found]

        native.MinimumSize = Size(target_w, target_h)
        return True

    ok, result = _invoke_on_ui_thread(native, _apply_min_size)
    return bool(result) if ok else False


__all__ = [
    "DEFAULT_RESTORE_MAX_RATIO",
    "HTBOTTOM",
    "HTBOTTOMLEFT",
    "HTBOTTOMRIGHT",
    "HTCAPTION",
    "HTLEFT",
    "HTRIGHT",
    "HTTOP",
    "HTTOPLEFT",
    "HTTOPRIGHT",
    "MONITOR_DEFAULTTONEAREST",
    "RESIZE_EDGE_HITTEST",
    "SWP_FRAMECHANGED",
    "SWP_NOZORDER",
    "SWP_SHOWWINDOW",
    "VK_LBUTTON",
    "WM_NCLBUTTONDOWN",
    "ResizeEdge",
    "WindowSystemEventsWatcher",
    "apply_maximized_bounds",
    "apply_restored_bounds",
    "attach_windows_display_listeners",
    "bounds_overflow_work_area",
    "clamp_bounds_to_work_area",
    "compute_centered_bounds",
    "compute_default_restored_bounds",
    "get_monitor_work_area",
    "get_window_dpi_scale",
    "get_window_hwnd",
    "get_window_rect",
    "is_native_window_maximized",
    "is_windows",
    "reconcile_window_bounds",
    "reset_native_window_state_normal",
    "set_window_bounds",
    "set_window_min_size",
    "start_native_drag",
    "start_native_resize",
]
