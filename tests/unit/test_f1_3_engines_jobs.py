"""Unit tests for microlote F1.3: inference engines, separation tasks, and JobManager."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.core.errors import (  # noqa: E402
    InferenceOomError,
    InsufficientDiskSpaceError,
    ModeIncompleteError,
    NoModeInstalledError,
)
from alchemix.core.jobs import (  # noqa: E402
    OUTPUT_SAMPLE_RATE,
    JobManager,
    _execute_task_with_oom_retry,
    cleanup_tmp_jobs,
    resolve_output_dir_and_files,
    write_wav_pcm24,
)
from alchemix.engines import (  # noqa: E402
    STFT_OUTSIDE_ONNX,
    InferenceBackend,
    InferenceRouter,
    MLXBackend,
    ModelSpec,
    OpenVINOBackend,
    ORTBackend,
    PyTorchBackend,
)
from alchemix.installer.manager import ModeManager  # noqa: E402
from alchemix.installer.manifest import (  # noqa: E402
    ModelEntry,
    ModelRequirements,
    ModelsManifest,
    ModelSource,
)
from alchemix.tasks import AcapellaTask, InstrumentalTask, StemsTask  # noqa: E402
from alchemix.tasks.stems import DEFAULT_STUDIO_CHUNK_SIZE  # noqa: E402


def _spawn_complete_worker(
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
    """Top-level picklable worker that emits progress and writes valid 24-bit WAV stems."""
    del mode_id, audio_path, models_dir, manifest_path, hardware_backend, chunk_size
    ipc_queue.put({"type": "progress", "job_id": job_id, "progress": 50.0, "stage": "inferring"})
    tmp_path = Path(tmp_dir)
    tmp_path.mkdir(parents=True, exist_ok=True)
    stem_names = ["vocals"] if task == "acapella" else ["vocals", "drums", "bass", "other"]
    if task == "instrumental":
        stem_names = ["instrumental"]
    written: dict[str, str] = {}
    samples = [[0.0, 0.25, -0.25, 0.0], [0.0, -0.25, 0.25, 0.0]]
    for stem in stem_names:
        out_file = tmp_path / f"{stem}.wav"
        write_wav_pcm24(out_file, samples, sample_rate=OUTPUT_SAMPLE_RATE)
        written[stem] = str(out_file)
    ipc_queue.put({"type": "completed", "job_id": job_id, "stems": written})


def _spawn_sleep_worker(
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
    """Top-level picklable worker that writes a partial file and blocks for cancel testing."""
    del task, mode_id, audio_path, models_dir, manifest_path, hardware_backend, chunk_size
    tmp_path = Path(tmp_dir)
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "partial.wav").write_bytes(b"in-progress")
    ipc_queue.put({"type": "progress", "job_id": job_id, "progress": 20.0, "stage": "inferring"})
    time.sleep(30.0)


def _make_manifest(models_dir: Path, *, create_files: bool = True) -> ModelsManifest:
    """Build a test manifest matching v0.1 mode/task assignments."""
    reqs = ModelRequirements(0.0, 4.0, 8.0, 8.0)
    payload = b"weights"
    digest = hashlib.sha256(payload).hexdigest()

    specs = {
        "mdx23c_instvoc_hq": ("mdx.ckpt", ("vocals", "instrumental"), ("onnxruntime", "pytorch")),
        "htdemucs_v4": ("htdemucs.th", ("vocals", "drums", "bass", "other"), ("pytorch", "mlx")),
        "mel_band_roformer_vocals": ("mbr_voc.ckpt", ("vocals",), ("pytorch", "mlx")),
        "mel_band_roformer_inst": ("mbr_inst.ckpt", ("instrumental",), ("pytorch", "mlx")),
        "htdemucs_6s": (
            "htdemucs_6s.th",
            ("vocals", "drums", "bass", "guitar", "piano", "other"),
            ("pytorch", "mlx"),
        ),
        "bs_roformer_viperx_1297": (
            "bs_1297.ckpt",
            ("vocals", "instrumental"),
            ("pytorch", "mlx"),
        ),
        "bs_roformer_sw_6s": (
            "bs_sw_6s.ckpt",
            ("vocals", "drums", "bass", "guitar", "piano", "other"),
            ("pytorch", "mlx"),
        ),
    }
    models: dict[str, ModelEntry] = {}
    for model_id, (filename, stems, engines) in specs.items():
        models[model_id] = ModelEntry(
            id=model_id,
            name=model_id,
            license="MIT",
            gated=False,
            format="ckpt",
            sample_rate=44100,
            stems=stems,
            engines=engines,
            size_bytes=len(payload),
            sha256=digest,
            requirements=reqs,
            sources=(ModelSource(type="url", filename=filename, url=f"https://x/{filename}"),),
        )

    mapping: dict[Any, dict[str, tuple[str, ...]]] = {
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
            "acapella": ("bs_roformer_viperx_1297",),
            "instrumental": ("bs_roformer_viperx_1297", "mel_band_roformer_inst"),
            "stems": ("bs_roformer_sw_6s",),
        },
    }
    if create_files:
        for mode_id, tasks in mapping.items():
            seen: set[str] = set()
            for mids in tasks.values():
                for mid in mids:
                    if mid not in seen:
                        seen.add(mid)
                        dest = models_dir / mode_id / mid / models[mid].primary_filename
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        dest.write_bytes(payload)

    return ModelsManifest(
        manifest_version="0.1.0",
        spec_series="0.1",
        mode_task_mapping=mapping,
        models=models,
    )


class _RecordingBackend:
    """Fake InferenceBackend that records lifecycle order and chunk sizes."""

    def __init__(
        self,
        name: str,
        device: str,
        events: list[tuple[str, str]],
        outputs_by_model: dict[str, dict[str, Any]],
        *,
        chunk_sizes: list[int | None] | None = None,
        oom_attempts_remaining: list[int] | None = None,
    ) -> None:
        self._name = name
        self._device = device
        self._events = events
        self._outputs_by_model = outputs_by_model
        self._chunk_sizes = chunk_sizes
        self._oom_attempts_remaining = oom_attempts_remaining
        self._current_model: str | None = None

    @property
    def name(self) -> Any:
        return self._name

    @property
    def device(self) -> str:
        return self._device

    def smoke_test(self) -> bool:
        return True

    def load_model(self, spec: ModelSpec) -> None:
        self._current_model = spec.model_id
        self._events.append(("load", spec.model_id))
        if self._chunk_sizes is not None:
            self._chunk_sizes.append(spec.chunk_size)

    def separate(
        self,
        audio: Any,
        sample_rate: int,
        on_progress: Any = None,
    ) -> dict[str, Any]:
        del audio, sample_rate
        assert self._current_model is not None
        self._events.append(("separate", self._current_model))
        if self._oom_attempts_remaining is not None and self._oom_attempts_remaining[0] > 0:
            self._oom_attempts_remaining[0] -= 1
            raise InferenceOomError("simulated OOM")
        if on_progress is not None:
            on_progress(50.0, "inferring")
            on_progress(100.0, "completed")
        return self._outputs_by_model[self._current_model]

    def unload(self) -> None:
        if self._current_model is not None:
            self._events.append(("unload", self._current_model))
        self._current_model = None


class TestEnginesAndRouter(unittest.TestCase):
    """Verify InferenceBackend protocol, InferenceRouter mapping, and ORT/unload rules."""

    def test_all_concrete_backends_satisfy_protocol_and_unload_safely(self) -> None:
        backends = [
            PyTorchBackend("cpu"),
            ORTBackend("cpu"),
            MLXBackend("mlx"),
            OpenVINOBackend("cpu"),
        ]
        for backend in backends:
            self.assertIsInstance(backend, InferenceBackend)
            backend.unload()  # Must succeed even with no model loaded / missing heavy libs.

    def test_ort_backend_keeps_stft_outside_onnx(self) -> None:
        self.assertIs(STFT_OUTSIDE_ONNX, True)
        ort = ORTBackend("dml:0")
        self.assertIs(ort.stft_outside_onnx, True)
        self.assertEqual(ort.resolve_providers(), ["DmlExecutionProvider", "CPUExecutionProvider"])

    def test_router_selection_for_all_hardware_backends(self) -> None:
        router = InferenceRouter()
        all_prefs = ModelSpec(
            model_id="test",
            local_path=Path("model.ckpt"),
            engine_preference=("pytorch", "onnxruntime", "mlx", "openvino"),
        )
        self.assertEqual(router.resolve_selection("cuda", all_prefs), ("pytorch", "cuda:0"))
        self.assertEqual(router.resolve_selection("rocm", all_prefs), ("pytorch", "rocm:0"))
        self.assertEqual(router.resolve_selection("xpu", all_prefs), ("pytorch", "xpu:0"))
        self.assertEqual(router.resolve_selection("directml", all_prefs), ("onnxruntime", "dml:0"))
        self.assertEqual(router.resolve_selection("macos", all_prefs), ("mlx", "mlx"))
        self.assertEqual(router.resolve_selection("cpu", all_prefs), ("openvino", "cpu"))

        # Honors HardwareProfile-like objects with recommended_backend attribute.
        class _FakeProfile:
            recommended_backend = "macos"

        self.assertEqual(router.resolve_selection(_FakeProfile(), all_prefs), ("mlx", "mlx"))

        # Respects model engine_preference order on cpu.
        ort_only = ModelSpec(
            model_id="ort_only",
            local_path=Path("m.onnx"),
            engine_preference=("onnxruntime",),
        )
        self.assertEqual(router.resolve_selection("cpu", ort_only), ("onnxruntime", "cpu"))


class TestSeparationTasks(unittest.TestCase):
    """Verify Acapella, sequential studio Instrumental Ensemble, and Stems tasks."""

    def test_acapella_and_stems_tasks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            manifest = _make_manifest(models_dir, create_files=False)
            events: list[tuple[str, str]] = []
            chunk_sizes: list[int | None] = []
            outputs = {
                "mdx23c_instvoc_hq": {"vocals": [1.0, 2.0], "instrumental": [0.0, 0.0]},
                "htdemucs_v4": {
                    "vocals": [1.0],
                    "drums": [2.0],
                    "bass": [3.0],
                    "other": [4.0],
                },
                "htdemucs_6s": {
                    "vocals": [1.0],
                    "drums": [2.0],
                    "bass": [3.0],
                    "guitar": [4.0],
                    "piano": [5.0],
                    "other": [6.0],
                },
                "bs_roformer_sw_6s": {
                    "vocals": [1.0],
                    "drums": [2.0],
                    "bass": [3.0],
                    "guitar": [4.0],
                    "piano": [5.0],
                    "other": [6.0],
                },
            }
            router = InferenceRouter(
                backend_factory=lambda name, dev: _RecordingBackend(
                    name, dev, events, outputs, chunk_sizes=chunk_sizes
                )
            )

            # Acapella light
            res_voc = AcapellaTask().execute(
                mode_id="light",
                audio=[0.0, 0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware="cpu",
            )
            self.assertEqual(res_voc, {"vocals": [1.0, 2.0]})
            self.assertEqual(
                events,
                [
                    ("load", "mdx23c_instvoc_hq"),
                    ("separate", "mdx23c_instvoc_hq"),
                    ("unload", "mdx23c_instvoc_hq"),
                ],
            )

            # Stems light (4 stems)
            res_4 = StemsTask().execute(
                mode_id="light",
                audio=[0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware="cpu",
            )
            self.assertEqual(set(res_4.keys()), {"vocals", "drums", "bass", "other"})

            # Stems normal (6 stems)
            res_6 = StemsTask().execute(
                mode_id="normal",
                audio=[0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware="cuda",
            )
            self.assertEqual(
                set(res_6.keys()), {"vocals", "drums", "bass", "guitar", "piano", "other"}
            )

            # Stems studio (6 stems + default chunking)
            chunk_sizes.clear()
            res_studio = StemsTask().execute(
                mode_id="studio",
                audio=[0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware="cuda",
            )
            self.assertEqual(
                set(res_studio.keys()), {"vocals", "drums", "bass", "guitar", "piano", "other"}
            )
            self.assertEqual(chunk_sizes, [DEFAULT_STUDIO_CHUNK_SIZE])

    def test_instrumental_studio_runs_strict_sequential_ensemble(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            manifest = _make_manifest(models_dir, create_files=False)
            events: list[tuple[str, str]] = []
            outputs = {
                "bs_roformer_viperx_1297": {"instrumental": [1.0, 3.0]},
                "mel_band_roformer_inst": {"instrumental": [3.0, 5.0]},
            }
            router = InferenceRouter(
                backend_factory=lambda name, dev: _RecordingBackend(name, dev, events, outputs)
            )
            result = InstrumentalTask().execute(
                mode_id="studio",
                audio=[0.0, 0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware="cuda",
            )
            # First model MUST unload completely BEFORE second model loads.
            self.assertEqual(
                events,
                [
                    ("load", "bs_roformer_viperx_1297"),
                    ("separate", "bs_roformer_viperx_1297"),
                    ("unload", "bs_roformer_viperx_1297"),
                    ("load", "mel_band_roformer_inst"),
                    ("separate", "mel_band_roformer_inst"),
                    ("unload", "mel_band_roformer_inst"),
                ],
            )
            self.assertEqual(result["instrumental"], [2.0, 4.0])


class TestJobManagerAndOomRetry(unittest.TestCase):
    """Verify preflight errors, spawn execution, atomic anti-collision commit, cancel, OOM."""

    def test_preflight_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr = ConfigManager(root / "config.json")
            models_dir = root / "models"
            manifest = _make_manifest(models_dir, create_files=False)
            mode_mgr = ModeManager(cfg_mgr, manifest, models_dir)
            job_mgr = JobManager(cfg_mgr, mode_mgr, models_dir, disk_free_fn=lambda _: 10**12)

            # No mode installed -> 409 NoModeInstalledError
            with self.assertRaises(NoModeInstalledError) as ctx_none:
                job_mgr.start_job(audio_path=root / "song.wav", task="acapella")
            self.assertEqual(ctx_none.exception.http_status, 409)

            # Mode listed in config but files missing -> 409 ModeIncompleteError
            cfg_mgr.update(installed_modes=["light"], active_mode="light")
            with self.assertRaises(ModeIncompleteError) as ctx_inc:
                job_mgr.start_job(audio_path=root / "song.wav", task="acapella")
            self.assertEqual(ctx_inc.exception.http_status, 409)

            # Files present, disk space < 2.0x -> 507 InsufficientDiskSpaceError
            _make_manifest(models_dir, create_files=True)
            low_disk_mgr = JobManager(cfg_mgr, mode_mgr, models_dir, disk_free_fn=lambda _: 100)
            with self.assertRaises(InsufficientDiskSpaceError) as ctx_disk:
                low_disk_mgr.start_job(
                    audio_path=root / "song.wav", task="stems", duration_sec=10.0
                )
            self.assertEqual(ctx_disk.exception.http_status, 507)

    def test_resolve_output_dir_and_files_anti_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            d0, f0 = resolve_output_dir_and_files(out, "track", "acapella", ["vocals"])
            self.assertEqual(d0, out / "track_acapella")
            self.assertEqual(f0, {"vocals": "track_acapella.wav"})
            d0.mkdir()

            d1, f1 = resolve_output_dir_and_files(out, "track", "acapella", ["vocals"])
            self.assertEqual(d1, out / "track_acapella_1")
            self.assertEqual(f1, {"vocals": "track_acapella_1.wav"})
            d1.mkdir()

            d2, f2 = resolve_output_dir_and_files(out, "track", "stems", ["vocals", "drums"])
            self.assertEqual(d2, out / "track_stems")
            self.assertEqual(
                f2,
                {"vocals": "track_stems_vocals.wav", "drums": "track_stems_drums.wav"},
            )

    def test_spawn_execution_atomic_commit_and_anti_collision(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr = ConfigManager(root / "config.json")
            models_dir = root / "models"
            out_dir = root / "output"
            manifest = _make_manifest(models_dir, create_files=True)
            cfg_mgr.update(
                installed_modes=["light"],
                active_mode="light",
                output_dir=str(out_dir),
            )
            mode_mgr = ModeManager(cfg_mgr, manifest, models_dir)
            events: list[str] = []
            job_mgr = JobManager(
                cfg_mgr,
                mode_mgr,
                models_dir,
                disk_free_fn=lambda _: 10**12,
                event_callback=lambda name, _: events.append(name),
                worker_target=_spawn_complete_worker,
            )

            # Run 1: mi_cancion_acapella/mi_cancion_acapella.wav
            job1 = job_mgr.start_job(
                audio_path=root / "mi_cancion.wav", task="acapella", output_dir=out_dir
            )
            done1 = job_mgr.wait_for_job(job1.job_id, timeout=15.0)
            self.assertEqual(done1.status, "completed")
            self.assertEqual(done1.final_dir, out_dir / "mi_cancion_acapella")
            wav1 = out_dir / "mi_cancion_acapella" / "mi_cancion_acapella.wav"
            self.assertTrue(wav1.is_file())
            with wave.open(str(wav1), "rb") as wf:
                self.assertEqual(wf.getsampwidth(), 3)  # PCM_24
                self.assertEqual(wf.getframerate(), OUTPUT_SAMPLE_RATE)
                self.assertEqual(wf.getnchannels(), 2)

            # Run 2: anti-collision -> mi_cancion_acapella_1/mi_cancion_acapella_1.wav
            job2 = job_mgr.start_job(
                audio_path=root / "mi_cancion.wav", task="acapella", output_dir=out_dir
            )
            done2 = job_mgr.wait_for_job(job2.job_id, timeout=15.0)
            self.assertEqual(done2.status, "completed")
            self.assertEqual(done2.final_dir, out_dir / "mi_cancion_acapella_1")
            self.assertTrue(
                (out_dir / "mi_cancion_acapella_1" / "mi_cancion_acapella_1.wav").is_file()
            )
            self.assertEqual([p for p in out_dir.iterdir() if p.name.startswith(".tmp_")], [])
            self.assertIn("job.completed", events)

    def test_cancellation_leaves_zero_tmp_residues(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_mgr = ConfigManager(root / "config.json")
            models_dir = root / "models"
            out_dir = root / "output"
            manifest = _make_manifest(models_dir, create_files=True)
            cfg_mgr.update(
                installed_modes=["light"],
                active_mode="light",
                output_dir=str(out_dir),
            )
            mode_mgr = ModeManager(cfg_mgr, manifest, models_dir)
            events: list[str] = []
            job_mgr = JobManager(
                cfg_mgr,
                mode_mgr,
                models_dir,
                disk_free_fn=lambda _: 10**12,
                event_callback=lambda name, _: events.append(name),
                worker_target=_spawn_sleep_worker,
            )

            job = job_mgr.start_job(
                audio_path=root / "long_song.wav", task="acapella", output_dir=out_dir
            )
            # Wait briefly for subprocess to emit progress and write partial.wav.
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                cur = job_mgr.get_job(job.job_id)
                if cur is not None and cur.progress >= 20.0:
                    break
                time.sleep(0.05)

            cancelled = job_mgr.cancel(job.job_id)
            self.assertEqual(cancelled["status"], "cancelled")
            self.assertIsNone(job_mgr.active_job_id())
            self.assertEqual([p for p in out_dir.iterdir() if p.name.startswith(".tmp_")], [])
            self.assertIn("job.cancelled", events)

    def test_oom_single_retry_with_halved_chunk_size_and_persistence_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            models_dir = Path(tmp) / "models"
            manifest = _make_manifest(models_dir, create_files=False)

            # Transient OOM on attempt 1 -> succeeds on attempt 2 with halved chunk_size.
            events: list[tuple[str, str]] = []
            chunks: list[int | None] = []
            oom_once = [1]
            router_recover = InferenceRouter(
                backend_factory=lambda name, dev: _RecordingBackend(
                    name,
                    dev,
                    events,
                    {"mdx23c_instvoc_hq": {"vocals": [1.0]}},
                    chunk_sizes=chunks,
                    oom_attempts_remaining=oom_once,
                )
            )
            stages: list[str] = []
            res = _execute_task_with_oom_retry(
                task="acapella",
                mode_id="light",
                audio=[0.0],
                sample_rate=44100,
                models_dir=models_dir,
                manifest=manifest,
                router=router_recover,
                hardware="cuda",
                initial_chunk_size=1000,
                on_progress=lambda pct, stage: stages.append(stage),
            )
            self.assertEqual(res, {"vocals": [1.0]})
            self.assertEqual(chunks, [1000, 500])
            self.assertIn("oom_retry_chunking", stages)

            # Persistent OOM -> raises InferenceOomError (500) after 1 retry.
            chunks_fail: list[int | None] = []
            oom_always = [5]
            router_fail = InferenceRouter(
                backend_factory=lambda name, dev: _RecordingBackend(
                    name,
                    dev,
                    [],
                    {"mdx23c_instvoc_hq": {"vocals": [1.0]}},
                    chunk_sizes=chunks_fail,
                    oom_attempts_remaining=oom_always,
                )
            )
            with self.assertRaises(InferenceOomError) as ctx_oom:
                _execute_task_with_oom_retry(
                    task="acapella",
                    mode_id="light",
                    audio=[0.0],
                    sample_rate=44100,
                    models_dir=models_dir,
                    manifest=manifest,
                    router=router_fail,
                    hardware="cuda",
                    initial_chunk_size=1000,
                    on_progress=lambda pct, stage: None,
                )
            self.assertEqual(ctx_oom.exception.http_status, 500)
            self.assertEqual(chunks_fail, [1000, 500])

    def test_cleanup_tmp_jobs_removes_only_orphaned_tmp_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            tmp1 = out_dir / ".tmp_abc123"
            tmp1.mkdir()
            (tmp1 / "stale.wav").write_bytes(b"x")
            keep_dir = out_dir / "song_acapella"
            keep_dir.mkdir()
            (keep_dir / "song_acapella.wav").write_bytes(b"y")

            removed = cleanup_tmp_jobs(out_dir)
            self.assertEqual(removed, 1)
            self.assertFalse(tmp1.exists())
            self.assertTrue(keep_dir.exists())


if __name__ == "__main__":
    unittest.main()
