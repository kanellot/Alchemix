"""Unit tests for E21: frozen entrypoint, payload sync, uv discovery, and bootstrap env."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from launcher import bootstrap, entrypoint  # noqa: E402
from launcher.detect_hardware import HardwareProfile  # noqa: E402


class TestFindUvExecutable(unittest.TestCase):
    """Verify bundled uv lookup order, PATH fallback, and missing error."""

    def test_prefers_bundled_uv_in_search_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            search_dir = Path(tmp)
            exe_name = "uv.exe" if sys.platform == "win32" else "uv"
            bundled = search_dir / exe_name
            bundled.write_bytes(b"fake-uv")
            if sys.platform != "win32":
                bundled.chmod(bundled.stat().st_mode | stat.S_IXUSR)

            with mock.patch.object(bootstrap.shutil, "which", return_value="/usr/bin/uv"):
                found = bootstrap.find_uv_executable(search_dirs=(search_dir,))
            self.assertEqual(Path(found).resolve(), bundled.resolve())

    def test_falls_back_to_which_when_not_bundled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_dir = Path(tmp)
            with (
                mock.patch.object(bootstrap.sys, "_MEIPASS", str(empty_dir), create=True),
                mock.patch.object(bootstrap.shutil, "which", return_value="C:/bin/uv.exe"),
            ):
                found = bootstrap.find_uv_executable(search_dirs=(empty_dir,))
            self.assertEqual(found, "C:/bin/uv.exe")

    def test_raises_when_uv_missing_everywhere(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty_dir = Path(tmp)
            with (
                mock.patch.object(bootstrap.sys, "_MEIPASS", str(empty_dir), create=True),
                mock.patch.object(bootstrap.shutil, "which", return_value=None),
                mock.patch.object(bootstrap.sys, "executable", str(empty_dir / "python.exe")),
                self.assertRaises(FileNotFoundError),
            ):
                bootstrap.find_uv_executable(search_dirs=(empty_dir,))


class TestSyncPayloadToDir(unittest.TestCase):
    """Verify payload sync preserves user state, handles read-only files, and skips self-copy."""

    def test_copies_payload_and_preserves_user_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload_dir = root / "payload"
            app_dir = root / "app"

            (payload_dir / "src" / "alchemix").mkdir(parents=True)
            (payload_dir / "src" / "alchemix" / "__init__.py").write_text("v1", encoding="utf-8")
            (payload_dir / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
            (payload_dir / "models").mkdir(parents=True)
            (payload_dir / "models" / "bad.ckpt").write_bytes(b"should-not-copy")
            (payload_dir / "config.json").write_text('{"language":"en"}', encoding="utf-8")
            (payload_dir / ".venv").mkdir(parents=True)
            (payload_dir / ".venv" / "marker").write_text("bad", encoding="utf-8")

            (app_dir / "models" / "light").mkdir(parents=True)
            model_file = app_dir / "models" / "light" / "weights.ckpt"
            model_file.write_bytes(b"user-weights")
            config_file = app_dir / "config.json"
            config_file.write_text('{"language":"cat"}', encoding="utf-8")
            (app_dir / ".venv").mkdir(parents=True)
            venv_marker = app_dir / ".venv" / "marker"
            venv_marker.write_text("user-venv", encoding="utf-8")

            entrypoint.sync_payload_to_dir(payload_dir, app_dir)

            self.assertEqual(
                (app_dir / "src" / "alchemix" / "__init__.py").read_text(encoding="utf-8"),
                "v1",
            )
            self.assertEqual(
                (app_dir / "pyproject.toml").read_text(encoding="utf-8"), "[project]\n"
            )
            self.assertFalse((app_dir / "models" / "bad.ckpt").exists())
            self.assertEqual(model_file.read_bytes(), b"user-weights")
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"language":"cat"}')
            self.assertEqual(venv_marker.read_text(encoding="utf-8"), "user-venv")

    def test_handles_read_only_source_and_destination_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            payload_dir = root / "payload"
            app_dir = root / "app"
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
                self.assertEqual(dst_file.read_text(encoding="utf-8"), "new-lock")
                self.assertTrue(bool(dst_file.stat().st_mode & stat.S_IWUSR))
            finally:
                for p in (src_file, dst_file):
                    if p.exists():
                        p.chmod(stat.S_IWUSR | stat.S_IRUSR)

    def test_skips_self_copy_when_payload_equals_app_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_dir = Path(tmp) / "app"
            app_dir.mkdir()
            sentinel = app_dir / "keep.txt"
            sentinel.write_text("ok", encoding="utf-8")

            with mock.patch.object(entrypoint, "_copy_writable") as copy_mock:
                result = entrypoint.sync_payload_to_dir(app_dir, app_dir)
            self.assertEqual(result, app_dir.resolve())
            copy_mock.assert_not_called()
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "ok")


class TestBootstrapNoDefaultGroupsAndEnv(unittest.TestCase):
    """Verify bootstrap_environment passes --no-default-groups and UV_PROJECT_ENVIRONMENT."""

    def test_uv_sync_passes_no_default_groups_and_project_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project_dir = root / "app"
            data_dir = root / "data"
            project_dir.mkdir()
            (project_dir / "uv.lock").write_text("version = 1\n", encoding="utf-8")

            hw = HardwareProfile(
                os_name="windows",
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

            recorded: list[
                tuple[list[str], str | None, dict[str, str] | None, dict[str, object]]
            ] = []

            def fake_run(cmd, cwd=None, env=None, check=False, **kwargs):  # type: ignore[no-untyped-def]
                del check
                recorded.append(
                    (list(cmd), cwd, dict(env) if env is not None else None, dict(kwargs))
                )
                return SimpleNamespace(returncode=0)

            with mock.patch.object(bootstrap.subprocess, "run", side_effect=fake_run):
                result = bootstrap.bootstrap_environment(
                    project_dir=project_dir,
                    data_dir=data_dir,
                    profile=hw,
                    uv_executable="C:/bundled/uv.exe",
                    smoke_test=lambda _py, _backend: True,
                )

            sync_calls = [entry for entry in recorded if "sync" in entry[0]]
            self.assertEqual(len(sync_calls), 1)
            sync_cmd, _sync_cwd, sync_env, sync_kwargs = sync_calls[0]
            self.assertIn("--no-default-groups", sync_cmd)
            self.assertIn("--frozen", sync_cmd)
            self.assertIn("--extra", sync_cmd)
            self.assertEqual(sync_cmd[0], "C:/bundled/uv.exe")
            self.assertIsNotNone(sync_env)
            assert sync_env is not None
            self.assertEqual(sync_env.get("UV_PROJECT_ENVIRONMENT"), str(data_dir / ".venv"))
            self.assertEqual(sync_env.get("PATH"), os.environ.get("PATH"))
            if sys.platform == "win32":
                self.assertEqual(sync_kwargs.get("creationflags"), subprocess.CREATE_NO_WINDOW)
            self.assertTrue(result.synced)
            self.assertEqual(result.backend, "cpu")


if __name__ == "__main__":
    unittest.main()
