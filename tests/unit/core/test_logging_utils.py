"""Unit and API tests for session diagnostic logging, reuse, redaction, and endpoints."""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import socket
import threading
import urllib.request
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import uvicorn
from fastapi.testclient import TestClient

from alchemix.api.server import SESSION_TOKEN_HEADER, AppState, create_app
from alchemix.core.config import AppConfig, ConfigManager
from alchemix.core.errors import AssetUnreachableError
from alchemix.core.logging_utils import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    MAX_CLIENT_ERROR_MESSAGE_LEN,
    MAX_LOG_FILES,
    SESSION_LOG_PATH_ENV_VAR,
    SUBPROCESS_LOGGER_NAMES,
    DiagnosticLogManager,
    attach_subprocess_file_handler,
    build_session_header,
    detach_subprocess_file_handler,
    resolve_session_log_path,
)
from alchemix.installer.downloader import (
    DownloadCancelledError,
    ResilientDownloader,
    _redact_urls_in_text,
    _safe_url_for_log,
)
from alchemix.installer.manager import ModeManager
from alchemix.installer.manifest import (
    ModelEntry,
    ModelRequirements,
    ModelsManifest,
    ModelSource,
)
from alchemix.platform.hardware import HardwareProfile


def _make_api_client(tmp_path: Path) -> tuple[TestClient, AppState]:
    config_path = tmp_path / "config" / "config.json"
    models_dir = tmp_path / "data" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = tmp_path / "data" / "logs"
    state = AppState(
        session_token="test-session-token-logs",
        config_manager=ConfigManager(config_path=config_path),
        models_dir=models_dir,
        frontend_dist=tmp_path / "nonexistent-dist",
        diagnostic_logger=DiagnosticLogManager(logs_dir=logs_dir),
    )
    return TestClient(create_app(state)), state


@pytest.mark.unit
def test_zero_io_when_disabled(logs_dir: Path, tmp_path: Path) -> None:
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


