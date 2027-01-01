"""F2.1 End-to-End Integration Suite for Alchemix v0.1.

Covers:
1. Full lifecycle: ConfigManager -> evaluate_hardware_profile -> load_manifest ->
   ModeManager install / validate_mode_integrity / repair / activate / delete (to 0 modes).
2. Audio + Job E2E: AudioService / write_wav_pcm24 -> load_audio -> get_peaks ->
   parse_byte_range (HTTP 206) -> real spawn subprocess JobManager -> atomic commit +
   anti-collision `_1` + PCM-24 WAV verification.
3. Deduplicated cancellation event: `job.cancelled` emitted at most once per cancelled job
   with zero `.tmp_*` residues.
4. UI Vector SVG + Event-Driven WebGL contract: `python scripts/bake_ui_assets.py --check`
   exits 0, `bake_manifest.json` uses `vector_svg_and_webgl`, zero `.png`/`.webp` raster
   tiles remain in `frontend/public/assets/ui/` or `frontend/src/styles/theme-bg2.css`,
   and the Phase 3 graphics modules exist with zero `requestAnimationFrame()` loops.
5. Build & Install security: `scripts/build_local.py` builds `< 80 MB` zip +
   `SHA256SUMS.txt`, rejects zip-slip (`../evil.txt`) in `install_local_bundle()`, and
   preserves `models/`, `config.json`, and `.venv`.
6. Repository `LICENSE` exists and contains MIT License text.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
SCRIPTS_DIR = ROOT / "scripts"
for entry in (str(ROOT), str(SRC_DIR), str(SCRIPTS_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import build_local  # noqa: E402
from alchemix.audio_io import (  # noqa: E402
    DEFAULT_PEAK_PAIRS,
    AudioService,
    parse_byte_range,
    write_wav_pcm24,
)
from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.core.errors import ModeIncompleteError, NoModeInstalledError  # noqa: E402
from alchemix.core.jobs import OUTPUT_SAMPLE_RATE, JobManager  # noqa: E402
from alchemix.installer.downloader import ResilientDownloader  # noqa: E402
from alchemix.installer.manager import ModeManager  # noqa: E402
from alchemix.installer.manifest import (  # noqa: E402
    ModelEntry,
    ModelRequirements,
    ModelsManifest,
    ModelSource,
    load_manifest,
)
from alchemix.platform.hardware import GPUAdapter, evaluate_hardware_profile  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _generate_sine_stereo(
    num_frames: int, sample_rate: int = OUTPUT_SAMPLE_RATE
) -> list[list[float]]:
    left = [0.45 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate) for i in range(num_frames)]
    right = [0.45 * math.cos(2.0 * math.pi * 440.0 * i / sample_rate) for i in range(num_frames)]
    return [left, right]


def _make_e2e_manifest(payloads: dict[str, bytes]) -> ModelsManifest:
    """Build a lightweight manifest matching v0.1 mode/task ids with real SHA-256 digests."""
    reqs = ModelRequirements(0.0, 4.0, 8.0, 8.0)

    def _entry(model_id: str, filename: str, stems: tuple[str, ...]) -> ModelEntry:
        data = payloads[model_id]
        return ModelEntry(
            id=model_id,
            name=model_id,
            license="MIT",
            gated=False,
            format="ckpt",
            sample_rate=OUTPUT_SAMPLE_RATE,
            stems=stems,
            engines=("pytorch",),
            size_bytes=len(data),
            sha256=_sha256_bytes(data),
            requirements=reqs,
            sources=(
                ModelSource(
                    type="url", filename=filename, url=f"https://mirror.invalid/{filename}"
                ),
            ),
        )

    models = {
        "mdx23c_instvoc_hq": _entry("mdx23c_instvoc_hq", "mdx.ckpt", ("vocals", "instrumental")),
        "htdemucs_v4": _entry("htdemucs_v4", "htdemucs.th", ("vocals", "drums", "bass", "other")),
        "mel_band_roformer_vocals": _entry("mel_band_roformer_vocals", "mbr_voc.ckpt", ("vocals",)),
        "mel_band_roformer_inst": _entry(
            "mel_band_roformer_inst", "mbr_inst.ckpt", ("instrumental",)
        ),
        "htdemucs_6s": _entry(
            "htdemucs_6s",
            "htdemucs_6s.th",
            ("vocals", "drums", "bass", "guitar", "piano", "other"),
        ),
    }
    return ModelsManifest(
        manifest_version="0.1.0",
        spec_series="0.1",
        mode_task_mapping={
            "light": {
                "acapella": ("mdx23c_instvoc_hq",),
                "instrumental": ("mdx23c_instvoc_hq",),
                "stems": ("htdemucs_v4",),
            },
            "normal": {
                "acapella": ("mel_band_roformer_vocals",),
                "instrumental": ("mel_band_roformer_inst",),
                "stems": ("htdemucs_6s",),
            },
            "studio": {
                "acapella": ("mel_band_roformer_vocals",),
                "instrumental": ("mel_band_roformer_vocals", "mel_band_roformer_inst"),
                "stems": ("htdemucs_6s",),
            },
        },
        models=models,
    )


def _e2e_spawn_complete_worker(
    ipc_queue: Any,
    *,
    job_id: str,
    task: str,
    mode_id: str,
    audio_path: str,
    tmp_dir: str,
    models_dir: str,
    manifest_path: str | None,
    hardware_backend: str,
    chunk_size: int | None,
) -> None:
    """Picklable spawn subprocess worker emitting progress and valid PCM-24 WAV outputs."""
    del mode_id, audio_path, models_dir, manifest_path, hardware_backend, chunk_size
    ipc_queue.put({"type": "progress", "job_id": job_id, "progress": 35.0, "stage": "inferring"})
    tmp_path = Path(tmp_dir)
    tmp_path.mkdir(parents=True, exist_ok=True)
    if task == "acapella":
        stems = ["vocals"]
    elif task == "instrumental":
        stems = ["instrumental"]
    else:
        stems = ["vocals", "drums", "bass", "other"]

    samples = [[0.0, 0.25, -0.25, 0.0], [0.0, -0.25, 0.25, 0.0]]
    written: dict[str, str] = {}
    for stem in stems:
        out_file = tmp_path / f"{stem}.wav"
        write_wav_pcm24(out_file, samples, sample_rate=OUTPUT_SAMPLE_RATE)
        written[stem] = str(out_file)
    ipc_queue.put({"type": "completed", "job_id": job_id, "stems": written})


def _e2e_spawn_cancel_worker(
    ipc_queue: Any,
    *,
    job_id: str,
    task: str,
    mode_id: str,
    audio_path: str,
    tmp_dir: str,
    models_dir: str,
    manifest_path: str | None,
    hardware_backend: str,
    chunk_size: int | None,
) -> None:
    """Picklable spawn subprocess worker that writes a partial file and blocks until cancelled."""
    del task, mode_id, audio_path, models_dir, manifest_path, hardware_backend, chunk_size
    tmp_path = Path(tmp_dir)
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "partial.wav").write_bytes(b"in-progress-e2e")
    ipc_queue.put({"type": "progress", "job_id": job_id, "progress": 25.0, "stage": "inferring"})
    time.sleep(30.0)


class TestF21EndToEndLifecycle(unittest.TestCase):
    """ConfigManager -> hardware profile -> real manifest -> ModeManager full lifecycle."""

    def test_full_config_hardware_manifest_and_mode_lifecycle(self) -> None:
        # Real repository manifest loads and enforces MIT/ungated policy.
        real_manifest = load_manifest(ROOT / "manifests" / "models_manifest.json")
        self.assertEqual(len(real_manifest.models), 7)
        for model in real_manifest.models.values():
            self.assertEqual(model.license, "MIT")
            self.assertFalse(model.gated)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr = ConfigManager(root / "config.json")
            models_dir = root / "models"

            # Evaluate hardware profile and persist active backend.
            gpu = GPUAdapter("NVIDIA RTX 4070", "nvidia", 12.0, "560.70", True, 5120)
            profile = evaluate_hardware_profile(
                os_name="windows",
                arch="x86_64",
                os_version="10.0.22631",
                cpu_cores_physical=8,
                ram_total_gb=32.0,
                gpus=[gpu],
            )
            self.assertEqual(profile.recommended_backend, "cuda")
            self.assertEqual(profile.allowed_modes, ("light", "normal", "studio"))
            cfg_mgr.update(active_backend=profile.recommended_backend, onboarding_completed=True)

            payloads = {
                "mdx23c_instvoc_hq": b"mdx-weights-v01",
                "htdemucs_v4": b"htdemucs-weights-v01",
                "mel_band_roformer_vocals": b"mbr-voc-weights-v01",
                "mel_band_roformer_inst": b"mbr-inst-weights-v01",
                "htdemucs_6s": b"htdemucs-6s-weights-v01",
            }
            manifest = _make_e2e_manifest(payloads)
            fetched: list[str] = []

            def fake_fetch(
                model: ModelEntry,
                source: ModelSource,
                part_path: Path,
                cancel_event: threading.Event,
                on_chunk: Any,
            ) -> None:
                del source, cancel_event
                fetched.append(model.id)
                part_path.parent.mkdir(parents=True, exist_ok=True)
                data = payloads[model.id]
                part_path.write_bytes(data)
                on_chunk(len(data))

            downloader = ResilientDownloader(
                manifest,
                models_dir,
                disk_free_fn=lambda _: 10**10,
                fetch_fn=fake_fetch,
            )
            mode_mgr = ModeManager(cfg_mgr, manifest, models_dir, downloader=downloader)

            # Install light -> becomes active mode.
            mode_mgr.install_mode("light")
            self.assertEqual(mode_mgr.validate_mode_integrity("light"), ("installed", []))
            self.assertEqual(cfg_mgr.load().installed_modes, ["light"])
            self.assertEqual(cfg_mgr.load().active_mode, "light")

            # Install normal -> keeps light active.
            mode_mgr.install_mode("normal")
            self.assertEqual(mode_mgr.validate_mode_integrity("normal"), ("installed", []))
            self.assertEqual(cfg_mgr.load().installed_modes, ["light", "normal"])
            self.assertEqual(cfg_mgr.load().active_mode, "light")

            # Activate normal.
            activated = mode_mgr.activate_mode("normal")
            self.assertEqual(activated["active_mode"], "normal")

            # Corrupt a file in light -> incomplete -> activate fails (409).
            corrupt_path = mode_mgr.mode_dir("light") / "mdx23c_instvoc_hq" / "mdx.ckpt"
            corrupt_path.write_bytes(b"corrupted")
            status, missing = mode_mgr.validate_mode_integrity("light")
            self.assertEqual(status, "incomplete")
            self.assertEqual(missing, ["mdx23c_instvoc_hq"])
            with self.assertRaises(ModeIncompleteError):
                mode_mgr.activate_mode("light")

            # Repair light -> redownloads only corrupted model.
            fetched.clear()
            mode_mgr.repair_mode("light")
            self.assertEqual(fetched, ["mdx23c_instvoc_hq"])
            self.assertEqual(mode_mgr.validate_mode_integrity("light"), ("installed", []))

            # Delete down to 0 modes cleanly.
            res_del_normal = mode_mgr.delete_mode("normal")
            self.assertEqual(res_del_normal["installed_modes"], ["light"])
            self.assertEqual(res_del_normal["active_mode"], "light")
            self.assertFalse(mode_mgr.mode_dir("normal").exists())

            res_del_light = mode_mgr.delete_mode("light")
            self.assertEqual(res_del_light["installed_modes"], [])
            self.assertIsNone(res_del_light["active_mode"])
            self.assertFalse(mode_mgr.mode_dir("light").exists())


class TestF21AudioAndJobE2E(unittest.TestCase):
    """AudioService round-trip + HTTP 206 Range + spawn JobManager + deduped cancel."""

    def _setup_ready_mode(self, root: Path) -> tuple[ConfigManager, ModeManager, Path, Path]:
        cfg_mgr = ConfigManager(root / "config.json")
        models_dir = root / "models"
        out_dir = root / "output"
        payloads = {
            "mdx23c_instvoc_hq": b"mdx-e2e",
            "htdemucs_v4": b"htdemucs-e2e",
            "mel_band_roformer_vocals": b"mbr-voc-e2e",
            "mel_band_roformer_inst": b"mbr-inst-e2e",
            "htdemucs_6s": b"htdemucs-6s-e2e",
        }
        manifest = _make_e2e_manifest(payloads)
        for model_id in ("mdx23c_instvoc_hq", "htdemucs_v4"):
            entry = manifest.models[model_id]
            dest = models_dir / "light" / model_id / entry.primary_filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(payloads[model_id])
        cfg_mgr.update(
            installed_modes=["light"],
            active_mode="light",
            active_backend="cpu",
            output_dir=str(out_dir),
        )
        mode_mgr = ModeManager(cfg_mgr, manifest, models_dir)
        return cfg_mgr, mode_mgr, models_dir, out_dir

    def test_audio_pipeline_and_spawn_job_atomic_commit_anti_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr, mode_mgr, models_dir, out_dir = self._setup_ready_mode(root)

            # 1. Generate and persist valid 24-bit PCM WAV.
            input_wav = root / "e2e_track.wav"
            samples = _generate_sine_stereo(4410, sample_rate=OUTPUT_SAMPLE_RATE)
            write_wav_pcm24(input_wav, samples, sample_rate=OUTPUT_SAMPLE_RATE)
            self.assertTrue(input_wav.is_file())

            # 2. Load audio & extract normalized peaks.
            audio_svc = AudioService(peak_pairs=DEFAULT_PEAK_PAIRS)
            record = audio_svc.load_audio(input_wav)
            peaks_payload = audio_svc.get_peaks(record.audio_id)
            self.assertIsNotNone(peaks_payload)
            assert peaks_payload is not None
            self.assertEqual(len(peaks_payload["points"]), DEFAULT_PEAK_PAIRS * 2)
            self.assertTrue(all(-1.0 <= p <= 1.0 for p in peaks_payload["points"]))

            # 3. Validate HTTP 206 byte-range parsing against actual file size.
            file_size = input_wav.stat().st_size
            byte_range = parse_byte_range("bytes=0-127", file_size)
            self.assertEqual(byte_range, (0, 127))
            tail_range = parse_byte_range("bytes=44-", file_size)
            self.assertEqual(tail_range, (44, file_size - 1))

            # 4. Run real spawn subprocess JobManager twice to verify atomic commit + _1 collision.
            events: list[str] = []
            job_mgr = JobManager(
                cfg_mgr,
                mode_mgr,
                models_dir,
                disk_free_fn=lambda _: 10**12,
                event_callback=lambda name, _: events.append(name),
                worker_target=_e2e_spawn_complete_worker,
            )

            job1 = job_mgr.start_job(audio_path=input_wav, task="acapella", output_dir=out_dir)
            done1 = job_mgr.wait_for_job(job1.job_id, timeout=15.0)
            self.assertEqual(done1.status, "completed")
            wav1 = out_dir / "e2e_track_acapella" / "e2e_track_acapella.wav"
            self.assertTrue(wav1.is_file())
            with wave.open(str(wav1), "rb") as wf:
                self.assertEqual(wf.getsampwidth(), 3)
                self.assertEqual(wf.getframerate(), OUTPUT_SAMPLE_RATE)
                self.assertEqual(wf.getnchannels(), 2)

            # Second run must resolve to _1 without overwriting first output.
            job2 = job_mgr.start_job(audio_path=input_wav, task="acapella", output_dir=out_dir)
            done2 = job_mgr.wait_for_job(job2.job_id, timeout=15.0)
            self.assertEqual(done2.status, "completed")
            wav2 = out_dir / "e2e_track_acapella_1" / "e2e_track_acapella_1.wav"
            self.assertTrue(wav2.is_file())
            self.assertTrue(wav1.is_file())
            self.assertEqual([p for p in out_dir.iterdir() if p.name.startswith(".tmp_")], [])
            self.assertEqual(events.count("job.completed"), 2)

            # Deleting all modes makes start_job fail with NoModeInstalledError (409).
            mode_mgr.delete_mode("light")
            with self.assertRaises(NoModeInstalledError):
                job_mgr.start_job(audio_path=input_wav, task="acapella", output_dir=out_dir)

    def test_cancelled_job_emits_event_at_most_once_and_cleans_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr, mode_mgr, models_dir, out_dir = self._setup_ready_mode(root)
            events: list[tuple[str, dict[str, Any]]] = []
            job_mgr = JobManager(
                cfg_mgr,
                mode_mgr,
                models_dir,
                disk_free_fn=lambda _: 10**12,
                event_callback=lambda name, payload: events.append((name, payload)),
                worker_target=_e2e_spawn_cancel_worker,
            )

            job = job_mgr.start_job(
                audio_path=root / "cancel_song.wav",
                task="acapella",
                output_dir=out_dir,
            )
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                cur = job_mgr.get_job(job.job_id)
                if cur is not None and cur.progress >= 25.0:
                    break
                time.sleep(0.05)

            cancelled = job_mgr.cancel(job.job_id)
            self.assertEqual(cancelled["status"], "cancelled")
            # Call cancel a second time and wait briefly for monitor thread to settle.
            cancelled_again = job_mgr.cancel(job.job_id)
            self.assertEqual(cancelled_again["status"], "cancelled")
            time.sleep(0.25)

            cancelled_events = [
                payload
                for name, payload in events
                if name == "job.cancelled" and payload.get("job_id") == job.job_id
            ]
            self.assertLessEqual(
                len(cancelled_events),
                1,
                f"Expected job.cancelled at most once, got {len(cancelled_events)}:"
                f" {cancelled_events}",
            )
            self.assertEqual(len(cancelled_events), 1)
            self.assertIsNone(job_mgr.active_job_id())
            self.assertEqual([p for p in out_dir.iterdir() if p.name.startswith(".tmp_")], [])


class TestF21UiBakeBuildSecurityAndLicense(unittest.TestCase):
    """UI bake & CSS parity, build_local zip-slip/preservation, and MIT LICENSE."""

    def test_ui_vector_svg_and_webgl_contract(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "bake_ui_assets.py"), "--check"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr or result.stdout)
        self.assertIn("OK:", result.stdout)

        ui_assets_dir = ROOT / "frontend" / "public" / "assets" / "ui"
        raster_files = [
            p
            for p in ui_assets_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in {".png", ".webp"}
        ]
        self.assertEqual(raster_files, [], f"Unexpected raster files: {raster_files}")

        manifest = json.loads((ui_assets_dir / "bake_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest.get("bake_mode"), "vector_svg_and_webgl")
        self.assertGreaterEqual(len(list((ui_assets_dir / "icons").glob("*.svg"))), 10)

        css_text = (ROOT / "frontend" / "src" / "styles" / "theme-bg2.css").read_text(
            encoding="utf-8"
        )
        self.assertIsNone(
            re.search(r"\.(?:png|webp)\b", css_text, flags=re.IGNORECASE),
            "theme-bg2.css must contain ZERO .png/.webp raster tile references",
        )

        stone_webgl = (ROOT / "frontend" / "src" / "graphics" / "stoneWebGL.ts").read_text(
            encoding="utf-8"
        )
        self.assertIsNone(
            re.search(r"\brequestAnimationFrame\s*\(", stone_webgl),
            "stoneWebGL.ts must have ZERO requestAnimationFrame() calls",
        )
        self.assertIn("bg2-webgl-fallback", stone_webgl)

    def test_build_local_size_sha256_zip_slip_rejection_and_preservation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "dist"
            archive_path, sums_path = build_local.build_release_archive(
                repo_root=ROOT,
                output_dir=out_dir,
                archive_name="Alchemix-e2e.zip",
            )
            self.assertTrue(archive_path.is_file())
            self.assertTrue(sums_path.is_file())
            self.assertLess(archive_path.stat().st_size, 80 * 1024 * 1024)

            expected_sums = f"{_sha256_file(archive_path)}  {archive_path.name}"
            self.assertEqual(sums_path.read_text(encoding="utf-8").strip(), expected_sums)

            # Zip-slip archive must be rejected before writing outside install_dir.
            install_dir = root / "install"
            slip_zip = root / "evil.zip"
            with zipfile.ZipFile(slip_zip, "w") as zf:
                zf.writestr("../evil.txt", b"pwned")
            with self.assertRaises(ValueError):
                build_local.install_local_bundle(slip_zip, install_dir)
            self.assertFalse((root / "evil.txt").exists())

            # Preserved user data survives bundle installation.
            (install_dir / "models" / "light").mkdir(parents=True, exist_ok=True)
            model_file = install_dir / "models" / "light" / "user.ckpt"
            model_file.write_bytes(b"keep-model")
            config_file = install_dir / "config.json"
            config_file.write_text('{"language": "es"}', encoding="utf-8")
            (install_dir / ".venv" / "Scripts").mkdir(parents=True, exist_ok=True)
            venv_file = install_dir / ".venv" / "Scripts" / "python.exe"
            venv_file.write_bytes(b"keep-venv")

            safe_zip = root / "safe_update.zip"
            with zipfile.ZipFile(safe_zip, "w") as zf:
                zf.writestr("src/alchemix/__init__.py", '__version__ = "0.1.0"\n')
                zf.writestr("models/light/user.ckpt", b"overwrite-attempt")
                zf.writestr("config.json", '{"language": "en"}')
                zf.writestr(".venv/Scripts/python.exe", b"overwrite-attempt")

            build_local.install_local_bundle(safe_zip, install_dir)
            self.assertEqual(model_file.read_bytes(), b"keep-model")
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"language": "es"}')
            self.assertEqual(venv_file.read_bytes(), b"keep-venv")
            self.assertTrue((install_dir / "src" / "alchemix" / "__init__.py").is_file())

    def test_license_file_exists_and_contains_mit_text(self) -> None:
        license_path = ROOT / "LICENSE"
        self.assertTrue(license_path.is_file(), "LICENSE file missing at repository root")
        text = license_path.read_text(encoding="utf-8")
        self.assertIn("MIT License", text)
        self.assertIn("Permission is hereby granted, free of charge", text)
        self.assertIn('THE SOFTWARE IS PROVIDED "AS IS"', text)


if __name__ == "__main__":
    unittest.main()
