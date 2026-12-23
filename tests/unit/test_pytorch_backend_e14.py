"""Unit tests for Epic E14 (E14.2 B02 device check & E14.3 M01/Demucs tqdm forwarding)."""

from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from alchemix.engines.base import ModelSpec
from alchemix.engines.pytorch_backend import (
    PyTorchBackend,
    _forward_tqdm_progress,
    _verify_device_available,
)


def _make_fake_torch(
    version: str = "2.14.1+cpu",
    *,
    cuda_available: bool = False,
    xpu_available: bool = False,
    mps_available: bool | None = False,
) -> types.ModuleType:
    torch_mod = types.ModuleType("torch")
    torch_mod.__version__ = version  # type: ignore[attr-defined]
    torch_mod.set_num_threads = lambda _n: None  # type: ignore[attr-defined]

    cuda_mod = types.SimpleNamespace(is_available=lambda: cuda_available)
    torch_mod.cuda = cuda_mod  # type: ignore[attr-defined]

    xpu_mod = types.SimpleNamespace(is_available=lambda: xpu_available)
    torch_mod.xpu = xpu_mod  # type: ignore[attr-defined]

    backends_ns = types.SimpleNamespace()
    if mps_available is not None:
        backends_ns.mps = types.SimpleNamespace(is_available=lambda: mps_available)
    torch_mod.backends = backends_ns  # type: ignore[attr-defined]
    return torch_mod