@pytest.mark.unit
def test_zero_io_when_config_disables_logs(tmp_path: Path, logs_dir: Path) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"enable_diagnostic_logs": False}), encoding="utf-8")
    cfg = ConfigManager(config_path=config_path).load()
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        assert cfg.enable_diagnostic_logs is False
        assert manager.configure(cfg.enable_diagnostic_logs) is None

        manager.log_event("system", "disabled event")

        assert not logs_dir.exists()
        assert list(tmp_path.rglob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == []
    finally:
        manager.close()


@pytest.mark.unit
def test_standalone_rotation_keeps_max_log_files_and_preserves_other_files(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    sentinel = logs_dir / "notes.txt"
    sentinel.write_text("keep me", encoding="utf-8")
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    created_paths: list[Path] = []
    try:
        for index in range(MAX_LOG_FILES + 2):
            log_path = manager.configure(True, session_header={"session_index": index})
            assert log_path is not None
            manager.log_event("test", f"session {index}")
            created_paths.append(log_path)
            manager.close()

        remaining_logs = sorted(logs_dir.glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))
        assert len(remaining_logs) == MAX_LOG_FILES == 5
        assert remaining_logs == sorted(created_paths[-MAX_LOG_FILES:])
        assert sentinel.read_text(encoding="utf-8") == "keep me"
    finally:
        manager.close()


@pytest.mark.unit
def test_reuses_existing_log_path_in_append_mode_without_double_pruning(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    existing_logs: list[Path] = []
    for index in range(MAX_LOG_FILES + 2):
        path = logs_dir / f"{LOG_FILE_PREFIX}2027-01-01_00-00-0{index}_000000{LOG_FILE_SUFFIX}"
        path.write_text(f"existing-{index}\n", encoding="utf-8")
        existing_logs.append(path)
    session_log = existing_logs[-1]
    session_log.write_text("launcher start line\n", encoding="utf-8")

    manager = DiagnosticLogManager(logs_dir=logs_dir, existing_log_path=session_log)
    try:
        returned_path = manager.configure(True, session_header={"stage": "app"})
        manager.log_event("startup", "app continued in same file")

        assert returned_path == session_log
        assert manager.log_path == session_log
        assert len(list(logs_dir.glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))) == len(
            existing_logs
        )
        content = session_log.read_text(encoding="utf-8")
        assert "launcher start line" in content
        assert "=== ALCHEMIX DIAGNOSTIC SESSION START ===" in content
        assert "app continued in same file" in content
    finally:
        manager.close()


@pytest.mark.unit
def test_existing_log_path_is_consumed_once_on_toggle_off_and_on(logs_dir: Path) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    initial_log = logs_dir / f"{LOG_FILE_PREFIX}2027-01-01_01-00-00_000000{LOG_FILE_SUFFIX}"
    initial_log.write_text("launcher\n", encoding="utf-8")

    manager = DiagnosticLogManager(logs_dir=logs_dir, existing_log_path=initial_log)
    try:
        first_path = manager.configure(True)
        manager.configure(False)
        second_path = manager.configure(True)

        assert first_path == initial_log
        assert second_path is not None
        assert second_path != initial_log
        assert second_path.exists()
    finally:
        manager.close()


@pytest.mark.unit
def test_log_client_error_escapes_crlf_injection_and_redacts(logs_dir: Path) -> None:
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        log_path = manager.configure(True)
        assert log_path is not None

        manager.log_client_error("bad\r\nFAKE LINE Authorization: Bearer tok1", source="a\nb")
        content = log_path.read_text(encoding="utf-8")

        header_end = "=========================================\n"
        body = content.split(header_end, 1)[1]
        lines = body.splitlines()
        assert len(lines) == 1
        assert "bad\\nFAKE LINE" in lines[0]
        assert "tok1" not in lines[0]
        assert "[REDACTED]" in lines[0]
        assert "FAKE LINE" not in [ln.strip() for ln in lines]
    finally:
        manager.close()


@pytest.mark.unit
def test_stream_reopens_when_enabled_and_stays_closed_when_disabled(logs_dir: Path) -> None:
    manager = DiagnosticLogManager(logs_dir=logs_dir)
    try:
        log_path = manager.configure(True)
        assert log_path is not None
        assert manager._handler is not None
        if manager._handler.stream is not None and not manager._handler.stream.closed:
            manager._handler.stream.close()

        manager.log_event("reopen", "reopened after external close")
        assert "reopened after external close" in log_path.read_text(encoding="utf-8")

        assert manager.configure(False) is None
        size_after_disable = log_path.stat().st_size
        manager.log_event("disabled", "must not appear")
        assert log_path.stat().st_size == size_after_disable
        assert "must not appear" not in log_path.read_text(encoding="utf-8")
    finally:
        manager.close()


@pytest.mark.unit
def test_subprocess_file_handler_attach_redact_and_detach(logs_dir: Path) -> None:
    log_path = logs_dir / f"{LOG_FILE_PREFIX}worker{LOG_FILE_SUFFIX}"
    assert attach_subprocess_file_handler(None) is None
    assert attach_subprocess_file_handler("") is None

    handler = attach_subprocess_file_handler(str(log_path))
    assert handler is not None
    try:
        for name in SUBPROCESS_LOGGER_NAMES:
            assert handler in logging.getLogger(name).handlers
        logging.getLogger("audio_separator").info("Authorization: Bearer tok-sep-1")
        logging.getLogger("separator").info("Query ?token=tok-sep-2")
        logging.getLogger("alchemix").info('{"X-Session-Token": "tok-sep-3"}')
        handler.flush()
    finally:
        detach_subprocess_file_handler(handler)

    for name in SUBPROCESS_LOGGER_NAMES:
        assert handler not in logging.getLogger(name).handlers
    text = log_path.read_text(encoding="utf-8")
    for leaked in ("tok-sep-1", "tok-sep-2", "tok-sep-3"):
        assert leaked not in text
    assert text.count("[REDACTED]") >= 3


@pytest.mark.unit
def test_build_session_header_reuses_passed_hardware_profile(
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_cached() -> HardwareProfile:
        raise AssertionError("Should reuse passed hardware_profile")

    monkeypatch.setattr("alchemix.core.runtime_backend.get_cached_hardware_profile", fail_cached)

    header = build_session_header(
        active_backend="cpu",
        active_mode="light",
        installed_modes=["light"],
        hardware_profile=sample_hardware_profile,
        configured_backend="cuda",
        backend_source="override",
        backend_override=True,
    )

    assert header["active_backend"] == "cpu"
    assert header["configured_backend"] == "cuda"
    assert header["backend_source"] == "override"
    assert header["backend_override"] is True
    assert header["recommended_backend"] == "cuda"
    assert header["hardware"]["recommended_backend"] == "cuda"


@pytest.mark.unit
def test_resolve_session_log_path_returns_resolved_path_when_valid(
    logs_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    valid_path = logs_dir / f"{LOG_FILE_PREFIX}2027-01-01_12-00-00_000000{LOG_FILE_SUFFIX}"
    monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, str(valid_path))

    result = resolve_session_log_path(logs_dir)

    assert result == valid_path.resolve()


@pytest.mark.unit
@pytest.mark.parametrize("raw_value", [None, "", "   "], ids=["unset", "empty", "whitespace"])
def test_resolve_session_log_path_returns_none_when_missing_or_empty(
    logs_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw_value: str | None,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    if raw_value is None:
        monkeypatch.delenv(SESSION_LOG_PATH_ENV_VAR, raising=False)
    else:
        monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, raw_value)

    result = resolve_session_log_path(logs_dir)

    assert result is None


@pytest.mark.unit
@pytest.mark.parametrize("use_traversal", [False, True], ids=["outside", "traversal"])
def test_resolve_session_log_path_rejects_outside_logs_dir(
    logs_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    use_traversal: bool,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    candidate = (
        logs_dir / ".." / f"{LOG_FILE_PREFIX}escape{LOG_FILE_SUFFIX}"
        if use_traversal
        else tmp_path / f"{LOG_FILE_PREFIX}outside{LOG_FILE_SUFFIX}"
    )
    monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, str(candidate))

    result = resolve_session_log_path(logs_dir)

    assert result is None


@pytest.mark.unit
def test_resolve_session_log_path_rejects_directory(
    logs_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    dir_as_log = logs_dir / f"{LOG_FILE_PREFIX}dir{LOG_FILE_SUFFIX}"
    dir_as_log.mkdir()
    monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, str(dir_as_log))

    result = resolve_session_log_path(logs_dir)

    assert result is None


@pytest.mark.unit
@pytest.mark.parametrize(
    "filename",
    [
        "arbitrary.txt",
        f"other_prefix_2027-01-01_12-00-00_000000{LOG_FILE_SUFFIX}",
        f"{LOG_FILE_PREFIX}2027-01-01_12-00-00_000000.txt",
    ],
    ids=["arbitrary", "invalid_prefix", "invalid_suffix"],
)
def test_resolve_session_log_path_rejects_invalid_filename(
    logs_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    filename: str,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    candidate = logs_dir / filename
    monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, str(candidate))

    result = resolve_session_log_path(logs_dir)

    assert result is None


@pytest.mark.unit
def test_resolve_session_log_path_rejects_symlink(
    logs_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logs_dir.mkdir(parents=True, exist_ok=True)
    valid_path = logs_dir / f"{LOG_FILE_PREFIX}2027-01-01_12-00-00_000000{LOG_FILE_SUFFIX}"
    monkeypatch.setenv(SESSION_LOG_PATH_ENV_VAR, str(valid_path))
    monkeypatch.setattr(Path, "is_symlink", lambda self_path: self_path == valid_path)

    result = resolve_session_log_path(logs_dir)

    assert result is None


@pytest.mark.unit
def test_app_config_diagnostic_logs_default_and_persistence(tmp_path: Path) -> None:
    assert AppConfig().enable_diagnostic_logs is True
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"enable_diagnostic_logs": None, "language": "es"}),
        encoding="utf-8",
    )
    manager = ConfigManager(config_path=config_path)

    assert manager.load().enable_diagnostic_logs is True
    assert manager.update(enable_diagnostic_logs=False).enable_diagnostic_logs is False
    assert manager.update(language="en").enable_diagnostic_logs is False
    assert manager.update(enable_diagnostic_logs=True).enable_diagnostic_logs is True


