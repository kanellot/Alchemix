"""Tests for launcher bootstrapper: fast-path, sync, recovery, safety guards, and logging."""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from alchemix.platform.hardware import HardwareProfile
from alchemix.platform.logging_base import (
    LOG_FILE_PREFIX,
    LOG_FILE_SUFFIX,
    MAX_LOG_FILES,
    detach_file_handler,
)
from launcher import bootstrap

pytestmark = pytest.mark.unit


def _setup_project_and_venv(
    root: Path,
    *,
    create_venv_python: bool = True,
    write_matching_hash: bool = True,
    lock_content: str = "version = 1\n",
) -> tuple[Path, Path, Path, Path]:
    project_dir = root / "app"
    data_dir = root / "data"
    venv_dir = data_dir / ".venv"
    project_dir.mkdir(parents=True, exist_ok=True)
    lock_path = project_dir / "uv.lock"
    lock_path.write_text(lock_content, encoding="utf-8")
    venv_dir.mkdir(parents=True, exist_ok=True)
    venv_python = bootstrap.get_venv_python(venv_dir)
    if create_venv_python:
        venv_python.parent.mkdir(parents=True, exist_ok=True)
        venv_python.write_bytes(b"fake-python")
    if write_matching_hash:
        digest = bootstrap.compute_file_sha256(lock_path)
        (venv_dir / bootstrap.LOCK_HASH_FILENAME).write_text(digest + "\n", encoding="utf-8")
    return project_dir, data_dir, venv_dir, venv_python


# ---------------------------------------------------------------------------
# uv executable discovery
# ---------------------------------------------------------------------------


