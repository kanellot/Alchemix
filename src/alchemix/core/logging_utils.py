"""Rotating plain-text diagnostic logs with strict secret redaction (SPEC-TECH §4.5)."""

from __future__ import annotations

import json
import logging
import platform
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from alchemix.core.config import get_data_dir

MAX_LOG_FILES = 5
LOG_FILE_PREFIX = "alchemix_"
LOG_FILE_SUFFIX = ".log"
MAX_CLIENT_ERROR_MESSAGE_LEN = 4096
MAX_CLIENT_ERROR_SOURCE_LEN = 512
MAX_CLIENT_ERROR_STACK_LEN = 8192

SUBPROCESS_LOGGER_NAMES: tuple[str, ...] = ("alchemix", "audio_separator", "separator")

_TOKEN_QUERY_RE = re.compile(
    r"""(?i)((?<![a-z0-9])token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^&\s\r\n"',;)\]}])+)"""
)
_SESSION_HEADER_RE = re.compile(
    r"""(?i)(x-session-token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)
_AUTH_HEADER_RE = re.compile(
    r"""(?i)(authorization(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def get_logs_dir(data_dir: Path | None = None) -> Path:
    """Return the managed directory for rotating diagnostic session logs."""
    base = Path(data_dir) if data_dir is not None else get_data_dir()
    return base / "logs"


def redact_secrets(text: str) -> str:
    """Mask session tokens, query tokens, and Authorization headers in log text."""
    if not text:
        return text
    redacted = _TOKEN_QUERY_RE.sub(r"\1[REDACTED]", text)
    redacted = _SESSION_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    return redacted


class _SecretRedactingFilter(logging.Filter):
    """Defense-in-depth logging filter that redacts secrets from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = redact_secrets(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = None
        except Exception:
            pass
        if isinstance(record.exc_text, str):
            record.exc_text = redact_secrets(record.exc_text)
        return True


class _RedactingFormatter(logging.Formatter):
    """Formatter guaranteeing secret redaction across messages and tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def prune_old_logs(logs_dir: Path, keep: int = MAX_LOG_FILES) -> int:
    """Delete oldest alchemix_*.log files so at most `keep` files remain."""
    directory = Path(logs_dir)
    if not directory.exists():
        return 0
    keep_count = max(0, int(keep))

    candidates: list[tuple[float, str, Path]] = []
    for entry in directory.iterdir():
        if not entry.is_file():
            continue
        if not (entry.name.startswith(LOG_FILE_PREFIX) and entry.name.endswith(LOG_FILE_SUFFIX)):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        candidates.append((mtime, entry.name, entry))

    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    removed = 0
    for _, _, old_path in candidates[keep_count:]:
        try:
            old_path.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def collect_runtime_diagnostics() -> dict[str, Any]:
    """Safely probe installed inference runtime versions and device availability."""
    info: dict[str, Any] = {
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
    }

    try:
        import torch  # type: ignore[import-not-found]

        cuda_available = False
        mps_available = False
        xpu_available = False
        try:
            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            pass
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

    try:
        import onnxruntime as ort  # type: ignore[import-not-found]

        providers: list[str] = []
        try:
            providers = list(ort.get_available_providers())
        except Exception:
            pass
        info["onnxruntime"] = {
            "installed": True,
            "version": getattr(ort, "__version__", "unknown"),
            "providers": providers,
        }
    except Exception:
        info["onnxruntime"] = {"installed": False}

    try:
        import openvino  # type: ignore[import-not-found]

        info["openvino"] = {
            "installed": True,
            "version": getattr(openvino, "__version__", "unknown"),
        }
    except Exception:
        info["openvino"] = {"installed": False}

    try:
        import mlx  # type: ignore[import-not-found]

        info["mlx"] = {
            "installed": True,
            "version": getattr(mlx, "__version__", "unknown"),
        }
    except Exception:
        info["mlx"] = {"installed": False}

    return info


def build_session_header(
    *,
    app_version: str = "0.1.0",
    active_backend: str | None = None,
    active_mode: str | None = None,
    installed_modes: list[str] | None = None,
    hardware_profile: Any = None,
    configured_backend: str | None = None,
    backend_source: str | None = None,
    backend_override: bool | None = None,
) -> dict[str, Any]:
    """Build a structured session header for diagnostic logs without crashing on probes."""
    hardware_info: dict[str, Any] = {}
    recommended_backend: str | None = None
    try:
        from alchemix.core.runtime_backend import get_cached_hardware_profile

        profile = hardware_profile if hardware_profile is not None else get_cached_hardware_profile()
        hardware_info = profile.to_dict()
        recommended_backend = hardware_info.get("recommended_backend")
    except Exception as exc:
        hardware_info = {"error": str(exc)}

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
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
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _sanitize_log_line_text(text: str) -> str:
    """Escape CR/LF control characters so structured log events remain single-line."""
    return text.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


class DiagnosticLogManager:
    """Manages rotating UTF-8 session logs with zero I/O when disabled."""

    def __init__(self, logs_dir: Path | None = None) -> None:
        self.logs_dir = Path(logs_dir) if logs_dir is not None else get_logs_dir()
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

    def _next_log_path(self) -> Path:
        stem = datetime.now().strftime(f"{LOG_FILE_PREFIX}%Y-%m-%d_%H-%M-%S_%f")
        candidate = self.logs_dir / f"{stem}{LOG_FILE_SUFFIX}"
        counter = 1
        while candidate.exists():
            candidate = self.logs_dir / f"{stem}_{counter:03d}{LOG_FILE_SUFFIX}"
            counter += 1
        return candidate

    def _close_unlocked(self) -> None:
        handler = self._handler
        self._handler = None
        self._log_path = None
        if handler is None:
            return
        logger = logging.getLogger("alchemix")
        try:
            logger.removeHandler(handler)
        except Exception:
            pass
        try:
            handler.flush()
        except Exception:
            pass
        try:
            handler.close()
        except Exception:
            pass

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

            self.logs_dir.mkdir(parents=True, exist_ok=True)
            prune_old_logs(self.logs_dir, keep=max(0, MAX_LOG_FILES - 1))
            log_path = self._next_log_path()

            handler = logging.FileHandler(log_path, encoding="utf-8")
            handler.setLevel(logging.INFO)
            handler.setFormatter(_RedactingFormatter(_LOG_FORMAT))
            handler.addFilter(_SecretRedactingFilter())

            logger = logging.getLogger("alchemix")
            if logger.level == logging.NOTSET or logger.level > logging.INFO:
                logger.setLevel(logging.INFO)
            logger.addHandler(handler)

            self._handler = handler
            self._log_path = log_path

            self._write_raw_line_unlocked("=== ALCHEMIX DIAGNOSTIC SESSION START ===")
            if session_header is not None:
                try:
                    header_json = json.dumps(session_header, ensure_ascii=False, indent=2, default=str)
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
            safe_category = _sanitize_log_line_text(str(category))
            safe_message = _sanitize_log_line_text(str(message))
            suffix = ""
            if fields:
                try:
                    suffix = " " + json.dumps(fields, ensure_ascii=False, default=str)
                except Exception:
                    suffix = f" {_sanitize_log_line_text(repr(fields))}"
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
        safe_message = _sanitize_log_line_text((message or "")[:MAX_CLIENT_ERROR_MESSAGE_LEN])
        safe_source = _sanitize_log_line_text((source or "")[:MAX_CLIENT_ERROR_SOURCE_LEN])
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
    target = Path(log_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(target, mode="a", encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(_RedactingFormatter(_LOG_FORMAT))
    handler.addFilter(_SecretRedactingFilter())

    for logger_name in SUBPROCESS_LOGGER_NAMES:
        logger = logging.getLogger(logger_name)
        if logger.level == logging.NOTSET or logger.level > logging.INFO:
            logger.setLevel(logging.INFO)
        logger.addHandler(handler)
    return handler


def detach_subprocess_file_handler(handler: logging.FileHandler | None) -> None:
    """Detach and close a subprocess FileHandler cleanly."""
    if handler is None:
        return
    for logger_name in SUBPROCESS_LOGGER_NAMES:
        logger = logging.getLogger(logger_name)
        try:
            logger.removeHandler(handler)
        except Exception:
            pass
    try:
        handler.flush()
    except Exception:
        pass
    try:
        handler.close()
    except Exception:
        pass


__all__ = [
    "LOG_FILE_PREFIX",
    "LOG_FILE_SUFFIX",
    "MAX_CLIENT_ERROR_MESSAGE_LEN",
    "MAX_CLIENT_ERROR_SOURCE_LEN",
    "MAX_CLIENT_ERROR_STACK_LEN",
    "MAX_LOG_FILES",
    "SUBPROCESS_LOGGER_NAMES",
    "DiagnosticLogManager",
    "attach_subprocess_file_handler",
    "build_session_header",
    "collect_runtime_diagnostics",
    "detach_subprocess_file_handler",
    "get_logs_dir",
    "prune_old_logs",
    "redact_secrets",
]
