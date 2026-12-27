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

        logging.getLogger("audio_separator").info(
            "Starting separator Authorization: Bearer tok-sep-1"
        )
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
        assert isinstance(value, str) and value.strip(), (
            f"Missing {lang}: settings.diagnosticLogs.{key}"
        )


def test_settings_modal_contract() -> None:
    source = (FRONTEND_DIR / "ui" / "SettingsModal.ts").read_text(encoding="utf-8")
    assert 'role="switch"' in source
    assert "data-toggle-diagnostic-logs" in source
    assert "data-open-logs-folder" in source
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


# ---------------------------------------------------------------------------
# 5. E17.4 (B01): Real uvicorn & stream reopen regression
# ---------------------------------------------------------------------------


def _find_free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_b01_real_uvicorn_preserves_alchemix_logs_with_log_config_none(tmp_path: Path) -> None:
    import threading
    import time
    import urllib.request

    import uvicorn

    config_path = tmp_path / "config" / "config.json"
    models_dir = tmp_path / "data" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = tmp_path / "data" / "logs"

    diag = DiagnosticLogManager(logs_dir=logs_dir)
    log_path = diag.configure(True)
    assert log_path is not None

    state = AppState(
        session_token="b01-session-token",
        config_manager=ConfigManager(config_path=config_path),
        models_dir=models_dir,
        frontend_dist=tmp_path / "nonexistent-dist",
        diagnostic_logger=diag,
    )
    app = create_app(state)
    port = _find_free_port()

    uv_config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = uvicorn.Server(uv_config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5.0
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started, "uvicorn test server failed to start"

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/v1/system/config",
            headers={SESSION_TOKEN_HEADER: state.session_token},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(req, timeout=5.0) as resp:
            assert resp.status == 200

        logging.getLogger("alchemix.test").info("parent logger alive")
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        diag.close()

    text = log_path.read_text(encoding="utf-8")
    assert "[EVENT:api]" in text
    assert "parent logger alive" in text


def test_b01_stream_reopen_after_uvicorn_configure_logging_and_no_reopen_when_disabled(
    tmp_path: Path,
) -> None:
    import uvicorn

    logs_dir = tmp_path / "logs"
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        log_path = manager.configure(True)
        assert log_path is not None
        assert manager._handler is not None

        # Simulate uvicorn dictConfig resetting logging / closing stream.
        uvicorn.Config(lambda: None, log_level="warning").configure_logging()
        if manager._handler.stream is not None and not manager._handler.stream.closed:
            manager._handler.stream.close()

        manager.log_event("reopen", "reopened after close")
        text_after_reopen = log_path.read_text(encoding="utf-8")
        assert "reopened after close" in text_after_reopen

        # Once disabled, log_event must never reopen or write.
        assert manager.configure(False) is None
        assert manager.enabled is False
        assert manager._handler is None
        size_after_disable = log_path.stat().st_size

        manager.log_event("disabled", "must never be written")
        assert manager.log_path is None
        assert manager._handler is None
        assert log_path.stat().st_size == size_after_disable
        assert "must never be written" not in log_path.read_text(encoding="utf-8")
    finally:
        manager.close()


def test_app_py_passes_log_config_none_to_uvicorn_config() -> None:
    import ast

    app_path = REPO_ROOT / "src" / "alchemix" / "app.py"
    tree = ast.parse(app_path.read_text(encoding="utf-8"), filename=str(app_path))
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "Config"
                and isinstance(func.value, ast.Name)
                and func.value.id == "uvicorn"
            ):
                for kw in node.keywords:
                    if kw.arg == "log_config":
                        assert isinstance(kw.value, ast.Constant) and kw.value.value is None
                        found = True
    assert found, "app.py must call uvicorn.Config(..., log_config=None)"


# ---------------------------------------------------------------------------
# 6. E17.6 (C02): URL redaction in downloader & model routes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        ("https://user:secret@host/file", "https://host/file"),
        ("https://:@host/file", "https://host/file"),
        ("https://@host/file", "https://host/file"),
        (
            "https://example.com/file?X-Amz-Signature=abc&token=xyz#frag",
            "https://example.com/file",
        ),
        ("http://[::1]:8080/p?token=s", "http://[::1]:8080/p"),
        ("http://[invalid", "<invalid-url>"),
    ],
)
def test_safe_url_for_log_strips_sensitive_components(raw_url: str, expected: str) -> None:
    from alchemix.installer.downloader import _safe_url_for_log

    assert _safe_url_for_log(raw_url) == expected


