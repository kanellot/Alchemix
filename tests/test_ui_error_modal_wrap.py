"""Contract tests for ErrorModal long-token wrapping inside .bg2-parchment-norod."""

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "theme-bg2.css"
ERROR_MODAL_TS = REPO_ROOT / "frontend" / "src" / "ui" / "ErrorModal.ts"


def _extract_css_block(css_text: str, selector: str) -> str | None:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE)
    match = pattern.search(css_text)
    return match.group(1) if match else None


class _ClassNestingParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._stack: list[tuple[str, set[str]]] = []
        self.desc_inside_norod = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if "bg2-parchment-desc" in classes and any(
            "bg2-parchment-norod" in parent_classes for _, parent_classes in self._stack
        ):
            self.desc_inside_norod = True
        self._stack.append((tag, classes))

    def handle_endtag(self, tag: str) -> None:
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag:
                del self._stack[idx:]
                break


class TestErrorModalWrap(unittest.TestCase):
    def test_norod_parchment_desc_css_wrapping_declarations(self) -> None:
        css = THEME_CSS.read_text(encoding="utf-8")
        selector = ".bg2-parchment-norod .bg2-parchment-desc"
        block = _extract_css_block(css, selector)
        self.assertIsNotNone(block, f"Missing CSS rule: {selector}")
        self.assertRegex(block or "", r"overflow-wrap:\s*anywhere\s*;")
        self.assertRegex(block or "", r"word-break:\s*break-word\s*;")

    def test_error_modal_renders_desc_inside_norod_parchment(self) -> None:
        source = ERROR_MODAL_TS.read_text(encoding="utf-8")
        match = re.search(r"backdrop\.innerHTML\s*=\s*`([\s\S]*?)`;", source)
        self.assertIsNotNone(match, "Expected backdrop.innerHTML template in ErrorModal.ts")

        parser = _ClassNestingParser()
        parser.feed(match.group(1) if match else "")
        parser.close()
        self.assertTrue(
            parser.desc_inside_norod,
            "Expected .bg2-parchment-desc to be nested inside .bg2-parchment-norod"
            " in ErrorModal.ts",
        )


if __name__ == "__main__":
    unittest.main()
