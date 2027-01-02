"""Unit tests for native window geometry, bounds reconciliation, and system watchers."""

from __future__ import annotations

import ctypes
import sys
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from tests.unit.desktop.conftest import (
    build_fake_system_events_modules,
    make_fake_form_window_state_modules,
    make_fake_window,
)

from alchemix.desktop import window_bounds


@pytest.mark.unit
@pytest.mark.parametrize(
    ("work_area", "size", "expected"),
    [
        ((0, 0, 1920, 1040), (1280, 820), (320, 110, 1280, 820)),
        ((1920, 40, 3840, 1080), (1280, 820), (2240, 150, 1280, 820)),
        ((-1920, -1080, 0, 0), (1280, 820), (-1600, -950, 1280, 820)),
        ((100, 50, 1100, 650), (1280, 820), (100, 50, 1000, 600)),
    ],
    ids=["primary", "right-monitor", "negative-origin", "clamped"],
)
def test_compute_centered_bounds(
    work_area: tuple[int, int, int, int],
    size: tuple[int, int],
    expected: tuple[int, int, int, int],
) -> None:
    assert window_bounds.compute_centered_bounds(*work_area, *size) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("work_area", "size", "expected"),
    [
        ((0, 0, 3840, 2000), (1280 * 3, 820 * 3), (384, 200, 3072, 1600)),
        ((0, 0, 1920, 1040), (1280, 820), (320, 110, 1280, 820)),
        ((1920, 40, 5760, 2040), (1280 * 3, 820 * 3), (2304, 240, 3072, 1600)),
        ((-3840, -2000, 0, 0), (1280 * 3, 820 * 3), (-3456, -1800, 3072, 1600)),
    ],
    ids=["4k-300dpi-capped", "1080p-exact", "right-4k", "negative-4k"],
)
def test_compute_default_restored_bounds(
    work_area: tuple[int, int, int, int],
    size: tuple[int, int],
    expected: tuple[int, int, int, int],
) -> None:
    assert window_bounds.compute_default_restored_bounds(*work_area, *size) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("bounds", "work_area", "expected"),
    [
        ((100, -12, 1280, 800), (0, 0, 1920, 1040), (100, 0, 1280, 800)),
        ((-40, 20, 1280, 800), (0, 0, 1920, 1040), (0, 20, 1280, 800)),
        ((-8, -8, 1936, 1056), (0, 0, 1920, 1040), (0, 0, 1920, 1040)),
        ((900, 400, 1280, 800), (0, 0, 1920, 1040), (640, 240, 1280, 800)),
        ((-2000, -1100, 2100, 1200), (-1920, -1080, 0, 0), (-1920, -1080, 1920, 1080)),
        ((-500, -300, 1280, 800), (-1920, -1080, 0, 0), (-1280, -800, 1280, 800)),
        ((0, 0, 1920, 1040), (0, 0, 1920, 1040), (0, 0, 1920, 1040)),
        ((100, -5, 0, -20), (0, 0, 1920, 1040), (100, 0, 1, 1)),
    ],
)
def test_clamp_bounds_to_work_area(
    bounds: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
    expected: tuple[int, int, int, int],
) -> None:
    assert window_bounds.clamp_bounds_to_work_area(bounds, work_area) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("rect", "work_area", "expected"),
    [
        ((0, -8, 1920, 1040), (0, 0, 1920, 1040), True),
        ((-1, 0, 1280, 800), (0, 0, 1920, 1040), True),
        ((0, 0, 1921, 1040), (0, 0, 1920, 1040), True),
        ((0, 0, 1920, 1041), (0, 0, 1920, 1040), True),
        ((800, 0, 1200, 800), (0, 0, 1920, 1040), True),
        ((0, 400, 1200, 700), (0, 0, 1920, 1040), True),
        ((-1920, -1080, 1920, 1080), (-1920, -1080, 0, 0), False),
        ((-1920, -1088, 1920, 1088), (-1920, -1080, 0, 0), True),
        ((0, 0, 1920, 1040), (0, 0, 1920, 1040), False),
        ((100, 80, 1280, 800), (0, 0, 1920, 1040), False),
        ((10, 10, 0, 500), (0, 0, 1920, 1040), True),
        ((10, 10, 500, -1), (0, 0, 1920, 1040), True),
        ((10, 10, 500, 500), (100, 100, 100, 500), False),
    ],
)
def test_bounds_overflow_work_area(
    rect: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
    expected: bool,
) -> None:
    assert window_bounds.bounds_overflow_work_area(rect, work_area) is expected


