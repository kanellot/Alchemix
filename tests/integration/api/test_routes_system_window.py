"""Integration tests for system window control HTTP endpoints."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from alchemix.api import routes_system
from alchemix.api.server import SESSION_TOKEN_HEADER, AppState, create_app
from alchemix.core.config import ConfigManager
from alchemix.installer.manifest import load_manifest


def _make_window_client(
    tmp_path: Path,
    *,
    window: object = None,
    is_maximized: bool = False,
    use_native_drag: bool = False,
) -> tuple[TestClient, AppState, dict[str, str]]:
    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    state = AppState(
        config_manager=ConfigManager(config_path=tmp_path / "config.json"),
        manifest=load_manifest(),
        models_dir=models_dir,
        window=window,
        is_maximized=is_maximized,
        use_native_drag=use_native_drag,
    )
    client = TestClient(create_app(state))
    headers = {SESSION_TOKEN_HEADER: state.session_token}
    return client, state, headers


def _fake_window(hwnd: int = 12345) -> SimpleNamespace:
    return SimpleNamespace(native=SimpleNamespace(Handle=SimpleNamespace(ToInt64=lambda: hwnd)))


@pytest.mark.integration
def test_start_drag_requires_auth(tmp_path: Path) -> None:
    client, _state, _headers = _make_window_client(tmp_path, use_native_drag=True)

    resp_missing = client.post("/api/v1/system/window/start-drag")
    resp_invalid = client.post(
        "/api/v1/system/window/start-drag",
        headers={SESSION_TOKEN_HEADER: "invalid"},
    )

    assert resp_missing.status_code == 401
    assert resp_missing.json()["error_code"] == "ERR_UNAUTHORIZED"
    assert resp_invalid.status_code == 401
    assert resp_invalid.json()["error_code"] == "ERR_UNAUTHORIZED"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("has_window", "is_maximized", "use_native_drag", "expected"),
    [
        (False, False, True, {"ok": False, "supported": True}),
        (True, True, True, {"ok": False, "supported": True}),
        (True, False, False, {"ok": False, "supported": False}),
    ],
    ids=["no-window", "maximized", "no-native-drag"],
)
def test_start_drag_respects_guard_conditions(
    tmp_path: Path,
    has_window: bool,
    is_maximized: bool,
    use_native_drag: bool,
    expected: dict[str, bool],
) -> None:
    client, _state, headers = _make_window_client(
        tmp_path,
        window=_fake_window() if has_window else None,
        is_maximized=is_maximized,
        use_native_drag=use_native_drag,
    )

    resp = client.post("/api/v1/system/window/start-drag", headers=headers)

    assert resp.status_code == 200
    assert resp.json() == expected


@pytest.mark.integration
def test_start_drag_invokes_native_drag_and_handles_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _fake_window()
    client, _state, headers = _make_window_client(
        tmp_path,
        window=window,
        is_maximized=False,
        use_native_drag=True,
    )
    mock_drag = MagicMock(return_value=True)
    monkeypatch.setattr(routes_system, "start_native_drag", mock_drag)

    ok_resp = client.post("/api/v1/system/window/start-drag", headers=headers)
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"ok": True, "supported": True}
    mock_drag.assert_called_once_with(window)

    monkeypatch.setattr(
        routes_system,
        "start_native_drag",
        MagicMock(side_effect=RuntimeError("boom")),
    )
    err_resp = client.post("/api/v1/system/window/start-drag", headers=headers)
    assert err_resp.status_code == 200
    assert err_resp.json() == {"ok": False, "supported": True}


@pytest.mark.integration
def test_start_resize_requires_auth(tmp_path: Path) -> None:
    client, _state, _headers = _make_window_client(tmp_path)

    assert (
        client.post("/api/v1/system/window/start-resize", json={"edge": "right"}).status_code == 401
    )
    assert (
        client.post(
            "/api/v1/system/window/start-resize",
            headers={SESSION_TOKEN_HEADER: "wrong"},
            json={"edge": "right"},
        ).status_code
        == 401
    )


@pytest.mark.integration
@pytest.mark.parametrize("bad_edge", ["center", "top-bottom", "LEFT", ""])
def test_start_resize_rejects_invalid_edge(tmp_path: Path, bad_edge: str) -> None:
    client, _state, headers = _make_window_client(tmp_path)

    resp = client.post(
        "/api/v1/system/window/start-resize",
        headers=headers,
        json={"edge": bad_edge},
    )

    assert resp.status_code == 422


@pytest.mark.integration
@pytest.mark.parametrize(
    ("has_window", "is_maximized", "use_native_drag", "expected"),
    [
        (False, False, True, {"ok": False, "supported": True}),
        (True, True, True, {"ok": False, "supported": True}),
        (True, False, False, {"ok": False, "supported": False}),
    ],
    ids=["no-window", "maximized", "no-native-drag"],
)
def test_start_resize_respects_guard_conditions(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    has_window: bool,
    is_maximized: bool,
    use_native_drag: bool,
    expected: dict[str, bool],
) -> None:
    client, _state, headers = _make_window_client(
        tmp_path,
        window=_fake_window() if has_window else None,
        is_maximized=is_maximized,
        use_native_drag=use_native_drag,
    )
    mock_resize = MagicMock()
    monkeypatch.setattr(routes_system, "start_native_resize", mock_resize)

    resp = client.post(
        "/api/v1/system/window/start-resize",
        headers=headers,
        json={"edge": "right"},
    )

    assert resp.status_code == 200
    assert resp.json() == expected
    mock_resize.assert_not_called()


@pytest.mark.integration
def test_start_resize_invokes_via_to_thread_and_handles_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _fake_window()
    client, _state, headers = _make_window_client(
        tmp_path,
        window=window,
        is_maximized=False,
        use_native_drag=True,
    )
    mock_resize = MagicMock(return_value=True)
    mock_to_thread = MagicMock(side_effect=asyncio.to_thread)
    monkeypatch.setattr(routes_system, "start_native_resize", mock_resize)
    monkeypatch.setattr(routes_system.asyncio, "to_thread", mock_to_thread)

    resp = client.post(
        "/api/v1/system/window/start-resize",
        headers=headers,
        json={"edge": "bottom-right"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "supported": True}
    mock_to_thread.assert_called_once_with(mock_resize, window, "bottom-right")

    monkeypatch.setattr(
        routes_system,
        "start_native_resize",
        MagicMock(side_effect=RuntimeError("boom")),
    )
    err_resp = client.post(
        "/api/v1/system/window/start-resize",
        headers=headers,
        json={"edge": "top"},
    )
    assert err_resp.status_code == 200
    assert err_resp.json() == {"ok": False, "supported": True}


@pytest.mark.integration
def test_set_min_size_requires_auth(tmp_path: Path) -> None:
    client, _state, _headers = _make_window_client(tmp_path)
    payload = {"min_width": 1120, "min_height": 560}

    assert client.post("/api/v1/system/window/min-size", json=payload).status_code == 401
    assert (
        client.post(
            "/api/v1/system/window/min-size",
            headers={SESSION_TOKEN_HEADER: "wrong"},
            json=payload,
        ).status_code
        == 401
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    "payload",
    [
        {"min_width": 319, "min_height": 560},
        {"min_width": 7681, "min_height": 560},
        {"min_width": 1120, "min_height": 239},
        {"min_width": 1120, "min_height": 4321},
    ],
)
def test_set_min_size_rejects_out_of_range_values(
    tmp_path: Path,
    payload: dict[str, int],
) -> None:
    client, _state, headers = _make_window_client(tmp_path)

    resp = client.post("/api/v1/system/window/min-size", headers=headers, json=payload)

    assert resp.status_code == 422


@pytest.mark.integration
def test_set_min_size_guards_and_runs_via_to_thread_even_when_maximized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_min_size = MagicMock(return_value=True)
    mock_to_thread = MagicMock(side_effect=asyncio.to_thread)
    monkeypatch.setattr(routes_system, "set_window_min_size", mock_min_size)
    monkeypatch.setattr(routes_system.asyncio, "to_thread", mock_to_thread)

    client_no_win, _s1, h1 = _make_window_client(tmp_path, window=None, use_native_drag=True)
    r1 = client_no_win.post(
        "/api/v1/system/window/min-size",
        headers=h1,
        json={"min_width": 1120, "min_height": 560},
    )
    assert r1.json() == {"ok": False, "supported": True}

    client_no_drag, _s2, h2 = _make_window_client(
        tmp_path,
        window=_fake_window(),
        use_native_drag=False,
    )
    r2 = client_no_drag.post(
        "/api/v1/system/window/min-size",
        headers=h2,
        json={"min_width": 1120, "min_height": 560},
    )
    assert r2.json() == {"ok": False, "supported": False}
    mock_min_size.assert_not_called()

    window = _fake_window()
    client_max, _s3, h3 = _make_window_client(
        tmp_path,
        window=window,
        is_maximized=True,
        use_native_drag=True,
    )
    r3 = client_max.post(
        "/api/v1/system/window/min-size",
        headers=h3,
        json={"min_width": 1240, "min_height": 560},
    )
    assert r3.status_code == 200
    assert r3.json() == {"ok": True, "supported": True}
    mock_to_thread.assert_called_once_with(mock_min_size, window, 1240, 560)

    monkeypatch.setattr(
        routes_system,
        "set_window_min_size",
        MagicMock(side_effect=RuntimeError("boom")),
    )
    r4 = client_max.post(
        "/api/v1/system/window/min-size",
        headers=h3,
        json={"min_width": 1120, "min_height": 560},
    )
    assert r4.status_code == 200
    assert r4.json() == {"ok": False, "supported": True}


@pytest.mark.integration
def test_window_state_reports_flags_and_syncs_native_maximized(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_no_win, _s1, h1 = _make_window_client(
        tmp_path,
        window=None,
        is_maximized=True,
        use_native_drag=True,
    )
    assert client_no_win.get("/api/v1/system/window/state", headers=h1).json() == {
        "is_maximized": False,
        "native_drag": True,
    }

    client, state, headers = _make_window_client(
        tmp_path,
        window=_fake_window(3001),
        is_maximized=False,
        use_native_drag=True,
    )
    monkeypatch.setattr(routes_system, "is_native_window_maximized", lambda _w: True)

    resp = client.get("/api/v1/system/window/state", headers=headers)

    assert resp.status_code == 200
    assert resp.json() == {"is_maximized": True, "native_drag": True}
    assert state.is_maximized is True


@pytest.mark.integration
def test_toggle_maximize_native_drag_saves_and_restores_bounds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _fake_window(55555)
    saved_rect = (200, 120, 1100, 760)
    client, state, headers = _make_window_client(
        tmp_path,
        window=window,
        is_maximized=False,
        use_native_drag=True,
    )
    state.restore_width = 1280
    state.restore_height = 820

    mock_rect = MagicMock(return_value=saved_rect)
    mock_max = MagicMock(return_value=(0, 0, 1920, 1040))
    mock_restore = MagicMock(return_value=True)
    monkeypatch.setattr(routes_system, "get_window_hwnd", lambda _w: 55555)
    monkeypatch.setattr(routes_system, "get_window_rect", mock_rect)
    monkeypatch.setattr(routes_system, "apply_maximized_bounds", mock_max)
    monkeypatch.setattr(routes_system, "apply_restored_bounds", mock_restore)

    resp_max = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
    assert resp_max.status_code == 200
    assert resp_max.json() == {"ok": True, "is_maximized": True}
    mock_rect.assert_called_once_with(55555)
    mock_max.assert_called_once_with(window)
    assert state.restore_bounds == saved_rect

    resp_restore = client.post("/api/v1/system/window/toggle-maximize", headers=headers)
    assert resp_restore.status_code == 200
    assert resp_restore.json() == {"ok": True, "is_maximized": False}
    mock_restore.assert_called_once_with(window, saved_rect, 1280, 820)
    assert state.is_maximized is False


@pytest.mark.integration
def test_toggle_maximize_resets_native_maximized_even_when_state_false(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _fake_window(3002)
    client, state, headers = _make_window_client(
        tmp_path,
        window=window,
        is_maximized=False,
        use_native_drag=True,
    )
    state.restore_bounds = (120, -20, 1280, 800)
    state.restore_width = 1280
    state.restore_height = 800
    call_order: list[str] = []

    def _reset(win: object) -> bool:
        assert win is window
        call_order.append("reset")
        return True

    def _restore(win: object, bounds: object, width: int, height: int) -> bool:
        assert win is window
        assert bounds == (120, -20, 1280, 800)
        assert (width, height) == (1280, 800)
        call_order.append("restore")
        return True

    mock_max = MagicMock()
    monkeypatch.setattr(routes_system, "is_native_window_maximized", lambda _w: True)
    monkeypatch.setattr(routes_system, "reset_native_window_state_normal", _reset)
    monkeypatch.setattr(routes_system, "apply_restored_bounds", _restore)
    monkeypatch.setattr(routes_system, "apply_maximized_bounds", mock_max)

    resp = client.post("/api/v1/system/window/toggle-maximize", headers=headers)

    assert resp.status_code == 200
    assert resp.json() == {"ok": True, "is_maximized": False}
    assert call_order == ["reset", "restore"]
    assert state.is_maximized is False
    mock_max.assert_not_called()
