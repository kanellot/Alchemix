"""Contract tests for E29.2 playback progress linearity across frontend audio/UI modules."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WAVEFORM_TS = REPO_ROOT / "frontend" / "src" / "audio" / "waveform.ts"
MULTITRACK_TS = REPO_ROOT / "frontend" / "src" / "audio" / "multitrack.ts"
MAIN_WORKSPACE_TS = REPO_ROOT / "frontend" / "src" / "ui" / "MainWorkspace.ts"


def _extract_block(source: str, signature_pattern: str) -> str:
    """Extract a balanced brace block starting at the first '{' after signature_pattern."""
    match = re.search(signature_pattern, source)
    if not match:
        raise AssertionError(f"Could not find block matching: {signature_pattern}")
    brace_start = source.find("{", match.end() - 1)
    if brace_start == -1:
        raise AssertionError(f"No opening brace after: {signature_pattern}")
    depth = 0
    for idx in range(brace_start, len(source)):
        ch = source[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return source[brace_start : idx + 1]
    raise AssertionError(f"Unbalanced braces for block matching: {signature_pattern}")


class TestWaveformProgressLinearity(unittest.TestCase):
    """Verify playback progress contracts in frontend/src/audio/waveform.ts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.src = WAVEFORM_TS.read_text(encoding="utf-8")

    def test_uses_interact_false_in_wavesurfer_create(self) -> None:
        create_match = re.search(r"WaveSurfer\.create\s*\(\s*\{[\s\S]*?\}\s*\)", self.src)
        self.assertIsNotNone(create_match, "WaveSurfer.create({...}) call not found")
        create_block = create_match.group(0)
        self.assertRegex(create_block, r"\binteract:\s*false\b")

    def test_does_not_call_seek_to(self) -> None:
        self.assertNotIn(".seekTo(", self.src)

    def test_set_time_calls_render_progress_directly(self) -> None:
        set_time_block = _extract_block(self.src, r"public\s+setTime\s*\([^)]*\)\s*:\s*void\s*\{")
        self.assertIn("getRenderer().renderProgress(", set_time_block)

    def test_blocks_stray_timeupdate_in_capture_phase_and_cleans_up(self) -> None:
        self.assertIn("ev.stopImmediatePropagation()", self.src)
        self.assertRegex(
            self.src,
            r'this\.media\.addEventListener\(\s*"timeupdate"\s*,\s*this\.onMediaTimeUpdate\s*,\s*true\s*\)',
        )
        destroy_block = _extract_block(self.src, r"public\s+destroy\s*\(\s*\)\s*:\s*void\s*\{")
        self.assertRegex(
            destroy_block,
            r'this\.media\.removeEventListener\(\s*"timeupdate"\s*,\s*this\.onMediaTimeUpdate\s*,\s*true\s*\)',
        )

    def test_guards_non_finite_time_and_click_position(self) -> None:
        self.assertIn("Number.isFinite(timeSec)", self.src)
        self.assertIn("Number.isFinite(relativeX)", self.src)

    def test_monotonic_last_ratio_clamp_when_not_forced(self) -> None:
        self.assertRegex(self.src, r"private\s+lastRatio\s*=\s*0\s*;")
        set_time_block = _extract_block(self.src, r"public\s+setTime\s*\([^)]*\)\s*:\s*void\s*\{")
        self.assertRegex(
            set_time_block,
            r"options\?\.force\s*\?\s*nextRatio\s*:\s*Math\.max\(\s*this\.lastRatio\s*,\s*nextRatio\s*\)",
        )
        self.assertRegex(set_time_block, r"this\.lastRatio\s*=\s*ratio\s*;")


