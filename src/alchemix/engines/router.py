"""Hardware-aware routing from HardwareProfile + ModelSpec to PyTorchBackend."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from alchemix.engines.base import (
    BackendName,
    HardwareBackend,
    InferenceBackend,
    ModelSpec,
)
from alchemix.engines.pytorch_backend import PyTorchBackend

BackendFactory = Callable[[BackendName, str], InferenceBackend]

_SUPPORTED_PYTORCH_SUFFIXES: frozenset[str] = frozenset(
    {".ckpt", ".th", ".safetensors", ".pt", ".pth"}
)
_REJECTED_NON_PYTORCH_SUFFIXES: frozenset[str] = frozenset({".onnx", ".xml", ".bin", ".ort"})

_BACKEND_DEVICE: dict[HardwareBackend, str] = {
    "cuda": "cuda:0",
    "rocm": "rocm:0",
    "xpu": "xpu:0",
    "macos": "mps",
    "cpu": "cpu",
}


def _default_backend_factory(name: BackendName, device: str) -> InferenceBackend:
    if name == "pytorch":
        return PyTorchBackend(device=device)
    raise ValueError(f"Unsupported backend name in v0.1: {name!r} (only 'pytorch' is supported)")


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


def _validate_pytorch_model_spec(spec: ModelSpec) -> None:
    suffix = spec.local_path.suffix.lower()
    if suffix in _REJECTED_NON_PYTORCH_SUFFIXES:
        raise ValueError(
            f"Model {spec.model_id!r} uses unsupported non-PyTorch format {suffix!r} "
            f"({spec.local_path}). v0.1 supports PyTorch checkpoints only "
            f"({', '.join(sorted(_SUPPORTED_PYTORCH_SUFFIXES))})."
        )
    if spec.engine_preference and "pytorch" not in spec.engine_preference:
        raise ValueError(
            f"Model {spec.model_id!r} does not declare 'pytorch' in engine_preference "
            f"({spec.engine_preference!r})."
        )


class InferenceRouter:
    """Routes all v0.1 hardware backends exclusively to PyTorchBackend."""

    def __init__(self, backend_factory: BackendFactory | None = None) -> None:
        self._backend_factory = (
            backend_factory if backend_factory is not None else _default_backend_factory
        )

    def resolve_selection(
        self,
        hardware: HardwareBackend | Any,
        spec: ModelSpec,
    ) -> tuple[BackendName, str]:
        """Return the ('pytorch', device) pair chosen for hardware + spec."""
        _validate_pytorch_model_spec(spec)
        hw_backend = _extract_hardware_backend(hardware)
        device = _BACKEND_DEVICE.get(hw_backend, "cpu")
        return "pytorch", device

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
