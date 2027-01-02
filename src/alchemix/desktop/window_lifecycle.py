"""Window lifecycle event coordination and debounced bounds reconciliation."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from alchemix.desktop.app_icon import apply_windows_window_icon
from alchemix.desktop.window_bounds import (
    WindowSystemEventsWatcher,
    apply_maximized_bounds,
    attach_windows_display_listeners,
    compute_default_restored_bounds,
    get_monitor_work_area,
    get_window_dpi_scale,
    get_window_hwnd,
    reconcile_window_bounds,
)

logger = logging.getLogger(__name__)

BOUNDS_RECONCILE_DEBOUNCE_SEC = 0.30
BOUNDS_RECONCILE_SETTLE_SEC = 1.20


class WindowLifecycleController:
    """Coordinates native pywebview events, bounds reconciliation timers, and teardown."""

    def __init__(
        self,
        window: Any,
        state: Any,
        diagnostic_logger: Any,
        native_drag: bool,
        *,
        icon_path: Path | None = None,
        on_close: Callable[[], None] | None = None,
        timer_factory: Callable[[float, Callable[[], None]], Any] = threading.Timer,
        debounce_sec: float = BOUNDS_RECONCILE_DEBOUNCE_SEC,
        settle_sec: float = BOUNDS_RECONCILE_SETTLE_SEC,
    ) -> None:
        self._window = window
        self._state = state
        self._diagnostic_logger = diagnostic_logger
        self._native_drag = bool(native_drag)
        self._icon_path = icon_path
        self._on_close = on_close
        self._timer_factory = timer_factory
        self._debounce_sec = debounce_sec
        self._settle_sec = settle_sec

        self._bounds_lock = threading.Lock()
        self._pending_bounds_timers: list[Any] = []
        self._window_closed = threading.Event()
        self._suppress_native_state_events = 0
        self._was_minimized = False
        self._display_watcher: WindowSystemEventsWatcher | None = None

    def _cancel_pending_timers(self) -> None:
        with self._bounds_lock:
            timers = list(self._pending_bounds_timers)
            self._pending_bounds_timers.clear()
        for timer in timers:
            timer.cancel()

    def attach(self) -> None:
        """Subscribe window lifecycle handlers to the configured pywebview window."""
        if self._window is None:
            return
        events = self._window.events
        shown_event = getattr(events, "shown", None)
        if shown_event is not None:
            shown_event += self.on_shown
        activated_event = getattr(events, "activated", None)
        if activated_event is not None and self._native_drag:
            activated_event += self.on_activated
        minimized_event = getattr(events, "minimized", None)
        if minimized_event is not None and self._native_drag:
            minimized_event += self.on_minimized
        maximized_event = getattr(events, "maximized", None)
        if maximized_event is not None:
            maximized_event += self.on_maximized
        restored_event = getattr(events, "restored", None)
        if restored_event is not None:
            restored_event += self.on_restored
        events.closed += self.on_closed

    def cleanup(self) -> None:
        """Cancel pending timers and detach display watchers idempotently."""
        self._window_closed.set()
        self._cancel_pending_timers()
        watcher = self._display_watcher
        self._display_watcher = None
        if watcher is not None:
            watcher.detach()

    def reconcile_bounds(self, trigger: str) -> None:
        """Run a single bounds reconciliation pass while suppressing reentrant state events."""
        if not self._native_drag or self._window_closed.is_set():
            return
        with self._bounds_lock:
            self._suppress_native_state_events += 1
        try:
            result = reconcile_window_bounds(
                self._window,
                is_maximized=bool(self._state.is_maximized),
                restore_bounds=self._state.restore_bounds,
                default_width_logical=self._state.restore_width,
                default_height_logical=self._state.restore_height,
            )
            action = result.get("action")
            native_maximized = bool(result.get("native_maximized"))
            if action == "maximized":
                self._state.is_maximized = True
            if action in ("maximized", "clamped") or native_maximized:
                self._diagnostic_logger.log_event(
                    "window",
                    "Reconciled window bounds",
                    trigger=trigger,
                    action=action,
                    hwnd=result.get("hwnd"),
                    before_rect=result.get("before_rect"),
                    after_rect=result.get("after_rect"),
                    work_area=result.get("work_area"),
                    dpi_scale=result.get("dpi_scale"),
                    native_maximized=native_maximized,
                    native_reset=bool(result.get("native_reset")),
                )
        except Exception:
            logger.debug(
                "Window bounds reconciliation failed for trigger=%s",
                trigger,
                exc_info=True,
            )
        finally:
            with self._bounds_lock:
                self._suppress_native_state_events = max(0, self._suppress_native_state_events - 1)

    def schedule_reconcile(self, trigger: str, *, include_settle: bool = False) -> None:
        """Debounce bounds reconciliation, optionally scheduling a follow-up settle pass."""
        if not self._native_drag or self._window_closed.is_set():
            return
        delays = (self._debounce_sec, self._settle_sec) if include_settle else (self._debounce_sec,)
        with self._bounds_lock:
            if self._window_closed.is_set():
                return
            old_timers = list(self._pending_bounds_timers)
            self._pending_bounds_timers.clear()
            new_timers: list[Any] = []
            for delay in delays:
                timer_ref: list[Any] = []

                def _fire(
                    _trigger: str = trigger,
                    _ref: list[Any] = timer_ref,
                ) -> None:
                    with self._bounds_lock:
                        if _ref and _ref[0] in self._pending_bounds_timers:
                            self._pending_bounds_timers.remove(_ref[0])
                    self.reconcile_bounds(_trigger)

                timer = self._timer_factory(delay, _fire)
                if hasattr(timer, "daemon"):
                    timer.daemon = True
                timer_ref.append(timer)
                self._pending_bounds_timers.append(timer)
                new_timers.append(timer)
        for old_timer in old_timers:
            old_timer.cancel()
        for timer in new_timers:
            timer.start()

    def on_shown(self) -> None:
        """Apply native icon, initialize restored bounds, maximize, and attach display watcher."""
        if not self._native_drag:
            return
        hwnd = get_window_hwnd(self._window)
        if hwnd is not None:
            if self._icon_path is not None:
                apply_windows_window_icon(hwnd, self._icon_path)
            work_area = get_monitor_work_area(hwnd)
            if work_area is not None:
                scale = get_window_dpi_scale(hwnd)
                target_w = max(1, round(self._state.restore_width * scale))
                target_h = max(1, round(self._state.restore_height * scale))
                self._state.restore_bounds = compute_default_restored_bounds(
                    *work_area, target_w, target_h
                )
        self._state.is_maximized = apply_maximized_bounds(self._window) is not None
        if self._display_watcher is None and not self._window_closed.is_set():
            self._display_watcher = attach_windows_display_listeners(
                self._window,
                lambda reason: self.schedule_reconcile(reason, include_settle=True),
            )

    def on_activated(self) -> None:
        """Reconcile window bounds when the native window regains focus."""
        if not self._native_drag:
            return
        self.reconcile_bounds("activated")

    def on_minimized(self) -> None:
        """Track minimized transitions so unminimize triggers bounds reconciliation."""
        if not self._native_drag:
            return
        with self._bounds_lock:
            self._was_minimized = True

    def on_maximized(self) -> None:
        """Update maximize state and schedule reconciliation on unsuppressed native maximize."""
        if self._native_drag:
            with self._bounds_lock:
                self._was_minimized = False
                suppressed = self._suppress_native_state_events > 0
            if suppressed:
                return
            self._state.is_maximized = True
            self.schedule_reconcile("native_maximized")
            return
        self._state.is_maximized = True

    def on_restored(self) -> None:
        """Handle restore and unminimize transitions without clobbering maximized state."""
        if self._native_drag:
            with self._bounds_lock:
                suppressed = self._suppress_native_state_events > 0
                coming_from_minimized = self._was_minimized
                self._was_minimized = False
            if suppressed:
                return
            if coming_from_minimized:
                self.schedule_reconcile("unminimized")
                return
            if self._state.is_maximized:
                self._state.is_maximized = False
            self.schedule_reconcile("native_restored")
            return
        self._state.is_maximized = False

    def on_closed(self) -> None:
        """Clean up listeners/timers and notify the configured close callback."""
        self.cleanup()
        if self._on_close is not None:
            self._on_close()


__all__ = [
    "BOUNDS_RECONCILE_DEBOUNCE_SEC",
    "BOUNDS_RECONCILE_SETTLE_SEC",
    "WindowLifecycleController",
]