@pytest.mark.unit
def test_get_window_hwnd_returns_positive_int_or_none() -> None:
    def _boom() -> int:
        raise RuntimeError("bad handle")

    assert window_bounds.get_window_hwnd(make_fake_window(67890)) == 67890
    assert window_bounds.get_window_hwnd(None) is None
    assert window_bounds.get_window_hwnd(SimpleNamespace()) is None
    assert window_bounds.get_window_hwnd(SimpleNamespace(native=None)) is None
    assert window_bounds.get_window_hwnd(SimpleNamespace(native=SimpleNamespace())) is None
    assert (
        window_bounds.get_window_hwnd(SimpleNamespace(native=SimpleNamespace(Handle=object())))
        is None
    )
    assert (
        window_bounds.get_window_hwnd(
            SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=_boom)))
        )
        is None
    )
    assert window_bounds.get_window_hwnd(make_fake_window(0)) is None
    assert window_bounds.get_window_hwnd(make_fake_window(-5)) is None


@pytest.mark.unit
def test_apply_restored_bounds_computes_dpi_scaled_default_when_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = make_fake_window(77777)
    mock_set = MagicMock(return_value=True)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 3840, 2000))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 3.0)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)

    assert window_bounds.apply_restored_bounds(window, None, 1280, 820) is True
    mock_set.assert_called_once_with(77777, 384, 200, 3072, 1600)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("explicit_bounds", "work_area", "expected_set"),
    [
        ((120, 90, 1400, 900), (0, 0, 1920, 1040), (77777, 120, 90, 1400, 900)),
        ((150, -30, 1280, 800), (0, 0, 1920, 1040), (77777, 150, 0, 1280, 800)),
        ((-10, -10, 2400, 1400), (0, 0, 1920, 1040), (77777, 0, 0, 1920, 1040)),
        ((120, -20, 1400, 900), None, (77777, 120, -20, 1400, 900)),
    ],
    ids=["inside", "clipped-top", "oversized", "no-work-area"],
)
def test_apply_restored_bounds_clamps_explicit_bounds(
    monkeypatch: pytest.MonkeyPatch,
    explicit_bounds: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int] | None,
    expected_set: tuple[int, int, int, int, int],
) -> None:
    window = make_fake_window(77777)
    mock_set = MagicMock(return_value=True)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: work_area)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)

    assert window_bounds.apply_restored_bounds(window, explicit_bounds, 1280, 820) is True
    mock_set.assert_called_once_with(*expected_set)


@pytest.mark.unit
def test_is_and_reset_native_window_maximized(monkeypatch: pytest.MonkeyPatch) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(window_state=form_state.Maximized)

    assert window_bounds.is_native_window_maximized(window) is True
    assert window_bounds.reset_native_window_state_normal(window) is True
    assert window.native.WindowState == form_state.Normal
    assert window_bounds.is_native_window_maximized(window) is False
    assert window_bounds.reset_native_window_state_normal(window) is False


@pytest.mark.unit
def test_native_window_state_short_circuits_when_disposed_or_invoke_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    disposed = make_fake_window(is_disposed=True, window_state=form_state.Maximized)
    disposing = make_fake_window(disposing=True, window_state=form_state.Maximized)

    class _ExplodingNative:
        IsDisposed = False
        Disposing = False

        @property
        def InvokeRequired(self) -> bool:  # noqa: N802
            raise RuntimeError("ObjectDisposedException")

    exploding = SimpleNamespace(native=_ExplodingNative())

    assert window_bounds.is_native_window_maximized(disposed) is False
    assert window_bounds.is_native_window_maximized(disposing) is False
    assert window_bounds.is_native_window_maximized(exploding) is False


@pytest.mark.unit
@pytest.mark.parametrize("before_rect", [(0, -8, 1920, 1048), (-8, -8, 1936, 1056)])
def test_reconcile_maximized_overflow_applies_maximized_bounds(
    monkeypatch: pytest.MonkeyPatch,
    before_rect: tuple[int, int, int, int],
) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1001, window_state=form_state.Normal)
    mock_max = MagicMock(return_value=(0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: before_rect)
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.25)
    monkeypatch.setattr(window_bounds, "apply_maximized_bounds", mock_max)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "maximized"
    assert result["before_rect"] == before_rect
    assert result["after_rect"] == (0, 0, 1920, 1040)
    assert result["dpi_scale"] == 1.25
    assert result["native_maximized"] is False
    assert result["native_reset"] is False
    assert result["effective_maximized"] is True
    mock_max.assert_called_once_with(window)


