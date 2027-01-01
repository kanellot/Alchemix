"""Unit tests for stdlib logging primitives, secret redaction, rotation, and subprocess flags."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path

import pytest

from alchemix.platform.logging_base import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    MAX_LOG_FILES,
    RedactingFormatter,
    SecretRedactingFilter,
    attach_file_handler,
    detach_file_handler,
    get_managed_config_dir,
    get_managed_data_dir,
    has_file_handler,
    is_diagnostic_logging_enabled,
    next_log_path,
    prune_old_logs,
    redact_secrets,
    sanitize_log_line_text,
    windows_subprocess_kwargs,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("raw", "secret"),
    [
        ("X-Session-Token: abc", "abc"),
        ('{"X-Session-Token": "abc"}', "abc"),
        ("{'X-Session-Token': 'abc'}", "abc"),
        (r"{\"X-Session-Token\": \"abc\"}", "abc"),
        ("Authorization: Bearer xyz", "xyz"),
        ("GET /ws/events?token=secret123 HTTP/1.1", "secret123"),
    ],
)
def test_redact_secrets_masks_tokens_and_is_idempotent(raw: str, secret: str) -> None:
    once = redact_secrets(raw)

    assert secret not in once
    assert "[REDACTED]" in once
    assert redact_secrets(once) == once


def test_redact_secrets_preserves_non_secret_token_words_and_empty_string() -> None:
    sample = "Loaded tokenizer=bpe token_count=42 with ?token=supersecret99"

    assert redact_secrets("") == ""
    redacted = redact_secrets(sample)
    assert "tokenizer=bpe" in redacted
    assert "token_count=42" in redacted
    assert "supersecret99" not in redacted
    assert "?token=[REDACTED]" in redacted


def test_sanitize_log_line_text_escapes_crlf_sequences() -> None:
    raw = "line1\r\nline2\rline3\nline4"

    sanitized = sanitize_log_line_text(raw)

    assert sanitized == r"line1\nline2\nline3\nline4"


def test_secret_redacting_filter_and_formatter_scrub_messages_and_tracebacks() -> None:
    log_filter = SecretRedactingFilter()
    record = logging.LogRecord(
        name="alchemix.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed Authorization: Bearer %s",
        args=("secret-arg-1",),
        exc_info=None,
    )
    record.exc_text = "Traceback token=secret-tb-2"

    allowed = log_filter.filter(record)
    formatter = RedactingFormatter("%(levelname)s: %(message)s")
    formatted = formatter.format(record)

    assert allowed is True
    assert "secret-arg-1" not in formatted
    assert "secret-tb-2" not in formatted
    assert formatted.count("[REDACTED]") >= 2


def test_prune_old_logs_keeps_max_log_files_and_preserves_other_files(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    sentinel = logs_dir / "notes.txt"
    sentinel.write_text("keep", encoding="utf-8")
    other_log = logs_dir / "external.log"
    other_log.write_text("keep", encoding="utf-8")
    created: list[Path] = []
    for index in range(MAX_LOG_FILES + 2):
        path = logs_dir / f"{LOG_FILE_PREFIX}2027-01-01_00-00-0{index}_000000{LOG_FILE_SUFFIX}"
        path.write_text(f"entry {index}", encoding="utf-8")
        created.append(path)

    removed = prune_old_logs(logs_dir, keep=MAX_LOG_FILES)

    remaining = sorted(logs_dir.glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))
    assert removed == 2
    assert len(remaining) == MAX_LOG_FILES
    assert remaining == created[-MAX_LOG_FILES:]
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert other_log.read_text(encoding="utf-8") == "keep"


def test_prune_old_logs_missing_dir_returns_zero(tmp_path: Path) -> None:
    assert prune_old_logs(tmp_path / "does_not_exist") == 0


def test_next_log_path_uses_prefix_and_suffix(logs_dir: Path) -> None:
    candidate = next_log_path(logs_dir)

    assert candidate.parent == logs_dir
    assert candidate.name.startswith(LOG_FILE_PREFIX)
    assert candidate.name.endswith(LOG_FILE_SUFFIX)


def test_attach_has_and_detach_file_handler_lifecycle(logs_dir: Path) -> None:
    log_path = logs_dir / f"{LOG_FILE_PREFIX}lifecycle{LOG_FILE_SUFFIX}"
    logger_name = "alchemix.test.logging_base_lifecycle"
    target_logger = logging.getLogger(logger_name)

    handler = attach_file_handler(log_path, mode="a", logger_names=(logger_name,))
    try:
        assert has_file_handler(log_path, logger_name=logger_name) is True
        target_logger.info("Request ?token=my-secret-value")
        handler.flush()
    finally:
        detach_file_handler(handler, logger_names=(logger_name,))

    assert has_file_handler(log_path, logger_name=logger_name) is False
    assert handler.stream is None or handler.stream.closed
    content = log_path.read_text(encoding="utf-8")
    assert "my-secret-value" not in content
    assert "[REDACTED]" in content


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (None, True),
        ({}, True),
        ({"enable_diagnostic_logs": None}, True),
        ({"enable_diagnostic_logs": True}, True),
        ({"enable_diagnostic_logs": False}, False),
    ],
)
def test_is_diagnostic_logging_enabled_config_states(
    tmp_path: Path,
    payload: dict[str, object] | None,
    expected: bool,
) -> None:
    cfg_path = tmp_path / "config.json"
    if payload is not None:
        cfg_path.write_text(json.dumps(payload), encoding="utf-8")

    assert is_diagnostic_logging_enabled(cfg_path) is expected


def test_is_diagnostic_logging_enabled_defaults_true_on_corrupt_json(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    cfg_path = tmp_path / "config.json"
    cfg_path.write_text("{corrupt", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="alchemix.platform.logging_base"):
        enabled = is_diagnostic_logging_enabled(cfg_path)

    assert enabled is True
    assert "Could not read diagnostic logging flag" in caplog.text


@pytest.mark.parametrize(
    ("platform_name", "expect_flag"),
    [
        ("win32", True),
        ("linux", False),
        ("darwin", False),
    ],
)
def test_windows_subprocess_kwargs(
    platform_name: str,
    expect_flag: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", platform_name)

    kwargs = windows_subprocess_kwargs()

    if expect_flag:
        assert kwargs == {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0))}
    else:
        assert kwargs == {}


def test_managed_config_and_data_dirs_match_os_conventions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    appdata = tmp_path / "roaming"
    local_appdata = tmp_path / "local"
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))
    assert get_managed_config_dir() == appdata / "Alchemix"
    assert get_managed_data_dir() == local_appdata / "Alchemix"

    xdg_cfg = tmp_path / "xdg_cfg"
    xdg_data = tmp_path / "xdg_data"
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_cfg))
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_data))
    assert get_managed_config_dir() == xdg_cfg / "alchemix"
    assert get_managed_data_dir() == xdg_data / "alchemix"

    monkeypatch.setattr(sys, "platform", "darwin")
    mac_expected = Path.home() / "Library" / "Application Support" / "Alchemix"
    assert get_managed_config_dir() == mac_expected
    assert get_managed_data_dir() == mac_expected
