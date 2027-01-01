"""Unit tests for E24 runtime effective backend override, caching, API, header, and routing."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"
for _p in (str(_SRC_DIR), str(_REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.core.logging_utils import build_session_header  # noqa: E402
from alchemix.core.runtime_backend import (  # noqa: E402
    OVERRIDE_ENV_VAR,
    get_cached_hardware_profile,
    reset_hardware_profile_cache,
    resolve_effective_backend,
)
from alchemix.engines.base import ModelSpec  # noqa: E402
from alchemix.engines.router import InferenceRouter  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from alchemix.api.server import SESSION_TOKEN_HEADER, AppState, create_app

    _FASTAPI_AVAILABLE = True
except ImportError:
    _FASTAPI_AVAILABLE = False


class _FakeHardwareProfile:
    """Minimal HardwareProfile stand-in exposing to_dict()."""

    def __init__(self, recommended_backend: str = "cuda") -> None:
        self.recommended_backend = recommended_backend

    def to_dict(self) -> dict[str, object]:
        return {
            "os": "Windows",
            "os_version": "11",
            "arch": "AMD64",
            "cpu_model": "Fake CPU",
            "ram_gb": 32.0,
            "gpu_name": "NVIDIA GeForce RTX 5070",
            "gpu_vendor": "nvidia",
            "vram_gb": 12.0,
            "recommended_backend": self.recommended_backend,
        }


class TestResolveEffectiveBackend(unittest.TestCase):
    """Priority tests: override > config > detected > fallback."""

    def setUp(self) -> None:
        reset_hardware_profile_cache()

    def tearDown(self) -> None:
        reset_hardware_profile_cache()

    def test_override_xpu_overrides_configured_cuda(self) -> None:
        eff = resolve_effective_backend(
            "cuda",
            detected_backend="cuda",
            env={OVERRIDE_ENV_VAR: "xpu"},
            probe_fn=lambda: {"cuda": True, "xpu": True, "mps": False},
        )
        self.assertEqual(eff.backend, "xpu")
        self.assertEqual(eff.source, "override")
        self.assertTrue(eff.is_override)
        self.assertEqual(eff.configured_backend, "cuda")
        self.assertEqual(eff.override_value, "xpu")

    def test_override_cpu_overrides_configured_cuda(self) -> None:
        eff = resolve_effective_backend(
            "cuda",
            detected_backend="cuda",
            env={OVERRIDE_ENV_VAR: "cpu"},
            probe_fn=lambda: {"cuda": True, "xpu": True, "mps": False},
        )
        self.assertEqual(eff.backend, "cpu")
        self.assertEqual(eff.source, "override")
        self.assertTrue(eff.is_override)
        self.assertEqual(eff.configured_backend, "cuda")
        self.assertEqual(eff.override_value, "cpu")

    def test_override_rocm_and_macos_respect_probes(self) -> None:
        eff_rocm = resolve_effective_backend(
            "cuda",
            detected_backend="cuda",
            env={OVERRIDE_ENV_VAR: "rocm"},
            probe_fn=lambda: {"cuda": True, "xpu": False, "mps": False},
        )
        self.assertEqual(eff_rocm.backend, "rocm")
        self.assertEqual(eff_rocm.source, "override")

        eff_macos = resolve_effective_backend(
            "cuda",
            detected_backend="cuda",
            env={OVERRIDE_ENV_VAR: "macos"},
            probe_fn=lambda: {"cuda": False, "xpu": False, "mps": True},
        )
        self.assertEqual(eff_macos.backend, "macos")
        self.assertEqual(eff_macos.source, "override")

    def test_invalid_override_logs_warning_and_falls_back_to_config(self) -> None:
        with self.assertLogs("alchemix.core.runtime_backend", level="WARNING") as cm:
            eff = resolve_effective_backend(
                "cuda",
                detected_backend="cpu",
                env={OVERRIDE_ENV_VAR: "bogus"},
                probe_fn=lambda: {"cuda": True, "xpu": False, "mps": False},
            )
        self.assertEqual(eff.backend, "cuda")
        self.assertEqual(eff.source, "config")
        self.assertFalse(eff.is_override)
        self.assertIsNone(eff.override_value)
        self.assertTrue(any("bogus" in message for message in cm.output))

    def test_configured_cuda_falls_back_to_cpu_when_cuda_unavailable(self) -> None:
        eff = resolve_effective_backend(
            "cuda",
            detected_backend="cuda",
            env={},
            probe_fn=lambda: {"cuda": False, "xpu": True, "mps": False},
        )
        self.assertEqual(eff.backend, "cpu")
        self.assertEqual(eff.source, "fallback")
        self.assertFalse(eff.is_override)
        self.assertEqual(eff.configured_backend, "cuda")

    def test_all_none_falls_back_to_cpu(self) -> None:
        eff = resolve_effective_backend(
            None,
            detected_backend=None,
            env={},
            probe_fn=lambda: {"cuda": False, "xpu": False, "mps": False},
        )
        self.assertEqual(eff.backend, "cpu")
        self.assertEqual(eff.source, "fallback")
        self.assertFalse(eff.is_override)
        self.assertIsNone(eff.configured_backend)
        self.assertIsNone(eff.detected_backend)

    def test_detected_cuda_used_when_config_is_none_and_cuda_available(self) -> None:
        eff = resolve_effective_backend(
            None,
            detected_backend="cuda",
            env={},
            probe_fn=lambda: {"cuda": True, "xpu": False, "mps": False},
        )
        self.assertEqual(eff.backend, "cuda")
        self.assertEqual(eff.source, "detected")
        self.assertFalse(eff.is_override)
        self.assertIsNone(eff.configured_backend)
        self.assertEqual(eff.detected_backend, "cuda")


class TestHardwareProfileCache(unittest.TestCase):
    """Tests for get_cached_hardware_profile() and reset_hardware_profile_cache()."""

    def setUp(self) -> None:
        reset_hardware_profile_cache()

    def tearDown(self) -> None:
        reset_hardware_profile_cache()

    def test_detect_hardware_called_once_and_reset_clears_cache(self) -> None:
        fake_1 = _FakeHardwareProfile("cuda")
        fake_2 = _FakeHardwareProfile("rocm")
        with mock.patch(
            "alchemix.core.runtime_backend.detect_hardware",
            side_effect=[fake_1, fake_2],
        ) as mocked_detect:
            first = get_cached_hardware_profile()
            second = get_cached_hardware_profile()
            self.assertIs(first, fake_1)
            self.assertIs(second, fake_1)
            self.assertEqual(mocked_detect.call_count, 1)

            reset_hardware_profile_cache()
            third = get_cached_hardware_profile()
            self.assertIs(third, fake_2)
            self.assertEqual(mocked_detect.call_count, 2)


@unittest.skipUnless(_FASTAPI_AVAILABLE, "FastAPI TestClient not installed")
class TestSystemHardwareEndpoint(unittest.TestCase):
    """Tests for GET /api/v1/system/hardware under ALCHEMIX_BACKEND_OVERRIDE."""

    def setUp(self) -> None:
        reset_hardware_profile_cache()

    def tearDown(self) -> None:
        reset_hardware_profile_cache()

    def test_hardware_endpoint_override_without_mutating_config_or_rescanning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            config_path = tmp_path / "config.json"
            models_dir = tmp_path / "models"
            models_dir.mkdir(parents=True, exist_ok=True)
            cfg_mgr = ConfigManager(config_path=config_path)
            cfg_mgr.update(active_backend="cuda")
            before_raw = config_path.read_text(encoding="utf-8")
            before_json = json.loads(before_raw)
            self.assertEqual(before_json["active_backend"], "cuda")

            state = AppState(
                session_token="test-token-e24",
                config_manager=cfg_mgr,
                models_dir=models_dir,
            )
            app = create_app(state=state)
            client = TestClient(app)
            headers = {SESSION_TOKEN_HEADER: "test-token-e24"}

            fake_profile = _FakeHardwareProfile("cuda")
            with (
                mock.patch.dict(os.environ, {OVERRIDE_ENV_VAR: "cpu"}, clear=False),
                mock.patch(
                    "alchemix.core.runtime_backend.detect_hardware",
                    return_value=fake_profile,
                ) as mocked_detect,
                mock.patch(
                    "alchemix.core.runtime_backend.probe_active_env_backends",
                    return_value={"cuda": True, "xpu": False, "mps": False},
                ),
            ):
                resp1 = client.get("/api/v1/system/hardware", headers=headers)
                resp2 = client.get("/api/v1/system/hardware", headers=headers)

            self.assertEqual(resp1.status_code, 200)
            self.assertEqual(resp2.status_code, 200)
            payload = resp1.json()
            self.assertEqual(payload["effective_backend"], "cpu")
            self.assertEqual(payload["recommended_backend"], "cpu")
            self.assertEqual(payload["allowed_modes"], ["light"])
            self.assertEqual(payload["configured_backend"], "cuda")
            self.assertEqual(payload["backend_source"], "override")
            self.assertTrue(payload["backend_override"])
            self.assertEqual(mocked_detect.call_count, 1)

            after_raw = config_path.read_text(encoding="utf-8")
            self.assertEqual(after_raw, before_raw)
            self.assertEqual(json.loads(after_raw)["active_backend"], "cuda")


class TestBuildSessionHeader(unittest.TestCase):
    """Tests for build_session_header() metadata and hardware_profile reuse."""

    def test_includes_backend_metadata_and_reuses_passed_profile(self) -> None:
        fake_profile = _FakeHardwareProfile("cuda")
        with mock.patch(
            "alchemix.core.runtime_backend.get_cached_hardware_profile",
            side_effect=AssertionError("Should not call get_cached_hardware_profile"),
        ):
            header = build_session_header(
                active_backend="cpu",
                active_mode="normal",
                installed_modes=["normal"],
                hardware_profile=fake_profile,
                configured_backend="cuda",
                backend_source="override",
                backend_override=True,
            )

        self.assertEqual(header["active_backend"], "cpu")
        self.assertEqual(header["configured_backend"], "cuda")
        self.assertEqual(header["backend_source"], "override")
        self.assertTrue(header["backend_override"])
        self.assertEqual(header["recommended_backend"], "cuda")
        self.assertEqual(header["hardware"]["recommended_backend"], "cuda")


class TestInferenceRouterPyTorch(unittest.TestCase):
    """Tests for InferenceRouter.resolve_selection() under PyTorch-only v0.1."""

    def test_onnx_model_raises_value_error(self) -> None:
        router = InferenceRouter()
        spec = ModelSpec(
            model_id="mdx_onnx_model",
            local_path=Path("dummy.onnx"),
            engine_preference=("onnxruntime", "pytorch"),
        )
        with self.assertRaises(ValueError):
            router.resolve_selection("cpu", spec)

    def test_pytorch_model_routes_all_backends(self) -> None:
        router = InferenceRouter()
        spec = ModelSpec(
            model_id="bs_roformer_studio",
            local_path=Path("bs_roformer.ckpt"),
            engine_preference=("pytorch",),
        )
        self.assertEqual(router.resolve_selection("cuda", spec), ("pytorch", "cuda:0"))
        self.assertEqual(router.resolve_selection("rocm", spec), ("pytorch", "rocm:0"))
        self.assertEqual(router.resolve_selection("xpu", spec), ("pytorch", "xpu:0"))
        self.assertEqual(router.resolve_selection("macos", spec), ("pytorch", "mps"))
        self.assertEqual(router.resolve_selection("cpu", spec), ("pytorch", "cpu"))


if __name__ == "__main__":
    unittest.main()