def test_find_uv_executable_prefers_bundled_binary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    exe_name = "uv.exe" if sys.platform == "win32" else "uv"
    bundled = tmp_path / exe_name
    bundled.write_bytes(b"fake-uv")
    if sys.platform != "win32":
        bundled.chmod(bundled.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(bootstrap.shutil, "which", lambda _name: "/usr/bin/uv")

    found = bootstrap.find_uv_executable(search_dirs=(tmp_path,))

    assert Path(found).resolve() == bundled.resolve()


def test_find_uv_executable_falls_back_to_path_or_raises(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bootstrap.sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(bootstrap.sys, "executable", str(tmp_path / "python.exe"))
    monkeypatch.setattr(bootstrap.shutil, "which", lambda _name: "C:/bin/uv.exe")

    assert bootstrap.find_uv_executable(search_dirs=(tmp_path,)) == "C:/bin/uv.exe"

    monkeypatch.setattr(bootstrap.shutil, "which", lambda _name: None)
    with pytest.raises(FileNotFoundError):
        bootstrap.find_uv_executable(search_dirs=(tmp_path,))


# ---------------------------------------------------------------------------
# Optimistic fast-path
# ---------------------------------------------------------------------------


def test_fast_path_skips_hardware_detection_sync_and_smoke_test(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, data_dir, venv_dir, venv_python = _setup_project_and_venv(tmp_path)
    expected_hash = bootstrap.compute_file_sha256(project_dir / "uv.lock")

    def fail_detect() -> HardwareProfile:
        raise AssertionError("detect_hardware must not run on fast-path")

    def fail_runner(_cmd: object, _cwd: object) -> int:
        raise AssertionError("uv sync must not run on fast-path")

    def fail_smoke(_py: object, _backend: object) -> bool:
        raise AssertionError("smoke test must not run on fast-path")

    monkeypatch.setattr(bootstrap, "detect_hardware", fail_detect)

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        command_runner=fail_runner,
        smoke_test=fail_smoke,
    )

    assert result.venv_dir == venv_dir
    assert result.python_path == venv_python
    assert result.synced is False
    assert result.degraded is False
    assert result.backend is None
    assert result.requested_backend is None
    assert result.hardware_profile is None
    assert result.lock_hash == expected_hash


# ---------------------------------------------------------------------------
# First install, hash mismatch, uv isolation, and post-sync smoke tests
# ---------------------------------------------------------------------------


def test_first_install_probes_hardware_syncs_and_returns_profile(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = tmp_path / "app"
    data_dir = tmp_path / "data"
    project_dir.mkdir()
    lock_path = project_dir / "uv.lock"
    lock_path.write_text("version = 1\n", encoding="utf-8")
    commands: list[list[str]] = []
    smoke_calls: list[tuple[Path, str]] = []
    monkeypatch.setattr(bootstrap, "detect_hardware", lambda: sample_hardware_profile)

    def runner(cmd: object, _cwd: object) -> int:
        commands.append(list(cmd))  # type: ignore[arg-type]
        return 0

    def smoke(py: Path, backend: str) -> bool:
        smoke_calls.append((py, backend))
        return True

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        command_runner=runner,
        smoke_test=smoke,
    )

    assert result.synced is True
    assert result.degraded is False
    assert result.backend == "cuda"
    assert result.requested_backend == "cuda"
    assert result.hardware_profile == sample_hardware_profile
    assert commands[0][:3] == ["uv", "python", "install"]
    assert commands[1] == ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"]
    assert len(smoke_calls) == 1
    assert smoke_calls[0][1] == "cuda"
    hash_file = data_dir / ".venv" / bootstrap.LOCK_HASH_FILENAME
    assert hash_file.read_text(encoding="utf-8").strip() == bootstrap.compute_file_sha256(lock_path)


def test_missing_venv_python_or_changed_lock_triggers_sync(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
) -> None:
    project_dir, data_dir, _venv_dir, venv_python = _setup_project_and_venv(
        tmp_path, create_venv_python=False, write_matching_hash=True
    )
    commands: list[list[str]] = []

    res_missing_py = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=sample_hardware_profile,
        command_runner=lambda cmd, _cwd: commands.append(list(cmd)) or 0,
        smoke_test=lambda _py, _backend: True,
    )
    assert res_missing_py.synced is True
    assert any(cmd[:3] == ["uv", "python", "install"] for cmd in commands)

    venv_python.parent.mkdir(parents=True, exist_ok=True)
    venv_python.write_bytes(b"fake-python")
    (project_dir / "uv.lock").write_text("version = 2\n", encoding="utf-8")
    commands.clear()

    res_changed_lock = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=sample_hardware_profile,
        command_runner=lambda cmd, _cwd: commands.append(list(cmd)) or 0,
        smoke_test=lambda _py, _backend: True,
    )
    assert res_changed_lock.synced is True
    assert commands == [["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"]]


def test_uv_sync_isolates_env_without_mutating_os_environ(
    tmp_path: Path,
    cpu_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir = tmp_path / "app"
    data_dir = tmp_path / "data"
    project_dir.mkdir()
    (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "global_cache"))
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
    captured: list[tuple[list[str], dict[str, str], dict[str, object]]] = []

    def fake_run(
        cmd: list[str],
        cwd: object = None,
        env: dict[str, str] | None = None,
        check: bool = False,
        **kwargs: object,
    ) -> SimpleNamespace:
        del cwd, check
        captured.append((list(cmd), dict(env or {}), dict(kwargs)))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(bootstrap.subprocess, "run", fake_run)

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=cpu_hardware_profile,
        uv_executable="C:/bundled/uv.exe",
        smoke_test=lambda _py, _backend: True,
    )

    assert result.synced is True
    sync_entries = [entry for entry in captured if "sync" in entry[0]]
    assert len(sync_entries) == 1
    sync_cmd, sync_env, sync_kwargs = sync_entries[0]
    assert sync_cmd[0] == "C:/bundled/uv.exe"
    assert "--no-default-groups" in sync_cmd
    assert sync_env["UV_PROJECT_ENVIRONMENT"] == str(data_dir / ".venv")
    assert sync_env["UV_PYTHON_INSTALL_DIR"] == str(data_dir / "uv" / "python")
    assert sync_env["UV_CACHE_DIR"] == str(data_dir / "uv" / "cache")
    if sys.platform == "win32":
        assert sync_kwargs.get("creationflags") == subprocess.CREATE_NO_WINDOW
    assert os.environ.get("UV_PROJECT_ENVIRONMENT") is None
    assert os.environ.get("UV_CACHE_DIR") == str(tmp_path / "global_cache")


