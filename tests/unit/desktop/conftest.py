"""Shared fixtures and lightweight fakes for desktop window unit tests."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest


class FakeDotNetEvent:
    """Minimal C#-style multicast event supporting +=, -=, and fire()."""

    def __init__(self, *, fail_on_add: bool = False) -> None:
        self.handlers: list[Any] = []
        self.fail_on_add = fail_on_add

    def __iadd__(self, handler: Any) -> FakeDotNetEvent:
        if self.fail_on_add:
            raise RuntimeError("subscription failed")
        self.handlers.append(handler)
        return self

    def __isub__(self, handler: Any) -> FakeDotNetEvent:
        if handler in self.handlers:
            self.handlers.remove(handler)
        return self

    def fire(self, *args: Any) -> None:
        for handler in list(self.handlers):
            handler(*args)


class FakeTimer:
    """Deterministic threading.Timer stand-in for lifecycle tests."""

    def __init__(
        self,
        interval: float,
        function: Callable[..., Any],
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.interval = interval
        self.function = function
        self.args = args
        self.kwargs = kwargs or {}
        self.daemon = False
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True

    def fire(self) -> None:
        if not self.cancelled:
            self.function(*self.args, **self.kwargs)


def make_fake_window(
    hwnd: int = 12345,
    *,
    invoke_required: bool = False,
    invoke: Callable[[Any], Any] | None = None,
    is_disposed: bool = False,
    disposing: bool = False,
    window_state: Any = None,
    with_events: bool = False,
) -> Any:
    """Build a minimal pywebview-like window stub for desktop tests."""
    handle = SimpleNamespace(ToInt64=lambda: hwnd)
    native_attrs: dict[str, Any] = {
        "Handle": handle,
        "InvokeRequired": invoke_required,
        "Invoke": invoke,
        "IsDisposed": is_disposed,
        "Disposing": disposing,
        "WindowState": window_state,
        "MinimumSize": None,
    }
    attrs: dict[str, Any] = {"native": SimpleNamespace(**native_attrs)}
    if with_events:
        attrs["events"] = SimpleNamespace(
            shown=FakeDotNetEvent(),
            activated=FakeDotNetEvent(),
            minimized=FakeDotNetEvent(),
            maximized=FakeDotNetEvent(),
            restored=FakeDotNetEvent(),
            closed=FakeDotNetEvent(),
        )
    return SimpleNamespace(**attrs)


def make_fake_form_window_state_modules() -> tuple[dict[str, Any], SimpleNamespace]:
    """Build minimal sys.modules stubs for System.Windows.Forms.FormWindowState."""
    window_state_enum = SimpleNamespace(
        Normal="Normal",
        Minimized="Minimized",
        Maximized="Maximized",
    )
    forms_mod = SimpleNamespace(FormWindowState=window_state_enum)
    windows_mod = SimpleNamespace(Forms=forms_mod)
    system_mod = SimpleNamespace(Action=lambda fn: fn, Windows=windows_mod)
    modules = {
        "System": system_mod,
        "System.Windows": windows_mod,
        "System.Windows.Forms": forms_mod,
    }
    return modules, window_state_enum


def build_fake_system_events_modules(
    *,
    fail_on_display_add: bool = False,
    fail_on_session_add: bool = False,
) -> tuple[dict[str, Any], SimpleNamespace, SimpleNamespace, SimpleNamespace]:
    """Build minimal sys.modules stubs for Microsoft.Win32.SystemEvents."""
    power_modes = SimpleNamespace(
        Resume="Resume",
        Suspend="Suspend",
        StatusChange="StatusChange",
    )
    session_reasons = SimpleNamespace(
        SessionUnlock="SessionUnlock",
        SessionLock="SessionLock",
    )
    system_events = SimpleNamespace(
        PowerModeChanged=FakeDotNetEvent(),
        DisplaySettingsChanged=FakeDotNetEvent(fail_on_add=fail_on_display_add),
        SessionSwitch=FakeDotNetEvent(fail_on_add=fail_on_session_add),
    )
    win32_mod = SimpleNamespace(
        PowerModes=power_modes,
        SessionSwitchReason=session_reasons,
        SystemEvents=system_events,
        PowerModeChangedEventHandler=lambda fn: fn,
        SessionSwitchEventHandler=lambda fn: fn,
    )
    system_mod = SimpleNamespace(EventHandler=lambda fn: fn)
    modules = {
        "Microsoft": SimpleNamespace(Win32=win32_mod),
        "Microsoft.Win32": win32_mod,
        "System": system_mod,
    }
    return modules, system_events, power_modes, session_reasons


@pytest.fixture
def window_factory() -> Callable[..., Any]:
    """Return the shared fake pywebview window factory."""
    return make_fake_window


@pytest.fixture
def timer_recorder() -> tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]]:
    """Return a list collecting created FakeTimer instances and its factory."""
    created: list[FakeTimer] = []

    def _factory(interval: float, fn: Callable[[], None]) -> FakeTimer:
        timer = FakeTimer(interval, fn)
        created.append(timer)
        return timer

    return created, _factory