@pytest.mark.unit
def test_reconcile_maximized_exact_match_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1002, window_state=form_state.Normal)
    mock_max = MagicMock()
    mock_set = MagicMock()
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(window_bounds, "apply_maximized_bounds", mock_max)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "noop"
    assert result["effective_maximized"] is True
    mock_max.assert_not_called()
    mock_set.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize("state_is_maximized", [True, False])
def test_reconcile_native_maximized_resets_normal_before_apply(
    monkeypatch: pytest.MonkeyPatch,
    state_is_maximized: bool,
) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1003, window_state=form_state.Maximized)
    call_order: list[str] = []

    def _apply(win: Any) -> tuple[int, int, int, int]:
        assert win is window
        assert win.native.WindowState == form_state.Normal
        call_order.append("apply")
        return (0, 0, 1920, 1040)

    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: (-8, -8, 1936, 1056))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.5)
    monkeypatch.setattr(window_bounds, "apply_maximized_bounds", _apply)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=state_is_maximized)

    assert call_order == ["apply"]
    assert result["action"] == "maximized"
    assert result["native_maximized"] is True
    assert result["native_reset"] is True
    assert result["effective_maximized"] is True
    assert result["after_rect"] == (0, 0, 1920, 1040)


@pytest.mark.unit
def test_reconcile_restored_overflow_clamps_to_work_area(monkeypatch: pytest.MonkeyPatch) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1004, window_state=form_state.Normal)
    mock_set = MagicMock(return_value=True)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: (120, -25, 1280, 800))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert result["action"] == "clamped"
    assert result["after_rect"] == (120, 0, 1280, 800)
    mock_set.assert_called_once_with(1004, 120, 0, 1280, 800)


@pytest.mark.unit
def test_reconcile_restored_inside_work_area_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1005, window_state=form_state.Normal)
    mock_set = MagicMock()
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: (100, 60, 1280, 800))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert result["action"] == "noop"
    mock_set.assert_not_called()


@pytest.mark.unit
def test_reconcile_minimized_window_is_skipped(monkeypatch: pytest.MonkeyPatch) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    window = make_fake_window(1006, window_state=form_state.Minimized)
    mock_set = MagicMock()
    mock_max = MagicMock()
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.25)
    monkeypatch.setattr(window_bounds, "set_window_bounds", mock_set)
    monkeypatch.setattr(window_bounds, "apply_maximized_bounds", mock_max)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "skipped_minimized"
    assert result["hwnd"] == 1006
    assert result["effective_maximized"] is True
    mock_set.assert_not_called()
    mock_max.assert_not_called()


@pytest.mark.unit
def test_reconcile_unavailable_when_hwnd_or_work_area_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modules, form_state = make_fake_form_window_state_modules()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    assert window_bounds.reconcile_window_bounds(None, is_maximized=True)["action"] == "unavailable"

    window = make_fake_window(1007, window_state=form_state.Normal)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: None)
    monkeypatch.setattr(window_bounds, "get_window_rect", lambda _h: (0, 0, 1280, 800))
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.0)

    result = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert result["action"] == "unavailable"
    assert result["hwnd"] == 1007


