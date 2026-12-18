"""Hardware-aware routing from HardwareProfile + ModelSpec to InferenceBackend."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from alchemix.engines.base import (
    BackendName,
    HardwareBackend,
    InferenceBackend,
    ModelSpec,
)
from alchemix.engines.mlx_backend import MLXBackend
from alchemix.engines.openvino_backend import OpenVINOBackend
from alchemix.engines.ort_backend import ORTBackend
from alchemix.engines.pytorch_backend import PyTorchBackend

BackendFactory = Callable[[BackendName, str], InferenceBackend]

_BACKEND_PRIORITY: dict[HardwareBackend, tuple[tuple[BackendName, str], ...]] = {
    "cuda": (("pytorch", "cuda:0"), ("onnxruntime", "cuda:0"), ("pytorch", "cpu")),
    "rocm": (("pytorch", "rocm:0"), ("pytorch", "cpu")),
    "xpu": (
        ("pytorch", "xpu:0"),
        ("openvino", "xpu:0"),
        ("onnxruntime", "xpu:0"),
        ("pytorch", "cpu"),
    ),
    "directml": (("onnxruntime", "dml:0"), ("pytorch", "cpu")),
    "macos": (("mlx", "mlx"), ("onnxruntime", "cpu"), ("pytorch", "mps")),
    "cpu": (("openvino", "cpu"), ("onnxruntime", "cpu"), ("pytorch", "cpu")),
}


def _default_backend_factory(name: BackendName, device: str) -> InferenceBackend:
    if name == "pytorch":
        return PyTorchBackend(device=device)
    if name == "onnxruntime":
        return ORTBackend(device=device)
    if name == "mlx":
        return MLXBackend(device=device)
    if name == "openvino":
        return OpenVINOBackend(device=device)
    raise ValueError(f"Unsupported backend name: {name!r}")


def _extract_hardware_backend(hardware: HardwareBackend | Any) -> HardwareBackend:
    if isinstance(hardware, str):
        return hardware  # type: ignore[return-value]
    rec = getattr(hardware, "recommended_backend", None)
    if isinstance(rec, str):
        return rec  # type: ignore[return-value]
    raise TypeError(
        "hardware must be a backend name string or a HardwareProfile-like object "
        f"with recommended_backend, got {type(hardware).__name__}"
    )


class InferenceRouter:
    """Selects the optimal InferenceBackend for a given hardware profile and ModelSpec."""

    def __init__(self, backend_factory: BackendFactory | None = None) -> None:
        self._backend_factory = (
            backend_factory if backend_factory is not None else _default_backend_factory
        )

    def resolve_selection(
        self,
        hardware: HardwareBackend | Any,
        spec: ModelSpec,
    ) -> tuple[BackendName, str]:
        """Return the (BackendName, device) pair chosen for hardware + spec."""
        hw_backend = _extract_hardware_backend(hardware)
        candidates = _BACKEND_PRIORITY.get(hw_backend, _BACKEND_PRIORITY["cpu"])
        allowed = set(spec.engine_preference) if spec.engine_preference else set()

        # First pass: honor both hardware priority and model engine_preference.
        if allowed:
            for backend_name, device in candidates:
                if backend_name in allowed:
                    return backend_name, device

        # Second pass: fall back to the highest-priority hardware candidate.
        return candidates[0]

    def select_backend(
        self,
        hardware: HardwareBackend | Any,
        spec: ModelSpec,
    ) -> InferenceBackend:
        """Instantiate the selected InferenceBackend using the configured factory."""
        backend_name, device = self.resolve_selection(hardware, spec)
        return self._backend_factory(backend_name, device)


__all__ = [
    "BackendFactory",
    "InferenceRouter",
]