def test_redact_urls_in_text_preserves_surrounding_text() -> None:
    from alchemix.installer.downloader import _redact_urls_in_text

    text = (
        "Failed fetching https://user:secret@example.com/a.ckpt?X-Amz-Signature=sig1&token=t1#f1 "
        "after 3 retries."
    )
    redacted = _redact_urls_in_text(text)
    assert redacted == "Failed fetching https://example.com/a.ckpt after 3 retries."
    for leaked in ("secret", "sig1", "t1", "f1"):
        assert leaked not in redacted


def _make_test_manifest(
    sources: tuple,
    *,
    sha256: str = "<placeholder>",
    size_bytes: int = 4,
):
    from alchemix.installer.manifest import (
        ModelEntry,
        ModelRequirements,
        ModelsManifest,
    )

    entry = ModelEntry(
        id="test-model",
        name="Test Model",
        license="MIT",
        gated=False,
        format="ckpt",
        sample_rate=44100,
        stems=("vocals", "instrumental"),
        engines=("pytorch",),
        size_bytes=size_bytes,
        sha256=sha256,
        requirements=ModelRequirements(
            vram_min_gb=0.0,
            vram_recommended_gb=0.0,
            ram_min_gb=2.0,
            unified_mem_min_gb=2.0,
        ),
        sources=sources,
    )
    mapping = {
        mode: {task: ("test-model",) for task in ("acapella", "instrumental", "stems")}
        for mode in ("light", "normal", "studio")
    }
    return ModelsManifest(
        manifest_version="1.0.0",
        spec_series="0.1",
        mode_task_mapping=mapping,
        models={"test-model": entry},
    )


