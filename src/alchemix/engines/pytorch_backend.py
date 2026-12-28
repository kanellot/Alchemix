"""PyTorch inference backend adapter (CUDA / ROCm / XPU / MPS / CPU, ADR-004)."""

from __future__ import annotations

import contextlib
import gc
import importlib.machinery
import importlib.util
import json
import logging
import re
import sys
import tempfile
import types
from collections.abc import Iterator
from importlib import resources
from pathlib import Path, PureWindowsPath
from typing import Any

from alchemix.core.cpu_tuning import CpuTuningPolicy, compute_cpu_tuning_policy
from alchemix.core.errors import InferenceOomError
from alchemix.engines.base import BackendName, ModelSpec, ProgressCallback

logger = logging.getLogger(__name__)

_TQDM_PATCH_MODULES: tuple[str, ...] = (
    "audio_separator.separator.architectures.mdxc_separator",
    "audio_separator.separator.architectures.demucs_separator",
    "audio_separator.separator.architectures.mdx_separator",
    "audio_separator.separator.architectures.vr_separator",
)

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


_MDXC_CATALOG_SECTIONS: tuple[str, ...] = (
    "mdx23c_download_list",
    "mdx23c_download_vip_list",
    "roformer_download_list",
)


def _is_safe_yaml_filename(value: Any) -> bool:
    if not isinstance(value, str) or not value.endswith(".yaml"):
        return False
    if "/" in value or "\\" in value:
        return False
    if ".." in Path(value).parts or PureWindowsPath(value).drive:
        return False
    return Path(value).name == value and PureWindowsPath(value).name == value


def _lookup_yaml_in_catalog(catalog: Any, model_filename: str) -> str | None:
    if not isinstance(catalog, dict):
        return None
    for section in _MDXC_CATALOG_SECTIONS:
        entries = catalog.get(section)
        if not isinstance(entries, dict):
            continue
        for mapping in entries.values():
            if isinstance(mapping, dict) and model_filename in mapping:
                yaml_name = mapping[model_filename]
                if _is_safe_yaml_filename(yaml_name):
                    return str(yaml_name)
    return None


def _resolve_local_mdxc_yaml(model_dir: Path, model_filename: str) -> str | None:
    """Resolve an already-downloaded companion YAML inside model_dir."""
    candidates: list[str] = []

    with contextlib.suppress(Exception):
        raw_models = (
            resources.files("audio_separator").joinpath("models.json").read_text(encoding="utf-8")
        )
        yaml_from_pkg = _lookup_yaml_in_catalog(json.loads(raw_models), model_filename)
        if yaml_from_pkg is not None:
            candidates.append(yaml_from_pkg)

    download_checks_path = model_dir / "download_checks.json"
    if download_checks_path.is_file():
        with contextlib.suppress(Exception):
            dc_data = json.loads(download_checks_path.read_text(encoding="utf-8"))
            yaml_from_dc = _lookup_yaml_in_catalog(dc_data, model_filename)
            if yaml_from_dc is not None:
                candidates.append(yaml_from_dc)

    candidates.append(f"{Path(model_filename).stem}.yaml")

    resolved_dir = model_dir.resolve()
    for candidate in candidates:
        if not _is_safe_yaml_filename(candidate):
            continue
        candidate_path = (model_dir / candidate).resolve()
        if candidate_path.is_relative_to(resolved_dir) and candidate_path.is_file():
            return str(candidate_path)
    return None


def _verify_device_available(torch_mod: Any, device: str) -> None:
    """Fail fast when a GPU/accelerator device is requested but unavailable in PyTorch."""
    torch_version = getattr(torch_mod, "__version__", "unknown")
    if device.startswith(("cuda", "rocm")):
        cuda_mod = getattr(torch_mod, "cuda", None)
        is_available = bool(cuda_mod is not None and cuda_mod.is_available())
        if not is_available:
            extra = "rocm" if device.startswith("rocm") else "cuda"
            raise RuntimeError(
                f"Requested device '{device}' is unavailable in active PyTorch ({torch_version}). "
                f"Reinstall the {extra.upper()} environment with 'uv sync --extra {extra}'."
            )
        return
    if device.startswith("xpu"):
        xpu_mod = getattr(torch_mod, "xpu", None)
        is_available = bool(xpu_mod is not None and xpu_mod.is_available())
        if not is_available:
            raise RuntimeError(
                f"Requested device '{device}' is unavailable in active PyTorch ({torch_version})."
            )
        return
    if device.startswith("mps"):
        backends = getattr(torch_mod, "backends", None)
        mps_mod = getattr(backends, "mps", None)
        if mps_mod is not None and not mps_mod.is_available():
            raise RuntimeError(
                f"Requested device '{device}' is unavailable in active PyTorch ({torch_version})."
            )


