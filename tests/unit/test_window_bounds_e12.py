"""Unit/contract tests for E12: frameless maximize bounds, native drag, WebGL stone buttons."""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.api.server import AppState, create_app  # noqa: E402
from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.installer.manifest import load_manifest  # noqa: E402
from alchemix.window_bounds import (  # noqa: E402
    apply_restored_bounds,
    compute_centered_bounds,
    compute_default_restored_bounds,
    get_window_hwnd,
    start_native_drag,
)

HAS_TESTCLIENT = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
)


def _make_fake_window(hwnd: int = 12345, invoke_required: bool = False, invoke: Any = None) -> Any:
    handle = types.SimpleNamespace(ToInt64=lambda: hwnd)
    native = types.SimpleNamespace(Handle=handle, InvokeRequired=invoke_required, Invoke=invoke)
    return types.SimpleNamespace(native=native)


class TestWindowBoundsHelpers(unittest.TestCase):
    """Unit tests for src/alchemix/window_bounds.py pure and guarded Win32 helpers."""

    def test_compute_centered_bounds_normal(self) -> None:
        self.assertEqual(
            compute_centered_bounds(0, 0, 1920, 1040, 1280, 820),
            (320, 110, 1280, 820),
        )

    def test_compute_centered_bounds_nonzero_and_negative_monitor_origin(self) -> None:
        # Secondary monitor placed to the right
        self.assertEqual(
            compute_centered_bounds(1920, 40, 3840, 1080, 1280, 820),
            (2240, 150, 1280, 820),
        )
        # Secondary monitor placed to the left / above primary (negative origin)
        self.assertEqual(
            compute_centered_bounds(-1920, -1080, 0, 0, 1280, 820),
            (-1600, -950, 1280, 820),
        )

    def test_compute_centered_bounds_clamps_when_larger_than_work_area(self) -> None:
        self.assertEqual(
            compute_centered_bounds(100, 50, 1100, 650, 1280, 820),
            (100, 50, 1000, 600),
        )

    def test_compute_default_restored_bounds_4k_300dpi_caps_to_80pct_centered(self) -> None:
        # 4K 3840x2160 @ 300% DPI (rcWork=(0, 0, 3840, 2000), 1280*3=3840, 820*3=2460)
        self.assertEqual(
            compute_default_restored_bounds(0, 0, 3840, 2000, 1280 * 3, 820 * 3),
            (384, 200, 3072, 1600),
        )

    def test_compute_default_restored_bounds_1080p_100dpi_preserves_exact_size(self) -> None:
        # 1080p @ 100% DPI (rcWork=(0, 0, 1920, 1040), 1280x820 < 80% of 1920x1040)
        self.assertEqual(
            compute_default_restored_bounds(0, 0, 1920, 1040, 1280, 820),
            (320, 110, 1280, 820),
        )

    def test_compute_default_restored_bounds_nonzero_and_negative_monitor_origin(self) -> None:
        # Secondary 4K monitor to the right with top offset
        self.assertEqual(
            compute_default_restored_bounds(1920, 40, 5760, 2040, 1280 * 3, 820 * 3),
            (2304, 240, 3072, 1600),
        )
        # Secondary 4K monitor to the left / above primary (negative origin)
        self.assertEqual(
            compute_default_restored_bounds(-3840, -2000, 0, 0, 1280 * 3, 820 * 3),
            (-3456, -1800, 3072, 1600),
        )

    def test_apply_restored_bounds_uses_default_when_none_and_preserves_explicit(self) -> None:
        window = _make_fake_window(77777)

        # When restore_bounds is None -> computes default restored bounds via helper
        with (
            mock.patch(
                "alchemix.window_bounds.get_monitor_work_area", return_value=(0, 0, 3840, 2000)
            ),
            mock.patch("alchemix.window_bounds.get_window_dpi_scale", return_value=3.0),
            mock.patch(
                "alchemix.window_bounds.compute_default_restored_bounds",
                wraps=compute_default_restored_bounds,
            ) as mock_default_bounds,
            mock.patch("alchemix.window_bounds.set_window_bounds", return_value=True) as mock_set,
        ):
            self.assertTrue(apply_restored_bounds(window, None, 1280, 820))
            mock_default_bounds.assert_called_once_with(0, 0, 3840, 2000, 3840, 2460)
            mock_set.assert_called_once_with(77777, 384, 200, 3072, 1600)

        # When explicit user restore_bounds is provided -> preserves it directly
        explicit = (120, 90, 1400, 900)
        with (
            mock.patch(
                "alchemix.window_bounds.compute_default_restored_bounds"
            ) as mock_default_bounds,
            mock.patch("alchemix.window_bounds.set_window_bounds", return_value=True) as mock_set,
        ):
            self.assertTrue(apply_restored_bounds(window, explicit, 1280, 820))
            mock_default_bounds.assert_not_called()
            mock_set.assert_called_once_with(77777, 120, 90, 1400, 900)

    def test_app_on_shown_calls_compute_default_restored_bounds(self) -> None:
        app_py = ROOT / "src" / "alchemix" / "app.py"
        tree = ast.parse(app_py.read_text(encoding="utf-8"), filename=str(app_py))

        on_shown_fn = next(
            (
                node
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name == "_on_shown"
            ),
            None,
        )
        self.assertIsNotNone(on_shown_fn, "_on_shown function not found in src/alchemix/app.py")

        calls = [
            node.func.id
            for node in ast.walk(on_shown_fn)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        ]
        self.assertIn("compute_default_restored_bounds", calls)

    def test_get_window_hwnd_valid_and_graceful_none(self) -> None:
        self.assertEqual(get_window_hwnd(_make_fake_window(67890)), 67890)
        self.assertIsNone(get_window_hwnd(None))
        self.assertIsNone(get_window_hwnd(types.SimpleNamespace()))
        self.assertIsNone(get_window_hwnd(types.SimpleNamespace(native=None)))
        self.assertIsNone(get_window_hwnd(types.SimpleNamespace(native=types.SimpleNamespace())))
        self.assertIsNone(
            get_window_hwnd(types.SimpleNamespace(native=types.SimpleNamespace(Handle=object())))
        )

        def _boom() -> int:
            raise RuntimeError("bad handle")

        self.assertIsNone(
            get_window_hwnd(
                types.SimpleNamespace(
                    native=types.SimpleNamespace(Handle=types.SimpleNamespace(ToInt64=_boom))
                )
            )
        )
        self.assertIsNone(get_window_hwnd(_make_fake_window(0)))
        self.assertIsNone(get_window_hwnd(_make_fake_window(-5)))

    def test_start_native_drag_returns_false_on_non_windows(self) -> None:
        window = _make_fake_window(12345)
        with mock.patch("alchemix.window_bounds.is_windows", return_value=False):
            self.assertFalse(start_native_drag(window))

    def test_start_native_drag_invoke_required_failure_never_falls_back(self) -> None:
        def _invoke_raises(_action: Any) -> None:
            raise RuntimeError("WinForms Invoke failed")

        window = _make_fake_window(12345, invoke_required=True, invoke=_invoke_raises)
        fake_user32 = mock.MagicMock()
        fake_user32.GetAsyncKeyState.return_value = -0x8000
        fake_point_cls = mock.MagicMock()
        fake_system = types.SimpleNamespace(Action=lambda fn: fn)

        with (
            mock.patch("alchemix.window_bounds.is_windows", return_value=True),
            mock.patch(
                "alchemix.window_bounds._get_win32_api",
                return_value=(fake_user32, mock.MagicMock(), mock.MagicMock(), fake_point_cls),
            ),
            mock.patch.dict(sys.modules, {"System": fake_system}),
        ):
            self.assertFalse(start_native_drag(window))

        fake_user32.ReleaseCapture.assert_not_called()
        fake_user32.PostMessageW.assert_not_called()

    def test_start_native_drag_invoke_required_non_callable_returns_false(self) -> None:
        window = _make_fake_window(12345, invoke_required=True, invoke=None)
        fake_user32 = mock.MagicMock()
        with (
            mock.patch("alchemix.window_bounds.is_windows", return_value=True),
            mock.patch(
                "alchemix.window_bounds._get_win32_api",
                return_value=(fake_user32, mock.MagicMock(), mock.MagicMock(), mock.MagicMock()),
            ),
        ):
            self.assertFalse(start_native_drag(window))
        fake_user32.ReleaseCapture.assert_not_called()
        fake_user32.PostMessageW.assert_not_called()

    def test_start_native_drag_returns_false_when_hwnd_missing(self) -> None:
        with mock.patch("alchemix.window_bounds.is_windows", return_value=True):
            self.assertFalse(start_native_drag(None))
            self.assertFalse(start_native_drag(types.SimpleNamespace(native=None)))


