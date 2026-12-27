"""Unit and contract tests for Epic E15 (frameless native window resize)."""

from __future__ import annotations

import ast
import asyncio
import re
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from alchemix import window_bounds
from alchemix.api import routes_system
from alchemix.api.server import AppState, create_app
from alchemix.core.config import ConfigManager

REPO_ROOT = Path(__file__).resolve().parents[2]
APP_PY = REPO_ROOT / "src" / "alchemix" / "app.py"
RESIZE_HANDLES_TS = REPO_ROOT / "frontend" / "src" / "ui" / "WindowResizeHandles.ts"
THEME_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "theme-bg2.css"
MAIN_TS = REPO_ROOT / "frontend" / "src" / "main.ts"
CLIENT_TS = REPO_ROOT / "frontend" / "src" / "api" / "client.ts"
TOPBAR_TS = REPO_ROOT / "frontend" / "src" / "ui" / "TopBar.ts"


def _make_fake_window(hwnd: int = 12345, *, invoke_required: bool = False, invoke=None):
    handle = SimpleNamespace(ToInt64=lambda: hwnd)
    native_attrs = {"Handle": handle, "InvokeRequired": invoke_required}
    if invoke is not None:
        native_attrs["Invoke"] = invoke
    return SimpleNamespace(native=SimpleNamespace(**native_attrs))


def _make_client(tmp_path: Path) -> tuple[TestClient, AppState]:
    config_manager = ConfigManager(config_path=tmp_path / "config.json")
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    state = AppState(config_manager=config_manager, models_dir=models_dir)
    app = create_app(state)
    return TestClient(app), state


# ---------------------------------------------------------------------------
# 1. src/alchemix/window_bounds.py
# ---------------------------------------------------------------------------


def test_resize_edge_hittest_mapping() -> None:
    expected = {
        "left": 10,  # HTLEFT
        "right": 11,  # HTRIGHT
        "top": 12,  # HTTOP
        "top-left": 13,  # HTTOPLEFT
        "top-right": 14,  # HTTOPRIGHT
        "bottom": 15,  # HTBOTTOM
        "bottom-left": 16,  # HTBOTTOMLEFT
        "bottom-right": 17,  # HTBOTTOMRIGHT
    }
    assert expected == window_bounds.RESIZE_EDGE_HITTEST
    assert len(window_bounds.RESIZE_EDGE_HITTEST) == 8
    assert window_bounds.HTLEFT == 10
    assert window_bounds.HTRIGHT == 11
    assert window_bounds.HTTOP == 12
    assert window_bounds.HTTOPLEFT == 13
    assert window_bounds.HTTOPRIGHT == 14
    assert window_bounds.HTBOTTOM == 15
    assert window_bounds.HTBOTTOMLEFT == 16
    assert window_bounds.HTBOTTOMRIGHT == 17


@pytest.mark.parametrize("edge,expected_hit", list(window_bounds.RESIZE_EDGE_HITTEST.items()))
def test_start_native_resize_delegates_per_edge(edge: str, expected_hit: int) -> None:
    window = _make_fake_window()
    with patch.object(window_bounds, "_post_nclbuttondown", return_value=True) as mock_post:
        assert window_bounds.start_native_resize(window, edge) is True
    mock_post.assert_called_once_with(window, expected_hit)


def test_start_native_resize_invalid_edge_returns_false() -> None:
    window = _make_fake_window()
    with patch.object(window_bounds, "_post_nclbuttondown") as mock_post:
        assert window_bounds.start_native_resize(window, "center") is False
        assert window_bounds.start_native_resize(window, "") is False
    mock_post.assert_not_called()


def test_start_native_resize_non_windows_returns_false() -> None:
    window = _make_fake_window()
    with (
        patch.object(window_bounds, "is_windows", return_value=False),
        patch.object(window_bounds, "_get_win32_api") as mock_api,
    ):
        assert window_bounds.start_native_resize(window, "right") is False
    mock_api.assert_not_called()


def test_start_native_resize_missing_hwnd_returns_false() -> None:
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "_get_win32_api") as mock_api,
    ):
        assert window_bounds.start_native_resize(None, "bottom") is False
        assert window_bounds.start_native_resize(SimpleNamespace(native=None), "bottom") is False
        assert window_bounds.start_native_resize(_make_fake_window(hwnd=0), "bottom") is False
    mock_api.assert_not_called()


def test_start_native_resize_invoke_required_without_callable_invoke_fails_strictly() -> None:
    window = _make_fake_window(invoke_required=True, invoke=None)
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "_get_win32_api") as mock_api,
    ):
        assert window_bounds.start_native_resize(window, "top-left") is False
    mock_api.assert_not_called()


