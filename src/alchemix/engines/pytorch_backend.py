"""PyTorch inference backend adapter (CUDA / ROCm / XPU / MPS / CPU, ADR-004)."""

from __future__ import annotations

import gc
import os
from typing import Any

from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback


class PyTorchBackend:
    """Lazy-loading PyTorch backend supporting FP16 autocast on GPU and CPU threading."""

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._spec: ModelSpec | None = None
        self._separator: Any = None
        self._model: Any = None

    @property
    def name(self) -> BackendName:
        return "pytorch"

    @property
    def device(self) -> str:
        return self._device

    def smoke_test(self) -> bool:
        """Verify minimal tensor allocation on the target PyTorch device."""
        try:
            import torch

            tensor_device = self._device
            if tensor_device.startswith("rocm"):
                tensor_device = tensor_device.replace("rocm", "cuda", 1)
            tensor = torch.zeros(1, device=tensor_device)
            _ = float(tensor.item())
            return True
        except Exception:
            return False

    def load_model(self, spec: ModelSpec) -> None:
        """Load the model checkpoint via audio-separator or PyTorch."""
        if not spec.local_path.exists():
            raise FileNotFoundError(f"Model checkpoint not found: {spec.local_path}")
        self._spec = spec

        try:
            import torch

            if self._device == "cpu":
                physical = max(1, (os.cpu_count() or 2) // 2)
                torch.set_num_threads(physical)
        except ImportError as exc:
            raise RuntimeError("PyTorch is not installed in the active environment.") from exc

        try:
            from audio_separator.separator import Separator

            separator = Separator(
                model_file_dir=str(spec.local_path.parent),
                sample_rate=spec.sample_rate,
                use_autocast=self._device.startswith(("cuda", "rocm", "xpu")),
            )
            separator.load_model(model_filename=spec.local_path.name)
            self._separator = separator
        except ImportError:
            # Direct checkpoint reference when audio-separator is unavailable.
            self._model = spec.local_path

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Run separation on float32 (channels, samples) audio."""
        if self._spec is None:
            raise RuntimeError("No model loaded; call load_model() before separate().")
        if on_progress is not None:
            on_progress(10.0, "inferring")
        try:
            if self._separator is not None:
                output = self._separator.separate_audio_array(audio, sample_rate)
            else:
                raise RuntimeError(
                    "audio-separator is required to execute PyTorch separation for "
                    f"{self._spec.model_id!r}."
                )
        except Exception as exc:
            if _is_oom_error(exc):
                raise InferenceOomError(
                    f"Out of memory during PyTorch inference on {self._device}",
                    details={"backend": self.name, "device": self._device},
                ) from exc
            raise
        if on_progress is not None:
            on_progress(100.0, "completed")
        if isinstance(output, dict):
            return output
        return {stem: audio for stem in self._spec.stems}

    def unload(self) -> None:
        """Release model weights and clear GPU/CPU caches."""
        self._separator = None
        self._model = None
        self._spec = None
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
            if hasattr(torch, "xpu") and torch.xpu.is_available():
                torch.xpu.empty_cache()
            if hasattr(torch, "mps") and hasattr(torch.mps, "empty_cache"):
                torch.mps.empty_cache()
        except Exception:
            pass
        gc.collect()


def _is_oom_error(exc: BaseException) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return "outofmemory" in name or "out of memory" in msg or "cuda oom" in msg


__all__ = ["PyTorchBackend"]