def test_resilient_downloader_redacts_failing_mirror_url_and_logs_lifecycle(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import hashlib
    import threading

    from alchemix.core.errors import AssetUnreachableError
    from alchemix.installer.downloader import DownloadCancelledError, ResilientDownloader
    from alchemix.installer.manifest import ModelSource

    secret_url = (
        "https://user:secret@example.com/m.ckpt?X-Amz-Signature=sig123&token=tok999#frag123"
    )
    good_payload = b"ok-data"
    good_sha = hashlib.sha256(good_payload).hexdigest()
    bad_payload = b"bad-data"
    bad_sha = hashlib.sha256(bad_payload).hexdigest()

    # 1) Failing mirror URL raises AssetUnreachableError with zero secret leakage
    fail_manifest = _make_test_manifest(
        (ModelSource(type="url", filename="m.ckpt", url=secret_url),),
        sha256=good_sha,
        size_bytes=len(good_payload),
    )

    def _failing_fetch(model, source, part_path, cancel_event, on_chunk) -> None:
        raise AssetUnreachableError(f"boom fetching {source.url}")

    dl_fail = ResilientDownloader(
        fail_manifest,
        tmp_path / "models_fail",
        disk_free_fn=lambda _p: 10_000_000,
        fetch_fn=_failing_fetch,
    )
    with (
        caplog.at_level(logging.INFO, logger="alchemix.installer.downloader"),
        pytest.raises(AssetUnreachableError),
    ):
        dl_fail.download_mode("light", is_new_mode=True)

    fail_logs = caplog.text
    assert "Source unreachable" in fail_logs
    assert "https://example.com/m.ckpt" in fail_logs
    for leaked in ("secret", "sig123", "tok999", "frag123"):
        assert leaked not in fail_logs

    # 2) SHA-256 mismatch logs expected vs actual digest, then second source succeeds
    caplog.clear()
    retry_manifest = _make_test_manifest(
        (
            ModelSource(type="url", filename="m.ckpt", url="https://mirror1.example/m.ckpt"),
            ModelSource(type="url", filename="m.ckpt", url="https://mirror2.example/m.ckpt"),
        ),
        sha256=good_sha,
        size_bytes=len(good_payload),
    )
    attempts = {"count": 0}

    def _mismatch_then_ok(model, source, part_path, cancel_event, on_chunk) -> None:
        attempts["count"] += 1
        data = bad_payload if attempts["count"] == 1 else good_payload
        part_path.write_bytes(data)
        on_chunk(len(data))

    dl_retry = ResilientDownloader(
        retry_manifest,
        tmp_path / "models_retry",
        disk_free_fn=lambda _p: 10_000_000,
        fetch_fn=_mismatch_then_ok,
    )
    with caplog.at_level(logging.INFO, logger="alchemix.installer.downloader"):
        dl_retry.download_mode("light", is_new_mode=True)

    retry_logs = caplog.text
    assert "Download plan:" in retry_logs
    assert "SHA-256 mismatch" in retry_logs
    assert good_sha in retry_logs
    assert bad_sha in retry_logs
    assert "Download completed:" in retry_logs

    # 3) Cancel & rollback logged and removes new mode directory
    caplog.clear()
    cancel_event = threading.Event()

    def _cancel_fetch(model, source, part_path, ev, on_chunk) -> None:
        part_path.write_bytes(b"partial")
        ev.set()

    models_cancel = tmp_path / "models_cancel"
    dl_cancel = ResilientDownloader(
        retry_manifest,
        models_cancel,
        disk_free_fn=lambda _p: 10_000_000,
        fetch_fn=_cancel_fetch,
    )
    with (
        caplog.at_level(logging.INFO, logger="alchemix.installer.downloader"),
        pytest.raises(DownloadCancelledError),
    ):
        dl_cancel.download_mode("light", is_new_mode=True, cancel_event=cancel_event)

    cancel_logs = caplog.text
    assert "Download cancelled:" in cancel_logs
    assert "rolling back" in cancel_logs
    assert not (models_cancel / "light").exists()


def test_routes_models_worker_redacts_unexpected_exception_traceback(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import threading

    client, state = _make_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    emitted: list[tuple[str, dict]] = []
    done = threading.Event()

    def _capture_publish(event_name: str, payload: dict) -> None:
        emitted.append((event_name, payload))
        if event_name == "download.error":
            done.set()

    def _boom(*args, **kwargs) -> None:
        raise RuntimeError("boom https://user:pw@host/f?sig=topsecret#f1")

    with (
        patch.object(state.event_hub, "publish", side_effect=_capture_publish),
        patch.object(state.mode_manager, "install_mode", side_effect=_boom),
        caplog.at_level(logging.INFO, logger="alchemix.api.models"),
    ):
        resp = client.post("/api/v1/models/download", headers=headers, json={"mode": "light"})
        assert resp.status_code == 200
        assert done.wait(timeout=5.0), "download.error event was not emitted"

    error_events = [p for name, p in emitted if name == "download.error"]
    assert len(error_events) == 1
    assert "pw" not in error_events[0]["details"]["message"]
    assert "topsecret" not in error_events[0]["details"]["message"]
    assert "f1" not in error_events[0]["details"]["message"]

    log_text = caplog.text
    assert "RuntimeError" in log_text
    assert "https://host/f" in log_text
    for leaked in ("pw", "topsecret", "f1"):
        assert leaked not in log_text


# ---------------------------------------------------------------------------
# 7. E17.6 (C02): launcher/detect_hardware.py stdlib & logging
# ---------------------------------------------------------------------------


def test_launcher_modules_import_only_stdlib() -> None:
    import ast
    import sys

    allowed_roots = set(sys.stdlib_module_names) | {"launcher", "__future__"}
    for rel_path in ("launcher/detect_hardware.py", "launcher/bootstrap.py"):
        file_path = REPO_ROOT / rel_path
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in allowed_roots, (
                        f"{rel_path} imports non-stdlib module: {alias.name}"
                    )
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    continue
                module_name = node.module or ""
                top = module_name.split(".")[0]
                assert top in allowed_roots, f"{rel_path} imports non-stdlib module: {module_name}"


def test_detect_hardware_logs_warnings_and_summary_without_creating_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import importlib

    dh = importlib.import_module("launcher.detect_hardware")

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(dh, "_detect_os_name", lambda: "windows")
    monkeypatch.setattr(dh, "_detect_ram_total_gb", lambda _os_name: 16.0)

    def _fake_run_cmd(args, timeout=5.0):
        cmd_str = " ".join(args)
        if "Win32_VideoController" in cmd_str:
            return "{not-valid-json"
        return None

    monkeypatch.setattr(dh, "_run_cmd", _fake_run_cmd)

    with caplog.at_level(logging.INFO, logger="alchemix.launcher.detect_hardware"):
        profile = dh.detect_hardware()

    assert profile.recommended_backend == "cpu"
    text = caplog.text
    assert "Invalid JSON from Win32_VideoController probe" in text
    assert "recommended_backend=" in text
    assert "allowed_modes=" in text
    assert list(tmp_path.rglob("*")) == []


# ---------------------------------------------------------------------------
# 8. E17.6 (C02): launcher/bootstrap.py logging, rotation & zero I/O
# ---------------------------------------------------------------------------


def test_open_bootstrap_log_if_enabled_zero_io_when_disabled(tmp_path: Path) -> None:
    from launcher.bootstrap import open_bootstrap_log_if_enabled

    data_dir = tmp_path / "data"
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"enable_diagnostic_logs": False}), encoding="utf-8")

    handler = open_bootstrap_log_if_enabled(data_dir, config_path=config_path)
    assert handler is None
    assert not data_dir.exists()
    assert not (data_dir / "logs").exists()


