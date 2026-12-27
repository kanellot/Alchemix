"""Zero-Idle isolated job orchestration and transactional WAV output (SPEC-TECH §2.1, ADR-008)."""

from __future__ import annotations

import multiprocessing
import os
import shutil
import struct
import threading
import time
import traceback
import uuid
import wave
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from alchemix.core.config import ConfigManager, ModeId
from alchemix.core.cpu_tuning import (
    apply_windows_cpu_affinity,
    compute_cpu_tuning_policy,
    disable_windows_power_throttling,
)
from alchemix.core.errors import (
    AlchemixError,
    InferenceOomError,
    InsufficientDiskSpaceError,
    ModeIncompleteError,
    NoModeInstalledError,
)
from alchemix.core.logging_utils import (
    DiagnosticLogManager,
    attach_subprocess_file_handler,
    detach_subprocess_file_handler,
)
from alchemix.core.runtime_backend import (
    get_cached_hardware_profile,
    resolve_effective_backend,
)
from alchemix.engines.base import TaskType
from alchemix.engines.router import InferenceRouter
from alchemix.installer.manager import ModeManager
from alchemix.installer.manifest import ModelsManifest
from alchemix.tasks import get_task

JobStatus = Literal["pending", "running", "cancelling", "completed", "cancelled", "failed"]

OUTPUT_SAMPLE_RATE = 44100
OUTPUT_CHANNELS = 2
BYTES_PER_SAMPLE_PCM24 = 3
OUTPUT_DISK_SAFETY_FACTOR = 2.0
CANCEL_GRACE_TIMEOUT_SEC = 2.0
RMTREE_MAX_RETRIES = 5
RMTREE_RETRY_DELAY_SEC = 0.15
DEFAULT_INITIAL_CHUNK_SIZE = 352800  # 8 s @ 44.1 kHz

DiskFreeFn = Callable[[Path], int]
EventCallback = Callable[[str, dict[str, Any]], None]
WorkerTarget = Callable[..., None]


@dataclass
class JobRecord:
    """In-memory lifecycle state for a single separation job."""

    job_id: str
    song_stem: str
    task: TaskType
    mode_id: ModeId
    output_root: Path
    tmp_dir: Path
    status: JobStatus = "pending"
    progress: float = 0.0
    stage: str = "queued"
    final_dir: Path | None = None
    output_files: dict[str, str] = field(default_factory=dict)
    error: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "task": self.task,
            "mode": self.mode_id,
            "status": self.status,
            "progress": round(self.progress, 2),
            "stage": self.stage,
        }
        if self.final_dir is not None:
            payload["output_dir"] = str(self.final_dir)
        if self.output_files:
            payload["tracks"] = [
                {"stem": stem, "file_path": path}
                for stem, path in self.output_files.items()
            ]
        if self.error is not None:
            payload["error"] = dict(self.error)
        return payload


def estimate_output_bytes(duration_sec: float, task: TaskType, mode_id: ModeId) -> int:
    """Estimate PCM_24 stereo 44.1 kHz output size in bytes."""
    if task == "stems":
        num_stems = 4 if mode_id == "light" else 6
    else:
        num_stems = 1
    dur = max(0.0, float(duration_sec))
    bytes_per_sec = OUTPUT_SAMPLE_RATE * OUTPUT_CHANNELS * BYTES_PER_SAMPLE_PCM24
    return int(dur * num_stems * bytes_per_sec)


def resolve_output_dir_and_files(
    output_root: Path,
    song_stem: str,
    task: TaskType,
    stem_names: list[str],
) -> tuple[Path, dict[str, str]]:
    """Resolve collision-free destination folder and WAV filenames (SPEC-FUNC §6)."""
    base_name = f"{song_stem}_{task}"
    suffix = ""
    candidate = output_root / base_name
    index = 0
    while candidate.exists():
        index += 1
        suffix = f"_{index}"
        candidate = output_root / f"{base_name}{suffix}"

    filenames: dict[str, str] = {}
    if task == "acapella":
        key = stem_names[0] if stem_names else "vocals"
        filenames[key] = f"{song_stem}_acapella{suffix}.wav"
    elif task == "instrumental":
        key = stem_names[0] if stem_names else "instrumental"
        filenames[key] = f"{song_stem}_instrumental{suffix}.wav"
    else:
        for stem in stem_names:
            filenames[stem] = f"{song_stem}_stems_{stem}{suffix}.wav"

    return candidate, filenames


