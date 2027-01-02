"""Rotating plain-text diagnostic logs with strict secret redaction."""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import os
import platform
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alchemix.core.config import get_data_dir
from alchemix.platform.hardware import HardwareProfile
from alchemix.platform.logging_base import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    MAX_LOG_FILES,
    SESSION_LOG_PATH_ENV_VAR,
    attach_file_handler,
    detach_file_handler,
    next_log_path,
    prune_old_logs,
    redact_secrets,
    sanitize_log_line_text,
)

MAX_CLIENT_ERROR_MESSAGE_LEN = 4096
MAX_CLIENT_ERROR_SOURCE_LEN = 512
MAX_CLIENT_ERROR_STACK_LEN = 8192

SUBPROCESS_LOGGER_NAMES: tuple[str, ...] = ("alchemix", "audio_separator", "separator")

logger = logging.getLogger(__name__)


def get_logs_dir(data_dir: Path | None = None) -> Path:
    """Return the managed directory for rotating diagnostic session logs."""
    base = Path(data_dir) if data_dir is not None else get_data_dir()
    return base / "logs"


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


def collect_runtime_diagnostics() -> dict[str, Any]:
    """Safely probe installed inference runtime versions and device availability."""
    info: dict[str, Any] = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
    }

    try:
        torch: Any = importlib.import_module("torch")

        cuda_available = False
        mps_available = False
        xpu_available = False
        with contextlib.suppress(Exception):
            cuda_available = bool(torch.cuda.is_available())
        try:
            mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
            if mps_backend is not None:
                mps_available = bool(mps_backend.is_available())
        except Exception:
            pass
        try:
            xpu_mod = getattr(torch, "xpu", None)
            if xpu_mod is not None and hasattr(xpu_mod, "is_available"):
                xpu_available = bool(xpu_mod.is_available())
        except Exception:
            pass

        info["torch"] = {
            "installed": True,
            "version": getattr(torch, "__version__", "unknown"),
            "cuda_available": cuda_available,
            "mps_available": mps_available,
            "xpu_available": xpu_available,
        }
    except Exception:
        info["torch"] = {"installed": False}

    return info


def build_session_header(
    *,
    app_version: str = "0.1.0",
    active_backend: str | None = None,
    active_mode: str | None = None,
    installed_modes: list[str] | None = None,
    hardware_profile: HardwareProfile | None = None,
    configured_backend: str | None = None,
    backend_source: str | None = None,
    backend_override: bool | None = None,
) -> dict[str, Any]:
    """Build a structured session header for diagnostic logs without crashing on probes."""
    hardware_info: dict[str, Any] = {}
    recommended_backend: str | None = None
    try:
        from alchemix.core.runtime_backend import get_cached_hardware_profile

        profile = (
            hardware_profile if hardware_profile is not None else get_cached_hardware_profile()
        )
        hardware_info = profile.to_dict()
        recommended_backend = hardware_info.get("recommended_backend")
    except Exception as exc:
        hardware_info = {"error": str(exc)}

    return {
        "timestamp": datetime.now(UTC).isoformat(),
        "app_version": app_version,
        "os": platform.system(),
        "os_release": platform.release(),
        "arch": platform.machine(),
        "recommended_backend": recommended_backend,
        "active_backend": active_backend,
        "configured_backend": configured_backend,
        "backend_source": backend_source,
        "backend_override": backend_override,
        "active_mode": active_mode,
        "installed_modes": list(installed_modes) if installed_modes is not None else [],
        "hardware": hardware_info,
        "runtime": collect_runtime_diagnostics(),
    }


