"""Unit tests for the desktop application entrypoint wiring and startup hygiene."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from alchemix import app as app_module


@pytest.mark.unit
def test_run_startup_hygiene_delegates_to_tmp_and_part_cleanups(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_dir = tmp_path / "out"
    models_dir = tmp_path / "models"
    mock_tmp = MagicMock(return_value=2)
    mock_part = MagicMock(return_value=3)
    monkeypatch.setattr(app_module, "cleanup_tmp_jobs", mock_tmp)
    monkeypatch.setattr(app_module, "cleanup_part_files", mock_part)

    removed_tmp, removed_part = app_module.run_startup_hygiene(output_dir, models_dir)

    assert (removed_tmp, removed_part) == (2, 3)
    mock_tmp.assert_called_once_with(output_dir)
    mock_part.assert_called_once_with(models_dir)


@pytest.mark.unit
def test_main_wires_icon_lifecycle_server_and_orderly_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    call_order: list[str] = []
    icon_path = tmp_path / "alchemix.ico"
    icon_path.write_bytes(b"ico")

    fake_cfg = SimpleNamespace(
        output_dir=str(tmp_path / "out"),
        active_backend="cpu",
        active_mode="light",
        installed_modes=["light"],
        enable_diagnostic_logs=False,
        ui_preferences=SimpleNamespace(window_width=1280, window_height=800),
    )
    fake_config_manager = MagicMock()
    fake_config_manager.load.return_value = fake_cfg
    fake_diag_logger = MagicMock()
    fake_server = MagicMock()
    fake_server.should_exit = False
    fake_thread = MagicMock()
    fake_state = MagicMock(session_token="tok-123")
    fake_window = object()
    fake_lifecycle = MagicMock()
    captured_uv_kwargs: dict[str, object] = {}
    captured_window_kwargs: dict[str, object] = {}
    captured_start_kwargs: dict[str, object] = {}
    captured_lifecycle_args: dict[str, object] = {}

    def _fake_uv_config(*_args: object, **kwargs: object) -> object:
        captured_uv_kwargs.update(kwargs)
        return object()

    def _fake_create_window(*_args: object, **kwargs: object) -> object:
        call_order.append("create_window")
        captured_window_kwargs.update(kwargs)
        return fake_window

    def _fake_start(**kwargs: object) -> None:
        call_order.append("webview_start")
        captured_start_kwargs.update(kwargs)

    def _fake_aumid() -> bool:
        call_order.append("set_aumid")
        return True

    def _fake_lifecycle_factory(*args: object, **kwargs: object) -> MagicMock:
        call_order.append("lifecycle_init")
        captured_lifecycle_args["args"] = args
        captured_lifecycle_args["kwargs"] = kwargs
        return fake_lifecycle

    fake_lifecycle.attach.side_effect = lambda: call_order.append("lifecycle_attach")
    fake_lifecycle.cleanup.side_effect = lambda: call_order.append("lifecycle_cleanup")

    fake_uvicorn = SimpleNamespace(Config=_fake_uv_config, Server=lambda _c: fake_server)
    fake_webview = SimpleNamespace(create_window=_fake_create_window, start=_fake_start)
    fake_eff_backend = SimpleNamespace(
        backend="cpu",
        configured_backend="cpu",
        source="auto",
        is_override=False,
    )

    monkeypatch.setitem(sys.modules, "uvicorn", fake_uvicorn)
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.delenv("ALCHEMIX_DEV_URL", raising=False)
    monkeypatch.setattr(app_module, "ConfigManager", lambda: fake_config_manager)
    monkeypatch.setattr(app_module, "get_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(app_module, "get_models_dir", lambda: tmp_path / "models")
    monkeypatch.setattr(app_module, "get_logs_dir", lambda _d: tmp_path / "logs")
    monkeypatch.setattr(app_module, "run_startup_hygiene", lambda _o, _m: (1, 2))
    monkeypatch.setattr(app_module, "get_cached_hardware_profile", lambda: None)
    monkeypatch.setattr(
        app_module,
        "resolve_effective_backend",
        lambda *_a, **_kw: fake_eff_backend,
    )
    monkeypatch.setattr(app_module, "DiagnosticLogManager", lambda **_kw: fake_diag_logger)
    monkeypatch.setattr(app_module, "AppState", lambda **_kw: fake_state)
    monkeypatch.setattr(app_module, "create_app", lambda _s: object())
    monkeypatch.setattr(app_module, "_allocate_ephemeral_port", lambda _h: 54321)
    monkeypatch.setattr(app_module, "_wait_for_server", lambda _h, _p: None)
    monkeypatch.setattr(app_module, "is_windows", lambda: True)
    monkeypatch.setattr(app_module, "resolve_app_icon_path", lambda: icon_path)
    monkeypatch.setattr(app_module, "set_windows_app_user_model_id", _fake_aumid)
    monkeypatch.setattr(
        app_module,
        "build_webview_start_kwargs",
        lambda _d, _i, _fn: {"debug": False, "icon": str(icon_path)},
    )
    monkeypatch.setattr(app_module, "WindowLifecycleController", _fake_lifecycle_factory)
    monkeypatch.setattr(app_module.threading, "Thread", lambda **_kw: fake_thread)

    app_module.main()

    assert captured_uv_kwargs["log_config"] is None
    assert captured_window_kwargs["min_size"] == (1120, 560)
    assert captured_window_kwargs["frameless"] is True
    assert captured_window_kwargs["maximized"] is False
    assert captured_start_kwargs == {"debug": False, "icon": str(icon_path)}
    assert call_order == [
        "set_aumid",
        "create_window",
        "lifecycle_init",
        "lifecycle_attach",
        "webview_start",
        "lifecycle_cleanup",
    ]
    assert captured_lifecycle_args["args"] == (fake_window, fake_state, fake_diag_logger, True)
    lifecycle_kwargs = captured_lifecycle_args["kwargs"]
    assert isinstance(lifecycle_kwargs, dict)
    assert lifecycle_kwargs["icon_path"] == icon_path
    assert fake_server.should_exit is True
    fake_state.cancel_all_operations.assert_called_once()
    fake_thread.join.assert_called_once_with(timeout=2.0)
    fake_diag_logger.close.assert_called_once()

    on_close = lifecycle_kwargs["on_close"]
    assert callable(on_close)
    fake_server.should_exit = False
    on_close()
    assert fake_server.should_exit is True
    assert fake_state.cancel_all_operations.call_count == 2