def test_start_native_resize_invoke_required_exception_fails_strictly() -> None:
    def _failing_invoke(_action) -> None:
        raise RuntimeError("cross-thread invoke failed")

    window = _make_fake_window(invoke_required=True, invoke=_failing_invoke)
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "_get_win32_api") as mock_api,
    ):
        assert window_bounds.start_native_resize(window, "bottom-right") is False
    mock_api.assert_not_called()


def test_start_native_drag_delegates_with_htcaption() -> None:
    window = _make_fake_window()
    with patch.object(window_bounds, "_post_nclbuttondown", return_value=True) as mock_post:
        assert window_bounds.start_native_drag(window) is True
    assert window_bounds.HTCAPTION == 2
    mock_post.assert_called_once_with(window, window_bounds.HTCAPTION)


def test_set_window_min_size_non_windows_returns_false() -> None:
    window = _make_fake_window()
    with (
        patch.object(window_bounds, "is_windows", return_value=False),
        patch.object(window_bounds, "get_window_dpi_scale") as mock_dpi,
    ):
        assert window_bounds.set_window_min_size(window, 1120, 560) is False
    mock_dpi.assert_not_called()


def test_set_window_min_size_missing_hwnd_returns_false() -> None:
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "get_window_dpi_scale") as mock_dpi,
    ):
        assert window_bounds.set_window_min_size(None, 1120, 560) is False
        assert window_bounds.set_window_min_size(SimpleNamespace(native=None), 1120, 560) is False
        assert window_bounds.set_window_min_size(_make_fake_window(hwnd=0), 1120, 560) is False
    mock_dpi.assert_not_called()


def test_set_window_min_size_invoke_required_failure_fails_strictly() -> None:
    fake_size = MagicMock(side_effect=lambda w, h: (w, h))
    fake_drawing = SimpleNamespace(Size=fake_size)
    fake_system = SimpleNamespace(Action=lambda fn: fn, Drawing=fake_drawing)

    w_no_invoke = _make_fake_window(invoke_required=True, invoke=None)
    w_no_invoke.native.MinimumSize = None

    def _failing_invoke(_action) -> None:
        raise RuntimeError("cross-thread invoke failed")

    w_failing_invoke = _make_fake_window(invoke_required=True, invoke=_failing_invoke)
    w_failing_invoke.native.MinimumSize = None

    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.0),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(0, 0, 1920, 1080)),
        patch.dict(sys.modules, {"System": fake_system, "System.Drawing": fake_drawing}),
    ):
        assert window_bounds.set_window_min_size(w_no_invoke, 1120, 560) is False
        assert window_bounds.set_window_min_size(w_failing_invoke, 1120, 560) is False

    assert w_no_invoke.native.MinimumSize is None
    assert w_failing_invoke.native.MinimumSize is None
    fake_size.assert_not_called()


def test_set_window_min_size_scales_by_dpi_and_clamps_to_rcwork() -> None:
    fake_size = MagicMock(side_effect=lambda w, h: ("Size", w, h))
    fake_drawing = SimpleNamespace(Size=fake_size)
    fake_system = SimpleNamespace(Action=lambda fn: fn, Drawing=fake_drawing)

    # Case 1: DPI scaling fits inside rcWork (1120*1.25=1400, 560*1.25=700 <= 1920x1080)
    w_large = _make_fake_window(hwnd=111)
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.25),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(0, 0, 1920, 1080)),
        patch.dict(sys.modules, {"System": fake_system, "System.Drawing": fake_drawing}),
    ):
        assert window_bounds.set_window_min_size(w_large, 1120, 560) is True
    assert w_large.native.MinimumSize == ("Size", 1400, 700)

    # Case 2: DPI scaling exceeds smaller monitor rcWork -> clamped to work_w x work_h
    w_small = _make_fake_window(hwnd=222)
    with (
        patch.object(window_bounds, "is_windows", return_value=True),
        patch.object(window_bounds, "get_window_dpi_scale", return_value=1.5),
        patch.object(window_bounds, "get_monitor_work_area", return_value=(100, 50, 1466, 778)),
        patch.dict(sys.modules, {"System": fake_system, "System.Drawing": fake_drawing}),
    ):
        assert window_bounds.set_window_min_size(w_small, 1120, 560) is True
    # Raw scaled = (1680, 840); rcWork size = (1366, 728)
    assert w_small.native.MinimumSize == ("Size", 1366, 728)


# ---------------------------------------------------------------------------
# 2. POST /api/v1/system/window/start-resize (routes_system.py)
# ---------------------------------------------------------------------------