def _utc_timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class DiagnosticLogManager:
    """Manages rotating UTF-8 session logs with zero I/O when disabled."""

    def __init__(
        self,
        logs_dir: Path | None = None,
        *,
        existing_log_path: Path | None = None,
    ) -> None:
        self.logs_dir = Path(logs_dir) if logs_dir is not None else get_logs_dir()
        self._existing_log_path: Path | None = (
            Path(existing_log_path) if existing_log_path is not None else None
        )
        self._enabled = False
        self._log_path: Path | None = None
        self._handler: logging.FileHandler | None = None
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def log_path(self) -> Path | None:
        return self._log_path

    def _close_unlocked(self) -> None:
        handler = self._handler
        self._handler = None
        self._log_path = None
        if handler is None:
            return
        detach_file_handler(handler)

    def _write_raw_line_unlocked(self, line: str) -> None:
        handler = self._handler
        if handler is None or not self._enabled:
            return
        safe_line = redact_secrets(line)
        handler.acquire()
        try:
            if not self._enabled:
                return
            stream = handler.stream
            if stream is None or getattr(stream, "closed", False):
                try:
                    new_stream = handler._open()
                    if stream is None:
                        handler.setStream(new_stream)
                    else:
                        handler.stream = new_stream
                    stream = handler.stream
                except Exception:
                    return
                if stream is None or getattr(stream, "closed", False):
                    return
            try:
                stream.write(safe_line + "\n")
                stream.flush()
            except Exception:
                pass
        finally:
            handler.release()

    def configure(
        self,
        enabled: bool,
        *,
        session_header: dict[str, Any] | None = None,
    ) -> Path | None:
        """Enable or disable diagnostic logging immediately (zero I/O when False)."""
        with self._lock:
            if not enabled:
                self._enabled = False
                self._existing_log_path = None
                self._close_unlocked()
                return None

            self._enabled = True
            if self._handler is not None and self._log_path is not None:
                self._handler.acquire()
                try:
                    stream = self._handler.stream
                    if stream is None or getattr(stream, "closed", False):
                        try:
                            new_stream = self._handler._open()
                            if stream is None:
                                self._handler.setStream(new_stream)
                            else:
                                self._handler.stream = new_stream
                        except Exception:
                            pass
                finally:
                    self._handler.release()
                logger = logging.getLogger("alchemix")
                if logger.level == logging.NOTSET or logger.level > logging.INFO:
                    logger.setLevel(logging.INFO)
                if self._handler not in logger.handlers:
                    logger.addHandler(self._handler)
                return self._log_path

            if self._existing_log_path is not None:
                log_path = self._existing_log_path
                self._existing_log_path = None
            else:
                self.logs_dir.mkdir(parents=True, exist_ok=True)
                prune_old_logs(self.logs_dir, keep=max(0, MAX_LOG_FILES - 1))
                log_path = next_log_path(self.logs_dir)

            handler = attach_file_handler(log_path, mode="a")

            self._handler = handler
            self._log_path = log_path

            self._write_raw_line_unlocked("=== ALCHEMIX DIAGNOSTIC SESSION START ===")
            if session_header is not None:
                try:
                    header_json = json.dumps(
                        session_header, ensure_ascii=False, indent=2, default=str
                    )
                except Exception:
                    header_json = str(session_header)
                self._write_raw_line_unlocked(header_json)
            else:
                self._write_raw_line_unlocked(f"started_at={_utc_timestamp()}")
            self._write_raw_line_unlocked("=========================================")
            return log_path

    def log_event(self, category: str, message: str, **fields: Any) -> None:
        """Write a structured, redacted diagnostic event line if logging is enabled."""
        if not self._enabled:
            return
        with self._lock:
            if not self._enabled or self._handler is None:
                return
            safe_category = sanitize_log_line_text(str(category))
            safe_message = sanitize_log_line_text(str(message))
            suffix = ""
            if fields:
                try:
                    suffix = " " + json.dumps(fields, ensure_ascii=False, default=str)
                except Exception:
                    suffix = f" {sanitize_log_line_text(repr(fields))}"
            line = f"{_utc_timestamp()} [EVENT:{safe_category}] {safe_message}{suffix}"
            self._write_raw_line_unlocked(line)

    def log_api_request(
        self,
        method: str,
        path: str,
        status_code: int,
        duration_ms: float,
        *,
        query: str = "",
        error_code: str | None = None,
    ) -> None:
        """Log an API request summary with redacted query parameters."""
        if not self._enabled:
            return
        target = f"{path}?{query}" if query else path
        fields: dict[str, Any] = {
            "method": method,
            "path": redact_secrets(target),
            "status_code": int(status_code),
            "duration_ms": round(float(duration_ms), 2),
        }
        if error_code:
            fields["error_code"] = error_code
        self.log_event("api", f"{method} {redact_secrets(target)} -> {status_code}", **fields)

    def log_client_error(
        self,
        message: str,
        *,
        source: str = "",
        stack: str = "",
    ) -> None:
        """Log a bounded, redacted frontend error when diagnostic logging is enabled."""
        if not self._enabled:
            return
        safe_message = sanitize_log_line_text((message or "")[:MAX_CLIENT_ERROR_MESSAGE_LEN])
        safe_source = sanitize_log_line_text((source or "")[:MAX_CLIENT_ERROR_SOURCE_LEN])
        safe_stack = (stack or "")[:MAX_CLIENT_ERROR_STACK_LEN]
        fields: dict[str, Any] = {}
        if safe_source:
            fields["source"] = safe_source
        if safe_stack:
            fields["stack"] = safe_stack
        self.log_event("client_error", safe_message, **fields)

    def close(self) -> None:
        """Flush and close the active session log handler cleanly."""
        with self._lock:
            self._enabled = False
            self._close_unlocked()


def attach_subprocess_file_handler(log_path: str | None) -> logging.FileHandler | None:
    """Attach a redacting FileHandler inside a spawned worker subprocess."""
    if not log_path:
        return None
    return attach_file_handler(Path(log_path), mode="a", logger_names=SUBPROCESS_LOGGER_NAMES)


def detach_subprocess_file_handler(handler: logging.FileHandler | None) -> None:
    """Detach and close a subprocess FileHandler cleanly."""
    if handler is None:
        return
    detach_file_handler(handler, logger_names=SUBPROCESS_LOGGER_NAMES)


__all__ = [
    "LOG_FILE_PREFIX",
    "LOG_FILE_SUFFIX",
    "MAX_CLIENT_ERROR_MESSAGE_LEN",
    "MAX_CLIENT_ERROR_SOURCE_LEN",
    "MAX_CLIENT_ERROR_STACK_LEN",
    "MAX_LOG_FILES",
    "SESSION_LOG_PATH_ENV_VAR",
    "SUBPROCESS_LOGGER_NAMES",
    "DiagnosticLogManager",
    "attach_subprocess_file_handler",
    "build_session_header",
    "collect_runtime_diagnostics",
    "detach_subprocess_file_handler",
    "get_logs_dir",
    "prune_old_logs",
    "redact_secrets",
    "resolve_session_log_path",
]
