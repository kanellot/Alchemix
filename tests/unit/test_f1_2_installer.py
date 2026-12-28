"""Unit tests for microlote F1.2: hardware detection, bootstrap, manifest, downloader, manager."""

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

from launcher.bootstrap import (  # noqa: E402
    LOCK_HASH_FILENAME,
    bootstrap_environment,
    compute_file_sha256,
    fallback_backend,
    get_venv_python,
)
from launcher.detect_hardware import (  # noqa: E402
    LINUX_KFD_FIX_CMD,
    WARN_LINUX_KFD_PERMISSIONS,
    WARN_NVIDIA_DRIVER_OUTDATED,
    GPUAdapter,
    evaluate_hardware_profile,
)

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


class TestDetectHardware(unittest.TestCase):
    """Verify deterministic hardware evaluation rules (SPEC-TECH §§2.2, 3.4)."""

    def test_nvidia_driver_outdated_degrades_on_windows_and_linux(self) -> None:
        gpu = GPUAdapter("NVIDIA RTX 4070", "nvidia", 12.0, "535.98", True, 5120)

        win = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[gpu],
        )
        self.assertEqual(win.recommended_backend, "cpu")
        self.assertEqual(win.allowed_modes, ("light",))
        self.assertIn("normal", win.mode_restrictions)
        self.assertIn("studio", win.mode_restrictions)
        self.assertEqual(win.warnings[0]["code"], WARN_NVIDIA_DRIVER_OUTDATED)

        linux = evaluate_hardware_profile(
            os_name="linux",
            arch="x86_64",
            os_version="6.8.0",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[gpu],
        )
        self.assertEqual(linux.recommended_backend, "cpu")
        self.assertEqual(linux.allowed_modes, ("light",))
        self.assertEqual(linux.warnings[0]["code"], WARN_NVIDIA_DRIVER_OUTDATED)

    def test_nvidia_compute_cap_below_7_5_falls_back_to_cpu_light(self) -> None:
        gtx_1060 = GPUAdapter(
            "NVIDIA GeForce GTX 1060 6GB", "nvidia", 6.0, "560.70", True, 5060, compute_cap="6.1"
        )
        prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=8,
            ram_total_gb=16.0,
            gpus=[gtx_1060],
        )
        self.assertEqual(prof.recommended_backend, "cpu")
        self.assertEqual(prof.allowed_modes, ("light",))

    def test_windows_amd_rocm_rdna34_and_cpu_fallback(self) -> None:
        amd_rdna3 = GPUAdapter("AMD Radeon RX 7800 XT", "amd", 16.0, "24.10", True, 4160)
        prof_rdna3 = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[amd_rdna3],
        )
        self.assertEqual(prof_rdna3.recommended_backend, "rocm")
        self.assertEqual(prof_rdna3.allowed_modes, ("light", "normal", "studio"))
        self.assertEqual(prof_rdna3.recommended_mode, "studio")

        amd_rdna4 = GPUAdapter("AMD Radeon RX 9070 XT", "amd", 16.0, "25.1", True, 4160)
        prof_rdna4 = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.26100",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[amd_rdna4],
        )
        self.assertEqual(prof_rdna4.recommended_backend, "rocm")

        amd_win10 = GPUAdapter("AMD Radeon RX 7900 XTX", "amd", 24.0, "24.10", True, 4240)
        prof_win10 = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.19045",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[amd_win10],
        )
        self.assertEqual(prof_win10.recommended_backend, "cpu")
        self.assertEqual(prof_win10.allowed_modes, ("light",))

        amd_rdna2 = GPUAdapter("AMD Radeon RX 6700 XT", "amd", 12.0, "24.10", True, 4120)
        prof_rdna2 = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[amd_rdna2],
        )
        self.assertEqual(prof_rdna2.recommended_backend, "cpu")
        self.assertEqual(prof_rdna2.allowed_modes, ("light",))

    def test_windows_intel_arc_and_gpu_priority(self) -> None:
        basic = GPUAdapter("Microsoft Basic Render Driver", "unknown", 0.0, None, False, 100)
        igpu = GPUAdapter("Intel UHD Graphics 770", "intel", 0.0, "31.0", False, 1000)
        arc = GPUAdapter("Intel Arc A770", "intel", 16.0, "32.0", True, 3160)

        prof = evaluate_hardware_profile(
            os_name="windows",
            arch="x86_64",
            os_version="10.0.22631",
            cpu_cores_physical=12,
            ram_total_gb=32.0,
            gpus=[basic, igpu, arc],
        )
        self.assertEqual(prof.selected_gpu, arc)
        self.assertEqual(prof.recommended_backend, "xpu")
        self.assertEqual(prof.allowed_modes, ("light", "normal", "studio"))
        self.assertEqual(prof.recommended_mode, "studio")
        self.assertTrue(all("Basic Render" not in g.name for g in prof.gpus))

    def test_linux_amd_kfd_permissions(self) -> None:
        amd = GPUAdapter("AMD Radeon RX 7900 XTX", "amd", 24.0, None, True, 4240)

        denied = evaluate_hardware_profile(
            os_name="linux",
            arch="x86_64",
            os_version="6.8.0",
            cpu_cores_physical=16,
            ram_total_gb=32.0,
            gpus=[amd],
            linux_kfd_accessible=False,
        )
        self.assertEqual(denied.recommended_backend, "cpu")
        self.assertEqual(denied.allowed_modes, ("light",))
        self.assertEqual(denied.warnings[0]["code"], WARN_LINUX_KFD_PERMISSIONS)
        self.assertEqual(denied.warnings[0]["actionable_cmd"], LINUX_KFD_FIX_CMD)

        allowed = evaluate_hardware_profile(
            os_name="linux",
            arch="x86_64",
            os_version="6.8.0",
            cpu_cores_physical=16,
            ram_total_gb=32.0,
            gpus=[amd],
            linux_kfd_accessible=True,
        )
        self.assertEqual(allowed.recommended_backend, "rocm")
        self.assertEqual(allowed.allowed_modes, ("light", "normal", "studio"))
        self.assertEqual(allowed.recommended_mode, "studio")
        self.assertEqual(allowed.warnings, ())

    def test_macos_arm64_memory_tiers_and_legacy_fallback(self) -> None:
        cases = [
            (8.0, "macos", ("light",), "light", False),
            (16.0, "macos", ("light", "normal"), "normal", False),
            (24.0, "macos", ("light", "normal", "studio"), "normal", True),
            (32.0, "macos", ("light", "normal", "studio"), "studio", False),
        ]
        for ram_gb, exp_backend, exp_modes, exp_rec, expect_chunk_note in cases:
            prof = evaluate_hardware_profile(
                os_name="macos",
                arch="arm64",
                os_version="14.5",
                cpu_cores_physical=10,
                ram_total_gb=ram_gb,
                gpus=[],
            )
            self.assertEqual(prof.recommended_backend, exp_backend)
            self.assertEqual(prof.allowed_modes, exp_modes)
            self.assertEqual(prof.recommended_mode, exp_rec)
            if expect_chunk_note:
                self.assertIn("chunking", prof.mode_restrictions["studio"].lower())

        x86 = evaluate_hardware_profile(
            os_name="macos",
            arch="x86_64",
            os_version="14.5",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[],
        )
        self.assertEqual(x86.recommended_backend, "cpu")
        self.assertEqual(x86.allowed_modes, ("light",))

        old_os = evaluate_hardware_profile(
            os_name="macos",
            arch="arm64",
            os_version="13.6",
            cpu_cores_physical=8,
            ram_total_gb=32.0,
            gpus=[],
        )
        self.assertEqual(old_os.recommended_backend, "cpu")
        self.assertEqual(old_os.allowed_modes, ("light",))

    def test_cuda_vram_thresholds_and_to_dict(self) -> None:
        cases = [
            (4.0, ("light",), "light", False),
            (6.0, ("light", "normal"), "normal", False),
            (8.0, ("light", "normal", "studio"), "normal", True),
            (12.0, ("light", "normal", "studio"), "studio", False),
        ]
        for vram, exp_modes, exp_rec, expect_chunk in cases:
            gpu = GPUAdapter("NVIDIA RTX", "nvidia", vram, "560.70", True, 5000)
            prof = evaluate_hardware_profile(
                os_name="windows",
                arch="x86_64",
                os_version="10.0.22631",
                cpu_cores_physical=8,
                ram_total_gb=32.0,
                gpus=[gpu],
            )
            self.assertEqual(prof.recommended_backend, "cuda")
            self.assertEqual(prof.allowed_modes, exp_modes)
            self.assertEqual(prof.recommended_mode, exp_rec)
            if expect_chunk:
                self.assertIn("chunking", prof.mode_restrictions["studio"].lower())
            payload = prof.to_dict()
            self.assertEqual(payload["recommended_backend"], "cuda")
            self.assertEqual(payload["allowed_modes"], list(exp_modes))


