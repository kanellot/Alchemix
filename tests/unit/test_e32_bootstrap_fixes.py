"""Unit tests for E32: Windows bootstrap alpha fixes (B01, B02, B03, B04)."""

from __future__ import annotations

import ast
import importlib.machinery
import importlib.util
import logging
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
for _path in (ROOT, ROOT / "src"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from launcher import bootstrap, entrypoint, progress_window  # noqa: E402
from launcher.detect_hardware import HardwareProfile  # noqa: E402

from alchemix.engines import pytorch_backend  # noqa: E402

detect_hardware_mod = importlib.import_module("launcher.detect_hardware")


def _make_cuda_profile() -> HardwareProfile:
    return HardwareProfile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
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


def _setup_project_and_venv(
    tmp: str,
    *,
    create_venv_python: bool = True,
    write_matching_hash: bool = True,
) -> tuple[Path, Path, Path, Path]:
    root = Path(tmp)
    project_dir = root / "app"
    data_dir = root / "data"
    venv_dir = data_dir / ".venv"
    project_dir.mkdir(parents=True, exist_ok=True)
    lock_path = project_dir / "uv.lock"
    lock_path.write_text("version = 1\n", encoding="utf-8")
    venv_dir.mkdir(parents=True, exist_ok=True)
    venv_python = bootstrap.get_venv_python(venv_dir)
    if create_venv_python:
        venv_python.parent.mkdir(parents=True, exist_ok=True)
        venv_python.write_bytes(b"fake-python")
    if write_matching_hash:
        digest = bootstrap.compute_file_sha256(lock_path)
        (venv_dir / bootstrap.LOCK_HASH_FILENAME).write_text(digest + "\n", encoding="utf-8")
    return project_dir, data_dir, venv_dir, venv_python


class TestB04OnnxRuntimeStub(unittest.TestCase):
    """Verify _ensure_onnxruntime_stub registers a safe stub only when onnxruntime is absent."""

    def test_registers_stub_when_missing_and_find_spec_succeeds(self) -> None:
        had_mod = "onnxruntime" in sys.modules
        orig_mod = sys.modules.pop("onnxruntime", None)
        try:
            real_find_spec = importlib.util.find_spec

            def fake_find_spec(name: str, package: str | None = None):  # type: ignore[no-untyped-def]
                if name == "onnxruntime" and name not in sys.modules:
                    return None
                return real_find_spec(name, package)

            with mock.patch.object(importlib.util, "find_spec", side_effect=fake_find_spec):
                pytorch_backend._ensure_onnxruntime_stub()
                stub = sys.modules.get("onnxruntime")
                self.assertIsNotNone(stub)
                assert stub is not None
                self.assertIsNotNone(stub.__spec__)
                self.assertIs(stub.__alchemix_stub__, True)
                self.assertIsNone(stub.preload_dlls())
                self.assertIsNone(stub.preload_dlls("cuda", directory="C:/fake"))
                self.assertEqual(stub.get_available_providers(), [])
                found_spec = importlib.util.find_spec("onnxruntime")
                self.assertIsNotNone(found_spec)
        finally:
            sys.modules.pop("onnxruntime", None)
            if had_mod and orig_mod is not None:
                sys.modules["onnxruntime"] = orig_mod

    def test_does_not_overwrite_existing_module_in_sys_modules(self) -> None:
        sentinel = types.ModuleType("onnxruntime")
        sentinel.marker = "real-module"  # type: ignore[attr-defined]
        had_mod = "onnxruntime" in sys.modules
        orig_mod = sys.modules.get("onnxruntime")
        sys.modules["onnxruntime"] = sentinel
        try:
            with mock.patch.object(importlib.util, "find_spec") as find_spec_mock:
                pytorch_backend._ensure_onnxruntime_stub()
            self.assertIs(sys.modules.get("onnxruntime"), sentinel)
            self.assertFalse(hasattr(sys.modules["onnxruntime"], "__alchemix_stub__"))
            find_spec_mock.assert_not_called()
        finally:
            if had_mod and orig_mod is not None:
                sys.modules["onnxruntime"] = orig_mod
            else:
                sys.modules.pop("onnxruntime", None)

    def test_does_not_register_stub_when_find_spec_finds_package(self) -> None:
        had_mod = "onnxruntime" in sys.modules
        orig_mod = sys.modules.pop("onnxruntime", None)
        fake_spec = importlib.machinery.ModuleSpec("onnxruntime", loader=None)
        try:
            with mock.patch.object(importlib.util, "find_spec", return_value=fake_spec):
                pytorch_backend._ensure_onnxruntime_stub()
            self.assertNotIn("onnxruntime", sys.modules)
        finally:
            sys.modules.pop("onnxruntime", None)
            if had_mod and orig_mod is not None:
                sys.modules["onnxruntime"] = orig_mod


class TestB01TailExcerptAndRedaction(unittest.TestCase):
    """Verify smoke-test stderr logging preserves root cause tail and redacts secrets first."""

    def test_tail_excerpt_boundary_conditions(self) -> None:
        short = "short error"
        self.assertEqual(bootstrap._tail_excerpt(short, limit=100), short)
        self.assertEqual(bootstrap._tail_excerpt(short, limit=len(short)), short)
        self.assertEqual(bootstrap._tail_excerpt(short, limit=0), "")
        self.assertEqual(bootstrap._tail_excerpt(short, limit=-5), "")

        root_exc = "AttributeError: module 'numpy' has no attribute 'ndarray'"
        long_tb = "Traceback line\n" + ("x" * 1200) + "\n" + root_exc
        excerpt = bootstrap._tail_excerpt(long_tb, limit=1000)
        self.assertTrue(excerpt.startswith("...[truncated]\n"))
        self.assertTrue(excerpt.endswith(root_exc))
        self.assertEqual(len(excerpt) - len("...[truncated]\n"), 1000)

    def test_run_default_smoke_test_redacts_before_truncating_and_keeps_tail(self) -> None:
        secret_boundary = "SUPERSECRETBOUNDARY012345678901234567890"
        secret_tail = "TAILSECRET456789"
        root_exc = "AttributeError: module 'numpy' has no attribute 'ndarray'"
        # Place secret_boundary across the 1000-char tail boundary (965 chars follow it,
        # secret itself is 40 chars) so redacting AFTER truncation would lose "Authorization:"
        # and leak the trailing digits "01234567890".
        tail_after_boundary = "\n" + ("y" * 880) + f"\n?token={secret_tail}\n" + root_exc
        stderr_text = (
            ("a" * 300) + f"\nAuthorization: Bearer {secret_boundary}" + tail_after_boundary
        )
        fake_completed = subprocess.CompletedProcess(
            args=["python", "-c", "..."],
            returncode=1,
            stdout="",
            stderr=stderr_text,
        )
        with (
            mock.patch.object(bootstrap.subprocess, "run", return_value=fake_completed),
            self.assertLogs("alchemix.launcher.bootstrap", level=logging.WARNING) as cm,
        ):
            ok, reason, returned_stderr = bootstrap._run_default_smoke_test(
                Path("python.exe"), "cuda"
            )

        self.assertFalse(ok)
        self.assertEqual(reason, "env_corrupt")
        self.assertEqual(returned_stderr, stderr_text)
        joined = "\n".join(cm.output)
        self.assertIn("...[truncated]", joined)
        self.assertIn(root_exc, joined)
        self.assertEqual(joined.count("[REDACTED]"), 2)
        self.assertNotIn("01234567890", joined)
        self.assertNotIn(secret_boundary, joined)
        self.assertNotIn(secret_tail, joined)


class TestB02CorruptVenvRecovery(unittest.TestCase):
    """Verify targeted reinstall, clean .venv recreation, safety guards, and real fallback."""

    def test_extract_corrupt_package_name(self) -> None:
        self.assertEqual(
            bootstrap._extract_corrupt_package_name(
                "AttributeError: module 'numpy' has no attribute 'ndarray'"
            ),
            "numpy",
        )
        self.assertEqual(
            bootstrap._extract_corrupt_package_name(
                "ModuleNotFoundError: No module named 'scipy.signal'"
            ),
            "scipy",
        )
        self.assertEqual(
            bootstrap._extract_corrupt_package_name(
                "AttributeError: module 'torch.nn' has no attribute 'Linear'"
            ),
            "torch",
        )
        self.assertIsNone(bootstrap._extract_corrupt_package_name("No module named '-bad'"))
        self.assertIsNone(bootstrap._extract_corrupt_package_name("No module named 'foo bar'"))
        self.assertIsNone(bootstrap._extract_corrupt_package_name("No module named '..evil'"))
        self.assertIsNone(bootstrap._extract_corrupt_package_name(""))

    def test_targeted_reinstall_keeps_cuda_backend_without_deleting_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir, data_dir, _venv_dir, _venv_python = _setup_project_and_venv(tmp)
            commands: list[list[str]] = []

            def runner(cmd, _cwd):  # type: ignore[no-untyped-def]
                commands.append(list(cmd))
                return 0

            smoke_results = iter(
                [
                    (
                        False,
                        "env_corrupt",
                        "AttributeError: module 'numpy' has no attribute 'ndarray'",
                    ),
                    (True, "ok", ""),
                ]
            )

            with (
                mock.patch.object(
                    bootstrap, "_run_default_smoke_test", side_effect=lambda *_: next(smoke_results)
                ),
                mock.patch.object(bootstrap.shutil, "rmtree") as rmtree_mock,
            ):
                result = bootstrap.bootstrap_environment(
                    project_dir=project_dir,
                    data_dir=data_dir,
                    profile=_make_cuda_profile(),
                    uv_executable="uv",
                    command_runner=runner,
                )

            self.assertEqual(result.backend, "cuda")
            self.assertEqual(result.requested_backend, "cuda")
            self.assertFalse(result.degraded)
            self.assertTrue(result.synced)
            rmtree_mock.assert_not_called()
            self.assertEqual(len(commands), 1)
            self.assertEqual(
                commands[0],
                [
                    "uv",
                    "sync",
                    "--frozen",
                    "--no-default-groups",
                    "--extra",
                    "cuda",
                    "--reinstall-package",
                    "numpy",
                ],
            )

    def test_reinstall_failure_recreates_venv_preserving_models_and_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(tmp)
            stale_marker = venv_dir / "corrupt_marker.txt"
            stale_marker.write_text("stale", encoding="utf-8")

            models_file = data_dir / "models" / "light" / "weights.ckpt"
            models_file.parent.mkdir(parents=True, exist_ok=True)
            models_file.write_bytes(b"user-weights")
            config_file = data_dir / "config.json"
            config_file.write_text('{"language": "cat"}', encoding="utf-8")

            commands: list[list[str]] = []

            def runner(cmd, _cwd):  # type: ignore[no-untyped-def]
                cmd_list = list(cmd)
                commands.append(cmd_list)
                if "--reinstall-package" in cmd_list:
                    return 1
                if "sync" in cmd_list:
                    py_path = bootstrap.get_venv_python(venv_dir)
                    py_path.parent.mkdir(parents=True, exist_ok=True)
                    py_path.write_bytes(b"fresh-python")
                return 0

            smoke_results = iter(
                [
                    (
                        False,
                        "env_corrupt",
                        "AttributeError: module 'numpy' has no attribute 'ndarray'",
                    ),
                    (True, "ok", ""),
                ]
            )

            with mock.patch.object(
                bootstrap, "_run_default_smoke_test", side_effect=lambda *_: next(smoke_results)
            ):
                result = bootstrap.bootstrap_environment(
                    project_dir=project_dir,
                    data_dir=data_dir,
                    profile=_make_cuda_profile(),
                    uv_executable="uv",
                    command_runner=runner,
                )

            self.assertEqual(result.backend, "cuda")
            self.assertFalse(result.degraded)
            self.assertTrue(result.synced)
            self.assertFalse(stale_marker.exists())
            self.assertEqual(models_file.read_bytes(), b"user-weights")
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"language": "cat"}')

            sync_cmds = [c for c in commands if "sync" in c]
            self.assertEqual(len(sync_cmds), 2)
            self.assertIn("--reinstall-package", sync_cmds[0])
            self.assertIn("cuda", sync_cmds[0])
            self.assertNotIn("--reinstall-package", sync_cmds[1])
            self.assertIn("cuda", sync_cmds[1])
            self.assertNotIn("cpu", [arg for c in sync_cmds for arg in c])

    def test_still_corrupt_after_repair_raises_without_cpu_downgrade(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(tmp)
            log_path = data_dir / "logs" / "bootstrap.log"
            commands: list[list[str]] = []

            def runner(cmd, _cwd):  # type: ignore[no-untyped-def]
                cmd_list = list(cmd)
                commands.append(cmd_list)
                if "sync" in cmd_list:
                    py_path = bootstrap.get_venv_python(venv_dir)
                    py_path.parent.mkdir(parents=True, exist_ok=True)
                    py_path.write_bytes(b"fresh-python")
                return 0

            with (
                mock.patch.object(
                    bootstrap,
                    "_run_default_smoke_test",
                    return_value=(
                        False,
                        "env_corrupt",
                        "AttributeError: module 'numpy' has no attribute 'ndarray'",
                    ),
                ),
                self.assertRaises(RuntimeError) as ctx,
            ):
                bootstrap.bootstrap_environment(
                    project_dir=project_dir,
                    data_dir=data_dir,
                    profile=_make_cuda_profile(),
                    uv_executable="uv",
                    command_runner=runner,
                    log_path=log_path,
                )

            msg = str(ctx.exception)
            self.assertIn("env_corrupt", msg)
            self.assertIn("AttributeError: module 'numpy' has no attribute 'ndarray'", msg)
            self.assertIn(str(log_path), msg)
            sync_cmds = [c for c in commands if "sync" in c]
            self.assertEqual(len(sync_cmds), 2)
            for cmd in sync_cmds:
                self.assertIn("cuda", cmd)
                self.assertNotIn("cpu", cmd)

    def test_rmtree_guard_refuses_symlink_junction_and_outside_path(self) -> None:
        for case in ("symlink", "junction", "outside"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                project_dir, data_dir, venv_dir, _venv_python = _setup_project_and_venv(tmp)
                outside_dir = Path(tmp) / "outside_venv"
                outside_dir.mkdir()
                real_resolve = Path.resolve

                def fake_resolve(
                    self_path: Path,
                    strict: bool = False,
                    _case: str = case,
                    _venv_dir: Path = venv_dir,
                    _outside_dir: Path = outside_dir,
                    _real_resolve: Any = real_resolve,
                ) -> Path:
                    if _case == "outside" and self_path == _venv_dir:
                        return _outside_dir
                    resolved: Path = _real_resolve(self_path, strict=strict)
                    return resolved

                def fake_is_symlink(
                    self_path: Path,
                    _case: str = case,
                    _venv_dir: Path = venv_dir,
                ) -> bool:
                    return _case == "symlink" and self_path == _venv_dir

                def fake_is_junction(
                    self_path: Path,
                    _case: str = case,
                    _venv_dir: Path = venv_dir,
                ) -> bool:
                    return _case == "junction" and self_path == _venv_dir

                with (
                    mock.patch.object(
                        bootstrap,
                        "_run_default_smoke_test",
                        return_value=(False, "env_corrupt", "broken binary"),
                    ),
                    mock.patch.object(Path, "is_symlink", fake_is_symlink),
                    mock.patch.object(Path, "is_junction", fake_is_junction, create=True),
                    mock.patch.object(Path, "resolve", fake_resolve),
                    mock.patch.object(bootstrap.shutil, "rmtree") as rmtree_mock,
                    self.assertRaises(RuntimeError),
                ):
                    bootstrap.bootstrap_environment(
                        project_dir=project_dir,
                        data_dir=data_dir,
                        profile=_make_cuda_profile(),
                        uv_executable="uv",
                        command_runner=lambda _cmd, _cwd: 0,
                    )

                rmtree_mock.assert_not_called()
                self.assertTrue(venv_dir.exists())

    def test_missing_venv_python_with_matching_hash_triggers_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir, data_dir, _venv_dir, _venv_python = _setup_project_and_venv(
                tmp, create_venv_python=False, write_matching_hash=True
            )
            commands: list[list[str]] = []

            def runner(cmd, _cwd):  # type: ignore[no-untyped-def]
                commands.append(list(cmd))
                return 0

            result = bootstrap.bootstrap_environment(
                project_dir=project_dir,
                data_dir=data_dir,
                profile=_make_cuda_profile(),
                uv_executable="uv",
                command_runner=runner,
                smoke_test=lambda _py, _backend: True,
            )

            self.assertTrue(result.synced)
            self.assertTrue(any(c[:3] == ["uv", "python", "install"] for c in commands))
            self.assertTrue(any("sync" in c and "cuda" in c for c in commands))

    def test_device_unavailable_degrades_cuda_to_cpu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir, data_dir, _venv_dir, _venv_python = _setup_project_and_venv(tmp)
            commands: list[list[str]] = []

            def runner(cmd, _cwd):  # type: ignore[no-untyped-def]
                commands.append(list(cmd))
                return 0

            smoke_results = iter(
                [
                    (False, "device_unavailable", "AssertionError: CUDA unavailable"),
                    (True, "ok", ""),
                ]
            )

            with mock.patch.object(
                bootstrap, "_run_default_smoke_test", side_effect=lambda *_: next(smoke_results)
            ):
                result = bootstrap.bootstrap_environment(
                    project_dir=project_dir,
                    data_dir=data_dir,
                    profile=_make_cuda_profile(),
                    uv_executable="uv",
                    command_runner=runner,
                )

            self.assertTrue(result.degraded)
            self.assertTrue(result.synced)
            self.assertEqual(result.requested_backend, "cuda")
            self.assertEqual(result.backend, "cpu")
            self.assertEqual(
                commands,
                [["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cpu"]],
            )


class TestB03SubprocessWindowAndStatusWindow(unittest.TestCase):
    """Verify CREATE_NO_WINDOW flags, fatal error reporting, and BootstrapStatusWindow."""

    def test_windows_subprocess_kwargs_across_launcher_modules(self) -> None:
        helpers = (
            ("bootstrap", bootstrap._windows_subprocess_kwargs),
            ("detect_hardware", detect_hardware_mod._windows_subprocess_kwargs),
            ("entrypoint", entrypoint._windows_subprocess_kwargs),
        )
        for name, fn in helpers:
            with self.subTest(module=name, platform="win32"):
                expected_flag = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
                with mock.patch.object(sys, "platform", "win32"):
                    self.assertEqual(fn(), {"creationflags": expected_flag})
            for non_win in ("linux", "darwin"):
                with (
                    self.subTest(module=name, platform=non_win),
                    mock.patch.object(sys, "platform", non_win),
                ):
                    self.assertEqual(fn(), {})

    def test_entrypoint_wraps_bootstrap_closes_before_launch_and_handles_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            data_dir.mkdir()
            log_file = data_dir / "logs" / "alchemix_test.log"
            log_file.parent.mkdir(parents=True)
            handler = logging.FileHandler(log_file, encoding="utf-8")
            events: list[str] = []
            captured_on_status: list[object] = []
            captured_run_kwargs: list[dict[str, object]] = []
            fatal_messages: list[str] = []
            update_sentinel = mock.Mock()

            class FakeStatusWindow:
                def __init__(self, initial_message: str = "") -> None:
                    self.initial_message = initial_message
                    self.update = update_sentinel

                def __enter__(self) -> FakeStatusWindow:
                    events.append("window_enter")
                    return self

                def __exit__(self, *_exc: object) -> None:
                    events.append("window_exit")

            def fake_bootstrap(**kwargs: object) -> bootstrap.BootstrapResult:
                events.append("bootstrap")
                captured_on_status.append(kwargs.get("on_status"))
                return bootstrap.BootstrapResult(
                    venv_dir=data_dir / ".venv",
                    python_path=data_dir / ".venv" / "python.exe",
                    backend="cpu",
                    requested_backend="cpu",
                    synced=False,
                    degraded=False,
                    lock_hash="abc",
                )

            def fake_run(_cmd: object, **kwargs: object) -> SimpleNamespace:
                events.append("subprocess_run")
                captured_run_kwargs.append(dict(kwargs))
                return SimpleNamespace(returncode=7)

            with (
                mock.patch.object(entrypoint, "get_managed_data_dir", return_value=data_dir),
                mock.patch.object(entrypoint, "resolve_payload_dir", return_value=root / "payload"),
                mock.patch.object(entrypoint, "sync_payload_to_dir"),
                mock.patch.object(
                    entrypoint, "open_bootstrap_log_if_enabled", return_value=handler
                ),
                mock.patch.object(entrypoint, "find_uv_executable", return_value="uv.exe"),
                mock.patch.object(entrypoint, "BootstrapStatusWindow", FakeStatusWindow),
                mock.patch.object(entrypoint, "bootstrap_environment", side_effect=fake_bootstrap),
                mock.patch.object(entrypoint.subprocess, "run", side_effect=fake_run),
                mock.patch.object(
                    entrypoint, "_show_fatal_error", side_effect=fatal_messages.append
                ),
            ):
                rc = entrypoint.main()

            self.assertEqual(rc, 7)
            self.assertEqual(events, ["window_enter", "bootstrap", "window_exit", "subprocess_run"])
            self.assertEqual(captured_on_status, [update_sentinel])
            if sys.platform == "win32":
                self.assertEqual(
                    captured_run_kwargs[0].get("creationflags"),
                    subprocess.CREATE_NO_WINDOW,
                )
            self.assertEqual(len(fatal_messages), 1)
            self.assertIn("7", fatal_messages[0])
            self.assertIn(str(log_file), fatal_messages[0])
            self.assertTrue(handler.stream is None or handler.stream.closed)

    def test_entrypoint_reports_logs_disabled_when_log_path_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "data"
            data_dir.mkdir()
            fatal_messages: list[str] = []

            class FakeStatusWindow:
                def __init__(self, initial_message: str = "") -> None:
                    del initial_message

                def __enter__(self) -> FakeStatusWindow:
                    return self

                def __exit__(self, *_exc: object) -> None:
                    return None

                def update(self, _message: str) -> None:
                    return None

            fake_result = bootstrap.BootstrapResult(
                venv_dir=data_dir / ".venv",
                python_path=data_dir / ".venv" / "python.exe",
                backend="cpu",
                requested_backend="cpu",
                synced=False,
                degraded=False,
                lock_hash="abc",
            )

            with (
                mock.patch.object(entrypoint, "get_managed_data_dir", return_value=data_dir),
                mock.patch.object(entrypoint, "resolve_payload_dir", return_value=root / "payload"),
                mock.patch.object(entrypoint, "sync_payload_to_dir"),
                mock.patch.object(entrypoint, "open_bootstrap_log_if_enabled", return_value=None),
                mock.patch.object(entrypoint, "find_uv_executable", return_value="uv.exe"),
                mock.patch.object(entrypoint, "BootstrapStatusWindow", FakeStatusWindow),
                mock.patch.object(entrypoint, "bootstrap_environment", return_value=fake_result),
                mock.patch.object(
                    entrypoint.subprocess, "run", return_value=SimpleNamespace(returncode=3)
                ),
                mock.patch.object(
                    entrypoint, "_show_fatal_error", side_effect=fatal_messages.append
                ),
            ):
                rc = entrypoint.main()

            self.assertEqual(rc, 3)
            self.assertEqual(len(fatal_messages), 1)
            self.assertIn("3", fatal_messages[0])
            self.assertIn("Diagnostic logs are disabled.", fatal_messages[0])

    def test_status_window_fast_exit_creates_no_window_and_close_is_idempotent(self) -> None:
        win32_patch = (
            mock.patch.object(progress_window, "_Win32Api")
            if hasattr(progress_window, "_Win32Api")
            else mock.patch.object(progress_window.ctypes, "WinDLL")
        )
        with win32_patch as api_mock:
            window = progress_window.BootstrapStatusWindow(
                initial_message="Starting...", delay_seconds=5.0
            )
            with window:
                window.update("Checking runtime environment...")
            window.close()
            window.close()

        api_mock.assert_not_called()
        self.assertEqual(window._status_text, "Checking runtime environment...")
        self.assertIsNone(window._hwnd)
        self.assertIsNone(window._thread)

    def test_status_window_off_windows_is_noop_and_preserves_status_text(self) -> None:
        with mock.patch.object(sys, "platform", "linux"):
            window = progress_window.BootstrapStatusWindow(initial_message="Init...")
            with window:
                self.assertIsNone(window._thread)
                window.update("Downloading dependencies...")
                self.assertEqual(window._status_text, "Downloading dependencies...")
            window.close()
            window.close()

        self.assertEqual(window._status_text, "Downloading dependencies...")
        self.assertIsNone(window._thread)
        self.assertIsNone(window._hwnd)

    def test_new_launcher_modules_import_only_stdlib(self) -> None:
        allowed_roots = set(sys.stdlib_module_names) | {"launcher", "__future__"}
        for rel_path in ("launcher/entrypoint.py", "launcher/progress_window.py"):
            file_path = ROOT / rel_path
            tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(
                            top, allowed_roots, f"{rel_path} imports non-stdlib: {alias.name}"
                        )
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        continue
                    module_name = node.module or ""
                    top = module_name.split(".")[0]
                    self.assertIn(
                        top, allowed_roots, f"{rel_path} imports non-stdlib: {module_name}"
                    )


if __name__ == "__main__":
    unittest.main()