@pytest.mark.unit
def test_watcher_attach_filters_events_and_detaches_idempotently(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modules, system_events, power_modes, session_reasons = build_fake_system_events_modules()
    reasons: list[str] = []
    watcher = window_bounds.WindowSystemEventsWatcher(reasons.append)

    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    assert watcher.attach() is True
    assert watcher.attached is True

    system_events.PowerModeChanged.fire(None, SimpleNamespace(Mode=power_modes.Resume))
    system_events.DisplaySettingsChanged.fire(None, SimpleNamespace())
    system_events.SessionSwitch.fire(None, SimpleNamespace(Reason=session_reasons.SessionUnlock))
    system_events.PowerModeChanged.fire(None, SimpleNamespace(Mode=power_modes.Suspend))
    system_events.SessionSwitch.fire(None, SimpleNamespace(Reason=session_reasons.SessionLock))

    assert reasons == ["power_resume", "display_settings_changed", "session_unlock"]
    assert watcher.attach() is True
    assert len(system_events.PowerModeChanged.handlers) == 1

    watcher.detach()
    assert watcher.attached is False
    assert system_events.PowerModeChanged.handlers == []
    assert system_events.DisplaySettingsChanged.handlers == []
    assert system_events.SessionSwitch.handlers == []

    watcher.detach()
    assert watcher.attached is False


@pytest.mark.unit
def test_watcher_rolls_back_handlers_on_partial_attach_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    modules, system_events, _power_modes, _session_reasons = build_fake_system_events_modules(
        fail_on_session_add=True
    )
    watcher = window_bounds.WindowSystemEventsWatcher(lambda _reason: None)

    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    for name, mod in modules.items():
        monkeypatch.setitem(sys.modules, name, mod)

    assert watcher.attach() is False
    assert watcher.attached is False
    assert system_events.PowerModeChanged.handlers == []
    assert system_events.DisplaySettingsChanged.handlers == []
    assert system_events.SessionSwitch.handlers == []


@pytest.mark.unit
def test_start_native_drag_and_resize_return_false_off_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = make_fake_window(12345)
    monkeypatch.setattr(window_bounds, "is_windows", lambda: False)

    assert window_bounds.start_native_drag(window) is False
    assert window_bounds.start_native_resize(window, "right") is False


@pytest.mark.unit
@pytest.mark.parametrize("bad_edge", ["center", "", "diagonal"])
def test_start_native_resize_rejects_invalid_edge(bad_edge: str) -> None:
    assert window_bounds.start_native_resize(make_fake_window(), bad_edge) is False


@pytest.mark.unit
def test_start_native_drag_and_resize_return_false_when_hwnd_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)

    assert window_bounds.start_native_drag(None) is False
    assert window_bounds.start_native_drag(SimpleNamespace(native=None)) is False
    assert window_bounds.start_native_resize(None, "bottom") is False
    assert window_bounds.start_native_resize(make_fake_window(0), "bottom") is False


@pytest.mark.unit
def test_start_native_drag_and_resize_fail_strictly_when_invoke_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _invoke_raises(_action: Any) -> None:
        raise RuntimeError("WinForms Invoke failed")

    fake_user32 = MagicMock()
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    monkeypatch.setattr(
        window_bounds,
        "_get_win32_api",
        lambda: (fake_user32, MagicMock(), MagicMock(), MagicMock()),
    )
    monkeypatch.setitem(sys.modules, "System", SimpleNamespace(Action=lambda fn: fn))

    failing = make_fake_window(12345, invoke_required=True, invoke=_invoke_raises)
    missing_invoke = make_fake_window(12345, invoke_required=True, invoke=None)

    assert window_bounds.start_native_drag(failing) is False
    assert window_bounds.start_native_drag(missing_invoke) is False
    assert window_bounds.start_native_resize(failing, "bottom-right") is False
    assert window_bounds.start_native_resize(missing_invoke, "top-left") is False
    fake_user32.ReleaseCapture.assert_not_called()
    fake_user32.PostMessageW.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("edge", "expected_hit"),
    [
        ("left", window_bounds.HTLEFT),
        ("right", window_bounds.HTRIGHT),
        ("top", window_bounds.HTTOP),
        ("top-left", window_bounds.HTTOPLEFT),
        ("top-right", window_bounds.HTTOPRIGHT),
        ("bottom", window_bounds.HTBOTTOM),
        ("bottom-left", window_bounds.HTBOTTOMLEFT),
        ("bottom-right", window_bounds.HTBOTTOMRIGHT),
    ],
)
def test_start_native_resize_posts_expected_hittest_message(
    monkeypatch: pytest.MonkeyPatch,
    edge: str,
    expected_hit: int,
) -> None:
    class _FakePoint(ctypes.Structure):
        _fields_ = (("x", ctypes.c_long), ("y", ctypes.c_long))

        def __init__(self) -> None:
            super().__init__(10, 20)

    fake_user32 = MagicMock()
    fake_user32.GetAsyncKeyState.return_value = -0x8000
    fake_user32.GetCursorPos.return_value = True
    fake_user32.PostMessageW.return_value = True
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    monkeypatch.setattr(
        window_bounds,
        "_get_win32_api",
        lambda: (fake_user32, MagicMock(), MagicMock(), _FakePoint),
    )

    assert window_bounds.start_native_resize(make_fake_window(999), edge) is True
    fake_user32.ReleaseCapture.assert_called_once()
    args = fake_user32.PostMessageW.call_args.args
    assert args[1] == window_bounds.WM_NCLBUTTONDOWN
    assert args[2] == expected_hit
    assert args[3] == ((20 << 16) | 10)