@contextlib.contextmanager
def _forward_tqdm_progress(on_progress: ProgressCallback | None) -> Iterator[None]:
    """Forward audio-separator tqdm progress (0..1) monotonically to 10..95%."""
    if on_progress is None:
        yield
        return

    try:
        from tqdm import tqdm as base_tqdm
    except ImportError:
        yield
        return

    last_pct = 10

    def _emit_fraction(fraction: float) -> None:
        nonlocal last_pct
        with contextlib.suppress(Exception):
            clamped = max(0.0, min(1.0, float(fraction)))
            pct_int = round(10.0 + clamped * 85.0)
            if pct_int > last_pct:
                last_pct = pct_int
                on_progress(float(pct_int), "inferring")

    class _ForwardingTqdm(base_tqdm):  # type: ignore[misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._forwarded_n = 0.0
            super().__init__(*args, **kwargs)

        def __iter__(self) -> Iterator[Any]:
            total: float | None = None
            with contextlib.suppress(Exception):
                raw_total = getattr(self, "total", None)
                if raw_total is not None:
                    total = float(raw_total)
                elif getattr(self, "iterable", None) is not None:
                    total = float(len(self.iterable))
            for idx, item in enumerate(super().__iter__(), start=1):
                yield item
                if total is not None and total > 0:
                    _emit_fraction(idx / total)

        def update(self, n: float | None = 1) -> Any:
            result = super().update(n)
            with contextlib.suppress(Exception):
                if n is not None:
                    self._forwarded_n = getattr(self, "_forwarded_n", 0.0) + float(n)
                raw_total = getattr(self, "total", None)
                raw_current = getattr(self, "n", None)
                if raw_total is not None:
                    total = float(raw_total)
                    if total > 0:
                        forwarded_n = getattr(self, "_forwarded_n", 0.0)
                        current = (
                            forwarded_n
                            if getattr(self, "disable", False)
                            else (float(raw_current) if raw_current is not None else forwarded_n)
                        )
                        _emit_fraction(current / total)
            return result

    class _TqdmModuleProxy:
        """Lightweight proxy exposing _ForwardingTqdm without mutating global tqdm."""

        tqdm = _ForwardingTqdm

        def __init__(self, module: types.ModuleType) -> None:
            self._module = module

        def __getattr__(self, name: str) -> Any:
            return getattr(self._module, name)

    patched: list[tuple[Any, Any]] = []
    candidate_names = set(_TQDM_PATCH_MODULES)
    for mod_name in list(sys.modules):
        if mod_name.startswith("audio_separator."):
            candidate_names.add(mod_name)

    try:
        for mod_name in candidate_names:
            mod: Any = sys.modules.get(mod_name)
            if mod is None or not hasattr(mod, "tqdm"):
                continue
            original = mod.tqdm
            if isinstance(original, type) and (
                issubclass(original, base_tqdm) or original.__name__ == base_tqdm.__name__
            ):
                patched.append((mod, original))
                mod.tqdm = _ForwardingTqdm
            elif isinstance(original, types.ModuleType) and isinstance(
                getattr(original, "tqdm", None), type
            ):
                patched.append((mod, original))
                mod.tqdm = _TqdmModuleProxy(original)
            else:
                continue
        yield
    finally:
        for mod, original in reversed(patched):
            with contextlib.suppress(Exception):
                mod.tqdm = original