def test_start_resize_requires_valid_session_token(tmp_path: Path) -> None:
    client, _state = _make_client(tmp_path)
    resp_missing = client.post("/api/v1/system/window/start-resize", json={"edge": "right"})
    assert resp_missing.status_code == 401

    resp_invalid = client.post(
        "/api/v1/system/window/start-resize",
        headers={"X-Session-Token": "wrong-token"},
        json={"edge": "right"},
    )
    assert resp_invalid.status_code == 401


@pytest.mark.parametrize("bad_edge", ["center", "top-bottom", "LEFT", ""])
def test_start_resize_invalid_edge_returns_422(tmp_path: Path, bad_edge: str) -> None:
    client, state = _make_client(tmp_path)
    resp = client.post(
        "/api/v1/system/window/start-resize",
        headers={"X-Session-Token": state.session_token},
        json={"edge": bad_edge},
    )
    assert resp.status_code == 422


def test_start_resize_guard_when_window_none_maximized_or_no_native_drag(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}

    with patch.object(routes_system, "start_native_resize") as mock_resize:
        # window is None, use_native_drag=True
        state.window = None
        state.is_maximized = False
        state.use_native_drag = True
        r1 = client.post(
            "/api/v1/system/window/start-resize", headers=headers, json={"edge": "right"}
        )
        assert r1.status_code == 200
        assert r1.json() == {"ok": False, "supported": True}

        # window present, is_maximized=True, use_native_drag=True
        state.window = _make_fake_window()
        state.is_maximized = True
        state.use_native_drag = True
        r2 = client.post(
            "/api/v1/system/window/start-resize", headers=headers, json={"edge": "bottom"}
        )
        assert r2.status_code == 200
        assert r2.json() == {"ok": False, "supported": True}

        # window present, restored, use_native_drag=False
        state.is_maximized = False
        state.use_native_drag = False
        r3 = client.post(
            "/api/v1/system/window/start-resize", headers=headers, json={"edge": "left"}
        )
        assert r3.status_code == 200
        assert r3.json() == {"ok": False, "supported": False}

    mock_resize.assert_not_called()


def test_start_resize_invokes_via_to_thread_when_restored(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}
    fake_window = _make_fake_window()
    state.window = fake_window
    state.is_maximized = False
    state.use_native_drag = True

    real_to_thread = asyncio.to_thread
    mock_to_thread = MagicMock(side_effect=real_to_thread)

    with (
        patch.object(routes_system, "start_native_resize", return_value=True) as mock_resize,
        patch.object(routes_system.asyncio, "to_thread", new=mock_to_thread),
    ):
        resp = client.post(
            "/api/v1/system/window/start-resize",
            headers=headers,
            json={"edge": "bottom-right"},
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}
    mock_to_thread.assert_called_once_with(mock_resize, fake_window, "bottom-right")
    mock_resize.assert_called_once_with(fake_window, "bottom-right")


