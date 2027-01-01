"""Desktop launcher: startup hygiene, FastAPI on 127.0.0.1:0, and pywebview window."""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
import time
from pathlib import Path

from alchemix.api.server import AppState, create_app
from alchemix.app_icon import (
    apply_macos_dock_icon,
    apply_windows_window_icon,
    build_webview_start_kwargs,
    resolve_app_icon_path,
    set_windows_app_user_model_id,
)
from alchemix.core.config import ConfigManager, get_data_dir, get_models_dir
from alchemix.core.jobs import cleanup_tmp_jobs
from alchemix.core.logging_utils import DiagnosticLogManager, build_session_header, get_logs_dir
from alchemix.core.runtime_backend import (
    get_cached_hardware_profile,
    resolve_effective_backend,
)
from alchemix.installer.downloader import cleanup_part_files
from alchemix.platform.logging_base import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    SESSION_LOG_PATH_ENV_VAR,
)
from alchemix.window_bounds import (
    WindowSystemEventsWatcher,
    apply_maximized_bounds,
    attach_windows_display_listeners,
    compute_default_restored_bounds,
    get_monitor_work_area,
    get_window_dpi_scale,
    get_window_hwnd,
    is_windows,
    reconcile_window_bounds,
)

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
WINDOW_TITLE = "Alchemix"
BOUNDS_RECONCILE_DEBOUNCE_SEC = 0.30
BOUNDS_RECONCILE_SETTLE_SEC = 1.20


def resolve_session_log_path(logs_dir: Path) -> Path | None:
    """Validate and return the inherited session log path from the environment, if safe."""
    raw = os.environ.get(SESSION_LOG_PATH_ENV_VAR, "").strip()
    if not raw:
        return None
    raw_path = Path(raw).expanduser()
    if raw_path.is_symlink():
        logger.warning(
            "Ignoring symlink %s path: %s",
            SESSION_LOG_PATH_ENV_VAR,
            raw,
        )
        return None
    resolved_dir = logs_dir.resolve()
    resolved_target = raw_path.resolve()
    if not resolved_target.is_relative_to(resolved_dir):
        logger.warning(
            "Ignoring %s outside logs directory %s: %s",
            SESSION_LOG_PATH_ENV_VAR,
            resolved_dir,
            raw,
        )
        return None
    if resolved_target.exists() and not resolved_target.is_file():
        logger.warning(
            "Ignoring %s pointing to non-file path: %s",
            SESSION_LOG_PATH_ENV_VAR,
            raw,
        )
        return None
    if not (
        resolved_target.name.startswith(LOG_FILE_PREFIX)
        and resolved_target.name.endswith(LOG_FILE_SUFFIX)
    ):
        logger.warning(
            "Ignoring %s with unexpected filename: %s",
            SESSION_LOG_PATH_ENV_VAR,
            raw,
        )
        return None
    return resolved_target


def run_startup_hygiene(output_dir: Path, models_dir: Path) -> tuple[int, int]:
    """Remove orphaned .tmp_* job folders and *.part model downloads on startup."""
    removed_tmp = cleanup_tmp_jobs(output_dir)
    removed_part = cleanup_part_files(models_dir)
    return removed_tmp, removed_part


def _allocate_ephemeral_port(host: str = HOST) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def _wait_for_server(host: str, port: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.2):
                return
        except OSError:
            time.sleep(0.05)


