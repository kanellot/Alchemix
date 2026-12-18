"""OpenVINO inference backend adapter for CPU x86_64 and Intel GPUs (ADR-004)."""

from __future__ import annotations

import gc
from typing import Any

from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback


class OpenVINOBackend:
    """Lazy-loading OpenVINO backend targeting CPU or Intel XPU devices."""

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._spec: ModelSpec | None = None
        self._compiled_model: Any = None

    @property
    def name(self) -> BackendName:
        return "openvino"

    @property
    def device(self) -> str:
        return self._device

    def _ov_device(self) -> str:
        if self._device.startswith("xpu"):
            return "GPU"
        return "CPU"

    def smoke_test(self) -> bool:
        """Verify OpenVINO Core availability for the target device."""
        try:
            import openvino as ov

            core = ov.Core()
            devices = set(core.available_devices)
            return self._ov_device() in devices or "CPU" in devices
        except Exception:
            return False

    def load_model(self, spec: ModelSpec) -> None:
        """Compile model checkpoint via OpenVINO Runtime."""
        if not spec.local_path.exists():
            raise FileNotFoundError(f"Model checkpoint not found: {spec.local_path}")
        try:
            import openvino as ov
        except ImportError as exc:
            raise RuntimeError("OpenVINO is not installed in the active environment.") from exc

        core = ov.Core()
        self._compiled_model = core.compile_model(str(spec.local_path), self._ov_device())
        self._spec = spec

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Run inference through the compiled OpenVINO model."""
        del sample_rate
        if self._spec is None or self._compiled_model is None:
            raise RuntimeError("No model loaded; call load_model() before separate().")
        if on_progress is not None:
            on_progress(15.0, "inferring")
        try:
            result = self._compiled_model([audio])
            first_out = result[self._compiled_model.output(0)]
        except Exception as exc:
            msg = str(exc).lower()
            if "out of memory" in msg or "alloc" in msg:
                raise InferenceOomError(
                    f"Out of memory during OpenVINO inference on {self._device}",
                    details={"backend": self.name, "device": self._device},
                ) from exc
            raise
        if on_progress is not None:
            on_progress(100.0, "completed")
        stems = self._spec.stems or ("vocals",)
        return {stem: first_out for stem in stems}

    def unload(self) -> None:
        """Release compiled OpenVINO model and trigger garbage collection."""
        self._compiled_model = None
        self._spec = None
        gc.collect()


__all__ = ["OpenVINOBackend"]
