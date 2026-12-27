"""Contract tests for Epic E03: UI & audio responsiveness, concurrency, and GPU hygiene."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_SRC = ROOT / "frontend" / "src"


class TestMainWorkspaceResponsiveness(unittest.TestCase):
    """Verify MainWorkspace play/pause icons, timecode, rAF loop, and Solo/Mute contracts."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.src = (FRONTEND_SRC / "ui" / "MainWorkspace.ts").read_text(encoding="utf-8")

    def test_stable_play_pause_icon_slots_and_no_innerhtml_in_sync_ui(self) -> None:
        self.assertIn('data-icon="play"', self.src)
        self.assertIn('data-icon="pause"', self.src)
        self.assertIn("playIcon.hidden = playing;", self.src)
        self.assertIn("pauseIcon.hidden = !playing;", self.src)

        sync_match = re.search(
            r"\n  syncUi\s*=\s*\([^)]*\)\s*:\s*void\s*=>\s*\{(.*?)\n  \};",
            self.src,
            re.S,
        )
        self.assertIsNotNone(sync_match)
        sync_body = sync_match.group(1)
        self.assertNotIn("innerHTML", sync_body)
        self.assertNotIn("requestAnimationFrame", sync_body)

    def test_stable_timecode_cur_updates_only_text_content_on_change(self) -> None:
        self.assertIn("data-time-cur", self.src)
        self.assertIn("if (origTimeCurEl && timeStr !== lastOrigTimeStr)", self.src)
        self.assertIn("origTimeCurEl.textContent = timeStr;", self.src)
        self.assertIn("if (resTimeCurEl && timeStr !== lastResTimeStr)", self.src)
        self.assertIn("resTimeCurEl.textContent = timeStr;", self.src)

    def test_single_raf_loop_via_on_frame_and_ensure_loop(self) -> None:
        ensure_match = re.search(
            r"const ensureLoop\s*=\s*\(\)\s*:\s*void\s*=>\s*\{(.*?)\n  \};",
            self.src,
            re.S,
        )
        self.assertIsNotNone(ensure_match)
        self.assertIn("if (disposed || rafId !== null) return;", ensure_match.group(1))
        self.assertIn("window.requestAnimationFrame(onFrame)", ensure_match.group(1))

    def test_play_seq_guards_and_cross_channel_invalidation(self) -> None:
        self.assertIn("let origPlaySeq = 0;", self.src)
        self.assertIn("let resPlaySeq = 0;", self.src)
        self.assertIn("const seq = ++origPlaySeq;", self.src)
        self.assertIn("const seq = ++resPlaySeq;", self.src)
        self.assertIn("resPlaySeq += 1;", self.src)
        self.assertIn("origPlaySeq += 1;", self.src)
        self.assertIn("if (seq === origPlaySeq)", self.src)
        self.assertIn("if (seq === resPlaySeq)", self.src)

    def test_solo_mute_buttons_wrap_span_and_request_render_on_change(self) -> None:
        self.assertIn('data-solo="', self.src)
        self.assertIn('data-mute="', self.src)
        self.assertIn('<span>${escapeHtml(t("player.solo"))}</span>', self.src)
        self.assertIn('<span>${escapeHtml(t("player.mute"))}</span>', self.src)
        self.assertIn("if (changed) {\n      stoneWebGL.requestRender();", self.src)


class TestAudioConcurrencyContracts(unittest.TestCase):
    """Verify playToken, activeRequestToken, Promise.all load, and coalesced seek."""

    def test_multitrack_tokens_parallel_load_and_pending_seek(self) -> None:
        src = (FRONTEND_SRC / "audio" / "multitrack.ts").read_text(encoding="utf-8")
        for token in (
            "private playToken = 0;",
            "private loadToken = 0;",
            "private pendingSeekSec: number | null = null;",
            "await Promise.all(",
            "if (token !== this.loadToken)",
            "if (token !== this.playToken",
            "if (this.pendingSeekSec !== null) {\n      return this.pendingSeekSec;\n    }",
            "this.pauseOffsetSec = pendingSeek !== null ? pendingSeek : this.currentTime;",
        ):
            self.assertIn(token, src)

    def test_coordinator_active_request_token(self) -> None:
        src = (FRONTEND_SRC / "audio" / "coordinator.ts").read_text(encoding="utf-8")
        self.assertIn("private activeRequestToken = 0;", src)
        self.assertIn("const token = ++this.activeRequestToken;", src)
        self.assertIn("if (token !== this.activeRequestToken) return;", src)


