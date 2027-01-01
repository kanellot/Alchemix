"""Unit tests for PyTorchBackend runtime compatibility helpers."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys
import types

import pytest

from alchemix.engines import pytorch_backend

pytestmark = pytest.mark.unit


def test_ensure_onnxruntime_stub_registers_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    had_mod = "onnxruntime" in sys.modules
    orig_mod = sys.modules.pop("onnxruntime", None)
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str, package: str | None = None) -> object:
        if name == "onnxruntime" and name not in sys.modules:
            return None
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
    try:
        pytorch_backend._ensure_onnxruntime_stub()

        stub = sys.modules.get("onnxruntime")
        assert stub is not None
        assert stub.__spec__ is not None
        assert stub.__alchemix_stub__ is True
        assert stub.preload_dlls() is None
        assert stub.preload_dlls("cuda", directory="C:/fake") is None
        assert stub.get_available_providers() == []
        assert importlib.util.find_spec("onnxruntime") is not None
    finally:
        sys.modules.pop("onnxruntime", None)
        if had_mod and orig_mod is not None:
            sys.modules["onnxruntime"] = orig_mod


def test_ensure_onnxruntime_stub_preserves_existing_sys_module(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sentinel = types.ModuleType("onnxruntime")
    sentinel.marker = "real-module"  # type: ignore[attr-defined]
    had_mod = "onnxruntime" in sys.modules
    orig_mod = sys.modules.get("onnxruntime")
    sys.modules["onnxruntime"] = sentinel

    def fail_find_spec(_name: str, _package: str | None = None) -> object:
        raise AssertionError("find_spec must not be called when onnxruntime is already loaded")

    monkeypatch.setattr(importlib.util, "find_spec", fail_find_spec)
    try:
        pytorch_backend._ensure_onnxruntime_stub()

        assert sys.modules.get("onnxruntime") is sentinel
        assert not hasattr(sys.modules["onnxruntime"], "__alchemix_stub__")
    finally:
        if had_mod and orig_mod is not None:
            sys.modules["onnxruntime"] = orig_mod
        else:
            sys.modules.pop("onnxruntime", None)


def test_ensure_onnxruntime_stub_skips_when_spec_exists(monkeypatch: pytest.MonkeyPatch) -> None:
    had_mod = "onnxruntime" in sys.modules
    orig_mod = sys.modules.pop("onnxruntime", None)
    fake_spec = importlib.machinery.ModuleSpec("onnxruntime", loader=None)
    monkeypatch.setattr(importlib.util, "find_spec", lambda _name, _package=None: fake_spec)
    try:
        pytorch_backend._ensure_onnxruntime_stub()

        assert "onnxruntime" not in sys.modules
    finally:
        sys.modules.pop("onnxruntime", None)
        if had_mod and orig_mod is not None:
            sys.modules["onnxruntime"] = orig_mod
