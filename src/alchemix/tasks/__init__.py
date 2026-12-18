"""Separation task pipelines (Acapella, Instrumental, Stems)."""

from __future__ import annotations

from alchemix.engines.base import TaskType
from alchemix.tasks.acapella import AcapellaTask
from alchemix.tasks.base import (
    SeparationTask,
    average_waveforms,
    build_model_spec,
    pick_stem,
    scale_progress,
)
from alchemix.tasks.instrumental import InstrumentalTask
from alchemix.tasks.stems import DEFAULT_STUDIO_CHUNK_SIZE, StemsTask

TASK_REGISTRY: dict[TaskType, SeparationTask] = {
    "acapella": AcapellaTask(),
    "instrumental": InstrumentalTask(),
    "stems": StemsTask(),
}


def get_task(task_type: TaskType) -> SeparationTask:
    """Return the SeparationTask implementation for task_type."""
    if task_type not in TASK_REGISTRY:
        raise ValueError(f"Unsupported task_type: {task_type!r}")
    return TASK_REGISTRY[task_type]


__all__ = [
    "DEFAULT_STUDIO_CHUNK_SIZE",
    "TASK_REGISTRY",
    "AcapellaTask",
    "InstrumentalTask",
    "SeparationTask",
    "StemsTask",
    "average_waveforms",
    "build_model_spec",
    "get_task",
    "pick_stem",
    "scale_progress",
]
