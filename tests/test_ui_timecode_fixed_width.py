"""Contract tests for fixed-width transport timecode readouts in MainWorkspace."""

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
THEME_CSS = REPO_ROOT / "frontend" / "src" / "styles" / "theme-bg2.css"
MAIN_WORKSPACE_TS = REPO_ROOT / "frontend" / "src" / "ui" / "MainWorkspace.ts"


def _extract_css_block(css_text: str, selector: str) -> str | None:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE)
    match = pattern.search(css_text)
    return match.group(1) if match else None


class _TimecodeMarkupParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._stack: list[tuple[str, dict[str, str | None], set[str]]] = []
        self.timecodes: dict[str, dict[str, object]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())

        if "data-time" in attr_map and attr_map["data-time"]:
            key = attr_map["data-time"]
            self.timecodes[key] = {
                "classes": classes,
                "has_time_cur": False,
                "has_duration_span": False,
            }

        if tag == "span":
            for _, parent_attrs, _ in self._stack:
                parent_key = parent_attrs.get("data-time")
                if parent_key and parent_key in self.timecodes:
                    entry = self.timecodes[parent_key]
                    if "data-time-cur" in attr_map:
                        entry["has_time_cur"] = True
                    else:
                        entry["has_duration_span"] = True

        self._stack.append((tag, attr_map, classes))

    def handle_endtag(self, tag: str) -> None:
        for idx in range(len(self._stack) - 1, -1, -1):
            if self._stack[idx][0] == tag:
                del self._stack[idx:]
                break


class TestTimecodeFixedWidth(unittest.TestCase):
    def setUp(self) -> None:
        self.css = THEME_CSS.read_text(encoding="utf-8")
        self.workspace_ts = MAIN_WORKSPACE_TS.read_text(encoding="utf-8")

    def test_timecode_locks_static_pixel_width(self) -> None:
        block = _extract_css_block(self.css, ".bg2-timecode")
        self.assertIsNotNone(block, "Missing CSS rule: .bg2-timecode")
        text = block or ""

        self.assertRegex(text, r"box-sizing:\s*border-box\s*;")
        width_match = re.search(r"(?<!min-)(?<!max-)width:\s*(\d+px)\s*;", text)
        flex_match = re.search(r"flex:\s*0\s+0\s+(\d+px)\s*;", text)
        self.assertIsNotNone(width_match, "Expected fixed pixel width on .bg2-timecode")
        self.assertIsNotNone(flex_match, "Expected flex: 0 0 <N>px on .bg2-timecode")
        self.assertEqual(
            width_match.group(1) if width_match else None,
            flex_match.group(1) if flex_match else None,
            "Expected .bg2-timecode width and flex basis to match",
        )
        self.assertRegex(text, r"white-space:\s*nowrap\s*;")
        self.assertRegex(text, r"display:\s*inline-flex\s*;")
        self.assertRegex(text, r"font-variant-numeric:[^;]*\btabular-nums\b[^;]*;")

    def test_timecode_current_span_is_fixed_right_aligned(self) -> None:
        selector = ".bg2-timecode [data-time-cur]"
        block = _extract_css_block(self.css, selector)
        self.assertIsNotNone(block, f"Missing CSS rule: {selector}")
        text = block or ""

        self.assertRegex(text, r"display:\s*inline-block\s*;")
        self.assertRegex(text, r"(?:min-)?width:\s*\d+px\s*;")
        self.assertRegex(text, r"text-align:\s*right\s*;")

    def test_timecode_total_span_is_muted_and_left_aligned(self) -> None:
        selector = ".bg2-timecode span:not([data-time-cur])"
        block = _extract_css_block(self.css, selector)
        self.assertIsNotNone(block, f"Missing CSS rule: {selector}")
        text = block or ""

        self.assertRegex(text, r"color:\s*var\(--bg2-text-carved-muted\)\s*;")
        self.assertRegex(text, r"text-align:\s*left\s*;")

    def test_original_and_result_share_timecode_class_and_cur_span(self) -> None:
        parser = _TimecodeMarkupParser()
        parser.feed(self.workspace_ts)
        parser.close()

        for target in ("original", "result"):
            with self.subTest(player=target):
                self.assertIn(
                    target,
                    parser.timecodes,
                    f'Expected data-time="{target}" element in MainWorkspace.ts',
                )
                entry = parser.timecodes[target]
                classes = entry["classes"]
                assert isinstance(classes, set)
                self.assertIn(
                    "bg2-timecode",
                    classes,
                    f'Expected .bg2-timecode class on data-time="{target}"',
                )
                self.assertTrue(
                    entry["has_time_cur"],
                    f'Expected <span data-time-cur> inside data-time="{target}"',
                )
                self.assertTrue(
                    entry["has_duration_span"],
                    f'Expected total duration <span> inside data-time="{target}"',
                )


if __name__ == "__main__":
    unittest.main()
