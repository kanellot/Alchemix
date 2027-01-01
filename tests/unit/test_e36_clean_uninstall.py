"""Unit and contract tests for Epic E36: clean uninstall without traces (E36.1-E36.4)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import uninstall  # noqa: E402

from alchemix.platform.hardware import HardwareProfile  # noqa: E402
from launcher import bootstrap, entrypoint  # noqa: E402


def _make_hw_profile(os_name: str = "windows") -> HardwareProfile:
    return HardwareProfile(
        os_name=os_name,
        arch="x86_64",
        os_version="11",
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


def _seed_full_data_dir(data_dir: Path) -> None:
    (data_dir / ".venv" / "bin").mkdir(parents=True, exist_ok=True)
    (data_dir / ".venv" / "bin" / "python").write_bytes(b"p" * 64)
    (data_dir / "models" / "light").mkdir(parents=True, exist_ok=True)
    (data_dir / "models" / "light" / "weights.onnx").write_bytes(b"m" * 128)
    (data_dir / "uv" / "python").mkdir(parents=True, exist_ok=True)
    (data_dir / "uv" / "python" / "python3.12").write_bytes(b"u" * 96)
    (data_dir / "uv" / "cache").mkdir(parents=True, exist_ok=True)
    (data_dir / "uv" / "cache" / "wheel.whl").write_bytes(b"c" * 32)
    (data_dir / "logs").mkdir(parents=True, exist_ok=True)
    (data_dir / "logs" / "alchemix.log").write_text("log\n", encoding="utf-8")
    (data_dir / "config.json").write_text(json.dumps({"language": "es"}), encoding="utf-8")


# ---------------------------------------------------------------------------
# 1. Isolated uv runtime (launcher/bootstrap.py + launcher/entrypoint.py)
# ---------------------------------------------------------------------------


def test_entrypoint_preserves_uv_directory() -> None:
    assert "uv" in entrypoint.PRESERVED_DATA_ITEMS


def test_bootstrap_isolates_uv_env_without_mutating_os_environ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_dir = tmp_path / "app"
    data_dir = tmp_path / "data"
    project_dir.mkdir()
    (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")

    sentinel_py = str(tmp_path / "global_uv_python")
    sentinel_cache = str(tmp_path / "global_uv_cache")
    monkeypatch.setenv("UV_PYTHON_INSTALL_DIR", sentinel_py)
    monkeypatch.setenv("UV_CACHE_DIR", sentinel_cache)
    monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)

    captured_envs: list[dict[str, str]] = []

    def fake_run(cmd, cwd=None, env=None, check=False, **_kwargs):  # type: ignore[no-untyped-def]
        del cmd, cwd, check
        assert env is not None
        captured_envs.append(dict(env))
        return SimpleNamespace(returncode=0)

    with mock.patch.object(bootstrap.subprocess, "run", side_effect=fake_run):
        result = bootstrap.bootstrap_environment(
            project_dir=project_dir,
            data_dir=data_dir,
            profile=_make_hw_profile(),
            uv_executable="uv",
            smoke_test=lambda _py, _backend: True,
        )

    assert result.synced is True
    assert len(captured_envs) >= 2  # uv python install + uv sync
    expected_venv = str(data_dir / ".venv")
    expected_py = str(data_dir / "uv" / "python")
    expected_cache = str(data_dir / "uv" / "cache")
    for env in captured_envs:
        assert env["UV_PROJECT_ENVIRONMENT"] == expected_venv
        assert env["UV_PYTHON_INSTALL_DIR"] == expected_py
        assert env["UV_CACHE_DIR"] == expected_cache

    # Global process os.environ must remain untouched.
    assert os.environ.get("UV_PROJECT_ENVIRONMENT") is None
    assert os.environ.get("UV_PYTHON_INSTALL_DIR") == sentinel_py
    assert os.environ.get("UV_CACHE_DIR") == sentinel_cache


# ---------------------------------------------------------------------------
# 2. scripts/uninstall.py — uv category, OS traces, app-path validation
# ---------------------------------------------------------------------------


def test_scan_managed_dirs_counts_uv_category(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    exports_dir = tmp_path / "exports"
    exports_dir.mkdir()
    _seed_full_data_dir(data_dir)

    breakdown = uninstall.scan_managed_dirs([data_dir], exports_dir)
    assert breakdown.categories["uv"] == 96 + 32
    assert breakdown.categories[".venv"] == 64
    assert breakdown.categories["models"] == 128
    assert breakdown.categories["logs"] == (data_dir / "logs" / "alchemix.log").stat().st_size
    assert breakdown.categories["config.json"] > 0


def test_discover_os_trace_paths_macos(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    paths = uninstall.discover_os_trace_paths("darwin", home=fake_home)
    lib = fake_home / "Library"
    expected = [
        lib / "Caches" / "Alchemix",
        lib / "Caches" / "com.alchemix.desktop",
        lib / "Logs" / "Alchemix",
        lib / "Preferences" / "com.alchemix.desktop.plist",
        lib / "Saved Application State" / "com.alchemix.desktop.savedState",
        lib / "WebKit" / "com.alchemix.desktop",
        lib / "HTTPStorages" / "com.alchemix.desktop",
    ]
    assert paths == expected


def test_discover_os_trace_paths_linux_xdg_desktop_and_icons(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    xdg_cache = tmp_path / "xdg_cache"
    xdg_state = tmp_path / "xdg_state"

    apps_dir = fake_home / ".local" / "share" / "applications"
    apps_dir.mkdir(parents=True)
    desktop_main = apps_dir / "alchemix.desktop"
    desktop_main.write_text("[Desktop Entry]\n", encoding="utf-8")
    desktop_extra = apps_dir / "alchemix-beta.desktop"
    desktop_extra.write_text("[Desktop Entry]\n", encoding="utf-8")
    desktop_other = apps_dir / "firefox.desktop"
    desktop_other.write_text("[Desktop Entry]\n", encoding="utf-8")

    icon_png = (
        fake_home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "alchemix.png"
    )
    icon_png.parent.mkdir(parents=True)
    icon_png.write_bytes(b"png")
    icon_svg = (
        fake_home / ".local" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "alchemix.svg"
    )
    icon_svg.parent.mkdir(parents=True)
    icon_svg.write_text("<svg/>", encoding="utf-8")
    icon_other = (
        fake_home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "other.png"
    )
    icon_other.write_bytes(b"other")

    paths = uninstall.discover_os_trace_paths(
        "linux",
        home=fake_home,
        env={"XDG_CACHE_HOME": str(xdg_cache), "XDG_STATE_HOME": str(xdg_state)},
    )
    assert xdg_cache / "alchemix" in paths
    assert xdg_state / "alchemix" in paths
    assert desktop_main in paths
    assert desktop_extra in paths
    assert icon_png in paths
    assert icon_svg in paths
    assert desktop_other not in paths
    assert icon_other not in paths


def test_validate_app_path_accepts_valid_and_rejects_unsafe(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()

    # Valid macOS .app bundle directory
    mac_app = tmp_path / "Alchemix.app"
    mac_app.mkdir()
    ok, _ = uninstall.validate_app_path(mac_app, platform_name="darwin", home=fake_home)
    assert ok is True

    # Valid Linux .AppImage file
    linux_appimage = tmp_path / "Alchemix-x86_64-linux.AppImage"
    linux_appimage.write_bytes(b"appimage")
    ok, _ = uninstall.validate_app_path(linux_appimage, platform_name="linux", home=fake_home)
    assert ok is True

    # Rejects Windows
    ok, _ = uninstall.validate_app_path(linux_appimage, platform_name="win32", home=fake_home)
    assert ok is False

    # Rejects system paths and home directory
    for bad_path in (
        Path("/"),
        fake_home,
        Path("/Applications"),
        Path("/System"),
        Path("/usr"),
    ):
        ok_mac, _ = uninstall.validate_app_path(bad_path, platform_name="darwin", home=fake_home)
        ok_lin, _ = uninstall.validate_app_path(bad_path, platform_name="linux", home=fake_home)
        assert ok_mac is False, f"Expected macOS refusal for {bad_path}"
        assert ok_lin is False, f"Expected Linux refusal for {bad_path}"

    # Rejects unexpected names
    wrong_mac = tmp_path / "Safari.app"
    wrong_mac.mkdir()
    assert (
        uninstall.validate_app_path(wrong_mac, platform_name="darwin", home=fake_home)[0] is False
    )
    wrong_lin = tmp_path / "OtherTool-x86_64.AppImage"
    wrong_lin.write_bytes(b"other")
    assert uninstall.validate_app_path(wrong_lin, platform_name="linux", home=fake_home)[0] is False

    # Rejects wrong file types (file for macOS .app, dir for Linux .AppImage)
    mac_file = tmp_path / "Alchemix-fake.app"
    mac_file.write_bytes(b"not-a-dir")
    assert uninstall.validate_app_path(mac_file, platform_name="darwin", home=fake_home)[0] is False
    lin_dir = tmp_path / "Alchemix-fake.AppImage"
    lin_dir.mkdir()
    assert uninstall.validate_app_path(lin_dir, platform_name="linux", home=fake_home)[0] is False

    # Rejects .git checkout
    git_repo = tmp_path / "repo"
    (git_repo / ".git").mkdir(parents=True)
    app_in_git = git_repo / "Alchemix.app"
    app_in_git.mkdir()
    assert (
        uninstall.validate_app_path(app_in_git, platform_name="darwin", home=fake_home)[0] is False
    )

    # Rejects symlink
    link_appimage = tmp_path / "Alchemix-link.AppImage"
    try:
        os.symlink(linux_appimage, link_appimage)
    except (OSError, NotImplementedError):
        pass
    else:
        assert (
            uninstall.validate_app_path(link_appimage, platform_name="linux", home=fake_home)[0]
            is False
        )


def test_data_dir_only_skips_os_traces_and_appimage_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    _seed_full_data_dir(data_dir)
    trace_dir = tmp_path / "os_trace_cache"
    trace_dir.mkdir()
    trace_sentinel = trace_dir / "keep.txt"
    trace_sentinel.write_text("keep", encoding="utf-8")
    appimage = tmp_path / "Alchemix-x86_64-linux.AppImage"
    appimage.write_bytes(b"appimage")

    monkeypatch.setattr(uninstall.sys, "platform", "linux")
    monkeypatch.setenv("APPIMAGE", str(appimage))
    monkeypatch.setattr(uninstall, "discover_os_trace_paths", lambda: [trace_dir])

    rc = uninstall.main(["--yes", "--data-dir", str(data_dir)])
    assert rc == uninstall.EXIT_OK
    assert not data_dir.exists()
    assert trace_sentinel.is_file()
    assert appimage.is_file()


def test_dry_run_with_os_traces_and_app_path_deletes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "data"
    cfg_dir = tmp_path / "cfg"
    exports_dir = tmp_path / "exports"
    trace_dir = tmp_path / "cache_alchemix"
    appimage = tmp_path / "Alchemix-x86_64-linux.AppImage"

    _seed_full_data_dir(data_dir)
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text("{}", encoding="utf-8")
    exports_dir.mkdir()
    trace_dir.mkdir()
    (trace_dir / "cache.bin").write_bytes(b"c" * 16)
    appimage.write_bytes(b"a" * 32)

    monkeypatch.setattr(uninstall.sys, "platform", "linux")
    monkeypatch.setattr(uninstall, "discover_os_trace_paths", lambda: [trace_dir])

    rc = uninstall.main(
        [
            "--dry-run",
            "--include-os-traces",
            "--data-dir",
            str(data_dir),
            "--config-dir",
            str(cfg_dir),
            "--output-dir",
            str(exports_dir),
            "--app-path",
            str(appimage),
        ]
    )
    assert rc == uninstall.EXIT_OK
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert str(trace_dir) in out
    assert str(appimage) in out
    assert "uv" in out
    assert data_dir.exists()
    assert cfg_dir.exists()
    assert trace_dir.exists()
    assert appimage.is_file()


def test_full_cleanup_with_os_traces_and_app_path_preserves_nested_output_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    cfg_dir = tmp_path / "cfg"
    trace_dir = tmp_path / "cache_alchemix"
    desktop_file = tmp_path / "alchemix.desktop"
    appimage = tmp_path / "Alchemix-x86_64-linux.AppImage"

    _seed_full_data_dir(data_dir)
    nested_exports = data_dir / "exports"
    nested_exports.mkdir(parents=True)
    exported_wav = nested_exports / "master.wav"
    exported_wav.write_bytes(b"RIFF_AUDIO")

    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text(
        json.dumps({"output_dir": str(nested_exports)}), encoding="utf-8"
    )
    trace_dir.mkdir()
    (trace_dir / "cache.bin").write_bytes(b"x" * 10)
    desktop_file.write_text("[Desktop Entry]\n", encoding="utf-8")
    appimage.write_bytes(b"appimage")

    monkeypatch.setattr(uninstall.sys, "platform", "linux")
    monkeypatch.setattr(uninstall, "discover_os_trace_paths", lambda: [trace_dir, desktop_file])

    rc = uninstall.main(
        [
            "--yes",
            "--include-os-traces",
            "--data-dir",
            str(data_dir),
            "--config-dir",
            str(cfg_dir),
            "--app-path",
            str(appimage),
        ]
    )
    assert rc == uninstall.EXIT_OK
    assert not (data_dir / ".venv").exists()
    assert not (data_dir / "models").exists()
    assert not (data_dir / "uv").exists()
    assert not (data_dir / "logs").exists()
    assert not (data_dir / "config.json").exists()
    assert not cfg_dir.exists()
    assert not trace_dir.exists()
    assert not desktop_file.exists()
    assert not appimage.exists()
    assert nested_exports.is_dir()
    assert exported_wav.read_bytes() == b"RIFF_AUDIO"


def test_app_path_inside_git_checkout_returns_exit_safety_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    repo_dir = tmp_path / "repo"
    (repo_dir / ".git").mkdir(parents=True)
    appimage = repo_dir / "Alchemix-x86_64-linux.AppImage"
    appimage.write_bytes(b"appimage")

    monkeypatch.setattr(uninstall.sys, "platform", "linux")
    rc = uninstall.main(
        [
            "--yes",
            "--data-dir",
            str(data_dir),
            "--app-path",
            str(appimage),
        ]
    )
    assert rc == uninstall.EXIT_SAFETY_REFUSED
    assert "REFUSED" in capsys.readouterr().err
    assert appimage.is_file()


# ---------------------------------------------------------------------------
# 3. Static contract for scripts/packaging/windows/alchemix.nsi
# ---------------------------------------------------------------------------


def test_nsis_installer_and_uninstaller_contract() -> None:
    nsi_text = (REPO_ROOT / "scripts" / "packaging" / "windows" / "alchemix.nsi").read_text(
        encoding="utf-8"
    )
    assert "; NEVER remove models/, config.json, .venv, or output_dir." not in nsi_text

    # Section "Alchemix" (install/upgrade)
    assert 'Section "Alchemix" SecMain' in nsi_text
    assert "{models,.venv,uv,logs}" in nsi_text
    for reg_key in ('"Publisher"', '"InstallLocation"', '"EstimatedSize"'):
        assert reg_key in nsi_text

    # Section "Uninstall" helpers & safety checks
    for marker in (
        'Section "Uninstall"',
        'SetOutPath "$TEMP"',
        'FileOpen $0 "$INSTDIR\\Alchemix.exe" a',
        "Function un.ReadOutputDir",
        "Function un.NormalizePath",
        "Function un.HasDotSegment",
        "Function un.IsSameOrSubPath",
        "Function un.RemoveManagedDir",
        "Function un.RemoveAppDir",
        'Push "$un_LocalDataDir\\.venv"',
        'Push "$un_LocalDataDir\\models"',
        'Push "$un_LocalDataDir\\logs"',
        'Push "$un_LocalDataDir\\uv"',
        'Push "$un_LocalDataDir\\app"',
        'Delete "$un_ConfigFile"',
        'DeleteRegKey HKCU "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Alchemix"',
        'DeleteRegKey HKCU "Software\\Alchemix"',
    ):
        assert marker in nsi_text, f"Missing NSIS contract marker: {marker}"


# ---------------------------------------------------------------------------
# 4. i18n & Windows SettingsModal contract
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lang", ["cat", "es", "en"])
def test_i18n_uninstall_e36_keys_parity(lang: str) -> None:
    data = json.loads(
        (REPO_ROOT / "frontend" / "src" / "i18n" / f"{lang}.json").read_text(encoding="utf-8")
    )
    uninstall_cfg = data["settings"]["uninstall"]
    for key in ("willDelete", "osManagedNotice", "openAppsSettings", "openAppsSettingsError"):
        val = uninstall_cfg.get(key)
        assert isinstance(val, str) and val.strip(), (
            f"Missing settings.uninstall.{key} in {lang}.json"
        )
    assert "uv/" in uninstall_cfg["willDelete"]


def test_settings_modal_uses_uninstall_via_os_and_open_apps_settings() -> None:
    content = (REPO_ROOT / "frontend" / "src" / "ui" / "SettingsModal.ts").read_text(
        encoding="utf-8"
    )
    assert "uninstallViaOs" in content
    assert "onOpenAppsSettings" in content
    assert "data-open-apps-settings" in content
    assert 't("settings.uninstall.osManagedNotice")' in content
    assert 't("settings.uninstall.openAppsSettings")' in content
    assert 't("settings.uninstall.openAppsSettingsError")' in content
