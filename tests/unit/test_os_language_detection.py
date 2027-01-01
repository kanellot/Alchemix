"""Unit tests for OS language detection and normalization (E34.3)."""

from __future__ import annotations

import ctypes
import json
import locale
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from alchemix.core import config as config_mod
from alchemix.core.config import (
    DEFAULT_LANGUAGE,
    AppConfig,
    ConfigManager,
    detect_system_language,
    normalize_language_code,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
I18N_TS = REPO_ROOT / "frontend" / "src" / "i18n" / "index.ts"


def _clear_locale_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(var, raising=False)


class TestNormalizeLanguageCode:
    def test_default_language_is_en(self) -> None:
        assert DEFAULT_LANGUAGE == "en"

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("ca", "cat"),
            ("ca-ES", "cat"),
            ("ca_ES.UTF-8", "cat"),
            ("ca_ES@valencia", "cat"),
            ("cat", "cat"),
            ("  CAT  ", "cat"),
            ("es", "es"),
            ("es-MX", "es"),
            ("es_ES.UTF-8", "es"),
            ("es_AR@euro", "es"),
            ("en", "en"),
            ("en-US", "en"),
            ("en_GB.UTF-8", "en"),
            ("en_US:en", "en"),
            ("fr:ca_ES:en", "cat"),
            ("C:es_MX:en", "es"),
            ("POSIX:en_US", "en"),
            ("fr_FR:de_DE", "en"),
            ("C", "en"),
            ("POSIX", "en"),
            ("C.UTF-8", "en"),
            ("c.utf8", "en"),
            ("", "en"),
            ("   ", "en"),
            ("fr-FR", "en"),
            ("de-DE", "en"),
            ("eo", "en"),
            ("ja_JP.UTF-8", "en"),
            (None, "en"),
        ],
    )
    def test_normalize_variants_lists_sentinels_and_fallbacks(
        self, raw: str | None, expected: str
    ) -> None:
        assert normalize_language_code(raw) == expected


class TestDetectSystemLanguageWindows:
    @pytest.mark.parametrize(
        ("lcid", "expected"),
        [
            (0x0403, "cat"),  # ca_ES
            (0x0C0A, "es"),  # es_ES
            (0x0409, "en"),  # en_US
            (0x040C, "en"),  # fr_FR -> unsupported -> fallback "en"
        ],
    )
    def test_windows_ui_language_via_windows_locale(
        self, monkeypatch: pytest.MonkeyPatch, lcid: int, expected: str
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "win32")

        fake_kernel32 = types.SimpleNamespace(
            GetUserDefaultUILanguage=lambda: lcid,
            GetUserDefaultLocaleName=lambda _buf, _size: 0,
        )
        fake_windll = types.SimpleNamespace(kernel32=fake_kernel32)
        monkeypatch.setattr(ctypes, "windll", fake_windll, raising=False)
        monkeypatch.setattr(
            locale,
            "windows_locale",
            {0x0403: "ca_ES", 0x0C0A: "es_ES", 0x0409: "en_US", 0x040C: "fr_FR"},
            raising=False,
        )

        assert detect_system_language() == expected

    def test_windows_fallback_to_get_user_default_locale_name(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "win32")

        def _fake_ui_lang() -> int:
            raise OSError("kernel32 UI language failed")

        def _fake_locale_name(buf: Any, _size: int) -> int:
            buf.value = "ca-ES"
            return len("ca-ES") + 1

        fake_kernel32 = types.SimpleNamespace(
            GetUserDefaultUILanguage=_fake_ui_lang,
            GetUserDefaultLocaleName=_fake_locale_name,
        )
        monkeypatch.setattr(
            ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )

        assert detect_system_language() == "cat"

    def test_windows_fallback_to_locale_getlocale(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "win32")

        def _raise_ui() -> int:
            raise RuntimeError("boom")

        def _raise_name(_buf: Any, _size: int) -> int:
            raise RuntimeError("boom")

        fake_kernel32 = types.SimpleNamespace(
            GetUserDefaultUILanguage=_raise_ui,
            GetUserDefaultLocaleName=_raise_name,
        )
        monkeypatch.setattr(
            ctypes, "windll", types.SimpleNamespace(kernel32=fake_kernel32), raising=False
        )
        monkeypatch.setattr(locale, "getlocale", lambda: ("es_MX", "UTF-8"))

        assert detect_system_language() == "es"