class TestStoneWebGLAndCssResponsiveness(unittest.TestCase):
    """Verify GPU/compositor optimizations in stoneWebGL.ts and theme-bg2.css."""

    def test_stone_webgl_contracts(self) -> None:
        src = (FRONTEND_SRC / "graphics" / "stoneWebGL.ts").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"\brequestAnimationFrame\s*\(", src))
        self.assertNotIn("getScrollableAncestors", src)
        self.assertNotIn("SCISSOR_TEST", src)
        self.assertIn("new Map<HTMLElement, () => void>()", src)
        self.assertIn("active: boolean;", src)
        self.assertIn("queueMicrotask(() => {", src)

        set_pressed_match = re.search(
            r"const setPressed\s*=\s*\([^)]*\)\s*:\s*void\s*=>\s*\{(.*?)\n        \};",
            src,
            re.S,
        )
        self.assertIsNotNone(set_pressed_match)
        self.assertIn("requestRender();", set_pressed_match.group(1))
        self.assertNotIn("renderNow();", set_pressed_match.group(1))

    def test_theme_css_zero_reflow_zero_keyframes_and_tabular_timecode(self) -> None:
        css = (FRONTEND_SRC / "styles" / "theme-bg2.css").read_text(encoding="utf-8")

        self.assertNotIn("@keyframes", css)

        timecode_match = re.search(r"\.bg2-timecode\s*\{([^}]*)\}", css)
        self.assertIsNotNone(timecode_match)
        self.assertIn("font-variant-numeric: lining-nums tabular-nums", timecode_match.group(1))

        # No padding mutations on button pressed/active states
        for match in re.finditer(
            r"(\.bg2-btn(?:-ornate|-mini|-sm)?[^{]*(?:\.is-pressing|:active|\.active)[^{]*)\{([^}]*)\}",
            css,
        ):
            selector, body = match.group(1), match.group(2)
            self.assertNotRegex(
                body,
                r"\bpadding(?:-(?:top|right|bottom|left))?\s*:",
                f"Unexpected padding mutation in {selector}",
            )

        # No filter transition on parchment cards or window buttons
        for selector in (r"\.bg2-parchment-card", r"\.bg2-win-btn"):
            rule = re.search(selector + r"\s*\{([^}]*)\}", css)
            self.assertIsNotNone(rule)
            trans = re.search(r"transition\s*:\s*([^;]+);", rule.group(1))
            if trans:
                self.assertNotIn("filter", trans.group(1), f"Avoid filter transition in {selector}")

        # Decorative children inside buttons have pointer-events: none
        self.assertIn("pointer-events: none", css)


class TestViewsModalsAndI18nResponsiveness(unittest.TestCase):
    """Verify in-place state updates across ModeManager, modals, Onboarding, and main.ts."""

    def test_i18n_switching_mode_present_and_non_empty(self) -> None:
        for lang in ("cat", "es", "en"):
            data = json.loads((FRONTEND_SRC / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
            val = data.get("modes", {}).get("switchingMode")
            self.assertIsInstance(val, str, f"Missing modes.switchingMode in {lang}.json")
            self.assertTrue(val.strip(), f"Empty modes.switchingMode in {lang}.json")

    def test_mode_manager_in_place_switching_and_stale_guard_removed(self) -> None:
        mm_src = (FRONTEND_SRC / "ui" / "ModeManagerView.ts").read_text(encoding="utf-8")
        self.assertIn("export function updateModeSwitchingState(", mm_src)
        self.assertIn('if (btn.disabled || btn.classList.contains("selected")) return;', mm_src)
        click_section = mm_src.split(
            'main.querySelectorAll<HTMLButtonElement>("[data-activate-mode]")'
        )[1].split("});")[0]
        self.assertNotIn("summary.is_active", click_section)

        main_src = (FRONTEND_SRC / "main.ts").read_text(encoding="utf-8")
        act_match = re.search(
            r"async function handleActivateMode\([^)]*\)[^{]*\{(.*?)\n\}",
            main_src,
            re.S,
        )
        self.assertIsNotNone(act_match)
        act_body = act_match.group(1)
        self.assertIn("updateModeSwitchingState(viewContainer,", act_body)
        self.assertNotIn("refreshBackendState()", act_body)

    def test_extract_and_settings_modals_do_not_rebuild_dom_on_selection(self) -> None:
        for rel, expected_mounts in (
            ("ui/ExtractTaskModal.ts", 1),
            ("ui/SettingsModal.ts", 2),  # renderSettingsModal + renderUninstallConfirmModal (E16)
        ):
            src = (FRONTEND_SRC / rel).read_text(encoding="utf-8")
            self.assertNotIn("props.onDomUpdated", src)
            self.assertEqual(src.count("backdrop.innerHTML ="), expected_mounts)

    def test_onboarding_in_place_helpers_and_stale_plan_guard(self) -> None:
        ob_src = (FRONTEND_SRC / "ui" / "OnboardingWizard.ts").read_text(encoding="utf-8")
        self.assertIn("export function updateOnboardingSelection(", ob_src)
        self.assertIn("export function updateOnboardingPlanSummary(", ob_src)

        main_src = (FRONTEND_SRC / "main.ts").read_text(encoding="utf-8")
        self.assertIn("refreshOnboardingPlan", main_src)
        self.assertIn("state.onboardingMode", main_src)


class TestSvgDefsAndNoBackgroundLoops(unittest.TestCase):
    """Verify SVG deduplication/caching and absence of polling loops under frontend/src."""

    def test_svg_renderer_shared_defs_and_caches(self) -> None:
        src = (FRONTEND_SRC / "graphics" / "svgRenderer.ts").read_text(encoding="utf-8")
        for token in (
            "bg2-shared-svg-defs",
            "registerSharedDefOnce",
            "parchmentTemplateCache",
            "marbleSvgCache",
            "<clipPath",
        ):
            self.assertIn(token, src)

    def test_zero_set_interval_or_mutation_observer_in_frontend_src(self) -> None:
        for path in FRONTEND_SRC.rglob("*.ts"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("setInterval(", text, f"Unexpected setInterval( in {path}")
            self.assertNotIn("MutationObserver", text, f"Unexpected MutationObserver in {path}")


if __name__ == "__main__":
    unittest.main()