def test_start_resize_exception_returns_ok_false_supported_true(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}
    state.window = _make_fake_window()
    state.is_maximized = False
    state.use_native_drag = True

    with patch.object(
        routes_system,
        "start_native_resize",
        side_effect=RuntimeError("boom"),
    ):
        resp = client.post(
            "/api/v1/system/window/start-resize",
            headers=headers,
            json={"edge": "top"},
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": True}


# ---------------------------------------------------------------------------
# 2b. POST /api/v1/system/window/min-size (routes_system.py)
# ---------------------------------------------------------------------------


def test_set_min_size_requires_valid_session_token(tmp_path: Path) -> None:
    client, _state = _make_client(tmp_path)
    resp_missing = client.post(
        "/api/v1/system/window/min-size",
        json={"min_width": 1120, "min_height": 560},
    )
    assert resp_missing.status_code == 401

    resp_invalid = client.post(
        "/api/v1/system/window/min-size",
        headers={"X-Session-Token": "wrong-token"},
        json={"min_width": 1120, "min_height": 560},
    )
    assert resp_invalid.status_code == 401


@pytest.mark.parametrize(
    "payload",
    [
        {"min_width": 319, "min_height": 560},
        {"min_width": 7681, "min_height": 560},
        {"min_width": 1120, "min_height": 239},
        {"min_width": 1120, "min_height": 4321},
    ],
)
def test_set_min_size_out_of_range_returns_422(tmp_path: Path, payload: dict[str, int]) -> None:
    client, state = _make_client(tmp_path)
    resp = client.post(
        "/api/v1/system/window/min-size",
        headers={"X-Session-Token": state.session_token},
        json=payload,
    )
    assert resp.status_code == 422


def test_set_min_size_guard_when_window_none_or_no_native_drag(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}

    with patch.object(routes_system, "set_window_min_size") as mock_min_size:
        state.window = None
        state.use_native_drag = True
        r1 = client.post(
            "/api/v1/system/window/min-size",
            headers=headers,
            json={"min_width": 1120, "min_height": 560},
        )
        assert r1.status_code == 200
        assert r1.json() == {"ok": False, "supported": True}

        state.window = _make_fake_window()
        state.use_native_drag = False
        r2 = client.post(
            "/api/v1/system/window/min-size",
            headers=headers,
            json={"min_width": 1120, "min_height": 560},
        )
        assert r2.status_code == 200
        assert r2.json() == {"ok": False, "supported": False}

    mock_min_size.assert_not_called()


def test_set_min_size_invokes_via_to_thread_even_when_maximized(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}
    fake_window = _make_fake_window()
    state.window = fake_window
    state.is_maximized = True
    state.use_native_drag = True

    real_to_thread = asyncio.to_thread
    mock_to_thread = MagicMock(side_effect=real_to_thread)

    with (
        patch.object(routes_system, "set_window_min_size", return_value=True) as mock_min_size,
        patch.object(routes_system.asyncio, "to_thread", new=mock_to_thread),
    ):
        resp = client.post(
            "/api/v1/system/window/min-size",
            headers=headers,
            json={"min_width": 1240, "min_height": 560},
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}
    mock_to_thread.assert_called_once_with(mock_min_size, fake_window, 1240, 560)
    mock_min_size.assert_called_once_with(fake_window, 1240, 560)


def test_set_min_size_exception_returns_ok_false_supported_true(tmp_path: Path) -> None:
    client, state = _make_client(tmp_path)
    headers = {"X-Session-Token": state.session_token}
    state.window = _make_fake_window()
    state.use_native_drag = True

    with patch.object(
        routes_system,
        "set_window_min_size",
        side_effect=RuntimeError("boom"),
    ):
        resp = client.post(
            "/api/v1/system/window/min-size",
            headers=headers,
            json={"min_width": 1120, "min_height": 560},
        )

    assert resp.status_code == 200
    assert resp.json() == {"ok": False, "supported": True}


# ---------------------------------------------------------------------------
# 3. src/alchemix/app.py
# ---------------------------------------------------------------------------


def test_app_create_window_passes_min_size_1120_560() -> None:
    tree = ast.parse(APP_PY.read_text(encoding="utf-8"), filename=str(APP_PY))
    found = False
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "create_window"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "webview"
        ):
            for kw in node.keywords:
                if kw.arg == "min_size":
                    assert ast.literal_eval(kw.value) == (1120, 560)
                    found = True
    assert found, "webview.create_window(..., min_size=(1120, 560)) not found in app.py"


# ---------------------------------------------------------------------------
# 4. Frontend contracts
# ---------------------------------------------------------------------------


def test_window_resize_handles_ts_contract() -> None:
    src = RESIZE_HANDLES_TS.read_text(encoding="utf-8")
    for edge in window_bounds.RESIZE_EDGE_HITTEST:
        assert f'"{edge}"' in src
    assert "dataset.resizeEdge" in src
    assert 'closest<HTMLElement>("[data-resize-edge]")' in src
    assert len(re.findall(r'addEventListener\(\s*"mousedown"', src)) == 1
    assert "ev.button !== 0" in src
    assert "ev.preventDefault()" in src
    assert "ev.stopPropagation()" in src
    assert "if (isActive === active) return;" in src
    assert 'wrapper.classList.toggle("is-active", active)' in src


def test_theme_css_resize_handles_contract() -> None:
    css = THEME_CSS.read_text(encoding="utf-8")
    assert re.search(
        r"\.bg2-resize-handles:not\(\.is-active\)\s*\{[^}]*display:\s*none\s*;",
        css,
        re.DOTALL,
    )
    assert re.search(
        r"\.bg2-resize-handles\s*\{[^}]*pointer-events:\s*none\s*;",
        css,
        re.DOTALL,
    )
    assert re.search(
        r"\.bg2-resize-handles\.is-active\s+\.bg2-resize-handle\s*\{[^}]*pointer-events:\s*auto\s*;",
        css,
        re.DOTALL,
    )
    expected_cursors = {
        "top": "ns-resize",
        "bottom": "ns-resize",
        "left": "ew-resize",
        "right": "ew-resize",
        "top-left": "nwse-resize",
        "bottom-right": "nwse-resize",
        "top-right": "nesw-resize",
        "bottom-left": "nesw-resize",
    }
    for edge, cursor in expected_cursors.items():
        pattern = rf"\.bg2-resize-{re.escape(edge)}\s*\{{[^}}]*cursor:\s*{re.escape(cursor)}\s*;"
        assert re.search(pattern, css, re.DOTALL), f"Missing cursor {cursor} for .bg2-resize-{edge}"


