"""Multi-stem separation task pipeline (4 stems in light, 6 stems in normal/studio)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alchemix.engines.base import HardwareBackend, ModeId, ProgressCallback, TaskType
from alchemix.engines.router import InferenceRouter
from alchemix.installer.manifest import ModelsManifest
from alchemix.tasks.base import build_model_spec, scale_progress

DEFAULT_STUDIO_CHUNK_SIZE = 352800  # 8 seconds @ 44.1 kHz


class StemsTask:
    """Separates audio into 4 stems (light) or 6 stems (normal/studio)."""

    @property
    def task_type(self) -> TaskType:
        return "stems"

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
        model_ids = manifest.mode_task_mapping[mode_id]["stems"]
        effective_chunk = chunk_size
        if mode_id == "studio" and effective_chunk is None:
            effective_chunk = DEFAULT_STUDIO_CHUNK_SIZE

        spec = build_model_spec(
            mode_id=mode_id,
            model_id=model_ids[0],
            models_dir=models_dir,
            manifest=manifest,
            chunk_size=effective_chunk,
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
            if on_progress is not None:
                on_progress(100.0, "completed")
            result: dict[str, Any] = {}
            for stem in spec.stems:
                if stem in outputs:
                    result[stem] = outputs[stem]
            return result if result else dict(outputs)
        finally:
            backend.unload()


__all__ = [
    "DEFAULT_STUDIO_CHUNK_SIZE",
    "StemsTask",
]
