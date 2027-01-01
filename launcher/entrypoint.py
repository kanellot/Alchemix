"""Frozen thin-bootstrapper entry point (stdlib + launcher only, ADR-003)."""

from __future__ import annotations

import contextlib
import ctypes
import logging
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

from launcher.bootstrap import (
    bootstrap_environment,
    find_uv_executable,
    get_managed_data_dir,
    open_bootstrap_log_if_enabled,
)
from launcher.progress_window import BootstrapStatusWindow

PRESERVED_DATA_ITEMS: frozenset[str] = frozenset({"models", "config.json", ".venv", "uv"})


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


class _WindowsSubprocessKwargs(TypedDict, total=False):
    creationflags: int


def _windows_subprocess_kwargs() -> _WindowsSubprocessKwargs:
    """Hide console windows for child processes on Windows."""
    if sys.platform == "win32":
        return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0))}
    return {}


def main() -> int:
    """Sync payload, provision isolated .venv via bundled uv, and launch Alchemix."""
    data_dir = get_managed_data_dir()
    app_dir = data_dir / "app"
    log_handler = None
    log_path: Path | None = None
    try:
        payload_dir = resolve_payload_dir()
        sync_payload_to_dir(payload_dir, app_dir)
        log_handler = open_bootstrap_log_if_enabled(data_dir)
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
        completed = subprocess.run(
            [str(result.python_path), "-m", "alchemix.app"],
            cwd=str(app_dir),
            check=False,
            **_windows_subprocess_kwargs(),
        )
        if completed.returncode != 0:
            _show_fatal_error(
                _append_diagnostic_log_note(
                    f"Alchemix exited unexpectedly (exit code {completed.returncode}).",
                    log_path,
                )
            )
        return int(completed.returncode)
    except Exception as exc:
        _show_fatal_error(_append_diagnostic_log_note(str(exc), log_path))
        return 1
    finally:
        if log_handler is not None:
            with contextlib.suppress(Exception):
                logging.getLogger("alchemix").removeHandler(log_handler)
            with contextlib.suppress(Exception):
                log_handler.flush()
            with contextlib.suppress(Exception):
                log_handler.close()


if __name__ == "__main__":
    raise SystemExit(main())