def test_theme_css_overflow_and_resize_handles_positioning_contract() -> None:
    css = re.sub(r"/\*.*?\*/", "", THEME_CSS.read_text(encoding="utf-8"), flags=re.DOTALL)

    html_match = re.search(r"(?<![,\w-])html\s*\{([^}]*)\}", css)
    assert html_match is not None, "Missing html CSS rule"
    assert re.search(r"(?<![\w-])overflow-x\s*:\s*auto\s*;", html_match.group(1))

    html_body_match = re.search(r"html,\s*body\s*\{([^}]*)\}", css)
    assert html_body_match is not None, "Missing html, body CSS rule"
    html_body_body = html_body_match.group(1)
    assert not re.search(r"(?<![\w-])overflow-x\s*:", html_body_body)

    shell_match = re.search(r"\.bg2-app-shell\s*\{([^}]*)\}", css)
    assert shell_match is not None, "Missing .bg2-app-shell CSS rule"
    assert re.search(r"(?<![\w-])min-width\s*:\s*min-content\s*;", shell_match.group(1))

    view_root_match = re.search(r"\.bg2-view-root\s*\{([^}]*)\}", css)
    assert view_root_match is not None, "Missing .bg2-view-root CSS rule"
    assert re.search(r"(?<![\w-])min-width\s*:\s*min-content\s*;", view_root_match.group(1))

    handles_match = re.search(r"\.bg2-resize-handles\s*\{([^}]*)\}", css)
    assert handles_match is not None, "Missing .bg2-resize-handles CSS rule"
    handles_body = handles_match.group(1)
    assert re.search(r"(?<![\w-])position\s*:\s*fixed\s*;", handles_body)
    assert re.search(r"(?<![\w-])inset\s*:\s*0\s*;", handles_body)


def test_main_ts_resize_handles_lifecycle_contract() -> None:
    src = MAIN_TS.read_text(encoding="utf-8")
    assert "const resizeHandles = createWindowResizeHandles({" in src
    assert "appRoot.append(viewContainer, modalContainer, resizeHandles.element);" in src
    assert re.search(
        r"function syncResizeHandlesState\(\): void\s*\{\s*"
        r"resizeHandles\.setActive\(!state\.isWindowMaximized && state\.nativeDrag\);",
        src,
    )
    # Called in bootstrap, handleToggleMaximizeWindow, and window resize handler
    assert len(re.findall(r"\bsyncResizeHandlesState\(\);", src)) >= 3
    assert "handleToggleMaximizeWindow" in src
    assert 'window.addEventListener("resize"' in src
    assert "async function bootstrap()" in src


def test_client_ts_exports_resize_edge_and_start_window_resize() -> None:
    src = CLIENT_TS.read_text(encoding="utf-8")
    assert "export type ResizeEdge =" in src
    for edge in window_bounds.RESIZE_EDGE_HITTEST:
        assert f'"{edge}"' in src
    assert "startWindowResize(edge: ResizeEdge)" in src
    assert '"/api/v1/system/window/start-resize"' in src


def test_topbar_ts_exports_measure_topbar_min_width() -> None:
    src = TOPBAR_TS.read_text(encoding="utf-8")
    assert "export function measureTopBarMinWidth(" in src


def test_client_ts_exposes_set_window_min_size() -> None:
    src = CLIENT_TS.read_text(encoding="utf-8")
    assert "setWindowMinSize(" in src
    assert '"/api/v1/system/window/min-size"' in src


def test_main_ts_dynamic_min_width_sync_contract() -> None:
    src = MAIN_TS.read_text(encoding="utf-8")
    assert "measureTopBarMinWidth" in src
    assert "let lastSyncedMinWidth = 0;" in src
    assert "if (minW <= 0 || minW === lastSyncedMinWidth) return;" in src
    assert "lastSyncedMinWidth = minW;" in src
    assert "api.setWindowMinSize(minW, DEFAULT_WINDOW_MIN_HEIGHT)" in src

    # Called on mode switch (handleActivateMode) and on renderView branches
    # (onboarding, modes, workspace).
    assert len(re.findall(r"\bscheduleWindowMinSizeSync\(\);", src)) >= 4
    # Called after fonts.ready
    assert re.search(
        r"document\.fonts\??\.ready\.then\(\(\)\s*=>\s*\{\s*syncWindowMinSize\(\);",
        src,
        re.DOTALL,
    )
