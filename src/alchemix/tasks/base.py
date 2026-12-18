"""Common contract and helpers for separation tasks (SPEC-TECH §2.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

from alchemix.engines.base import (
    BackendName,
    HardwareBackend,
    ModeId,
    ModelSpec,
    ProgressCallback,
    TaskType,
)
from alchemix.engines.router import InferenceRouter
from alchemix.installer.manifest import ModelsManifest


@runtime_checkable
class SeparationTask(Protocol):
    """Contract shared by Acapella, Instrumental, and Stems task pipelines."""

    @property
    def task_type(self) -> TaskType: ...

    def execute(
        self,
        *,
        mode_id: ModeId,
        audio: Any,
        sample_rate: int,
        models_dir: Path,
        manifest: ModelsManifest,
        router: InferenceRouter,
        hardware: HardwareBackend | Any,
        chunk_size: int | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]: ...


def build_model_spec(
    *,
    mode_id: ModeId,
    model_id: str,
    models_dir: Path,
    manifest: ModelsManifest,
    chunk_size: int | None = None,
    overlap: int = 2,
) -> ModelSpec:
    """Resolve a manifest entry into a mode-isolated ModelSpec."""
    entry = manifest.get_model(model_id)
    local_path = Path(models_dir) / mode_id / entry.id / entry.primary_filename
    engine_pref = cast(tuple[BackendName, ...], entry.engines)
    return ModelSpec(
        model_id=entry.id,
        local_path=local_path,
        engine_preference=engine_pref,
        sample_rate=entry.sample_rate,
        stems=entry.stems,
        chunk_size=chunk_size,
        overlap=overlap,
    )


def scale_progress(
    on_progress: ProgressCallback | None,
    start: float,
    end: float,
) -> ProgressCallback | None:
    """Map a sub-step's 0..100 progress range onto [start, end]."""
    if on_progress is None:
        return None
    span = end - start

    def _wrapped(pct: float, stage: str) -> None:
        clamped = max(0.0, min(100.0, float(pct)))
        on_progress(start + span * (clamped / 100.0), stage)

    return _wrapped


def average_waveforms(a: Any, b: Any, *, weight_a: float = 0.5) -> Any:
    """Weighted average of two audio arrays (supports NumPy arrays and nested lists)."""
    weight_b = 1.0 - weight_a
    if hasattr(a, "__mul__") and hasattr(a, "__add__") and not isinstance(a, (list, tuple)):
        return (a * weight_a) + (b * weight_b)
    if isinstance(a, list) and isinstance(b, list):
        if not a:
            return []
        if isinstance(a[0], list):
            return [
                [weight_a * x + weight_b * y for x, y in zip(row_a, row_b, strict=True)]
                for row_a, row_b in zip(a, b, strict=True)
            ]
        return [weight_a * x + weight_b * y for x, y in zip(a, b, strict=True)]
    raise TypeError(f"Unsupported waveform types for averaging: {type(a).__name__}")


def pick_stem(outputs: dict[str, Any], preferred: tuple[str, ...]) -> Any:
    """Return the first matching stem array from outputs, or the first value."""
    for name in preferred:
        if name in outputs:
            return outputs[name]
    if not outputs:
        raise RuntimeError("Inference backend returned an empty stems dictionary.")
    return next(iter(outputs.values()))


__all__ = [
    "SeparationTask",
    "average_waveforms",
    "build_model_spec",
    "pick_stem",
    "scale_progress",
]
