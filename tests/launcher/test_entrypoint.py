"""Tests for launcher entrypoint: payload sync, env propagation, single log, and recovery."""

from __future__ import annotations

import logging
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from alchemix.core.logging_utils import (
    DiagnosticLogManager,
    attach_subprocess_file_handler,
    detach_subprocess_file_handler,
)
from alchemix.platform.hardware import HARDWARE_PROFILE_ENV_VAR, HardwareProfile
from alchemix.platform.logging_base import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    SESSION_LOG_PATH_ENV_VAR,
)
from launcher import bootstrap, entrypoint

pytestmark = pytest.mark.unit


class _NoopStatusWindow:
    def __init__(self, initial_message: str = "") -> None:
        self.initial_message = initial_message
        self.messages: list[str] = []

    def __enter__(self) -> _NoopStatusWindow:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def update(self, message: str) -> None:
        self.messages.append(message)


def _patch_entrypoint_common(
    monkeypatch: pytest.MonkeyPatch,
    *,
    data_dir: Path,
    payload_dir: Path,
    log_handler: logging.FileHandler | None,
    fatal_messages: list[str],
) -> None:
    monkeypatch.setattr(entrypoint, "get_managed_data_dir", lambda: data_dir)
    monkeypatch.setattr(entrypoint, "resolve_payload_dir", lambda: payload_dir)
    monkeypatch.setattr(entrypoint, "sync_payload_to_dir", lambda _src, _dst: data_dir / "app")
    monkeypatch.setattr(
        entrypoint,
        "open_bootstrap_log_if_enabled",
        lambda _data_dir, config_path=None: log_handler,
    )
    monkeypatch.setattr(entrypoint, "find_uv_executable", lambda search_dirs=None: "uv.exe")
    monkeypatch.setattr(entrypoint, "BootstrapStatusWindow", _NoopStatusWindow)
    monkeypatch.setattr(entrypoint, "_show_fatal_error", fatal_messages.append)


def _make_result(
    data_dir: Path,
    *,
    hardware_profile: HardwareProfile | None = None,
    backend: str | None = None,
    synced: bool = False,
) -> bootstrap.BootstrapResult:
    return bootstrap.BootstrapResult(
        venv_dir=data_dir / ".venv",
        python_path=data_dir / ".venv" / "python.exe",
        backend=backend,  # type: ignore[arg-type]
        requested_backend=backend,  # type: ignore[arg-type]
        synced=synced,
        degraded=False,
        lock_hash="abc123",
        hardware_profile=hardware_profile,
    )


# ---------------------------------------------------------------------------
# Payload sync
# ---------------------------------------------------------------------------


