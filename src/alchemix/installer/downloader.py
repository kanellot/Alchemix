"""Resilient transactional model downloader with SHA-256 checks (SPEC-TECH §§2.2, 5, ADR-008)."""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alchemix.core.config import ModeId
from alchemix.core.errors import (
    AssetUnreachableError,
    ChecksumMismatchError,
    InsufficientDiskSpaceError,
    NoInternetError,
)
from alchemix.installer.manifest import ModelEntry, ModelsManifest, ModelSource

DISK_SPACE_SAFETY_FACTOR = 1.5
CHUNK_SIZE = 1024 * 1024  # 1 MiB

ProgressCallback = Callable[[dict[str, Any]], None]
DiskFreeFn = Callable[[Path], int]
FetchFn = Callable[[ModelEntry, ModelSource, Path, threading.Event, Callable[[int], None]], None]


class DownloadCancelledError(Exception):
    """Raised internally when a download is cancelled by the user."""


@dataclass(frozen=True)
class AssetDownloadPlan:
    """Single model file queued for download."""

    model: ModelEntry
    dest_path: Path
    part_path: Path
    size_bytes: int


@dataclass(frozen=True)
class ModeDownloadPlan:
    """Pre-flight plan for downloading all missing/corrupt assets of a mode."""

    mode_id: ModeId
    assets_to_download: tuple[AssetDownloadPlan, ...]
    skipped_model_ids: tuple[str, ...]
    total_bytes: int
    required_bytes: int
    disk_free_bytes: int
    sufficient_space: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode_id,
            "assets_to_download": [
                {
                    "model_id": item.model.id,
                    "filename": item.dest_path.name,
                    "size_bytes": item.size_bytes,
                }
                for item in self.assets_to_download
            ],
            "skipped_model_ids": list(self.skipped_model_ids),
            "total_bytes": self.total_bytes,
            "required_bytes": self.required_bytes,
            "disk_free_bytes": self.disk_free_bytes,
            "sufficient_space": self.sufficient_space,
        }


def _is_placeholder_hash(expected_sha256: str) -> bool:
    stripped = expected_sha256.strip()
    return stripped.startswith("<") and stripped.endswith(">")


