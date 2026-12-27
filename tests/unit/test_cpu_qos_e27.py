"""Unit and wiring tests for E27 CPU QoS tuning and physical core detection."""

from __future__ import annotations

import ast
import ctypes
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from alchemix.core import cpu_tuning  # noqa: E402
from alchemix.core.cpu_tuning import (  # noqa: E402
    NORMAL_PRIORITY_CLASS,
    PROCESS_POWER_THROTTLING,
    CpuTuningPolicy,
    detect_physical_cpu_cores,
    disable_windows_power_throttling,
)
from alchemix.engines.base import ModelSpec  # noqa: E402
from alchemix.engines.pytorch_backend import PyTorchBackend  # noqa: E402


def _make_fake_kernel32(
    *,
    priority_return: int = 1,
    throttle_return: int = 1,
    priority_side_effect: BaseException | None = None,
    throttle_side_effect: BaseException | None = None,
    handle: int = 0x1234,
) -> mock.MagicMock:
    kernel32 = mock.MagicMock()
    kernel32.GetCurrentProcess.return_value = handle
    if priority_side_effect is not None:
        kernel32.SetPriorityClass.side_effect = priority_side_effect
    else:
        kernel32.SetPriorityClass.return_value = priority_return
    if throttle_side_effect is not None:
        kernel32.SetProcessInformation.side_effect = throttle_side_effect
    else:
        kernel32.SetProcessInformation.return_value = throttle_return
    return kernel32


class TestDisableWindowsPowerThrottling(unittest.TestCase):
    def test_non_windows_returns_noop(self) -> None:
        with mock.patch.object(cpu_tuning.sys, "platform", "linux"):
            result = disable_windows_power_throttling()

        self.assertFalse(result["applied"])
        self.assertFalse(result["priority_set"])
        self.assertFalse(result["throttling_disabled"])
        self.assertEqual(result["reason"], "non-windows")

    def test_mocked_windows_applies_priority_and_disables_throttling(self) -> None:
        fake_kernel32 = _make_fake_kernel32(priority_return=1, throttle_return=1, handle=0xABCD)
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = disable_windows_power_throttling()

        self.assertTrue(result["applied"])
        self.assertTrue(result["priority_set"])
        self.assertTrue(result["throttling_disabled"])
        self.assertIsNone(result["error"])

        fake_kernel32.SetPriorityClass.assert_called_once()
        prio_args = fake_kernel32.SetPriorityClass.call_args.args
        self.assertEqual(prio_args[0], 0xABCD)
        self.assertEqual(prio_args[1], NORMAL_PRIORITY_CLASS)
        self.assertEqual(prio_args[1], 0x20)

        fake_kernel32.SetProcessInformation.assert_called_once()
        info_args = fake_kernel32.SetProcessInformation.call_args.args
        self.assertEqual(info_args[0], 0xABCD)
        self.assertEqual(info_args[1], PROCESS_POWER_THROTTLING)
        self.assertEqual(info_args[1], 4)

    def test_win32_calls_returning_zero_do_not_raise(self) -> None:
        fake_kernel32 = _make_fake_kernel32(priority_return=0, throttle_return=0)
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = disable_windows_power_throttling()

        self.assertFalse(result["applied"])
        self.assertFalse(result["priority_set"])
        self.assertFalse(result["throttling_disabled"])
        self.assertIsNotNone(result["error"])
        self.assertIn("SetPriorityClass returned 0", result["error"])
        self.assertIn("SetProcessInformation returned 0", result["error"])

    def test_win32_calls_raising_oserror_do_not_raise(self) -> None:
        fake_kernel32 = _make_fake_kernel32(
            priority_side_effect=OSError("access denied"),
            throttle_side_effect=OSError("unsupported"),
        )
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = disable_windows_power_throttling()

        self.assertFalse(result["applied"])
        self.assertFalse(result["priority_set"])
        self.assertFalse(result["throttling_disabled"])
        self.assertIsNotNone(result["error"])
        self.assertIn("access denied", result["error"])
        self.assertIn("unsupported", result["error"])


