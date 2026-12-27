"""Unit and lifecycle tests for Epic E31 / B01: Windows frameless maximized TopBar clipping."""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix import app as app_module  # noqa: E402
from alchemix import window_bounds  # noqa: E402
from alchemix.api import routes_system  # noqa: E402
from alchemix.api.server import AppState, create_app  # noqa: E402
from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.installer.manifest import load_manifest  # noqa: E402


def _make_fake_window(
    hwnd: int = 12345,
    *,
    invoke_required: bool = False,
    invoke: Any = None,
    is_disposed: bool = False,
    disposing: bool = False,
) -> Any:
    handle = SimpleNamespace(ToInt64=lambda: hwnd)
    native_attrs: dict[str, Any] = {
        "Handle": handle,
        "InvokeRequired": invoke_required,
        "Invoke": invoke,
        "IsDisposed": is_disposed,
        "Disposing": disposing,
    }
    return SimpleNamespace(native=SimpleNamespace(**native_attrs))


class _FakeDotNetEvent:
    """Minimal C#-style multicast event supporting +=, -=, and fire()."""

    def __init__(self, *, fail_on_add: bool = False) -> None:
        self.handlers: list[Any] = []
        self.fail_on_add = fail_on_add

    def __iadd__(self, handler: Any) -> _FakeDotNetEvent:
        if self.fail_on_add:
            raise RuntimeError("subscription failed")
        self.handlers.append(handler)
        return self

    def __isub__(self, handler: Any) -> _FakeDotNetEvent:
        if handler in self.handlers:
            self.handlers.remove(handler)
        return self

    def fire(self, *args: Any) -> None:
        for handler in list(self.handlers):
            handler(*args)


class _FakeTimer:
    """Deterministic threading.Timer stand-in for lifecycle tests."""

    def __init__(
        self,
        interval: float,
        function: Any,
        args: Any = None,
        kwargs: Any = None,
    ) -> None:
        self.interval = interval
        self.function = function
        self.args = args or ()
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


def _make_client(tmp_path: Path) -> tuple[TestClient, AppState, dict[str, str]]:
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    state = AppState(
        config_manager=ConfigManager(config_path=tmp_path / "config.json"),
        manifest=load_manifest(),
        models_dir=models_dir,
    )
    client = TestClient(create_app(state))
    headers = {"X-Session-Token": state.session_token}
    return client, state, headers


def _build_fake_system_events_modules(
    *,
    fail_on_display_add: bool = False,
    fail_on_session_add: bool = False,
) -> tuple[dict[str, Any], SimpleNamespace, SimpleNamespace, SimpleNamespace]:
    power_modes = SimpleNamespace(Resume="Resume", Suspend="Suspend", StatusChange="StatusChange")
    session_reasons = SimpleNamespace(SessionUnlock="SessionUnlock", SessionLock="SessionLock")
    system_events = SimpleNamespace(
        PowerModeChanged=_FakeDotNetEvent(),
        DisplaySettingsChanged=_FakeDotNetEvent(fail_on_add=fail_on_display_add),
        SessionSwitch=_FakeDotNetEvent(fail_on_add=fail_on_session_add),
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


# ---------------------------------------------------------------------------
# 1. clamp_bounds_to_work_area & bounds_overflow_work_area
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("bounds", "work_area", "expected"),
    [
        # TopBar clipped above screen edge (y < work_top)
        ((100, -12, 1280, 800), (0, 0, 1920, 1040), (100, 0, 1280, 800)),
        # Left edge overflow (x < work_left)
        ((-40, 20, 1280, 800), (0, 0, 1920, 1040), (0, 20, 1280, 800)),
        # Oversized width & height clamped to rcWork
        ((-8, -8, 1936, 1056), (0, 0, 1920, 1040), (0, 0, 1920, 1040)),
        # Right and bottom overflow shifted back inside rcWork
        ((900, 400, 1280, 800), (0, 0, 1920, 1040), (640, 240, 1280, 800)),
        # Secondary monitor with negative origin
        ((-2000, -1100, 2100, 1200), (-1920, -1080, 0, 0), (-1920, -1080, 1920, 1080)),
        # Secondary monitor negative origin, partial bottom-right overflow
        ((-500, -300, 1280, 800), (-1920, -1080, 0, 0), (-1280, -800, 1280, 800)),
        # Exact fit is a no-op
        ((0, 0, 1920, 1040), (0, 0, 1920, 1040), (0, 0, 1920, 1040)),
        # Invalid non-positive rect clamped to at least 1x1 inside rcWork
        ((100, -5, 0, -20), (0, 0, 1920, 1040), (100, 0, 1, 1)),
    ],
)
def test_clamp_bounds_to_work_area(
    bounds: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
    expected: tuple[int, int, int, int],
) -> None:
    assert window_bounds.clamp_bounds_to_work_area(bounds, work_area) == expected


