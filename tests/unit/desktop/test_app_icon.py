"""Unit tests for bundled application icon assets and native OS icon hooks."""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from scripts import build_local

from alchemix.desktop import app_icon


def _assets_dir(repo_root: Path) -> Path:
    return repo_root / "src" / "alchemix" / "assets"


@pytest.mark.unit
def test_png_asset_magic_and_dimensions(repo_root: Path) -> None:
    png_path = _assets_dir(repo_root) / "alchemix.png"
    assert png_path.is_file()

    data = png_path.read_bytes()
    assert len(data) > 24
    assert data.startswith(b"\x89PNG\r\n\x1a\n")

    ihdr_len, ihdr_type = struct.unpack(">I4s", data[8:16])
    width, height = struct.unpack(">II", data[16:24])
    assert ihdr_type == b"IHDR"
    assert ihdr_len == 13
    assert (width, height) == (512, 512)


@pytest.mark.unit
def test_png_asset_corners_are_transparent(repo_root: Path) -> None:
    data = (_assets_dir(repo_root) / "alchemix.png").read_bytes()
    pos = 8
    width = height = 0
    idat_parts: list[bytes] = []
    while pos + 8 <= len(data):
        chunk_len, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
        chunk_data = data[pos + 8 : pos + 8 + chunk_len]
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            assert bit_depth == 8
            assert color_type == 6
            assert interlace == 0
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            break
        pos += 12 + chunk_len

    raw = zlib.decompress(b"".join(idat_parts))
    bpp = 4
    stride = width * bpp
    rows: list[bytearray] = []
    offset = 0
    for y in range(height):
        filt = raw[offset]
        offset += 1
        row = bytearray(raw[offset : offset + stride])
        offset += stride
        prev = rows[y - 1] if y > 0 else bytearray(stride)
        if filt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        else:
            assert filt == 0, f"Unsupported PNG filter type: {filt}"
        rows.append(row)

    corners = {
        "TL": rows[0][3],
        "TR": rows[0][(width - 1) * bpp + 3],
        "BL": rows[height - 1][3],
        "BR": rows[height - 1][(width - 1) * bpp + 3],
    }
    assert corners == {"TL": 0, "TR": 0, "BL": 0, "BR": 0}


@pytest.mark.unit
def test_ico_asset_header_and_embedded_sizes(repo_root: Path) -> None:
    ico_path = _assets_dir(repo_root) / "alchemix.ico"
    assert ico_path.is_file()

    data = ico_path.read_bytes()
    assert len(data) > 6
    reserved, ico_type, count = struct.unpack("<HHH", data[:6])
    assert reserved == 0
    assert ico_type == 1
    assert count >= 5
    assert len(data) >= 6 + 16 * count

    sizes: set[tuple[int, int]] = set()
    for idx in range(count):
        offset = 6 + idx * 16
        raw_w, raw_h = struct.unpack("<BB", data[offset : offset + 2])
        sizes.add((256 if raw_w == 0 else raw_w, 256 if raw_h == 0 else raw_h))

    assert {(16, 16), (32, 32), (48, 48), (256, 256)}.issubset(sizes)


@pytest.mark.unit
def test_icns_asset_magic_length_and_chunks(repo_root: Path) -> None:
    icns_path = _assets_dir(repo_root) / "alchemix.icns"
    assert icns_path.is_file()

    data = icns_path.read_bytes()
    assert len(data) > 8
    magic, total_len = struct.unpack(">4sI", data[:8])
    assert magic == b"icns"
    assert total_len == len(data)

    chunk_types: set[bytes] = set()
    pos = 8
    while pos + 8 <= len(data):
        chunk_type, chunk_len = struct.unpack(">4sI", data[pos : pos + 8])
        assert chunk_len >= 8
        chunk_types.add(chunk_type)
        pos += chunk_len

    assert pos == len(data)
    assert {b"icp4", b"icp5", b"ic07", b"ic08", b"ic09", b"ic10"}.issubset(chunk_types)


@pytest.mark.unit
def test_build_local_includes_all_icon_assets(repo_root: Path) -> None:
    rel_paths = {rel for _, rel in build_local.collect_release_files(repo_root)}

    for name in ("alchemix.png", "alchemix.ico", "alchemix.icns"):
        assert f"src/alchemix/assets/{name}" in rel_paths


@pytest.mark.unit
@pytest.mark.parametrize(
    ("platform_name", "expected_name"),
    [
        ("win32", "alchemix.ico"),
        ("darwin", "alchemix.icns"),
        ("linux", "alchemix.png"),
    ],
)
def test_resolve_app_icon_path_resolves_bundled_asset_for_platform(
    repo_root: Path,
    platform_name: str,
    expected_name: str,
) -> None:
    resolved = app_icon.resolve_app_icon_path(platform_name)

    assert resolved == _assets_dir(repo_root) / expected_name
    assert resolved.is_file()


@pytest.mark.unit
def test_resolve_app_icon_path_falls_back_to_meipass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_module = tmp_path / "pkg" / "desktop" / "app_icon.py"
    fake_module.parent.mkdir(parents=True)
    fake_module.write_text("", encoding="utf-8")

    meipass_dir = tmp_path / "meipass"
    meipass_icon = meipass_dir / "src" / "alchemix" / "assets" / "alchemix.ico"
    meipass_icon.parent.mkdir(parents=True)
    meipass_icon.write_bytes(b"ico")

    monkeypatch.setattr(app_icon, "__file__", str(fake_module))
    monkeypatch.setattr(sys, "_MEIPASS", str(meipass_dir), raising=False)

    resolved = app_icon.resolve_app_icon_path("win32")

    assert resolved == meipass_icon


