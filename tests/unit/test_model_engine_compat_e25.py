"""Unit tests for E25: v0.1 single-backend (PyTorch) consolidation & compatibility matrix."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for _entry in (str(ROOT), str(SRC_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.core.runtime_backend import (  # noqa: E402
    OVERRIDE_ENV_VAR,
    compute_effective_mode_policy,
    reset_hardware_profile_cache,
)
from alchemix.engines.base import ModelSpec  # noqa: E402
from alchemix.engines.router import InferenceRouter  # noqa: E402
from alchemix.platform.hardware import GPUAdapter, evaluate_hardware_profile  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from alchemix.api.server import SESSION_TOKEN_HEADER, AppState, create_app

    _FASTAPI_AVAILABLE = True
except ImportError:
    _FASTAPI_AVAILABLE = False


class _FakeHardwareProfile:
    """Minimal HardwareProfile stand-in exposing to_dict()."""

    def __init__(
        self,
        recommended_backend: str = "cuda",
        allowed_modes: list[str] | None = None,
    ) -> None:
        self.recommended_backend = recommended_backend
        self._allowed_modes = (
            list(allowed_modes) if allowed_modes is not None else ["light", "normal", "studio"]
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "os_name": "windows",
            "os_version": "10.0.26100",
            "arch": "x86_64",
            "cpu_cores_physical": 8,
            "ram_total_gb": 32.0,
            "recommended_backend": self.recommended_backend,
            "allowed_modes": list(self._allowed_modes),
            "mode_restrictions": {},
        }


class TestInferenceRouterSingleBackendE25(unittest.TestCase):
    """InferenceRouter must route all 5 backends to PyTorch and reject non-PyTorch formats."""

    def test_routes_all_five_hardware_configs_to_pytorch(self) -> None:
        router = InferenceRouter()
        spec = ModelSpec(
            model_id="test_ckpt",
            local_path=Path("weights/model.ckpt"),
            engine_preference=("pytorch",),
        )
        expected = [
            ("cuda", ("pytorch", "cuda:0")),
            ("rocm", ("pytorch", "rocm:0")),
            ("xpu", ("pytorch", "xpu:0")),
            ("macos", ("pytorch", "mps")),
            ("cpu", ("pytorch", "cpu")),
        ]
        for hardware_backend, expected_pair in expected:
            with self.subTest(hardware_backend=hardware_backend):
                self.assertEqual(router.resolve_selection(hardware_backend, spec), expected_pair)

    def test_rejects_non_pytorch_formats(self) -> None:
        router = InferenceRouter()
        for suffix in (".onnx", ".xml", ".bin", ".ort"):
            with self.subTest(suffix=suffix):
                spec = ModelSpec(
                    model_id="bad_model",
                    local_path=Path(f"weights/model{suffix}"),
                    engine_preference=("pytorch",),
                )
                with self.assertRaises(ValueError):
                    router.resolve_selection("cuda", spec)


class TestDetectHardwareMatrixE25(unittest.TestCase):
    """Verify full v0.1 GPU/OS compatibility matrix in launcher/detect_hardware.py."""

    def test_nvidia_compute_capability_threshold(self) -> None:
        supported = [
            GPUAdapter("NVIDIA GeForce RTX 5070", "nvidia", 12.0, "572.16", True, 5120, "12.0"),
            GPUAdapter("NVIDIA GeForce GTX 1660", "nvidia", 6.0, "560.70", True, 5060, "7.5"),
        ]
        for gpu in supported:
            with self.subTest(gpu=gpu.name):
                prof = evaluate_hardware_profile(
                    os_name="windows",
                    arch="x86_64",
                    os_version="10.0.26100",
                    cpu_cores_physical=8,
                    ram_total_gb=32.0,
                    gpus=[gpu],
                )
                self.assertEqual(prof.recommended_backend, "cuda")

        legacy = [
            GPUAdapter("NVIDIA GeForce GTX 1060 6GB", "nvidia", 6.0, "560.70", True, 5060, "6.1"),
            GPUAdapter("NVIDIA GeForce GTX 970", "nvidia", 4.0, "560.70", True, 5040, "5.2"),
        ]
        for gpu in legacy:
            with self.subTest(gpu=gpu.name):
                prof = evaluate_hardware_profile(
                    os_name="windows",
                    arch="x86_64",
                    os_version="10.0.26100",
                    cpu_cores_physical=8,
                    ram_total_gb=32.0,
                    gpus=[gpu],
                )
                self.assertEqual(prof.recommended_backend, "cpu")
                self.assertEqual(prof.allowed_modes, ("light",))

    def test_amd_windows_11_rdna34_vs_win10_and_rdna2(self) -> None:
        win11_rocm = [
            GPUAdapter("AMD Radeon RX 7900XTX", "amd", 24.0, "24.10", True, 4240),
            GPUAdapter("AMD Radeon RX 9070 XT", "amd", 16.0, "25.1", True, 4160),
            GPUAdapter("AMD Radeon(TM) 890M Graphics", "amd", 8.0, "24.10", False, 1180),
            GPUAdapter("AMD Radeon 8060S", "amd", 16.0, "25.1", False, 1260),
        ]
        for gpu in win11_rocm:
            with self.subTest(gpu=gpu.name):
                prof = evaluate_hardware_profile(
                    os_name="windows",
                    arch="x86_64",
                    os_version="10.0.26100",
                    cpu_cores_physical=8,
                    ram_total_gb=32.0,
                    gpus=[gpu],
                )
                self.assertEqual(prof.recommended_backend, "rocm")

        win10_prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.19045",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[GPUAdapter("AMD Radeon RX 7900 XTX", "amd", 24.0, "24.10", True, 4240)],
        )
        self.assertEqual(win10_prof.recommended_backend, "cpu")
        self.assertEqual(win10_prof.allowed_modes, ("light",))

        rdna2_prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[GPUAdapter("AMD Radeon RX 6700 XT", "amd", 12.0, "24.10", True, 4120)],
        )
        self.assertEqual(rdna2_prof.recommended_backend, "cpu")
        self.assertEqual(rdna2_prof.allowed_modes, ("light",))

    def test_intel_arc_vs_uhd_770(self) -> None:
        arc_prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=12,
            ram_total_gb=32.0,
            gpus=[GPUAdapter("Intel Arc A770", "intel", 16.0, "32.0", True, 3160)],
        )
        self.assertEqual(arc_prof.recommended_backend, "xpu")

        uhd_prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=12,
            ram_total_gb=32.0,
            gpus=[GPUAdapter("Intel UHD Graphics 770", "intel", 0.0, "31.0", False, 1000)],
        )
        self.assertEqual(uhd_prof.recommended_backend, "cpu")
        self.assertEqual(uhd_prof.allowed_modes, ("light",))

    def test_macos_arm64_vs_x86_64_and_old_os(self) -> None:
        arm_prof = evaluate_hardware_profile(
            os_name="macos",
            arch="arm64",
            os_version="14.5",
            cpu_cores_physical=10,
            ram_total_gb=32.0,
            gpus=[],
        )
        self.assertEqual(arm_prof.recommended_backend, "macos")

        x86_prof = evaluate_hardware_profile(
            os_name="macos",
            arch="x86_64",
            os_version="14.5",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[],
        )
        self.assertEqual(x86_prof.recommended_backend, "cpu")
        self.assertEqual(x86_prof.allowed_modes, ("light",))

        old_os_prof = evaluate_hardware_profile(
            os_name="macos",
            arch="arm64",
            os_version="13.6",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[],
        )
        self.assertEqual(old_os_prof.recommended_backend, "cpu")
        self.assertEqual(old_os_prof.allowed_modes, ("light",))


class TestEffectiveModePolicyE25(unittest.TestCase):
    """compute_effective_mode_policy() must lock CPU backend to light with clear reasons."""

    def test_cpu_backend_restricts_to_light_with_restrictions(self) -> None:
        profile_dict = {
            "allowed_modes": ["light", "normal", "studio"],
            "mode_restrictions": {},
        }
        allowed, restrictions = compute_effective_mode_policy(profile_dict, "cpu")
        self.assertEqual(allowed, ["light"])
        self.assertIn("normal", restrictions)
        self.assertIn("studio", restrictions)
        self.assertIn("CPU", restrictions["normal"])
        self.assertIn("CPU", restrictions["studio"])

    def test_manifest_cross_check_blocks_non_pytorch_models(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest_path = Path(tmp) / "manifest.json"
            manifest_data = {
                "models": [
                    {"id": "ok_model", "format": "ckpt", "engines": ["pytorch"]},
                    {"id": "bad_model", "format": "onnx", "engines": ["onnxruntime"]},
                ],
                "mode_task_mapping": {
                    "light": {"acapella": ["ok_model"]},
                    "normal": {"acapella": ["bad_model"]},
                    "studio": {"acapella": ["ok_model"]},
                },
            }
            manifest_path.write_text(json.dumps(manifest_data), encoding="utf-8")
            allowed, restrictions = compute_effective_mode_policy(
                {"allowed_modes": ["light", "normal", "studio"], "mode_restrictions": {}},
                "cuda",
                manifest_path=manifest_path,
            )
            self.assertEqual(allowed, ["light", "studio"])
            self.assertIn("normal", restrictions)
            self.assertIn("PyTorchBackend", restrictions["normal"])


@unittest.skipUnless(_FASTAPI_AVAILABLE, "FastAPI TestClient not installed")
class TestApiModeGatingE25(unittest.TestCase):
    """API endpoints must enforce backend mode gating with HTTP 409."""

    def setUp(self) -> None:
        reset_hardware_profile_cache()

    def tearDown(self) -> None:
        reset_hardware_profile_cache()

    def test_cpu_override_gates_normal_and_studio_endpoints_with_409(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            cfg_mgr = ConfigManager(config_path=tmp_path / "config.json")
            cfg_mgr.update(active_backend="cuda")
            models_dir = tmp_path / "models"
            models_dir.mkdir(parents=True, exist_ok=True)
            state = AppState(
                session_token="test-token-e25",
                config_manager=cfg_mgr,
                models_dir=models_dir,
            )
            app = create_app(state=state)
            client = TestClient(app)
            headers = {SESSION_TOKEN_HEADER: "test-token-e25"}
            fake_profile = _FakeHardwareProfile("cuda", ["light", "normal", "studio"])

            with (
                mock.patch.dict(os.environ, {OVERRIDE_ENV_VAR: "cpu"}, clear=False),
                mock.patch(
                    "alchemix.core.runtime_backend.detect_hardware",
                    return_value=fake_profile,
                ),
                mock.patch(
                    "alchemix.core.runtime_backend.probe_active_env_backends",
                    return_value={"cuda": True, "xpu": False, "mps": False},
                ),
            ):
                hw_resp = client.get("/api/v1/system/hardware", headers=headers)
                self.assertEqual(hw_resp.status_code, 200)
                self.assertEqual(hw_resp.json()["allowed_modes"], ["light"])

                plan_resp = client.post(
                    "/api/v1/models/plan",
                    headers=headers,
                    json={"mode": "normal"},
                )
                self.assertEqual(plan_resp.status_code, 409)
                self.assertEqual(
                    plan_resp.json()["detail"]["error_code"],
                    "ERR_MODE_UNSUPPORTED_BY_BACKEND",
                )

                dl_resp = client.post(
                    "/api/v1/models/download",
                    headers=headers,
                    json={"mode": "studio"},
                )
                self.assertEqual(dl_resp.status_code, 409)
                self.assertEqual(
                    dl_resp.json()["detail"]["error_code"],
                    "ERR_MODE_UNSUPPORTED_BY_BACKEND",
                )

                act_resp = client.post(
                    "/api/v1/modes/normal/activate",
                    headers=headers,
                )
                self.assertEqual(act_resp.status_code, 409)
                self.assertEqual(
                    act_resp.json()["detail"]["error_code"],
                    "ERR_MODE_UNSUPPORTED_BY_BACKEND",
                )

                rep_resp = client.post(
                    "/api/v1/modes/studio/repair",
                    headers=headers,
                )
                self.assertEqual(rep_resp.status_code, 409)
                self.assertEqual(
                    rep_resp.json()["detail"]["error_code"],
                    "ERR_MODE_UNSUPPORTED_BY_BACKEND",
                )


if __name__ == "__main__":
    unittest.main()