@pytest.mark.parametrize(
    ("rect", "work_area", "expected"),
    [
        # TopBar clipped above work_top
        ((0, -8, 1920, 1040), (0, 0, 1920, 1040), True),
        # Left edge overflow
        ((-1, 0, 1280, 800), (0, 0, 1920, 1040), True),
        # Oversized width / height
        ((0, 0, 1921, 1040), (0, 0, 1920, 1040), True),
        ((0, 0, 1920, 1041), (0, 0, 1920, 1040), True),
        # Right / bottom overflow
        ((800, 0, 1200, 800), (0, 0, 1920, 1040), True),
        ((0, 400, 1200, 700), (0, 0, 1920, 1040), True),
        # Negative-origin secondary monitor: exact fit vs overflow above top
        ((-1920, -1080, 1920, 1080), (-1920, -1080, 0, 0), False),
        ((-1920, -1088, 1920, 1088), (-1920, -1080, 0, 0), True),
        # Exact fit is not overflowing
        ((0, 0, 1920, 1040), (0, 0, 1920, 1040), False),
        # Strictly inside is not overflowing
        ((100, 80, 1280, 800), (0, 0, 1920, 1040), False),
        # Invalid non-positive rect counts as overflow
        ((10, 10, 0, 500), (0, 0, 1920, 1040), True),
        ((10, 10, 500, -1), (0, 0, 1920, 1040), True),
        # Invalid non-positive work_area returns False
        ((10, 10, 500, 500), (100, 100, 100, 500), False),
    ],
)
def test_bounds_overflow_work_area(
    rect: tuple[int, int, int, int],
    work_area: tuple[int, int, int, int],
    expected: bool,
) -> None:
    assert window_bounds.bounds_overflow_work_area(rect, work_area) is expected


# ---------------------------------------------------------------------------
# 2. reconcile_window_bounds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "before_rect",
    [
        (0, -8, 1920, 1048),  # y < work_top (TopBar clipped)
        (-8, -8, 1936, 1056),  # oversized frame extending beyond rcWork
    ],
)
def test_reconcile_maximized_overflow_applies_maximized_bounds(
    before_rect: tuple[int, int, int, int],
) -> None:
    window = _make_fake_window(1001)
    work_area = (0, 0, 1920, 1040)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=False),
        patch.object(window_bounds, "get_monitor_work_area", return_value=work_area),
        patch.object(window_bounds, "get_window_rect", return_value=before_rect),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.25),
        patch.object(
            window_bounds,
            "apply_maximized_bounds",
            return_value=(0, 0, 1920, 1040),
        ) as mock_max,
        patch.object(window_bounds, "reset_native_window_state_normal") as mock_reset,
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "maximized"
    assert result["before_rect"] == before_rect
    assert result["after_rect"] == (0, 0, 1920, 1040)
    assert result["work_area"] == work_area
    assert result["dpi_scale"] == 1.25
    assert result["native_maximized"] is False
    assert result["native_reset"] is False
    assert result["effective_maximized"] is True
    mock_max.assert_called_once_with(window)
    mock_reset.assert_not_called()


