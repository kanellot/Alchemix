"""Unit tests for WindowLifecycleController event handling and debounced reconciliation."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest
from tests.unit.desktop.conftest import FakeTimer, make_fake_window

from alchemix.desktop import window_lifecycle
from alchemix.desktop.window_lifecycle import (
    BOUNDS_RECONCILE_DEBOUNCE_SEC,
    BOUNDS_RECONCILE_SETTLE_SEC,
    WindowLifecycleController,
)


def _make_state() -> SimpleNamespace:
    return SimpleNamespace(
        is_maximized=False,
        restore_bounds=None,
        restore_width=1280,
        restore_height=800,
    )


def _patch_shown_boundary(
    monkeypatch: pytest.MonkeyPatch,
    *,
    watcher: Any = None,
) -> dict[str, MagicMock]:
    mock_icon = MagicMock()
    mock_max = MagicMock(return_value=(0, 0, 1920, 1040))
    mock_watcher = watcher if watcher is not None else MagicMock()
    mock_attach_listeners = MagicMock(return_value=mock_watcher)
    monkeypatch.setattr(window_lifecycle, "get_window_hwnd", lambda _w: 9001)
    monkeypatch.setattr(window_lifecycle, "apply_windows_window_icon", mock_icon)
    monkeypatch.setattr(window_lifecycle, "get_monitor_work_area", lambda _h: (0, 0, 1920, 1040))
    monkeypatch.setattr(window_lifecycle, "get_window_dpi_scale", lambda _h: 1.0)
    monkeypatch.setattr(window_lifecycle, "apply_maximized_bounds", mock_max)
    monkeypatch.setattr(
        window_lifecycle,
        "attach_windows_display_listeners",
        mock_attach_listeners,
    )
    return {
        "apply_icon": mock_icon,
        "apply_max": mock_max,
        "attach_listeners": mock_attach_listeners,
        "watcher": mock_watcher,
    }


@pytest.mark.unit
def test_on_shown_applies_icon_computes_restore_bounds_and_attaches_watcher(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    _timers, timer_factory = timer_recorder
    icon_path = tmp_path / "alchemix.ico"
    window = make_fake_window(9001, with_events=True)
    state = _make_state()
    diag = MagicMock()
    mocks = _patch_shown_boundary(monkeypatch)
    controller = WindowLifecycleController(
        window,
        state,
        diag,
        native_drag=True,
        icon_path=icon_path,
        timer_factory=timer_factory,
    )

    controller.on_shown()

    mocks["apply_icon"].assert_called_once_with(9001, icon_path)
    mocks["apply_max"].assert_called_once_with(window)
    mocks["attach_listeners"].assert_called_once()
    assert state.restore_bounds == (320, 120, 1280, 800)
    assert state.is_maximized is True


@pytest.mark.unit
def test_minimized_then_restored_preserves_maximized_and_schedules_unminimized(
    monkeypatch: pytest.MonkeyPatch,
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    window = make_fake_window(9001, with_events=True)
    state = _make_state()
    diag = MagicMock()
    _patch_shown_boundary(monkeypatch)
    mock_reconcile = MagicMock(
        return_value={
            "action": "maximized",
            "hwnd": 9001,
            "before_rect": (0, -8, 1920, 1048),
            "after_rect": (0, 0, 1920, 1040),
            "work_area": (0, 0, 1920, 1040),
            "dpi_scale": 1.0,
            "native_maximized": True,
            "native_reset": True,
            "effective_maximized": True,
        }
    )
    monkeypatch.setattr(window_lifecycle, "reconcile_window_bounds", mock_reconcile)

    controller = WindowLifecycleController(
        window,
        state,
        diag,
        native_drag=True,
        timer_factory=timer_factory,
    )
    controller.attach()
    window.events.shown.fire()
    window.events.minimized.fire()
    window.events.restored.fire()

    assert state.is_maximized is True
    assert len(timers) == 1
    assert timers[0].interval == BOUNDS_RECONCILE_DEBOUNCE_SEC
    assert timers[0].started is True
    assert timers[0].daemon is True

    timers[0].fire()

    mock_reconcile.assert_called_once()
    assert mock_reconcile.call_args.kwargs["is_maximized"] is True
    diag.log_event.assert_called_once()
    assert diag.log_event.call_args.args[0] == "window"
    assert diag.log_event.call_args.kwargs["trigger"] == "unminimized"
    assert diag.log_event.call_args.kwargs["native_reset"] is True


@pytest.mark.unit
def test_non_minimized_restored_clears_maximized_and_schedules_reconcile(
    monkeypatch: pytest.MonkeyPatch,
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    window = make_fake_window(9001, with_events=True)
    state = _make_state()
    _patch_shown_boundary(monkeypatch)
    controller = WindowLifecycleController(
        window,
        state,
        MagicMock(),
        native_drag=True,
        timer_factory=timer_factory,
    )
    controller.attach()
    window.events.shown.fire()

    window.events.restored.fire()

    assert state.is_maximized is False
    assert len(timers) == 1


@pytest.mark.unit
def test_schedule_reconcile_with_settle_replaces_previous_pending_timers(
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    controller = WindowLifecycleController(
        make_fake_window(9001, with_events=True),
        _make_state(),
        MagicMock(),
        native_drag=True,
        timer_factory=timer_factory,
    )

    controller.schedule_reconcile("first")
    controller.schedule_reconcile("display_settings_changed", include_settle=True)

    assert len(timers) == 3
    assert timers[0].cancelled is True
    assert [t.interval for t in timers[1:]] == [
        BOUNDS_RECONCILE_DEBOUNCE_SEC,
        BOUNDS_RECONCILE_SETTLE_SEC,
    ]
    assert all(t.started and not t.cancelled for t in timers[1:])


@pytest.mark.unit
def test_on_closed_cancels_timers_detaches_watcher_and_calls_callback_once(
    monkeypatch: pytest.MonkeyPatch,
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    window = make_fake_window(9001, with_events=True)
    mocks = _patch_shown_boundary(monkeypatch)
    on_close = MagicMock()
    controller = WindowLifecycleController(
        window,
        _make_state(),
        MagicMock(),
        native_drag=True,
        on_close=on_close,
        timer_factory=timer_factory,
    )
    controller.attach()
    window.events.shown.fire()
    window.events.restored.fire()

    window.events.closed.fire()
    controller.cleanup()

    assert timers[0].cancelled is True
    mocks["watcher"].detach.assert_called_once()
    on_close.assert_called_once()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("action", "native_maximized", "native_reset", "should_log"),
    [
        ("noop", False, False, False),
        ("clamped", False, False, True),
        ("noop", True, False, True),
        ("maximized", True, True, True),
    ],
    ids=["noop", "clamped", "native-mismatch", "maximized-reset"],
)
def test_reconcile_bounds_logs_only_corrections_or_native_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    native_maximized: bool,
    native_reset: bool,
    should_log: bool,
) -> None:
    diag = MagicMock()
    monkeypatch.setattr(
        window_lifecycle,
        "reconcile_window_bounds",
        lambda *_a, **_kw: {
            "action": action,
            "hwnd": 9001,
            "before_rect": (0, -8, 1920, 1048),
            "after_rect": (0, 0, 1920, 1040),
            "work_area": (0, 0, 1920, 1040),
            "dpi_scale": 1.0,
            "native_maximized": native_maximized,
            "native_reset": native_reset,
            "effective_maximized": native_maximized,
        },
    )
    controller = WindowLifecycleController(
        make_fake_window(9001, with_events=True),
        _make_state(),
        diag,
        native_drag=True,
    )

    controller.reconcile_bounds("activated")

    if should_log:
        diag.log_event.assert_called_once()
        assert diag.log_event.call_args.args[0] == "window"
        assert diag.log_event.call_args.kwargs["native_reset"] is native_reset
    else:
        diag.log_event.assert_not_called()


@pytest.mark.unit
def test_reconcile_bounds_suppresses_reentrant_maximize_and_restore_events(
    monkeypatch: pytest.MonkeyPatch,
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    window = make_fake_window(9001, with_events=True)
    state = _make_state()
    state.is_maximized = True
    controller = WindowLifecycleController(
        window,
        state,
        MagicMock(),
        native_drag=True,
        timer_factory=timer_factory,
    )
    controller.attach()

    def _reentrant_reconcile(*_a: Any, **_kw: Any) -> dict[str, Any]:
        window.events.maximized.fire()
        window.events.restored.fire()
        return {"action": "noop", "native_maximized": False, "native_reset": False}

    monkeypatch.setattr(window_lifecycle, "reconcile_window_bounds", _reentrant_reconcile)

    controller.reconcile_bounds("activated")

    assert state.is_maximized is True
    assert timers == []


@pytest.mark.unit
def test_non_native_drag_mode_only_tracks_maximize_and_close_events(
    timer_recorder: tuple[list[FakeTimer], Callable[[float, Callable[[], None]], FakeTimer]],
) -> None:
    timers, timer_factory = timer_recorder
    window = make_fake_window(9001, with_events=True)
    state = _make_state()
    on_close = MagicMock()
    controller = WindowLifecycleController(
        window,
        state,
        MagicMock(),
        native_drag=False,
        on_close=on_close,
        timer_factory=timer_factory,
    )
    controller.attach()

    window.events.maximized.fire()
    assert state.is_maximized is True
    window.events.restored.fire()
    assert state.is_maximized is False
    controller.schedule_reconcile("ignored")
    assert timers == []
    window.events.closed.fire()
    on_close.assert_called_once()


@pytest.mark.unit
def test_reconcile_bounds_handles_exception_without_raising(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _boom(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise RuntimeError("win32 failure")

    monkeypatch.setattr(window_lifecycle, "reconcile_window_bounds", _boom)
    controller = WindowLifecycleController(
        make_fake_window(9001, with_events=True),
        _make_state(),
        MagicMock(),
        native_drag=True,
    )

    controller.reconcile_bounds("activated")
