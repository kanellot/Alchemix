"""Native Win32 bootstrap status window using stdlib ctypes only."""

from __future__ import annotations

import contextlib
import ctypes
import itertools
import sys
import threading
from types import TracebackType
from typing import Any, Self

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_SETFONT = 0x0030
WM_CTLCOLORSTATIC = 0x0138
WM_APP_UPDATE_TEXT = 0x8001

WS_OVERLAPPED = 0x00000000
WS_CAPTION = 0x00C00000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000

SS_LEFT = 0x00000000
SS_NOPREFIX = 0x00000080

SW_SHOWNORMAL = 1
SM_CXSCREEN = 0
SM_CYSCREEN = 1

COLOR_WINDOW = 5
COLOR_WINDOWTEXT = 8
DEFAULT_GUI_FONT = 17
OPAQUE = 2
IDC_ARROW = 32512

_WINDOW_WIDTH = 460
_WINDOW_HEIGHT = 140
_CLASS_COUNTER = itertools.count(1)
_CLASS_COUNTER_LOCK = threading.Lock()

if sys.platform == "win32":
    from ctypes import wintypes

    _LRESULT = ctypes.c_ssize_t
    _WPARAM = ctypes.c_size_t
    _LPARAM = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM)

    class _WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    class _Win32Api:
        """Dedicated Win32 DLL bindings with explicit 64-bit-safe signatures."""

        def __init__(self) -> None:
            user32 = ctypes.WinDLL("user32")
            kernel32 = ctypes.WinDLL("kernel32")
            gdi32 = ctypes.WinDLL("gdi32")

            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE

            user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
            user32.LoadCursorW.restype = wintypes.HANDLE

            user32.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
            user32.RegisterClassW.restype = wintypes.ATOM

            user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
            user32.UnregisterClassW.restype = wintypes.BOOL

            user32.GetSystemMetrics.argtypes = [ctypes.c_int]
            user32.GetSystemMetrics.restype = ctypes.c_int

            user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            user32.GetClientRect.restype = wintypes.BOOL

            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD,
                wintypes.LPCWSTR,
                wintypes.LPCWSTR,
                wintypes.DWORD,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                wintypes.HWND,
                wintypes.HMENU,
                wintypes.HINSTANCE,
                ctypes.c_void_p,
            ]
            user32.CreateWindowExW.restype = wintypes.HWND

            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.ShowWindow.restype = wintypes.BOOL

            user32.UpdateWindow.argtypes = [wintypes.HWND]
            user32.UpdateWindow.restype = wintypes.BOOL

            user32.GetMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user32.GetMessageW.restype = ctypes.c_int

            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.TranslateMessage.restype = wintypes.BOOL

            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.restype = _LRESULT

            user32.DestroyWindow.argtypes = [wintypes.HWND]
            user32.DestroyWindow.restype = wintypes.BOOL

            user32.PostQuitMessage.argtypes = [ctypes.c_int]
            user32.PostQuitMessage.restype = None

            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM]
            user32.PostMessageW.restype = wintypes.BOOL

            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM]
            user32.SendMessageW.restype = _LRESULT

            user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
            user32.SetWindowTextW.restype = wintypes.BOOL

            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM]
            user32.DefWindowProcW.restype = _LRESULT

            user32.GetSysColor.argtypes = [ctypes.c_int]
            user32.GetSysColor.restype = wintypes.DWORD

            user32.GetSysColorBrush.argtypes = [ctypes.c_int]
            user32.GetSysColorBrush.restype = wintypes.HBRUSH

            gdi32.GetStockObject.argtypes = [ctypes.c_int]
            gdi32.GetStockObject.restype = wintypes.HGDIOBJ

            gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
            gdi32.SetBkMode.restype = ctypes.c_int

            gdi32.SetBkColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
            gdi32.SetBkColor.restype = wintypes.COLORREF

            gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
            gdi32.SetTextColor.restype = wintypes.COLORREF

            self.user32 = user32
            self.kernel32 = kernel32
            self.gdi32 = gdi32