@unittest.skipUnless(HAS_TESTCLIENT, "fastapi and httpx required for TestClient tests")
class TestWindowBoundsApiE12(unittest.TestCase):
    """API tests for /window/start-drag, /window/state, and native-drag /window/toggle-maximize."""

    def _make_state_and_client(
        self,
        tmp_path: Path,
        window: Any = None,
        is_maximized: bool = False,
        use_native_drag: bool = False,
    ):
        from fastapi.testclient import TestClient

        state = AppState(
            config_manager=ConfigManager(config_path=tmp_path / "config.json"),
            manifest=load_manifest(),
            models_dir=tmp_path / "models",
            window=window,
            is_maximized=is_maximized,
            use_native_drag=use_native_drag,
        )
        client = TestClient(create_app(state))
        headers = {"X-Session-Token": state.session_token}
        return state, client, headers

    def test_start_drag_requires_auth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, client, _ = self._make_state_and_client(Path(tmp), use_native_drag=True)
            resp_missing = client.post("/api/v1/system/window/start-drag")
            self.assertEqual(resp_missing.status_code, 401)
            self.assertEqual(resp_missing.json()["error_code"], "ERR_UNAUTHORIZED")

            resp_bad = client.post(
                "/api/v1/system/window/start-drag",
                headers={"X-Session-Token": "invalid"},
            )
            self.assertEqual(resp_bad.status_code, 401)
            self.assertEqual(resp_bad.json()["error_code"], "ERR_UNAUTHORIZED")

    def test_start_drag_guard_conditions(self) -> None:
        window = _make_fake_window(12345)
        with tempfile.TemporaryDirectory() as tmp:
            # window is None
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=None, is_maximized=False, use_native_drag=True
            )
            self.assertEqual(
                client.post("/api/v1/system/window/start-drag", headers=headers).json(),
                {"ok": False, "supported": True},
            )

            # maximized
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=True, use_native_drag=True
            )
            self.assertEqual(
                client.post("/api/v1/system/window/start-drag", headers=headers).json(),
                {"ok": False, "supported": True},
            )

            # non-Windows (use_native_drag=False)
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=False, use_native_drag=False
            )
            self.assertEqual(
                client.post("/api/v1/system/window/start-drag", headers=headers).json(),
                {"ok": False, "supported": False},
            )

    def test_start_drag_invokes_start_native_drag_via_to_thread(self) -> None:
        window = _make_fake_window(12345)
        with tempfile.TemporaryDirectory() as tmp:
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=False, use_native_drag=True
            )
            with mock.patch(
                "alchemix.api.routes_system.start_native_drag", return_value=True
            ) as mock_drag:
                resp = client.post("/api/v1/system/window/start-drag", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": True, "supported": True})
                mock_drag.assert_called_once_with(window)

            with mock.patch(
                "alchemix.api.routes_system.start_native_drag",
                side_effect=RuntimeError("boom"),
            ):
                resp = client.post("/api/v1/system/window/start-drag", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": False, "supported": True})

    def test_window_state_includes_is_maximized_and_native_drag(self) -> None:
        window = _make_fake_window(12345)
        with tempfile.TemporaryDirectory() as tmp:
            _, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=True, use_native_drag=True
            )
            self.assertEqual(
                client.get("/api/v1/system/window/state", headers=headers).json(),
                {"is_maximized": True, "native_drag": True},
            )

            _, client, headers = self._make_state_and_client(
                Path(tmp), window=None, is_maximized=True, use_native_drag=True
            )
            self.assertEqual(
                client.get("/api/v1/system/window/state", headers=headers).json(),
                {"is_maximized": False, "native_drag": True},
            )

    def test_toggle_maximize_native_drag_saves_and_restores_bounds(self) -> None:
        window = _make_fake_window(55555)
        saved_rect = (200, 120, 1100, 760)
        with tempfile.TemporaryDirectory() as tmp:
            state, client, headers = self._make_state_and_client(
                Path(tmp), window=window, is_maximized=False, use_native_drag=True
            )
            state.restore_width = 1280
            state.restore_height = 820

            with (
                mock.patch("alchemix.api.routes_system.get_window_hwnd", return_value=55555),
                mock.patch(
                    "alchemix.api.routes_system.get_window_rect", return_value=saved_rect
                ) as mock_rect,
                mock.patch(
                    "alchemix.api.routes_system.apply_maximized_bounds",
                    return_value=(0, 0, 1920, 1040),
                ) as mock_max,
                mock.patch(
                    "alchemix.api.routes_system.apply_restored_bounds",
                    return_value=True,
                ) as mock_restore,
            ):
                # Restored -> Maximized saves current rect before maximizing
                resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": True, "is_maximized": True})
                mock_rect.assert_called_once_with(55555)
                mock_max.assert_called_once_with(window)
                self.assertEqual(state.restore_bounds, saved_rect)
                self.assertTrue(state.is_maximized)

                # Maximized -> Restored calls apply_restored_bounds with saved rect
                resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json(), {"ok": True, "is_maximized": False})
                mock_restore.assert_called_once_with(window, saved_rect, 1280, 820)
                self.assertFalse(state.is_maximized)


