"""Application configuration, OS path resolution, and atomic persistence (SPEC-TECH §§4.1-4.2)."""

from __future__ import annotations

import ctypes
import json
import locale
import os
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

try:
    import platformdirs as _platformdirs
except ImportError:  # pragma: no cover - fallback for bare stdlib environments
    _platformdirs = None  # type: ignore[assignment]

SCHEMA_VERSION = "0.1.1"
APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"

LanguageCode = Literal["cat", "es", "en"]
ModeId = Literal["light", "normal", "studio"]

DEFAULT_LANGUAGE: LanguageCode = "en"
VALID_LANGUAGES: tuple[LanguageCode, ...] = ("cat", "es", "en")
VALID_MODES: tuple[ModeId, ...] = ("light", "normal", "studio")

_POSIX_LOCALE_SENTINELS: frozenset[str] = frozenset({"c", "posix"})


def _clean_locale_base(raw: str | None) -> str | None:
    """Strip whitespace, encoding (.UTF-8), and modifier (@euro); reject POSIX sentinels."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    base = cleaned.split(".", 1)[0].split("@", 1)[0].strip()
    if not base or base in _POSIX_LOCALE_SENTINELS:
        return None
    return base


def _match_supported_language(raw: str | None) -> LanguageCode | None:
    """Map a single locale token to a supported LanguageCode, or None if unsupported/sentinel."""
    base = _clean_locale_base(raw)
    if base is None:
        return None
    subtag = base.replace("_", "-").split("-", 1)[0].strip()
    if not subtag or subtag in _POSIX_LOCALE_SENTINELS:
        return None
    if subtag in ("cat", "ca"):
        return "cat"
    if subtag == "es":
        return "es"
    if subtag == "en":
        return "en"
    return None


def normalize_language_code(raw: str | None) -> LanguageCode:
    """Normalize a BCP-47/POSIX locale tag (or colon-separated list) to a supported code.

    Falls back to ``DEFAULT_LANGUAGE`` (``"en"``) for empty values, POSIX sentinels
    (``C``, ``POSIX``, ``C.UTF-8``), or unsupported languages.
    """
    if not isinstance(raw, str):
        return DEFAULT_LANGUAGE
    for part in raw.split(":"):
        matched = _match_supported_language(part)
        if matched is not None:
            return matched
    return DEFAULT_LANGUAGE


def _detect_locale_from_env() -> LanguageCode | None:
    """Inspect POSIX locale env vars (LC_ALL, LC_MESSAGES, LANGUAGE, LANG) in order."""
    for var in ("LC_ALL", "LC_MESSAGES"):
        raw = os.environ.get(var)
        if _clean_locale_base(raw) is not None:
            return normalize_language_code(raw)

    raw_language = os.environ.get("LANGUAGE")
    if isinstance(raw_language, str) and raw_language.strip():
        parts = [part for part in raw_language.split(":") if _clean_locale_base(part) is not None]
        if parts:
            for part in parts:
                matched = _match_supported_language(part)
                if matched is not None:
                    return matched
            return DEFAULT_LANGUAGE

    raw_lang = os.environ.get("LANG")
    if _clean_locale_base(raw_lang) is not None:
        return normalize_language_code(raw_lang)

    return None


def _detect_locale_from_stdlib() -> LanguageCode | None:
    """Fallback lookup using locale.getlocale()."""
    try:
        lang_tag, _encoding = locale.getlocale()
    except Exception:
        return None
    if _clean_locale_base(lang_tag) is not None:
        return normalize_language_code(lang_tag)
    return None


def _detect_windows_language() -> LanguageCode | None:
    """Detect the Windows UI/user locale via kernel32 with graceful fallback."""
    windll = getattr(ctypes, "windll", None)
    kernel32 = getattr(windll, "kernel32", None) if windll is not None else None
    if kernel32 is not None:
        try:
            lang_id = int(kernel32.GetUserDefaultUILanguage())
            mapped = locale.windows_locale.get(lang_id)
            if _clean_locale_base(mapped) is not None:
                return normalize_language_code(mapped)
        except Exception:
            pass

        try:
            buf = ctypes.create_unicode_buffer(85)
            length = int(kernel32.GetUserDefaultLocaleName(buf, len(buf)))
            if length > 0 and _clean_locale_base(buf.value) is not None:
                return normalize_language_code(buf.value)
        except Exception:
            pass

    return _detect_locale_from_stdlib()


def _parse_apple_languages(stdout: str) -> str | None:
    """Extract the first non-sentinel language tag from `defaults read -g AppleLanguages`."""
    for line in stdout.splitlines():
        token = line.strip().strip("(),").strip().strip('"').strip("'").strip()
        if token and _clean_locale_base(token) is not None:
            return token
    return None


def _detect_macos_language() -> LanguageCode | None:
    """Detect the preferred macOS language via AppleLanguages, then POSIX env/locale."""
    try:
        proc = subprocess.run(
            ["defaults", "read", "-g", "AppleLanguages"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout:
            first_lang = _parse_apple_languages(proc.stdout)
            if first_lang is not None:
                return normalize_language_code(first_lang)
    except Exception:
        pass

    env_lang = _detect_locale_from_env()
    if env_lang is not None:
        return env_lang
    return _detect_locale_from_stdlib()


def detect_system_language() -> LanguageCode:
    """Detect the OS language using stdlib only; never raises.

    Returns ``"cat"``, ``"es"``, or ``"en"`` when matched, otherwise
    ``DEFAULT_LANGUAGE`` (``"en"``).
    """
    try:
        if sys.platform == "win32":
            detected = _detect_windows_language()
        elif sys.platform == "darwin":
            detected = _detect_macos_language()
        else:
            detected = _detect_locale_from_env()
            if detected is None:
                detected = _detect_locale_from_stdlib()
        return detected if detected is not None else DEFAULT_LANGUAGE
    except Exception:
        return DEFAULT_LANGUAGE


def get_config_dir() -> Path:
    """Return the OS-standard directory for config.json."""
    if sys.platform == "win32":
        if _platformdirs is not None:
            return Path(
                _platformdirs.user_config_dir(APP_NAME_WIN_MAC, appauthor=False, roaming=True)
            )
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / APP_NAME_WIN_MAC

    if sys.platform == "darwin":
        if _platformdirs is not None:
            return Path(_platformdirs.user_config_dir(APP_NAME_WIN_MAC, appauthor=False))
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC

    if _platformdirs is not None:
        return Path(_platformdirs.user_config_dir(APP_NAME_LINUX, appauthor=False))
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / APP_NAME_LINUX


def get_data_dir() -> Path:
    """Return the OS-standard managed data directory (.venv + models/)."""
    if sys.platform == "win32":
        if _platformdirs is not None:
            return Path(_platformdirs.user_data_dir(APP_NAME_WIN_MAC, appauthor=False))
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / APP_NAME_WIN_MAC

    if sys.platform == "darwin":
        if _platformdirs is not None:
            return Path(_platformdirs.user_data_dir(APP_NAME_WIN_MAC, appauthor=False))
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC

    if _platformdirs is not None:
        return Path(_platformdirs.user_data_dir(APP_NAME_LINUX, appauthor=False))
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / APP_NAME_LINUX


def get_models_dir() -> Path:
    """Return the managed directory for mode-isolated model checkpoints."""
    return get_data_dir() / "models"


def get_default_output_dir() -> Path:
    """Return the default Music/Alchemix output folder for the current OS."""
    if _platformdirs is not None and hasattr(_platformdirs, "user_music_dir"):
        return Path(_platformdirs.user_music_dir()) / APP_NAME_WIN_MAC
    return Path.home() / "Music" / APP_NAME_WIN_MAC


def get_config_path() -> Path:
    """Return the default config.json file path."""
    return get_config_dir() / "config.json"


@dataclass
class UiPreferences:
    """Persisted desktop window and player volume preferences."""

    volume: float = 0.9
    window_width: int = 1280
    window_height: int = 820

    def __post_init__(self) -> None:
        self.volume = float(self.volume)
        self.window_width = int(self.window_width)
        self.window_height = int(self.window_height)
        if not (0.0 <= self.volume <= 1.0):
            raise ValueError(
                f"ui_preferences.volume must be between 0.0 and 1.0, got {self.volume!r}"
            )
        if self.window_width <= 0:
            raise ValueError(
                f"ui_preferences.window_width must be positive, got {self.window_width!r}"
            )
        if self.window_height <= 0:
            raise ValueError(
                f"ui_preferences.window_height must be positive, got {self.window_height!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "volume": self.volume,
            "window_width": self.window_width,
            "window_height": self.window_height,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> UiPreferences:
        if data is None:
            return cls()
        defaults = cls()
        return cls(
            volume=float(data.get("volume", defaults.volume)),
            window_width=int(data.get("window_width", defaults.window_width)),
            window_height=int(data.get("window_height", defaults.window_height)),
        )


@dataclass
class AppConfig:
    """Persistent application configuration matching SPEC-TECH §4.2."""

    schema_version: str = SCHEMA_VERSION
    language: LanguageCode = field(default_factory=detect_system_language)
    onboarding_completed: bool = False
    active_backend: str | None = None
    active_mode: ModeId | None = None
    installed_modes: list[ModeId] = field(default_factory=list)
    output_dir: str = field(default_factory=lambda: str(get_default_output_dir()))
    enable_diagnostic_logs: bool = True
    ui_preferences: UiPreferences = field(default_factory=UiPreferences)

    def __post_init__(self) -> None:
        self.normalize_invariants()

    def normalize_invariants(self) -> None:
        """Validate domain constraints and enforce active_mode <-> installed_modes invariants."""
        if self.language not in VALID_LANGUAGES:
            raise ValueError(
                f"Unsupported language {self.language!r}; expected one of {VALID_LANGUAGES}"
            )

        deduped_modes: list[ModeId] = []
        for mode in self.installed_modes:
            if mode not in VALID_MODES:
                raise ValueError(f"Unsupported mode {mode!r}; expected one of {VALID_MODES}")
            if mode not in deduped_modes:
                deduped_modes.append(mode)
        self.installed_modes = deduped_modes

        if self.active_mode is not None and self.active_mode not in VALID_MODES:
            raise ValueError(
                f"Unsupported active_mode {self.active_mode!r}; expected one of {VALID_MODES}"
            )

        # Invariant: active_mode is None iff installed_modes == [];
        # otherwise active_mode must belong to installed_modes.
        if not self.installed_modes:
            self.active_mode = None
        elif self.active_mode is None or self.active_mode not in self.installed_modes:
            self.active_mode = self.installed_modes[0]

        if not isinstance(self.output_dir, str) or not self.output_dir.strip():
            raise ValueError("output_dir must be a non-empty string")

        if isinstance(self.ui_preferences, Mapping):
            self.ui_preferences = UiPreferences.from_dict(self.ui_preferences)
        elif not isinstance(self.ui_preferences, UiPreferences):
            raise TypeError("ui_preferences must be a UiPreferences instance or mapping")

        self.onboarding_completed = bool(self.onboarding_completed)
        self.enable_diagnostic_logs = bool(self.enable_diagnostic_logs)
        if self.active_backend is not None and not isinstance(self.active_backend, str):
            raise TypeError("active_backend must be a string or None")

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dict."""
        return {
            "schema_version": self.schema_version,
            "language": self.language,
            "onboarding_completed": self.onboarding_completed,
            "active_backend": self.active_backend,
            "active_mode": self.active_mode,
            "installed_modes": list(self.installed_modes),
            "output_dir": self.output_dir,
            "enable_diagnostic_logs": self.enable_diagnostic_logs,
            "ui_preferences": self.ui_preferences.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AppConfig:
        """Build and validate an AppConfig from a parsed JSON mapping."""
        raw_modes = data.get("installed_modes", [])
        if not isinstance(raw_modes, list):
            raise ValueError("installed_modes must be a list")

        raw_ui = data.get("ui_preferences")
        if raw_ui is not None and not isinstance(raw_ui, Mapping):
            raise ValueError("ui_preferences must be an object")

        raw_schema_version = data.get("schema_version")
        schema_version = (
            str(raw_schema_version) if raw_schema_version is not None else SCHEMA_VERSION
        )

        raw_output_dir = data.get("output_dir")
        output_dir = (
            str(raw_output_dir) if raw_output_dir is not None else str(get_default_output_dir())
        )

        raw_diag_logs = data.get("enable_diagnostic_logs")
        enable_diagnostic_logs = True if raw_diag_logs is None else bool(raw_diag_logs)

        raw_language = data.get("language")
        if raw_language is None or (isinstance(raw_language, str) and not raw_language.strip()):
            language: LanguageCode = detect_system_language()
        else:
            language = cast(LanguageCode, raw_language)

        return cls(
            schema_version=schema_version,
            language=language,
            onboarding_completed=bool(data.get("onboarding_completed", False)),
            active_backend=data.get("active_backend"),
            active_mode=cast(ModeId | None, data.get("active_mode")),
            installed_modes=cast(list[ModeId], list(raw_modes)),
            output_dir=output_dir,
            enable_diagnostic_logs=enable_diagnostic_logs,
            ui_preferences=UiPreferences.from_dict(raw_ui),
        )


_REPLACE_MAX_ATTEMPTS = 10
_REPLACE_BASE_DELAY_S = 0.02
_REPLACE_MAX_DELAY_S = 0.2

_CONFIG_LOCKS_GUARD = threading.Lock()
_CONFIG_LOCKS: dict[Path, threading.RLock] = {}


def _get_config_lock(path: Path) -> threading.RLock:
    """Return the process-wide reentrant lock for a resolved config path."""
    resolved = path.resolve()
    with _CONFIG_LOCKS_GUARD:
        lock = _CONFIG_LOCKS.get(resolved)
        if lock is None:
            lock = threading.RLock()
            _CONFIG_LOCKS[resolved] = lock
        return lock


def _atomic_replace(tmp_path: Path, target_path: Path) -> None:
    """Replace target_path with tmp_path, retrying transient Windows file locks."""
    for attempt in range(_REPLACE_MAX_ATTEMPTS):
        try:
            os.replace(tmp_path, target_path)
            return
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or winerror == 32
            if not is_retryable or attempt + 1 >= _REPLACE_MAX_ATTEMPTS:
                raise
            delay = min(_REPLACE_BASE_DELAY_S * (attempt + 1), _REPLACE_MAX_DELAY_S)
            time.sleep(delay)


class ConfigManager:
    """Loads and atomically persists config.json using *.tmp + os.replace."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.config_path = Path(config_path) if config_path is not None else get_config_path()

    def load(self) -> AppConfig:
        """Read config.json if present; otherwise return normalized default AppConfig."""
        with _get_config_lock(self.config_path):
            if not self.config_path.exists():
                return AppConfig()

            raw_text = self.config_path.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
            if not isinstance(parsed, Mapping):
                raise ValueError(f"Invalid config root in {self.config_path}: expected JSON object")
            return AppConfig.from_dict(parsed)

    def save(self, config: AppConfig) -> Path:
        """Normalize invariants and atomically persist config.json."""
        with _get_config_lock(self.config_path):
            config.normalize_invariants()
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n"

            tmp_name = f"{self.config_path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
            tmp_path = self.config_path.with_name(tmp_name)
            try:
                with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
                    handle.write(payload)
                    handle.flush()
                    os.fsync(handle.fileno())
                _atomic_replace(tmp_path, self.config_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            return self.config_path

    def update(self, **changes: Any) -> AppConfig:
        """Load current config, apply partial updates, validate, and save atomically."""
        with _get_config_lock(self.config_path):
            current = self.load().to_dict()
            for key, value in changes.items():
                if key not in current:
                    raise KeyError(f"Unknown configuration field: {key!r}")
                if key == "ui_preferences" and isinstance(value, Mapping):
                    merged_prefs = dict(current["ui_preferences"])
                    merged_prefs.update(value)
                    current["ui_preferences"] = merged_prefs
                elif key == "ui_preferences" and isinstance(value, UiPreferences):
                    current["ui_preferences"] = value.to_dict()
                else:
                    current[key] = value

            updated = AppConfig.from_dict(current)
            self.save(updated)
            return updated


__all__ = [
    "DEFAULT_LANGUAGE",
    "SCHEMA_VERSION",
    "VALID_LANGUAGES",
    "VALID_MODES",
    "AppConfig",
    "ConfigManager",
    "LanguageCode",
    "ModeId",
    "UiPreferences",
    "detect_system_language",
    "get_config_dir",
    "get_config_path",
    "get_data_dir",
    "get_default_output_dir",
    "get_models_dir",
    "normalize_language_code",
]