def _ensure_onnxruntime_stub() -> None:
    """Register a minimal onnxruntime stub when unavailable so audio-separator can import."""
    if "onnxruntime" in sys.modules:
        return
    if importlib.util.find_spec("onnxruntime") is not None:
        return

    def _preload_dlls(*_args: Any, **_kwargs: Any) -> None:
        return None

    def _get_available_providers() -> list[str]:
        return []

    stub: Any = types.ModuleType("onnxruntime")
    stub.__spec__ = importlib.machinery.ModuleSpec("onnxruntime", loader=None)
    stub.preload_dlls = _preload_dlls
    stub.get_available_providers = _get_available_providers
    stub.__alchemix_stub__ = True
    sys.modules["onnxruntime"] = stub
    logger.debug("Registered minimal onnxruntime stub because onnxruntime is not installed.")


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

        cpu_policy: CpuTuningPolicy | None = None
        try:
            import torch

            if self._device == "cpu":
                cpu_policy = compute_cpu_tuning_policy()
                torch.set_num_threads(cpu_policy.num_threads)
                with contextlib.suppress(RuntimeError):
                    torch.set_num_interop_threads(cpu_policy.interop_threads)
        except ImportError as exc:
            raise RuntimeError("PyTorch is not installed in the active environment.") from exc

        _verify_device_available(torch, self._device)
        use_autocast = self._device.startswith(("cuda", "rocm", "xpu"))
        if cpu_policy is not None:
            logger.info(
                "PyTorchBackend verified device=%s torch=%s use_autocast=%s "
                "cpu_policy=%s torch_num_threads=%d mdxc_overlap=%d demucs_shifts=%d",
                self._device,
                getattr(torch, "__version__", "unknown"),
                use_autocast,
                cpu_policy.strategy,
                torch.get_num_threads(),
                cpu_policy.mdxc_overlap,
                cpu_policy.demucs_shifts,
            )
        else:
            logger.info(
                "PyTorchBackend verified device=%s torch=%s use_autocast=%s torch_num_threads=%d",
                self._device,
                getattr(torch, "__version__", "unknown"),
                use_autocast,
                torch.get_num_threads(),
            )

        try:
            _ensure_onnxruntime_stub()
            from audio_separator.separator import Separator

            class _SoundfileSeparator(Separator):  # type: ignore[misc]
                """Skip external ffmpeg probe and resolve local checkpoints offline-first."""

                def check_ffmpeg_installed(self) -> None:
                    return None

                def download_model_files(
                    self, model_filename: str
                ) -> tuple[str, str, str, str, str | None]:
                    model_dir = Path(self.model_file_dir)
                    local_path = model_dir / model_filename
                    if local_path.is_file():
                        suffix = local_path.suffix.lower()
                        if suffix == ".th":
                            return (
                                model_filename,
                                "Demucs",
                                f"Demucs (local): {local_path.stem}",
                                str(local_path),
                                None,
                            )
                        if suffix == ".ckpt":
                            yaml_name = _resolve_local_mdxc_yaml(model_dir, model_filename)
                            if yaml_name is not None:
                                return (
                                    model_filename,
                                    "MDXC",
                                    f"MDXC (local): {local_path.stem}",
                                    str(local_path),
                                    yaml_name,
                                )
                    res: tuple[str, str, str, str, str | None] = super().download_model_files(
                        model_filename
                    )
                    return res

                def load_model_data_using_hash(self, model_path: str) -> dict[str, Any]:
                    path = Path(model_path)
                    if path.suffix.lower() == ".th" and path.is_file():
                        return {"models": [path.stem]}
                    data: dict[str, Any] = super().load_model_data_using_hash(model_path)
                    return data

            separator_kwargs: dict[str, Any] = {
                "model_file_dir": str(spec.local_path.parent),
                "sample_rate": spec.sample_rate,
                "output_format": "WAV",
                "use_soundfile": True,
                "use_autocast": use_autocast,
            }
            if cpu_policy is not None:
                # Pass full dicts because audio-separator replaces rather than merges them.
                separator_kwargs["mdxc_params"] = {
                    "segment_size": 256,
                    "override_model_segment_size": False,
                    "batch_size": 1,
                    "overlap": cpu_policy.mdxc_overlap,
                    "pitch_shift": 0,
                }
                separator_kwargs["demucs_params"] = {
                    "segment_size": "Default",
                    "shifts": cpu_policy.demucs_shifts,
                    "overlap": 0.25,
                    "segments_enabled": True,
                }

            separator = _SoundfileSeparator(**separator_kwargs)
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
                output = self._separate_via_tempfile(audio, sample_rate, on_progress=on_progress)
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

    def _separate_via_tempfile(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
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
            with _forward_tqdm_progress(on_progress):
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
