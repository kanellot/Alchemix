"""Contract tests for Epic E09: modal visual stability during progress updates."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = ROOT / "frontend" / "src"


def _extract_update_fn(source: str) -> str:
    match = re.search(r"const update\s*=\s*\([^)]*\)\s*:\s*void\s*=>\s*\{.*?\n  \};", source, re.S)
    if not match:
        raise AssertionError("Could not locate `const update = (...): void => { ... };`")
    return match.group(0)


def _extract_css_block(css: str, selector: str) -> str:
    pattern = re.escape(selector) + r"\s*\{([^}]*)\}"
    match = re.search(pattern, css)
    if not match:
        raise AssertionError(f"Could not locate CSS rule for `{selector}`")
    return match.group(1)


class TestProgressModalDomStability(unittest.TestCase):
    """Verify DownloadProgressModal and TaskProgressModal avoid DOM churn on updates."""

    def test_download_progress_modal_guards_and_no_innerhtml_in_update(self) -> None:
        src = (FRONTEND_SRC / "ui" / "DownloadProgressModal.ts").read_text(encoding="utf-8")
        update_body = _extract_update_fn(src)

        self.assertNotIn("innerHTML", update_body)
        for guard in (
            "lastPct",
            "lastSubtitle",
            "lastStatus",
            "lastDlState",
            "lastDlText",
            "lastVerState",
            "lastCancelDisabled",
        ):
            self.assertIn(guard, update_body)

        # Guards must start uninitialized so initialState always renders
        self.assertIn("let lastPct = -1;", src)
        self.assertIn('let lastSubtitle = "";', src)
        self.assertIn('let lastStatus = "";', src)
        self.assertIn("let lastCancelDisabled: boolean | null = null;", src)
        self.assertIn("update(props.initialState);", src)

        # Fill bar only mutates style.width
        self.assertIn("fillEl.style.width = `${pct}%`;", update_body)
        self.assertNotIn("fillEl.innerHTML", src)
        self.assertNotIn("fillEl.textContent", src)

    def test_task_progress_modal_guards_and_no_innerhtml_in_update(self) -> None:
        src = (FRONTEND_SRC / "ui" / "TaskProgressModal.ts").read_text(encoding="utf-8")
        update_body = _extract_update_fn(src)

        self.assertNotIn("innerHTML", update_body)
        for guard in ("lastPct", "lastStatus", "lastStageIdx", "lastCancelDisabled"):
            self.assertIn(guard, update_body)

        # Guards must start uninitialized so initialState always renders
        self.assertIn("let lastPct = -1;", src)
        self.assertIn('let lastStatus = "";', src)
        self.assertIn("let lastStageIdx = -1;", src)
        self.assertIn("let lastCancelDisabled: boolean | null = null;", src)
        self.assertIn("update(props.initialState);", src)

        # Fill bar only mutates style.width
        self.assertIn("fillEl.style.width = `${pct}%`;", update_body)
        self.assertNotIn("fillEl.innerHTML", src)
        self.assertNotIn("fillEl.textContent", src)


class TestModalStabilityCssContracts(unittest.TestCase):
    """Verify CSS rules preventing vertical/horizontal jitter in progress modals."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.css = (FRONTEND_SRC / "styles" / "theme-bg2.css").read_text(encoding="utf-8")

    def test_dynamic_modal_text_reserves_height_and_uses_tabular_nums(self) -> None:
        block = _extract_css_block(
            self.css,
            ".bg2-modal-slab [data-subtitle],\n.bg2-modal-slab [data-status-line]",
        )
        for decl in (
            "font-variant-numeric: lining-nums tabular-nums",
            "line-height: 1.4",
            "min-height: 1.4em",
            "white-space: nowrap",
            "overflow: hidden",
            "text-overflow: ellipsis",
        ):
            self.assertIn(decl, block)

        phase_item = _extract_css_block(self.css, ".bg2-phase-item")
        for decl in (
            "font-variant-numeric: lining-nums tabular-nums",
            "line-height: 1.35",
            "min-height: 1.35em",
        ):
            self.assertIn(decl, phase_item)

    def test_phase_glyph_and_text_have_stable_geometry(self) -> None:
        glyph = _extract_css_block(self.css, ".bg2-phase-glyph")
        self.assertIn("width: 1.25em", glyph)
        self.assertIn("flex-shrink: 0", glyph)
        self.assertIn("justify-content: center", glyph)

        text = _extract_css_block(self.css, ".bg2-phase-item-text")
        self.assertIn("min-width: 0", text)
        self.assertIn("white-space: nowrap", text)
        self.assertIn("text-overflow: ellipsis", text)

        header_div = _extract_css_block(self.css, ".bg2-modal-header > div")
        self.assertIn("min-width: 0", header_div)

    def test_progress_row_pct_column_is_fixed_and_tabular(self) -> None:
        row = _extract_css_block(self.css, ".bg2-progress-row")
        self.assertIn("grid-template-columns: 1fr 80px", row)

        pct = _extract_css_block(self.css, ".bg2-progress-row [data-pct]")
        self.assertIn("font-variant-numeric: lining-nums tabular-nums", pct)


class TestGraphicsAndWsNoRerenderContracts(unittest.TestCase):
    """Verify WebGL stone slab, parchment SVGs, and WS progress handlers do not re-render."""

    def test_stone_webgl_resize_observer_and_tracked_selector(self) -> None:
        src = (FRONTEND_SRC / "graphics" / "stoneWebGL.ts").read_text(encoding="utf-8")

        tracked_match = re.search(r"const TRACKED_SELECTOR\s*=\s*\[(.*?)\]", src, re.S)
        self.assertIsNotNone(tracked_match)
        tracked = tracked_match.group(1)
        self.assertNotIn(".bg2-red-marble-fill", tracked)
        self.assertNotIn(".bg2-blue-marble-fill", tracked)

        ro_match = re.search(r"new ResizeObserver\(\(entries\)\s*=>\s*\{(.*?)\}\);", src, re.S)
        self.assertIsNotNone(ro_match)
        ro_body = ro_match.group(1)
        self.assertIn("Math.round(entry.contentRect.width)", ro_body)
        self.assertIn("Math.round(entry.contentRect.height)", ro_body)
        self.assertIn("if (rw !== prevObsW || rh !== prevObsH)", ro_body)
        self.assertNotIn("MutationObserver", src)

    def test_svg_renderer_skips_hydrated_parchment_and_marble_nodes(self) -> None:
        src = (FRONTEND_SRC / "graphics" / "svgRenderer.ts").read_text(encoding="utf-8")
        self.assertIn('if (card.querySelector(".bg2-parchment-bg")) return;', src)
        self.assertIn('if (el.querySelector("svg")) return;', src)

    def test_main_ts_progress_handlers_do_not_call_sync_modal_graphics(self) -> None:
        src = (FRONTEND_SRC / "main.ts").read_text(encoding="utf-8")

        for event_name in ("job.progress", "download.progress"):
            match = re.search(
                rf'if \(event\.type === "{re.escape(event_name)}"\)\s*\{{(.*?)return;\s*\}}',
                src,
                re.S,
            )
            self.assertIsNotNone(match, f"Missing handler for {event_name}")
            self.assertNotIn("syncModalGraphics", match.group(1))


if __name__ == "__main__":
    unittest.main()
