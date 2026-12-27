"""Unit tests for E22: multi-OS cauldron app icon assets and native runtime hooks."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
SCRIPTS_DIR = ROOT / "scripts"
for path in (SRC_DIR, SCRIPTS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import build_local  # noqa: E402
from alchemix import app_icon  # noqa: E402

ASSETS_DIR = SRC_DIR / "alchemix" / "assets"


class TestAppIconAssets(unittest.TestCase):
    """Verify bundled static PNG, ICO, and ICNS cauldron icon assets and release inclusion."""

    def test_png_magic_and_dimensions(self) -> None:
        png_path = ASSETS_DIR / "alchemix.png"
        self.assertTrue(png_path.is_file(), f"Missing {png_path}")
        data = png_path.read_bytes()
        self.assertGreater(len(data), 24)
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))

        ihdr_len, ihdr_type = struct.unpack(">I4s", data[8:16])
        self.assertEqual(ihdr_type, b"IHDR")
        self.assertEqual(ihdr_len, 13)
        width, height = struct.unpack(">II", data[16:24])
        self.assertEqual((width, height), (512, 512))

    def test_png_corners_are_transparent(self) -> None:
        png_path = ASSETS_DIR / "alchemix.png"
        data = png_path.read_bytes()
        pos = 8
        width = height = bit_depth = color_type = 0
        idat_parts: list[bytes] = []
        while pos + 8 <= len(data):
            chunk_len, chunk_type = struct.unpack(">I4s", data[pos : pos + 8])
            chunk_data = data[pos + 8 : pos + 8 + chunk_len]
            if chunk_type == b"IHDR":
                width, height, bit_depth, color_type, _comp, _filt, interlace = struct.unpack(
                    ">IIBBBBB", chunk_data
                )
                self.assertEqual(bit_depth, 8)
                self.assertEqual(color_type, 6, "Expected RGBA PNG (color_type=6)")
                self.assertEqual(interlace, 0, "Expected non-interlaced PNG")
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
            if filt == 1:  # Sub
                for i in range(bpp, stride):
                    row[i] = (row[i] + row[i - bpp]) & 0xFF
            elif filt == 2:  # Up
                for i in range(stride):
                    row[i] = (row[i] + prev[i]) & 0xFF
            elif filt == 3:  # Average
                for i in range(stride):
                    left = row[i - bpp] if i >= bpp else 0
                    row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
            elif filt == 4:  # Paeth
                for i in range(stride):
                    a = row[i - bpp] if i >= bpp else 0
                    b = prev[i]
                    c = prev[i - bpp] if i >= bpp else 0
                    p = a + b - c
                    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                    pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                    row[i] = (row[i] + pr) & 0xFF
            elif filt != 0:
                self.fail(f"Unsupported PNG filter type: {filt}")
            rows.append(row)

        corners = {
            "TL": rows[0][3],
            "TR": rows[0][(width - 1) * bpp + 3],
            "BL": rows[height - 1][3],
            "BR": rows[height - 1][(width - 1) * bpp + 3],
        }
        for name, alpha in corners.items():
            self.assertEqual(alpha, 0, f"Corner {name} alpha is {alpha}, expected 0")

    def test_ico_header_and_embedded_sizes(self) -> None:
        ico_path = ASSETS_DIR / "alchemix.ico"
        self.assertTrue(ico_path.is_file(), f"Missing {ico_path}")
        data = ico_path.read_bytes()
        self.assertGreater(len(data), 6)

        reserved, ico_type, count = struct.unpack("<HHH", data[:6])
        self.assertEqual(reserved, 0)
        self.assertEqual(ico_type, 1)
        self.assertGreaterEqual(count, 5)
        self.assertGreaterEqual(len(data), 6 + 16 * count)

        sizes: set[tuple[int, int]] = set()
        for idx in range(count):
            offset = 6 + idx * 16
            raw_w, raw_h = struct.unpack("<BB", data[offset : offset + 2])
            width = 256 if raw_w == 0 else raw_w
            height = 256 if raw_h == 0 else raw_h
            sizes.add((width, height))

        for expected in ((16, 16), (32, 32), (48, 48), (256, 256)):
            self.assertIn(expected, sizes, f"ICO missing size {expected}; found {sorted(sizes)}")

    def test_icns_magic_length_and_chunks(self) -> None:
        icns_path = ASSETS_DIR / "alchemix.icns"
        self.assertTrue(icns_path.is_file(), f"Missing {icns_path}")
        data = icns_path.read_bytes()
        self.assertGreater(len(data), 8)

        magic, total_len = struct.unpack(">4sI", data[:8])
        self.assertEqual(magic, b"icns")
        self.assertEqual(total_len, len(data))

        chunk_types: set[bytes] = set()
        pos = 8
        while pos + 8 <= len(data):
            chunk_type, chunk_len = struct.unpack(">4sI", data[pos : pos + 8])
            self.assertGreaterEqual(chunk_len, 8, f"Invalid ICNS chunk length for {chunk_type!r}")
            chunk_types.add(chunk_type)
            pos += chunk_len
        self.assertEqual(pos, len(data))

        for expected_chunk in (b"icp4", b"icp5", b"ic07", b"ic08", b"ic09", b"ic10"):
            self.assertIn(expected_chunk, chunk_types)

    def test_build_local_includes_all_icon_assets(self) -> None:
        rel_paths = {rel for _, rel in build_local.collect_release_files(ROOT)}
        for name in ("alchemix.png", "alchemix.ico", "alchemix.icns"):
            self.assertIn(f"src/alchemix/assets/{name}", rel_paths)


class TestAppIconHelpers(unittest.TestCase):
    """Verify cross-platform icon resolution, OS hooks, and webview.start kwargs builder."""

    def test_resolve_app_icon_path_per_platform(self) -> None:
        self.assertEqual(app_icon.resolve_app_icon_path("win32").name, "alchemix.ico")  # type: ignore[union-attr]
        self.assertEqual(app_icon.resolve_app_icon_path("darwin").name, "alchemix.icns")  # type: ignore[union-attr]
        self.assertEqual(app_icon.resolve_app_icon_path("linux").name, "alchemix.png")  # type: ignore[union-attr]

    def test_resolve_app_icon_path_meipass_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_root = Path(tmp)
            fake_module = fake_root / "pkg" / "app_icon.py"
            fake_module.parent.mkdir(parents=True)
            fake_module.write_text("", encoding="utf-8")

            meipass_icon = fake_root / "meipass" / "src" / "alchemix" / "assets" / "alchemix.ico"
            meipass_icon.parent.mkdir(parents=True)
            meipass_icon.write_bytes(b"ico")

            with (
                mock.patch.object(app_icon, "__file__", str(fake_module)),
                mock.patch.object(sys, "_MEIPASS", str(fake_root / "meipass"), create=True),
            ):
                resolved = app_icon.resolve_app_icon_path("win32")
            self.assertEqual(resolved, meipass_icon)

    def test_set_windows_app_user_model_id_success_and_guards(self) -> None:
        shell32 = SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=mock.Mock(return_value=0))
        fake_windll = SimpleNamespace(shell32=shell32)

        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(app_icon.ctypes, "windll", fake_windll, create=True),
        ):
            self.assertTrue(app_icon.set_windows_app_user_model_id())
            shell32.SetCurrentProcessExplicitAppUserModelID.assert_called_once_with(
                app_icon.APP_USER_MODEL_ID
            )

        with mock.patch.object(sys, "platform", "linux"):
            self.assertFalse(app_icon.set_windows_app_user_model_id())

        failing_shell32 = SimpleNamespace(
            SetCurrentProcessExplicitAppUserModelID=mock.Mock(side_effect=OSError("boom"))
        )
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(
                app_icon.ctypes, "windll", SimpleNamespace(shell32=failing_shell32), create=True
            ),
        ):
            self.assertFalse(app_icon.set_windows_app_user_model_id())

    def test_apply_windows_window_icon_sets_small_and_big_and_handles_invalid_inputs(self) -> None:
        ico_path = ASSETS_DIR / "alchemix.ico"
        user32 = SimpleNamespace(
            GetSystemMetrics=mock.Mock(side_effect=[16, 16, 32, 32]),
            LoadImageW=mock.Mock(side_effect=[101, 202]),
            SendMessageW=mock.Mock(return_value=None),
        )
        fake_windll = SimpleNamespace(user32=user32)

        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(app_icon.ctypes, "windll", fake_windll, create=True),
            mock.patch.object(app_icon, "_LOADED_ICON_HANDLES", []),
        ):
            self.assertTrue(app_icon.apply_windows_window_icon(12345, ico_path))
            self.assertEqual(user32.SendMessageW.call_count, 2)
            sent_wparams = [call.args[2] for call in user32.SendMessageW.call_args_list]
            self.assertEqual(sent_wparams, [0, 1])  # ICON_SMALL, ICON_BIG
            self.assertEqual(app_icon._LOADED_ICON_HANDLES, [101, 202])

            self.assertFalse(app_icon.apply_windows_window_icon(0, ico_path))
            self.assertFalse(app_icon.apply_windows_window_icon(12345, Path("missing.ico")))

    def test_apply_windows_window_icon_rejects_negative_hwnd(self) -> None:
        ico_path = ASSETS_DIR / "alchemix.ico"
        user32 = SimpleNamespace(
            GetSystemMetrics=mock.Mock(return_value=16),
            LoadImageW=mock.Mock(return_value=101),
            SendMessageW=mock.Mock(return_value=None),
        )
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(
                app_icon.ctypes, "windll", SimpleNamespace(user32=user32), create=True
            ),
            mock.patch.object(app_icon, "_LOADED_ICON_HANDLES", []),
        ):
            self.assertFalse(app_icon.apply_windows_window_icon(-1, ico_path))
            user32.SendMessageW.assert_not_called()

    def test_build_webview_start_kwargs(self) -> None:
        ico_path = ASSETS_DIR / "alchemix.ico"

        def start_with_icon(debug: bool = False, icon: str | None = None) -> None:
            del debug, icon

        def start_without_icon(debug: bool = False) -> None:
            del debug

        self.assertEqual(
            app_icon.build_webview_start_kwargs("http://127.0.0.1:5173", ico_path, start_with_icon),
            {"debug": True, "icon": str(ico_path)},
        )
        self.assertEqual(
            app_icon.build_webview_start_kwargs(None, ico_path, start_with_icon),
            {"debug": False, "icon": str(ico_path)},
        )
        self.assertEqual(
            app_icon.build_webview_start_kwargs(None, ico_path, start_without_icon),
            {"debug": False},
        )
        self.assertEqual(
            app_icon.build_webview_start_kwargs(
                "http://127.0.0.1:5173", Path("nope.ico"), start_with_icon
            ),
            {"debug": True},
        )
        self.assertEqual(
            app_icon.build_webview_start_kwargs(None, None, start_with_icon),
            {"debug": False},
        )


class TestAppIconWiring(unittest.TestCase):
    """Static check verifying native icon hooks are wired in src/alchemix/app.py."""

    def test_app_py_calls_icon_hooks_in_correct_order(self) -> None:
        app_src = (SRC_DIR / "alchemix" / "app.py").read_text(encoding="utf-8")
        aumid_idx = app_src.index("set_windows_app_user_model_id()")
        create_win_idx = app_src.index("webview.create_window(")
        self.assertLess(
            aumid_idx,
            create_win_idx,
            "set_windows_app_user_model_id() must be called before webview.create_window(",
        )
        self.assertIn("apply_windows_window_icon(", app_src)
        self.assertIn("build_webview_start_kwargs(", app_src)


if __name__ == "__main__":
    unittest.main()
