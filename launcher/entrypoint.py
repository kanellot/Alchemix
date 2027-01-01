"""Frozen thin-bootstrapper entry point using only stdlib, launcher, and alchemix.platform."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import os
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from alchemix.platform.hardware import HARDWARE_PROFILE_ENV_VAR
from alchemix.platform.logging_base import (
    SESSION_LOG_PATH_ENV_VAR,
    attach_file_handler,
    detach_file_handler,
    windows_subprocess_kwargs,
)
from launcher.bootstrap import (
    BootstrapResult,
    bootstrap_environment,
    find_uv_executable,
    get_managed_config_dir,
    get_managed_data_dir,
    open_bootstrap_log_if_enabled,
)
from launcher.progress_window import BootstrapStatusWindow

logger = logging.getLogger("alchemix.launcher.entrypoint")

PRESERVED_DATA_ITEMS: frozenset[str] = frozenset({"models", "config.json", ".venv", "uv"})
EARLY_EXIT_RECOVERY_THRESHOLD_SEC = 15.0


def resolve_payload_dir() -> Path:
    """Return the bundled payload directory when frozen, or repo root in dev."""
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str) and meipass:
        bundled = Path(meipass) / "payload"
        if bundled.is_dir():
            return bundled
    return Path(__file__).resolve().parents[1]


def _copy_writable(src: str | Path, dst: str | Path) -> str:
    """Copy a file ensuring user write permission before and after (handles read-only _MEIPASS)."""
    src_path = Path(src)
    dst_path = Path(dst)
    if dst_path.exists():
        with contextlib.suppress(OSError):
            dst_path.chmod(dst_path.stat().st_mode | stat.S_IWUSR)
    shutil.copy2(src_path, dst_path)
    with contextlib.suppress(OSError):
        dst_path.chmod(dst_path.stat().st_mode | stat.S_IWUSR)
    return str(dst_path)


def sync_payload_to_dir(payload_dir: Path, app_dir: Path) -> Path:
    """Copy app payload files into app_dir while preserving user data directories."""
    src_root = Path(payload_dir).resolve()
    dst_root = Path(app_dir).resolve()
    if src_root == dst_root:
        return dst_root

    dst_root.mkdir(parents=True, exist_ok=True)
    for item in src_root.iterdir():
        if item.name in PRESERVED_DATA_ITEMS:
            continue
        target = dst_root / item.name
        if item.is_dir():
            shutil.copytree(item, target, dirs_exist_ok=True, copy_function=_copy_writable)
        elif item.is_file():
            _copy_writable(item, target)
    return dst_root


def build_app_env(
    base_env: Mapping[str, str],
    result: BootstrapResult,
    log_path: Path | None,
) -> dict[str, str]:
    """Build the child environment carrying session log path and optional hardware profile."""
    env = dict(base_env)
    if log_path is not None:
        env[SESSION_LOG_PATH_ENV_VAR] = str(log_path)
    else:
        env.pop(SESSION_LOG_PATH_ENV_VAR, None)
    if result.hardware_profile is not None:
        env[HARDWARE_PROFILE_ENV_VAR] = result.hardware_profile.to_json()
    else:
        env.pop(HARDWARE_PROFILE_ENV_VAR, None)
    return env


def is_early_startup_failure(
    exit_code: int,
    elapsed_sec: float,
    threshold_sec: float = EARLY_EXIT_RECOVERY_THRESHOLD_SEC,
) -> bool:
    """Return True when a non-zero exit happened quickly enough to warrant one env rebuild."""
    return exit_code != 0 and elapsed_sec < threshold_sec


def _append_diagnostic_log_note(message: str, log_path: Path | None) -> str:
    """Append log file path or disabled notice to a fatal startup error message."""
    if log_path is not None:
        if str(log_path) in message:
            return message
        return f"{message}\n\nSee diagnostic logs for details:\n{log_path}"
    if "Diagnostic logs are disabled." in message:
        return message
    return f"{message}\n\nDiagnostic logs are disabled."


def _show_fatal_error(message: str) -> None:
    """Surface a user-friendly fatal error dialog on Windows or stderr elsewhere."""
    if sys.platform == "win32":
        try:
            windll = getattr(ctypes, "windll", None)
            if windll is not None:
                user32 = windll.user32
                user32.MessageBoxW.argtypes = [
                    ctypes.c_void_p,
                    ctypes.c_wchar_p,
                    ctypes.c_wchar_p,
                    ctypes.c_uint,
                ]
                user32.MessageBoxW.restype = ctypes.c_int
                user32.MessageBoxW(None, message, "Alchemix — Startup Error", 0x10)
                return
        except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError):
            pass
    print(f"Alchemix startup error: {message}", file=sys.stderr)


def _launch_app(result: BootstrapResult, app_dir: Path, log_path: Path | None) -> tuple[int, float]:
    child_env = build_app_env(os.environ, result, log_path)
    started_at = time.monotonic()
    completed = subprocess.run(
        [str(result.python_path), "-m", "alchemix.app"],
        cwd=str(app_dir),
        env=child_env,
        check=False,
        **windows_subprocess_kwargs(),
    )
    elapsed = max(0.0, time.monotonic() - started_at)
    return int(completed.returncode), elapsed


def main() -> int:
    """Sync payload, launch Alchemix with optimistic fast-path, and recover once if needed."""
    data_dir = get_managed_data_dir()
    app_dir = data_dir / "app"
    log_handler: logging.FileHandler | None = None
    log_path: Path | None = None
    try:
        payload_dir = resolve_payload_dir()
        sync_payload_to_dir(payload_dir, app_dir)
        log_handler = open_bootstrap_log_if_enabled(
            data_dir,
            config_path=get_managed_config_dir() / "config.json",
        )
        log_path = Path(log_handler.baseFilename) if log_handler is not None else None
        uv_path = find_uv_executable(search_dirs=(payload_dir, app_dir))

        with BootstrapStatusWindow(initial_message="Starting Alchemix...") as status_window:
            result = bootstrap_environment(
                project_dir=app_dir,
                data_dir=data_dir,
                uv_executable=uv_path,
                log_path=log_path,
                on_status=status_window.update,
            )

        if log_handler is not None:
            detach_file_handler(log_handler)
            log_handler = None

        returncode, elapsed = _launch_app(result, app_dir, log_path)
        if returncode == 0:
            return 0

        if log_path is not None:
            log_handler = attach_file_handler(log_path, mode="a")

        if not is_early_startup_failure(returncode, elapsed):
            logger.error(
                "Alchemix exited unexpectedly after %.2fs (exit_code=%d); skipping env recreation",
                elapsed,
                returncode,
            )
            _show_fatal_error(
                _append_diagnostic_log_note(
                    f"Alchemix exited unexpectedly (exit code {returncode}).",
                    log_path,
                )
            )
            return returncode

        logger.warning(
            "Alchemix exited early after %.2fs (exit_code=%d); "
            "recreating .venv once and retrying launch",
            elapsed,
            returncode,
        )
        with BootstrapStatusWindow(
            initial_message="Repairing Alchemix environment..."
        ) as status_window:
            retry_result = bootstrap_environment(
                project_dir=app_dir,
                data_dir=data_dir,
                uv_executable=uv_path,
                log_path=log_path,
                on_status=status_window.update,
                force_recreate=True,
            )

        if log_handler is not None:
            detach_file_handler(log_handler)
            log_handler = None

        retry_code, retry_elapsed = _launch_app(retry_result, app_dir, log_path)
        if retry_code == 0:
            return 0

        if log_path is not None:
            log_handler = attach_file_handler(log_path, mode="a")
        logger.error(
            "Alchemix failed again after environment recreation (exit_code=%d, elapsed=%.2fs)",
            retry_code,
            retry_elapsed,
        )
        _show_fatal_error(
            _append_diagnostic_log_note(
                f"Alchemix failed to start after repairing the environment "
                f"(exit code {retry_code}).",
                log_path,
            )
        )
        return retry_code
    except Exception as exc:
        if log_handler is None and log_path is not None:
            log_handler = attach_file_handler(log_path, mode="a")
        logger.exception("Fatal launcher startup error")
        _show_fatal_error(_append_diagnostic_log_note(str(exc), log_path))
        return 1
    finally:
        if log_handler is not None:
            detach_file_handler(log_handler)
            log_handler = None


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "EARLY_EXIT_RECOVERY_THRESHOLD_SEC",
    "PRESERVED_DATA_ITEMS",
    "build_app_env",
    "is_early_startup_failure",
    "main",
    "resolve_payload_dir",
    "sync_payload_to_dir",
]