class TestDetectPhysicalCpuCores(unittest.TestCase):
    def test_live_host_returns_valid_positive_count(self) -> None:
        cores = detect_physical_cpu_cores()
        logical = os.cpu_count()
        self.assertIsInstance(cores, int)
        self.assertGreaterEqual(cores, 1)
        if logical is not None:
            self.assertLessEqual(cores, logical)

    def test_windows_api_failure_falls_back_to_half_logical(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_kernel32.GetLogicalProcessorInformation.return_value = 0
        fake_kernel32.GetLastError.return_value = 0
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
            mock.patch.object(cpu_tuning.os, "cpu_count", return_value=16),
        ):
            cores = detect_physical_cpu_cores()

        self.assertEqual(cores, max(1, 16 // 2))

    def test_windows_api_oserror_falls_back_to_at_least_one(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_kernel32.GetLogicalProcessorInformation.side_effect = OSError("boom")
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
            mock.patch.object(cpu_tuning.os, "cpu_count", return_value=1),
        ):
            cores = detect_physical_cpu_cores()

        self.assertEqual(cores, 1)

    def test_linux_proc_cpuinfo_counts_distinct_physical_and_core_ids(self) -> None:
        fake_cpuinfo = "\n".join(
            [
                "processor\t: 0",
                "physical id\t: 0",
                "core id\t\t: 0",
                "",
                "processor\t: 1",
                "physical id\t: 0",
                "core id\t\t: 0",
                "",
                "processor\t: 2",
                "physical id\t: 0",
                "core id\t\t: 1",
                "",
                "processor\t: 3",
                "physical id\t: 1",
                "core id\t\t: 0",
                "",
                "processor\t: 4",
                "physical id\t: 1",
                "core id\t\t: 0",
                "",
                "processor\t: 5",
                "physical id\t: 1",
                "core id\t\t: 2",
                "",
            ]
        )

        def _fake_open(path: str, *args: object, **kwargs: object) -> io.StringIO:
            self.assertEqual(path, "/proc/cpuinfo")
            return io.StringIO(fake_cpuinfo)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "linux"),
            mock.patch("builtins.open", side_effect=_fake_open),
        ):
            cores = detect_physical_cpu_cores()

        # Distinct pairs: (0, 0), (0, 1), (1, 0), (1, 2) -> 4
        self.assertEqual(cores, 4)


class TestWiringChecks(unittest.TestCase):
    def test_pytorch_backend_load_model_cpu_sets_num_threads(self) -> None:
        fake_torch = mock.MagicMock()
        fake_torch.__version__ = "2.5.0+cpu"
        fake_torch.Tensor = type("Tensor", (), {})
        fake_torch.get_num_threads.return_value = 12
        fake_policy = CpuTuningPolicy(
            num_threads=12,
            interop_threads=1,
            affinity_mask=None,
            mdxc_overlap=2,
            demucs_shifts=1,
            strategy="hybrid_pcores",
        )

        fake_sep_mod = types.ModuleType("audio_separator.separator")

        class _FakeSeparator:
            def __init__(self, **kwargs: object) -> None:
                pass

            def load_model(self, model_filename: str) -> None:
                pass

        fake_sep_mod.Separator = _FakeSeparator  # type: ignore[attr-defined]
        fake_audio_sep = types.ModuleType("audio_separator")
        fake_audio_sep.separator = fake_sep_mod  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "model.th"
            ckpt.write_bytes(b"stub")
            spec = ModelSpec(
                model_id="test_model",
                local_path=ckpt,
                engine_preference=("pytorch",),
                sample_rate=44100,
                stems=("vocals", "other"),
            )
            backend = PyTorchBackend(device="cpu")
            with (
                mock.patch.dict(
                    sys.modules,
                    {
                        "torch": fake_torch,
                        "audio_separator": fake_audio_sep,
                        "audio_separator.separator": fake_sep_mod,
                    },
                ),
                mock.patch(
                    "alchemix.engines.pytorch_backend.compute_cpu_tuning_policy",
                    return_value=fake_policy,
                ) as mock_policy,
            ):
                backend.load_model(spec)

        mock_policy.assert_called_once_with()
        fake_torch.set_num_threads.assert_called_once_with(12)

    def test_jobs_subprocess_worker_entry_calls_disable_windows_power_throttling(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        jobs_path = repo_root / "src" / "alchemix" / "core" / "jobs.py"
        tree = ast.parse(jobs_path.read_text(encoding="utf-8"), filename=str(jobs_path))

        worker_fn = None
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == "_subprocess_worker_entry":
                worker_fn = node
                break

        self.assertIsNotNone(worker_fn, "_subprocess_worker_entry not found in jobs.py")
        assert worker_fn is not None

        called_names = set()
        for node in ast.walk(worker_fn):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    called_names.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    called_names.add(node.func.attr)

        self.assertIn("disable_windows_power_throttling", called_names)


if __name__ == "__main__":
    unittest.main()