class TestFrontendContractsE12(unittest.TestCase):
    """Frontend contract tests for TopBar.ts, theme-bg2.css, and client.ts."""

    def test_topbar_stone_buttons_and_stable_icon_slots(self) -> None:
        topbar_ts = (ROOT / "frontend" / "src" / "ui" / "TopBar.ts").read_text(encoding="utf-8")

        # All 3 window buttons use bg2-btn bg2-btn-mini bg2-gold-btn bg2-win-btn
        btn_classes = re.findall(r'<button\s+class="([^"]*bg2-win-btn[^"]*)"', topbar_ts)
        self.assertEqual(len(btn_classes), 3)
        for cls in btn_classes:
            for required in ("bg2-btn", "bg2-btn-mini", "bg2-gold-btn", "bg2-win-btn"):
                self.assertIn(required, cls.split())

        # Icons wrapped in .bg2-icon-slot
        self.assertIn('<span class="bg2-icon-slot">${ICONS.winMinimize}</span>', topbar_ts)
        self.assertIn('data-win-icon="maximize"', topbar_ts)
        self.assertIn('data-win-icon="restore"', topbar_ts)
        self.assertIn('<span class="bg2-icon-slot">${ICONS.winClose}</span>', topbar_ts)

        # updateTopBarMaximizeButton toggles only hidden (no innerHTML mutation)
        fn_match = re.search(
            r"export function updateTopBarMaximizeButton\(.*?^\}",
            topbar_ts,
            re.S | re.M,
        )
        self.assertIsNotNone(fn_match)
        fn_body = fn_match.group(0)
        self.assertIn(".hidden =", fn_body)
        self.assertNotIn("innerHTML", fn_body)

    def test_topbar_native_drag_threshold_cleanup_and_dblclick(self) -> None:
        topbar_ts = (ROOT / "frontend" / "src" / "ui" / "TopBar.ts").read_text(encoding="utf-8")
        self.assertIn(
            'class="bg2-topbar-drag${props.nativeDrag ? "" : " pywebview-drag-region"}"',
            topbar_ts,
        )
        self.assertIn("const DRAG_THRESHOLD_PX = 4;", topbar_ts)
        self.assertIn('window.addEventListener("mousemove", onMouseMove);', topbar_ts)
        self.assertIn('window.addEventListener("mouseup", onMouseUp);', topbar_ts)
        self.assertIn('window.addEventListener("blur", onMouseUp);', topbar_ts)
        self.assertIn('window.removeEventListener("mousemove", onMouseMove);', topbar_ts)
        self.assertIn('window.removeEventListener("mouseup", onMouseUp);', topbar_ts)
        self.assertIn('window.removeEventListener("blur", onMouseUp);', topbar_ts)
        self.assertIn("ev.detail >= 2", topbar_ts)

    def test_theme_css_win_btn_uses_webgl_surface_and_icon_slot_hidden(self) -> None:
        css = (ROOT / "frontend" / "src" / "styles" / "theme-bg2.css").read_text(encoding="utf-8")

        # .bg2-icon-slot[hidden] sets display: none;
        slot_hidden = re.search(r"\.bg2-icon-slot\[hidden\]\s*\{([^}]*)\}", css)
        self.assertIsNotNone(slot_hidden)
        self.assertIn("display: none;", slot_hidden.group(1))

        # Outside html.bg2-webgl-fallback, .bg2-win-btn rules must NOT set flat opaque
        # background, border, border-radius, or box-shadow.
        for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
            sel = selector.strip()
            if ".bg2-win-btn" not in sel or "html.bg2-webgl-fallback" in sel:
                continue
            for prop in ("background", "border", "border-radius", "box-shadow"):
                self.assertIsNone(
                    re.search(rf"(?<![\w-]){re.escape(prop)}\s*:", body),
                    f"Unexpected {prop} on non-fallback rule {sel!r}",
                )

    def test_icon_slot_hidden_is_not_overridden_by_other_css_rules(self) -> None:
        css = (ROOT / "frontend" / "src" / "styles" / "theme-bg2.css").read_text(encoding="utf-8")
        css_no_comments = re.sub(r"/\*.*?\*/", "", css, flags=re.S)

        def _specificity(selector: str) -> tuple[int, int, int]:
            ids = len(re.findall(r"#[A-Za-z_-][\w-]*", selector))
            classes = len(re.findall(r"\.[A-Za-z_-][\w-]*", selector))
            attrs = len(re.findall(r"\[[^\]]+\]", selector))
            pseudo_classes = len(re.findall(r"(?<!:):[A-Za-z_-][\w-]*", selector))
            cleaned = re.sub(r"\[[^\]]+\]", "", selector)
            cleaned = re.sub(r"[#.][A-Za-z_-][\w-]*", "", cleaned)
            cleaned = re.sub(r"::?[A-Za-z_-][\w-]*", "", cleaned)
            elements = len(re.findall(r"\b[A-Za-z][\w-]*\b", cleaned))
            return (ids, classes + attrs + pseudo_classes, elements)

        rules = [
            (sel.strip(), body)
            for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css_no_comments)
        ]
        hidden_indices = [
            idx
            for idx, (sel_list, body) in enumerate(rules)
            if any(s.strip() == ".bg2-icon-slot[hidden]" for s in sel_list.split(","))
            and re.search(r"(?<![\w-])display\s*:\s*none\b", body)
        ]
        self.assertTrue(hidden_indices, "Missing .bg2-icon-slot[hidden] { display: none; } rule")
        hidden_idx = hidden_indices[-1]
        hidden_spec = _specificity(".bg2-icon-slot[hidden]")

        for idx, (sel_list, body) in enumerate(rules):
            if not re.search(r"(?<![\w-])display\s*:", body):
                continue
            for raw_sel in sel_list.split(","):
                sel = raw_sel.strip()
                if ".bg2-icon-slot" not in sel or "[hidden]" in sel:
                    continue
                spec = _specificity(sel)
                self.assertFalse(
                    spec > hidden_spec or (idx > hidden_idx and spec >= hidden_spec),
                    f"Rule {sel!r} (spec={spec}, idx={idx}) overrides "
                    f".bg2-icon-slot[hidden] (spec={hidden_spec}, idx={hidden_idx})",
                )

    def test_client_ts_exposes_start_window_drag(self) -> None:
        client_ts = (ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
        self.assertIn("startWindowDrag():", client_ts)
        self.assertIn('"/api/v1/system/window/start-drag"', client_ts)


if __name__ == "__main__":
    unittest.main()