def test_reconcile_maximized_exact_match_is_idempotent_noop() -> None:
    window = _make_fake_window(1002)
    work_area = (0, 0, 1920, 1040)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=False),
        patch.object(window_bounds, "get_monitor_work_area", return_value=work_area),
        patch.object(window_bounds, "get_window_rect", return_value=(0, 0, 1920, 1040)),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.0),
        patch.object(window_bounds, "set_window_bounds") as mock_set,
        patch.object(window_bounds, "apply_maximized_bounds") as mock_max,
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "noop"
    assert result["before_rect"] == (0, 0, 1920, 1040)
    assert result["after_rect"] == (0, 0, 1920, 1040)
    assert result["effective_maximized"] is True
    mock_set.assert_not_called()
    mock_max.assert_not_called()


@pytest.mark.parametrize("state_is_maximized", [True, False])
def test_reconcile_native_maximized_resets_normal_before_apply(state_is_maximized: bool) -> None:
    window = _make_fake_window(1003)
    call_order: list[str] = []

    def _reset(win: Any) -> bool:
        assert win is window
        call_order.append("reset")
        return True

    def _apply(win: Any) -> tuple[int, int, int, int]:
        assert win is window
        call_order.append("apply")
        return (0, 0, 1920, 1040)

    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=True),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(0, 0, 1920, 1040)),
        patch.object(window_bounds, "get_window_rect", return_value=(-8, -8, 1936, 1056)),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.5),
        patch.object(window_bounds, "reset_native_window_state_normal", side_effect=_reset),
        patch.object(window_bounds, "apply_maximized_bounds", side_effect=_apply),
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=state_is_maximized)

    assert call_order == ["reset", "apply"]
    assert result["action"] == "maximized"
    assert result["effective_maximized"] is True
    assert result["native_maximized"] is True
    assert result["native_reset"] is True
    assert result["after_rect"] == (0, 0, 1920, 1040)


def test_reconcile_restored_overflow_clamps_back_into_work_area() -> None:
    window = _make_fake_window(1004)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=False),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(0, 0, 1920, 1040)),
        patch.object(window_bounds, "get_window_rect", return_value=(120, -25, 1280, 800)),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.0),
        patch.object(window_bounds, "set_window_bounds", return_value=True) as mock_set,
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert result["action"] == "clamped"
    assert result["before_rect"] == (120, -25, 1280, 800)
    assert result["after_rect"] == (120, 0, 1280, 800)
    assert result["effective_maximized"] is False
    mock_set.assert_called_once_with(1004, 120, 0, 1280, 800)


def test_reconcile_restored_inside_work_area_is_noop() -> None:
    window = _make_fake_window(1005)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=False),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(0, 0, 1920, 1040)),
        patch.object(window_bounds, "get_window_rect", return_value=(100, 60, 1280, 800)),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.0),
        patch.object(window_bounds, "set_window_bounds") as mock_set,
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert result["action"] == "noop"
    assert result["before_rect"] == (100, 60, 1280, 800)
    assert result["after_rect"] == (100, 60, 1280, 800)
    mock_set.assert_not_called()


def test_reconcile_minimized_window_is_skipped_without_mutations() -> None:
    window = _make_fake_window(1006)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=True),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.25),
        patch.object(window_bounds, "reset_native_window_state_normal") as mock_reset,
        patch.object(window_bounds, "set_window_bounds") as mock_set,
        patch.object(window_bounds, "apply_maximized_bounds") as mock_max,
    ):
        result = window_bounds.reconcile_window_bounds(window, is_maximized=True)

    assert result["action"] == "skipped_minimized"
    assert result["hwnd"] == 1006
    assert result["native_reset"] is False
    assert result["effective_maximized"] is True
    mock_reset.assert_not_called()
    mock_set.assert_not_called()
    mock_max.assert_not_called()


def test_reconcile_unavailable_when_hwnd_or_work_area_missing() -> None:
    # Missing HWND
    res_no_hwnd = window_bounds.reconcile_window_bounds(None, is_maximized=True)
    assert res_no_hwnd["action"] == "unavailable"
    assert res_no_hwnd["hwnd"] is None

    # Missing work_area
    window = _make_fake_window(1007)
    with (
        patch.object(window_bounds, "_is_native_window_minimized", return_value=False),
        patch.object(window_bounds, "is_native_window_maximized", return_value=False),
        patch.object(window_bounds, "get_monitor_work_area", return_value=None),
        patch.object(window_bounds, "get_window_rect", return_value=(0, 0, 1280, 800)),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.0),
    ):
        res_no_work = window_bounds.reconcile_window_bounds(window, is_maximized=False)

    assert res_no_work["action"] == "unavailable"
    assert res_no_work["hwnd"] == 1007
    assert res_no_work["work_area"] is None


