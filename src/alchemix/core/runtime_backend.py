"""Runtime effective backend resolution and process-wide hardware profile cache.

Precedence: override > config > detected > fallback.
Never mutates config.json.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from alchemix.platform.hardware import (
    HARDWARE_PROFILE_ENV_VAR,
    HardwareProfile,
    detect_hardware,
)

logger = logging.getLogger(__name__)

OVERRIDE_ENV_VAR = "ALCHEMIX_BACKEND_OVERRIDE"
VALID_BACKENDS: frozenset[str] = frozenset(("cuda", "rocm", "xpu", "macos", "cpu"))
SUPPORTED_PYTORCH_FORMATS: frozenset[str] = frozenset(("ckpt", "th", "safetensors"))
BackendSource = Literal["override", "config", "detected", "fallback"]
_DEFAULT_MODES: tuple[str, ...] = ("light", "normal", "studio")
_DEFAULT_MANIFEST_PATH = Path(__file__).resolve().parents[3] / "manifests" / "models_manifest.json"


@dataclass(frozen=True)
class EffectiveBackend:
    """Resolved backend selection for the active runtime environment."""

    backend: str
    source: BackendSource
    configured_backend: str | None
    detected_backend: str | None
    override_value: str | None

    @property
    def is_override(self) -> bool:
        return self.source == "override"


_cache_lock = threading.Lock()
_cached_hardware_profile: HardwareProfile | None = None
_cached_probes: dict[str, bool] | None = None


def _normalize_backend(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    return normalized if normalized in VALID_BACKENDS else None


def has_cuda() -> bool:
    """Return True if PyTorch reports CUDA (or ROCm HIP) availability."""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def has_xpu() -> bool:
    """Return True if PyTorch reports XPU availability in the active environment."""
    try:
        import torch

        return bool(hasattr(torch, "xpu") and torch.xpu.is_available())
    except Exception:
        return False


def has_mps() -> bool:
    """Return True if PyTorch reports Apple MPS availability in the active environment."""
    try:
        import torch

        mps_backend = getattr(getattr(torch, "backends", None), "mps", None)
        return bool(mps_backend is not None and mps_backend.is_available())
    except Exception:
        return False


def probe_active_env_backends(*, force_refresh: bool = False) -> dict[str, bool]:
    """Probe available PyTorch backends in the active Python environment (cached)."""
    global _cached_probes
    with _cache_lock:
        if _cached_probes is not None and not force_refresh:
            return dict(_cached_probes)
        probes = {
            "cuda": has_cuda(),
            "xpu": has_xpu(),
            "mps": has_mps(),
        }
        _cached_probes = probes
        return dict(probes)


def get_cached_hardware_profile() -> HardwareProfile:
    """Return the cached HardwareProfile, preferring the env payload when present."""
    global _cached_hardware_profile
    with _cache_lock:
        if _cached_hardware_profile is not None:
            return _cached_hardware_profile
        raw_profile = os.environ.get(HARDWARE_PROFILE_ENV_VAR)
        if raw_profile:
            try:
                profile = HardwareProfile.from_json(raw_profile)
            except ValueError as exc:
                logger.warning(
                    "Ignoring invalid %s payload (%s); falling back to local hardware probe",
                    HARDWARE_PROFILE_ENV_VAR,
                    exc,
                )
            else:
                _cached_hardware_profile = profile
                return profile
        profile = detect_hardware()
        _cached_hardware_profile = profile
        return profile


def reset_hardware_profile_cache() -> None:
    """Clear the cached hardware profile and runtime probe results (for tests)."""
    global _cached_hardware_profile, _cached_probes
    with _cache_lock:
        _cached_hardware_profile = None
        _cached_probes = None


def resolve_effective_backend(
    configured_backend: str | None,
    detected_backend: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    probe_fn: Callable[[], dict[str, bool]] | None = None,
) -> EffectiveBackend:
    """Resolve effective backend with precedence: override > config > detected > fallback.

    Performs a lightweight runtime availability check so requesting an unavailable
    accelerated backend (``cuda``, ``rocm``, ``xpu``, ``macos``) degrades cleanly
    to ``cpu``. Never mutates ``config.json``.
    """
    env_map = env if env is not None else os.environ
    override_raw = env_map.get(OVERRIDE_ENV_VAR)
    override_value = _normalize_backend(override_raw)
    if override_raw is not None and override_raw.strip() and override_value is None:
        logger.warning(
            "Ignoring invalid %s value %r (valid backends: %s)",
            OVERRIDE_ENV_VAR,
            override_raw,
            ", ".join(sorted(VALID_BACKENDS)),
        )
    configured_value = _normalize_backend(configured_backend)
    detected_value = _normalize_backend(detected_backend)

    if override_value is not None:
        candidate = override_value
        source: BackendSource = "override"
    elif configured_value is not None:
        candidate = configured_value
        source = "config"
    elif detected_value is not None:
        candidate = detected_value
        source = "detected"
    else:
        candidate = "cpu"
        source = "fallback"

    if candidate in {"cuda", "rocm", "xpu", "macos"}:
        probes = probe_fn() if probe_fn is not None else probe_active_env_backends()
        probe_key = (
            "cuda" if candidate in {"cuda", "rocm"} else ("mps" if candidate == "macos" else "xpu")
        )
        if not probes.get(probe_key, False):
            candidate = "cpu"
            source = "fallback"

    return EffectiveBackend(
        backend=candidate,
        source=source,
        configured_backend=configured_value,
        detected_backend=detected_value,
        override_value=override_value,
    )


def _load_manifest_data(manifest_path: Path | None) -> dict[str, Any] | None:
    target = manifest_path if manifest_path is not None else _DEFAULT_MANIFEST_PATH
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception as exc:
        logger.warning("Failed to read manifest for mode policy at %s: %s", target, exc)
        return None


def compute_effective_mode_policy(
    profile_dict: dict[str, Any],
    effective_backend: str,
    manifest_path: Path | None = None,
) -> tuple[list[str], dict[str, str]]:
    """Compute effective (allowed_modes, mode_restrictions) for the active backend.

    - Enforces CPU-only restriction to ``["light"]``.
    - Cross-checks ``manifests/models_manifest.json`` so any mode whose models are
      not all supported by ``PyTorchBackend`` (format in ``ckpt/th/safetensors`` and
      ``"pytorch"`` in ``engines``) is blocked with a clear reason.
    - Preserves existing hardware VRAM/RAM restrictions when ``effective_backend != "cpu"``.
    """
    raw_allowed = profile_dict.get("allowed_modes")
    allowed: list[str] = (
        [str(m) for m in raw_allowed if isinstance(m, str)]
        if isinstance(raw_allowed, list)
        else list(_DEFAULT_MODES)
    )
    raw_restrictions = profile_dict.get("mode_restrictions")
    restrictions: dict[str, str] = (
        {str(k): str(v) for k, v in raw_restrictions.items()}
        if isinstance(raw_restrictions, dict)
        else {}
    )

    if effective_backend == "cpu":
        allowed = [m for m in allowed if m == "light"] or ["light"]
        restrictions["normal"] = (
            "Normal mode requires a dedicated GPU with at least 6 GB VRAM (current backend: CPU)."
        )
        restrictions["studio"] = (
            "Studio mode requires a dedicated GPU with at least 8 GB VRAM (current backend: CPU)."
        )

    manifest = _load_manifest_data(manifest_path)
    if manifest is not None:
        models_by_id: dict[str, dict[str, Any]] = {}
        raw_models = manifest.get("models")
        if isinstance(raw_models, list):
            for entry in raw_models:
                if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                    models_by_id[entry["id"]] = entry

        mode_task_mapping = manifest.get("mode_task_mapping")
        if isinstance(mode_task_mapping, dict):
            for mode_id, task_map in mode_task_mapping.items():
                if not isinstance(mode_id, str) or mode_id not in allowed:
                    continue
                if not isinstance(task_map, dict):
                    continue
                unsupported_reason: str | None = None
                for model_ids in task_map.values():
                    if not isinstance(model_ids, list):
                        continue
                    for model_id in model_ids:
                        if not isinstance(model_id, str):
                            continue
                        model = models_by_id.get(model_id)
                        if model is None:
                            unsupported_reason = (
                                f"Mode {mode_id!r} references unknown model {model_id!r}."
                            )
                            break
                        fmt = str(model.get("format", "")).lower().lstrip(".")
                        engines = model.get("engines")
                        engine_list = (
                            [str(e).lower() for e in engines] if isinstance(engines, list) else []
                        )
                        if fmt not in SUPPORTED_PYTORCH_FORMATS or "pytorch" not in engine_list:
                            unsupported_reason = (
                                f"Model {model_id!r} (format={fmt!r}, engines={engine_list}) "
                                "is not supported by PyTorchBackend."
                            )
                            break
                    if unsupported_reason is not None:
                        break
                if unsupported_reason is not None:
                    allowed = [m for m in allowed if m != mode_id]
                    restrictions[mode_id] = unsupported_reason

    return allowed, restrictions


__all__ = [
    "OVERRIDE_ENV_VAR",
    "SUPPORTED_PYTORCH_FORMATS",
    "VALID_BACKENDS",
    "BackendSource",
    "EffectiveBackend",
    "compute_effective_mode_policy",
    "get_cached_hardware_profile",
    "has_cuda",
    "has_mps",
    "has_xpu",
    "probe_active_env_backends",
    "reset_hardware_profile_cache",
    "resolve_effective_backend",
]
