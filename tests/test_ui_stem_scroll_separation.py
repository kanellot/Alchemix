"""Contract tests for E02.3 (B03): scrollable stem list separation & divider."""

from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "theme-bg2.css"
MAIN_WORKSPACE = REPO_ROOT / "frontend" / "src" / "ui" / "MainWorkspace.ts"


def _extract_css_block(css_text: str, selector: str) -> str | None:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE)
    match = pattern.search(css_text)
    return match.group(1) if match else None


class TestStemScrollSeparation(unittest.TestCase):
    def setUp(self) -> None:
        self.css = THEME_CSS.read_text(encoding="utf-8")
        self.workspace = MAIN_WORKSPACE.read_text(encoding="utf-8")

    def test_scrollable_stem_list_padding_and_divider(self) -> None:
        block = _extract_css_block(self.css, ".bg2-stem-list.is-scrollable")
        self.assertIsNotNone(block, "Missing .bg2-stem-list.is-scrollable rule")
        self.assertIn("padding: 4px 10px 6px 4px;", block or "")
        self.assertIn("border-bottom:", block or "")
        self.assertIn("box-shadow:", block or "")
        self.assertIn("overflow-y: auto;", block or "")

    def test_adjacent_transport_row_gap_isolated(self) -> None:
        adj_block = _extract_css_block(
            self.css, ".bg2-stem-list.is-scrollable + .bg2-transport-row"
        )
        self.assertIsNotNone(
            adj_block, "Missing .bg2-stem-list.is-scrollable + .bg2-transport-row rule"
        )
        self.assertIn("margin-top: 20px;", adj_block or "")

        base_block = _extract_css_block(self.css, ".bg2-transport-row")
        self.assertIsNotNone(base_block)
        self.assertNotIn("margin-top: 20px;", base_block or "")

    def test_transport_row_immediately_follows_stem_list_in_results_panel(self) -> None:
        self.assertIn('bg2-stem-list ${result.tracks.length >= 6 ? "is-scrollable" : ""}', self.workspace)
        self.assertRegex(
            self.workspace,
            r"\$\{tracksHtml\}\s*<div class=\"bg2-transport-row\">",
        )


if __name__ == "__main__":
    unittest.main()