def main() -> None:
    """Launch the local FastAPI backend and wrap it in a native pywebview window."""
    import uvicorn
    import webview

    config_manager = ConfigManager()
    config = config_manager.load()
    data_dir = get_data_dir()
    models_dir = get_models_dir()

    removed_tmp, removed_part = run_startup_hygiene(Path(config.output_dir), models_dir)

    hardware_profile = None
    detected_backend: str | None = None
    try:
        hardware_profile = get_cached_hardware_profile()
        detected_backend = hardware_profile.recommended_backend
    except Exception:
        logger.exception("Hardware detection failed during startup; continuing with default policy")
        hardware_profile = None

    eff_backend = resolve_effective_backend(
        config.active_backend,
        detected_backend=detected_backend,
    )

    logs_dir = get_logs_dir(data_dir)
    existing_log_path = (
        resolve_session_log_path(logs_dir) if config.enable_diagnostic_logs else None
    )
    diagnostic_logger = DiagnosticLogManager(
        logs_dir=logs_dir,
        existing_log_path=existing_log_path,
    )
    session_header = (
        build_session_header(
            active_backend=eff_backend.backend,
            active_mode=config.active_mode,
            installed_modes=list(config.installed_modes),
            hardware_profile=hardware_profile,
            configured_backend=eff_backend.configured_backend,
            backend_source=eff_backend.source,
            backend_override=eff_backend.is_override,
        )
        if config.enable_diagnostic_logs
        else None
    )
    diagnostic_logger.configure(config.enable_diagnostic_logs, session_header=session_header)
    diagnostic_logger.log_event(
        "startup",
        "Startup hygiene completed",
        removed_tmp=removed_tmp,
        removed_part=removed_part,
        effective_backend=eff_backend.backend,
        backend_source=eff_backend.source,
        backend_override=eff_backend.is_override,
    )

    state = AppState(
        config_manager=config_manager,
        models_dir=models_dir,
        diagnostic_logger=diagnostic_logger,
        hardware_profile=hardware_profile,
    )
    app = create_app(state)
    port = _allocate_ephemeral_port(HOST)

    uv_config = uvicorn.Config(
        app,
        host=HOST,
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = uvicorn.Server(uv_config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()
    _wait_for_server(HOST, port)

    dev_url = os.environ.get("ALCHEMIX_DEV_URL")
    base_url = dev_url.rstrip("/") if dev_url else f"http://{HOST}:{port}"
    target_url = f"{base_url}?token={state.session_token}"

    native_drag = is_windows()
    icon_path = resolve_app_icon_path()
    set_windows_app_user_model_id()
    window = webview.create_window(
        WINDOW_TITLE,
        url=target_url,
        width=config.ui_preferences.window_width,
        height=config.ui_preferences.window_height,
        min_size=(1120, 560),
        frameless=True,
        easy_drag=False,
        maximized=not native_drag,
    )
    state.window = window
    state.is_maximized = True
    state.use_native_drag = native_drag
    state.restore_width = config.ui_preferences.window_width
    state.restore_height = config.ui_preferences.window_height

    bounds_lock = threading.Lock()
    pending_bounds_timers: list[threading.Timer] = []
    window_closed = threading.Event()
    suppress_native_state_events = 0
    was_minimized = False
    display_watcher: WindowSystemEventsWatcher | None = None

    def _cancel_pending_bounds_timers() -> None:
        with bounds_lock:
            timers = list(pending_bounds_timers)
            pending_bounds_timers.clear()
        for timer in timers:
            timer.cancel()

    def _reconcile_bounds(trigger: str) -> None:
        nonlocal suppress_native_state_events
        if not native_drag or window_closed.is_set():
            return
        with bounds_lock:
            suppress_native_state_events += 1
        try:
            result = reconcile_window_bounds(
                window,
                is_maximized=bool(state.is_maximized),
                restore_bounds=state.restore_bounds,
                default_width_logical=state.restore_width,
                default_height_logical=state.restore_height,
            )
            action = result.get("action")
            native_maximized = bool(result.get("native_maximized"))
            if action == "maximized":
                state.is_maximized = True
            if action in ("maximized", "clamped") or native_maximized:
                diagnostic_logger.log_event(
                    "window",
                    "Reconciled window bounds",
                    trigger=trigger,
                    action=action,
                    hwnd=result.get("hwnd"),
                    before_rect=result.get("before_rect"),
                    after_rect=result.get("after_rect"),
                    work_area=result.get("work_area"),
                    dpi_scale=result.get("dpi_scale"),
                    native_maximized=native_maximized,
                    native_reset=bool(result.get("native_reset")),
                )
        except Exception:
            pass
        finally:
            with bounds_lock:
                suppress_native_state_events = max(0, suppress_native_state_events - 1)

    def _schedule_reconcile(trigger: str, *, include_settle: bool = False) -> None:
        if not native_drag or window_closed.is_set():
            return
        delays = (
            (BOUNDS_RECONCILE_DEBOUNCE_SEC, BOUNDS_RECONCILE_SETTLE_SEC)
            if include_settle
            else (BOUNDS_RECONCILE_DEBOUNCE_SEC,)
        )
        with bounds_lock:
            if window_closed.is_set():
                return
            old_timers = list(pending_bounds_timers)
            pending_bounds_timers.clear()
            new_timers: list[threading.Timer] = []
            for delay in delays:
                timer_ref: list[threading.Timer] = []

                def _fire(
                    _trigger: str = trigger,
                    _ref: list[threading.Timer] = timer_ref,
                ) -> None:
                    with bounds_lock:
                        if _ref and _ref[0] in pending_bounds_timers:
                            pending_bounds_timers.remove(_ref[0])
                    _reconcile_bounds(_trigger)

                timer = threading.Timer(delay, _fire)
                timer.daemon = True
                timer_ref.append(timer)
                pending_bounds_timers.append(timer)
                new_timers.append(timer)
        for old_timer in old_timers:
            old_timer.cancel()
        for timer in new_timers:
            timer.start()

    def _cleanup_window_listeners() -> None:
        nonlocal display_watcher
        window_closed.set()
        _cancel_pending_bounds_timers()
        watcher = display_watcher
        display_watcher = None
        if watcher is not None:
            watcher.detach()

    def _on_shown() -> None:
        nonlocal display_watcher
        if not native_drag:
            return
        hwnd = get_window_hwnd(window)
        if hwnd is not None:
            if icon_path is not None:
                apply_windows_window_icon(hwnd, icon_path)
            work_area = get_monitor_work_area(hwnd)
            if work_area is not None:
                scale = get_window_dpi_scale(hwnd)
                target_w = max(1, round(state.restore_width * scale))
                target_h = max(1, round(state.restore_height * scale))
                state.restore_bounds = compute_default_restored_bounds(
                    *work_area, target_w, target_h
                )
        state.is_maximized = apply_maximized_bounds(window) is not None
        if display_watcher is None and not window_closed.is_set():
            display_watcher = attach_windows_display_listeners(
                window,
                lambda reason: _schedule_reconcile(reason, include_settle=True),
            )

    def _on_activated() -> None:
        if not native_drag:
            return
        _reconcile_bounds("activated")

    def _on_minimized() -> None:
        nonlocal was_minimized
        if not native_drag:
            return
        with bounds_lock:
            was_minimized = True

    def _on_maximized() -> None:
        nonlocal was_minimized
        if native_drag:
            with bounds_lock:
                was_minimized = False
                suppressed = suppress_native_state_events > 0
            if suppressed:
                return
            state.is_maximized = True
            _schedule_reconcile("native_maximized")
            return
        state.is_maximized = True

    def _on_restored() -> None:
        nonlocal was_minimized
        if native_drag:
            with bounds_lock:
                suppressed = suppress_native_state_events > 0
                coming_from_minimized = was_minimized
                was_minimized = False
            if suppressed:
                return
            if coming_from_minimized:
                _schedule_reconcile("unminimized")
                return
            if state.is_maximized:
                state.is_maximized = False
            _schedule_reconcile("native_restored")
            return
        state.is_maximized = False

    def _on_closed() -> None:
        _cleanup_window_listeners()
        state.cancel_all_operations()
        server.should_exit = True

    if window is not None:
        shown_event = getattr(window.events, "shown", None)
        if shown_event is not None:
            shown_event += _on_shown
        activated_event = getattr(window.events, "activated", None)
        if activated_event is not None and native_drag:
            activated_event += _on_activated
        minimized_event = getattr(window.events, "minimized", None)
        if minimized_event is not None and native_drag:
            minimized_event += _on_minimized
        maximized_event = getattr(window.events, "maximized", None)
        if maximized_event is not None:
            maximized_event += _on_maximized
        restored_event = getattr(window.events, "restored", None)
        if restored_event is not None:
            restored_event += _on_restored
        window.events.closed += _on_closed
    if sys.platform == "darwin" and icon_path is not None:
        apply_macos_dock_icon(icon_path)
    webview.start(**build_webview_start_kwargs(dev_url, icon_path, webview.start))

    _cleanup_window_listeners()
    state.cancel_all_operations()
    server.should_exit = True
    server_thread.join(timeout=2.0)
    diagnostic_logger.close()


if __name__ == "__main__":
    main()


__all__ = [
    "HOST",
    "WINDOW_TITLE",
    "main",
    "resolve_session_log_path",
    "run_startup_hygiene",
]