@pytest.mark.integration
def test_api_runtime_toggle_starts_and_stops_session_log(tmp_path: Path) -> None:
    client, state = _make_api_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    diag = state.diagnostic_logger
    assert diag is not None
    try:
        resp_on = client.patch(
            "/api/v1/system/config",
            headers=headers,
            json={"enable_diagnostic_logs": True},
        )
        assert resp_on.status_code == 200
        assert diag.log_path is not None and diag.log_path.exists()
        log_path = diag.log_path
        assert "=== ALCHEMIX DIAGNOSTIC SESSION START ===" in log_path.read_text(encoding="utf-8")

        resp_off = client.patch(
            "/api/v1/system/config",
            headers=headers,
            json={"enable_diagnostic_logs": False},
        )
        assert resp_off.status_code == 200
        assert diag.enabled is False
        assert diag.log_path is None
        size_after_off = log_path.stat().st_size

        client.get("/api/v1/system/config", headers=headers)
        assert log_path.stat().st_size == size_after_off
    finally:
        diag.close()


@pytest.mark.integration
def test_api_middleware_logs_401_and_redacts_query_token(tmp_path: Path) -> None:
    client, state = _make_api_client(tmp_path)
    diag = state.diagnostic_logger
    assert diag is not None
    try:
        log_path = diag.configure(True)
        assert log_path is not None

        resp = client.get("/api/v1/system/config?token=my-secret-query-token")

        assert resp.status_code == 401
        text = log_path.read_text(encoding="utf-8")
        assert "401" in text
        assert "ERR_UNAUTHORIZED" in text
        assert "my-secret-query-token" not in text
        assert "[REDACTED]" in text
    finally:
        diag.close()


