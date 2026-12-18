"""Instrumental separation task with strict sequential studio Ensemble (ADR-005/010)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from alchemix.engines.base import HardwareBackend, ModeId, ProgressCallback, TaskType
from alchemix.engines.router import InferenceRouter
from alchemix.installer.manifest import ModelsManifest
from alchemix.tasks.base import (
    average_waveforms,
    build_model_spec,
    pick_stem,
    scale_progress,
)


class InstrumentalTask:
    """Extracts the instrumental stem; runs sequential Ensemble in studio mode."""

    @property
    def task_type(self) -> TaskType:
        return "instrumental"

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
        model_ids = manifest.mode_task_mapping[mode_id]["instrumental"]

        if mode_id == "studio" and len(model_ids) >= 2:
            return self._execute_sequential_ensemble(
                mode_id=mode_id,
                model_id_first=model_ids[0],
                model_id_second=model_ids[1],
                audio=audio,
                sample_rate=sample_rate,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware=hardware,
                chunk_size=chunk_size,
                on_progress=on_progress,
            )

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
            inst = pick_stem(outputs, ("instrumental", "no_vocals"))
            if on_progress is not None:
                on_progress(100.0, "completed")
            return {"instrumental": inst}
        finally:
            backend.unload()

    def _execute_sequential_ensemble(
        self,
        *,
        mode_id: ModeId,
        model_id_first: str,
        model_id_second: str,
        audio: Any,
        sample_rate: int,
        models_dir: Path,
        manifest: ModelsManifest,
        router: InferenceRouter,
        hardware: HardwareBackend | Any,
        chunk_size: int | None,
        on_progress: ProgressCallback | None,
    ) -> dict[str, Any]:
        # Branch 1 (0-45%): load -> infer -> unload strictly before branch 2.
        spec_first = build_model_spec(
            mode_id=mode_id,
            model_id=model_id_first,
            models_dir=models_dir,
            manifest=manifest,
            chunk_size=chunk_size,
        )
        backend_first = router.select_backend(hardware, spec_first)
        try:
            if on_progress is not None:
                on_progress(0.0, "loading_model")
            backend_first.load_model(spec_first)
            out_first = backend_first.separate(
                audio,
                sample_rate,
                on_progress=scale_progress(on_progress, 5.0, 45.0),
            )
            inst_first = pick_stem(out_first, ("instrumental", "no_vocals"))
        finally:
            backend_first.unload()

        # Branch 2 (45-90%): first model is guaranteed unloaded so VRAM never doubles.
        spec_second = build_model_spec(
            mode_id=mode_id,
            model_id=model_id_second,
            models_dir=models_dir,
            manifest=manifest,
            chunk_size=chunk_size,
        )
        backend_second = router.select_backend(hardware, spec_second)
        try:
            if on_progress is not None:
                on_progress(45.0, "loading_model")
            backend_second.load_model(spec_second)
            out_second = backend_second.separate(
                audio,
                sample_rate,
                on_progress=scale_progress(on_progress, 50.0, 90.0),
            )
            inst_second = pick_stem(out_second, ("instrumental", "no_vocals"))
        finally:
            backend_second.unload()

        if on_progress is not None:
            on_progress(92.0, "ensembling")
        combined = average_waveforms(inst_first, inst_second, weight_a=0.5)
        if on_progress is not None:
            on_progress(100.0, "completed")
        return {"instrumental": combined}


__all__ = ["InstrumentalTask"]
