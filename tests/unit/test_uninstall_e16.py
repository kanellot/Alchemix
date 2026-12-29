"""Unit and contract tests for Epic E16 clean uninstall (E16.1-E16.3)."""

from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import build_local, uninstall  # noqa: E402

from alchemix.api import routes_system  # noqa: E402
from alchemix.api.server import AppState, create_app  # noqa: E402
from alchemix.core.config import ConfigManager  # noqa: E402

EXPECTED_UNINSTALL_I18N_KEYS: tuple[str, ...] = (
    "button",
    "confirmTitle",
    "confirmBody",
    "willDeleteTitle",
    "willDelete",
    "willPreserveTitle",
    "willPreserve",
    "confirmAction",
    "cancelAction",
    "unsupportedNotice",
    "devCheckoutNotice",
    "osManagedNotice",
    "openAppsSettings",
    "openAppsSettingsError",
)


def _seed_managed_data_dir(data_dir: Path) -> None:
    """Create representative managed directories and files inside data_dir."""
    (data_dir / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    (data_dir / ".venv" / "bin" / "python").write_bytes(b"p" * 128)
    (data_dir / "models" / "normal").mkdir(parents=True, exist_ok=True)
    (data_dir / "models" / "normal" / "model.onnx").write_bytes(b"m" * 256)
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (data_dir / "logs" / "alchemix.log").write_text("log entry\n", encoding="utf-8")
    (data_dir / "config.json").write_text(json.dumps({"language": "cat"}), encoding="utf-8")


def _make_api_state(tmp_path: Path, *, window: Any = None) -> AppState:
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_mgr = ConfigManager(config_path=cfg_dir / "config.json")
    exports_dir = tmp_path / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    cfg_mgr.update(output_dir=str(exports_dir))
    return AppState(
        session_token="test-e16-token",
        config_manager=cfg_mgr,
        models_dir=tmp_path / "models",
        frontend_dist=tmp_path / "no-dist",
        window=window,
    )


def _auth_headers(token: str = "test-e16-token") -> dict[str, str]:
    return {"X-Session-Token": token}


# ---------------------------------------------------------------------------
# 1. scripts/uninstall.py
# ---------------------------------------------------------------------------


def test_uninstall_dry_run_prints_breakdown_and_deletes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "data"
    cfg_dir = tmp_path / "cfg"
    exports_dir = tmp_path / "exports"
    _seed_managed_data_dir(data_dir)
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(
        json.dumps({"output_dir": str(exports_dir)}), encoding="utf-8"
    )
    exports_dir.mkdir()
    wav_file = exports_dir / "track.wav"
    wav_file.write_bytes(b"RIFF" + b"\x00" * 64)

    rc = uninstall.main(
        [
            "--dry-run",
            "--data-dir",
            str(data_dir),
            "--config-dir",
            str(cfg_dir),
            "--output-dir",
            str(exports_dir),
        ]
    )

    assert rc == uninstall.EXIT_OK
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert ".venv" in out
    assert "models" in out
    assert "logs" in out
    assert "config.json" in out
    assert (data_dir / ".venv" / "bin" / "python").is_file()
    assert (data_dir / "models" / "normal" / "model.onnx").is_file()
    assert (data_dir / "logs" / "alchemix.log").is_file()
    assert (data_dir / "config.json").is_file()
    assert (cfg_dir / "config.json").is_file()
    assert wav_file.is_file()


def test_uninstall_full_removal_preserves_exports(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    cfg_dir = tmp_path / "cfg"
    exports_dir = tmp_path / "exports"
    _seed_managed_data_dir(data_dir)
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(
        json.dumps({"output_dir": str(exports_dir)}), encoding="utf-8"
    )
    exports_dir.mkdir()
    wav_bytes = b"RIFF" + b"\x11" * 128
    wav_file = exports_dir / "vocals.wav"
    wav_file.write_bytes(wav_bytes)

    rc = uninstall.main(
        [
            "--yes",
            "--data-dir",
            str(data_dir),
            "--config-dir",
            str(cfg_dir),
            "--output-dir",
            str(exports_dir),
        ]
    )

    assert rc == uninstall.EXIT_OK
    assert not data_dir.exists()
    assert not cfg_dir.exists()
    assert exports_dir.is_dir()
    assert wav_file.is_file()
    assert wav_file.read_bytes() == wav_bytes


def test_uninstall_data_dir_only_leaves_config_dir_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    fake_default_cfg = tmp_path / "default_cfg"
    _seed_managed_data_dir(data_dir)
    fake_default_cfg.mkdir()
    sentinel = fake_default_cfg / "config.json"
    sentinel.write_text('{"keep": true}', encoding="utf-8")

    monkeypatch.setattr(uninstall, "get_default_config_dir", lambda: fake_default_cfg)

    rc = uninstall.main(["--yes", "--data-dir", str(data_dir)])

    assert rc == uninstall.EXIT_OK
    assert not data_dir.exists()
    assert fake_default_cfg.is_dir()
    assert sentinel.is_file()
    assert sentinel.read_text(encoding="utf-8") == '{"keep": true}'


def test_uninstall_nested_output_dir_inside_data_dir_is_preserved(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    _seed_managed_data_dir(data_dir)
    (data_dir / "cache.tmp").write_bytes(b"temp")
    nested_exports = data_dir / "sub" / "exports"
    nested_exports.mkdir(parents=True, exist_ok=True)
    wav_bytes = b"RIFF" + b"\x42" * 96
    wav_file = nested_exports / "song_stems.wav"
    wav_file.write_bytes(wav_bytes)
    sibling_in_sub = data_dir / "sub" / "scratch.tmp"
    sibling_in_sub.write_text("remove me", encoding="utf-8")

    rc = uninstall.main(
        [
            "--yes",
            "--data-dir",
            str(data_dir),
            "--output-dir",
            str(nested_exports),
        ]
    )

    assert rc == uninstall.EXIT_OK
    assert not (data_dir / ".venv").exists()
    assert not (data_dir / "models").exists()
    assert not (data_dir / "logs").exists()
    assert not (data_dir / "config.json").exists()
    assert not (data_dir / "cache.tmp").exists()
    assert not sibling_in_sub.exists()
    assert nested_exports.is_dir()
    assert wav_file.is_file()
    assert wav_file.read_bytes() == wav_bytes


def test_uninstall_refuses_git_checkout_on_target_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo_dir = tmp_path / "repo"
    (repo_dir / ".git").mkdir(parents=True)
    _seed_managed_data_dir(repo_dir)

    rc = uninstall.main(["--yes", "--data-dir", str(repo_dir)])

    assert rc == uninstall.EXIT_SAFETY_REFUSED
    assert "REFUSED" in capsys.readouterr().err
    assert (repo_dir / ".git").is_dir()
    assert (repo_dir / "models" / "normal" / "model.onnx").is_file()


def test_uninstall_refuses_git_checkout_on_parent_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parent_repo = tmp_path / "parent_repo"
    (parent_repo / ".git").mkdir(parents=True)
    nested_data = parent_repo / "sub" / "data"
    _seed_managed_data_dir(nested_data)

    rc = uninstall.main(["--yes", "--data-dir", str(nested_data)])

    assert rc == uninstall.EXIT_SAFETY_REFUSED
    assert "REFUSED" in capsys.readouterr().err
    assert (nested_data / "models" / "normal" / "model.onnx").is_file()


def test_uninstall_symlink_data_dir_unlinks_only_symlink(tmp_path: Path) -> None:
    real_target = tmp_path / "real_target"
    _seed_managed_data_dir(real_target)
    keep_file = real_target / "do_not_delete.txt"
    keep_file.write_text("safe", encoding="utf-8")

    link_path = tmp_path / "data_link"
    try:
        os.symlink(real_target, link_path, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"OS denied symlink creation without admin privileges: {exc}")

    exports_dir = tmp_path / "exports"
    exports_dir.mkdir()

    rc = uninstall.main(
        [
            "--yes",
            "--data-dir",
            str(link_path),
            "--output-dir",
            str(exports_dir),
        ]
    )

    assert rc == uninstall.EXIT_OK
    assert not link_path.exists() and not link_path.is_symlink()
    assert real_target.is_dir()
    assert keep_file.is_file()
    assert keep_file.read_text(encoding="utf-8") == "safe"
    assert (real_target / "models" / "normal" / "model.onnx").is_file()


def test_build_local_collect_release_files_includes_uninstall_script() -> None:
    rel_paths = {rel for _, rel in build_local.collect_release_files(REPO_ROOT)}
    assert "scripts/uninstall.py" in rel_paths


# ---------------------------------------------------------------------------
# 2. POST /api/v1/system/uninstall (routes_system.py)
# ---------------------------------------------------------------------------


def test_uninstall_endpoint_requires_valid_session_token(tmp_path: Path) -> None:
    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp_missing = client.post("/api/v1/system/uninstall")
    assert resp_missing.status_code == 401

    resp_invalid = client.post("/api/v1/system/uninstall", headers=_auth_headers("wrong-token"))
    assert resp_invalid.status_code == 401


def test_uninstall_endpoint_windows_returns_managed_by_os(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MagicMock()
    api_state = _make_api_state(tmp_path, window=window)
    api_state.cancel_all_operations = MagicMock()  # type: ignore[method-assign]
    popen_mock = MagicMock()

    monkeypatch.setattr(routes_system.sys, "platform", "win32")
    monkeypatch.setattr(routes_system.subprocess, "Popen", popen_mock)

    app = create_app(api_state)
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": False, "reason": "managed_by_os"}
    popen_mock.assert_not_called()
    api_state.cancel_all_operations.assert_not_called()
    window.destroy.assert_not_called()


def test_uninstall_endpoint_returns_headless_when_window_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", "linux")
    app = create_app(_make_api_state(tmp_path, window=None))
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": False, "reason": "headless"}


def test_uninstall_endpoint_returns_dev_checkout_when_inside_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", "linux")
    fake_repo = tmp_path / "repo"
    (fake_repo / ".git").mkdir(parents=True)
    monkeypatch.setattr(routes_system, "_resolve_repo_root", lambda: fake_repo)

    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": False, "reason": "dev_checkout"}


def test_uninstall_endpoint_returns_no_external_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", "linux")
    fake_repo = tmp_path / "installed_app"
    (fake_repo / "scripts").mkdir(parents=True)
    (fake_repo / "scripts" / "uninstall.py").write_text("# stub\n", encoding="utf-8")

    monkeypatch.setattr(routes_system, "_resolve_repo_root", lambda: fake_repo)
    monkeypatch.setattr(routes_system, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(routes_system, "_select_uninstall_python", lambda _data_dir: None)

    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {
        "ok": False,
        "supported": False,
        "reason": "no_external_python",
    }


def test_select_uninstall_python_rejects_windowsapps_and_venv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    venv_python = data_dir / ".venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True, exist_ok=True)
    venv_python.write_bytes(b"venv")

    winapps_stub = tmp_path / "Microsoft" / "WindowsApps" / "python.exe"
    winapps_stub.parent.mkdir(parents=True, exist_ok=True)
    winapps_stub.write_bytes(b"stub")

    assert routes_system._is_valid_external_python(winapps_stub, data_dir / ".venv") is None
    assert routes_system._is_valid_external_python(venv_python, data_dir / ".venv") is None

    monkeypatch.setattr(sys, "_base_executable", str(winapps_stub), raising=False)
    monkeypatch.setattr(sys, "base_prefix", str(data_dir / ".venv"))
    monkeypatch.setattr(
        routes_system.shutil,
        "which",
        lambda name: str(winapps_stub) if name == "python3" else str(venv_python),
    )

    assert routes_system._select_uninstall_python(data_dir) is None


def test_uninstall_endpoint_happy_path_spawns_temp_copy_and_schedules_destroy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", "linux")
    fake_repo = tmp_path / "installed_app"
    script_src = fake_repo / "scripts" / "uninstall.py"
    script_src.parent.mkdir(parents=True)
    script_src.write_text("# real uninstaller\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    ext_python = tmp_path / "external_python" / "python3"
    ext_python.parent.mkdir(parents=True)
    ext_python.write_bytes(b"py")

    appimage_path = tmp_path / "Alchemix-x86_64-linux.AppImage"
    appimage_path.write_bytes(b"appimage")
    monkeypatch.setenv("APPIMAGE", str(appimage_path))

    window = MagicMock()
    api_state = _make_api_state(tmp_path, window=window)
    api_state.cancel_all_operations = MagicMock()  # type: ignore[method-assign]

    spawned: dict[str, Any] = {}
    timers: list[tuple[float, Any]] = []
    temp_copy_path = tmp_path / "alchemix_uninstall_fake.py"

    def fake_mkstemp(prefix: str = "", suffix: str = "") -> tuple[int, str]:
        assert prefix == "alchemix_uninstall_"
        assert suffix == ".py"
        fd = os.open(temp_copy_path, os.O_CREAT | os.O_RDWR)
        return fd, str(temp_copy_path)

    def fake_popen(cmd: list[str], **kwargs: Any) -> MagicMock:
        spawned["cmd"] = cmd
        spawned["kwargs"] = kwargs
        spawned["copied_exists"] = temp_copy_path.is_file()
        spawned["copied_text"] = temp_copy_path.read_text(encoding="utf-8")
        return MagicMock()

    class FakeTimer:
        def __init__(self, interval: float, fn: Any) -> None:
            self.interval = interval
            self.fn = fn
            self.daemon = False
            timers.append((interval, self))

        def start(self) -> None:
            self.started = True

    monkeypatch.setattr(routes_system, "_resolve_repo_root", lambda: fake_repo)
    monkeypatch.setattr(routes_system, "get_data_dir", lambda: data_dir)
    monkeypatch.setattr(routes_system, "_select_uninstall_python", lambda _dd: str(ext_python))
    monkeypatch.setattr(routes_system.tempfile, "mkstemp", fake_mkstemp)
    monkeypatch.setattr(routes_system.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(threading, "Timer", FakeTimer)

    app = create_app(api_state)
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}

    assert spawned["copied_exists"] is True
    assert spawned["copied_text"] == "# real uninstaller\n"

    cmd: list[str] = spawned["cmd"]
    assert cmd[0] == str(ext_python)
    assert cmd[1] == str(temp_copy_path)
    assert "--yes" in cmd
    assert "--remove-self" in cmd
    assert "--include-os-traces" in cmd
    assert cmd[cmd.index("--app-path") + 1] == str(appimage_path)
    assert cmd[cmd.index("--wait-pid") + 1] == str(os.getpid())
    assert cmd[cmd.index("--data-dir") + 1] == str(data_dir)
    assert cmd[cmd.index("--config-dir") + 1] == str(api_state.config_manager.config_path.parent)
    assert cmd[cmd.index("--output-dir") + 1] == str(api_state.config_manager.load().output_dir)

    api_state.cancel_all_operations.assert_called_once()
    assert len(timers) == 1
    timer_interval, timer_obj = timers[0]
    assert timer_interval > 0
    assert timer_obj.daemon is True
    assert timer_obj.started is True

    # Invoke the scheduled callback to confirm it calls window.destroy().
    timer_obj.fn()
    window.destroy.assert_called_once()


def test_uninstall_endpoint_macos_passes_detected_app_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_bundle = tmp_path / "Applications" / "Alchemix.app"
    fake_exe = app_bundle / "Contents" / "MacOS" / "Alchemix"
    fake_exe.parent.mkdir(parents=True, exist_ok=True)
    fake_exe.write_bytes(b"bin")
    fake_repo = tmp_path / "installed_app"
    script_src = fake_repo / "scripts" / "uninstall.py"
    script_src.parent.mkdir(parents=True)
    script_src.write_text("# real uninstaller\n", encoding="utf-8")

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    ext_python = tmp_path / "external_python" / "python3"
    ext_python.parent.mkdir(parents=True)
    ext_python.write_bytes(b"py")

    spawned: dict[str, Any] = {}
    temp_copy_path = tmp_path / "alchemix_uninstall_mac.py"

    def fake_mkstemp(prefix: str = "", suffix: str = "") -> tuple[int, str]:
        del prefix, suffix
        fd = os.open(temp_copy_path, os.O_CREAT | os.O_RDWR)
        return fd, str(temp_copy_path)

    def fake_popen(cmd: list[str], **_kwargs: Any) -> MagicMock:
        spawned["cmd"] = cmd
        return MagicMock()

    monkeypatch.setattr(routes_system.sys, "platform", "darwin")
    monkeypatch.setattr(routes_system.sys, "executable", str(fake_exe))
    monkeypatch.setattr(routes_system, "_resolve_repo_root", lambda: fake_repo)
    monkeypatch.setattr(routes_system, "get_data_dir", lambda: data_dir)
    monkeypatch.setattr(routes_system, "_select_uninstall_python", lambda _dd: str(ext_python))
    monkeypatch.setattr(routes_system.tempfile, "mkstemp", fake_mkstemp)
    monkeypatch.setattr(routes_system.subprocess, "Popen", fake_popen)

    class _NoopTimer:
        def __init__(self, _interval: float, _fn: Any) -> None:
            self.daemon = False

        def start(self) -> None:
            pass

    monkeypatch.setattr(threading, "Timer", _NoopTimer)

    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.post("/api/v1/system/uninstall", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}
    cmd: list[str] = spawned["cmd"]
    assert "--include-os-traces" in cmd
    assert cmd[cmd.index("--app-path") + 1] == str(app_bundle.resolve())


@pytest.mark.parametrize(
    ("platform_name", "expected"),
    [
        ("win32", {"os_name": "windows", "uninstall_via_os": True}),
        ("darwin", {"os_name": "macos", "uninstall_via_os": False}),
        ("linux", {"os_name": "linux", "uninstall_via_os": False}),
    ],
)
def test_platform_endpoint_reports_os_and_uninstall_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform_name: str,
    expected: dict[str, Any],
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", platform_name)
    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.get("/api/v1/system/platform", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == expected


def test_open_apps_settings_endpoint_windows_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", "win32")
    startfile_mock = MagicMock()
    popen_mock = MagicMock()
    monkeypatch.setattr(routes_system.os, "startfile", startfile_mock, raising=False)
    monkeypatch.setattr(routes_system.subprocess, "Popen", popen_mock)

    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.post("/api/v1/system/open-apps-settings", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}
    startfile_mock.assert_called_once_with("ms-settings:appsfeatures")
    popen_mock.assert_not_called()

    # Fallback to control appwiz.cpl when startfile raises OSError.
    startfile_fail = MagicMock(side_effect=OSError("uri failed"))
    monkeypatch.setattr(routes_system.os, "startfile", startfile_fail, raising=False)
    resp_fb = client.post("/api/v1/system/open-apps-settings", headers=_auth_headers())
    assert resp_fb.status_code == 200
    assert resp_fb.json() == {"ok": True, "supported": True}
    popen_mock.assert_called_once()
    assert popen_mock.call_args[0][0] == ["control", "appwiz.cpl"]


@pytest.mark.parametrize("platform_name", ["darwin", "linux"])
def test_open_apps_settings_endpoint_unsupported_on_non_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform_name: str
) -> None:
    monkeypatch.setattr(routes_system.sys, "platform", platform_name)
    app = create_app(_make_api_state(tmp_path, window=MagicMock()))
    client = TestClient(app)

    resp = client.post("/api/v1/system/open-apps-settings", headers=_auth_headers())
    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": False, "reason": "unsupported_os"}


# ---------------------------------------------------------------------------
# 3. Frontend contracts
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["cat", "es", "en"])
def test_i18n_contains_all_uninstall_keys_with_output_dir_placeholder(lang: str) -> None:
    i18n_path = REPO_ROOT / "frontend" / "src" / "i18n" / f"{lang}.json"
    data = json.loads(i18n_path.read_text(encoding="utf-8"))
    uninstall_dict = data["settings"]["uninstall"]

    for key in EXPECTED_UNINSTALL_I18N_KEYS:
        value = uninstall_dict.get(key)
        assert isinstance(value, str) and value.strip(), (
            f"Missing or empty settings.uninstall.{key} in {lang}.json"
        )

    assert "{outputDir}" in uninstall_dict["willPreserve"], (
        f"settings.uninstall.willPreserve missing {{outputDir}} in {lang}.json"
    )


def test_settings_modal_exports_uninstall_confirm_and_renders_button() -> None:
    content = (REPO_ROOT / "frontend" / "src" / "ui" / "SettingsModal.ts").read_text(
        encoding="utf-8"
    )
    assert "data-request-uninstall" in content
    assert 't("settings.uninstall.button")' in content
    assert "export function renderUninstallConfirmModal" in content
    assert 't("settings.uninstall.willPreserve", { outputDir: props.outputDir })' in content


def test_main_ts_handles_uninstall_confirm_modal_and_escape_back_to_settings() -> None:
    content = (REPO_ROOT / "frontend" / "src" / "main.ts").read_text(encoding="utf-8")
    assert '{ kind: "uninstall-confirm" }' in content
    assert 'if (m.kind === "uninstall-confirm" && state.config)' in content
    assert 'if (state.modal.kind === "uninstall-confirm")' in content
    assert 'setModal({ kind: "settings" })' in content


def test_client_ts_exposes_uninstall_app() -> None:
    content = (REPO_ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "uninstallApp():" in content
    assert '"/api/v1/system/uninstall"' in content
