"""Contract tests for E02.1 (B01): progress modal width & static parchment padding."""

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


def _parchment_card_classes(source: str) -> list[set[str]]:
    return [
        set(match.group(1).split())
        for match in re.finditer(r'class="(bg2-parchment-card[^"]*)"', source)
    ]


class TestProgressModalsLayout(unittest.TestCase):
    def setUp(self) -> None:
        self.css = THEME_CSS.read_text(encoding="utf-8")

    def test_progress_modals_share_responsive_width(self) -> None:
        for filename in ("TaskProgressModal.ts", "DownloadProgressModal.ts"):
            source = (UI_DIR / filename).read_text(encoding="utf-8")
            with self.subTest(modal=filename):
                self.assertIn('style="width:min(740px, 94vw);"', source)
                self.assertNotIn("width:640px;", source)

    def test_static_parchment_padding_rule_exists_and_clears_edges(self) -> None:
        selector = ".bg2-parchment-card.is-static:not(.bg2-parchment-norod) .bg2-parchment-content"
        block = _extract_css_block(self.css, selector)
        self.assertIsNotNone(block, f"Missing CSS rule: {selector}")

        padding_match = re.search(
            r"padding:\s*(\d+)px\s+(\d+)px\s+(\d+)px\s+(\d+)px\s*;",
            block or "",
        )
        self.assertIsNotNone(padding_match, "Expected 4-value px padding declaration")
        top, right, bottom, left = (int(v) for v in padding_match.groups())
        self.assertGreaterEqual(left, 48, "Left padding must clear SVG torn edge")
        self.assertGreaterEqual(right, 68, "Right padding must clear SVG parchment rod")
        self.assertEqual((top, bottom), (24, 24))

    def test_base_and_sibling_parchment_rules_remain_isolated(self) -> None:
        base_block = _extract_css_block(self.css, ".bg2-parchment-content")
        row_block = _extract_css_block(
            self.css, ".bg2-parchment-row .bg2-parchment-content"
        )
        norod_block = _extract_css_block(
            self.css, ".bg2-parchment-norod .bg2-parchment-content"
        )
        self.assertIsNotNone(base_block)
        self.assertIn("padding: 22px 48px 22px 24px;", base_block or "")
        self.assertIsNotNone(row_block)
        self.assertIn("padding: 16px 24px;", row_block or "")
        self.assertIsNotNone(norod_block)
        self.assertIn("padding: 20px 22px;", norod_block or "")

    def test_selector_matches_only_progress_modals(self) -> None:
        expected_matches = {"TaskProgressModal.ts", "DownloadProgressModal.ts"}
        actual_matches: set[str] = set()

        for ts_file in sorted(UI_DIR.glob("*.ts")):
            source = ts_file.read_text(encoding="utf-8")
            if any(
                "is-static" in classes and "bg2-parchment-norod" not in classes
                for classes in _parchment_card_classes(source)
            ):
                actual_matches.add(ts_file.name)

        self.assertEqual(actual_matches, expected_matches)


if __name__ == "__main__":
    unittest.main()