class TestVerifyDeviceAvailable(unittest.TestCase):
    """Verify B02 fail-fast device availability checks in _verify_device_available."""

    def test_cuda_unavailable_raises_with_extra_and_version(self) -> None:
        fake_torch = _make_fake_torch("2.14.1+cpu", cuda_available=False)
        with self.assertRaises(RuntimeError) as ctx:
            _verify_device_available(fake_torch, "cuda:0")
        msg = str(ctx.exception)
        self.assertIn("uv sync --extra cuda", msg)
        self.assertIn("2.14.1+cpu", msg)

    def test_rocm_unavailable_raises_with_rocm_extra(self) -> None:
        fake_torch = _make_fake_torch("2.14.1+cpu", cuda_available=False)
        with self.assertRaises(RuntimeError) as ctx:
            _verify_device_available(fake_torch, "rocm:0")
        msg = str(ctx.exception)
        self.assertIn("uv sync --extra rocm", msg)
        self.assertIn("2.14.1+cpu", msg)

    def test_xpu_unavailable_raises_runtime_error(self) -> None:
        fake_torch = _make_fake_torch("2.14.1+cpu", xpu_available=False)
        with self.assertRaises(RuntimeError) as ctx:
            _verify_device_available(fake_torch, "xpu:0")
        self.assertIn("xpu:0", str(ctx.exception))

    def test_cpu_passes_regardless_of_cuda_availability(self) -> None:
        fake_torch = _make_fake_torch("2.14.1+cpu", cuda_available=False)
        _verify_device_available(fake_torch, "cpu")

    def test_load_model_fails_fast_before_constructing_separator(self) -> None:
        fake_torch = _make_fake_torch("2.14.1+cpu", cuda_available=False)
        separator_constructed = False

        class _BoomSeparator:
            def __init__(self, *args: Any, **kwargs: Any) -> None:
                nonlocal separator_constructed
                separator_constructed = True
                raise AssertionError("Separator must not be constructed when CUDA is unavailable")

        fake_audio_sep_pkg = types.ModuleType("audio_separator")
        fake_audio_sep_mod = types.ModuleType("audio_separator.separator")
        fake_audio_sep_mod.Separator = _BoomSeparator  # type: ignore[attr-defined]

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp) / "model.ckpt"
            ckpt.write_bytes(b"stub")
            spec = ModelSpec(
                model_id="test-model",
                local_path=ckpt,
                engine_preference=("pytorch",),
            )
            backend = PyTorchBackend(device="cuda:0")
            with mock.patch.dict(
                sys.modules,
                {
                    "torch": fake_torch,
                    "audio_separator": fake_audio_sep_pkg,
                    "audio_separator.separator": fake_audio_sep_mod,
                },
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    backend.load_model(spec)

        self.assertFalse(separator_constructed)
        self.assertIn("uv sync --extra cuda", str(ctx.exception))
        self.assertIn("2.14.1+cpu", str(ctx.exception))


class TestForwardTqdmProgress(unittest.TestCase):
    """Verify M01 + Demucs tqdm forwarding and exact restoration."""

    def test_patches_tqdm_class_iteration_post_yield_and_restores(self) -> None:
        from tqdm import tqdm as base_tqdm

        mod_name = "audio_separator.separator.architectures.test_e14_cls_mod"
        fake_mod = types.ModuleType(mod_name)
        fake_mod.tqdm = base_tqdm  # type: ignore[attr-defined]

        events: list[tuple[float, str]] = []
        observed_before_yield: list[int] = []

        def on_progress(pct: float, stage: str) -> None:
            events.append((pct, stage))

        with mock.patch.dict(sys.modules, {mod_name: fake_mod}):
            with _forward_tqdm_progress(on_progress):
                self.assertIsNot(fake_mod.tqdm, base_tqdm)
                for _item in fake_mod.tqdm([10, 20, 30, 40], disable=True):
                    # Progress for the current item must be emitted post-yield.
                    observed_before_yield.append(len(events))
            self.assertIs(fake_mod.tqdm, base_tqdm)

        self.assertEqual(observed_before_yield, [0, 1, 2, 3])
        self.assertEqual(len(events), 4)
        pcts = [pct for pct, _stage in events]
        stages = {stage for _pct, stage in events}
        self.assertEqual(stages, {"inferring"})
        self.assertEqual(pcts, sorted(pcts))
        self.assertEqual(len(pcts), len(set(pcts)))
        self.assertGreater(pcts[0], 10.0)
        self.assertEqual(pcts[-1], 95.0)

    def test_patches_tqdm_class_update_monotonic_and_restores_on_exception(self) -> None:
        from tqdm import tqdm as base_tqdm

        mod_name = "audio_separator.separator.architectures.test_e14_upd_mod"
        fake_mod = types.ModuleType(mod_name)
        fake_mod.tqdm = base_tqdm  # type: ignore[attr-defined]

        events: list[tuple[float, str]] = []

        def on_progress(pct: float, stage: str) -> None:
            events.append((pct, stage))

        with mock.patch.dict(sys.modules, {mod_name: fake_mod}):
            with self.assertRaises(ValueError):
                with _forward_tqdm_progress(on_progress):
                    bar = fake_mod.tqdm(total=4, disable=True)
                    bar.update(1)
                    bar.update(0)
                    bar.update(1)
                    bar.update(2)
                    bar.close()
                    raise ValueError("simulated failure")
            self.assertIs(fake_mod.tqdm, base_tqdm)

        pcts = [pct for pct, _stage in events]
        self.assertEqual(pcts, [31.0, 52.0, 95.0])
        self.assertTrue(all(stage == "inferring" for _pct, stage in events))

    def test_patches_tqdm_module_with_proxy_without_mutating_global_tqdm(self) -> None:
        import tqdm as global_tqdm_mod

        orig_global_tqdm_cls = global_tqdm_mod.tqdm
        orig_tqdm_mod = types.ModuleType("fake_demucs_tqdm_mod")
        orig_tqdm_mod.tqdm = orig_global_tqdm_cls  # type: ignore[attr-defined]
        orig_tqdm_mod.custom_marker = "keep-me"  # type: ignore[attr-defined]

        mod_name = "audio_separator.separator.architectures.test_e14_demucs_mod"
        fake_mod = types.ModuleType(mod_name)
        fake_mod.tqdm = orig_tqdm_mod  # type: ignore[attr-defined]

        events: list[tuple[float, str]] = []

        def on_progress(pct: float, stage: str) -> None:
            events.append((pct, stage))

        with mock.patch.dict(sys.modules, {mod_name: fake_mod}):
            with _forward_tqdm_progress(on_progress):
                self.assertIsNot(fake_mod.tqdm, orig_tqdm_mod)
                self.assertEqual(fake_mod.tqdm.custom_marker, "keep-me")
                self.assertIs(sys.modules["tqdm"], global_tqdm_mod)
                self.assertIs(global_tqdm_mod.tqdm, orig_global_tqdm_cls)
                list(fake_mod.tqdm.tqdm([1, 2], disable=True))
            self.assertIs(fake_mod.tqdm, orig_tqdm_mod)

        # Also verify restoration when an exception is raised.
        with mock.patch.dict(sys.modules, {mod_name: fake_mod}):
            with self.assertRaises(RuntimeError):
                with _forward_tqdm_progress(on_progress):
                    self.assertIsNot(fake_mod.tqdm, orig_tqdm_mod)
                    raise RuntimeError("boom")
            self.assertIs(fake_mod.tqdm, orig_tqdm_mod)

        pcts = [pct for pct, _stage in events]
        self.assertEqual(pcts, [52.0, 95.0])
        self.assertIs(global_tqdm_mod.tqdm, orig_global_tqdm_cls)

    def test_suppresses_callback_exceptions(self) -> None:
        from tqdm import tqdm as base_tqdm

        mod_name = "audio_separator.separator.architectures.test_e14_err_mod"
        fake_mod = types.ModuleType(mod_name)
        fake_mod.tqdm = base_tqdm  # type: ignore[attr-defined]

        calls = 0

        def flaky_progress(_pct: float, _stage: str) -> None:
            nonlocal calls
            calls += 1
            raise RuntimeError("UI listener closed")

        with mock.patch.dict(sys.modules, {mod_name: fake_mod}):
            with _forward_tqdm_progress(flaky_progress):
                items = list(fake_mod.tqdm(["a", "b", "c"], disable=True))
            self.assertIs(fake_mod.tqdm, base_tqdm)

        self.assertEqual(items, ["a", "b", "c"])
        self.assertEqual(calls, 3)


if __name__ == "__main__":
    unittest.main()
