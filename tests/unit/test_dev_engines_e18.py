"""Unit tests for E18.3: per-engine dev virtualenv helper (`scripts/dev_engines.py`)."""

from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_local  # noqa: E402
import dev_engines  # noqa: E402


def _make_fake_venv_python(repo_root: Path, rel_venv: str) -> Path:
    venv_python = dev_engines.get_venv_python((repo_root / rel_venv).resolve())
    venv_python.parent.mkdir(parents=True, exist_ok=True)
    venv_python.write_bytes(b"")
    return venv_python


class TestEngineMappingAndParsing(unittest.TestCase):
    """Verify engine -> venv mapping, parse_engines(), and build_sync_command()."""

    def test_engine_venv_mapping(self) -> None:
        expected = {
            "cuda": ".venv",
            "cpu": ".venv-cpu",
            "rocm": ".venv-rocm",
            "xpu": ".venv-xpu",
        }
        self.assertEqual(dev_engines.ENGINE_VENV_DIRS, expected)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for engine, rel_dir in expected.items():
                self.assertEqual(
                    dev_engines.get_engine_venv_dir(engine, root),
                    (root / rel_dir).resolve(),
                )
            with self.assertRaises(ValueError):
                dev_engines.get_engine_venv_dir("directml", root)

    def test_parse_engines(self) -> None:
        self.assertEqual(dev_engines.parse_engines(None), ["cuda", "cpu"])
        self.assertEqual(
            dev_engines.parse_engines(None, include_rocm=True),
            ["cuda", "cpu", "rocm"],
        )
        self.assertEqual(
            dev_engines.parse_engines(None, include_xpu=True),
            ["cuda", "cpu", "xpu"],
        )
        self.assertEqual(
            dev_engines.parse_engines(None, include_rocm=True, include_xpu=True),
            ["cuda", "cpu", "rocm", "xpu"],
        )
        self.assertEqual(
            dev_engines.parse_engines("cpu, cuda, CPU, rocm, cuda"),
            ["cpu", "cuda", "rocm"],
        )
        self.assertEqual(
            dev_engines.parse_engines("xpu,cpu,xpu", include_xpu=True),
            ["xpu", "cpu"],
        )
        with self.assertRaises(ValueError):
            dev_engines.parse_engines("cuda,unknown")
        with self.assertRaises(ValueError):
            dev_engines.parse_engines("   ,  ")

    def test_build_sync_command(self) -> None:
        for engine in ("cuda", "cpu", "rocm", "xpu"):
            dev_cmd = dev_engines.build_sync_command(engine, include_dev=True, uv_exe="uv")
            self.assertEqual(dev_cmd, ["uv", "sync", "--frozen", "--dev", "--extra", engine])

            nodev_cmd = dev_engines.build_sync_command(
                engine, include_dev=False, uv_exe="/opt/uv"
            )
            self.assertEqual(
                nodev_cmd,
                ["/opt/uv", "sync", "--frozen", "--no-default-groups", "--extra", engine],
            )

        with self.assertRaises(ValueError):
            dev_engines.build_sync_command("invalid")


