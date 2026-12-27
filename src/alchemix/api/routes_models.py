"""Model catalog, transactional mode download, activation, repair, and delete routes."""

from __future__ import annotations

import logging
import threading
import traceback
import uuid
from typing import Any, cast

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from alchemix.api.server import AppState
from alchemix.core.config import VALID_MODES, ModeId
from alchemix.core.errors import AlchemixError
from alchemix.core.runtime_backend import (
    compute_effective_mode_policy,
    resolve_effective_backend,
)
from alchemix.installer.downloader import DownloadCancelledError, _redact_urls_in_text

logger = logging.getLogger("alchemix.api.models")


class ModeRequest(BaseModel):
    """Request body selecting a capacity mode."""

    mode: str


def _validate_mode(raw_mode: str) -> ModeId:
    if raw_mode not in VALID_MODES:
        raise ValueError(f"Unsupported mode {raw_mode!r}; expected one of {VALID_MODES}")
    return cast(ModeId, raw_mode)


def build_models_router(state: AppState) -> APIRouter:
    """Create the /api/v1/models and /api/v1/modes APIRouter."""
    router = APIRouter(prefix="/api/v1", tags=["models"])

    def _spawn_download(mode_id: ModeId, *, repair: bool = False) -> str:
        download_id = uuid.uuid4().hex[:12]
        cancel_event = threading.Event()
        with state._downloads_lock:
            state.active_downloads[download_id] = cancel_event

        def _on_progress(payload: dict[str, Any]) -> None:
            event_payload = dict(payload)
            event_payload["download_id"] = download_id
            stage = event_payload.get("stage")
            if stage == "completed":
                state.event_hub.publish("download.completed", event_payload)
            elif stage == "cancelled":
                state.event_hub.publish("download.cancelled", event_payload)
            else:
                state.event_hub.publish("download.progress", event_payload)

        def _worker() -> None:
            logger.info(
                "Download job started: download_id=%s mode=%s repair=%s",
                download_id,
                mode_id,
                repair,
            )
            try:
                if repair:
                    state.mode_manager.repair_mode(
                        mode_id,
                        cancel_event=cancel_event,
                        on_progress=_on_progress,
                    )
                else:
                    state.mode_manager.install_mode(
                        mode_id,
                        cancel_event=cancel_event,
                        on_progress=_on_progress,
                    )
            except DownloadCancelledError:
                logger.info(
                    "Download job cancelled: download_id=%s mode=%s",
                    download_id,
                    mode_id,
                )
            except AlchemixError as exc:
                logger.warning(
                    "Download job failed: download_id=%s mode=%s code=%s message=%s",
                    download_id,
                    mode_id,
                    exc.error_code,
                    _redact_urls_in_text(str(exc)),
                )
                err = exc.to_dict()
                err["download_id"] = download_id
                err["mode"] = mode_id
                state.event_hub.publish("download.error", err)
            except Exception as exc:
                sanitized_tb = _redact_urls_in_text(traceback.format_exc())
                logger.error(
                    "Unexpected error in download job: download_id=%s mode=%s\n%s",
                    download_id,
                    mode_id,
                    sanitized_tb,
                )
                state.event_hub.publish(
                    "download.error",
                    {
                        "download_id": download_id,
                        "mode": mode_id,
                        "error_code": "ERR_INTERNAL",
                        "i18n_key": "errors.internal",
                        "details": {"message": _redact_urls_in_text(str(exc))},
                    },
                )
            finally:
                with state._downloads_lock:
                    state.active_downloads.pop(download_id, None)

        threading.Thread(target=_worker, daemon=True).start()
        return download_id

    @router.get("/models/catalog")
    async def get_catalog() -> dict[str, Any]:
        return {
            "manifest_version": state.manifest.manifest_version,
            "modes": state.mode_manager.get_modes_summary(),
            "models": [entry.to_dict() for entry in state.manifest.models.values()],
        }

    def _enforce_mode_supported(mode_id: ModeId) -> None:
        profile = state.get_hardware_profile()
        profile_dict = dict(profile.to_dict())
        detected_backend = profile_dict.get("recommended_backend")
        eff = resolve_effective_backend(
            state.config_manager.load().active_backend,
            detected_backend=detected_backend,
        )
        allowed_modes, mode_restrictions = compute_effective_mode_policy(
            profile_dict,
            eff.backend,
        )
        if mode_id not in allowed_modes:
            reason = mode_restrictions.get(
                mode_id,
                f"Mode '{mode_id}' is not supported on backend '{eff.backend}'.",
            )
            raise HTTPException(
                status_code=409,
                detail={
                    "error_code": "ERR_MODE_UNSUPPORTED_BY_BACKEND",
                    "i18n_key": "errors.mode_unsupported_by_backend",
                    "details": {
                        "mode": mode_id,
                        "backend": eff.backend,
                        "reason": reason,
                    },
                },
            )

    @router.post("/models/plan")
    async def plan_download(body: ModeRequest) -> dict[str, Any]:
        try:
            mode_id = _validate_mode(body.mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _enforce_mode_supported(mode_id)
        plan = state.mode_manager.downloader.plan_mode_download(mode_id, check_disk_space=False)
        return plan.to_dict()

    @router.post("/models/download")
    async def start_download(body: ModeRequest) -> dict[str, str]:
        try:
            mode_id = _validate_mode(body.mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _enforce_mode_supported(mode_id)
        download_id = _spawn_download(mode_id, repair=False)
        return {"download_id": download_id}

    @router.post("/models/download/{download_id}/cancel")
    async def cancel_download(download_id: str) -> dict[str, str]:
        with state._downloads_lock:
            event = state.active_downloads.get(download_id)
        if event is None:
            raise HTTPException(status_code=404, detail=f"Unknown download_id: {download_id}")
        logger.info("Download cancellation requested: download_id=%s", download_id)
        event.set()
        return {"status": "cancelled"}

    @router.post("/modes/{mode_id}/activate")
    async def activate_mode(mode_id: str) -> dict[str, Any]:
        try:
            valid_mode = _validate_mode(mode_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _enforce_mode_supported(valid_mode)
        return state.mode_manager.activate_mode(valid_mode)

    @router.post("/modes/{mode_id}/repair")
    async def repair_mode(mode_id: str) -> dict[str, Any]:
        try:
            valid_mode = _validate_mode(mode_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _enforce_mode_supported(valid_mode)
        _status, missing = state.mode_manager.validate_mode_integrity(valid_mode)
        download_id = _spawn_download(valid_mode, repair=True)
        return {"download_id": download_id, "missing_assets": missing}

    @router.delete("/modes/{mode_id}")
    async def delete_mode(mode_id: str) -> dict[str, Any]:
        try:
            valid_mode = _validate_mode(mode_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return state.mode_manager.delete_mode(valid_mode)

    return router


__all__ = ["build_models_router"]