def test_open_bootstrap_log_if_enabled_missing_or_null_rotates_max_5(tmp_path: Path) -> None:
    from launcher.bootstrap import LOG_FILE_PREFIX as BOOT_PREFIX
    from launcher.bootstrap import LOG_FILE_SUFFIX as BOOT_SUFFIX
    from launcher.bootstrap import MAX_LOG_FILES as BOOT_MAX
    from launcher.bootstrap import (
        _detach_file_handler,
        open_bootstrap_log_if_enabled,
    )

    data_dir = tmp_path / "data"
    config_path = tmp_path / "config.json"
    created: list[Path] = []
    for i in range(7):
        payload = {} if i % 2 == 0 else {"enable_diagnostic_logs": None}
        config_path.write_text(json.dumps(payload), encoding="utf-8")
        handler = open_bootstrap_log_if_enabled(data_dir, config_path=config_path)
        assert handler is not None
        try:
            created.append(Path(handler.baseFilename))
        finally:
            _detach_file_handler(handler)

    remaining = sorted((data_dir / "logs").glob(f"{BOOT_PREFIX}*{BOOT_SUFFIX}"))
    assert len(remaining) == BOOT_MAX == 5
    assert remaining == sorted(created[-BOOT_MAX:])
    assert not created[0].exists()
    assert not created[1].exists()


def test_bootstrap_environment_no_log_path_creates_zero_logs(tmp_path: Path) -> None:
    from launcher.bootstrap import bootstrap_environment
    from launcher.detect_hardware import HardwareProfile

    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    data_dir = tmp_path / "data"
    profile = HardwareProfile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0",
        cpu_cores_physical=8,
        ram_total_gb=16.0,
        gpus=(),
        selected_gpu=None,
        recommended_backend="cpu",
        allowed_modes=("light",),
        recommended_mode="light",
        warnings=(),
        mode_restrictions={},
    )

    result = bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=profile,
        command_runner=lambda _cmd, _cwd: 0,
        smoke_test=lambda _py, _backend: True,
        log_path=None,
    )
    assert result.backend == "cpu"
    assert list(tmp_path.rglob("*.log")) == []


