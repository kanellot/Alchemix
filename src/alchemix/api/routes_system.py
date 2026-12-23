"""System endpoints: hardware detection, config CRUD, and OS folder dialogs."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from alchemix.api.server import AppState
from alchemix.window_bounds import (
    apply_maximized_bounds,
    apply_restored_bounds,
    get_window_hwnd,
    get_window_rect,
    set_window_min_size,
    start_native_drag,
    start_native_resize,
)


class ConfigPatch(BaseModel):
    """Request body for PATCH /api/v1/system/config."""

    language: str | None = None
    output_dir: str | None = None
    onboarding_completed: bool | None = None
    active_backend: str | None = None
    ui_preferences: dict[str, Any] | None = None


class OpenFolderRequest(BaseModel):
    """Request body for POST /api/v1/system/open-folder."""

    path: str


class WindowResizeRequest(BaseModel):
    """Request body for POST /api/v1/system/window/start-resize."""

    edge: Literal[
        "left",
        "right",
        "top",
        "bottom",
        "top-left",
        "top-right",
        "bottom-left",
        "bottom-right",
    ]


class WindowMinSizeRequest(BaseModel):
    """Request body for POST /api/v1/system/window/min-size."""

    min_width: int = Field(ge=320, le=7680)
    min_height: int = Field(ge=240, le=4320)


def _open_folder_in_os(path: Path) -> None:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def build_system_router(state: AppState) -> APIRouter:
    """Create the /api/v1/system APIRouter."""
    router = APIRouter(prefix="/api/v1/system", tags=["system"])

    @router.get("/hardware")
    async def get_hardware() -> dict[str, Any]:
        from launcher.detect_hardware import detect_hardware

        profile = detect_hardware()
        return profile.to_dict()

    @router.get("/config")
    async def get_config() -> dict[str, Any]:
        payload = state.config_manager.load().to_dict()
        payload["models_dir"] = str(state.models_dir)
        return payload

    @router.patch("/config")
    async def patch_config(body: ConfigPatch) -> dict[str, Any]:
        changes = body.model_dump(exclude_none=True)
        try:
            updated = state.config_manager.update(**changes)
        except (KeyError, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "error_code": "ERR_INVALID_CONFIG",
                    "i18n_key": "errors.invalid_config",
                    "details": {"message": str(exc)},
                },
            ) from exc
        payload = updated.to_dict()
        payload["models_dir"] = str(state.models_dir)
        return payload

    @router.post("/select-folder")
    async def select_folder() -> dict[str, str | None]:
        window = state.window
        if window is None:
            return {"path": None}

        def _pick_folder() -> str | None:
            import webview

            selected = window.create_file_dialog(webview.FOLDER_DIALOG)
            if isinstance(selected, (list, tuple)) and selected:
                return str(selected[0])
            if isinstance(selected, str) and selected:
                return selected
            return None

        try:
            selected_path = await asyncio.to_thread(_pick_folder)
            return {"path": selected_path}
        except Exception:
            return {"path": None}

    @router.post("/select-audio-file")
    async def select_audio_file() -> dict[str, Any]:
        window = state.window
        if window is None:
            return {"path": None, "supported": False}

        def _pick_audio() -> str | None:
            import webview

            dialog_type = getattr(getattr(webview, "FileDialog", webview), "OPEN", None)
            if dialog_type is None:
                dialog_type = webview.OPEN_DIALOG
            selected = window.create_file_dialog(
                dialog_type,
                allow_multiple=False,
                file_types=(
                    "Audio files (*.wav;*.flac;*.mp3;*.ogg;*.aiff;*.aif)",
                    "All files (*.*)",
                ),
            )
            if isinstance(selected, (list, tuple)) and selected:
                return str(selected[0])
            if isinstance(selected, str) and selected:
                return selected
            return None

        try:
            selected_path = await asyncio.to_thread(_pick_audio)
            return {"path": selected_path, "supported": True}
        except Exception:
            return {"path": None, "supported": False}

    @router.post("/open-folder", status_code=204, response_class=Response)
    async def open_folder(body: OpenFolderRequest) -> None:
        _open_folder_in_os(Path(body.path))

    @router.get("/window/state")
    async def get_window_state() -> dict[str, bool]:
        if state.window is None:
            return {"is_maximized": False, "native_drag": bool(state.use_native_drag)}
        return {
            "is_maximized": bool(state.is_maximized),
            "native_drag": bool(state.use_native_drag),
        }

    @router.post("/window/minimize")
    async def minimize_window() -> dict[str, bool]:
        window = state.window
        if window is None:
            return {"ok": False, "is_maximized": False}
        try:
            window.minimize()
            return {"ok": True, "is_maximized": bool(state.is_maximized)}
        except Exception:
            return {"ok": False, "is_maximized": bool(state.is_maximized)}

    @router.post("/window/toggle-maximize")
    async def toggle_maximize_window() -> dict[str, bool]:
        window = state.window
        if window is None:
            return {"ok": False, "is_maximized": False}
        try:
            if state.use_native_drag:
                if state.is_maximized:
                    ok = apply_restored_bounds(
                        window,
                        state.restore_bounds,
                        state.restore_width,
                        state.restore_height,
                    )
                    if ok:
                        state.is_maximized = False
                    return {"ok": bool(ok), "is_maximized": bool(state.is_maximized)}
                hwnd = get_window_hwnd(window)
                if hwnd is not None:
                    current_rect = get_window_rect(hwnd)
                    if current_rect is not None:
                        state.restore_bounds = current_rect
                bounds = apply_maximized_bounds(window)
                if bounds is not None:
                    state.is_maximized = True
                return {"ok": bounds is not None, "is_maximized": bool(state.is_maximized)}

            if state.is_maximized:
                window.restore()
                state.is_maximized = False
            else:
                window.maximize()
                state.is_maximized = True
            return {"ok": True, "is_maximized": bool(state.is_maximized)}
        except Exception:
            return {"ok": False, "is_maximized": bool(state.is_maximized)}

    @router.post("/window/start-drag")
    async def start_drag_window() -> dict[str, bool]:
        window = state.window
        if window is None or state.is_maximized:
            return {"ok": False, "supported": bool(state.use_native_drag)}
        if not state.use_native_drag:
            return {"ok": False, "supported": False}
        try:
            ok = await asyncio.to_thread(start_native_drag, window)
            return {"ok": bool(ok), "supported": True}
        except Exception:
            return {"ok": False, "supported": True}

    @router.post("/window/start-resize")
    async def start_resize_window(body: WindowResizeRequest) -> dict[str, bool]:
        window = state.window
        if window is None or state.is_maximized or not state.use_native_drag:
            return {"ok": False, "supported": bool(state.use_native_drag)}
        try:
            ok = await asyncio.to_thread(start_native_resize, window, body.edge)
            return {"ok": bool(ok), "supported": True}
        except Exception:
            return {"ok": False, "supported": True}

    @router.post("/window/min-size")
    async def set_min_size_window(body: WindowMinSizeRequest) -> dict[str, bool]:
        window = state.window
        if window is None or not state.use_native_drag:
            return {"ok": False, "supported": bool(state.use_native_drag)}
        try:
            ok = await asyncio.to_thread(
                set_window_min_size,
                window,
                body.min_width,
                body.min_height,
            )
            return {"ok": bool(ok), "supported": True}
        except Exception:
            return {"ok": False, "supported": True}

    @router.post("/window/close")
    async def close_window() -> dict[str, bool]:
        window = state.window
        if window is None:
            return {"ok": False}
        state.cancel_all_operations()

        def _destroy() -> None:
            try:
                window.destroy()
            except Exception:
                pass

        timer = threading.Timer(0.05, _destroy)
        timer.daemon = True
        timer.start()
        return {"ok": True}

    return router


__all__ = ["build_system_router"]
