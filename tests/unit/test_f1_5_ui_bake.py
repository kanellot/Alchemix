"""Unit tests for microlote F1.5: UI bake pipeline, i18n contracts, and frontend guards."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import bake_ui_assets  # noqa: E402


def _flatten_keys(node: dict[str, Any], prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for key, value in node.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            keys.update(_flatten_keys(value, full))
        else:
            keys.add(full)
    return keys


class TestBakePipeline(unittest.TestCase):
    """Verify scripts/bake_ui_assets.py hash checking and SVG icon export."""

    def test_check_cli_exits_zero_for_current_repo(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "bake_ui_assets.py"), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        self.assertIn("OK:", result.stdout)

    def test_staleness_detection_on_modified_ui_graphics_copy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            tmp_graphics = tmp_root / "ui_graphics"
            shutil.copytree(ROOT / "ui_graphics", tmp_graphics)
            tmp_manifest = tmp_root / "bake_manifest.json"
            shutil.copyfile(
                ROOT / "frontend" / "public" / "assets" / "ui" / "bake_manifest.json",
                tmp_manifest,
            )

            # Unmodified copy matches recorded hash.
            orig_hash, _ = bake_ui_assets.compute_ui_graphics_hash(tmp_graphics)
            with (
                mock.patch.object(bake_ui_assets, "MANIFEST_PATH", tmp_manifest),
                mock.patch.object(
                    bake_ui_assets,
                    "compute_ui_graphics_hash",
                    return_value=(orig_hash, []),
                ),
            ):
                self.assertEqual(bake_ui_assets.run_check(), 0)

            # Modify one shader file -> hash mismatch -> returns non-zero.
            target = tmp_graphics / "shaders" / "stone_rock_pass.glsl"
            target.write_text(
                target.read_text(encoding="utf-8") + "\n// stale\n",
                encoding="utf-8",
            )
            stale_hash, _ = bake_ui_assets.compute_ui_graphics_hash(tmp_graphics)
            self.assertNotEqual(stale_hash, orig_hash)
            with (
                mock.patch.object(bake_ui_assets, "MANIFEST_PATH", tmp_manifest),
                mock.patch.object(
                    bake_ui_assets,
                    "compute_ui_graphics_hash",
                    return_value=(stale_hash, []),
                ),
            ):
                self.assertNotEqual(bake_ui_assets.run_check(), 0)

    def test_export_svg_icons_produces_valid_svg_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_ui_dir = Path(tmp)
            out_dir = out_ui_dir / "icons"
            with mock.patch.object(bake_ui_assets, "OUTPUT_UI_DIR", out_ui_dir):
                exported = bake_ui_assets.export_svg_icons(
                    icons_js=ROOT / "ui_graphics" / "svg_generators" / "icons.js",
                    icons_dir=out_dir,
                )
            self.assertGreaterEqual(len(exported), 10)
            for svg_file in out_dir.glob("*.svg"):
                text = svg_file.read_text(encoding="utf-8").strip()
                self.assertTrue(text.startswith("<svg"), f"{svg_file.name} missing <svg opening")
                self.assertTrue(text.endswith("</svg>"), f"{svg_file.name} missing </svg> closing")
                self.assertNotIn("${SVG_NS}", text)

        # Also confirm the baked repo icons directory is populated with valid SVGs.
        repo_icons = list((ROOT / "frontend" / "public" / "assets" / "ui" / "icons").glob("*.svg"))
        self.assertGreaterEqual(len(repo_icons), 10)


class TestI18nContracts(unittest.TestCase):
    """Verify tri-lingual JSON parity, CAT | ES | EN order, default es, and key copy."""

    @classmethod
    def setUpClass(cls) -> None:
        i18n_dir = ROOT / "frontend" / "src" / "i18n"
        cls.dicts: dict[str, dict[str, Any]] = {}
        for lang in ("cat", "es", "en"):
            cls.dicts[lang] = json.loads((i18n_dir / f"{lang}.json").read_text(encoding="utf-8"))
        cls.index_ts = (i18n_dir / "index.ts").read_text(encoding="utf-8")

    def test_hundred_percent_key_parity(self) -> None:
        cat_keys = _flatten_keys(self.dicts["cat"])
        es_keys = _flatten_keys(self.dicts["es"])
        en_keys = _flatten_keys(self.dicts["en"])
        self.assertEqual(cat_keys, es_keys)
        self.assertEqual(es_keys, en_keys)
        self.assertGreater(len(es_keys), 100)

    def test_mandatory_language_order_and_default_es(self) -> None:
        self.assertIn('DEFAULT_LANGUAGE: LanguageCode = "es"', self.index_ts)
        self.assertIn(
            'LANGUAGE_ORDER: readonly LanguageCode[] = ["cat", "es", "en"]', self.index_ts
        )

    def test_primary_action_labels_and_url_sha_error_keys(self) -> None:
        self.assertEqual(self.dicts["cat"]["workspace"]["primaryAction"], "✦ FOT-LI")
        self.assertEqual(self.dicts["es"]["workspace"]["primaryAction"], "✦ DALE VA")
        self.assertEqual(self.dicts["en"]["workspace"]["primaryAction"], "✦ JUST DO IT")

        for lang in ("cat", "es", "en"):
            errors = self.dicts[lang]["errors"]
            for key in ("asset_unreachable", "checksum_mismatch"):
                self.assertIn(key, errors)
                self.assertTrue(errors[key]["title"].strip())
                self.assertTrue(errors[key]["body"].strip())


class TestFrontendArchitectureContracts(unittest.TestCase):
    """Verify package dependencies, offline fonts, vector+WebGL engine, naming, and stopAll()."""

    def test_package_json_uses_wavesurfer_core_only(self) -> None:
        pkg = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
        deps = pkg.get("dependencies", {})
        dev_deps = pkg.get("devDependencies", {})
        self.assertIn("wavesurfer.js", deps)
        self.assertNotIn("wavesurfer-multitrack", deps)
        self.assertNotIn("wavesurfer-multitrack", dev_deps)

    def test_vector_svg_and_event_driven_webgl_contract(self) -> None:
        ui_assets_dir = ROOT / "frontend" / "public" / "assets" / "ui"
        raster_files = [
            p
            for p in ui_assets_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in {".png", ".webp"}
        ]
        self.assertEqual(
            raster_files,
            [],
            f"Unexpected static raster assets in {ui_assets_dir}: {raster_files}",
        )

        manifest_path = ui_assets_dir / "bake_manifest.json"
        self.assertTrue(manifest_path.is_file(), "Missing bake_manifest.json")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("bake_mode"), "vector_svg_and_webgl")

        svg_icons = sorted((ui_assets_dir / "icons").glob("*.svg"))
        self.assertGreaterEqual(len(svg_icons), 10)
        for svg_file in svg_icons:
            text = svg_file.read_text(encoding="utf-8").strip()
            self.assertTrue(text.startswith("<svg"), f"{svg_file.name} missing <svg opening")
            self.assertTrue(text.endswith("</svg>"), f"{svg_file.name} missing </svg> closing")
            self.assertNotIn("${SVG_NS}", text)

        src_dir = ROOT / "frontend" / "src"
        stone_webgl = src_dir / "graphics" / "stoneWebGL.ts"
        self.assertTrue(stone_webgl.is_file(), "Missing frontend/src/graphics/stoneWebGL.ts")
        stone_text = stone_webgl.read_text(encoding="utf-8")
        for shader in (
            "ui_graphics/shaders/stone_rock_pass.glsl",
            "ui_graphics/shaders/stone_sculpt_pass.glsl",
            "ui_graphics/shaders/stone_lighting_pass.glsl",
        ):
            self.assertIn(shader, stone_text, f"stoneWebGL.ts missing import for {shader}")
        self.assertIsNone(
            re.search(r"\brequestAnimationFrame\s*\(", stone_text),
            "stoneWebGL.ts must have ZERO requestAnimationFrame() calls (0% idle GPU)",
        )
        self.assertIn("bg2-webgl-fallback", stone_text)

        svg_renderer = src_dir / "graphics" / "svgRenderer.ts"
        self.assertTrue(svg_renderer.is_file(), "Missing frontend/src/graphics/svgRenderer.ts")
        svg_text = svg_renderer.read_text(encoding="utf-8")
        self.assertIn("export function injectGlobalSVGDefs", svg_text)
        self.assertIn("bg2-ink-bleed", svg_text)
        self.assertIn("export function buildParchmentSVG", svg_text)
        self.assertIn("export function buildMarbleSVG", svg_text)

        theme_css = (src_dir / "styles" / "theme-bg2.css").read_text(encoding="utf-8")
        self.assertIsNone(
            re.search(r"\.(?:png|webp)\b", theme_css, flags=re.IGNORECASE),
            "theme-bg2.css must contain ZERO .png/.webp raster tile references",
        )

        fonts_css = (src_dir / "styles" / "fonts.css").read_text(encoding="utf-8")
        self.assertNotIn("http://", fonts_css)
        self.assertNotIn("https://", fonts_css)
        self.assertNotIn("fonts.googleapis.com", fonts_css)
        self.assertIn("UncialAntiqua", fonts_css)
        self.assertIn("Almendra", fonts_css)

    def test_zero_baldur_references_across_repo(self) -> None:
        scan_dirs = (
            ROOT / "src",
            ROOT / "launcher",
            ROOT / "frontend" / "src",
            ROOT / "scripts",
            ROOT / "spec",
            ROOT / "docs",
        )
        offenders: list[str] = []
        for base in scan_dirs:
            if not base.exists():
                continue
            for file_path in base.rglob("*"):
                if not file_path.is_file():
                    continue
                try:
                    content = file_path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                if "baldur" in content.lower():
                    rel = file_path.relative_to(ROOT)
                    offenders.append(str(rel))
        self.assertEqual(
            offenders,
            [],
            f"Found case-insensitive 'baldur' references in: {offenders}",
        )

    def test_all_nine_ui_components_exist_call_stop_all_and_mode_manager_rules(self) -> None:
        ui_dir = ROOT / "frontend" / "src" / "ui"
        expected_components = (
            "TopBar.ts",
            "MainWorkspace.ts",
            "OnboardingWizard.ts",
            "ExtractTaskModal.ts",
            "TaskProgressModal.ts",
            "ModeManagerView.ts",
            "SettingsModal.ts",
            "ErrorModal.ts",
            "DownloadProgressModal.ts",
        )
        for filename in expected_components:
            comp_path = ui_dir / filename
            self.assertTrue(comp_path.is_file(), f"Missing UI component: {filename}")
            text = comp_path.read_text(encoding="utf-8")
            self.assertIn("stopAll", text, f"{filename} must invoke coordinator.stopAll()")

        mode_mgr_src = (ui_dir / "ModeManagerView.ts").read_text(encoding="utf-8")
        self.assertNotIn("keep_previous_modes", mode_mgr_src)


if __name__ == "__main__":
    unittest.main()
