"""Standard-library logging primitives, secret redaction, and rotation helpers.

This module is part of ``alchemix.platform`` and must import only Python
standard-library modules.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TypedDict

logger = logging.getLogger("alchemix.platform.logging_base")

APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"
MAX_LOG_FILES = 5
LOG_FILE_PREFIX = "alchemix_"
LOG_FILE_SUFFIX = ".log"
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
SESSION_LOG_PATH_ENV_VAR = "ALCHEMIX_LOG_PATH"

_TOKEN_QUERY_RE = re.compile(
    r"""(?i)((?<![a-z0-9])token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^&\s\r\n"',;)\]}])+)"""
)
_SESSION_HEADER_RE = re.compile(
    r"""(?i)(x-session-token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)
_AUTH_HEADER_RE = re.compile(
    r"""(?i)(authorization(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)


class WindowsSubprocessKwargs(TypedDict, total=False):
    """Extra keyword arguments passed to subprocess calls on Windows."""

    creationflags: int


def windows_subprocess_kwargs() -> WindowsSubprocessKwargs:
    """Hide console windows for child processes on Windows."""
    if sys.platform == "win32":
        return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0))}
    return {}


def redact_secrets(text: str) -> str:
    """Mask session tokens, query tokens, and Authorization headers in log text."""
    if not text:
        return text
    redacted = _TOKEN_QUERY_RE.sub(r"\1[REDACTED]", text)
    redacted = _SESSION_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    return redacted


def sanitize_log_line_text(text: str) -> str:
    """Escape CR/LF control characters so structured log events remain single-line."""
    return text.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


class SecretRedactingFilter(logging.Filter):
    """Logging filter that redacts secrets from formatted messages and tracebacks."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except (TypeError, ValueError):
            rendered = str(record.msg)
        redacted = redact_secrets(rendered)
        if redacted != rendered:
            record.msg = redacted
            record.args = None
        if isinstance(record.exc_text, str):
            record.exc_text = redact_secrets(record.exc_text)
        return True


class RedactingFormatter(logging.Formatter):
    """Formatter guaranteeing secret redaction across messages and tracebacks."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_secrets(super().format(record))


def prune_old_logs(logs_dir: Path, keep: int = MAX_LOG_FILES) -> int:
    """Delete oldest ``alchemix_*.log`` files so at most ``keep`` files remain."""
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


def next_log_path(logs_dir: Path) -> Path:
    """Generate a unique timestamped log file path inside ``logs_dir``."""
    directory = Path(logs_dir)
    stem = datetime.now().strftime(f"{LOG_FILE_PREFIX}%Y-%m-%d_%H-%M-%S_%f")
    candidate = directory / f"{stem}{LOG_FILE_SUFFIX}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}_{counter:03d}{LOG_FILE_SUFFIX}"
        counter += 1
    return candidate


def has_file_handler(log_path: Path, logger_name: str = "alchemix") -> bool:
    """Return True if ``logger_name`` already has a FileHandler targeting ``log_path``."""
    target = str(Path(log_path).resolve())
    target_logger = logging.getLogger(logger_name)
    for existing in target_logger.handlers:
        if isinstance(existing, logging.FileHandler):
            try:
                if str(Path(existing.baseFilename).resolve()) == target:
                    return True
            except OSError:
                continue
    return False


def attach_file_handler(
    log_path: Path,
    mode: str = "a",
    *,
    logger_names: Sequence[str] = ("alchemix",),
) -> logging.FileHandler:
    """Create and attach a UTF-8 redacting FileHandler to the given loggers."""
    target = Path(log_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(target, mode=mode, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(RedactingFormatter(LOG_FORMAT))
    handler.addFilter(SecretRedactingFilter())
    for name in logger_names:
        target_logger = logging.getLogger(name)
        if target_logger.level == logging.NOTSET or target_logger.level > logging.INFO:
            target_logger.setLevel(logging.INFO)
        target_logger.addHandler(handler)
    return handler


def detach_file_handler(
    handler: logging.FileHandler,
    *,
    logger_names: Sequence[str] = ("alchemix",),
) -> None:
    """Detach, flush, and close a FileHandler from the given loggers."""
    for name in logger_names:
        target_logger = logging.getLogger(name)
        target_logger.removeHandler(handler)
    with contextlib.suppress(OSError, ValueError):
        handler.flush()
    with contextlib.suppress(OSError, ValueError):
        handler.close()


def get_managed_config_dir() -> Path:
    """Return the OS-standard directory containing ``config.json``."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / APP_NAME_WIN_MAC
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / APP_NAME_LINUX


def get_managed_data_dir() -> Path:
    """Return the OS-standard managed data directory (``.venv``, ``models/``, ``logs/``)."""
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / APP_NAME_WIN_MAC
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / APP_NAME_LINUX


def is_diagnostic_logging_enabled(config_path: Path) -> bool:
    """Return whether diagnostic logging is enabled according to ``config.json``.

    Defaults to True when the config file does not exist or omits the setting.
    """
    cfg_path = Path(config_path)
    if not cfg_path.exists():
        return True
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning(
            "Could not read diagnostic logging flag from %s (%s); defaulting to enabled",
            cfg_path,
            exc,
        )
        return True
    return not (isinstance(raw, dict) and raw.get("enable_diagnostic_logs") is False)


__all__ = [
    "APP_NAME_LINUX",
    "APP_NAME_WIN_MAC",
    "LOG_FILE_PREFIX",
    "LOG_FILE_SUFFIX",
    "LOG_FORMAT",
    "MAX_LOG_FILES",
    "SESSION_LOG_PATH_ENV_VAR",
    "RedactingFormatter",
    "SecretRedactingFilter",
    "WindowsSubprocessKwargs",
    "attach_file_handler",
    "detach_file_handler",
    "get_managed_config_dir",
    "get_managed_data_dir",
    "has_file_handler",
    "is_diagnostic_logging_enabled",
    "next_log_path",
    "prune_old_logs",
    "redact_secrets",
    "sanitize_log_line_text",
    "windows_subprocess_kwargs",
]