@pytest.mark.integration
def test_logs_endpoints_auth_bounds_and_redacted_client_error(tmp_path: Path) -> None:
    client, state = _make_api_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    diag = state.diagnostic_logger
    assert diag is not None
    try:
        assert client.post("/api/v1/system/logs/open-folder").status_code == 401
        assert (
            client.post("/api/v1/system/logs/client-error", json={"message": "err"}).status_code
            == 401
        )

        with patch("alchemix.api.routes_system._open_folder_in_os") as mock_open:
            resp_open = client.post("/api/v1/system/logs/open-folder", headers=headers)
            assert resp_open.status_code == 200
            assert resp_open.json() == {"ok": True, "path": str(diag.logs_dir)}
            mock_open.assert_called_once_with(diag.logs_dir)

        oversized = "x" * (MAX_CLIENT_ERROR_MESSAGE_LEN + 1)
        resp_too_big = client.post(
            "/api/v1/system/logs/client-error",
            headers=headers,
            json={"message": oversized},
        )
        assert resp_too_big.status_code == 422

        log_path = diag.configure(True)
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
        diag.close()


@pytest.mark.unit
def test_app_passes_log_config_none_to_uvicorn_config(repo_root: Path) -> None:
    app_path = repo_root / "src" / "alchemix" / "app.py"
    tree = ast.parse(app_path.read_text(encoding="utf-8"), filename=str(app_path))

    found = False
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "Config"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "uvicorn"
        ):
            for kw in node.keywords:
                if kw.arg == "log_config":
                    assert isinstance(kw.value, ast.Constant) and kw.value.value is None
                    found = True

    assert found is True


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _make_url_test_manifest(
    sources: tuple[ModelSource, ...],
    *,
    sha256: str,
    size_bytes: int,
) -> ModelsManifest:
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