class BootstrapStatusWindow:
    """Delayed compact native status window shown while bootstrapping the runtime."""

    def __init__(
        self,
        title: str = "Alchemix",
        initial_message: str = "Preparing environment...",
        delay_seconds: float = 0.35,
    ) -> None:
        self._title = title
        self._status_text = initial_message
        self._delay_seconds = max(0.0, float(delay_seconds))
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._hwnd: int | None = None
        self._wnd_proc_ref: Any = None
        self._win32: Any = None

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        del exc_type, exc, tb
        self.close()

    def start(self) -> None:
        """Start the delayed UI thread on Windows; no-op on other platforms."""
        if sys.platform != "win32":
            return
        with self._lock:
            if self._stop_event.is_set():
                return
            if self._thread is not None and self._thread.is_alive():
                return
            thread = threading.Thread(
                target=self._run_window,
                name="alchemix-bootstrap-status",
                daemon=True,
            )
            self._thread = thread
        thread.start()

    def update(self, message: str) -> None:
        """Update the displayed status message safely from any thread."""
        with self._lock:
            self._status_text = message
            hwnd = None if self._stop_event.is_set() else self._hwnd
            api = self._win32
        if hwnd is not None and api is not None and sys.platform == "win32":
            with contextlib.suppress(Exception):
                api.user32.PostMessageW(wintypes.HWND(hwnd), WM_APP_UPDATE_TEXT, 0, 0)

    def close(self) -> None:
        """Close the status window and join its UI thread idempotently."""
        with self._lock:
            self._stop_event.set()
            hwnd = self._hwnd
            thread = self._thread
            api = self._win32

        if hwnd is not None and api is not None and sys.platform == "win32":
            with contextlib.suppress(Exception):
                api.user32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

        with self._lock:
            self._hwnd = None
            if thread is None or not thread.is_alive():
                self._thread = None
                self._wnd_proc_ref = None
                self._win32 = None

    def _run_window(self) -> None:
        """Run the Win32 window message loop; never raises into the bootstrapper."""
        if sys.platform == "win32":
            if self._stop_event.wait(self._delay_seconds):
                return

            api: _Win32Api | None = None
            hinstance: Any = None
            class_name: str | None = None
            class_registered = False
            hwnd: Any = None

            try:
                api = _Win32Api()
                user32 = api.user32
                gdi32 = api.gdi32
                hinstance = api.kernel32.GetModuleHandleW(None)
                bg_brush = user32.GetSysColorBrush(COLOR_WINDOW)
                bg_color = user32.GetSysColor(COLOR_WINDOW)
                fg_color = user32.GetSysColor(COLOR_WINDOWTEXT)
                gui_font = gdi32.GetStockObject(DEFAULT_GUI_FONT)
                status_hwnd_box: list[Any] = [None]

                def wnd_proc(cb_hwnd: Any, msg: int, wparam: int, lparam: int) -> int:
                    if msg == WM_APP_UPDATE_TEXT:
                        target = status_hwnd_box[0]
                        if target is not None:
                            with self._lock:
                                text = self._status_text
                            user32.SetWindowTextW(target, text)
                        return 0
                    if msg == WM_CTLCOLORSTATIC:
                        hdc = wintypes.HDC(wparam)
                        gdi32.SetBkMode(hdc, OPAQUE)
                        gdi32.SetBkColor(hdc, bg_color)
                        gdi32.SetTextColor(hdc, fg_color)
                        if bg_brush:
                            return int(ctypes.c_ssize_t(int(bg_brush)).value)
                    if msg == WM_CLOSE:
                        user32.DestroyWindow(cb_hwnd)
                        return 0
                    if msg == WM_DESTROY:
                        with self._lock:
                            self._hwnd = None
                        user32.PostQuitMessage(0)
                        return 0
                    return int(user32.DefWindowProcW(cb_hwnd, msg, wparam, lparam))

                wnd_proc_cb = _WNDPROC(wnd_proc)
                with self._lock:
                    if self._stop_event.is_set():
                        return
                    self._win32 = api
                    self._wnd_proc_ref = wnd_proc_cb

                with _CLASS_COUNTER_LOCK:
                    class_seq = next(_CLASS_COUNTER)
                class_name = f"AlchemixBootstrapStatus_{id(self)}_{class_seq}"

                wnd_class = _WNDCLASSW()
                wnd_class.lpfnWndProc = wnd_proc_cb
                wnd_class.hInstance = hinstance
                wnd_class.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(IDC_ARROW))
                wnd_class.hbrBackground = ctypes.c_void_p(COLOR_WINDOW + 1)
                wnd_class.lpszClassName = class_name

                atom = user32.RegisterClassW(ctypes.byref(wnd_class))
                if not atom:
                    return
                class_registered = True

                screen_w = int(user32.GetSystemMetrics(SM_CXSCREEN))
                screen_h = int(user32.GetSystemMetrics(SM_CYSCREEN))
                pos_x = max(0, (screen_w - _WINDOW_WIDTH) // 2)
                pos_y = max(0, (screen_h - _WINDOW_HEIGHT) // 2)

                window_style = WS_OVERLAPPED | WS_CAPTION
                hwnd = user32.CreateWindowExW(
                    0,
                    class_name,
                    self._title,
                    window_style,
                    pos_x,
                    pos_y,
                    _WINDOW_WIDTH,
                    _WINDOW_HEIGHT,
                    None,
                    None,
                    hinstance,
                    None,
                )
                if not hwnd:
                    return

                client_rect = wintypes.RECT()
                if user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
                    client_w = int(client_rect.right - client_rect.left)
                    client_h = int(client_rect.bottom - client_rect.top)
                else:
                    client_w = _WINDOW_WIDTH - 16
                    client_h = _WINDOW_HEIGHT - 39

                margin_x = 24
                content_w = max(100, client_w - (margin_x * 2))
                static_style = WS_CHILD | WS_VISIBLE | SS_LEFT | SS_NOPREFIX

                heading_hwnd = user32.CreateWindowExW(
                    0,
                    "STATIC",
                    self._title,
                    static_style,
                    margin_x,
                    18,
                    content_w,
                    22,
                    hwnd,
                    None,
                    hinstance,
                    None,
                )
                with self._lock:
                    initial_text = self._status_text
                status_hwnd = user32.CreateWindowExW(
                    0,
                    "STATIC",
                    initial_text,
                    static_style,
                    margin_x,
                    48,
                    content_w,
                    max(36, client_h - 62),
                    hwnd,
                    None,
                    hinstance,
                    None,
                )
                status_hwnd_box[0] = status_hwnd

                if gui_font:
                    font_param = int(gui_font)
                    if heading_hwnd:
                        user32.SendMessageW(heading_hwnd, WM_SETFONT, font_param, 1)
                    if status_hwnd:
                        user32.SendMessageW(status_hwnd, WM_SETFONT, font_param, 1)

                hwnd_val = int(hwnd)
                with self._lock:
                    if self._stop_event.is_set():
                        aborted = True
                    else:
                        self._hwnd = hwnd_val
                        latest_text = self._status_text
                        aborted = False
                if aborted:
                    return

                if status_hwnd:
                    user32.SetWindowTextW(status_hwnd, latest_text)
                user32.ShowWindow(hwnd, SW_SHOWNORMAL)
                user32.UpdateWindow(hwnd)

                msg = wintypes.MSG()
                while True:
                    ret = int(user32.GetMessageW(ctypes.byref(msg), None, 0, 0))
                    if ret <= 0:
                        if ret == 0:
                            hwnd = None
                        break
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
            except Exception:
                return
            finally:
                with self._lock:
                    self._hwnd = None
                if api is not None:
                    if hwnd is not None:
                        with contextlib.suppress(Exception):
                            api.user32.DestroyWindow(hwnd)
                    if class_registered and class_name is not None:
                        with contextlib.suppress(Exception):
                            api.user32.UnregisterClassW(class_name, hinstance)


__all__ = ["WM_APP_UPDATE_TEXT", "BootstrapStatusWindow"]
