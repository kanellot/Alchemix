"""Unit tests for Windows atomic config persistence retries and concurrency (E08.2 / B01)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

# Ensure src/ is importable when running via bare `python -m unittest`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from alchemix.core import config as config_module  # noqa: E402
from alchemix.core.config import (  # noqa: E402
    _REPLACE_BASE_DELAY_S,
    _REPLACE_MAX_ATTEMPTS,
    _REPLACE_MAX_DELAY_S,
    AppConfig,
    ConfigManager,
    LanguageCode,
    ModeId,
)


class _SharingViolationError(OSError):
    """Cross-platform OSError carrying Windows ERROR_SHARING_VIOLATION (32)."""

    winerror = 32


class TestConfigPersistenceWindows(unittest.TestCase):
    """Verify bounded Windows file-lock retries, cleanup, and multi-thread safety."""

    def test_save_retries_transient_permission_error_and_succeeds(self) -> None:
        real_replace = os.replace
        sleep_calls: list[float] = []
        attempts = 0

        def flaky_replace(src: Path | str, dst: Path | str) -> None:
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise PermissionError(13, "Access is denied", str(dst))
            real_replace(src, dst)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            manager = ConfigManager(config_path)
            cfg = AppConfig(
                language="en",
                onboarding_completed=True,
                installed_modes=["light", "studio"],
                active_mode="studio",
            )

            with (
                mock.patch.object(config_module.os, "replace", side_effect=flaky_replace),
                mock.patch.object(
                    config_module.time,
                    "sleep",
                    side_effect=lambda delay: sleep_calls.append(float(delay)),
                ),
            ):
                saved_path = manager.save(cfg)

            self.assertEqual(saved_path, config_path)
            self.assertEqual(attempts, 3)
            expected_delays = [
                min(_REPLACE_BASE_DELAY_S * 1, _REPLACE_MAX_DELAY_S),
                min(_REPLACE_BASE_DELAY_S * 2, _REPLACE_MAX_DELAY_S),
            ]
            self.assertEqual(sleep_calls, expected_delays)
            self.assertTrue(all(0.0 < d <= _REPLACE_MAX_DELAY_S for d in sleep_calls))

            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])
            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertEqual(parsed["language"], "en")
            self.assertEqual(parsed["active_mode"], "studio")
            self.assertTrue(parsed["onboarding_completed"])

    def test_save_retries_transient_winerror_32_and_succeeds(self) -> None:
        real_replace = os.replace
        sleep_calls: list[float] = []
        attempts = 0

        def flaky_replace(src: Path | str, dst: Path | str) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise _SharingViolationError(
                    "The process cannot access the file because it is in use"
                )
            real_replace(src, dst)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            manager = ConfigManager(config_path)

            with (
                mock.patch.object(config_module.os, "replace", side_effect=flaky_replace),
                mock.patch.object(
                    config_module.time,
                    "sleep",
                    side_effect=lambda delay: sleep_calls.append(float(delay)),
                ),
            ):
                manager.save(AppConfig(language="cat"))

            self.assertEqual(attempts, 2)
            self.assertEqual(sleep_calls, [min(_REPLACE_BASE_DELAY_S, _REPLACE_MAX_DELAY_S)])
            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])
            self.assertEqual(manager.load().language, "cat")

    def test_save_exhausted_permission_error_raises_cleans_tmp_and_no_trailing_sleep(self) -> None:
        sleep_calls: list[float] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            manager = ConfigManager(config_path)
            manager.save(AppConfig(language="es"))

            with (
                mock.patch.object(
                    config_module.os,
                    "replace",
                    side_effect=PermissionError(13, "Locked by AV"),
                ) as replace_mock,
                mock.patch.object(
                    config_module.time,
                    "sleep",
                    side_effect=lambda delay: sleep_calls.append(float(delay)),
                ),
                self.assertRaises(PermissionError),
            ):
                manager.save(AppConfig(language="en"))

            self.assertEqual(replace_mock.call_count, _REPLACE_MAX_ATTEMPTS)
            expected_delays = [
                min(_REPLACE_BASE_DELAY_S * (attempt + 1), _REPLACE_MAX_DELAY_S)
                for attempt in range(_REPLACE_MAX_ATTEMPTS - 1)
            ]
            self.assertEqual(sleep_calls, expected_delays)
            self.assertEqual(len(sleep_calls), _REPLACE_MAX_ATTEMPTS - 1)
            self.assertTrue(all(d <= _REPLACE_MAX_DELAY_S for d in sleep_calls))
            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])
            self.assertEqual(manager.load().language, "es")

    def test_save_exhausted_winerror_32_raises_cleans_tmp_and_no_trailing_sleep(self) -> None:
        sleep_calls: list[float] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            manager = ConfigManager(config_path)

            with (
                mock.patch.object(
                    config_module.os,
                    "replace",
                    side_effect=_SharingViolationError("Sharing violation"),
                ) as replace_mock,
                mock.patch.object(
                    config_module.time,
                    "sleep",
                    side_effect=lambda delay: sleep_calls.append(float(delay)),
                ),
                self.assertRaises(OSError) as ctx,
            ):
                manager.save(AppConfig(language="en"))

            self.assertEqual(getattr(ctx.exception, "winerror", None), 32)
            self.assertEqual(replace_mock.call_count, _REPLACE_MAX_ATTEMPTS)
            self.assertEqual(len(sleep_calls), _REPLACE_MAX_ATTEMPTS - 1)
            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])
            self.assertFalse(config_path.exists())

    def test_save_non_retryable_oserror_raises_immediately_without_sleep(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            manager = ConfigManager(config_path)

            with (
                mock.patch.object(
                    config_module.os,
                    "replace",
                    side_effect=FileNotFoundError(2, "Missing directory"),
                ) as replace_mock,
                mock.patch.object(config_module.time, "sleep") as sleep_mock,
                self.assertRaises(FileNotFoundError),
            ):
                manager.save(AppConfig())

            self.assertEqual(replace_mock.call_count, 1)
            self.assertEqual(sleep_mock.call_count, 0)
            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])

    def test_concurrent_load_save_and_update_across_instances(self) -> None:
        num_threads = 8
        iterations = 15
        languages: tuple[LanguageCode, ...] = ("cat", "es", "en")
        modes: tuple[ModeId, ...] = ("light", "normal", "studio")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            config_path = tmp_dir / "config.json"
            seed_manager = ConfigManager(config_path)
            seed_manager.save(
                AppConfig(
                    language="es",
                    installed_modes=["light", "normal", "studio"],
                    active_mode="light",
                )
            )

            barrier = threading.Barrier(num_threads)
            errors: list[BaseException] = []
            errors_lock = threading.Lock()

            def worker(thread_idx: int) -> None:
                manager = ConfigManager(config_path)
                try:
                    barrier.wait(timeout=10.0)
                    for step in range(iterations):
                        lang = languages[(thread_idx + step) % len(languages)]
                        mode = modes[(thread_idx + step) % len(modes)]
                        volume = round(0.1 + 0.05 * ((thread_idx + step) % 10), 2)
                        if step % 5 == 0:
                            manager.save(
                                AppConfig(
                                    language=lang,
                                    onboarding_completed=bool(step % 2),
                                    installed_modes=["light", "normal", "studio"],
                                    active_mode=mode,
                                    ui_preferences=seed_manager.load().ui_preferences,
                                )
                            )
                        else:
                            manager.update(
                                language=lang,
                                active_mode=mode,
                                ui_preferences={"volume": volume},
                            )
                        loaded = manager.load()
                        self.assertIn(loaded.language, languages)
                        self.assertIn(loaded.active_mode, modes)
                except BaseException as exc:  # pragma: no cover - captured for assertion
                    with errors_lock:
                        errors.append(exc)

            threads = [
                threading.Thread(target=worker, args=(idx,), name=f"cfg-worker-{idx}")
                for idx in range(num_threads)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30.0)
                self.assertFalse(thread.is_alive(), f"Thread {thread.name} did not finish")

            self.assertEqual(errors, [])
            self.assertEqual(list(tmp_dir.glob("*.tmp")), [])
            self.assertTrue(config_path.exists())

            parsed = json.loads(config_path.read_text(encoding="utf-8"))
            self.assertIsInstance(parsed, dict)
            final_cfg = ConfigManager(config_path).load()
            self.assertEqual(final_cfg.installed_modes, ["light", "normal", "studio"])
            self.assertIn(final_cfg.active_mode, modes)
            self.assertIn(final_cfg.language, languages)


if __name__ == "__main__":
    unittest.main()
