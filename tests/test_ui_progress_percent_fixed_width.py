"""Contract tests for fixed-width progress percentage readout in progress modals."""

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "theme-bg2.css"
UI_DIR = REPO_ROOT / "frontend" / "src" / "ui"


def _extract_css_block(css_text: str, selector: str) -> str | None:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE)
    match = pattern.search(css_text)
    return match.group(1) if match else None


class _ProgressPctNestingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._stack: list[tuple[str, set[str]]] = []
        self.pct_inside_progress_row = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if "data-pct" in attr_map and any(
            "bg2-progress-row" in parent_classes for _, parent_classes in self._stack
        ):
            self.pct_inside_progress_row = True
        self._stack.append((tag, classes))

    def handle_endtag(self, tag: str) -> None:
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag:
                del self._stack[idx:]
                break


class TestProgressPercentFixedWidth(unittest.TestCase):
    def setUp(self) -> None:
        self.css = THEME_CSS.read_text(encoding="utf-8")

    def test_progress_row_uses_fixed_80px_percentage_track(self) -> None:
        block = _extract_css_block(self.css, ".bg2-progress-row")
        self.assertIsNotNone(block, "Missing CSS rule: .bg2-progress-row")
        self.assertRegex(block or "", r"grid-template-columns:\s*1fr\s+80px\s*;")
        self.assertNotRegex(block or "", r"grid-template-columns:[^;]*\bauto\b")

    def test_progress_row_pct_box_centering_and_tabular_nums(self) -> None:
        selector = ".bg2-progress-row [data-pct]"
        block = _extract_css_block(self.css, selector)
        self.assertIsNotNone(block, f"Missing CSS rule: {selector}")
        self.assertRegex(block or "", r"width:\s*100%\s*;")
        self.assertRegex(block or "", r"justify-content:\s*center\s*;")
        self.assertRegex(block or "", r"text-align:\s*center\s*;")
        self.assertRegex(
            block or "", r"font-variant-numeric:[^;]*\btabular-nums\b[^;]*;"
        )

    def test_progress_modals_render_pct_inside_progress_row(self) -> None:
        for filename in ("TaskProgressModal.ts", "DownloadProgressModal.ts"):
            source = (UI_DIR / filename).read_text(encoding="utf-8")
            with self.subTest(modal=filename):
                match = re.search(r"backdrop\.innerHTML\s*=\s*`([\s\S]*?)`;", source)
                self.assertIsNotNone(
                    match, f"Expected backdrop.innerHTML template in {filename}"
                )
                parser = _ProgressPctNestingParser()
                parser.feed(match.group(1) if match else "")
                parser.close()
                self.assertTrue(
                    parser.pct_inside_progress_row,
                    f"Expected [data-pct] inside .bg2-progress-row in {filename}",
                )


if __name__ == "__main__":
    unittest.main()