# ---------------------------------------------------------------------------
# 3. apply_restored_bounds
# ---------------------------------------------------------------------------


def test_apply_restored_bounds_clamps_offscreen_and_oversized_explicit_bounds() -> None:
    window = _make_fake_window(2001)
    work_area = (0, 0, 1920, 1040)

    # y < work_top gets clamped inside rcWork
    with (
        patch.object(window_bounds, "get_monitor_work_area", return_value=work_area),
        patch.object(window_bounds, "set_window_bounds", return_value=True) as mock_set,
    ):
        assert window_bounds.apply_restored_bounds(window, (150, -30, 1280, 800), 1280, 800) is True
        mock_set.assert_called_once_with(2001, 150, 0, 1280, 800)

    # Oversized rect gets clamped to rcWork dimensions
    with (
        patch.object(window_bounds, "get_monitor_work_area", return_value=work_area),
        patch.object(window_bounds, "set_window_bounds", return_value=True) as mock_set,
    ):
        assert (
            window_bounds.apply_restored_bounds(window, (-10, -10, 2400, 1400), 1280, 800) is True
        )
        mock_set.assert_called_once_with(2001, 0, 0, 1920, 1040)


def test_apply_restored_bounds_passes_original_when_work_area_none() -> None:
    window = _make_fake_window(2002)
    explicit = (120, -20, 1400, 900)
    with (
        patch.object(window_bounds, "get_monitor_work_area", return_value=None),
        patch.object(window_bounds, "set_window_bounds", return_value=True) as mock_set,
    ):
        assert window_bounds.apply_restored_bounds(window, explicit, 1280, 800) is True
        mock_set.assert_called_once_with(2002, 120, -20, 1400, 900)


# ---------------------------------------------------------------------------
# 4. _invoke_on_ui_thread
# ---------------------------------------------------------------------------


def test_invoke_on_ui_thread_short_circuits_when_disposed_or_disposing() -> None:
    fn = MagicMock(return_value="should-not-run")

    disposed = SimpleNamespace(IsDisposed=True, Disposing=False, InvokeRequired=False)
    assert window_bounds._invoke_on_ui_thread(disposed, fn) == (False, None)

    disposing = SimpleNamespace(IsDisposed=False, Disposing=True, InvokeRequired=False)
    assert window_bounds._invoke_on_ui_thread(disposing, fn) == (False, None)

    fn.assert_not_called()


def test_invoke_on_ui_thread_short_circuits_when_invoke_required_raises() -> None:
    fn = MagicMock(return_value="should-not-run")

    class _ExplodingNative:
        IsDisposed = False
        Disposing = False

        @property
        def InvokeRequired(self) -> bool:  # noqa: N802
            raise RuntimeError("ObjectDisposedException")

    assert window_bounds._invoke_on_ui_thread(_ExplodingNative(), fn) == (False, None)
    fn.assert_not_called()


# ---------------------------------------------------------------------------
# 5. WindowSystemEventsWatcher
# ---------------------------------------------------------------------------