def test_post_sync_smoke_failure_degrades_to_cpu(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, data_dir, _venv_dir, _venv_python = _setup_project_and_venv(
        tmp_path, write_matching_hash=False
    )
    assert bootstrap.fallback_backend("windows", "cuda") == "cpu"
    commands: list[list[str]] = []
    smoke_outcomes = iter(
        [
            subprocess.CompletedProcess(
                ["py"], 1, stdout="__ALCHEMIX_STAGE__=DEVICE\n", stderr="CUDA unavailable"
            ),
            subprocess.CompletedProcess(["py"], 0, stdout="", stderr=""),
        ]
    )
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *_a, **_kw: next(smoke_outcomes))

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        profile=sample_hardware_profile,
        command_runner=lambda cmd, _cwd: commands.append(list(cmd)) or 0,
    )

    assert result.degraded is True
    assert result.synced is True
    assert result.requested_backend == "cuda"
    assert result.backend == "cpu"
    assert commands == [
        ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"],
        ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cpu"],
    ]


def test_corrupt_env_smoke_test_reinstalls_package_and_redacts_stderr(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    project_dir, data_dir, _venv_dir, _venv_python = _setup_project_and_venv(
        tmp_path, write_matching_hash=False
    )
    commands: list[list[str]] = []
    secret_boundary = "SUPERSECRETBOUNDARY012345678901234567890"
    secret_tail = "TAILSECRET456789"
    root_exc = "AttributeError: module 'numpy' has no attribute 'ndarray'"
    stderr_text = (
        ("a" * 300)
        + f"\nAuthorization: Bearer {secret_boundary}"
        + "\n"
        + ("y" * 880)
        + f"\n?token={secret_tail}\r\n{root_exc}"
    )
    smoke_outcomes = iter(
        [
            subprocess.CompletedProcess(["py"], 1, stdout="", stderr=stderr_text),
            subprocess.CompletedProcess(["py"], 0, stdout="", stderr=""),
        ]
    )
    monkeypatch.setattr(bootstrap.subprocess, "run", lambda *_a, **_kw: next(smoke_outcomes))

    with caplog.at_level(logging.WARNING, logger="alchemix.launcher.bootstrap"):
        result = bootstrap.bootstrap_environment(
            project_dir=project_dir,
            data_dir=data_dir,
            profile=sample_hardware_profile,
            command_runner=lambda cmd, _cwd: commands.append(list(cmd)) or 0,
        )

    assert result.backend == "cuda"
    assert result.degraded is False
    assert commands[1] == [
        "uv",
        "sync",
        "--frozen",
        "--no-default-groups",
        "--extra",
        "cuda",
        "--reinstall-package",
        "numpy",
    ]
    assert "...[truncated]" in caplog.text
    assert root_exc in caplog.text
    assert secret_boundary not in caplog.text
    assert secret_tail not in caplog.text
    assert "01234567890" not in caplog.text
    assert caplog.text.count("[REDACTED]") == 2


def test_corrupt_env_recreates_venv_when_reinstall_fails_and_raises_if_unrecoverable(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(
        tmp_path, write_matching_hash=False
    )
    models_file = data_dir / "models" / "light" / "weights.ckpt"
    models_file.parent.mkdir(parents=True, exist_ok=True)
    models_file.write_bytes(b"user-weights")
    config_file = data_dir / "config.json"
    config_file.write_text('{"language": "cat"}', encoding="utf-8")
    stale_marker = venv_dir / "stale.txt"
    stale_marker.write_text("stale", encoding="utf-8")
    log_path = data_dir / "logs" / "boot.log"

    def runner(cmd: object, _cwd: object) -> int:
        cmd_list = list(cmd)  # type: ignore[arg-type]
        if "--reinstall-package" in cmd_list:
            return 1
        if "sync" in cmd_list:
            py_path = bootstrap.get_venv_python(venv_dir)
            py_path.parent.mkdir(parents=True, exist_ok=True)
            py_path.write_bytes(b"fresh-python")
        return 0

    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            ["py"],
            1,
            stdout="",
            stderr="AttributeError: module 'numpy' has no attribute 'ndarray'",
        ),
    )

    with pytest.raises(RuntimeError, match=r"env_corrupt.*boot\.log"):
        bootstrap.bootstrap_environment(
            project_dir=project_dir,
            data_dir=data_dir,
            profile=sample_hardware_profile,
            command_runner=runner,
            log_path=log_path,
        )

    assert not stale_marker.exists()
    assert models_file.read_bytes() == b"user-weights"
    assert config_file.read_text(encoding="utf-8") == '{"language": "cat"}'


