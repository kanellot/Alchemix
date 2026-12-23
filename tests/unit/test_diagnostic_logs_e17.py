"""Unit and contract tests for Epic E17: Rotating diagnostic logs & secret redaction."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from alchemix.api.server import SESSION_TOKEN_HEADER, AppState, create_app
from alchemix.core.config import AppConfig, ConfigManager
from alchemix.core.logging_utils import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    MAX_CLIENT_ERROR_MESSAGE_LEN,
    MAX_LOG_FILES,
    SUBPROCESS_LOGGER_NAMES,
    DiagnosticLogManager,
    attach_subprocess_file_handler,
    detach_subprocess_file_handler,
    redact_secrets,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend" / "src"


def _make_client(tmp_path: Path) -> tuple[TestClient, AppState]:
    config_path = tmp_path / "config" / "config.json"
    models_dir = tmp_path / "data" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = tmp_path / "data" / "logs"
    state = AppState(
        session_token="test-session-token-e17",
        config_manager=ConfigManager(config_path=config_path),
        models_dir=models_dir,
        frontend_dist=tmp_path / "nonexistent-dist",
        diagnostic_logger=DiagnosticLogManager(logs_dir=logs_dir),
    )
    app = create_app(state)
    return TestClient(app), state


# ---------------------------------------------------------------------------
# 1. core/logging_utils.py
# ---------------------------------------------------------------------------


def test_zero_io_when_disabled(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        assert manager.configure(False) is None
        assert manager.enabled is False
        assert manager.log_path is None

        manager.log_event("system", "should not write", key="value")
        manager.log_api_request("GET", "/api/v1/system/config", 200, 1.5, query="token=abc")
        manager.log_client_error("boom", source="app.ts:1:1", stack="Error: boom")

        assert not logs_dir.exists()
        assert list(tmp_path.rglob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == []
    finally:
        manager.close()


def test_zero_io_when_config_explicitly_disables_logs(tmp_path: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"enable_diagnostic_logs": False}),
        encoding="utf-8",
    )
    cfg = ConfigManager(config_path=config_path).load()
    assert cfg.enable_diagnostic_logs is False

    logs_dir = tmp_path / "logs"
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        assert manager.configure(cfg.enable_diagnostic_logs) is None
        assert manager.enabled is False
        assert manager.log_path is None

        manager.log_event("system", "should not write when explicitly disabled")
        manager.log_api_request("GET", "/api/v1/system/config", 200, 1.0)
        manager.log_client_error("err", source="app.ts:1:1")

        assert not logs_dir.exists()
        assert list(logs_dir.glob("*")) == []
        assert list(tmp_path.rglob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == []
    finally:
        manager.close()


def test_rotation_keeps_strictly_max_log_files_and_preserves_non_logs(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    sentinel = logs_dir / "notes.txt"
    sentinel.write_text("keep me", encoding="utf-8")

    manager = DiagnosticLogManager(logs_dir=logs_dir)
    created_paths: list[Path] = []
    try:
        for i in range(7):
            log_path = manager.configure(True, session_header={"session_index": i})
            assert log_path is not None
            manager.log_event("test", f"session {i}")
            created_paths.append(log_path)
            manager.close()

        remaining_logs = sorted(logs_dir.glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))
        assert len(remaining_logs) == MAX_LOG_FILES == 5

        expected_kept = sorted(created_paths[-MAX_LOG_FILES:])
        assert remaining_logs == expected_kept
        assert not created_paths[0].exists()
        assert not created_paths[1].exists()

        assert sentinel.exists()
        assert sentinel.read_text(encoding="utf-8") == "keep me"
    finally:
        manager.close()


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
def test_redact_secrets_formats_and_idempotency(raw: str, secret: str) -> None:
    once = redact_secrets(raw)
    assert secret not in once
    assert "[REDACTED]" in once
    assert redact_secrets(once) == once


def test_redact_secrets_preserves_tokenizer_and_token_count() -> None:
    sample = "Loaded tokenizer=bpe token_count=42 with ?token=supersecret99"
    redacted = redact_secrets(sample)
    assert "tokenizer=bpe" in redacted
    assert "token_count=42" in redacted
    assert "supersecret99" not in redacted
    assert "?token=[REDACTED]" in redacted


def test_log_client_error_escapes_crlf_injection(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        log_path = manager.configure(True)
        assert log_path is not None

        manager.log_client_error("bad\r\nFAKE LINE", source="a\nb")
        content = log_path.read_text(encoding="utf-8")

        header_end = "=========================================\n"
        assert header_end in content
        body = content.split(header_end, 1)[1]
        lines = body.splitlines()
        assert len(lines) == 1
        assert "bad\\nFAKE LINE" in lines[0]
        assert "a\\\\nb" in lines[0]
        assert "FAKE LINE" not in [ln.strip() for ln in lines]
    finally:
        manager.close()


def test_subprocess_file_handler_attach_redact_and_detach(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "worker.log"
    handler = attach_subprocess_file_handler(str(log_path))
    assert handler is not None

    try:
        for name in SUBPROCESS_LOGGER_NAMES:
            logger = logging.getLogger(name)
            assert handler in logger.handlers

        logging.getLogger("audio_separator").info("Starting separator Authorization: Bearer tok-sep-1")
        logging.getLogger("separator").info("Query ?token=tok-sep-2 loaded")
        logging.getLogger("alchemix").info('Header {"X-Session-Token": "tok-sep-3"}')
        handler.flush()
    finally:
        detach_subprocess_file_handler(handler)

    for name in SUBPROCESS_LOGGER_NAMES:
        logger = logging.getLogger(name)
        assert handler not in logger.handlers

    text = log_path.read_text(encoding="utf-8")
    assert "tok-sep-1" not in text
    assert "tok-sep-2" not in text
    assert "tok-sep-3" not in text
    assert text.count("[REDACTED]") >= 3


# ---------------------------------------------------------------------------
# 2. core/config.py
# ---------------------------------------------------------------------------


def test_app_config_backward_compat_and_persistence(tmp_path: Path) -> None:
    assert AppConfig().enable_diagnostic_logs is True

    config_path = tmp_path / "config.json"
    old_payload = {
        "schema_version": "0.1.0",
        "language": "es",
        "onboarding_completed": True,
        "active_backend": "cpu",
        "active_mode": None,
        "installed_modes": [],
        "output_dir": str(tmp_path / "out"),
        "ui_preferences": {"volume": 0.8, "window_width": 1200, "window_height": 800},
    }
    config_path.write_text(json.dumps(old_payload), encoding="utf-8")

    manager = ConfigManager(config_path=config_path)
    loaded = manager.load()
    assert loaded.enable_diagnostic_logs is True
    assert AppConfig.from_dict(old_payload).enable_diagnostic_logs is True

    null_payload = {**old_payload, "enable_diagnostic_logs": None}
    assert AppConfig.from_dict(null_payload).enable_diagnostic_logs is True

    false_payload = {**old_payload, "enable_diagnostic_logs": False}
    assert AppConfig.from_dict(false_payload).enable_diagnostic_logs is False

    disabled = manager.update(enable_diagnostic_logs=False)
    assert disabled.enable_diagnostic_logs is False
    assert manager.load().enable_diagnostic_logs is False

    updated_other = manager.update(language="en")
    assert updated_other.language == "en"
    assert updated_other.enable_diagnostic_logs is False
    assert manager.load().enable_diagnostic_logs is False

    updated = manager.update(enable_diagnostic_logs=True)
    assert updated.enable_diagnostic_logs is True

    reloaded = manager.load()
    assert reloaded.enable_diagnostic_logs is True


# ---------------------------------------------------------------------------
# 3. API (server.py + routes_system.py)
# ---------------------------------------------------------------------------


def test_api_runtime_toggle_creates_and_stops_session_log(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    logger = state.diagnostic_logger
    assert logger is not None

    try:
        assert logger.enabled is False
        assert not logger.logs_dir.exists()

        resp_on = client.patch(
            "/api/v1/system/config",
            headers=headers,
            json={"enable_diagnostic_logs": True},
        )
        assert resp_on.status_code == 200
        assert resp_on.json()["enable_diagnostic_logs"] is True
        assert logger.enabled is True
        assert logger.log_path is not None
        assert logger.log_path.exists()

        log_path = logger.log_path
        header_text = log_path.read_text(encoding="utf-8")
        assert "=== ALCHEMIX DIAGNOSTIC SESSION START ===" in header_text

        resp_off = client.patch(
            "/api/v1/system/config",
            headers=headers,
            json={"enable_diagnostic_logs": False},
        )
        assert resp_off.status_code == 200
        assert resp_off.json()["enable_diagnostic_logs"] is False
        assert logger.enabled is False
        assert logger.log_path is None

        size_after_off = log_path.stat().st_size
        resp_get = client.get("/api/v1/system/config", headers=headers)
        assert resp_get.status_code == 200
        assert log_path.stat().st_size == size_after_off
    finally:
        logger.close()


def test_api_middleware_logs_401_and_redacts_query_token(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    logger = state.diagnostic_logger
    assert logger is not None

    try:
        log_path = logger.configure(True)
        assert log_path is not None

        resp = client.get("/api/v1/system/config?token=my-secret-query-token")
        assert resp.status_code == 401

        text = log_path.read_text(encoding="utf-8")
        assert "401" in text
        assert "ERR_UNAUTHORIZED" in text
        assert "my-secret-query-token" not in text
        assert "[REDACTED]" in text
    finally:
        logger.close()


def test_logs_endpoints_auth_bounds_and_redacted_logging(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    logger = state.diagnostic_logger
    assert logger is not None

    try:
        # Auth required on both endpoints
        assert client.post("/api/v1/system/logs/open-folder").status_code == 401
        assert (
            client.post("/api/v1/system/logs/client-error", json={"message": "err"}).status_code
            == 401
        )

        # Open folder succeeds when mocked
        with patch("alchemix.api.routes_system._open_folder_in_os") as mock_open:
            resp_open = client.post("/api/v1/system/logs/open-folder", headers=headers)
            assert resp_open.status_code == 200
            body = resp_open.json()
            assert body["ok"] is True
            assert body["path"] == str(logger.logs_dir)
            mock_open.assert_called_once_with(logger.logs_dir)

        # Oversized message rejected with 422
        oversized = "x" * (MAX_CLIENT_ERROR_MESSAGE_LEN + 1)
        resp_too_big = client.post(
            "/api/v1/system/logs/client-error",
            headers=headers,
            json={"message": oversized},
        )
        assert resp_too_big.status_code == 422

        # Redacted client error logged when enabled
        log_path = logger.configure(True)
        assert log_path is not None
        resp_err = client.post(
            "/api/v1/system/logs/client-error",
            headers=headers,
            json={
                "message": "Fetch failed Authorization: Bearer secret-fe-token",
                "source": "main.ts:10:5",
                "stack": "Error: boom\n  at foo (http://127.0.0.1/?token=stack-secret)",
            },
        )
        assert resp_err.status_code == 200
        assert resp_err.json() == {"ok": True}

        text = log_path.read_text(encoding="utf-8")
        assert "client_error" in text
        assert "secret-fe-token" not in text
        assert "stack-secret" not in text
        assert "[REDACTED]" in text
    finally:
        logger.close()


# ---------------------------------------------------------------------------
# 4. Frontend contracts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["cat", "es", "en"])
def test_i18n_diagnostic_logs_keys_present_and_non_empty(lang: str) -> None:
    i18n_path = FRONTEND_DIR / "i18n" / f"{lang}.json"
    data = json.loads(i18n_path.read_text(encoding="utf-8"))
    section = data.get("settings", {}).get("diagnosticLogs")
    assert isinstance(section, dict)

    required_keys = ("label", "help", "toggleOn", "toggleOff", "openFolder")
    for key in required_keys:
        value = section.get(key)
        assert isinstance(value, str) and value.strip(), f"Missing {lang}: settings.diagnosticLogs.{key}"


def test_settings_modal_contract() -> None:
    source = (FRONTEND_DIR / "ui" / "SettingsModal.ts").read_text(encoding="utf-8")
    assert 'role="switch"' in source
    assert 'data-toggle-diagnostic-logs' in source
    assert 'data-open-logs-folder' in source
    assert "props.config.enable_diagnostic_logs ?? true" in source
    assert "enable_diagnostic_logs: draftDiagnosticLogs" in source

    # Verify toggle click handler updates in-place without rebuilding innerHTML
    handler_start = source.index('logsToggleBtn?.addEventListener("click"')
    handler_block = source[handler_start : handler_start + 500]
    assert "innerHTML" not in handler_block
    assert 'setAttribute("aria-checked"' in handler_block
    assert "logsToggleLabel.textContent" in handler_block


def test_main_ts_client_error_forwarding_contract() -> None:
    source = (FRONTEND_DIR / "main.ts").read_text(encoding="utf-8")
    assert "state.config?.enable_diagnostic_logs" in source
    assert "isForwardingClientError" in source
    assert "lastClientErrorSig" in source
    assert "lastClientErrorAt" in source
    assert "api\n    .logClientError(" in source or "api.logClientError(" in source
    assert 'window.addEventListener("error"' in source
    assert 'window.addEventListener("unhandledrejection"' in source


def test_client_ts_exposes_log_endpoints() -> None:
    source = (FRONTEND_DIR / "api" / "client.ts").read_text(encoding="utf-8")
    assert "openLogsFolder()" in source
    assert '"/api/v1/system/logs/open-folder"' in source
    assert "logClientError(" in source
    assert '"/api/v1/system/logs/client-error"' in source