def write_wav_pcm24(
    path: Path,
    audio: Any,
    sample_rate: int = OUTPUT_SAMPLE_RATE,
) -> Path:
    """Write audio as 24-bit linear PCM WAV using soundfile, with stdlib wave fallback."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import numpy as np
        import soundfile as sf

        arr = np.asarray(audio, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr[:, None]
        elif arr.ndim == 2 and arr.shape[0] <= 8 and arr.shape[1] > arr.shape[0]:
            arr = arr.T
        sf.write(str(path), arr, samplerate=sample_rate, subtype="PCM_24", format="WAV")
        return path
    except ImportError:
        pass

    # Pure-stdlib 24-bit little-endian PCM WAV writer (handles shape (C, N) or (N,)).
    channels_data = _normalize_to_channels(audio)
    num_channels = len(channels_data)
    num_frames = len(channels_data[0]) if num_channels > 0 else 0
    raw = bytearray(num_frames * num_channels * 3)
    pos = 0
    scale = 8388607.0
    for frame_idx in range(num_frames):
        for ch_idx in range(num_channels):
            sample = float(channels_data[ch_idx][frame_idx])
            if sample > 1.0:
                sample = 1.0
            elif sample < -1.0:
                sample = -1.0
            val = int(round(sample * scale))
            packed = struct.pack("<i", val)
            raw[pos : pos + 3] = packed[:3]
            pos += 3

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(num_channels)
        wf.setsampwidth(3)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(raw))
    return path


def _normalize_to_channels(audio: Any) -> list[list[float]]:
    if hasattr(audio, "tolist"):
        data = audio.tolist()
    else:
        data = list(audio)
    if not data:
        return [[], []]
    first = data[0]
    if isinstance(first, (list, tuple)):
        return [[float(x) for x in ch] for ch in data]
    mono = [float(x) for x in data]
    return [mono]


def _rmtree_with_retry(target: Path) -> None:
    if not target.exists():
        return
    last_exc: BaseException | None = None
    for attempt in range(RMTREE_MAX_RETRIES):
        try:
            shutil.rmtree(target, ignore_errors=False)
            return
        except OSError as exc:
            last_exc = exc
            if attempt + 1 < RMTREE_MAX_RETRIES:
                time.sleep(RMTREE_RETRY_DELAY_SEC)
    if last_exc is not None and target.exists():
        raise last_exc


def cleanup_tmp_jobs(output_dir: Path) -> int:
    """Delete orphaned .tmp_* directories under output_dir (startup hygiene)."""
    root = Path(output_dir)
    if not root.exists():
        return 0
    removed = 0
    for entry in root.iterdir():
        if entry.is_dir() and entry.name.startswith(".tmp_"):
            try:
                _rmtree_with_retry(entry)
                removed += 1
            except OSError:
                continue
    return removed


def _default_disk_free_bytes(target_dir: Path) -> int:
    probe = target_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return int(shutil.disk_usage(probe).free)


def _execute_task_with_oom_retry(
    *,
    task: TaskType,
    mode_id: ModeId,
    audio: Any,
    sample_rate: int,
    models_dir: Path,
    manifest: ModelsManifest,
    router: InferenceRouter,
    hardware: Any,
    initial_chunk_size: int | None,
    on_progress: Callable[[float, str], None],
) -> dict[str, Any]:
    pipeline = get_task(task)
    chunk_size = initial_chunk_size
    for attempt in range(2):
        try:
            return pipeline.execute(
                mode_id=mode_id,
                audio=audio,
                sample_rate=sample_rate,
                models_dir=models_dir,
                manifest=manifest,
                router=router,
                hardware=hardware,
                chunk_size=chunk_size,
                on_progress=on_progress,
            )
        except InferenceOomError:
            if attempt == 0:
                base_chunk = chunk_size or DEFAULT_INITIAL_CHUNK_SIZE
                chunk_size = max(1, base_chunk // 2)
                on_progress(5.0, "oom_retry_chunking")
                continue
            raise
    raise InferenceOomError("Inference failed after OOM retry.")


def _subprocess_worker_entry(
    ipc_queue: Any,
    *,
    job_id: str,
    task: TaskType,
    mode_id: ModeId,
    audio_path: str,
    tmp_dir: str,
    models_dir: str,
    manifest_path: str | None,
    hardware_backend: str,
    chunk_size: int | None,
    log_path: str | None = None,
) -> None:
    """Top-level spawn-safe subprocess entrypoint enforcing Zero-Idle isolation."""
    import logging

    log_handler = attach_subprocess_file_handler(log_path)
    worker_logger = logging.getLogger("alchemix.jobs.worker")
    qos_info = disable_windows_power_throttling()
    worker_logger.info("Worker CPU QoS tuning: %s", qos_info)
    if hardware_backend == "cpu":
        cpu_policy = compute_cpu_tuning_policy()
        affinity_applied = apply_windows_cpu_affinity(cpu_policy.affinity_mask)
        worker_logger.info(
            "Worker CPU tuning policy: %s affinity_applied=%s",
            cpu_policy,
            affinity_applied,
        )
    started = time.perf_counter()
    try:
        from alchemix.installer.manifest import load_manifest

        worker_logger.info(
            "Job %s started in subprocess (task=%s, mode=%s, backend=%s, audio=%s)",
            job_id,
            task,
            mode_id,
            hardware_backend,
            audio_path,
        )

        def _emit(pct: float, stage: str) -> None:
            ipc_queue.put({"type": "progress", "job_id": job_id, "progress": pct, "stage": stage})

        _emit(1.0, "loading_audio")
        import soundfile as sf

        data, sr = sf.read(audio_path, dtype="float32", always_2d=True)
        audio = data.T  # shape (channels, samples)

        manifest = load_manifest(Path(manifest_path) if manifest_path else None)
        router = InferenceRouter()

        stems = _execute_task_with_oom_retry(
            task=task,
            mode_id=mode_id,
            audio=audio,
            sample_rate=int(sr),
            models_dir=Path(models_dir),
            manifest=manifest,
            router=router,
            hardware=hardware_backend,
            initial_chunk_size=chunk_size,
            on_progress=_emit,
        )

        _emit(96.0, "writing_wav")
        tmp_path = Path(tmp_dir)
        tmp_path.mkdir(parents=True, exist_ok=True)
        written: dict[str, str] = {}
        for stem_name, stem_audio in stems.items():
            out_file = tmp_path / f"{stem_name}.wav"
            write_wav_pcm24(out_file, stem_audio, sample_rate=OUTPUT_SAMPLE_RATE)
            written[stem_name] = str(out_file)

        duration_s = time.perf_counter() - started
        worker_logger.info(
            "Job %s completed in %.2fs (stems=%s)",
            job_id,
            duration_s,
            list(written.keys()),
        )
        ipc_queue.put({"type": "completed", "job_id": job_id, "stems": written})
    except AlchemixError as exc:
        worker_logger.error(
            "Job %s failed with AlchemixError %s: %s\n%s",
            job_id,
            exc.error_code,
            exc,
            traceback.format_exc(),
        )
        ipc_queue.put({"type": "error", "job_id": job_id, "error": exc.to_dict()})
    except Exception as exc:
        worker_logger.error(
            "Job %s failed with unexpected error: %s\n%s",
            job_id,
            exc,
            traceback.format_exc(),
        )
        ipc_queue.put(
            {
                "type": "error",
                "job_id": job_id,
                "error": {
                    "error_code": "ERR_INTERNAL",
                    "i18n_key": "errors.internal",
                    "details": {"message": str(exc)},
                },
            }
        )
    finally:
        detach_subprocess_file_handler(log_handler)


class JobManager:
    """Orchestrates isolated Zero-Idle inference subprocesses with atomic commit/cancel."""

    def __init__(
        self,
        config_manager: ConfigManager,
        mode_manager: ModeManager,
        models_dir: Path,
        *,
        manifest_path: Path | None = None,
        disk_free_fn: DiskFreeFn | None = None,
        event_callback: EventCallback | None = None,
        worker_target: WorkerTarget | None = None,
        diagnostic_logger: DiagnosticLogManager | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.mode_manager = mode_manager
        self.models_dir = Path(models_dir)
        self.manifest_path = Path(manifest_path) if manifest_path is not None else None
        self._disk_free_fn = disk_free_fn if disk_free_fn is not None else _default_disk_free_bytes
        self._event_callback = event_callback
        self._worker_target = (
            worker_target if worker_target is not None else _subprocess_worker_entry
        )
        self._diagnostic_logger = diagnostic_logger

        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}
        self._processes: dict[str, Any] = {}
        self._monitors: dict[str, threading.Thread] = {}
        self._active_job_id: str | None = None
        self._cancelled_emitted: set[str] = set()

    def _emit_cancelled_once(self, record: JobRecord) -> dict[str, Any]:
        with self._lock:
            record.status = "cancelled"
            record.stage = "cancelled"
            if self._active_job_id == record.job_id:
                self._active_job_id = None
            self._processes.pop(record.job_id, None)
            should_emit = record.job_id not in self._cancelled_emitted
            if should_emit:
                self._cancelled_emitted.add(record.job_id)
            payload = record.to_dict()
        if should_emit:
            if self._diagnostic_logger is not None:
                self._diagnostic_logger.log_event(
                    "job",
                    f"Job {record.job_id} cancelled",
                    job_id=record.job_id,
                    task=record.task,
                    mode=record.mode_id,
                )
            self._emit_event("job.cancelled", payload)
        return payload

    def _emit_event(self, event_name: str, payload: dict[str, Any]) -> None:
        if self._event_callback is not None:
            self._event_callback(event_name, payload)

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_job_id(self) -> str | None:
        with self._lock:
            return self._active_job_id

    def _preflight_validate(
        self,
        task: TaskType,
        duration_sec: float,
        output_root: Path,
    ) -> ModeId:
        config = self.config_manager.load()
        if not config.installed_modes or config.active_mode is None:
            raise NoModeInstalledError(
                "No mode is installed; install at least one mode before extracting audio."
            )

        active_mode = config.active_mode
        status, missing = self.mode_manager.validate_mode_integrity(active_mode)
        if status != "installed":
            raise ModeIncompleteError(
                f"Active mode {active_mode!r} is incomplete (status={status}).",
                details={"mode": active_mode, "status": status, "missing_assets": missing},
            )

        estimated = estimate_output_bytes(duration_sec, task, active_mode)
        required = int(estimated * OUTPUT_DISK_SAFETY_FACTOR)
        free_bytes = self._disk_free_fn(output_root)
        if free_bytes < required:
            raise InsufficientDiskSpaceError(
                f"Insufficient disk space for job: need {required} bytes, have {free_bytes}.",
                details={
                    "required_bytes": required,
                    "free_bytes": free_bytes,
                    "estimated_output_bytes": estimated,
                },
            )

        return active_mode

    def start_job(
        self,
        *,
        audio_path: Path,
        task: TaskType,
        duration_sec: float = 0.0,
        output_dir: Path | None = None,
        hardware_backend: str | None = None,
        chunk_size: int | None = None,
        worker_kwargs: dict[str, Any] | None = None,
    ) -> JobRecord:
        """Validate preflight conditions and spawn an isolated Zero-Idle subprocess."""
        config = self.config_manager.load()
        target_output_root = Path(output_dir) if output_dir is not None else Path(config.output_dir)
        active_mode = self._preflight_validate(task, duration_sec, target_output_root)

        with self._lock:
            if self._active_job_id is not None:
                raise RuntimeError(f"Another job is already active: {self._active_job_id}")

            job_id = uuid.uuid4().hex[:12]
            song_stem = Path(audio_path).stem or "audio"
            tmp_dir = target_output_root / f".tmp_{job_id}"
            record = JobRecord(
                job_id=job_id,
                song_stem=song_stem,
                task=task,
                mode_id=active_mode,
                output_root=target_output_root,
                tmp_dir=tmp_dir,
                status="running",
                stage="starting",
            )
            self._jobs[job_id] = record
            self._active_job_id = job_id

        try:
            target_output_root.mkdir(parents=True, exist_ok=True)
            tmp_dir.mkdir(parents=True, exist_ok=True)

            ctx = multiprocessing.get_context("spawn")
            ipc_queue = ctx.Queue()
            configured_or_explicit = hardware_backend or config.active_backend
            detected_backend: str | None = None
            if configured_or_explicit is None:
                try:
                    profile = get_cached_hardware_profile()
                    detected_backend = profile.to_dict().get("recommended_backend")
                except Exception:
                    detected_backend = None
            effective = resolve_effective_backend(
                configured_or_explicit,
                detected_backend=detected_backend,
            )
            kwargs: dict[str, Any] = {
                "job_id": job_id,
                "task": task,
                "mode_id": active_mode,
                "audio_path": str(audio_path),
                "tmp_dir": str(tmp_dir),
                "models_dir": str(self.models_dir),
                "manifest_path": (
                    str(self.manifest_path) if self.manifest_path is not None else None
                ),
                "hardware_backend": effective.backend,
                "chunk_size": chunk_size,
            }
            if (
                self._worker_target is _subprocess_worker_entry
                and self._diagnostic_logger is not None
                and self._diagnostic_logger.enabled
                and self._diagnostic_logger.log_path is not None
            ):
                kwargs["log_path"] = str(self._diagnostic_logger.log_path)
            if worker_kwargs:
                kwargs.update(worker_kwargs)

            process = ctx.Process(
                target=self._worker_target,
                args=(ipc_queue,),
                kwargs=kwargs,
                daemon=True,
            )
            process.start()
            if self._diagnostic_logger is not None:
                self._diagnostic_logger.log_event(
                    "job",
                    f"Job {job_id} started",
                    job_id=job_id,
                    task=task,
                    mode=active_mode,
                    backend=kwargs["hardware_backend"],
                    configured_backend=effective.configured_backend,
                    backend_source=effective.source,
                    backend_override=effective.is_override,
                )
        except Exception:
            with self._lock:
                if self._active_job_id == job_id:
                    self._active_job_id = None
                self._jobs.pop(job_id, None)
                self._processes.pop(job_id, None)
            try:
                _rmtree_with_retry(tmp_dir)
            except OSError:
                pass
            raise

        monitor = threading.Thread(
            target=self._monitor_process,
            args=(job_id, process, ipc_queue),
            daemon=True,
        )
        with self._lock:
            self._processes[job_id] = process
            self._monitors[job_id] = monitor
        monitor.start()
        return record

    def _commit_job_output(self, record: JobRecord, stem_tmp_files: dict[str, str]) -> None:
        stem_names = list(stem_tmp_files.keys())
        final_dir, target_names = resolve_output_dir_and_files(
            record.output_root,
            record.song_stem,
            record.task,
            stem_names,
        )
        # Rename files inside .tmp_<job_id>/ before atomic folder os.replace().
        final_files: dict[str, str] = {}
        for stem, tmp_file_str in stem_tmp_files.items():
            tmp_file = Path(tmp_file_str)
            target_filename = target_names[stem]
            renamed_in_tmp = record.tmp_dir / target_filename
            if tmp_file.exists() and tmp_file != renamed_in_tmp:
                os.replace(tmp_file, renamed_in_tmp)
            final_files[stem] = str(final_dir / target_filename)

        os.replace(record.tmp_dir, final_dir)
        record.final_dir = final_dir
        record.output_files = final_files

    def _monitor_process(self, job_id: str, process: Any, ipc_queue: Any) -> None:
        completed_payload: dict[str, Any] | None = None
        error_payload: dict[str, Any] | None = None

        while True:
            try:
                msg = ipc_queue.get(timeout=0.05)
            except Exception:
                msg = None

            if isinstance(msg, dict):
                msg_type = msg.get("type")
                progress_payload: dict[str, Any] | None = None
                with self._lock:
                    record = self._jobs.get(job_id)
                    if record is None or record.status in {"cancelling", "cancelled"}:
                        break
                    if msg_type == "progress":
                        record.progress = float(msg.get("progress", record.progress))
                        record.stage = str(msg.get("stage", record.stage))
                        progress_payload = record.to_dict()
                    elif msg_type == "completed":
                        completed_payload = msg
                        break
                    elif msg_type == "error":
                        error_payload = msg.get("error")
                        break
                if progress_payload is not None:
                    self._emit_event("job.progress", progress_payload)

            if not process.is_alive():
                # Drain any final queued message before exiting loop.
                try:
                    while True:
                        tail = ipc_queue.get_nowait()
                        if isinstance(tail, dict):
                            if tail.get("type") == "completed":
                                completed_payload = tail
                            elif tail.get("type") == "error":
                                error_payload = tail.get("error")
                except Exception:
                    pass
                break

        process.join(timeout=CANCEL_GRACE_TIMEOUT_SEC)
        if process.is_alive():
            process.kill()
            process.join(timeout=1.0)

        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return
            was_cancelled = record.status in {"cancelling", "cancelled"}
            if self._active_job_id == job_id:
                self._active_job_id = None
            self._processes.pop(job_id, None)

        if was_cancelled:
            _rmtree_with_retry(record.tmp_dir)
            self._emit_cancelled_once(record)
            return

        if completed_payload is not None:
            stem_files = completed_payload.get("stems", {})
            try:
                self._commit_job_output(record, stem_files)
            except Exception as exc:
                _rmtree_with_retry(record.tmp_dir)
                with self._lock:
                    record.status = "failed"
                    record.stage = "failed"
                    record.error = {
                        "error_code": "ERR_INTERNAL",
                        "i18n_key": "errors.internal",
                        "details": {"message": str(exc)},
                    }
                self._emit_event("job.error", record.to_dict())
                if self._diagnostic_logger is not None:
                    self._diagnostic_logger.log_event(
                        "job",
                        f"Job {record.job_id} commit failed",
                        job_id=record.job_id,
                        error=record.error,
                    )
                return

            with self._lock:
                record.status = "completed"
                record.progress = 100.0
                record.stage = "completed"
            if self._diagnostic_logger is not None:
                self._diagnostic_logger.log_event(
                    "job",
                    f"Job {record.job_id} completed",
                    job_id=record.job_id,
                    task=record.task,
                    mode=record.mode_id,
                    output_dir=str(record.final_dir) if record.final_dir else None,
                )
            self._emit_event("job.completed", record.to_dict())
            return

        _rmtree_with_retry(record.tmp_dir)
        with self._lock:
            record.status = "failed"
            record.stage = "failed"
            record.error = error_payload or {
                "error_code": "ERR_INTERNAL",
                "i18n_key": "errors.internal",
                "details": {"exit_code": process.exitcode},
            }
        if self._diagnostic_logger is not None:
            self._diagnostic_logger.log_event(
                "job",
                f"Job {record.job_id} failed",
                job_id=record.job_id,
                task=record.task,
                mode=record.mode_id,
                error=record.error,
            )
        self._emit_event("job.error", record.to_dict())

    def cancel(self, job_id: str) -> dict[str, Any]:
        """Immediately terminate the job subprocess and remove .tmp_<job_id>/ (0 residues)."""
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise KeyError(f"Unknown job_id: {job_id!r}")
            if record.status in {"completed", "failed", "cancelled"}:
                return record.to_dict()
            record.status = "cancelling"
            record.stage = "cancelling"
            process = self._processes.get(job_id)
            monitor = self._monitors.get(job_id)

        if process is not None and process.is_alive():
            process.terminate()
            process.join(timeout=CANCEL_GRACE_TIMEOUT_SEC)
            if process.is_alive():
                process.kill()
                process.join(timeout=1.0)

        if monitor is not None and monitor is not threading.current_thread():
            monitor.join(timeout=CANCEL_GRACE_TIMEOUT_SEC + 1.0)

        _rmtree_with_retry(record.tmp_dir)

        return self._emit_cancelled_once(record)

    def wait_for_job(self, job_id: str, timeout: float = 30.0) -> JobRecord:
        """Wait until the specified job reaches a terminal state."""
        with self._lock:
            monitor = self._monitors.get(job_id)
        if monitor is not None:
            monitor.join(timeout=timeout)
        record = self.get_job(job_id)
        if record is None:
            raise KeyError(f"Unknown job_id: {job_id!r}")
        return record


__all__ = [
    "CANCEL_GRACE_TIMEOUT_SEC",
    "DEFAULT_INITIAL_CHUNK_SIZE",
    "OUTPUT_CHANNELS",
    "OUTPUT_DISK_SAFETY_FACTOR",
    "OUTPUT_SAMPLE_RATE",
    "RMTREE_MAX_RETRIES",
    "RMTREE_RETRY_DELAY_SEC",
    "JobManager",
    "JobRecord",
    "JobStatus",
    "cleanup_tmp_jobs",
    "estimate_output_bytes",
    "resolve_output_dir_and_files",
    "write_wav_pcm24",
]