@pytest.mark.unit
def test_start_native_drag_posts_htcaption_and_skips_when_button_released(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FakePoint(ctypes.Structure):
        _fields_ = (("x", ctypes.c_long), ("y", ctypes.c_long))

        def __init__(self) -> None:
            super().__init__(5, 7)

    fake_user32 = MagicMock()
    fake_user32.GetCursorPos.return_value = True
    fake_user32.PostMessageW.return_value = True
    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    monkeypatch.setattr(
        window_bounds,
        "_get_win32_api",
        lambda: (fake_user32, MagicMock(), MagicMock(), _FakePoint),
    )

    fake_user32.GetAsyncKeyState.return_value = 0
    assert window_bounds.start_native_drag(make_fake_window(999)) is False
    fake_user32.PostMessageW.assert_not_called()

    fake_user32.GetAsyncKeyState.return_value = -0x8000
    assert window_bounds.start_native_drag(make_fake_window(999)) is True
    args = fake_user32.PostMessageW.call_args.args
    assert args[1] == window_bounds.WM_NCLBUTTONDOWN
    assert args[2] == window_bounds.HTCAPTION


@pytest.mark.unit
def test_set_window_min_size_guards_non_windows_and_missing_hwnd(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(window_bounds, "is_windows", lambda: False)
    assert window_bounds.set_window_min_size(make_fake_window(), 1120, 560) is False

    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    assert window_bounds.set_window_min_size(None, 1120, 560) is False
    assert window_bounds.set_window_min_size(SimpleNamespace(native=None), 1120, 560) is False
    assert window_bounds.set_window_min_size(make_fake_window(0), 1120, 560) is False


@pytest.mark.unit
def test_set_window_min_size_fails_strictly_when_invoke_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_size = MagicMock(side_effect=lambda w, h: ("Size", w, h))
    fake_drawing = SimpleNamespace(Size=fake_size)
    fake_system = SimpleNamespace(Action=lambda fn: fn, Drawing=fake_drawing)

    def _failing_invoke(_action: Any) -> None:
        raise RuntimeError("cross-thread invoke failed")

    w_no_invoke = make_fake_window(invoke_required=True, invoke=None)
    w_failing_invoke = make_fake_window(invoke_required=True, invoke=_failing_invoke)

    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1080))
    monkeypatch.setitem(sys.modules, "System", fake_system)
    monkeypatch.setitem(sys.modules, "System.Drawing", fake_drawing)

    assert window_bounds.set_window_min_size(w_no_invoke, 1120, 560) is False
    assert window_bounds.set_window_min_size(w_failing_invoke, 1120, 560) is False
    assert w_no_invoke.native.MinimumSize is None
    assert w_failing_invoke.native.MinimumSize is None
    fake_size.assert_not_called()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("dpi_scale", "work_area", "expected_size"),
    [
        (1.25, (0, 0, 1920, 1080), ("Size", 1400, 700)),
        (1.5, (100, 50, 1466, 778), ("Size", 1366, 728)),
    ],
    ids=["scaled-fits", "scaled-clamped-to-rcwork"],
)
def test_set_window_min_size_scales_by_dpi_and_clamps_to_work_area(
    monkeypatch: pytest.MonkeyPatch,
    dpi_scale: float,
    work_area: tuple[int, int, int, int],
    expected_size: tuple[str, int, int],
) -> None:
    fake_drawing = SimpleNamespace(Size=lambda w, h: ("Size", w, h))
    fake_system = SimpleNamespace(Action=lambda fn: fn, Drawing=fake_drawing)
    window = make_fake_window(hwnd=111)

    monkeypatch.setattr(window_bounds, "is_windows", lambda: True)
    monkeypatch.setattr(window_bounds, "get_window_dpi_scale", lambda _h: dpi_scale)
    monkeypatch.setattr(window_bounds, "get_monitor_work_area", lambda _h: work_area)
    monkeypatch.setitem(sys.modules, "System", fake_system)
    monkeypatch.setitem(sys.modules, "System.Drawing", fake_drawing)

    assert window_bounds.set_window_min_size(window, 1120, 560) is True
    assert window.native.MinimumSize == expected_size
