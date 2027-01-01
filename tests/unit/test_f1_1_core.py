"""Unit tests for microlote F1.1: pyproject, models manifest, core errors, and config."""

from __future__ import annotations

import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from typing import ClassVar

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from alchemix.core import config, errors  # noqa: E402


class TestPyprojectConfiguration(unittest.TestCase):
    """Verify pyproject.toml metadata, Python constraint, extras, conflicts, and dev tools."""

    @classmethod
    def setUpClass(cls) -> None:
        with (ROOT / "pyproject.toml").open("rb") as handle:
            cls.pyproject = tomllib.load(handle)

    def test_version_and_python_constraint(self) -> None:
        project = self.pyproject["project"]
        self.assertEqual(project["version"], "0.1.0")
        self.assertEqual(project["requires-python"], ">=3.11,<3.13")

    def test_five_mutually_exclusive_backend_extras(self) -> None:
        expected_extras = {"cuda", "rocm", "xpu", "macos", "cpu"}
        optional_deps = self.pyproject["project"]["optional-dependencies"]
        self.assertEqual(set(optional_deps.keys()), expected_extras)
        for extra in expected_extras:
            self.assertIsInstance(optional_deps[extra], list)
            self.assertGreater(len(optional_deps[extra]), 0, f"Extra {extra!r} should not be empty")

        conflicts = self.pyproject["tool"]["uv"]["conflicts"]
        conflict_sets = [
            {entry["extra"] for entry in group if isinstance(entry, dict) and "extra" in entry}
            for group in conflicts
        ]
        self.assertIn(expected_extras, conflict_sets)

    def test_dependency_groups_exclude_pixel_baking_and_isolate_pyinstaller(self) -> None:
        dep_groups = self.pyproject["dependency-groups"]
        dev_group = dep_groups["dev"]
        packaging_group = dep_groups["packaging"]

        for removed in ("playwright", "pillow", "pyinstaller"):
            self.assertNotIn(removed, dev_group)

        self.assertIn("pyinstaller", packaging_group)

        for required in ("pytest", "pytest-asyncio", "httpx", "ruff", "mypy"):
            self.assertIn(required, dev_group)


class TestModelsManifest(unittest.TestCase):
    """Verify manifests/models_manifest.json schema, mappings, licenses, and gating."""

    @classmethod
    def setUpClass(cls) -> None:
        manifest_path = ROOT / "manifests" / "models_manifest.json"
        cls.manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    def test_top_level_schema(self) -> None:
        for key in ("manifest_version", "spec_series", "mode_task_mapping", "models"):
            self.assertIn(key, self.manifest)
        self.assertIsInstance(self.manifest["manifest_version"], str)
        self.assertIsInstance(self.manifest["spec_series"], str)
        self.assertIsInstance(self.manifest["mode_task_mapping"], dict)
        self.assertIsInstance(self.manifest["models"], list)

    def test_seven_mit_ungated_models_with_required_fields(self) -> None:
        models = self.manifest["models"]
        self.assertEqual(len(models), 7)

        required_fields = {
            "id",
            "name",
            "license",
            "gated",
            "format",
            "sample_rate",
            "stems",
            "engines",
            "size_bytes",
            "sha256",
            "requirements",
            "sources",
        }
        required_req_fields = {
            "vram_min_gb",
            "vram_recommended_gb",
            "ram_min_gb",
            "unified_mem_min_gb",
        }

        seen_ids: set[str] = set()
        for model in models:
            self.assertTrue(required_fields.issubset(model.keys()), f"Missing fields in {model}")
            model_id = model["id"]
            self.assertNotIn(model_id, seen_ids, f"Duplicate model id: {model_id}")
            seen_ids.add(model_id)

            self.assertEqual(model["license"], "MIT")
            self.assertIs(model["gated"], False)
            self.assertGreater(model["sample_rate"], 0)
            self.assertGreater(model["size_bytes"], 0)
            self.assertIsInstance(model["stems"], list)
            self.assertGreater(len(model["stems"]), 0)
            self.assertEqual(model["engines"], ["pytorch"])
            self.assertTrue(required_req_fields.issubset(model["requirements"].keys()))
            self.assertIsInstance(model["sources"], list)
            self.assertGreater(len(model["sources"]), 0)

    def test_mode_task_mapping_references_valid_models(self) -> None:
        mapping = self.manifest["mode_task_mapping"]
        model_ids = {m["id"] for m in self.manifest["models"]}
        expected_modes = {"light", "normal", "studio"}
        expected_tasks = {"acapella", "instrumental", "stems"}

        self.assertEqual(set(mapping.keys()), expected_modes)
        for mode in expected_modes:
            mode_tasks = mapping[mode]
            self.assertEqual(set(mode_tasks.keys()), expected_tasks)
            for task in expected_tasks:
                task_models = mode_tasks[task]
                self.assertIsInstance(task_models, list)
                self.assertGreater(len(task_models), 0, f"Empty task list for {mode}.{task}")
                for model_id in task_models:
                    self.assertIn(
                        model_id, model_ids, f"Unknown model {model_id!r} in {mode}.{task}"
                    )


