"""PyTorch inference backend adapter (CUDA / ROCm / XPU / MPS / CPU, ADR-004)."""

from __future__ import annotations

import gc
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback

_STEM_ALIASES: dict[str, str] = {
    "vocals": "vocals",
    "vocal": "vocals",
    "instrumental": "instrumental",
    "no vocals": "instrumental",
    "drums": "drums",
    "drum": "drums",
    "bass": "bass",
    "guitar": "guitar",
    "piano": "piano",
    "other": "other",
}
_PAREN_STEM_RE = re.compile(r"\(([^)]+)\)")


def _infer_stem_name(filename: str, fallback_stems: tuple[str, ...]) -> str:
    matches = _PAREN_STEM_RE.findall(filename)
    for token in reversed(matches):
        normalized = token.strip().lower()
        if normalized in _STEM_ALIASES:
            return _STEM_ALIASES[normalized]
    lowered = filename.lower()
    for alias, canonical in _STEM_ALIASES.items():
        if alias in lowered:
            return canonical
    return fallback_stems[0] if fallback_stems else "other"


class PyTorchBackend:
    """Lazy-loading PyTorch backend supporting FP16 autocast on GPU and CPU threading."""

    def __init__(self, device: str = "cpu") -> None:
        self._device = device
        self._spec: ModelSpec | None = None
        self._separator: Any = None
        self._model: Any = None
        self._import_error: str | None = None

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
        self._import_error = None

        try:
            import torch

            if self._device == "cpu":
                physical = max(1, (os.cpu_count() or 2) // 2)
                torch.set_num_threads(physical)
        except ImportError as exc:
            raise RuntimeError("PyTorch is not installed in the active environment.") from exc

        try:
            from audio_separator.separator import Separator

            class _SoundfileSeparator(Separator):  # type: ignore[misc]
                """Skip external ffmpeg probe; Alchemix decodes and writes WAV via soundfile."""

                def check_ffmpeg_installed(self) -> None:
                    return None

            separator = _SoundfileSeparator(
                model_file_dir=str(spec.local_path.parent),
                sample_rate=spec.sample_rate,
                output_format="WAV",
                use_soundfile=True,
                use_autocast=self._device.startswith(("cuda", "rocm", "xpu")),
            )
            separator.load_model(model_filename=spec.local_path.name)
            self._separator = separator
        except ImportError as exc:
            self._import_error = str(exc)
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
            if self._separator is None:
                detail = f" ({self._import_error})" if self._import_error else ""
                raise RuntimeError(
                    "audio-separator is required to execute PyTorch separation for "
                    f"{self._spec.model_id!r}{detail}."
                )
            if hasattr(self._separator, "separate_audio_array"):
                output = self._separator.separate_audio_array(audio, sample_rate)
            else:
                output = self._separate_via_tempfile(audio, sample_rate)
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

    def _separate_via_tempfile(self, audio: Any, sample_rate: int) -> dict[str, Any]:
        """Invoke audio-separator's file-based separate() API via a temporary folder."""
        import numpy as np
        import soundfile as sf

        assert self._spec is not None
        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[None, :]
        # soundfile expects shape (samples, channels).
        wav_data = arr.T if arr.shape[0] <= 8 else arr

        with tempfile.TemporaryDirectory(prefix="alchemix_sep_") as tmp:
            tmp_dir = Path(tmp)
            input_path = tmp_dir / "input.wav"
            out_dir = tmp_dir / "out"
            out_dir.mkdir(parents=True, exist_ok=True)
            sf.write(str(input_path), wav_data, sample_rate, subtype="FLOAT")

            self._separator.output_dir = str(out_dir)
            if getattr(self._separator, "model_instance", None) is not None:
                self._separator.model_instance.output_dir = str(out_dir)
            generated = self._separator.separate(str(input_path))

            result: dict[str, Any] = {}
            for item in generated or []:
                item_path = Path(item)
                if not item_path.is_absolute():
                    item_path = out_dir / item_path
                if not item_path.is_file():
                    continue
                stem_key = _infer_stem_name(item_path.name, self._spec.stems)
                stem_data, _stem_sr = sf.read(
                    str(item_path),
                    dtype="float32",
                    always_2d=True,
                )
                result[stem_key] = stem_data.T
            if not result:
                raise RuntimeError(
                    f"audio-separator produced no output files for {self._spec.model_id!r}."
                )
            return result

    def unload(self) -> None:
        """Release model weights and clear GPU/CPU caches."""
        self._separator = None
        self._model = None
        self._spec = None
        self._import_error = None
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
