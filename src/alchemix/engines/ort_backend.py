"""ONNX Runtime inference backend adapter (DirectML/CUDA/OpenVINO/CoreML/CPU, ADR-004).

Strict audio rule (ADR-004): STFT and iSTFT are ALWAYS executed outside the ONNX
graph (using NumPy/SciPy) to prevent silent failures on DirectML, OpenVINO, and CoreML.
"""

from __future__ import annotations

import gc
from typing import Any

from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback

STFT_OUTSIDE_ONNX = True

_DEVICE_TO_PROVIDERS: dict[str, tuple[str, ...]] = {
    "dml:0": ("DmlExecutionProvider", "CPUExecutionProvider"),
    "cuda:0": ("CUDAExecutionProvider", "CPUExecutionProvider"),
    "xpu:0": ("OpenVINOExecutionProvider", "CPUExecutionProvider"),
    "coreml": ("CoreMLExecutionProvider", "CPUExecutionProvider"),
    "cpu": ("OpenVINOExecutionProvider", "CPUExecutionProvider"),
}


def compute_stft(
    audio: Any,
    *,
    n_fft: int = 4096,
    hop_length: int = 1024,
) -> Any:
    """Compute STFT outside the ONNX graph using SciPy/NumPy."""
    from scipy import signal

    _, _, zxx = signal.stft(
        audio,
        nperseg=n_fft,
        noverlap=n_fft - hop_length,
        axis=-1,
    )
    return zxx


def compute_istft(
    spectrum: Any,
    *,
    n_fft: int = 4096,
    hop_length: int = 1024,
) -> Any:
    """Compute inverse STFT outside the ONNX graph using SciPy/NumPy."""
    from scipy import signal

    _, reconstructed = signal.istft(
        spectrum,
        nperseg=n_fft,
        noverlap=n_fft - hop_length,
        axis=-1,
    )
    return reconstructed


class ORTBackend:
    """ONNX Runtime backend keeping STFT/iSTFT outside the ONNX execution graph."""

    stft_outside_onnx: bool = STFT_OUTSIDE_ONNX

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._spec: ModelSpec | None = None
        self._session: Any = None
        self._providers: list[str] = []

    @property
    def name(self) -> BackendName:
        return "onnxruntime"

    @property
    def device(self) -> str:
        return self._device

    def resolve_providers(self) -> list[str]:
        """Return prioritized ONNX Runtime Execution Providers for this device."""
        return list(_DEVICE_TO_PROVIDERS.get(self._device, ("CPUExecutionProvider",)))

    def smoke_test(self) -> bool:
        """Verify onnxruntime import and target Execution Provider availability."""
        try:
            import onnxruntime as ort

            available = set(ort.get_available_providers())
            desired = self.resolve_providers()[0]
            return desired in available or "CPUExecutionProvider" in available
        except Exception:
            return False

    def load_model(self, spec: ModelSpec) -> None:
        """Create an ORT InferenceSession for an ONNX checkpoint."""
        if not spec.local_path.exists():
            raise FileNotFoundError(f"Model checkpoint not found: {spec.local_path}")
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise RuntimeError("onnxruntime is not installed in the active environment.") from exc

        available = set(ort.get_available_providers())
        providers = [p for p in self.resolve_providers() if p in available]
        if not providers:
            providers = ["CPUExecutionProvider"]

        self._session = ort.InferenceSession(str(spec.local_path), providers=providers)
        self._providers = providers
        self._spec = spec

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Execute STFT (host) -> ONNX graph -> iSTFT (host) separation pipeline."""
        del sample_rate
        if self._spec is None or self._session is None:
            raise RuntimeError("No model loaded; call load_model() before separate().")

        if on_progress is not None:
            on_progress(10.0, "stft_host")

        try:
            import numpy as np

            spectrum = compute_stft(audio)
            input_name = self._session.get_inputs()[0].name
            magnitude = np.abs(spectrum).astype(np.float32)

            if on_progress is not None:
                on_progress(35.0, "inferring")

            outputs = self._session.run(None, {input_name: magnitude})
            mask_or_spec = outputs[0]

            if on_progress is not None:
                on_progress(80.0, "istft_host")

            reconstructed = compute_istft(spectrum * mask_or_spec).astype(np.float32)
        except Exception as exc:
            msg = str(exc).lower()
            if "out of memory" in msg or "failed to allocate" in msg:
                raise InferenceOomError(
                    f"Out of memory during ONNX Runtime inference on {self._device}",
                    details={"backend": self.name, "device": self._device},
                ) from exc
            raise

        if on_progress is not None:
            on_progress(100.0, "completed")

        stems = self._spec.stems or ("vocals",)
        return {stem: reconstructed for stem in stems}

    def unload(self) -> None:
        """Release the ORT session and run garbage collection."""
        self._session = None
        self._providers = []
        self._spec = None
        gc.collect()


__all__ = [
    "STFT_OUTSIDE_ONNX",
    "ORTBackend",
    "compute_istft",
    "compute_stft",
]
