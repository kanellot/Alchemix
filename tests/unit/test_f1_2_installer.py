"""Unit tests for microlote F1.2: manifest, downloader, and manager."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.core.errors import (  # noqa: E402
    ERR_ASSET_UNREACHABLE,
    ERR_CHECKSUM_MISMATCH,
    ERR_INSUFFICIENT_DISK_SPACE,
    ERR_NO_INTERNET,
    AssetUnreachableError,
    ChecksumMismatchError,
    InsufficientDiskSpaceError,
    ModeIncompleteError,
    NoInternetError,
)
from alchemix.installer.downloader import (  # noqa: E402
    DownloadCancelledError,
    ResilientDownloader,
    cleanup_part_files,
)
from alchemix.installer.manager import ModeManager  # noqa: E402
from alchemix.installer.manifest import (  # noqa: E402
    ModelEntry,
    ModelRequirements,
    ModelsManifest,
    ModelSource,
    load_manifest,
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_test_manifest(
    *,
    payloads: dict[str, bytes],
    multi_source: bool = False,
) -> ModelsManifest:
    """Build a small valid ModelsManifest with real SHA-256 digests."""
    reqs = ModelRequirements(
        vram_min_gb=0.0,
        vram_recommended_gb=4.0,
        ram_min_gb=8.0,
        unified_mem_min_gb=8.0,
    )

    def _entry(model_id: str, filename: str) -> ModelEntry:
        data = payloads[model_id]
        sources: list[ModelSource] = [
            ModelSource(type="url", filename=filename, url=f"https://mirror1.invalid/{filename}")
        ]
        if multi_source:
            sources.append(
                ModelSource(
                    type="url",
                    filename=filename,
                    url=f"https://mirror2.invalid/{filename}",
                )
            )
        return ModelEntry(
            id=model_id,
            name=model_id,
            license="MIT",
            gated=False,
            format="ckpt",
            sample_rate=44100,
            stems=("vocals",),
            engines=("pytorch",),
            size_bytes=len(data),
            sha256=_sha256_bytes(data),
            requirements=reqs,
            sources=tuple(sources),
        )

    models = {
        "m_shared": _entry("m_shared", "shared.ckpt"),
        "m_light_stems": _entry("m_light_stems", "light_stems.ckpt"),
        "m_normal_voc": _entry("m_normal_voc", "normal_voc.ckpt"),
        "m_normal_stems": _entry("m_normal_stems", "normal_stems.ckpt"),
        "m_studio_voc": _entry("m_studio_voc", "studio_voc.ckpt"),
        "m_studio_stems": _entry("m_studio_stems", "studio_stems.ckpt"),
    }
    return ModelsManifest(
        manifest_version="0.1.0",
        spec_series="0.1",
        mode_task_mapping={
            "light": {
                "acapella": ("m_shared",),
                "instrumental": ("m_shared",),
                "stems": ("m_light_stems",),
            },
            "normal": {
                "acapella": ("m_normal_voc",),
                "instrumental": ("m_shared",),
                "stems": ("m_normal_stems",),
            },
            "studio": {
                "acapella": ("m_studio_voc",),
                "instrumental": ("m_studio_voc", "m_shared"),
                "stems": ("m_studio_stems",),
            },
        },
        models=models,
    )


class TestManifest(unittest.TestCase):
    """Verify manifest loading, MIT/ungated policy enforcement, and intramode dedup."""

    def test_real_manifest_intramode_dedup_only(self) -> None:
        manifest = load_manifest()
        light_ids = [m.id for m in manifest.get_mode_models("light")]
        normal_ids = [m.id for m in manifest.get_mode_models("normal")]
        studio_ids = [m.id for m in manifest.get_mode_models("studio")]

        self.assertEqual(light_ids, ["mdx23c_instvoc_hq", "htdemucs_v4"])
        self.assertEqual(
            normal_ids,
            ["mel_band_roformer_vocals", "mel_band_roformer_inst", "htdemucs_6s"],
        )
        self.assertEqual(
            studio_ids,
            ["bs_roformer_viperx_1297", "mel_band_roformer_inst", "bs_roformer_sw_6s"],
        )
        # Same model appears in both normal and studio (no cross-mode dedup).
        self.assertIn("mel_band_roformer_inst", normal_ids)
        self.assertIn("mel_band_roformer_inst", studio_ids)

    def test_rejects_non_mit_license_and_gated_models(self) -> None:
        base_model = json.loads(
            (ROOT / "manifests" / "models_manifest.json").read_text(encoding="utf-8")
        )
        with tempfile.TemporaryDirectory() as tmp:
            bad_lic = json.loads(json.dumps(base_model))
            bad_lic["models"][0]["license"] = "Apache-2.0"
            bad_lic_path = Path(tmp) / "bad_lic.json"
            bad_lic_path.write_text(json.dumps(bad_lic), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_manifest(bad_lic_path)

            gated = json.loads(json.dumps(base_model))
            gated["models"][0]["gated"] = True
            gated_path = Path(tmp) / "gated.json"
            gated_path.write_text(json.dumps(gated), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_manifest(gated_path)


class TestResilientDownloader(unittest.TestCase):
    """Verify disk space preflight, atomic .part replacement, SHA-256 fallback, and cleanup."""

    def setUp(self) -> None:
        self.payloads = {
            "m_shared": b"shared-weights-bytes",
            "m_light_stems": b"light-stems-bytes",
            "m_normal_voc": b"normal-voc-bytes",
            "m_normal_stems": b"normal-stems-bytes",
            "m_studio_voc": b"studio-voc-bytes",
            "m_studio_stems": b"studio-stems-bytes",
        }
        self.manifest = _make_test_manifest(payloads=self.payloads, multi_source=True)

    def test_disk_space_preflight_blocks_before_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            called = False

            def fetch_fn(*args: Any) -> None:
                nonlocal called
                called = True

            total_light = len(self.payloads["m_shared"]) + len(self.payloads["m_light_stems"])
            too_small = int(total_light * 1.5) - 1
            downloader = ResilientDownloader(
                self.manifest,
                Path(tmp) / "models",
                disk_free_fn=lambda _: too_small,
                fetch_fn=fetch_fn,
            )
            with self.assertRaises(InsufficientDiskSpaceError) as ctx:
                downloader.download_mode("light", is_new_mode=True)
            self.assertEqual(ctx.exception.error_code, ERR_INSUFFICIENT_DISK_SPACE)
            self.assertEqual(ctx.exception.http_status, 507)
            self.assertFalse(called)

    def test_atomic_download_sha256_and_mirror_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            attempts: list[tuple[str, str]] = []

            def fetch_fn(
                model: ModelEntry,
                source: ModelSource,
                part_path: Path,
                cancel_event: threading.Event,
                on_chunk: Any,
            ) -> None:
                attempts.append((model.id, source.url or ""))
                part_path.parent.mkdir(parents=True, exist_ok=True)
                # Corrupt first mirror for m_shared so downloader must fall back to mirror2.
                if model.id == "m_shared" and "mirror1" in (source.url or ""):
                    data = b"corrupted-data"
                else:
                    data = self.payloads[model.id]
                part_path.write_bytes(data)
                on_chunk(len(data))

            downloader = ResilientDownloader(
                self.manifest,
                models_dir,
                disk_free_fn=lambda _: 10**9,
                fetch_fn=fetch_fn,
            )
            progress_events: list[dict[str, Any]] = []
            downloader.download_mode("light", is_new_mode=True, on_progress=progress_events.append)

            self.assertTrue((models_dir / "light" / "m_shared" / "shared.ckpt").is_file())
            self.assertTrue((models_dir / "light" / "m_light_stems" / "light_stems.ckpt").is_file())
            self.assertEqual(list(models_dir.rglob("*.part")), [])
            self.assertEqual(attempts[0], ("m_shared", "https://mirror1.invalid/shared.ckpt"))
            self.assertEqual(attempts[1], ("m_shared", "https://mirror2.invalid/shared.ckpt"))
            self.assertEqual(progress_events[-1]["stage"], "completed")

    def test_checksum_mismatch_unreachable_and_no_internet_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"

            def bad_hash_fetch(model: Any, source: Any, part: Path, *_: Any) -> None:
                part.parent.mkdir(parents=True, exist_ok=True)
                part.write_bytes(b"always-wrong")

            dl_hash = ResilientDownloader(
                self.manifest, models_dir, disk_free_fn=lambda _: 10**9, fetch_fn=bad_hash_fetch
            )
            with self.assertRaises(ChecksumMismatchError) as ctx_hash:
                dl_hash.download_mode("light", is_new_mode=True)
            self.assertEqual(ctx_hash.exception.error_code, ERR_CHECKSUM_MISMATCH)
            self.assertEqual(list(models_dir.rglob("*.part")), [])

            def unreachable_fetch(*_: Any) -> None:
                raise AssetUnreachableError("404")

            dl_404 = ResilientDownloader(
                self.manifest, models_dir, disk_free_fn=lambda _: 10**9, fetch_fn=unreachable_fetch
            )
            with self.assertRaises(AssetUnreachableError) as ctx_404:
                dl_404.download_mode("light", is_new_mode=True)
            self.assertEqual(ctx_404.exception.error_code, ERR_ASSET_UNREACHABLE)

            def offline_fetch(*_: Any) -> None:
                raise NoInternetError("offline")

            dl_net = ResilientDownloader(
                self.manifest, models_dir, disk_free_fn=lambda _: 10**9, fetch_fn=offline_fetch
            )
            with self.assertRaises(NoInternetError) as ctx_net:
                dl_net.download_mode("light", is_new_mode=True)
            self.assertEqual(ctx_net.exception.error_code, ERR_NO_INTERNET)

    def test_cancellation_cleanup_and_startup_orphan_part_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            cancel_event = threading.Event()

            def cancel_midway(
                model: ModelEntry,
                source: ModelSource,
                part_path: Path,
                ev: threading.Event,
                on_chunk: Any,
            ) -> None:
                part_path.parent.mkdir(parents=True, exist_ok=True)
                if model.id == "m_shared":
                    data = self.payloads[model.id]
                    part_path.write_bytes(data)
                    on_chunk(len(data))
                    return
                part_path.write_bytes(b"partial")
                ev.set()

            downloader = ResilientDownloader(
                self.manifest,
                models_dir,
                disk_free_fn=lambda _: 10**9,
                fetch_fn=cancel_midway,
            )
            with self.assertRaises(DownloadCancelledError):
                downloader.download_mode("light", is_new_mode=True, cancel_event=cancel_event)
            # Partial mode directory removed cleanly on new-mode cancellation.
            self.assertFalse((models_dir / "light").exists())

            # Startup orphan *.part cleanup leaves real files intact.
            orphan = models_dir / "normal" / "m_normal_voc" / "normal_voc.ckpt.part"
            keep = models_dir / "normal" / "m_normal_voc" / "normal_voc.ckpt"
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_bytes(b"stale")
            keep.write_bytes(b"valid")
            removed = cleanup_part_files(models_dir)
            self.assertEqual(removed, 1)
            self.assertFalse(orphan.exists())
            self.assertTrue(keep.exists())


class TestModeManager(unittest.TestCase):
    """Verify isolated mode lifecycle: summary, install, activate, repair, delete."""

    def setUp(self) -> None:
        self.payloads = {
            "m_shared": b"shared-weights-bytes",
            "m_light_stems": b"light-stems-bytes",
            "m_normal_voc": b"normal-voc-bytes",
            "m_normal_stems": b"normal-stems-bytes",
            "m_studio_voc": b"studio-voc-bytes",
            "m_studio_stems": b"studio-stems-bytes",
        }
        self.manifest = _make_test_manifest(payloads=self.payloads)

    def _make_manager(self, tmp_path: Path) -> tuple[ModeManager, ConfigManager, list[str]]:
        cfg_mgr = ConfigManager(tmp_path / "config.json")
        models_dir = tmp_path / "models"
        fetched: list[str] = []

        def fetch_fn(
            model: ModelEntry,
            source: ModelSource,
            part_path: Path,
            cancel_event: threading.Event,
            on_chunk: Any,
        ) -> None:
            fetched.append(model.id)
            part_path.parent.mkdir(parents=True, exist_ok=True)
            data = self.payloads[model.id]
            part_path.write_bytes(data)
            on_chunk(len(data))

        downloader = ResilientDownloader(
            self.manifest,
            models_dir,
            disk_free_fn=lambda _: 10**9,
            fetch_fn=fetch_fn,
        )
        return (
            ModeManager(cfg_mgr, self.manifest, models_dir, downloader=downloader),
            cfg_mgr,
            fetched,
        )

    def test_summary_install_activate_repair_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr, cfg_mgr, fetched = self._make_manager(Path(tmp))

            # Initial summary: all modes not_installed, no global total or keep_previous_modes.
            initial_summary = mgr.get_modes_summary()
            self.assertEqual([s["mode"] for s in initial_summary], ["light", "normal", "studio"])
            for entry in initial_summary:
                self.assertEqual(entry["status"], "not_installed")
                self.assertEqual(entry["disk_bytes"], 0)
                self.assertNotIn("keep_previous_modes", entry)
                self.assertNotIn("total_disk_bytes", entry)

            # Activating uninstalled mode fails with ModeIncompleteError (409).
            with self.assertRaises(ModeIncompleteError) as ctx_uninstalled:
                mgr.activate_mode("light")
            self.assertEqual(ctx_uninstalled.exception.http_status, 409)

            # Install light -> active_mode becomes light.
            mgr.install_mode("light")
            cfg = cfg_mgr.load()
            self.assertEqual(cfg.installed_modes, ["light"])
            self.assertEqual(cfg.active_mode, "light")

            # Install normal -> keeps light untouched and keeps active_mode == light.
            mgr.install_mode("normal")
            cfg = cfg_mgr.load()
            self.assertEqual(cfg.installed_modes, ["light", "normal"])
            self.assertEqual(cfg.active_mode, "light")

            # Activate normal succeeds.
            activated = mgr.activate_mode("normal")
            self.assertEqual(activated["active_mode"], "normal")

            # Corrupt one file in light -> incomplete, activate fails with 409.
            light_shared = mgr.mode_dir("light") / "m_shared" / "shared.ckpt"
            light_shared.write_bytes(b"corrupt")
            status, missing = mgr.validate_mode_integrity("light")
            self.assertEqual(status, "incomplete")
            self.assertEqual(missing, ["m_shared"])
            with self.assertRaises(ModeIncompleteError):
                mgr.activate_mode("light")

            # Repair light redownloads ONLY m_shared.
            fetched.clear()
            mgr.repair_mode("light")
            self.assertEqual(fetched, ["m_shared"])
            self.assertEqual(mgr.validate_mode_integrity("light"), ("installed", []))

            # Delete active mode (normal) -> promotes remaining mode (light).
            del_normal = mgr.delete_mode("normal")
            self.assertGreater(del_normal["freed_bytes"], 0)
            self.assertEqual(del_normal["installed_modes"], ["light"])
            self.assertEqual(del_normal["active_mode"], "light")
            self.assertFalse(mgr.mode_dir("normal").exists())
            self.assertTrue(mgr.mode_dir("light").exists())

            # Delete last remaining mode (light) -> installed_modes=[], active_mode=None.
            del_light = mgr.delete_mode("light")
            self.assertGreater(del_light["freed_bytes"], 0)
            self.assertEqual(del_light["installed_modes"], [])
            self.assertIsNone(del_light["active_mode"])
            self.assertFalse(mgr.mode_dir("light").exists())


if __name__ == "__main__":
    unittest.main()