class TestMultiTrackProgressLinearity(unittest.TestCase):
    """Verify playback progress contracts in frontend/src/audio/multitrack.ts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.src = MULTITRACK_TS.read_text(encoding="utf-8")

    def test_tracks_last_reported_time_and_clamps_current_time_monotonically(self) -> None:
        self.assertRegex(self.src, r"private\s+lastReportedTimeSec\s*=\s*0\s*;")
        current_time_block = _extract_block(
            self.src, r"public\s+get\s+currentTime\s*\(\s*\)\s*:\s*number\s*\{"
        )
        self.assertIn("if (!this.playing)", current_time_block)
        self.assertIn("if (this.pendingSeekSec !== null)", current_time_block)
        self.assertRegex(
            current_time_block,
            r"this\.lastReportedTimeSec\s*=\s*Math\.max\(\s*this\.lastReportedTimeSec\s*,\s*raw\s*\)",
        )
        self.assertIn("return this.lastReportedTimeSec;", current_time_block)

    def test_preserves_pending_seek_across_ctx_resume(self) -> None:
        play_sig = re.search(
            r"public\s+async\s+play\s*\(\s*offsetSec\?:\s*number\s*,\s*preservePendingSeek\s*=\s*false\s*\)\s*:\s*Promise<void>",
            self.src,
        )
        self.assertIsNotNone(play_sig, "play() must accept preservePendingSeek = false")

        play_block = _extract_block(
            self.src, r"public\s+async\s+play\s*\([^)]*\)\s*:\s*Promise<void>\s*\{"
        )
        preserve_idx = play_block.find("if (preservePendingSeek)")
        resume_idx = play_block.find("await this.ctx.resume()")
        clear_after_resume_idx = play_block.find("this.pendingSeekSec = null;")

        self.assertNotEqual(preserve_idx, -1)
        self.assertNotEqual(resume_idx, -1)
        self.assertNotEqual(clear_after_resume_idx, -1)
        self.assertLess(preserve_idx, resume_idx)
        self.assertLess(resume_idx, clear_after_resume_idx)
        self.assertIn("this.cancelSeekRaf();", play_block[preserve_idx:resume_idx])
        self.assertIn("this.clearPendingSeek();", play_block[preserve_idx:resume_idx])

    def test_syncs_or_resets_last_reported_time_in_all_lifecycle_methods(self) -> None:
        play_block = _extract_block(
            self.src, r"public\s+async\s+play\s*\([^)]*\)\s*:\s*Promise<void>\s*\{"
        )
        self.assertRegex(play_block, r"this\.lastReportedTimeSec\s*=\s*startOffset\s*;")

        ended_block = _extract_block(play_block, r"source\.onended\s*=\s*\(\s*\)\s*=>\s*\{")
        self.assertRegex(ended_block, r"this\.lastReportedTimeSec\s*=\s*0\s*;")

        pause_block = _extract_block(self.src, r"public\s+pause\s*\(\s*\)\s*:\s*void\s*\{")
        self.assertRegex(pause_block, r"this\.lastReportedTimeSec\s*=\s*this\.pauseOffsetSec\s*;")

        stop_block = _extract_block(self.src, r"public\s+stop\s*\(\s*\)\s*:\s*void\s*\{")
        self.assertRegex(stop_block, r"this\.lastReportedTimeSec\s*=\s*0\s*;")

        seek_block = _extract_block(self.src, r"public\s+seek\s*\([^)]*\)\s*:\s*void\s*\{")
        self.assertRegex(seek_block, r"this\.lastReportedTimeSec\s*=\s*clamped\s*;")

        clear_block = _extract_block(self.src, r"private\s+clearTracks\s*\(\s*\)\s*:\s*void\s*\{")
        self.assertRegex(clear_block, r"this\.lastReportedTimeSec\s*=\s*0\s*;")


class TestMainWorkspaceProgressLinearity(unittest.TestCase):
    """Verify playback progress contracts in frontend/src/ui/MainWorkspace.ts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.src = MAIN_WORKSPACE_TS.read_text(encoding="utf-8")

    def test_both_seek_sliders_use_10000_resolution(self) -> None:
        self.assertRegex(
            self.src,
            r'<input[^>]*max="10000"[^>]*data-seek="original"',
        )
        self.assertRegex(
            self.src,
            r'<input[^>]*max="10000"[^>]*data-seek="result"',
        )
        self.assertGreaterEqual(len(re.findall(r"\*\s*10000\b", self.src)), 2)
        self.assertGreaterEqual(len(re.findall(r"/\s*10000\b", self.src)), 2)

    def test_both_waveforms_receive_force_option_from_sync_ui(self) -> None:
        sync_block = _extract_block(
            self.src, r"syncUi\s*=\s*\(\s*force\s*=\s*false\s*\)\s*:\s*void\s*=>\s*\{"
        )
        self.assertIn("origWave.setTime(cur, { force });", sync_block)
        self.assertIn("wv.setTime(cur, { force });", sync_block)
        self.assertIn("resultWaves.forEach", sync_block)

    def test_sync_ui_guards_seek_values_monotonically(self) -> None:
        sync_block = _extract_block(
            self.src, r"syncUi\s*=\s*\(\s*force\s*=\s*false\s*\)\s*:\s*void\s*=>\s*\{"
        )
        self.assertRegex(sync_block, r"if\s*\(\s*force\s*\|\|\s*nextVal\s*>\s*lastOrigSeekVal\s*\)")
        self.assertRegex(sync_block, r"if\s*\(\s*force\s*\|\|\s*nextVal\s*>\s*lastResSeekVal\s*\)")

    def test_stop_all_and_sync_used_in_all_four_reset_handlers(self) -> None:
        helper_block = _extract_block(
            self.src, r"const\s+stopAllAndSync\s*=\s*\(\s*\)\s*:\s*void\s*=>\s*\{"
        )
        stop_idx = helper_block.find("props.coordinator.stopAll();")
        sync_idx = helper_block.find("syncUi(true);")
        self.assertNotEqual(stop_idx, -1)
        self.assertNotEqual(sync_idx, -1)
        self.assertLess(stop_idx, sync_idx)

        for selector in (
            r"\[data-load-file\]",
            r"\[data-drop-panel\]",
            r"\[data-primary-action\]",
            r"\[data-open-folder\]",
        ):
            idx = self.src.find(selector.replace("\\", ""))
            self.assertNotEqual(idx, -1, f"Selector {selector} not found")
            handler_window = self.src[idx : idx + 700]
            self.assertIn(
                "stopAllAndSync();",
                handler_window,
                f"Expected stopAllAndSync() in handler for {selector}",
            )


if __name__ == "__main__":
    unittest.main()