def test_sync_payload_to_dir_preserves_user_data(tmp_path: Path) -> None:
    payload_dir = tmp_path / "payload"
    app_dir = tmp_path / "app"
    (payload_dir / "src" / "alchemix").mkdir(parents=True)
    (payload_dir / "src" / "alchemix" / "__init__.py").write_text("v2", encoding="utf-8")
    (payload_dir / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (payload_dir / "models").mkdir(parents=True)
    (payload_dir / "models" / "bad.ckpt").write_bytes(b"overwrite-attempt")
    (payload_dir / "config.json").write_text('{"language":"en"}', encoding="utf-8")
    (payload_dir / ".venv").mkdir(parents=True)
    (payload_dir / ".venv" / "marker").write_text("bad-venv", encoding="utf-8")
    (payload_dir / "uv").mkdir(parents=True)
    (payload_dir / "uv" / "marker").write_text("bad-uv", encoding="utf-8")

    (app_dir / "models" / "light").mkdir(parents=True)
    user_model = app_dir / "models" / "light" / "weights.ckpt"
    user_model.write_bytes(b"user-weights")
    user_cfg = app_dir / "config.json"
    user_cfg.write_text('{"language":"cat"}', encoding="utf-8")
    (app_dir / ".venv").mkdir(parents=True)
    user_venv = app_dir / ".venv" / "marker"
    user_venv.write_text("user-venv", encoding="utf-8")
    (app_dir / "uv").mkdir(parents=True)
    user_uv = app_dir / "uv" / "marker"
    user_uv.write_text("user-uv", encoding="utf-8")

    entrypoint.sync_payload_to_dir(payload_dir, app_dir)

    assert (app_dir / "src" / "alchemix" / "__init__.py").read_text(encoding="utf-8") == "v2"
    assert (app_dir / "pyproject.toml").read_text(encoding="utf-8") == "[project]\n"
    assert not (app_dir / "models" / "bad.ckpt").exists()
    assert user_model.read_bytes() == b"user-weights"
    assert user_cfg.read_text(encoding="utf-8") == '{"language":"cat"}'
    assert user_venv.read_text(encoding="utf-8") == "user-venv"
    assert user_uv.read_text(encoding="utf-8") == "user-uv"


def test_sync_payload_to_dir_handles_read_only_files(tmp_path: Path) -> None:
    payload_dir = tmp_path / "payload"
    app_dir = tmp_path / "app"
    payload_dir.mkdir()
    app_dir.mkdir()
    src_file = payload_dir / "uv.lock"
    src_file.write_text("new-lock", encoding="utf-8")
    src_file.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    dst_file = app_dir / "uv.lock"
    dst_file.write_text("old-lock", encoding="utf-8")
    dst_file.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
    try:
        entrypoint.sync_payload_to_dir(payload_dir, app_dir)

        assert dst_file.read_text(encoding="utf-8") == "new-lock"
        assert bool(dst_file.stat().st_mode & stat.S_IWUSR)
    finally:
        for path in (src_file, dst_file):
            if path.exists():
                path.chmod(stat.S_IWUSR | stat.S_IRUSR)


def test_sync_payload_to_dir_skips_self_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    sentinel = app_dir / "keep.txt"
    sentinel.write_text("ok", encoding="utf-8")
    copied = False

    def fail_copy(_src: object, _dst: object) -> str:
        nonlocal copied
        copied = True
        raise AssertionError("Should not copy when source and destination match")

    monkeypatch.setattr(entrypoint.shutil, "copy2", fail_copy)

    result = entrypoint.sync_payload_to_dir(app_dir, app_dir)

    assert result == app_dir.resolve()
    assert copied is False
    assert sentinel.read_text(encoding="utf-8") == "ok"


# ---------------------------------------------------------------------------
# Environment propagation & early-exit predicate
# ---------------------------------------------------------------------------


def test_build_app_env_sets_and_clears_log_and_hardware_vars(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
) -> None:
    log_path = tmp_path / "logs" / "alchemix_session.log"
    base_env = {
        "PATH": "/usr/bin",
        SESSION_LOG_PATH_ENV_VAR: "stale.log",
        HARDWARE_PROFILE_ENV_VAR: "{stale}",
    }

    with_values = entrypoint.build_app_env(
        base_env,
        _make_result(tmp_path, hardware_profile=sample_hardware_profile),
        log_path,
    )
    without_values = entrypoint.build_app_env(base_env, _make_result(tmp_path), None)

    assert with_values[SESSION_LOG_PATH_ENV_VAR] == str(log_path)
    assert (
        HardwareProfile.from_json(with_values[HARDWARE_PROFILE_ENV_VAR]) == sample_hardware_profile
    )
    assert SESSION_LOG_PATH_ENV_VAR not in without_values
    assert HARDWARE_PROFILE_ENV_VAR not in without_values
    assert without_values["PATH"] == "/usr/bin"


@pytest.mark.parametrize(
    ("exit_code", "elapsed_sec", "expected"),
    [
        (0, 0.1, False),
        (1, 0.0, True),
        (1, entrypoint.EARLY_EXIT_RECOVERY_THRESHOLD_SEC - 0.01, True),
        (1, entrypoint.EARLY_EXIT_RECOVERY_THRESHOLD_SEC, False),
        (1, entrypoint.EARLY_EXIT_RECOVERY_THRESHOLD_SEC + 10.0, False),
    ],
)
def test_is_early_startup_failure(exit_code: int, elapsed_sec: float, expected: bool) -> None:
    assert entrypoint.is_early_startup_failure(exit_code, elapsed_sec) is expected


# ---------------------------------------------------------------------------
# Single session log across process 0 -> process 1 -> process 2
# ---------------------------------------------------------------------------


def test_single_session_log_closes_handler_before_app_launch_and_spans_all_processes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    logs_dir = data_dir / "logs"
    handler = bootstrap.open_bootstrap_log_if_enabled(
        data_dir, config_path=data_dir / "config.json"
    )
    assert handler is not None
    log_path = Path(handler.baseFilename)
    logging.getLogger("alchemix.launcher").info("process-0-start")
    fatal_messages: list[str] = []
    captured_envs: list[dict[str, str]] = []
    captured_kwargs: list[dict[str, object]] = []
    _patch_entrypoint_common(
        monkeypatch,
        data_dir=data_dir,
        payload_dir=tmp_path / "payload",
        log_handler=handler,
        fatal_messages=fatal_messages,
    )
    monkeypatch.setattr(
        entrypoint,
        "bootstrap_environment",
        lambda **_kw: _make_result(data_dir),
    )

    def fake_run(_cmd: list[str], **kwargs: object) -> SimpleNamespace:
        assert handler.stream is None or handler.stream.closed
        env = dict(kwargs["env"])  # type: ignore[arg-type]
        captured_envs.append(env)
        captured_kwargs.append(dict(kwargs))
        inherited = Path(env[SESSION_LOG_PATH_ENV_VAR])
        diag = DiagnosticLogManager(logs_dir=logs_dir, existing_log_path=inherited)
        diag.configure(True, session_header={"process": 1})
        diag.log_event("startup", "process-1-ready")
        worker_handler = attach_subprocess_file_handler(str(inherited))
        assert worker_handler is not None
        logging.getLogger("audio_separator").info("process-2-inference")
        detach_subprocess_file_handler(worker_handler)
        diag.close()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(entrypoint.subprocess, "run", fake_run)

    rc = entrypoint.main()

    assert rc == 0
    assert fatal_messages == []
    assert len(captured_envs) == 1
    assert captured_envs[0][SESSION_LOG_PATH_ENV_VAR] == str(log_path)
    if sys.platform == "win32":
        assert captured_kwargs[0].get("creationflags") == subprocess.CREATE_NO_WINDOW
    all_logs = list(logs_dir.glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))
    assert all_logs == [log_path]
    content = log_path.read_text(encoding="utf-8")
    assert "process-0-start" in content
    assert "process-1-ready" in content
    assert "process-2-inference" in content