class TestDetectSystemLanguageMacOS:
    @pytest.mark.parametrize(
        ("stdout", "expected"),
        [
            ('(\n    "ca-ES",\n    "es-ES"\n)\n', "cat"),
            ('(\n    "es-ES"\n)\n', "es"),
            ('(\n    "fr-FR",\n    "en-US"\n)\n', "en"),
        ],
    )
    def test_macos_apple_languages(
        self, monkeypatch: pytest.MonkeyPatch, stdout: str, expected: str
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "darwin")

        def _fake_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
            assert args[0] == ["defaults", "read", "-g", "AppleLanguages"]
            assert kwargs.get("timeout") == 2
            return subprocess.CompletedProcess(args[0], 0, stdout=stdout, stderr="")

        monkeypatch.setattr(subprocess, "run", _fake_run)
        assert detect_system_language() == expected

    def test_macos_subprocess_failure_falls_back_to_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "darwin")
        monkeypatch.setenv("LANG", "ca_ES.UTF-8")

        def _fake_timeout(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            raise subprocess.TimeoutExpired(cmd=["defaults"], timeout=2)

        monkeypatch.setattr(subprocess, "run", _fake_timeout)
        assert detect_system_language() == "cat"

    def test_macos_subprocess_nonzero_falls_back_to_getlocale(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "darwin")

        def _fake_fail(args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args, 1, stdout="", stderr="not found")

        monkeypatch.setattr(subprocess, "run", _fake_fail)
        monkeypatch.setattr(locale, "getlocale", lambda: ("es_ES", "UTF-8"))
        assert detect_system_language() == "es"


class TestDetectSystemLanguageLinux:
    def test_precedence_lc_all_over_others(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LC_ALL", "ca_ES.UTF-8")
        monkeypatch.setenv("LC_MESSAGES", "es_ES.UTF-8")
        monkeypatch.setenv("LANGUAGE", "en_US:es")
        monkeypatch.setenv("LANG", "es_ES.UTF-8")
        assert detect_system_language() == "cat"

    def test_precedence_lc_messages_over_language_and_lang(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LC_ALL", "C.UTF-8")
        monkeypatch.setenv("LC_MESSAGES", "es_ES.UTF-8")
        monkeypatch.setenv("LANGUAGE", "ca_ES:en")
        monkeypatch.setenv("LANG", "en_US.UTF-8")
        assert detect_system_language() == "es"

    def test_precedence_language_list_over_lang(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LC_ALL", "POSIX")
        monkeypatch.setenv("LC_MESSAGES", "C")
        monkeypatch.setenv("LANGUAGE", "fr_FR:ca_ES:es_ES")
        monkeypatch.setenv("LANG", "en_US.UTF-8")
        assert detect_system_language() == "cat"

    def test_unsupported_language_list_falls_back_to_en(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LANGUAGE", "fr_FR:de_DE")
        monkeypatch.setenv("LANG", "es_ES.UTF-8")
        assert detect_system_language() == "en"

    def test_unsupported_lc_all_overrides_lang_to_en(self, monkeypatch: pytest.MonkeyPatch) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
        monkeypatch.setenv("LANG", "es_ES.UTF-8")
        assert detect_system_language() == "en"

    def test_lang_and_getlocale_fallback_discarding_sentinels(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LANG", "C.UTF-8")
        monkeypatch.setattr(locale, "getlocale", lambda: ("es_ES", "UTF-8"))
        assert detect_system_language() == "es"

    def test_resilience_never_raises_on_internal_exception(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "platform", "linux")

        def _boom() -> str:
            raise RuntimeError("unexpected failure")

        monkeypatch.setattr(config_mod, "_detect_locale_from_env", _boom)
        assert detect_system_language() == "en"


class TestAppConfigAndConfigManagerLanguage:
    def test_load_without_config_file_uses_detected_language_without_creating_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config_path = tmp_path / "config.json"
        _clear_locale_env(monkeypatch)
        monkeypatch.setattr(sys, "platform", "linux")
        monkeypatch.setenv("LANG", "ca_ES.UTF-8")

        cfg = ConfigManager(config_path).load()
        assert cfg.language == "cat"
        assert not config_path.exists()

    @pytest.mark.parametrize("saved_lang", ["cat", "es", "en"])
    def test_load_preserves_existing_language_ignoring_os_locale(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, saved_lang: str
    ) -> None:
        config_path = tmp_path / "config.json"
        config_path.write_text(json.dumps({"language": saved_lang}), encoding="utf-8")

        other = "es" if saved_lang != "es" else "cat"
        monkeypatch.setattr(config_mod, "detect_system_language", lambda: other)

        cfg = ConfigManager(config_path).load()
        assert cfg.language == saved_lang

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"language": None},
            {"language": "   "},
        ],
    )
    def test_load_missing_or_null_language_autodetects_os_language(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payload: dict[str, Any]
    ) -> None:
        config_path = tmp_path / "config.json"
        config_path.write_text(json.dumps(payload), encoding="utf-8")
        monkeypatch.setattr(config_mod, "detect_system_language", lambda: "es")

        cfg = ConfigManager(config_path).load()
        assert cfg.language == "es"

    def test_invalid_non_empty_language_still_raises_value_error(self) -> None:
        with pytest.raises(ValueError, match="Unsupported language"):
            AppConfig.from_dict({"language": "fr"})


class TestFrontendI18nContract:
    def test_i18n_ts_defaults_order_normalize_and_en_fallback(self) -> None:
        src = I18N_TS.read_text(encoding="utf-8")

        assert 'export const DEFAULT_LANGUAGE: LanguageCode = "en";' in src
        assert (
            'export const LANGUAGE_ORDER: readonly LanguageCode[] = ["cat", "es", "en"] as const;'
            in src
        )
        assert "function matchSupportedLanguage(" in src
        assert 'const POSIX_LOCALE_SENTINELS = new Set(["c", "posix"]);' in src
        assert 'for (const part of raw.split(":"))' in src
        assert 'if (subtag === "cat" || subtag === "ca") return "cat";' in src
        assert 'if (subtag === "es") return "es";' in src
        assert 'if (subtag === "en") return "en";' in src
        assert "return DEFAULT_LANGUAGE;" in src
        assert (
            "const raw = lookupPath(DICTS[currentLang], key) ?? lookupPath(DICTS.en, key) ?? key;"
            in src
        )