def test_watcher_attach_filters_events_and_detaches_idempotently() -> None:
    modules, system_events, power_modes, session_reasons = _build_fake_system_events_modules()
    reasons: list[str] = []
    watcher = window_bounds.WindowSystemEventsWatcher(reasons.append)

    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.dict(sys.modules, modules),
    ):
        assert watcher.attach() is True
        assert watcher.attached is True
        assert len(system_events.PowerModeChanged.handlers) == 1
        assert len(system_events.DisplaySettingsChanged.handlers) == 1
        assert len(system_events.SessionSwitch.handlers) == 1

        # Matching events fire callback
        system_events.PowerModeChanged.fire(None, SimpleNamespace(Mode=power_modes.Resume))
        system_events.DisplaySettingsChanged.fire(None, SimpleNamespace())
        system_events.SessionSwitch.fire(
            None, SimpleNamespace(Reason=session_reasons.SessionUnlock)
        )

        # Non-matching events are ignored
        system_events.PowerModeChanged.fire(None, SimpleNamespace(Mode=power_modes.Suspend))
        system_events.SessionSwitch.fire(None, SimpleNamespace(Reason=session_reasons.SessionLock))

        assert reasons == ["power_resume", "display_settings_changed", "session_unlock"]

        # Calling attach() again is a no-op
        assert watcher.attach() is True
        assert len(system_events.PowerModeChanged.handlers) == 1

    # Detach removes all handlers and is idempotent
    watcher.detach()
    assert watcher.attached is False
    assert system_events.PowerModeChanged.handlers == []
    assert system_events.DisplaySettingsChanged.handlers == []
    assert system_events.SessionSwitch.handlers == []

    watcher.detach()
    assert watcher.attached is False


def test_watcher_rolls_back_handlers_on_partial_attach_failure() -> None:
    modules, system_events, _power_modes, _session_reasons = _build_fake_system_events_modules(
        fail_on_session_add=True
    )
    watcher = window_bounds.WindowSystemEventsWatcher(lambda _reason: None)

    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.dict(sys.modules, modules),
    ):
        assert watcher.attach() is False

    assert watcher.attached is False
    assert system_events.PowerModeChanged.handlers == []
    assert system_events.DisplaySettingsChanged.handlers == []
    assert system_events.SessionSwitch.handlers == []


# ---------------------------------------------------------------------------
# 6. app.py lifecycle (mocked webview, uvicorn, ConfigManager, DiagnosticLogManager)
# ---------------------------------------------------------------------------


def _run_app_main_with_scenario(scenario: Any) -> dict[str, Any]:
    """Run app.main() with fully mocked desktop deps, invoking scenario inside webview.start()."""
    events = SimpleNamespace(
        shown=_FakeDotNetEvent(),
        activated=_FakeDotNetEvent(),
        minimized=_FakeDotNetEvent(),
        maximized=_FakeDotNetEvent(),
        restored=_FakeDotNetEvent(),
        closed=_FakeDotNetEvent(),
    )
    fake_window = SimpleNamespace(
        events=events,
        native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: 9001)),
    )
    timers: list[_FakeTimer] = []
    captured: dict[str, Any] = {"window": fake_window, "events": events, "timers": timers}

    def _fake_timer(interval: float, fn: Any, args: Any = None, kwargs: Any = None) -> _FakeTimer:
        t = _FakeTimer(interval, fn, args, kwargs)
        timers.append(t)
        return t

    fake_cfg = SimpleNamespace(
        output_dir=".",
        active_backend="cpu",
        active_mode="balanced",
        installed_modes=[],
        enable_diagnostic_logs=True,
        ui_preferences=SimpleNamespace(window_width=1280, window_height=800),
    )
    fake_config_manager = MagicMock()
    fake_config_manager.load.return_value = fake_cfg

    fake_diag_logger = MagicMock()
    captured["diagnostic_logger"] = fake_diag_logger

    fake_watcher = MagicMock()
    captured["watcher"] = fake_watcher

    fake_server = MagicMock()
    captured["server"] = fake_server

    fake_uvicorn = SimpleNamespace(
        Config=lambda *a, **kw: SimpleNamespace(),
        Server=lambda _cfg: fake_server,
    )

    def _fake_create_app(state: Any) -> Any:
        captured["state"] = state
        return object()

    def _fake_start(**_kwargs: Any) -> None:
        scenario(captured)

    fake_webview = SimpleNamespace(
        create_window=lambda *a, **kw: fake_window,
        start=_fake_start,
    )

    fake_eff_backend = SimpleNamespace(
        backend="cpu",
        configured_backend="cpu",
        source="auto",
        is_override=False,
    )
    fake_thread = MagicMock()

    with contextlib.ExitStack() as stack:
        stack.enter_context(
            patch.dict(sys.modules, {"uvicorn": fake_uvicorn, "webview": fake_webview})
        )
        patches = (
            patch.object(app_module, "ConfigManager", return_value=fake_config_manager),
            patch.object(app_module, "DiagnosticLogManager", return_value=fake_diag_logger),
            patch.object(app_module, "get_data_dir", return_value=Path(".")),
            patch.object(app_module, "get_models_dir", return_value=Path(".")),
            patch.object(app_module, "get_logs_dir", return_value=Path(".")),
            patch.object(app_module, "run_startup_hygiene", return_value=(0, 0)),
            patch.object(app_module, "get_cached_hardware_profile", return_value=None),
            patch.object(app_module, "resolve_effective_backend", return_value=fake_eff_backend),
            patch.object(app_module, "build_session_header", return_value="hdr"),
            patch.object(app_module, "create_app", side_effect=_fake_create_app),
            patch.object(app_module, "_allocate_ephemeral_port", return_value=54321),
            patch.object(app_module, "_wait_for_server"),
            patch.object(app_module, "is_windows", return_value=True),
            patch.object(app_module, "resolve_app_icon_path", return_value=None),
            patch.object(app_module, "set_windows_app_user_model_id"),
            patch.object(app_module, "apply_windows_window_icon"),
            patch.object(app_module, "build_webview_start_kwargs", return_value={}),
            patch.object(app_module, "get_window_hwnd", return_value=9001),
            patch.object(app_module, "get_monitor_work_area", return_value=(0, 0, 1920, 1040)),
            patch.object(app_module, "get_window_dpi_scale", return_value=1.0),
            patch.object(app_module, "apply_maximized_bounds", return_value=(0, 0, 1920, 1040)),
            patch.object(app_module, "attach_windows_display_listeners", return_value=fake_watcher),
            patch.object(app_module.threading, "Timer", side_effect=_fake_timer),
            patch.object(app_module.threading, "Thread", return_value=fake_thread),
        )
        for p in patches:
            stack.enter_context(p)
        app_module.main()

    return captured