class TestCmdSetup(unittest.TestCase):
    """Verify cmd_setup env propagation, dry-run behavior, and missing uv handling."""

    def test_cmd_setup_sets_uv_project_environment_per_engine(self) -> None:
        parser = dev_engines.build_parser()
        args = parser.parse_args(["setup", "--engines", "cuda,cpu,rocm,xpu"])
        completed = subprocess.CompletedProcess(args=[], returncode=0)

        with (
            mock.patch.object(dev_engines.shutil, "which", return_value="uv"),
            mock.patch.object(dev_engines.subprocess, "run", return_value=completed) as run_mock,
            redirect_stdout(io.StringIO()),
        ):
            rc = dev_engines.cmd_setup(args)

        self.assertEqual(rc, 0)
        self.assertEqual(run_mock.call_count, 4)

        expected_pairs = [
            ("cuda", ".venv"),
            ("cpu", ".venv-cpu"),
            ("rocm", ".venv-rocm"),
            ("xpu", ".venv-xpu"),
        ]
        for call, (engine, rel_dir) in zip(run_mock.call_args_list, expected_pairs, strict=True):
            cmd = call.args[0]
            env = call.kwargs["env"]
            self.assertEqual(cmd, ["uv", "sync", "--frozen", "--dev", "--extra", engine])
            self.assertEqual(
                env["UV_PROJECT_ENVIRONMENT"],
                str((dev_engines.REPO_ROOT / rel_dir).resolve()),
            )

    def test_cmd_setup_no_dev_flag(self) -> None:
        parser = dev_engines.build_parser()
        args = parser.parse_args(["setup", "--engines", "cpu", "--no-dev"])
        completed = subprocess.CompletedProcess(args=[], returncode=0)

        with (
            mock.patch.object(dev_engines.shutil, "which", return_value="uv"),
            mock.patch.object(dev_engines.subprocess, "run", return_value=completed) as run_mock,
            redirect_stdout(io.StringIO()),
        ):
            rc = dev_engines.cmd_setup(args)

        self.assertEqual(rc, 0)
        cmd = run_mock.call_args.args[0]
        self.assertEqual(cmd, ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cpu"])

    def test_cmd_setup_dry_run_skips_subprocess(self) -> None:
        parser = dev_engines.build_parser()
        args = parser.parse_args(["setup", "--dry-run", "--include-rocm", "--include-xpu"])
        stdout = io.StringIO()

        with (
            mock.patch.object(dev_engines.shutil, "which", return_value=None),
            mock.patch.object(dev_engines.subprocess, "run") as run_mock,
            redirect_stdout(stdout),
        ):
            rc = dev_engines.cmd_setup(args)

        self.assertEqual(rc, 0)
        run_mock.assert_not_called()
        out = stdout.getvalue()
        for rel_dir in (".venv", ".venv-cpu", ".venv-rocm", ".venv-xpu"):
            self.assertIn(rel_dir, out)

    def test_cmd_setup_missing_uv_exits_nonzero(self) -> None:
        parser = dev_engines.build_parser()
        args = parser.parse_args(["setup", "--engines", "cpu"])
        stderr = io.StringIO()

        with (
            mock.patch.object(dev_engines.shutil, "which", return_value=None),
            mock.patch.object(dev_engines.subprocess, "run") as run_mock,
            redirect_stderr(stderr),
        ):
            rc = dev_engines.cmd_setup(args)

        self.assertNotEqual(rc, 0)
        run_mock.assert_not_called()
        self.assertIn("uv", stderr.getvalue())


class TestCmdStatusAndProbe(unittest.TestCase):
    """Verify cmd_status table reporting and _probe_engine_venv error handling."""

    def test_probe_engine_venv_handles_timeout_and_oserror(self) -> None:
        fake_py = Path("fake_python.exe")

        with mock.patch.object(
            dev_engines.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(cmd=[str(fake_py)], timeout=5.0),
        ):
            result = dev_engines._probe_engine_venv(fake_py, timeout=5.0)
        self.assertIn("error", result)
        self.assertIn("timed out", result["error"])

        with mock.patch.object(
            dev_engines.subprocess,
            "run",
            side_effect=OSError("cannot execute binary"),
        ):
            result = dev_engines._probe_engine_venv(fake_py)
        self.assertIn("error", result)
        self.assertIn("cannot execute binary", result["error"])

    def test_cmd_status_reports_missing_ready_and_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp).resolve()
            _make_fake_venv_python(fake_root, ".venv")
            _make_fake_venv_python(fake_root, ".venv-cpu")

            def fake_probe(venv_python: Path, *, timeout: float = 30.0) -> dict[str, object]:
                if ".venv-cpu" in str(venv_python):
                    return {"error": "probe timed out after 30s"}
                return {
                    "torch": "2.6.0+cu124",
                    "cuda_available": True,
                    "xpu_available": False,
                    "mps_available": False,
                }

            stdout = io.StringIO()
            stderr = io.StringIO()
            parser = dev_engines.build_parser()
            args = parser.parse_args(["status"])

            with (
                mock.patch.object(dev_engines, "REPO_ROOT", fake_root),
                mock.patch.object(dev_engines, "_probe_engine_venv", side_effect=fake_probe),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
            ):
                rc = dev_engines.cmd_status(args)

        self.assertEqual(rc, 0)
        out = stdout.getvalue()
        self.assertIn("ready", out)
        self.assertIn("2.6.0+cu124 (cuda=True, xpu=False, mps=False)", out)
        self.assertIn("missing", out)
        self.assertIn("error", out)
        self.assertIn("probe timed out after 30s", stderr.getvalue())


class TestCmdRun(unittest.TestCase):
    """Verify cmd_run env override, extra args forwarding, and missing venv error."""

    def test_cmd_run_sets_backend_override_and_forwards_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp).resolve()
            venv_py = _make_fake_venv_python(fake_root, ".venv-rocm")
            completed = subprocess.CompletedProcess(args=[], returncode=0)
            parser = dev_engines.build_parser()
            args = parser.parse_args(["run", "rocm", "--", "--port", "8123"])

            with (
                mock.patch.object(dev_engines, "REPO_ROOT", fake_root),
                mock.patch.object(dev_engines.subprocess, "run", return_value=completed) as run_mock,
            ):
                rc = dev_engines.cmd_run(args)

        self.assertEqual(rc, 0)
        run_mock.assert_called_once()
        cmd = run_mock.call_args.args[0]
        env = run_mock.call_args.kwargs["env"]
        self.assertEqual(cmd, [str(venv_py), "-m", "alchemix.app", "--port", "8123"])
        self.assertEqual(env["ALCHEMIX_BACKEND_OVERRIDE"], "rocm")

    def test_cmd_run_missing_venv_returns_nonzero_with_helpful_message(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp).resolve()
            parser = dev_engines.build_parser()
            args = parser.parse_args(["run", "xpu"])
            stderr = io.StringIO()

            with (
                mock.patch.object(dev_engines, "REPO_ROOT", fake_root),
                mock.patch.object(dev_engines.subprocess, "run") as run_mock,
                redirect_stderr(stderr),
            ):
                rc = dev_engines.cmd_run(args)

        self.assertNotEqual(rc, 0)
        run_mock.assert_not_called()
        err = stderr.getvalue()
        self.assertIn("xpu", err)
        self.assertIn("dev_engines.py setup --engines xpu", err)


class TestReleaseExclusionAndGitignore(unittest.TestCase):
    """Verify scripts/dev_engines.py is excluded from releases and .venv-*/ is gitignored."""

    def test_collect_release_files_excludes_dev_engines(self) -> None:
        rel_paths = [rel for _, rel in build_local.collect_release_files(ROOT)]
        self.assertNotIn("scripts/dev_engines.py", rel_paths)

    def test_gitignore_ignores_per_engine_venvs(self) -> None:
        lines = [
            line.strip()
            for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        ]
        self.assertIn(".venv-*/", lines)


if __name__ == "__main__":
    unittest.main()