@pytest.mark.unit
def test_resolve_app_icon_path_returns_none_when_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_module = tmp_path / "pkg" / "desktop" / "app_icon.py"
    fake_module.parent.mkdir(parents=True)
    fake_module.write_text("", encoding="utf-8")
    monkeypatch.setattr(app_icon, "__file__", str(fake_module))
    monkeypatch.delenv("PYINSTALLER_MEIPASS", raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    resolved = app_icon.resolve_app_icon_path("win32")

    assert resolved is None


@pytest.mark.unit
def test_set_windows_app_user_model_id_sets_id_on_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shell32 = SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=MagicMock(return_value=0))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(app_icon.ctypes, "windll", SimpleNamespace(shell32=shell32), raising=False)

    result = app_icon.set_windows_app_user_model_id()

    assert result is True
    shell32.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(
        app_icon.APP_USER_MODEL_ID
    )


@pytest.mark.unit
def test_set_windows_app_user_model_id_returns_false_on_non_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    assert app_icon.set_windows_app_user_model_id() is False


@pytest.mark.unit
def test_set_windows_app_user_model_id_returns_false_on_os_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shell32 = SimpleNamespace(
        SetCurrentProcessExplicitAppUserModelID=MagicMock(side_effect=OSError("boom"))
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(app_icon.ctypes, "windll", SimpleNamespace(shell32=shell32), raising=False)

    assert app_icon.set_windows_app_user_model_id() is False


@pytest.mark.unit
def test_apply_windows_window_icon_sets_small_and_big_icons(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ico_path = tmp_path / "fresh.ico"
    ico_path.write_bytes(b"ico")
    user32 = SimpleNamespace(
        GetSystemMetrics=MagicMock(side_effect=[16, 16, 32, 32]),
        LoadImageW=MagicMock(side_effect=[101, 202]),
        SendMessageW=MagicMock(return_value=None),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(app_icon.ctypes, "windll", SimpleNamespace(user32=user32), raising=False)

    applied = app_icon.apply_windows_window_icon(12345, ico_path)

    assert applied is True
    sent_wparams = [call.args[2] for call in user32.SendMessageW.call_args_list]
    assert sent_wparams == [0, 1]


@pytest.mark.unit
@pytest.mark.parametrize("hwnd", [0, -1])
def test_apply_windows_window_icon_rejects_non_positive_hwnd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    hwnd: int,
) -> None:
    ico_path = tmp_path / "valid.ico"
    ico_path.write_bytes(b"ico")
    user32 = SimpleNamespace(
        GetSystemMetrics=MagicMock(return_value=16),
        LoadImageW=MagicMock(return_value=101),
        SendMessageW=MagicMock(return_value=None),
    )
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(app_icon.ctypes, "windll", SimpleNamespace(user32=user32), raising=False)

    assert app_icon.apply_windows_window_icon(hwnd, ico_path) is False
    user32.SendMessageW.assert_not_called()


@pytest.mark.unit
def test_apply_windows_window_icon_rejects_missing_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")

    assert app_icon.apply_windows_window_icon(12345, tmp_path / "missing.ico") is False


@pytest.mark.unit
def test_apply_macos_dock_icon_returns_false_off_darwin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    icon_path = tmp_path / "alchemix.icns"
    icon_path.write_bytes(b"icns")
    monkeypatch.setattr(sys, "platform", "linux")

    assert app_icon.apply_macos_dock_icon(icon_path) is False


@pytest.mark.unit
@pytest.mark.parametrize(
    ("dev_url", "pass_real_icon", "supports_icon", "expected_icon"),
    [
        ("http://127.0.0.1:5173", True, True, True),
        (None, True, True, True),
        (None, True, False, False),
        ("http://127.0.0.1:5173", False, True, False),
    ],
    ids=["dev-with-icon", "prod-with-icon", "unsupported-sig", "missing-icon"],
)
def test_build_webview_start_kwargs(
    tmp_path: Path,
    dev_url: str | None,
    pass_real_icon: bool,
    supports_icon: bool,
    expected_icon: bool,
) -> None:
    icon_path = tmp_path / "alchemix.ico"
    if pass_real_icon:
        icon_path.write_bytes(b"ico")

    def _start_with_icon(debug: bool = False, icon: str | None = None) -> None:
        del debug, icon

    def _start_without_icon(debug: bool = False) -> None:
        del debug

    fn = _start_with_icon if supports_icon else _start_without_icon
    result = app_icon.build_webview_start_kwargs(dev_url, icon_path, fn)

    expected: dict[str, object] = {"debug": bool(dev_url)}
    if expected_icon:
        expected["icon"] = str(icon_path)
    assert result == expected


@pytest.mark.unit
def test_build_webview_start_kwargs_omits_icon_when_none() -> None:
    def _start_with_icon(debug: bool = False, icon: str | None = None) -> None:
        del debug, icon

    result = app_icon.build_webview_start_kwargs(None, None, _start_with_icon)

    assert result == {"debug": False}
