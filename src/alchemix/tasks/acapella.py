"""Acapella separation task pipeline (SPEC-TECH §2.1)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alchemix.engines.base import HardwareBackend, ModeId, ProgressCallback, TaskType
from alchemix.engines.router import InferenceRouter
from alchemix.installer.manifest import ModelsManifest
from alchemix.tasks.base import build_model_spec, pick_stem, scale_progress


class AcapellaTask:
    """Extracts the vocal stem using the active mode's assigned model."""

    @property
    def task_type(self) -> TaskType:
        return "acapella"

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
    ) -> dict[str, Any]:
        model_ids = manifest.mode_task_mapping[mode_id]["acapella"]
        spec = build_model_spec(
            mode_id=mode_id,
            model_id=model_ids[0],
            models_dir=models_dir,
            manifest=manifest,
            chunk_size=chunk_size,
        )
        backend = router.select_backend(hardware, spec)
        try:
            if on_progress is not None:
                on_progress(5.0, "loading_model")
            backend.load_model(spec)
            outputs = backend.separate(
                audio,
                sample_rate,
                on_progress=scale_progress(on_progress, 10.0, 95.0),
            )
            vocals = pick_stem(outputs, ("vocals", "acapella"))
            if on_progress is not None:
                on_progress(100.0, "completed")
            return {"vocals": vocals}
        finally:
            backend.unload()


__all__ = ["AcapellaTask"]
