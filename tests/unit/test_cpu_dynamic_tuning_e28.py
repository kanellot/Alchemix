"""Unit and wiring tests for E28 dynamic CPU topology tuning and affinity."""

from __future__ import annotations

import ast
import ctypes
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = str(_REPO_ROOT / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from alchemix.core import cpu_tuning  # noqa: E402
from alchemix.core.cpu_tuning import (  # noqa: E402
    CPU_DEMUCS_SHIFTS,
    CPU_MDXC_OVERLAP,
    NORMAL_PRIORITY_CLASS,
    CpuTopology,
    CpuTuningPolicy,
    apply_windows_cpu_affinity,
    compute_cpu_tuning_policy,
    detect_cpu_topology,
)
from alchemix.engines.base import ModelSpec  # noqa: E402
from alchemix.engines.pytorch_backend import PyTorchBackend  # noqa: E402


class _FakeSeparator:
    """Stub recording kwargs passed by PyTorchBackend._SoundfileSeparator."""

    init_calls: ClassVar[list[dict[str, object]]] = []
    loaded_filenames: ClassVar[list[str]] = []

    def __init__(self, **kwargs: object) -> None:
        type(self).init_calls.append(dict(kwargs))

    def load_model(self, model_filename: str) -> None:
        type(self).loaded_filenames.append(model_filename)


def _make_fake_audio_separator_modules() -> dict[str, types.ModuleType]:
    sep_mod = types.ModuleType("audio_separator.separator")
    sep_mod.Separator = _FakeSeparator  # type: ignore[attr-defined]
    root_mod = types.ModuleType("audio_separator")
    root_mod.separator = sep_mod  # type: ignore[attr-defined]
    return {
        "audio_separator": root_mod,
        "audio_separator.separator": sep_mod,
    }


def _make_fake_torch(*, cuda_available: bool = False, threads: int = 8) -> mock.MagicMock:
    fake_torch = mock.MagicMock()
    fake_torch.__version__ = "2.5.0+test"
    fake_torch.get_num_threads.return_value = threads
    fake_torch.cuda.is_available.return_value = cuda_available
    return fake_torch


class TestComputeCpuTuningPolicy(unittest.TestCase):
    def test_hybrid_8p_4e_with_mask(self) -> None:
        topo = CpuTopology(
            physical_cores=12,
            logical_cores=20,
            p_cores=8,
            e_cores=4,
            is_hybrid=True,
            p_one_per_core_mask=0x5555,
        )
        policy = compute_cpu_tuning_policy(topo)
        self.assertEqual(policy.strategy, "hybrid_pcores")
        self.assertEqual(policy.num_threads, 8)
        self.assertEqual(policy.affinity_mask, 0x5555)
        self.assertEqual(policy.interop_threads, 1)
        self.assertEqual(policy.mdxc_overlap, 2)
        self.assertEqual(policy.demucs_shifts, 1)

    def test_hybrid_multi_group_without_mask(self) -> None:
        topo = CpuTopology(
            physical_cores=32,
            logical_cores=48,
            p_cores=16,
            e_cores=16,
            is_hybrid=True,
            p_one_per_core_mask=None,
        )
        policy = compute_cpu_tuning_policy(topo)
        self.assertEqual(policy.strategy, "hybrid_pcores")
        self.assertEqual(policy.num_threads, topo.p_cores)
        self.assertIsNone(policy.affinity_mask)
        self.assertEqual(policy.interop_threads, 1)
        self.assertEqual(policy.mdxc_overlap, CPU_MDXC_OVERLAP)
        self.assertEqual(policy.demucs_shifts, CPU_DEMUCS_SHIFTS)

    def test_uniform_topologies(self) -> None:
        cases = [
            (2, "uniform_all", 2),
            (4, "uniform_all", 4),
            (6, "uniform_reserve", 5),
            (8, "uniform_reserve", 7),
            (16, "uniform_reserve", 15),
        ]
        for physical, expected_strategy, expected_threads in cases:
            with self.subTest(physical_cores=physical):
                topo = CpuTopology(
                    physical_cores=physical,
                    logical_cores=physical * 2,
                    p_cores=physical,
                    e_cores=0,
                    is_hybrid=False,
                    p_one_per_core_mask=None,
                )
                policy = compute_cpu_tuning_policy(topo)
                self.assertEqual(policy.strategy, expected_strategy)
                self.assertEqual(policy.num_threads, expected_threads)
                self.assertIsNone(policy.affinity_mask)
                self.assertEqual(policy.interop_threads, 1)
                self.assertEqual(policy.mdxc_overlap, 2)
                self.assertEqual(policy.demucs_shifts, 1)

    def test_degenerate_zero_cores_fallback(self) -> None:
        topo = CpuTopology(
            physical_cores=0,
            logical_cores=0,
            p_cores=0,
            e_cores=0,
            is_hybrid=False,
            p_one_per_core_mask=None,
        )
        policy = compute_cpu_tuning_policy(topo)
        self.assertEqual(policy.strategy, "fallback")
        self.assertEqual(policy.num_threads, 1)
        self.assertIsNone(policy.affinity_mask)
        self.assertEqual(policy.interop_threads, 1)
        self.assertEqual(policy.mdxc_overlap, 2)
        self.assertEqual(policy.demucs_shifts, 1)


class TestDetectCpuTopology(unittest.TestCase):
    def test_live_host_smoke(self) -> None:
        topo = detect_cpu_topology()
        self.assertIsInstance(topo, CpuTopology)
        self.assertGreaterEqual(topo.physical_cores, 1)
        self.assertGreaterEqual(topo.logical_cores, topo.physical_cores)
        self.assertGreaterEqual(topo.p_cores, 1)
        self.assertGreaterEqual(topo.e_cores, 0)


class TestApplyWindowsCpuAffinity(unittest.TestCase):
    def test_invalid_masks_return_false_without_win32_call(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)
        for bad_mask in (None, 0, -1):
            with self.subTest(affinity_mask=bad_mask):
                with (
                    mock.patch.object(cpu_tuning.sys, "platform", "win32"),
                    mock.patch.object(ctypes, "windll", fake_windll, create=True),
                ):
                    result = apply_windows_cpu_affinity(bad_mask)
                self.assertFalse(result)
                fake_kernel32.GetCurrentProcess.assert_not_called()
                fake_kernel32.SetProcessAffinityMask.assert_not_called()

    def test_non_windows_returns_false(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)
        with (
            mock.patch.object(cpu_tuning.sys, "platform", "linux"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = apply_windows_cpu_affinity(0x5555)
        self.assertFalse(result)
        fake_kernel32.SetProcessAffinityMask.assert_not_called()

    def test_mocked_windows_valid_mask_calls_api_and_returns_true(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_kernel32.GetCurrentProcess.return_value = 0x1234
        fake_kernel32.SetProcessAffinityMask.return_value = 1
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = apply_windows_cpu_affinity(0x5555)

        self.assertTrue(result)
        fake_kernel32.GetCurrentProcess.assert_called_once()
        fake_kernel32.SetProcessAffinityMask.assert_called_once()
        proc_arg, mask_arg = fake_kernel32.SetProcessAffinityMask.call_args.args
        self.assertEqual(proc_arg, 0x1234)
        self.assertEqual(mask_arg.value, 0x5555)

    def test_mocked_windows_oserror_returns_false(self) -> None:
        fake_kernel32 = mock.MagicMock()
        fake_kernel32.GetCurrentProcess.return_value = 0x1234
        fake_kernel32.SetProcessAffinityMask.side_effect = OSError("access denied")
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)

        with (
            mock.patch.object(cpu_tuning.sys, "platform", "win32"),
            mock.patch.object(ctypes, "windll", fake_windll, create=True),
        ):
            result = apply_windows_cpu_affinity(0x5555)

        self.assertFalse(result)


class TestPrioritySafety(unittest.TestCase):
    def test_normal_priority_class_is_0x20_not_high_or_realtime(self) -> None:
        self.assertEqual(NORMAL_PRIORITY_CLASS, 0x20)
        self.assertNotEqual(NORMAL_PRIORITY_CLASS, 0x80)  # HIGH_PRIORITY_CLASS
        self.assertNotEqual(NORMAL_PRIORITY_CLASS, 0x100)  # REALTIME_PRIORITY_CLASS


class TestPyTorchBackendCpuOnlyParams(unittest.TestCase):
    def setUp(self) -> None:
        _FakeSeparator.init_calls = []
        _FakeSeparator.loaded_filenames = []

    def test_cpu_device_sets_threads_and_passes_cpu_separator_params(self) -> None:
        policy = CpuTuningPolicy(
            num_threads=8,
            interop_threads=1,
            affinity_mask=0x5555,
            mdxc_overlap=2,
            demucs_shifts=1,
            strategy="hybrid_pcores",
        )
        fake_torch = _make_fake_torch(cuda_available=False, threads=policy.num_threads)
        fake_modules = {"torch": fake_torch, **_make_fake_audio_separator_modules()}

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "model.th"
            ckpt.write_bytes(b"stub")
            spec = ModelSpec(
                model_id="test_cpu_model",
                local_path=ckpt,
                engine_preference=("pytorch",),
                sample_rate=44100,
                stems=("vocals", "other"),
            )
            backend = PyTorchBackend(device="cpu")
            with (
                mock.patch.dict(sys.modules, fake_modules),
                mock.patch(
                    "alchemix.engines.pytorch_backend.compute_cpu_tuning_policy",
                    return_value=policy,
                ) as mock_policy,
            ):
                backend.load_model(spec)

        mock_policy.assert_called_once_with()
        fake_torch.set_num_threads.assert_called_once_with(policy.num_threads)
        self.assertEqual(len(_FakeSeparator.init_calls), 1)
        kwargs = _FakeSeparator.init_calls[0]
        self.assertIn("mdxc_params", kwargs)
        self.assertIn("demucs_params", kwargs)
        self.assertEqual(kwargs["mdxc_params"]["overlap"], 2)  # type: ignore[index]
        self.assertEqual(kwargs["demucs_params"]["shifts"], 1)  # type: ignore[index]
        self.assertEqual(_FakeSeparator.loaded_filenames, ["model.th"])

    def test_cuda_device_does_not_pass_cpu_separator_params(self) -> None:
        fake_torch = _make_fake_torch(cuda_available=True, threads=8)
        fake_modules = {"torch": fake_torch, **_make_fake_audio_separator_modules()}

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "model.th"
            ckpt.write_bytes(b"stub")
            spec = ModelSpec(
                model_id="test_cuda_model",
                local_path=ckpt,
                engine_preference=("pytorch",),
                sample_rate=44100,
                stems=("vocals", "other"),
            )
            backend = PyTorchBackend(device="cuda")
            with (
                mock.patch.dict(sys.modules, fake_modules),
                mock.patch(
                    "alchemix.engines.pytorch_backend.compute_cpu_tuning_policy"
                ) as mock_policy,
            ):
                backend.load_model(spec)

        mock_policy.assert_not_called()
        fake_torch.set_num_threads.assert_not_called()
        self.assertEqual(len(_FakeSeparator.init_calls), 1)
        kwargs = _FakeSeparator.init_calls[0]
        self.assertNotIn("mdxc_params", kwargs)
        self.assertNotIn("demucs_params", kwargs)
        self.assertEqual(_FakeSeparator.loaded_filenames, ["model.th"])


class TestJobsAffinityGuardAst(unittest.TestCase):
    @staticmethod
    def _is_hardware_backend_cpu_test(node: ast.expr) -> bool:
        return (
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "hardware_backend"
            and len(node.ops) == 1
            and isinstance(node.ops[0], ast.Eq)
            and len(node.comparators) == 1
            and isinstance(node.comparators[0], ast.Constant)
            and node.comparators[0].value == "cpu"
        )

    @staticmethod
    def _is_affinity_call(node: ast.AST) -> bool:
        if not isinstance(node, ast.Call):
            return False
        if isinstance(node.func, ast.Name):
            return node.func.id == "apply_windows_cpu_affinity"
        if isinstance(node.func, ast.Attribute):
            return node.func.attr == "apply_windows_cpu_affinity"
        return False

    def test_apply_windows_cpu_affinity_only_called_under_cpu_guard(self) -> None:
        jobs_path = _REPO_ROOT / "src" / "alchemix" / "core" / "jobs.py"
        tree = ast.parse(jobs_path.read_text(encoding="utf-8"), filename=str(jobs_path))

        affinity_calls: list[int] = []
        guarded_calls: list[int] = []

        def _visit(node: ast.AST, in_cpu_if_body: bool) -> None:
            if self._is_affinity_call(node):
                lineno = getattr(node, "lineno", -1)
                affinity_calls.append(lineno)
                if in_cpu_if_body:
                    guarded_calls.append(lineno)
            if isinstance(node, ast.If):
                for child in ast.iter_child_nodes(node.test):
                    _visit(child, in_cpu_if_body)
                body_guarded = in_cpu_if_body or self._is_hardware_backend_cpu_test(node.test)
                for stmt in node.body:
                    _visit(stmt, body_guarded)
                for stmt in node.orelse:
                    _visit(stmt, in_cpu_if_body)
                return
            for child in ast.iter_child_nodes(node):
                _visit(child, in_cpu_if_body)

        _visit(tree, in_cpu_if_body=False)

        self.assertGreaterEqual(
            len(affinity_calls),
            1,
            "Expected at least one apply_windows_cpu_affinity call in jobs.py",
        )
        self.assertEqual(
            affinity_calls,
            guarded_calls,
            f"Found unguarded apply_windows_cpu_affinity call(s) at lines: "
            f"{set(affinity_calls) - set(guarded_calls)}",
        )


if __name__ == "__main__":
    unittest.main()
