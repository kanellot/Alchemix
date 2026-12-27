"""Runtime effective backend resolution and process-wide hardware profile cache.

Precedence: override > config > detected > fallback.
Never mutates config.json.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

logger = logging.getLogger(__name__)

OVERRIDE_ENV_VAR = "ALCHEMIX_BACKEND_OVERRIDE"
VALID_BACKENDS: frozenset[str] = frozenset(
    ("cuda", "rocm", "xpu", "directml", "macos", "cpu")
)
BackendSource = Literal["override", "config", "detected", "fallback"]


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
_cached_hardware_profile: Any = None
_cached_probes: dict[str, bool] | None = None


def _normalize_backend(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    return normalized if normalized in VALID_BACKENDS else None


def has_cuda() -> bool:
    """Return True if PyTorch reports CUDA availability in the active environment."""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def has_dml() -> bool:
    """Return True if ONNX Runtime exposes DmlExecutionProvider."""
    try:
        import onnxruntime as ort  # type: ignore[import-untyped]

        return "DmlExecutionProvider" in ort.get_available_providers()
    except Exception:
        return False


def has_xpu() -> bool:
    """Return True if PyTorch reports XPU availability in the active environment."""
    try:
        import torch

        return bool(hasattr(torch, "xpu") and torch.xpu.is_available())
    except Exception:
        return False


def probe_active_env_backends(*, force_refresh: bool = False) -> dict[str, bool]:
    """Probe available hardware backends in the active Python environment (cached)."""
    global _cached_probes
    with _cache_lock:
        if _cached_probes is not None and not force_refresh:
            return dict(_cached_probes)
        probes = {
            "cuda": has_cuda(),
            "directml": has_dml(),
            "xpu": has_xpu(),
        }
        _cached_probes = probes
        return dict(probes)


def get_cached_hardware_profile() -> Any:
    """Run detect_hardware() at most once per process and cache the result."""
    global _cached_hardware_profile
    with _cache_lock:
        if _cached_hardware_profile is not None:
            return _cached_hardware_profile
        from launcher.detect_hardware import detect_hardware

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

    Performs a lightweight runtime availability check so selecting ``cuda`` in a
    non-CUDA environment degrades cleanly to ``directml`` (if available) or ``cpu``.
    Never mutates ``config.json``.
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

    if candidate in {"cuda", "directml"}:
        probes = probe_fn() if probe_fn is not None else probe_active_env_backends()
        if candidate == "cuda" and not probes.get("cuda", False):
            candidate = "directml" if probes.get("directml", False) else "cpu"
            source = "fallback"
        elif (
            candidate == "directml"
            and not probes.get("directml", False)
            and source != "override"
        ):
            candidate = "cpu"
            source = "fallback"

    return EffectiveBackend(
        backend=candidate,
        source=source,
        configured_backend=configured_value,
        detected_backend=detected_value,
        override_value=override_value,
    )


__all__ = [
    "OVERRIDE_ENV_VAR",
    "VALID_BACKENDS",
    "BackendSource",
    "EffectiveBackend",
    "get_cached_hardware_profile",
    "has_cuda",
    "has_dml",
    "has_xpu",
    "probe_active_env_backends",
    "reset_hardware_profile_cache",
    "resolve_effective_backend",
]
