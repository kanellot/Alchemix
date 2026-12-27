"""Unit and contract tests for Epic E07: frameless window controls and global scrollbar."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.api.server import AppState, create_app  # noqa: E402
from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.installer.manifest import load_manifest  # noqa: E402

HAS_TESTCLIENT = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
)


class _DummyTimer:
    """Deterministic replacement for threading.Timer in unit tests."""

    created: ClassVar[list[_DummyTimer]] = []

    def __init__(
        self, interval: float, function: Any, args: Any = None, kwargs: Any = None
    ) -> None:
        self.interval = interval
        self.function = function
        self.args = args or ()
        self.kwargs = kwargs or {}
        self.daemon = False
        self.started = False
        self.created.append(self)

    def start(self) -> None:
        self.started = True

    def fire(self) -> None:
        self.function(*self.args, **self.kwargs)


@unittest.skipUnless(HAS_TESTCLIENT, "fastapi and httpx required for TestClient tests")
class TestWindowControlsApi(unittest.TestCase):
    """Verify /api/v1/system/window/* endpoints, auth, graceful degradation, and actions."""

    def _make_state_and_client(
        self, tmp_path: Path, window: Any = None, is_maximized: bool = False
    ):
        from fastapi.testclient import TestClient

        state = AppState(
            config_manager=ConfigManager(config_path=tmp_path / "config.json"),
            manifest=load_manifest(),
            models_dir=tmp_path / "models",
            window=window,
            is_maximized=is_maximized,
        )
        client = TestClient(create_app(state))
        headers = {"X-Session-Token": state.session_token}
        return state, client, headers

    def test_unauthorized_requests_return_401(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, client, _ = self._make_state_and_client(Path(tmp))
            endpoints = (
                ("GET", "/api/v1/system/window/state"),
                ("POST", "/api/v1/system/window/minimize"),
                ("POST", "/api/v1/system/window/toggle-maximize"),
                ("POST", "/api/v1/system/window/start-drag"),
                ("POST", "/api/v1/system/window/close"),
            )
            for method, path in endpoints:
                resp_missing = client.request(method, path)
                self.assertEqual(resp_missing.status_code, 401, f"missing token {method} {path}")
                self.assertEqual(resp_missing.json()["error_code"], "ERR_UNAUTHORIZED")

                resp_bad = client.request(method, path, headers={"X-Session-Token": "wrong-token"})
                self.assertEqual(resp_bad.status_code, 401, f"bad token {method} {path}")
                self.assertEqual(resp_bad.json()["error_code"], "ERR_UNAUTHORIZED")

    def test_graceful_degradation_when_window_is_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=None, is_maximized=True
            )

            self.assertEqual(
                client.get("/api/v1/system/window/state", headers=headers).json(),
                {"is_maximized": False, "native_drag": False},
            )
            self.assertEqual(
                client.post("/api/v1/system/window/minimize", headers=headers).json(),
                {"ok": False, "is_maximized": False},
            )
            self.assertEqual(
                client.post("/api/v1/system/window/toggle-maximize", headers=headers).json(),
                {"ok": False, "is_maximized": False},
            )
            self.assertEqual(
                client.post("/api/v1/system/window/close", headers=headers).json(),
                {"ok": False},
            )

    def test_state_minimize_and_toggle_maximize_with_mock_window(self) -> None:
        window = mock.MagicMock()
        with tempfile.TemporaryDirectory() as tmp:
            state, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=True
            )

            # GET /state reflects True
            resp = client.get("/api/v1/system/window/state", headers=headers)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"is_maximized": True, "native_drag": False})

            # POST /minimize calls window.minimize() and leaves is_maximized unchanged
            resp = client.post("/api/v1/system/window/minimize", headers=headers)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"ok": True, "is_maximized": True})
            window.minimize.assert_called_once()
            self.assertTrue(state.is_maximized)

            # POST /toggle-maximize: True -> False calls restore()
            resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"ok": True, "is_maximized": False})
            window.restore.assert_called_once()
            window.maximize.assert_not_called()
            self.assertFalse(state.is_maximized)

            # GET /state reflects False
            resp = client.get("/api/v1/system/window/state", headers=headers)
            self.assertEqual(resp.json(), {"is_maximized": False, "native_drag": False})

            # POST /minimize while restored leaves is_maximized False
            resp = client.post("/api/v1/system/window/minimize", headers=headers)
            self.assertEqual(resp.json(), {"ok": True, "is_maximized": False})
            self.assertEqual(window.minimize.call_count, 2)

            # POST /toggle-maximize: False -> True calls maximize()
            resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.json(), {"ok": True, "is_maximized": True})
            window.maximize.assert_called_once()
            self.assertTrue(state.is_maximized)

    def test_window_action_exceptions_return_ok_false(self) -> None:
        window = mock.MagicMock()
        window.minimize.side_effect = RuntimeError("minimize failed")
        window.restore.side_effect = RuntimeError("restore failed")

        with tempfile.TemporaryDirectory() as tmp:
            state, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=True
            )

            resp_min = client.post("/api/v1/system/window/minimize", headers=headers)
            self.assertEqual(resp_min.status_code, 200)
            self.assertEqual(resp_min.json(), {"ok": False, "is_maximized": True})

            resp_tog = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
            self.assertEqual(resp_tog.status_code, 200)
            self.assertEqual(resp_tog.json(), {"ok": False, "is_maximized": True})
            self.assertTrue(state.is_maximized)

    def test_close_cancels_operations_and_schedules_async_destroy(self) -> None:
        window = mock.MagicMock()
        _DummyTimer.created.clear()

        with tempfile.TemporaryDirectory() as tmp:
            state, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=True
            )
            with (
                mock.patch.object(state, "cancel_all_operations") as mock_cancel,
                mock.patch("alchemix.api.routes_system.threading.Timer", _DummyTimer),
            ):
                resp = client.post("/api/v1/system/window/close", headers=headers)

                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": True})
                mock_cancel.assert_called_once()
                window.destroy.assert_not_called()

                self.assertEqual(len(_DummyTimer.created), 1)
                timer = _DummyTimer.created[0]
                self.assertTrue(timer.daemon)
                self.assertTrue(timer.started)

                timer.fire()
                window.destroy.assert_called_once()

    def test_close_destroy_exception_is_swallowed(self) -> None:
        window = mock.MagicMock()
        window.destroy.side_effect = RuntimeError("already destroyed")
        _DummyTimer.created.clear()

        with tempfile.TemporaryDirectory() as tmp:
            _, client, headers = self._make_state_and_client(Path(tmp), window=window)
            with mock.patch("alchemix.api.routes_system.threading.Timer", _DummyTimer):
                resp = client.post("/api/v1/system/window/close", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": True})
                self.assertEqual(len(_DummyTimer.created), 1)
                _DummyTimer.created[0].fire()
                window.destroy.assert_called_once()


class TestWindowControlsAndScrollbarContracts(unittest.TestCase):
    """Contract tests for app.py, TopBar.ts, icons.ts, client.ts, i18n JSONs, and theme-bg2.css."""

    def test_app_py_frameless_maximized_and_event_hooks(self) -> None:
        app_py = (ROOT / "src" / "alchemix" / "app.py").read_text(encoding="utf-8")
        self.assertIn("frameless=True", app_py)
        self.assertIn("easy_drag=False", app_py)
        self.assertIn("maximized=not native_drag", app_py)
        self.assertIn("state.is_maximized = True", app_py)
        self.assertIn('getattr(window.events, "shown", None)', app_py)
        self.assertIn('getattr(window.events, "maximized", None)', app_py)
        self.assertIn('getattr(window.events, "restored", None)', app_py)
        self.assertIn("shown_event += _on_shown", app_py)
        self.assertIn("maximized_event += _on_maximized", app_py)
        self.assertIn("restored_event += _on_restored", app_py)

    def test_topbar_drag_region_controls_dblclick_and_export(self) -> None:
        topbar_ts = (ROOT / "frontend" / "src" / "ui" / "TopBar.ts").read_text(encoding="utf-8")

        # Exports updateTopBarMaximizeButton
        self.assertIn("export function updateTopBarMaximizeButton(", topbar_ts)

        # Drag region is a separate element from interactive controls and omits
        # pywebview-drag-region when nativeDrag is enabled.
        self.assertIn(
            'class="bg2-topbar-drag${props.nativeDrag ? "" : " pywebview-drag-region"}"',
            topbar_ts,
        )

        # Window controls are rendered outside navHtml (visible on all routes)
        nav_match = re.search(
            r"const navHtml\s*=\s*props\.showNavButtons\s*\?.*?:\s*\"\";", topbar_ts, re.S
        )
        self.assertIsNotNone(nav_match)
        self.assertNotIn("bg2-window-controls", nav_match.group(0))
        self.assertIn("bg2-window-controls", topbar_ts)
        self.assertIn('data-window-action="minimize"', topbar_ts)
        self.assertIn('data-window-action="toggle-maximize"', topbar_ts)
        self.assertIn('data-window-action="close"', topbar_ts)
        self.assertEqual(
            topbar_ts.count('class="bg2-btn bg2-btn-mini bg2-gold-btn bg2-win-btn'),
            3,
        )

        # Double-click handler guards interactive elements
        dblclick_match = re.search(r'header\.addEventListener\("dblclick".*?\}\);', topbar_ts, re.S)
        self.assertIsNotNone(dblclick_match)
        dblclick_body = dblclick_match.group(0)
        for selector in (
            "button",
            "[data-nav]",
            "[data-lang]",
            "[data-window-action]",
            ".bg2-segmented",
            ".bg2-window-controls",
        ):
            self.assertIn(selector, dblclick_body)

    def test_icons_and_client_window_control_contracts(self) -> None:
        icons_ts = (ROOT / "frontend" / "src" / "ui" / "icons.ts").read_text(encoding="utf-8")
        for key in ("winMinimize", "winMaximize", "winRestore", "winClose"):
            self.assertIn(f"{key}:", icons_ts)

        client_ts = (ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
        for fn, path in (
            ("getWindowState", "/api/v1/system/window/state"),
            ("startWindowDrag", "/api/v1/system/window/start-drag"),
            ("minimizeWindow", "/api/v1/system/window/minimize"),
            ("toggleMaximizeWindow", "/api/v1/system/window/toggle-maximize"),
            ("closeWindow", "/api/v1/system/window/close"),
        ):
            self.assertIn(fn, client_ts)
            self.assertIn(path, client_ts)

    def test_i18n_window_controls_keys_present_and_non_empty(self) -> None:
        i18n_dir = ROOT / "frontend" / "src" / "i18n"
        required_keys = ("label", "minimize", "maximize", "restore", "close")
        for lang in ("cat", "es", "en"):
            data = json.loads((i18n_dir / f"{lang}.json").read_text(encoding="utf-8"))
            controls = data.get("common", {}).get("windowControls")
            self.assertIsInstance(controls, dict, f"Missing common.windowControls in {lang}.json")
            for key in required_keys:
                val = controls.get(key)
                self.assertIsInstance(
                    val, str, f"Missing common.windowControls.{key} in {lang}.json"
                )
                self.assertTrue(val.strip(), f"Empty common.windowControls.{key} in {lang}.json")

    def test_theme_css_global_scrollbar_and_win_btn_active_padding(self) -> None:
        css = (ROOT / "frontend" / "src" / "styles" / "theme-bg2.css").read_text(encoding="utf-8")

        # Global scrollbar definitions
        for token in (
            "scrollbar-width",
            "::-webkit-scrollbar",
            "::-webkit-scrollbar-button",
            "::-webkit-scrollbar-corner",
            "html.bg2-webgl-fallback",
        ):
            self.assertIn(token, css)

        # Duplicate scrollbar rules removed from .bg2-stem-list.is-scrollable
        stem_scroll_matches = re.findall(
            r"\.bg2-stem-list\.is-scrollable[^{]*\{[^}]*\}",
            css,
        )
        self.assertTrue(stem_scroll_matches, "Expected .bg2-stem-list.is-scrollable rule")
        for block in stem_scroll_matches:
            self.assertNotIn("scrollbar-width", block)
            self.assertNotIn("scrollbar-color", block)
        self.assertNotIn(".bg2-stem-list.is-scrollable::-webkit-scrollbar", css)

        # .bg2-win-btn does not mutate padding on :active (inherits WebGL stone button behavior)
        win_active_matches = re.findall(r"\.bg2-win-btn[^{]*:active[^{]*\{[^}]*\}", css)
        for block in win_active_matches:
            self.assertNotIn("padding", block)
        btn_active_matches = re.findall(r"\.bg2-btn(?:\.is-pressing|:active)[^{]*\{[^}]*\}", css)
        self.assertTrue(btn_active_matches, "Expected .bg2-btn:active / .is-pressing rule")
        for block in btn_active_matches:
            self.assertNotIn("padding", block)


if __name__ == "__main__":
    unittest.main()
