"""WebSocket event hub and token verification for real-time updates (SPEC-TECH §2.3)."""

from __future__ import annotations

import asyncio
import hmac
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import FastAPI

try:
    from fastapi import WebSocket, WebSocketDisconnect
except ImportError:  # pragma: no cover - optional for bare-stdlib unit tests
    WebSocket = Any  # type: ignore[assignment,misc]
    WebSocketDisconnect = Exception  # type: ignore[assignment,misc]

WS_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "download.progress",
        "download.completed",
        "download.cancelled",
        "download.error",
        "job.progress",
        "job.completed",
        "job.cancelled",
        "job.error",
    }
)

SyncSubscriber = Callable[[dict[str, Any]], None]


def verify_ws_token(provided_token: str | None, expected_token: str) -> bool:
    """Validate a WebSocket ?token=... query parameter in constant time."""
    if not provided_token or not expected_token:
        return False
    return hmac.compare_digest(provided_token, expected_token)


class EventHub:
    """Thread-safe pub/sub hub fanning events out to sync and async WS subscribers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sync_subscribers: list[SyncSubscriber] = []
        self._async_queues: list[
            tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]
        ] = []

    def subscribe_sync(self, callback: SyncSubscriber) -> None:
        """Register a synchronous subscriber callback (useful for tests/logging)."""
        with self._lock:
            self._sync_subscribers.append(callback)

    def unsubscribe_sync(self, callback: SyncSubscriber) -> None:
        """Remove a previously registered synchronous subscriber."""
        with self._lock:
            self._sync_subscribers = [cb for cb in self._sync_subscribers if cb != callback]

    def subscribe_async(
        self,
        loop: asyncio.AbstractEventLoop,
    ) -> asyncio.Queue[dict[str, Any]]:
        """Register an asyncio Queue bound to loop for WebSocket delivery."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._async_queues.append((loop, queue))
        return queue

    def unsubscribe_async(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        """Remove a previously registered asyncio Queue."""
        with self._lock:
            self._async_queues = [(lp, q) for lp, q in self._async_queues if q is not queue]

    def publish(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Publish an event envelope to all subscribers."""
        message: dict[str, Any] = {
            "type": event_type,
            "data": dict(payload),
        }
        with self._lock:
            sync_subs = list(self._sync_subscribers)
            async_subs = list(self._async_queues)

        for callback in sync_subs:
            try:
                callback(message)
            except Exception:
                continue

        for loop, queue in async_subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, message)
            except RuntimeError:
                continue

        return message


def register_ws_routes(app: FastAPI, state: Any) -> None:
    """Attach the /ws/events WebSocket endpoint onto a FastAPI app."""

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        token = websocket.query_params.get("token")
        if not verify_ws_token(token, state.session_token):
            await websocket.close(code=1008)
            return

        await websocket.accept()
        loop = asyncio.get_running_loop()
        queue = state.event_hub.subscribe_async(loop)
        try:
            while True:
                event = await queue.get()
                await websocket.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            state.event_hub.unsubscribe_async(queue)


__all__ = [
    "WS_EVENT_TYPES",
    "EventHub",
    "SyncSubscriber",
    "register_ws_routes",
    "verify_ws_token",
]