def test_app_minimized_then_restored_preserves_maximized_and_schedules_unminimized() -> None:
    def _scenario(ctx: dict[str, Any]) -> None:
        state = ctx["state"]
        events = ctx["events"]
        events.shown.fire()
        assert state.is_maximized is True

        events.minimized.fire()
        events.restored.fire()

        # Regression assertion: state.is_maximized stays True after unminimize
        assert state.is_maximized is True
        assert len(ctx["timers"]) == 1

        with patch.object(
            app_module,
            "reconcile_window_bounds",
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
            },
        ) as mock_reconcile:
            ctx["timers"][0].fire()
            mock_reconcile.assert_called_once()
            assert mock_reconcile.call_args.kwargs["is_maximized"] is True

        window_logs = [
            call
            for call in ctx["diagnostic_logger"].log_event.call_args_list
            if call.args and call.args[0] == "window"
        ]
        assert len(window_logs) == 1
        assert window_logs[0].kwargs["trigger"] == "unminimized"
        assert window_logs[0].kwargs["native_reset"] is True
        assert state.is_maximized is True

    _run_app_main_with_scenario(_scenario)


def test_app_non_minimized_restored_clears_maximized_flag() -> None:
    def _scenario(ctx: dict[str, Any]) -> None:
        state = ctx["state"]
        events = ctx["events"]
        events.shown.fire()
        assert state.is_maximized is True

        events.restored.fire()
        assert state.is_maximized is False
        assert len(ctx["timers"]) == 1

    _run_app_main_with_scenario(_scenario)


def test_app_on_closed_cancels_timers_and_detaches_watcher() -> None:
    def _scenario(ctx: dict[str, Any]) -> None:
        events = ctx["events"]
        events.shown.fire()
        events.restored.fire()
        assert len(ctx["timers"]) == 1
        assert ctx["timers"][0].cancelled is False
        assert ctx["watcher"].detach.call_count == 0

        events.closed.fire()
        assert ctx["timers"][0].cancelled is True
        assert ctx["watcher"].detach.call_count == 1
        assert ctx["server"].should_exit is True

    ctx = _run_app_main_with_scenario(_scenario)
    # Post-start cleanup is safe and does not call detach a second time
    assert ctx["watcher"].detach.call_count == 1