class TestBootstrap(unittest.TestCase):
    """Verify uv.lock hash caching and smoke-test fallback in bootstrap_environment."""

    def test_lockfile_hit_skips_sync_and_change_triggers_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "project"
            data_dir = Path(tmp) / "data"
            project_dir.mkdir()
            lock_path = project_dir / "uv.lock"
            lock_path.write_text("version = 1\n", encoding="utf-8")

            profile = evaluate_hardware_profile(
                os_name="windows",
                arch="x86_64",
                os_version="10.0",
                cpu_cores_physical=8,
                ram_total_gb=16.0,
                gpus=[GPUAdapter("NVIDIA RTX 4060", "nvidia", 8.0, "560.0", True, 5080)],
            )
            commands: list[list[str]] = []

            def runner(cmd: Any, cwd: Path | None) -> int:
                commands.append(list(cmd))
                return 0

            # First run: missing .venv triggers python install + uv sync + hash write.
            res1 = bootstrap_environment(
                project_dir=project_dir,
                data_dir=data_dir,
                profile=profile,
                command_runner=runner,
                smoke_test=lambda py, b: True,
            )
            self.assertTrue(res1.synced)
            self.assertFalse(res1.degraded)
            self.assertEqual(res1.backend, "cuda")
            self.assertEqual(len(commands), 2)
            self.assertEqual(commands[0][:3], ["uv", "python", "install"])
            self.assertEqual(
                commands[1],
                ["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"],
            )
            hash_file = data_dir / ".venv" / LOCK_HASH_FILENAME
            self.assertEqual(
                hash_file.read_text(encoding="utf-8").strip(), compute_file_sha256(lock_path)
            )

            # Second run with identical uv.lock and existing python binary skips uv sync.
            venv_python = get_venv_python(data_dir / ".venv")
            venv_python.parent.mkdir(parents=True, exist_ok=True)
            venv_python.write_text("", encoding="utf-8")
            commands.clear()
            res2 = bootstrap_environment(
                project_dir=project_dir,
                data_dir=data_dir,
                profile=profile,
                command_runner=runner,
                smoke_test=lambda py, b: True,
            )
            self.assertFalse(res2.synced)
            self.assertEqual(commands, [])

            # Modified uv.lock triggers uv sync and updates stored hash.
            lock_path.write_text("version = 2\n", encoding="utf-8")

            res3 = bootstrap_environment(
                project_dir=project_dir,
                data_dir=data_dir,
                profile=profile,
                command_runner=runner,
                smoke_test=lambda py, b: True,
            )
            self.assertTrue(res3.synced)
            self.assertEqual(
                commands,
                [["uv", "sync", "--frozen", "--no-default-groups", "--extra", "cuda"]],
            )
            self.assertEqual(
                hash_file.read_text(encoding="utf-8").strip(), compute_file_sha256(lock_path)
            )

    def test_smoke_test_failure_degrades_safely(self) -> None:
        for os_name in ("windows", "linux", "macos"):
            for backend in ("cuda", "rocm", "xpu", "macos", "cpu"):
                self.assertEqual(fallback_backend(os_name, backend), "cpu")

        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "project"
            project_dir.mkdir()
            (project_dir / "uv.lock").write_text("lock\n", encoding="utf-8")

            # Windows cuda -> cpu fallback
            win_data = Path(tmp) / "win_data"
            win_profile = evaluate_hardware_profile(
                os_name="windows",
                arch="x86_64",
                os_version="10.0",
                cpu_cores_physical=8,
                ram_total_gb=16.0,
                gpus=[GPUAdapter("NVIDIA RTX 4060", "nvidia", 8.0, "560.0", True, 5080)],
            )
            win_res = bootstrap_environment(
                project_dir=project_dir,
                data_dir=win_data,
                profile=win_profile,
                command_runner=lambda cmd, cwd: 0,
                smoke_test=lambda py, b: b == "cpu",
            )
            self.assertTrue(win_res.degraded)
            self.assertEqual(win_res.requested_backend, "cuda")
            self.assertEqual(win_res.backend, "cpu")

            # Linux cuda -> cpu fallback
            linux_profile = evaluate_hardware_profile(
                os_name="linux",
                arch="x86_64",
                os_version="6.8.0",
                cpu_cores_physical=8,
                ram_total_gb=16.0,
                gpus=[GPUAdapter("NVIDIA RTX 4060", "nvidia", 8.0, "560.0", True, 5080)],
            )
            linux_res = bootstrap_environment(
                project_dir=project_dir,
                data_dir=Path(tmp) / "linux_data",
                profile=linux_profile,
                command_runner=lambda cmd, cwd: 0,
                smoke_test=lambda py, b: b == "cpu",
            )
            self.assertTrue(linux_res.degraded)
            self.assertEqual(linux_res.backend, "cpu")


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
