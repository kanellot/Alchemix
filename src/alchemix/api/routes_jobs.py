"""Job launch, status polling, and transactional cancellation endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from alchemix.api.server import AppState
from alchemix.engines.base import TaskType


class CreateJobRequest(BaseModel):
    """Request body for POST /api/v1/jobs."""

    audio_id: str
    task: Literal["acapella", "instrumental", "stems"]


def build_jobs_router(state: AppState) -> APIRouter:
    """Create the /api/v1/jobs APIRouter."""
    router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])
    track_cache: dict[tuple[str, str], Any] = {}

    @router.post("")
    async def create_job(body: CreateJobRequest) -> dict[str, Any]:
        audio_record = state.audio_service.get_record(body.audio_id)
        if audio_record is None:
            raise HTTPException(status_code=404, detail=f"Audio not found: {body.audio_id}")
        task_name: TaskType = body.task
        record = state.job_manager.start_job(
            audio_path=audio_record.file_path,
            task=task_name,
            duration_sec=audio_record.metadata.duration_sec,
        )
        return {"job_id": record.job_id, "status": record.status}

    @router.get("/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        record = state.job_manager.get_job(job_id)
        if record is None:
            raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
        payload = record.to_dict()
        if record.status == "completed" and record.output_files:
            enriched_tracks: list[dict[str, Any]] = []
            for stem, file_path in record.output_files.items():
                cache_key = (job_id, file_path)
                track_rec = track_cache.get(cache_key)
                if track_rec is None:
                    track_rec = state.audio_service.register_result_track(file_path)
                    track_cache[cache_key] = track_rec
                enriched_tracks.append(
                    {
                        "stem": stem,
                        "audio_id": track_rec.audio_id,
                        "file_path": file_path,
                        "peaks": list(track_rec.peaks),
                    }
                )
            payload["tracks"] = enriched_tracks
        return payload

    @router.post("/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        try:
            result = state.job_manager.cancel(job_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"status": result["status"]}

    return router


__all__ = ["build_jobs_router"]
