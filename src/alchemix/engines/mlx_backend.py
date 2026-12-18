"""Apple MLX inference backend adapter for macOS Apple Silicon (ADR-004)."""

from __future__ import annotations

import gc
from typing import Any

from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback


class MLXBackend:
    """Lazy-loading Apple MLX backend (mlx-audio-separator / demucs-mlx)."""

    def __init__(self, device: str = "mlx") -> None:
        self._device = device
        self._spec: ModelSpec | None = None
        self._model: Any = None

    @property
    def name(self) -> BackendName:
        return "mlx"

    @property
    def device(self) -> str:
        return self._device

    def smoke_test(self) -> bool:
        """Verify minimal MLX tensor execution on Apple Silicon."""
        try:
            import mlx.core as mx

            arr = mx.zeros((1,))
            _ = float(arr.item())
            return True
        except Exception:
            return False

    def load_model(self, spec: ModelSpec) -> None:
        """Load the model using mlx-audio-separator or demucs-mlx."""
        if not spec.local_path.exists():
            raise FileNotFoundError(f"Model checkpoint not found: {spec.local_path}")
        try:
            import mlx.core  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("Apple MLX is not installed in the active environment.") from exc
        self._spec = spec
        self._model = spec.local_path

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Run separation using MLX runtime."""
        del audio, sample_rate
        if self._spec is None:
            raise RuntimeError("No model loaded; call load_model() before separate().")
        if on_progress is not None:
            on_progress(10.0, "inferring")
        try:
            raise RuntimeError(
                f"MLX runtime pipeline integration pending for {self._spec.model_id!r}."
            )
        except Exception as exc:
            msg = str(exc).lower()
            if "out of memory" in msg or "memory" in msg and "alloc" in msg:
                raise InferenceOomError(
                    "Out of memory during Apple MLX inference",
                    details={"backend": self.name, "device": self._device},
                ) from exc
            raise

    def unload(self) -> None:
        """Release MLX model references and clear Metal cache when supported."""
        self._model = None
        self._spec = None
        try:
            import mlx.core as mx

            if hasattr(mx, "clear_cache"):
                mx.clear_cache()
            elif hasattr(mx, "metal") and hasattr(mx.metal, "clear_cache"):
                mx.metal.clear_cache()
        except Exception:
            pass
        gc.collect()


__all__ = ["MLXBackend"]