class TestCoreErrors(unittest.TestCase):
    """Verify domain error/warning codes, HTTP statuses, registry, and to_dict contract."""

    EXPECTED_SPECS: ClassVar[dict[str, tuple[int, bool]]] = {
        errors.ERR_NO_INTERNET: (503, False),
        errors.ERR_ASSET_UNREACHABLE: (502, False),
        errors.ERR_CHECKSUM_MISMATCH: (502, False),
        errors.ERR_INSUFFICIENT_DISK_SPACE: (507, False),
        errors.ERR_AUDIO_UNSUPPORTED_OR_CORRUPT: (422, False),
        errors.ERR_NO_MODE_INSTALLED: (409, False),
        errors.ERR_MODE_INCOMPLETE: (409, False),
        errors.ERR_INFERENCE_OOM: (500, False),
        errors.WARN_NVIDIA_DRIVER_OUTDATED: (200, True),
        errors.WARN_LINUX_KFD_PERMISSIONS: (200, True),
    }

    def test_registry_contains_exact_ten_codes_with_spec_statuses(self) -> None:
        err_codes = [c for c in self.EXPECTED_SPECS if c.startswith("ERR_")]
        warn_codes = [c for c in self.EXPECTED_SPECS if c.startswith("WARN_")]
        self.assertEqual(len(err_codes), 8)
        self.assertEqual(len(warn_codes), 2)
        self.assertEqual(set(errors.ERROR_REGISTRY.keys()), set(self.EXPECTED_SPECS.keys()))

        for code, (expected_status, expected_is_warning) in self.EXPECTED_SPECS.items():
            exc_cls = errors.ERROR_REGISTRY[code]
            instance = exc_cls("test message", details={"k": "v"})
            self.assertEqual(instance.error_code, code)
            self.assertEqual(instance.http_status, expected_status)
            self.assertIs(instance.is_warning, expected_is_warning)
            self.assertTrue(instance.i18n_key.startswith("errors."))
            self.assertIsInstance(instance, errors.AlchemixError)
            if expected_is_warning:
                self.assertIsInstance(instance, errors.AlchemixWarning)

    def test_to_dict_contract_and_defensive_copy(self) -> None:
        original_details = {"mode": "studio", "missing": ["a.ckpt"]}
        err = errors.ModeIncompleteError(details=original_details)
        payload = err.to_dict()

        self.assertEqual(set(payload.keys()), {"error_code", "i18n_key", "details"})
        self.assertEqual(payload["error_code"], errors.ERR_MODE_INCOMPLETE)
        self.assertEqual(payload["i18n_key"], "errors.mode_incomplete")
        self.assertEqual(payload["details"], original_details)

        # Mutating caller dict or returned dict must not mutate exception state.
        original_details["mode"] = "mutated"
        payload["details"]["extra"] = True
        self.assertEqual(err.details, {"mode": "studio", "missing": ["a.ckpt"]})

    def test_base_error_defaults_and_overrides(self) -> None:
        default_err = errors.AlchemixError()
        self.assertEqual(default_err.error_code, "ERR_INTERNAL")
        self.assertEqual(default_err.http_status, 500)
        self.assertEqual(default_err.to_dict()["details"], {})

        custom_err = errors.AlchemixError(
            "custom",
            error_code="ERR_CUSTOM",
            http_status=418,
            i18n_key="errors.custom",
            details={"reason": "teapot"},
        )
        self.assertEqual(custom_err.error_code, "ERR_CUSTOM")
        self.assertEqual(custom_err.http_status, 418)
        self.assertEqual(
            custom_err.to_dict(),
            {
                "error_code": "ERR_CUSTOM",
                "i18n_key": "errors.custom",
                "details": {"reason": "teapot"},
            },
        )


