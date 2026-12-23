"""Local FastAPI application factory, session token auth, and static serving."""

from __future__ import annotations

import hmac
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from alchemix.api.ws import EventHub, register_ws_routes
from alchemix.audio_io.audio import AudioService
from alchemix.core.config import ConfigManager, get_models_dir
from alchemix.core.errors import AlchemixError
from alchemix.core.jobs import JobManager
from alchemix.installer.manager import ModeManager
from alchemix.installer.manifest import ModelsManifest, load_manifest

DEFAULT_FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
DEV_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
)
SESSION_TOKEN_HEADER = "X-Session-Token"


def generate_session_token() -> str:
    """Generate a cryptographically strong per-launch session token."""
    return secrets.token_urlsafe(32)


def verify_session_token(provided_token: str | None, expected_token: str) -> bool:
    """Compare session tokens using constant-time hmac.compare_digest."""
    if not provided_token or not expected_token:
        return False
    return hmac.compare_digest(provided_token, expected_token)


@dataclass
class AppState:
    """Shared runtime state injected into FastAPI route handlers."""

    session_token: str = field(default_factory=generate_session_token)
    config_manager: ConfigManager = field(default_factory=ConfigManager)
    manifest: ModelsManifest = field(default_factory=load_manifest)
    models_dir: Path = field(default_factory=get_models_dir)
    audio_service: AudioService = field(default_factory=AudioService)
    event_hub: EventHub = field(default_factory=EventHub)
    frontend_dist: Path = field(default_factory=lambda: DEFAULT_FRONTEND_DIST)
    window: Any = None
    is_maximized: bool = False
    restore_bounds: tuple[int, int, int, int] | None = None
    restore_width: int = 1280
    restore_height: int = 820
    use_native_drag: bool = False
    _mode_manager: ModeManager | None = field(default=None, init=False, repr=False)
    _job_manager: JobManager | None = field(default=None, init=False, repr=False)
    _downloads_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)
    active_downloads: dict[str, threading.Event] = field(default_factory=dict, init=False)

    @property
    def mode_manager(self) -> ModeManager:
        if self._mode_manager is None:
            self._mode_manager = ModeManager(
                config_manager=self.config_manager,
                manifest=self.manifest,
                models_dir=self.models_dir,
            )
        return self._mode_manager

    @property
    def job_manager(self) -> JobManager:
        if self._job_manager is None:
            self._job_manager = JobManager(
                config_manager=self.config_manager,
                mode_manager=self.mode_manager,
                models_dir=self.models_dir,
                event_callback=self.event_hub.publish,
            )
        return self._job_manager

    def cancel_all_operations(self) -> None:
        """Cancel any active downloads and inference jobs on shutdown."""
        with self._downloads_lock:
            for event in self.active_downloads.values():
                event.set()
            self.active_downloads.clear()
        if self._job_manager is not None:
            active_id = self._job_manager.active_job_id()
            if active_id is not None:
                try:
                    self._job_manager.cancel(active_id)
                except Exception:
                    pass


def create_app(state: AppState | None = None) -> Any:
    """Build and configure the local FastAPI application."""
    from fastapi import FastAPI, Request
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse
    from fastapi.staticfiles import StaticFiles

    from alchemix.api.routes_audio import build_audio_router
    from alchemix.api.routes_jobs import build_jobs_router
    from alchemix.api.routes_models import build_models_router
    from alchemix.api.routes_system import build_system_router

    app_state = state if state is not None else AppState()
    app = FastAPI(title="Alchemix Local API", version="0.1.0")
    app.state.alchemix = app_state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(DEV_ORIGINS),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AlchemixError)
    async def _handle_alchemix_error(_request: Request, exc: AlchemixError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content=exc.to_dict())

    @app.middleware("http")
    async def _require_session_token(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if path.startswith("/api/v1/") and request.method != "OPTIONS":
            provided = request.headers.get(SESSION_TOKEN_HEADER)
            if not verify_session_token(provided, app_state.session_token):
                return JSONResponse(
                    status_code=401,
                    content={
                        "error_code": "ERR_UNAUTHORIZED",
                        "i18n_key": "errors.unauthorized",
                        "details": {},
                    },
                )
        return await call_next(request)

    app.include_router(build_system_router(app_state))
    app.include_router(build_models_router(app_state))
    app.include_router(build_audio_router(app_state))
    app.include_router(build_jobs_router(app_state))
    register_ws_routes(app, app_state)

    if app_state.frontend_dist.is_dir():
        app.mount(
            "/",
            StaticFiles(directory=str(app_state.frontend_dist), html=True),
            name="frontend",
        )

    return app


__all__ = [
    "DEFAULT_FRONTEND_DIST",
    "DEV_ORIGINS",
    "SESSION_TOKEN_HEADER",
    "AppState",
    "create_app",
    "generate_session_token",
    "verify_session_token",
]