def test_missing_lockfile_raises_file_not_found(tmp_path: Path) -> None:
    empty_project = tmp_path / "empty"
    empty_project.mkdir()

    with pytest.raises(FileNotFoundError, match=r"uv\.lock"):
        bootstrap.bootstrap_environment(project_dir=empty_project, data_dir=tmp_path / "data")


# ---------------------------------------------------------------------------
# force_recreate safety guards & clean rebuild
# ---------------------------------------------------------------------------


def test_force_recreate_cleans_and_resyncs_valid_venv(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(tmp_path)
    stale_marker = venv_dir / "stale.txt"
    stale_marker.write_text("stale", encoding="utf-8")
    commands: list[list[str]] = []
    monkeypatch.setattr(bootstrap, "detect_hardware", lambda: sample_hardware_profile)

    def runner(cmd: object, _cwd: object) -> int:
        commands.append(list(cmd))  # type: ignore[arg-type]
        return 0

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=data_dir,
        command_runner=runner,
        smoke_test=lambda _py, _backend: True,
        force_recreate=True,
    )

    assert not stale_marker.exists()
    assert result.synced is True
    assert result.hardware_profile == sample_hardware_profile
    assert commands[0][:3] == ["uv", "python", "install"]
    assert commands[1] == ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"]


@pytest.mark.parametrize("case", ["symlink", "junction", "outside"])
def test_force_recreate_refuses_unsafe_venv_paths(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
    case: str,
) -> None:
    project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(tmp_path)
    outside_dir = tmp_path / "outside_venv"
    outside_dir.mkdir()
    real_resolve = Path.resolve
    rmtree_called = False

    def fake_resolve(self_path: Path, strict: bool = False) -> Path:
        if case == "outside" and self_path == venv_dir:
            return outside_dir
        return real_resolve(self_path, strict=strict)

    def fake_rmtree(*_args: object, **_kwargs: object) -> None:
        nonlocal rmtree_called
        rmtree_called = True

    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self_path: case == "symlink" and self_path == venv_dir,
    )
    monkeypatch.setattr(
        Path,
        "is_junction",
        lambda self_path: case == "junction" and self_path == venv_dir,
        raising=False,
    )
    monkeypatch.setattr(Path, "resolve", fake_resolve)
    monkeypatch.setattr(bootstrap.shutil, "rmtree", fake_rmtree)

    with pytest.raises(RuntimeError, match="Refusing to remove unexpected venv path"):
        bootstrap.bootstrap_environment(
            project_dir=project_dir,
            data_dir=data_dir,
            profile=sample_hardware_profile,
            command_runner=lambda _cmd, _cwd: 0,
            smoke_test=lambda _py, _backend: True,
            force_recreate=True,
        )

    assert rmtree_called is False
    assert venv_dir.exists()


