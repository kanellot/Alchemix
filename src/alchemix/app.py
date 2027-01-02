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
from alchemix.core.config import ConfigManager, get_data_dir, get_models_dir
from alchemix.core.jobs import cleanup_tmp_jobs
from alchemix.core.logging_utils import (
    DiagnosticLogManager,
    build_session_header,
    get_logs_dir,
    resolve_session_log_path,
)
from alchemix.core.runtime_backend import (
    get_cached_hardware_profile,
    resolve_effective_backend,
)
from alchemix.desktop.app_icon import (
    apply_macos_dock_icon,
    build_webview_start_kwargs,
    resolve_app_icon_path,
    set_windows_app_user_model_id,
)
from alchemix.desktop.window_bounds import is_windows
from alchemix.desktop.window_lifecycle import WindowLifecycleController
from alchemix.installer.downloader import cleanup_part_files

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"
WINDOW_TITLE = "Alchemix"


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

    def _on_close() -> None:
        state.cancel_all_operations()
        server.should_exit = True

    lifecycle = WindowLifecycleController(
        window,
        state,
        diagnostic_logger,
        native_drag,
        icon_path=icon_path,
        on_close=_on_close,
    )
    lifecycle.attach()
    if sys.platform == "darwin" and icon_path is not None:
        apply_macos_dock_icon(icon_path)
    webview.start(**build_webview_start_kwargs(dev_url, icon_path, webview.start))

    lifecycle.cleanup()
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
    "run_startup_hygiene",
]