# ---------------------------------------------------------------------------
# Reactive recovery (max 1 retry)
# ---------------------------------------------------------------------------


def test_early_failure_recreates_venv_once_and_succeeds_on_retry(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    handler = bootstrap.open_bootstrap_log_if_enabled(
        data_dir, config_path=data_dir / "config.json"
    )
    assert handler is not None
    log_path = Path(handler.baseFilename)
    fatal_messages: list[str] = []
    bootstrap_calls: list[bool] = []
    launch_envs: list[dict[str, str]] = []
    _patch_entrypoint_common(
        monkeypatch,
        data_dir=data_dir,
        payload_dir=tmp_path / "payload",
        log_handler=handler,
        fatal_messages=fatal_messages,
    )

    def fake_bootstrap(**kwargs: object) -> bootstrap.BootstrapResult:
        force = bool(kwargs.get("force_recreate", False))
        bootstrap_calls.append(force)
        if force:
            return _make_result(data_dir, hardware_profile=sample_hardware_profile, synced=True)
        return _make_result(data_dir)

    outcomes = iter([1, 0])
    monotonic_ticks = iter([10.0, 11.0, 20.0, 22.0])

    def fake_run(_cmd: list[str], **kwargs: object) -> SimpleNamespace:
        assert handler.stream is None or handler.stream.closed
        launch_envs.append(dict(kwargs["env"]))  # type: ignore[arg-type]
        return SimpleNamespace(returncode=next(outcomes))

    monkeypatch.setattr(entrypoint, "bootstrap_environment", fake_bootstrap)
    monkeypatch.setattr(entrypoint.subprocess, "run", fake_run)
    monkeypatch.setattr(entrypoint.time, "monotonic", lambda: next(monotonic_ticks))

    rc = entrypoint.main()

    assert rc == 0
    assert bootstrap_calls == [False, True]
    assert len(launch_envs) == 2
    assert HARDWARE_PROFILE_ENV_VAR not in launch_envs[0]
    assert (
        HardwareProfile.from_json(launch_envs[1][HARDWARE_PROFILE_ENV_VAR])
        == sample_hardware_profile
    )
    assert fatal_messages == []
    assert list((data_dir / "logs").glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == [log_path]
    assert "recreating .venv once" in log_path.read_text(encoding="utf-8")


def test_early_failure_stops_after_second_failure_and_shows_fatal_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    handler = bootstrap.open_bootstrap_log_if_enabled(
        data_dir, config_path=data_dir / "config.json"
    )
    assert handler is not None
    log_path = Path(handler.baseFilename)
    fatal_messages: list[str] = []
    bootstrap_calls: list[bool] = []
    launch_count = 0
    _patch_entrypoint_common(
        monkeypatch,
        data_dir=data_dir,
        payload_dir=tmp_path / "payload",
        log_handler=handler,
        fatal_messages=fatal_messages,
    )

    def fake_bootstrap(**kwargs: object) -> bootstrap.BootstrapResult:
        bootstrap_calls.append(bool(kwargs.get("force_recreate", False)))
        return _make_result(data_dir)

    def fake_run(_cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        nonlocal launch_count
        launch_count += 1
        return SimpleNamespace(returncode=7)

    monotonic_ticks = iter([10.0, 11.0, 20.0, 21.0])
    monkeypatch.setattr(entrypoint, "bootstrap_environment", fake_bootstrap)
    monkeypatch.setattr(entrypoint.subprocess, "run", fake_run)
    monkeypatch.setattr(entrypoint.time, "monotonic", lambda: next(monotonic_ticks))

    rc = entrypoint.main()

    assert rc == 7
    assert bootstrap_calls == [False, True]
    assert launch_count == 2
    assert len(fatal_messages) == 1
    assert "7" in fatal_messages[0]
    assert str(log_path) in fatal_messages[0]
    assert list((data_dir / "logs").glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == [log_path]
    assert "failed again after environment recreation" in log_path.read_text(encoding="utf-8")
    assert handler.stream is None or handler.stream.closed


def test_early_failure_with_broken_recreation_does_not_relaunch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    handler = bootstrap.open_bootstrap_log_if_enabled(
        data_dir, config_path=data_dir / "config.json"
    )
    assert handler is not None
    log_path = Path(handler.baseFilename)
    fatal_messages: list[str] = []
    bootstrap_calls: list[bool] = []
    launch_count = 0
    _patch_entrypoint_common(
        monkeypatch,
        data_dir=data_dir,
        payload_dir=tmp_path / "payload",
        log_handler=handler,
        fatal_messages=fatal_messages,
    )

    def fake_bootstrap(**kwargs: object) -> bootstrap.BootstrapResult:
        force = bool(kwargs.get("force_recreate", False))
        bootstrap_calls.append(force)
        if force:
            raise RuntimeError("recreate exploded")
        return _make_result(data_dir)

    def fake_run(_cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        nonlocal launch_count
        launch_count += 1
        return SimpleNamespace(returncode=5)

    monotonic_ticks = iter([10.0, 11.0])
    monkeypatch.setattr(entrypoint, "bootstrap_environment", fake_bootstrap)
    monkeypatch.setattr(entrypoint.subprocess, "run", fake_run)
    monkeypatch.setattr(entrypoint.time, "monotonic", lambda: next(monotonic_ticks))

    rc = entrypoint.main()

    assert rc == 1
    assert bootstrap_calls == [False, True]
    assert launch_count == 1
    assert len(fatal_messages) == 1
    assert "recreate exploded" in fatal_messages[0]
    assert str(log_path) in fatal_messages[0]


def test_late_failure_skips_venv_recreation_and_reports_logs_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    fatal_messages: list[str] = []
    bootstrap_calls: list[bool] = []
    _patch_entrypoint_common(
        monkeypatch,
        data_dir=data_dir,
        payload_dir=tmp_path / "payload",
        log_handler=None,
        fatal_messages=fatal_messages,
    )

    def fake_bootstrap(**kwargs: object) -> bootstrap.BootstrapResult:
        bootstrap_calls.append(bool(kwargs.get("force_recreate", False)))
        return _make_result(data_dir)

    monotonic_ticks = iter([10.0, 10.0 + entrypoint.EARLY_EXIT_RECOVERY_THRESHOLD_SEC + 5.0])
    monkeypatch.setattr(entrypoint, "bootstrap_environment", fake_bootstrap)
    monkeypatch.setattr(
        entrypoint.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=3),
    )
    monkeypatch.setattr(entrypoint.time, "monotonic", lambda: next(monotonic_ticks))

    rc = entrypoint.main()

    assert rc == 3
    assert bootstrap_calls == [False]
    assert len(fatal_messages) == 1
    assert "3" in fatal_messages[0]
    assert "Diagnostic logs are disabled." in fatal_messages[0]


@pytest.mark.parametrize(
    ("platform_name", "cfg_env", "data_env"),
    [
        ("win32", "APPDATA", "LOCALAPPDATA"),
        ("linux", "XDG_CONFIG_HOME", "XDG_DATA_HOME"),
    ],
)
def test_main_respects_disabled_logs_in_separate_config_dir_zero_io(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform_name: str,
    cfg_env: str,
    data_env: str,
) -> None:
    app_folder = "Alchemix" if platform_name == "win32" else "alchemix"
    cfg_base = tmp_path / "cfg_base"
    data_base = tmp_path / "data_base"
    config_dir = cfg_base / app_folder
    data_dir = data_base / app_folder
    config_dir.mkdir(parents=True)
    data_dir.mkdir(parents=True)
    (config_dir / "config.json").write_text(
        '{"enable_diagnostic_logs": false}',
        encoding="utf-8",
    )
    (data_dir / "config.json").write_text(
        '{"enable_diagnostic_logs": true}',
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "platform", platform_name)
    monkeypatch.setenv(cfg_env, str(cfg_base))
    monkeypatch.setenv(data_env, str(data_base))
    monkeypatch.setattr(entrypoint, "resolve_payload_dir", lambda: tmp_path / "payload")
    monkeypatch.setattr(entrypoint, "sync_payload_to_dir", lambda _src, _dst: data_dir / "app")
    monkeypatch.setattr(entrypoint, "find_uv_executable", lambda search_dirs=None: "uv.exe")
    monkeypatch.setattr(entrypoint, "BootstrapStatusWindow", _NoopStatusWindow)
    monkeypatch.setattr(entrypoint, "bootstrap_environment", lambda **_kw: _make_result(data_dir))
    monkeypatch.setattr(
        entrypoint.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=0),
    )
    fatal_messages: list[str] = []
    monkeypatch.setattr(entrypoint, "_show_fatal_error", fatal_messages.append)

    rc = entrypoint.main()

    assert rc == 0
    assert fatal_messages == []
    assert not (data_dir / "logs").exists()
    assert list(data_dir.rglob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}")) == []
