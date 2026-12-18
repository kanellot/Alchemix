"""Core protocol and data structures for inference backends (SPEC-TECH §2.1)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

BackendName = Literal["pytorch", "onnxruntime", "mlx", "openvino"]
TaskType = Literal["acapella", "instrumental", "stems"]
ModeId = Literal["light", "normal", "studio"]
HardwareBackend = Literal["cuda", "rocm", "xpu", "directml", "macos", "cpu"]
ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class ModelSpec:
    """Immutable descriptor of a model loaded by an InferenceBackend."""

    model_id: str
    local_path: Path
    engine_preference: tuple[BackendName, ...]
    sample_rate: int = 44100
    stems: tuple[str, ...] = ("vocals", "instrumental")
    chunk_size: int | None = None
    overlap: int = 2

    def with_chunk_size(self, chunk_size: int | None) -> ModelSpec:
        """Return a copy with an updated chunk_size (e.g., after OOM retry)."""
        return ModelSpec(
            model_id=self.model_id,
            local_path=self.local_path,
            engine_preference=self.engine_preference,
            sample_rate=self.sample_rate,
            stems=self.stems,
            chunk_size=chunk_size,
            overlap=self.overlap,
        )


@runtime_checkable
class InferenceBackend(Protocol):
    """Common contract for PyTorch, ONNX Runtime, Apple MLX, and OpenVINO backends."""

    @property
    def name(self) -> BackendName: ...

    @property
    def device(self) -> str: ...

    def smoke_test(self) -> bool:
        """Verify minimal tensor execution on the target device."""
        ...

    def load_model(self, spec: ModelSpec) -> None: ...

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Run audio separation returning a mapping of stem_name -> float32 (C, N)."""
        ...

    def unload(self) -> None:
        """Release model weights and clear backend VRAM/RAM caches."""
        ...


__all__ = [
    "BackendName",
    "HardwareBackend",
    "InferenceBackend",
    "ModeId",
    "ModelSpec",
    "ProgressCallback",
    "TaskType",
]