def test_bootstrap_environment_logs_degradation_and_detaches_handler(tmp_path: Path) -> None:
    from launcher.bootstrap import bootstrap_environment
    from launcher.detect_hardware import HardwareProfile

    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    data_dir = tmp_path / "data"
    log_path = tmp_path / "boot.log"
    profile = HardwareProfile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0",
        cpu_cores_physical=8,
        ram_total_gb=16.0,
        gpus=(),
        selected_gpu=None,
        recommended_backend="cuda",
        allowed_modes=("light", "normal", "studio"),
        recommended_mode="normal",
        warnings=(),
        mode_restrictions={},
    )

    root_alchemix = logging.getLogger("alchemix")
    handlers_before = list(root_alchemix.handlers)

    result = bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=profile,
        command_runner=lambda _cmd, _cwd: 0,
        smoke_test=lambda _py, backend: backend == "cpu",
        log_path=log_path,
    )
    assert result.requested_backend == "cuda"
    assert result.backend == "cpu"
    assert result.degraded is True
    assert list(root_alchemix.handlers) == handlers_before

    text = log_path.read_text(encoding="utf-8")
    assert "Lockfile check:" in text
    assert "uv python install" in text
    assert "uv sync --frozen --no-default-groups --extra cuda" in text
    assert "degrading backend cuda -> cpu" in text
    assert "Bootstrap complete:" in text

    # Also verify handler is detached & closed when command_runner raises.
    err_log_path = tmp_path / "boot_err.log"

    def _raise_runner(_cmd, _cwd) -> int:
        raise RuntimeError("uv crashed")

    with pytest.raises(RuntimeError, match="uv crashed"):
        bootstrap_environment(
            project_dir=project_dir,
            data_dir=tmp_path / "data_err",
            profile=profile,
            command_runner=_raise_runner,
            smoke_test=lambda _py, _backend: True,
            log_path=err_log_path,
        )
    assert list(root_alchemix.handlers) == handlers_before
    assert "Lockfile check:" in err_log_path.read_text(encoding="utf-8")


def test_bootstrap_redact_secrets_and_smoke_test_crlf_escaping(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import subprocess

    from launcher.bootstrap import _default_smoke_test, _redact_secrets

    raw = "Authorization: Bearer tok-boot-1; ?token=tok-boot-2; X-Session-Token: tok-boot-3"
    redacted = _redact_secrets(raw)
    for leaked in ("tok-boot-1", "tok-boot-2", "tok-boot-3"):
        assert leaked not in redacted
    assert redacted.count("[REDACTED]") == 3

    fake_completed = subprocess.CompletedProcess(
        args=["python", "-c", "..."],
        returncode=1,
        stdout="line1\r\nFAKE_STDOUT Authorization: Bearer secret-out",
        stderr="err1\nFAKE_STDERR ?token=secret-err",
    )
    with (
        patch("launcher.bootstrap.subprocess.run", return_value=fake_completed),
        caplog.at_level(logging.WARNING, logger="alchemix.launcher.bootstrap"),
    ):
        assert _default_smoke_test(tmp_path / "python.exe", "cuda") is False

    text = caplog.text
    assert "line1\\nFAKE_STDOUT" in text
    assert "err1\\nFAKE_STDERR" in text
    assert "secret-out" not in text
    assert "secret-err" not in text
    assert "[REDACTED]" in text


# ---------------------------------------------------------------------------
# 9. E17.6 (C02): ModeManager logging
# ---------------------------------------------------------------------------


def test_mode_manager_logs_install_activate_and_delete(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import hashlib

    from alchemix.installer.downloader import ResilientDownloader
    from alchemix.installer.manager import ModeManager
    from alchemix.installer.manifest import ModelSource

    payload = b"model-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    manifest = _make_test_manifest(
        (ModelSource(type="url", filename="m.ckpt", url="https://example.com/m.ckpt"),),
        sha256=digest,
        size_bytes=len(payload),
    )

    def _ok_fetch(model, source, part_path, cancel_event, on_chunk) -> None:
        part_path.write_bytes(payload)
        on_chunk(len(payload))

    models_dir = tmp_path / "models"
    cfg_mgr = ConfigManager(config_path=tmp_path / "config.json")
    downloader = ResilientDownloader(
        manifest,
        models_dir,
        disk_free_fn=lambda _p: 10_000_000,
        fetch_fn=_ok_fetch,
    )
    manager = ModeManager(
        config_manager=cfg_mgr,
        manifest=manifest,
        models_dir=models_dir,
        downloader=downloader,
    )

    with caplog.at_level(logging.INFO, logger="alchemix.installer.manager"):
        manager.install_mode("light")
        manager.activate_mode("light")
        manager.delete_mode("light")

    text = caplog.text
    assert "Installing mode=light" in text
    assert "Mode installed: mode=light" in text
    assert "Mode activated:" in text
    assert "Deleting mode=light" in text
    assert "Mode deleted: mode=light" in text