@pytest.mark.integration
def test_real_uvicorn_preserves_alchemix_logs_with_log_config_none(tmp_path: Path) -> None:
    config_path = tmp_path / "config" / "config.json"
    models_dir = tmp_path / "data" / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = tmp_path / "data" / "logs"
    diag = DiagnosticLogManager(logs_dir=logs_dir)
    log_path = diag.configure(True)
    assert log_path is not None

    state = AppState(
        session_token="uvicorn-session-token",
        config_manager=ConfigManager(config_path=config_path),
        models_dir=models_dir,
        frontend_dist=tmp_path / "nonexistent-dist",
        diagnostic_logger=diag,
    )
    app = create_app(state)
    port = _find_free_port()
    started_event = threading.Event()

    class _SignalingServer(uvicorn.Server):
        async def startup(self, sockets: list[socket.socket] | None = None) -> None:
            await super().startup(sockets=sockets)
            if self.started:
                started_event.set()

    uv_config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
    )
    server = _SignalingServer(uv_config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        assert started_event.wait(timeout=5.0), "uvicorn test server failed to start"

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


@pytest.mark.unit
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
    assert _safe_url_for_log(raw_url) == expected


@pytest.mark.unit
def test_redact_urls_in_text_preserves_surrounding_text() -> None:
    text = (
        "Failed fetching https://user:secret@example.com/a.ckpt?X-Amz-Signature=sig1&token=t1#f1 "
        "after 3 retries."
    )

    redacted = _redact_urls_in_text(text)

    assert redacted == "Failed fetching https://example.com/a.ckpt after 3 retries."
    for leaked in ("secret", "sig1", "t1", "f1"):
        assert leaked not in redacted


@pytest.mark.unit
def test_resilient_downloader_redacts_failing_mirror_url_and_logs_lifecycle(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret_url = (
        "https://user:secret@example.com/m.ckpt?X-Amz-Signature=sig123&token=tok999#frag123"
    )
    good_payload = b"ok-data"
    good_sha = hashlib.sha256(good_payload).hexdigest()
    bad_payload = b"bad-data"
    bad_sha = hashlib.sha256(bad_payload).hexdigest()

    fail_manifest = _make_url_test_manifest(
        (ModelSource(type="url", filename="m.ckpt", url=secret_url),),
        sha256=good_sha,
        size_bytes=len(good_payload),
    )

    def _failing_fetch(
        _model: ModelEntry,
        source: ModelSource,
        _part_path: Path,
        _cancel_event: threading.Event,
        _on_chunk: Any,
    ) -> None:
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

    assert "Source unreachable" in caplog.text
    assert "https://example.com/m.ckpt" in caplog.text
    for leaked in ("secret", "sig123", "tok999", "frag123"):
        assert leaked not in caplog.text

    caplog.clear()
    retry_manifest = _make_url_test_manifest(
        (
            ModelSource(type="url", filename="m.ckpt", url="https://mirror1.example/m.ckpt"),
            ModelSource(type="url", filename="m.ckpt", url="https://mirror2.example/m.ckpt"),
        ),
        sha256=good_sha,
        size_bytes=len(good_payload),
    )
    attempts = {"count": 0}

    def _mismatch_then_ok(
        _model: ModelEntry,
        _source: ModelSource,
        part_path: Path,
        _cancel_event: threading.Event,
        on_chunk: Any,
    ) -> None:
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

    assert "Download plan:" in caplog.text
    assert "SHA-256 mismatch" in caplog.text
    assert good_sha in caplog.text
    assert bad_sha in caplog.text
    assert "Download completed:" in caplog.text

    caplog.clear()
    cancel_event = threading.Event()

    def _cancel_fetch(
        _model: ModelEntry,
        _source: ModelSource,
        part_path: Path,
        ev: threading.Event,
        _on_chunk: Any,
    ) -> None:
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

    assert "Download cancelled:" in caplog.text
    assert "rolling back" in caplog.text
    assert not (models_cancel / "light").exists()


@pytest.mark.integration
def test_routes_models_worker_redacts_unexpected_exception_traceback(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client, state = _make_api_client(tmp_path)
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    emitted: list[tuple[str, dict[str, Any]]] = []
    done = threading.Event()

    def _capture_publish(event_name: str, payload: dict[str, Any]) -> None:
        emitted.append((event_name, payload))
        if event_name == "download.error":
            done.set()

    def _boom(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("boom https://user:pw@host/f?sig=topsecret#f1")

    with (
        patch.object(state.event_hub, "publish", side_effect=_capture_publish),
        patch.object(state.mode_manager, "install_mode", side_effect=_boom),
        caplog.at_level(logging.INFO, logger="alchemix.api.models"),
    ):
        resp = client.post("/api/v1/models/download", headers=headers, json={"mode": "light"})
        assert resp.status_code == 200
        assert done.wait(timeout=5.0), "download.error event was not emitted"

    error_events = [payload for name, payload in emitted if name == "download.error"]
    assert len(error_events) == 1
    msg = error_events[0]["details"]["message"]
    assert "pw" not in msg
    assert "topsecret" not in msg
    assert "f1" not in msg
    assert "RuntimeError" in caplog.text
    assert "https://host/f" in caplog.text
    for leaked in ("pw", "topsecret", "f1"):
        assert leaked not in caplog.text


@pytest.mark.unit
def test_mode_manager_logs_install_activate_and_delete(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = b"model-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    manifest = _make_url_test_manifest(
        (ModelSource(type="url", filename="m.ckpt", url="https://example.com/m.ckpt"),),
        sha256=digest,
        size_bytes=len(payload),
    )

    def _ok_fetch(
        _model: ModelEntry,
        _source: ModelSource,
        part_path: Path,
        _cancel_event: threading.Event,
        on_chunk: Any,
    ) -> None:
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

    assert "Installing mode=light" in caplog.text
    assert "Mode installed: mode=light" in caplog.text
    assert "Mode activated:" in caplog.text
    assert "Deleting mode=light" in caplog.text
    assert "Mode deleted: mode=light" in caplog.text
