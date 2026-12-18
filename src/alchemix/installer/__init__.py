"""Model manifest loading, resilient downloads, and mode-isolated management."""

from __future__ import annotations

from alchemix.installer.downloader import (
    DISK_SPACE_SAFETY_FACTOR,
    AssetDownloadPlan,
    DownloadCancelledError,
    ModeDownloadPlan,
    ResilientDownloader,
    cleanup_part_files,
    compute_sha256,
    verify_file_integrity,
)
from alchemix.installer.manager import ModeManager, ModeStatus
from alchemix.installer.manifest import (
    DEFAULT_MANIFEST_PATH,
    REQUIRED_TASKS,
    ModelEntry,
    ModelRequirements,
    ModelsManifest,
    ModelSource,
    load_manifest,
)

__all__ = [
    "DEFAULT_MANIFEST_PATH",
    "DISK_SPACE_SAFETY_FACTOR",
    "REQUIRED_TASKS",
    "AssetDownloadPlan",
    "DownloadCancelledError",
    "ModeDownloadPlan",
    "ModeManager",
    "ModeStatus",
    "ModelEntry",
    "ModelRequirements",
    "ModelSource",
    "ModelsManifest",
    "ResilientDownloader",
    "cleanup_part_files",
    "compute_sha256",
    "load_manifest",
    "verify_file_integrity",
]
