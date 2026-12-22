"""Contract tests for E02.2 (B02): WebGL scroll sync & Pass 2 scissor clipping."""

from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
STONE_WEBGL = REPO_ROOT / "frontend" / "src" / "graphics" / "stoneWebGL.ts"


class TestWebGLScrollSync(unittest.TestCase):
    def setUp(self) -> None:
        self.src = STONE_WEBGL.read_text(encoding="utf-8")

    def test_scroll_container_detection_and_caching(self) -> None:
        self.assertIn("function isScrollContainer(", self.src)
        self.assertIn("function getScrollableAncestors(", self.src)
        for token in ('"auto"', '"scroll"', '"overlay"'):
            self.assertIn(token, self.src)
        self.assertIn("elemClipAncestors", self.src)
        self.assertIn("scrollContainers", self.src)
        self.assertIn("scrollContainers.clear()", self.src)
        self.assertIn("getScrollableAncestors(el, rootEl)", self.src)

    def test_pass2_scissor_clipping_and_cleanup(self) -> None:
        # Base slab disables scissor before loop.
        base_slab_idx = self.src.index("// Base slab.")
        loop_idx = self.src.index("for (const el of trackedElements)")
        after_loop_idx = self.src.index("// Pass 3:")

        base_slab_section = self.src[base_slab_idx:loop_idx]
        loop_section = self.src[loop_idx:after_loop_idx]

        self.assertIn("gl.disable(gl.SCISSOR_TEST);", base_slab_section)
        self.assertIn("gl.enable(gl.SCISSOR_TEST);", loop_section)
        self.assertIn("gl.scissor(sx, pxH - syBot, sw, sh);", loop_section)
        self.assertIn("gl.disable(gl.SCISSOR_TEST);", loop_section)
        # Ensure Pass 3 is preceded by unconditional disable when scissorEnabled is true.
        self.assertRegex(
            loop_section,
            r"if\s*\(scissorEnabled\)\s*\{\s*gl\.disable\(gl\.SCISSOR_TEST\);\s*\}\s*$",
        )

    def test_event_driven_scroll_listener_and_destroy_cleanup(self) -> None:
        self.assertIn(
            'rootEl.addEventListener("scroll", onScroll, { capture: true, passive: true });',
            self.src,
        )
        self.assertIn("scheduleScrollRender", self.src)
        self.assertIn("if (destroyed || scrollRafId !== null) return;", self.src)
        self.assertIn("window.requestAnimationFrame(", self.src)
        self.assertIn(
            'rootEl.removeEventListener("scroll", onScroll, { capture: true });',
            self.src,
        )
        self.assertIn("window.cancelAnimationFrame(scrollRafId);", self.src)
        # No continuous rAF loop inside the callback.
        raf_block = re.search(
            r"const scheduleScrollRender\s*=\s*\(\):\s*void\s*=>\s*\{(.*?)\n  \};",
            self.src,
            re.DOTALL,
        )
        self.assertIsNotNone(raf_block)
        self.assertEqual((raf_block or "").group(1).count("requestAnimationFrame"), 1)


if __name__ == "__main__":
    unittest.main()
