"""Audio loading, peaks, and HTTP 206 Range streaming endpoints."""

from __future__ import annotations

import tempfile
import urllib.parse
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from alchemix.api.server import AppState
from alchemix.audio_io.audio import parse_byte_range
from alchemix.core.errors import AudioUnsupportedOrCorruptError


class LoadAudioRequest(BaseModel):
    """Request body for POST /api/v1/audio/load."""

    file_path: str


_STREAM_CHUNK_BYTES = 256 * 1024
_UPLOAD_DIR = Path(tempfile.gettempdir()) / "alchemix_uploads"


def _iter_file_slice(path: Path, start: int, length: int) -> Any:
    remaining = length
    with path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(_STREAM_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def build_audio_router(state: AppState) -> APIRouter:
    """Create the /api/v1/audio APIRouter."""
    router = APIRouter(prefix="/api/v1/audio", tags=["audio"])

    @router.post("/load")
    async def load_audio(body: LoadAudioRequest) -> dict[str, Any]:
        record = state.audio_service.load_audio(body.file_path)
        return record.to_dict(include_peaks=True)

    @router.post("/upload")
    async def upload_audio(request: Request) -> dict[str, Any]:
        raw_name = request.headers.get("x-filename", "audio.wav")
        decoded_name = Path(urllib.parse.unquote(raw_name)).name.strip() or "audio.wav"
        payload = await request.body()
        if not payload:
            raise AudioUnsupportedOrCorruptError(
                f"Uploaded audio file '{decoded_name}' is empty.",
                details={"filename": decoded_name},
            )
        _UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        dest_path = _UPLOAD_DIR / f"{uuid.uuid4().hex[:12]}_{decoded_name}"
        dest_path.write_bytes(payload)
        try:
            record = state.audio_service.load_audio(dest_path)
        except Exception:
            dest_path.unlink(missing_ok=True)
            raise
        data = record.to_dict(include_peaks=True)
        data["filename"] = decoded_name
        return data

    @router.get("/{audio_id}/peaks")
    async def get_peaks(audio_id: str) -> dict[str, Any]:
        payload = state.audio_service.get_peaks(audio_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Audio not found: {audio_id}")
        return payload

    @router.get("/{audio_id}/stream")
    async def stream_audio(audio_id: str, request: Request) -> Response:
        record = state.audio_service.get_record(audio_id)
        if record is None or not record.file_path.is_file():
            raise HTTPException(status_code=404, detail=f"Audio not found: {audio_id}")

        file_size = record.file_path.stat().st_size
        range_header = request.headers.get("range")
        try:
            byte_range = parse_byte_range(range_header, file_size)
        except ValueError as exc:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{file_size}"},
                content=str(exc),
            )

        if byte_range is None:
            return StreamingResponse(
                _iter_file_slice(record.file_path, 0, file_size),
                status_code=200,
                media_type=record.metadata.mime_type,
                headers={
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(file_size),
                },
            )

        start, end = byte_range
        content_length = end - start + 1
        return StreamingResponse(
            _iter_file_slice(record.file_path, start, content_length),
            status_code=206,
            media_type=record.metadata.mime_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Content-Length": str(content_length),
            },
        )

    return router


__all__ = ["build_audio_router"]