# ---------------------------------------------------------------------------
# Bootstrap diagnostic logging
# ---------------------------------------------------------------------------


def test_open_bootstrap_log_if_enabled_zero_io_when_disabled(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({"enable_diagnostic_logs": False}), encoding="utf-8")

    handler = bootstrap.open_bootstrap_log_if_enabled(data_dir, config_path=config_path)

    assert handler is None
    assert not data_dir.exists()
    assert not (data_dir / "logs").exists()


def test_open_bootstrap_log_if_enabled_prefers_managed_config_dir_over_data_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_dir = tmp_path / "roaming_cfg"
    config_dir.mkdir()
    (config_dir / "config.json").write_text(
        json.dumps({"enable_diagnostic_logs": False}),
        encoding="utf-8",
    )
    data_dir = tmp_path / "local_data"
    data_dir.mkdir()
    (data_dir / "config.json").write_text(
        json.dumps({"enable_diagnostic_logs": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(bootstrap, "get_managed_config_dir", lambda: config_dir)

    handler = bootstrap.open_bootstrap_log_if_enabled(data_dir)

    assert handler is None
    assert not (data_dir / "logs").exists()


def test_open_bootstrap_log_if_enabled_rotates_to_max_log_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    config_path = tmp_path / "config.json"
    created: list[Path] = []

    for index in range(MAX_LOG_FILES + 2):
        payload = {} if index % 2 == 0 else {"enable_diagnostic_logs": None}
        config_path.write_text(json.dumps(payload), encoding="utf-8")
        handler = bootstrap.open_bootstrap_log_if_enabled(data_dir, config_path=config_path)
        assert handler is not None
        try:
            created.append(Path(handler.baseFilename))
        finally:
            detach_file_handler(handler)

    remaining = sorted((data_dir / "logs").glob(f"{LOG_FILE_PREFIX}*{LOG_FILE_SUFFIX}"))
    assert len(remaining) == MAX_LOG_FILES == 5
    assert remaining == sorted(created[-MAX_LOG_FILES:])


def test_bootstrap_environment_detaches_log_handler_on_success_and_error(
    tmp_path: Path,
    sample_hardware_profile: HardwareProfile,
) -> None:
    project_dir = tmp_path / "proj"
    project_dir.mkdir()
    (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    log_path = tmp_path / "boot.log"
    root_alchemix = logging.getLogger("alchemix")
    handlers_before = list(root_alchemix.handlers)

    result = bootstrap.bootstrap_environment(
        project_dir=project_dir,
        data_dir=tmp_path / "data",
        profile=sample_hardware_profile,
        command_runner=lambda _cmd, _cwd: 0,
        smoke_test=lambda _py, backend: backend == "cpu",
        log_path=log_path,
    )

    assert result.degraded is True
    assert result.backend == "cpu"
    assert list(root_alchemix.handlers) == handlers_before
    log_text = log_path.read_text(encoding="utf-8")
    assert "Lockfile check:" in log_text
    assert "degrading backend cuda -> cpu" in log_text
    assert "Bootstrap complete:" in log_text

    err_log = tmp_path / "boot_err.log"

    def raise_runner(_cmd: object, _cwd: object) -> int:
        raise RuntimeError("uv crashed")

    with pytest.raises(RuntimeError, match="uv crashed"):
        bootstrap.bootstrap_environment(
            project_dir=project_dir,
            data_dir=tmp_path / "data_err",
            profile=sample_hardware_profile,
            command_runner=raise_runner,
            smoke_test=lambda _py, _backend: True,
            log_path=err_log,
        )

    assert list(root_alchemix.handlers) == handlers_before
    assert "Lockfile check:" in err_log.read_text(encoding="utf-8")