def compute_sha256(path: Path) -> str:
    """Compute streaming SHA-256 hex digest for a local file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file_integrity(path: Path, expected_sha256: str) -> bool:
    """Return True if path exists and satisfies expected_sha256."""
    if not path.is_file():
        return False
    if not expected_sha256 or _is_placeholder_hash(expected_sha256):
        return True
    actual = compute_sha256(path)
    return actual.lower() == expected_sha256.strip().lower()


def cleanup_part_files(models_dir: Path) -> int:
    """Remove any orphaned *.part files under models_dir (startup hygiene)."""
    root = Path(models_dir)
    if not root.exists():
        return 0
    removed = 0
    for part_file in root.rglob("*.part"):
        if part_file.is_file():
            try:
                part_file.unlink(missing_ok=True)
                removed += 1
            except OSError:
                pass
    return removed


def _default_disk_free_bytes(target_dir: Path) -> int:
    probe = target_dir
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return int(shutil.disk_usage(probe).free)


def _resolve_source_url(source: ModelSource) -> str:
    if source.type == "url" and source.url:
        return source.url
    if source.type == "huggingface" and source.repo_id:
        return (
            f"https://huggingface.co/{source.repo_id}/resolve/"
            f"{source.revision}/{source.filename}"
        )
    raise AssetUnreachableError(
        f"Unsupported source configuration for {source.filename!r}",
        details={"source_type": source.type, "filename": source.filename},
    )


def _is_network_error(exc: BaseException) -> bool:
    if isinstance(exc, (socket.gaierror, ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, urllib.error.URLError):
        return isinstance(exc.reason, (socket.gaierror, ConnectionError, TimeoutError, OSError))
    return False


def _download_with_httpx(
    url: str,
    part_path: Path,
    cancel_event: threading.Event,
    on_chunk: Callable[[int], None],
) -> None:
    import httpx

    headers: dict[str, str] = {}
    existing = part_path.stat().st_size if part_path.exists() else 0
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"

    try:
        with httpx.stream("GET", url, headers=headers, follow_redirects=True, timeout=60.0) as resp:
            if resp.status_code not in {200, 206}:
                raise AssetUnreachableError(
                    f"HTTP {resp.status_code} while downloading {url}",
                    details={"url": url, "status_code": resp.status_code},
                )
            mode = "ab" if resp.status_code == 206 and existing > 0 else "wb"
            with part_path.open(mode) as handle:
                for chunk in resp.iter_bytes(chunk_size=CHUNK_SIZE):
                    if cancel_event.is_set():
                        raise DownloadCancelledError()
                    if not chunk:
                        continue
                    handle.write(chunk)
                    on_chunk(len(chunk))
    except httpx.ConnectError as exc:
        raise NoInternetError(
            f"No internet connection reaching {url}",
            details={"url": url},
        ) from exc
    except httpx.TimeoutException as exc:
        raise NoInternetError(
            f"Connection timed out reaching {url}",
            details={"url": url},
        ) from exc
    except httpx.HTTPError as exc:
        raise AssetUnreachableError(
            f"HTTP transport failure for {url}: {exc}",
            details={"url": url},
        ) from exc


def _download_with_urllib(
    url: str,
    part_path: Path,
    cancel_event: threading.Event,
    on_chunk: Callable[[int], None],
) -> None:
    existing = part_path.stat().st_size if part_path.exists() else 0
    request = urllib.request.Request(url)
    if existing > 0:
        request.add_header("Range", f"bytes={existing}-")

    try:
        with urllib.request.urlopen(request, timeout=60.0) as resp:  # noqa: S310
            status = getattr(resp, "status", 200)
            if status not in {200, 206}:
                raise AssetUnreachableError(
                    f"HTTP {status} while downloading {url}",
                    details={"url": url, "status_code": status},
                )
            mode = "ab" if status == 206 and existing > 0 else "wb"
            with part_path.open(mode) as handle:
                while True:
                    if cancel_event.is_set():
                        raise DownloadCancelledError()
                    chunk = resp.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    handle.write(chunk)
                    on_chunk(len(chunk))
    except urllib.error.HTTPError as exc:
        raise AssetUnreachableError(
            f"HTTP {exc.code} while downloading {url}",
            details={"url": url, "status_code": exc.code},
        ) from exc
    except Exception as exc:
        if _is_network_error(exc):
            raise NoInternetError(
                f"No internet connection reaching {url}",
                details={"url": url},
            ) from exc
        raise AssetUnreachableError(
            f"Failed downloading {url}: {exc}",
            details={"url": url},
        ) from exc


def _default_fetch(
    model: ModelEntry,
    source: ModelSource,
    part_path: Path,
    cancel_event: threading.Event,
    on_chunk: Callable[[int], None],
) -> None:
    part_path.parent.mkdir(parents=True, exist_ok=True)
    if cancel_event.is_set():
        raise DownloadCancelledError()

    # Optional huggingface_hub fast path for Hugging Face sources.
    if source.type == "huggingface" and source.repo_id:
        try:
            from huggingface_hub import hf_hub_download

            downloaded = Path(
                hf_hub_download(
                    repo_id=source.repo_id,
                    filename=source.filename,
                    revision=source.revision,
                    token=False,
                )
            )
            if cancel_event.is_set():
                raise DownloadCancelledError()
            shutil.copyfile(downloaded, part_path)
            on_chunk(part_path.stat().st_size)
            return
        except DownloadCancelledError:
            raise
        except ImportError:
            pass
        except Exception as exc:
            if _is_network_error(exc):
                raise NoInternetError(
                    f"No internet connection reaching {source.repo_id}",
                    details={"model_id": model.id, "repo_id": source.repo_id},
                ) from exc
            # Fall back to direct streaming HTTP download.

    url = _resolve_source_url(source)
    try:
        import httpx  # noqa: F401
    except ImportError:
        _download_with_urllib(url, part_path, cancel_event, on_chunk)
        return
    _download_with_httpx(url, part_path, cancel_event, on_chunk)


class ResilientDownloader:
    """Atomic per-mode downloader using *.part staging and streaming SHA-256."""

    def __init__(
        self,
        manifest: ModelsManifest,
        models_dir: Path,
        *,
        disk_free_fn: DiskFreeFn | None = None,
        fetch_fn: FetchFn | None = None,
    ) -> None:
        self.manifest = manifest
        self.models_dir = Path(models_dir)
        self._disk_free_fn = disk_free_fn if disk_free_fn is not None else _default_disk_free_bytes
        self._fetch_fn = fetch_fn if fetch_fn is not None else _default_fetch

    def model_file_path(self, mode_id: ModeId, model: ModelEntry) -> Path:
        """Return the isolated checkpoint path: <models_dir>/<mode_id>/<model_id>/<filename>."""
        return self.models_dir / mode_id / model.id / model.primary_filename

    def plan_mode_download(
        self,
        mode_id: ModeId,
        *,
        check_disk_space: bool = True,
    ) -> ModeDownloadPlan:
        """Build a pre-flight download plan for mode_id, skipping valid local files."""
        assets: list[AssetDownloadPlan] = []
        skipped: list[str] = []
        total_bytes = 0

        for model in self.manifest.get_mode_models(mode_id):
            dest_path = self.model_file_path(mode_id, model)
            if verify_file_integrity(dest_path, model.sha256):
                skipped.append(model.id)
                continue
            part_path = dest_path.with_name(f"{dest_path.name}.part")
            assets.append(
                AssetDownloadPlan(
                    model=model,
                    dest_path=dest_path,
                    part_path=part_path,
                    size_bytes=model.size_bytes,
                )
            )
            total_bytes += model.size_bytes

        required_bytes = int(total_bytes * DISK_SPACE_SAFETY_FACTOR)
        disk_free = self._disk_free_fn(self.models_dir / mode_id)
        sufficient = disk_free >= required_bytes

        if check_disk_space and not sufficient:
            raise InsufficientDiskSpaceError(
                f"Insufficient disk space for mode {mode_id!r}: "
                f"need {required_bytes} bytes, have {disk_free} bytes",
                details={
                    "mode": mode_id,
                    "required_bytes": required_bytes,
                    "free_bytes": disk_free,
                    "total_pending_bytes": total_bytes,
                },
            )

        return ModeDownloadPlan(
            mode_id=mode_id,
            assets_to_download=tuple(assets),
            skipped_model_ids=tuple(skipped),
            total_bytes=total_bytes,
            required_bytes=required_bytes,
            disk_free_bytes=disk_free,
            sufficient_space=sufficient,
        )

    def _cleanup_cancelled(
        self,
        mode_id: ModeId,
        touched_parts: list[Path],
        *,
        is_new_mode: bool,
    ) -> None:
        for part_path in touched_parts:
            part_path.unlink(missing_ok=True)
        mode_dir = self.models_dir / mode_id
        cleanup_part_files(mode_dir)
        if is_new_mode and mode_dir.exists():
            shutil.rmtree(mode_dir, ignore_errors=False)

    def download_mode(
        self,
        mode_id: ModeId,
        *,
        is_new_mode: bool = False,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ModeDownloadPlan:
        """Download all missing/corrupt files for mode_id atomically."""
        plan = self.plan_mode_download(mode_id, check_disk_space=True)
        event = cancel_event if cancel_event is not None else threading.Event()
        touched_parts: list[Path] = []

        bytes_downloaded = 0
        start_time = time.monotonic()
        last_emit = 0.0

        def _emit(stage: str, *, force: bool = False, model_id: str | None = None) -> None:
            if on_progress is None:
                return
            nonlocal last_emit
            now = time.monotonic()
            if not force and (now - last_emit) < 0.2:
                return
            last_emit = now
            elapsed = max(now - start_time, 1e-6)
            speed_bps = bytes_downloaded / elapsed
            remaining = max(plan.total_bytes - bytes_downloaded, 0)
            eta_sec = (remaining / speed_bps) if speed_bps > 0 else None
            payload: dict[str, Any] = {
                "mode": mode_id,
                "stage": stage,
                "bytes_downloaded": bytes_downloaded,
                "total_bytes": plan.total_bytes,
                "speed_bps": speed_bps,
                "eta_sec": eta_sec,
            }
            if model_id is not None:
                payload["model_id"] = model_id
            on_progress(payload)

        if not plan.assets_to_download:
            _emit("completed", force=True)
            return plan

        try:
            for asset in plan.assets_to_download:
                if event.is_set():
                    raise DownloadCancelledError()

                asset.dest_path.parent.mkdir(parents=True, exist_ok=True)
                touched_parts.append(asset.part_path)
                last_error: BaseException | None = None
                succeeded = False

                def _on_chunk(n_bytes: int, *, _mid: str = asset.model.id) -> None:
                    nonlocal bytes_downloaded
                    bytes_downloaded += int(n_bytes)
                    _emit("downloading", model_id=_mid)

                for source in asset.model.sources:
                    if event.is_set():
                        raise DownloadCancelledError()
                    asset.part_path.unlink(missing_ok=True)
                    try:
                        self._fetch_fn(asset.model, source, asset.part_path, event, _on_chunk)
                    except DownloadCancelledError:
                        raise
                    except NoInternetError:
                        asset.part_path.unlink(missing_ok=True)
                        raise
                    except AssetUnreachableError as exc:
                        asset.part_path.unlink(missing_ok=True)
                        last_error = exc
                        continue

                    if event.is_set():
                        raise DownloadCancelledError()

                    _emit("verifying", force=True, model_id=asset.model.id)
                    if not verify_file_integrity(asset.part_path, asset.model.sha256):
                        asset.part_path.unlink(missing_ok=True)
                        last_error = ChecksumMismatchError(
                            f"SHA-256 mismatch for model {asset.model.id!r}",
                            details={
                                "model_id": asset.model.id,
                                "filename": asset.dest_path.name,
                                "expected_sha256": asset.model.sha256,
                            },
                        )
                        continue

                    os.replace(asset.part_path, asset.dest_path)
                    succeeded = True
                    break

                if not succeeded:
                    if isinstance(last_error, (ChecksumMismatchError, AssetUnreachableError)):
                        raise last_error
                    raise AssetUnreachableError(
                        f"All sources failed for model {asset.model.id!r}",
                        details={"model_id": asset.model.id},
                    )
        except DownloadCancelledError:
            self._cleanup_cancelled(mode_id, touched_parts, is_new_mode=is_new_mode)
            _emit("cancelled", force=True)
            raise
        except BaseException:
            for part_path in touched_parts:
                part_path.unlink(missing_ok=True)
            raise

        _emit("completed", force=True)
        return plan


__all__ = [
    "DISK_SPACE_SAFETY_FACTOR",
    "AssetDownloadPlan",
    "DiskFreeFn",
    "DownloadCancelledError",
    "FetchFn",
    "ModeDownloadPlan",
    "ProgressCallback",
    "ResilientDownloader",
    "cleanup_part_files",
    "compute_sha256",
    "verify_file_integrity",
]