def test_app_diagnostic_logger_skips_noop_and_logs_correction_or_mismatch() -> None:
    cases = [
        # (result_dict, should_log)
        (
            {
                "action": "noop",
                "hwnd": 9001,
                "before_rect": (0, 0, 1920, 1040),
                "after_rect": (0, 0, 1920, 1040),
                "work_area": (0, 0, 1920, 1040),
                "dpi_scale": 1.0,
                "native_maximized": False,
                "native_reset": False,
                "effective_maximized": True,
            },
            False,
        ),
        (
            {
                "action": "clamped",
                "hwnd": 9001,
                "before_rect": (100, -10, 1280, 800),
                "after_rect": (100, 0, 1280, 800),
                "work_area": (0, 0, 1920, 1040),
                "dpi_scale": 1.0,
                "native_maximized": False,
                "native_reset": False,
                "effective_maximized": False,
            },
            True,
        ),
        (
            {
                "action": "noop",
                "hwnd": 9001,
                "before_rect": (0, 0, 1920, 1040),
                "after_rect": (0, 0, 1920, 1040),
                "work_area": (0, 0, 1920, 1040),
                "dpi_scale": 1.0,
                "native_maximized": True,
                "native_reset": False,
                "effective_maximized": True,
            },
            True,
        ),
    ]

    for result_dict, should_log in cases:

        def _scenario(ctx: dict[str, Any], _res: dict[str, Any] = result_dict) -> None:
            ctx["events"].shown.fire()
            with patch.object(app_module, "reconcile_window_bounds", return_value=_res):
                ctx["events"].activated.fire()

        ctx = _run_app_main_with_scenario(_scenario)
        window_logs = [
            call
            for call in ctx["diagnostic_logger"].log_event.call_args_list
            if call.args and call.args[0] == "window"
        ]
        if should_log:
            assert len(window_logs) == 1
            assert "native_reset" in window_logs[0].kwargs
            assert window_logs[0].kwargs["native_reset"] is result_dict["native_reset"]
        else:
            assert window_logs == []


# ---------------------------------------------------------------------------
# 7. routes_system.py
# ---------------------------------------------------------------------------


def test_get_window_state_syncs_native_maximized_true(tmp_path: Path) -> None:
    client, state, headers = _make_client(tmp_path)
    state.window = _make_fake_window(3001)
    state.use_native_drag = True
    state.is_maximized = False

    with patch.object(routes_system, "is_native_window_maximized", return_value=True):
        resp = client.get("/api/v1/system/window/state", headers=headers)

    assert resp.status_code == 200
    assert resp.json() == {"is_maximized": True, "native_drag": True}
    assert state.is_maximized is True


def test_toggle_maximize_handles_native_maximized_when_state_false(tmp_path: Path) -> None:
    client, state, headers = _make_client(tmp_path)
    window = _make_fake_window(3002)
    state.window = window
    state.use_native_drag = True
    state.is_maximized = False
    state.restore_bounds = (120, -20, 1280, 800)
    state.restore_width = 1280
    state.restore_height = 800

    call_order: list[str] = []

    def _reset(win: Any) -> bool:
        assert win is window
        call_order.append("reset")
        return True

    def _restore(win: Any, bounds: Any, w: int, h: int) -> bool:
        assert win is window
        assert bounds == (120, -20, 1280, 800)
        assert (w, h) == (1280, 800)
        call_order.append("restore")
        return True

    with (
        patch.object(routes_system, "is_native_window_maximized", return_value=True),
        patch.object(routes_system, "reset_native_window_state_normal", side_effect=_reset),
        patch.object(routes_system, "apply_restored_bounds", side_effect=_restore),
        patch.object(routes_system, "apply_maximized_bounds") as mock_max,
    ):
        resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "is_maximized": False}
    assert call_order == ["reset", "restore"]
    assert state.is_maximized is False
    mock_max.assert_not_called()
