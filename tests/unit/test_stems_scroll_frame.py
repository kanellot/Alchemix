"""Contract tests for Epic E10: rigid stone surface inside scrollable stems frame."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = ROOT / "frontend" / "src"


def _extract_css_block(css: str, selector: str) -> str:
    pattern = re.escape(selector) + r"\s*\{([^}]*)\}"
    match = re.search(pattern, css)
    if not match:
        raise AssertionError(f"Could not locate CSS rule for `{selector}`")
    return match.group(1)


class TestStemsScrollFrameContracts(unittest.TestCase):
    """Verify MainWorkspace, stoneWebGL, and theme-bg2.css contracts for E10."""

    def test_main_workspace_wraps_only_six_plus_stems_in_scroll_frame(self) -> None:
        src = (FRONTEND_SRC / "ui" / "MainWorkspace.ts").read_text(encoding="utf-8")

        match = re.search(
            r"tracksHtml\s*=\s*result\.tracks\.length\s*>=\s*6\s*\?(.*?):(.*?);", src, re.S
        )
        self.assertIsNotNone(match, "Expected conditional branch for result.tracks.length >= 6")
        scrollable_branch, flat_branch = match.group(1), match.group(2)

        for token in (
            "bg2-stone-recessed bg2-stem-scroll-frame",
            "bg2-stem-list is-scrollable",
            "bg2-stem-scroll-inner",
            "data-stem-stone-surface",
            "${rowsHtml}",
        ):
            self.assertIn(token, scrollable_branch)

        self.assertIn("bg2-stem-list", flat_branch)
        self.assertNotIn("bg2-stem-scroll-frame", flat_branch)
        self.assertNotIn("data-stem-stone-surface", flat_branch)
        self.assertNotIn("is-scrollable", flat_branch)

    def test_stone_webgl_manages_scoped_stem_surfaces_without_double_draw_or_raf(self) -> None:
        src = (FRONTEND_SRC / "graphics" / "stoneWebGL.ts").read_text(encoding="utf-8")

        # Zero requestAnimationFrame calls (pure compositor scrolling, 0% idle GPU)
        self.assertIsNone(
            re.search(r"\brequestAnimationFrame\s*\(", src),
            "stoneWebGL.ts must not call requestAnimationFrame(",
        )

        # Excludes descendants of [data-stem-stone-surface] from mainSurface
        self.assertIn(
            'const isScopedSurface = rootEl.hasAttribute("data-stem-stone-surface");', src
        )
        self.assertIn('const closestSub = el.closest("[data-stem-stone-surface]");', src)
        self.assertIn("return isScopedSurface ? closestSub === rootEl : !closestSub;", src)

        # Lifecycle methods dispose/sync/render stemSurfaces cleanly
        self.assertIn("private stemSurfaces: StoneSurfaceHandle[] = [];", src)
        for method_name in ("mountShell", "syncMainView", "destroy"):
            method_match = re.search(
                rf"public\s+{method_name}\s*\([^)]*\)\s*:\s*void\s*\{{(.*?)\n  \}}",
                src,
                re.S,
            )
            self.assertIsNotNone(method_match, f"Missing method {method_name}")
            self.assertIn("this.disposeStemSurfaces()", method_match.group(1))

        sync_match = re.search(
            r"public\s+syncMainView\s*\([^)]*\)\s*:\s*void\s*\{(.*?)\n  \}",
            src,
            re.S,
        )
        self.assertIsNotNone(sync_match)
        self.assertIn(
            'querySelectorAll<HTMLElement>("[data-stem-stone-surface]")', sync_match.group(1)
        )
        self.assertIn("createStoneSurface(el, false,", sync_match.group(1))

        render_match = re.search(
            r"public\s+requestRender\s*\([^)]*\)\s*:\s*void\s*\{(.*?)\n  \}",
            src,
            re.S,
        )
        self.assertIsNotNone(render_match)
        self.assertIn("for (const s of this.stemSurfaces)", render_match.group(1))

    def test_theme_css_scroll_frame_inner_fallback_and_no_duplicate_scrollbar(self) -> None:
        css = (FRONTEND_SRC / "styles" / "theme-bg2.css").read_text(encoding="utf-8")

        frame = _extract_css_block(css, ".bg2-stem-scroll-frame")
        self.assertIn("overflow: hidden", frame)

        inner = _extract_css_block(css, ".bg2-stem-scroll-inner")
        self.assertIn("position: relative", inner)
        self.assertIn("isolation: isolate", inner)

        fallback_inner = _extract_css_block(css, "html.bg2-webgl-fallback .bg2-stem-scroll-inner")
        self.assertIn("background:", fallback_inner)
        self.assertIn("border:", fallback_inner)

        # No duplicate scrollbar rules inside .bg2-stem-list.is-scrollable (E07)
        scrollable = _extract_css_block(css, ".bg2-stem-list.is-scrollable")
        self.assertNotIn("scrollbar-width", scrollable)
        self.assertNotIn("scrollbar-color", scrollable)
        self.assertNotIn(".bg2-stem-list.is-scrollable::-webkit-scrollbar", css)


if __name__ == "__main__":
    unittest.main()