class TestCoreConfig(unittest.TestCase):
    """Verify AppConfig invariants, UiPreferences bounds, and ConfigManager atomic I/O."""

    def test_app_config_defaults(self) -> None:
        cfg = config.AppConfig()
        self.assertIn(cfg.language, config.VALID_LANGUAGES)
        self.assertEqual(cfg.language, config.detect_system_language())
        self.assertEqual(cfg.schema_version, "0.1.1")
        self.assertIs(cfg.onboarding_completed, False)
        self.assertIsNone(cfg.active_backend)
        self.assertIsNone(cfg.active_mode)
        self.assertEqual(cfg.installed_modes, [])
        self.assertTrue(cfg.output_dir.strip())
        self.assertIsInstance(cfg.ui_preferences, config.UiPreferences)

    def test_schema_version_none_and_missing_fallback(self) -> None:
        cfg_none = config.AppConfig.from_dict({"schema_version": None})
        cfg_missing = config.AppConfig.from_dict({})
        self.assertEqual(cfg_none.schema_version, "0.1.1")
        self.assertEqual(cfg_missing.schema_version, "0.1.1")

    def test_language_validation(self) -> None:
        for lang in ("cat", "es", "en"):
            cfg = config.AppConfig(language=lang)
            self.assertEqual(cfg.language, lang)

        with self.assertRaises(ValueError):
            config.AppConfig(language="fr")  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            config.AppConfig.from_dict({"language": "de"})

    def test_active_mode_and_installed_modes_invariants(self) -> None:
        # Empty installed_modes forces active_mode to None even if provided.
        cfg_empty = config.AppConfig(installed_modes=[], active_mode="light")
        self.assertEqual(cfg_empty.installed_modes, [])
        self.assertIsNone(cfg_empty.active_mode)

        # Non-empty installed_modes with active_mode=None selects first installed mode.
        cfg_auto = config.AppConfig(installed_modes=["normal", "studio"], active_mode=None)
        self.assertEqual(cfg_auto.active_mode, "normal")

        # active_mode not in installed_modes falls back to first installed mode.
        cfg_mismatch = config.AppConfig(installed_modes=["normal", "studio"], active_mode="light")
        self.assertEqual(cfg_mismatch.active_mode, "normal")

        # Duplicate modes are deduplicated preserving order.
        cfg_dedupe = config.AppConfig(
            installed_modes=["studio", "light", "studio", "light"],
            active_mode="light",
        )
        self.assertEqual(cfg_dedupe.installed_modes, ["studio", "light"])
        self.assertEqual(cfg_dedupe.active_mode, "light")

        # Invalid modes raise ValueError.
        with self.assertRaises(ValueError):
            config.AppConfig(installed_modes=["ultra"])  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            config.AppConfig(installed_modes=["light"], active_mode="ultra")  # type: ignore[arg-type]

    def test_ui_preferences_bounds(self) -> None:
        prefs_min = config.UiPreferences(volume=0.0, window_width=1, window_height=1)
        prefs_max = config.UiPreferences(volume=1.0, window_width=3840, window_height=2160)
        self.assertEqual(prefs_min.volume, 0.0)
        self.assertEqual(prefs_max.volume, 1.0)

        for bad_volume in (-0.01, 1.01, 2.0):
            with self.assertRaises(ValueError):
                config.UiPreferences(volume=bad_volume)

        for bad_dim in (0, -100):
            with self.assertRaises(ValueError):
                config.UiPreferences(window_width=bad_dim)
            with self.assertRaises(ValueError):
                config.UiPreferences(window_height=bad_dim)

    def test_config_manager_atomic_save_reload_and_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config_path = Path(tmp) / "nested" / "config.json"
            manager = config.ConfigManager(config_path)

            # Missing file returns defaults without creating file.
            default_cfg = manager.load()
            self.assertIn(default_cfg.language, config.VALID_LANGUAGES)
            self.assertEqual(default_cfg.language, config.detect_system_language())
            self.assertFalse(config_path.exists())

            # Atomic save creates parents, persists JSON, and leaves no *.tmp files.
            saved_cfg = config.AppConfig(
                language="cat",
                onboarding_completed=True,
                active_backend="cpu",
                installed_modes=["light", "normal"],
                active_mode="normal",
                output_dir=str(Path(tmp) / "out"),
                ui_preferences=config.UiPreferences(
                    volume=0.75, window_width=1440, window_height=900
                ),
            )
            returned_path = manager.save(saved_cfg)
            self.assertEqual(returned_path, config_path)
            self.assertTrue(config_path.exists())
            self.assertEqual(list(config_path.parent.glob("*.tmp")), [])

            # Reload matches saved configuration.
            reloaded = manager.load()
            self.assertEqual(reloaded.to_dict(), saved_cfg.to_dict())

            # Partial update merges ui_preferences and enforces invariants.
            updated = manager.update(
                language="en",
                installed_modes=["studio"],
                ui_preferences={"volume": 0.5},
            )
            self.assertEqual(updated.language, "en")
            self.assertEqual(updated.installed_modes, ["studio"])
            self.assertEqual(updated.active_mode, "studio")
            self.assertEqual(updated.ui_preferences.volume, 0.5)
            self.assertEqual(updated.ui_preferences.window_width, 1440)
            self.assertEqual(updated.ui_preferences.window_height, 900)
            self.assertEqual(list(config_path.parent.glob("*.tmp")), [])

            # Update with UiPreferences instance replaces preferences cleanly.
            updated_prefs = manager.update(
                ui_preferences=config.UiPreferences(
                    volume=0.2, window_width=1024, window_height=768
                )
            )
            self.assertEqual(
                updated_prefs.ui_preferences.to_dict(),
                {
                    "volume": 0.2,
                    "window_width": 1024,
                    "window_height": 768,
                },
            )

            # Unknown field rejected.
            with self.assertRaises(KeyError):
                manager.update(nonexistent_field=123)

            # Non-object JSON root rejected on load.
            config_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                manager.load()


if __name__ == "__main__":
    unittest.main()
