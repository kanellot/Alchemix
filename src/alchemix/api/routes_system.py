"""System endpoints: hardware detection, config CRUD, and OS folder dialogs."""

from __future__ import annotations

import asyncio
import contextlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from alchemix.api.server import AppState
from alchemix.core.config import get_data_dir
from alchemix.core.logging_utils import (
    MAX_CLIENT_ERROR_MESSAGE_LEN,
    MAX_CLIENT_ERROR_SOURCE_LEN,
    MAX_CLIENT_ERROR_STACK_LEN,
    build_session_header,
)
from alchemix.core.runtime_backend import (
    compute_effective_mode_policy,
    resolve_effective_backend,
)
from alchemix.desktop.window_bounds import (
    apply_maximized_bounds,
    apply_restored_bounds,
    get_window_hwnd,
    get_window_rect,
    is_native_window_maximized,
    reset_native_window_state_normal,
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
    enable_diagnostic_logs: bool | None = None
    ui_preferences: dict[str, Any] | None = None


class ClientErrorLogRequest(BaseModel):
    """Request body for POST /api/v1/system/logs/client-error."""

    message: str = Field(max_length=MAX_CLIENT_ERROR_MESSAGE_LEN)
    source: str = Field(default="", max_length=MAX_CLIENT_ERROR_SOURCE_LEN)
    stack: str = Field(default="", max_length=MAX_CLIENT_ERROR_STACK_LEN)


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


def _resolve_repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _is_dev_checkout(repo_root: Path) -> bool:
    resolved = repo_root.resolve()
    return any((candidate / ".git").exists() for candidate in (resolved, *resolved.parents))


def _is_valid_external_python(candidate: str | Path | None, venv_dir: Path) -> str | None:
    """Return a normalized path string if candidate is a real Python outside data_dir/.venv."""
    if not candidate:
        return None
    raw = str(candidate).strip()
    if not raw:
        return None
    if "microsoft\\windowsapps" in raw.lower().replace("/", "\\"):
        return None
    path = Path(raw)
    try:
        resolved = path.resolve(strict=False)
    except OSError:
        return None
    if "microsoft\\windowsapps" in str(resolved).lower().replace("/", "\\"):
        return None
    if not resolved.is_file():
        return None
    try:
        if resolved.is_relative_to(venv_dir):
            return None
    except ValueError:
        pass
    return str(resolved)


def _select_uninstall_python(data_dir: Path) -> str | None:
    """Select an external Python executable outside data_dir/.venv, or None."""
    venv_dir = (data_dir / ".venv").resolve(strict=False)

    candidates: list[str | Path | None] = [
        getattr(sys, "_base_executable", None),
        Path(sys.base_prefix) / ("python.exe" if sys.platform == "win32" else "bin/python3"),
        shutil.which("python3"),
        shutil.which("python"),
    ]
    for candidate in candidates:
        valid = _is_valid_external_python(candidate, venv_dir)
        if valid is not None:
            return valid
    return None


def _detect_platform_info() -> dict[str, Any]:
    if sys.platform == "win32":
        return {"os_name": "windows", "uninstall_via_os": True}
    if sys.platform == "darwin":
        return {"os_name": "macos", "uninstall_via_os": False}
    return {"os_name": "linux", "uninstall_via_os": False}


def _open_windows_apps_settings() -> bool:
    startfile = getattr(os, "startfile", None)
    if startfile is not None:
        try:
            startfile("ms-settings:appsfeatures")
            return True
        except OSError:
            pass
    try:
        subprocess.Popen(
            ["control", "appwiz.cpl"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except OSError:
        return False


def _detect_app_path_for_uninstall() -> str | None:
    """Detect the Alchemix.app bundle (macOS) or .AppImage path (Linux) if running packaged."""
    if sys.platform == "darwin":
        roots = (
            Path(sys.executable).resolve(strict=False),
            _resolve_repo_root().resolve(strict=False),
        )
        for root in roots:
            for candidate in (root, *root.parents):
                lower = candidate.name.lower()
                if lower.endswith(".app") and lower.startswith("alchemix") and candidate.is_dir():
                    return str(candidate)
        return None
    if sys.platform != "win32":
        appimage = os.environ.get("APPIMAGE", "").strip()
        if appimage:
            path = Path(appimage)
            lower = path.name.lower()
            if (
                lower.endswith(".appimage")
                and "alchemix" in lower
                and path.is_file()
                and not path.is_symlink()
            ):
                return str(path)
    return None


def _open_folder_in_os(path: Path) -> None:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        startfile = getattr(os, "startfile", None)
        if startfile is not None:
            startfile(str(target))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def build_system_router(state: AppState) -> APIRouter:
    """Create the /api/v1/system APIRouter."""
    router = APIRouter(prefix="/api/v1/system", tags=["system"])

    @router.get("/hardware")
    async def get_hardware() -> dict[str, Any]:
        profile = state.get_hardware_profile()
        base_dict = dict(profile.to_dict())
        detected_backend = base_dict.get("recommended_backend")
        eff = resolve_effective_backend(
            state.config_manager.load().active_backend,
            detected_backend=detected_backend,
        )
        allowed_modes, mode_restrictions = compute_effective_mode_policy(
            base_dict,
            eff.backend,
        )
        base_dict["detected_backend"] = detected_backend
        base_dict["recommended_backend"] = eff.backend
        base_dict["effective_backend"] = eff.backend
        base_dict["configured_backend"] = eff.configured_backend
        base_dict["backend_source"] = eff.source
        base_dict["backend_override"] = eff.is_override
        base_dict["allowed_modes"] = allowed_modes
        base_dict["mode_restrictions"] = mode_restrictions
        if base_dict.get("recommended_mode") not in allowed_modes and allowed_modes:
            base_dict["recommended_mode"] = allowed_modes[-1]
        return base_dict

    @router.get("/platform")
    async def get_platform() -> dict[str, Any]:
        return _detect_platform_info()

    @router.post("/open-apps-settings")
    async def open_apps_settings() -> dict[str, Any]:
        if sys.platform != "win32":
            return {"ok": False, "supported": False, "reason": "unsupported_os"}
        ok = await asyncio.to_thread(_open_windows_apps_settings)
        return {"ok": ok, "supported": True}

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
        if "enable_diagnostic_logs" in changes and state.diagnostic_logger is not None:
            header = None
            if updated.enable_diagnostic_logs:
                hw_profile = None
                detected_backend: str | None = None
                try:
                    hw_profile = state.get_hardware_profile()
                    detected_backend = hw_profile.to_dict().get("recommended_backend")
                except Exception:
                    hw_profile = None
                eff = resolve_effective_backend(
                    updated.active_backend,
                    detected_backend=detected_backend,
                )
                header = build_session_header(
                    active_backend=eff.backend,
                    active_mode=updated.active_mode,
                    installed_modes=list(updated.installed_modes),
                    hardware_profile=hw_profile,
                    configured_backend=eff.configured_backend,
                    backend_source=eff.source,
                    backend_override=eff.is_override,
                )
            state.diagnostic_logger.configure(
                updated.enable_diagnostic_logs,
                session_header=header,
            )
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

    @router.post("/logs/open-folder")
    async def open_logs_folder() -> dict[str, Any]:
        logger = state.diagnostic_logger
        logs_dir = logger.logs_dir if logger is not None else get_data_dir() / "logs"
        try:
            _open_folder_in_os(logs_dir)
            return {"ok": True, "path": str(logs_dir)}
        except Exception:
            return {"ok": False, "path": str(logs_dir)}

    @router.post("/logs/client-error")
    async def log_client_error(body: ClientErrorLogRequest) -> dict[str, bool]:
        if state.diagnostic_logger is not None:
            state.diagnostic_logger.log_client_error(
                body.message,
                source=body.source,
                stack=body.stack,
            )
        return {"ok": True}

    @router.get("/window/state")
    async def get_window_state() -> dict[str, bool]:
        if state.window is None:
            return {"is_maximized": False, "native_drag": bool(state.use_native_drag)}
        native_maximized = (
            await asyncio.to_thread(is_native_window_maximized, state.window)
            if state.use_native_drag
            else False
        )
        effective_maximized = bool(state.is_maximized or native_maximized)
        if native_maximized and not state.is_maximized:
            state.is_maximized = True
        return {
            "is_maximized": effective_maximized,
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
                native_maximized = await asyncio.to_thread(is_native_window_maximized, window)
                effective_maximized = bool(state.is_maximized or native_maximized)
                if effective_maximized:
                    if native_maximized:
                        await asyncio.to_thread(reset_native_window_state_normal, window)
                    ok = await asyncio.to_thread(
                        apply_restored_bounds,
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
                bounds = await asyncio.to_thread(apply_maximized_bounds, window)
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
            with contextlib.suppress(Exception):
                window.destroy()

        timer = threading.Timer(0.05, _destroy)
        timer.daemon = True
        timer.start()
        return {"ok": True}

    @router.post("/uninstall")
    async def uninstall_app() -> dict[str, Any]:
        if sys.platform == "win32":
            return {"ok": False, "supported": False, "reason": "managed_by_os"}

        window = state.window
        if window is None:
            return {"ok": False, "supported": False, "reason": "headless"}

        repo_root = _resolve_repo_root()
        if _is_dev_checkout(repo_root):
            return {"ok": False, "supported": False, "reason": "dev_checkout"}

        script_src = repo_root / "scripts" / "uninstall.py"
        if not script_src.is_file():
            return {"ok": False, "supported": False, "reason": "missing_script"}

        data_dir = get_data_dir()
        config_dir = state.config_manager.config_path.parent
        python_exe = _select_uninstall_python(data_dir)
        if python_exe is None:
            return {"ok": False, "supported": False, "reason": "no_external_python"}

        output_dir: str | None = None
        try:
            cfg = state.config_manager.load()
            if cfg.output_dir:
                output_dir = str(cfg.output_dir)
        except Exception:
            output_dir = None

        fd, temp_path_str = tempfile.mkstemp(prefix="alchemix_uninstall_", suffix=".py")
        os.close(fd)
        temp_script = Path(temp_path_str)
        try:
            shutil.copy2(script_src, temp_script)
        except OSError:
            temp_script.unlink(missing_ok=True)
            return {"ok": False, "supported": False, "reason": "copy_failed"}

        cmd = [
            python_exe,
            str(temp_script),
            "--wait-pid",
            str(os.getpid()),
            "--yes",
            "--remove-self",
            "--include-os-traces",
            "--data-dir",
            str(data_dir),
            "--config-dir",
            str(config_dir),
        ]
        if output_dir is not None:
            cmd.extend(["--output-dir", output_dir])
        app_path = _detect_app_path_for_uninstall()
        if app_path is not None:
            cmd.extend(["--app-path", app_path])

        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if sys.platform == "win32":
            detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            popen_kwargs["creationflags"] = detached | new_group
        else:
            popen_kwargs["start_new_session"] = True

        try:
            subprocess.Popen(cmd, **popen_kwargs)
        except OSError:
            temp_script.unlink(missing_ok=True)
            return {"ok": False, "supported": False, "reason": "spawn_failed"}

        state.cancel_all_operations()

        def _destroy() -> None:
            with contextlib.suppress(Exception):
                window.destroy()

        timer = threading.Timer(0.08, _destroy)
        timer.daemon = True
        timer.start()
        return {"ok": True, "supported": True}

    return router


__all__ = ["build_system_router"]
