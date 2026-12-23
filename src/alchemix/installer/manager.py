"""Atomic mode-isolated model manager (SPEC-TECH §2.2, ADR-005, ADR-008)."""

from __future__ import annotations

import logging
import shutil
import threading
from pathlib import Path
from typing import Any, Literal

from alchemix.core.config import VALID_MODES, ConfigManager, ModeId
from alchemix.core.errors import ModeIncompleteError
from alchemix.installer.downloader import (
    ModeDownloadPlan,
    ProgressCallback,
    ResilientDownloader,
    verify_file_integrity,
)
from alchemix.installer.manifest import ModelsManifest

logger = logging.getLogger("alchemix.installer.manager")

ModeStatus = Literal["installed", "incomplete", "not_installed"]


def _dir_size_bytes(directory: Path) -> int:
    if not directory.exists():
        return 0
    total = 0
    for item in directory.rglob("*"):
        if item.is_file():
            try:
                total += item.stat().st_size
            except OSError:
                continue
    return total


class ModeManager:
    """Manages isolated per-mode model directories without cross-mode sharing."""

    def __init__(
        self,
        config_manager: ConfigManager,
        manifest: ModelsManifest,
        models_dir: Path,
        downloader: ResilientDownloader | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.manifest = manifest
        self.models_dir = Path(models_dir)
        self.downloader = (
            downloader
            if downloader is not None
            else ResilientDownloader(manifest=manifest, models_dir=self.models_dir)
        )

    def _check_mode_id(self, mode_id: ModeId) -> None:
        if mode_id not in VALID_MODES:
            raise ValueError(f"Unsupported mode_id {mode_id!r}; expected one of {VALID_MODES}")

    def mode_dir(self, mode_id: ModeId) -> Path:
        """Return the isolated directory for mode_id."""
        self._check_mode_id(mode_id)
        return self.models_dir / mode_id

    def validate_mode_integrity(self, mode_id: ModeId) -> tuple[ModeStatus, list[str]]:
        """Validate all expected model files and SHA-256 digests under <models_dir>/<mode_id>/."""
        self._check_mode_id(mode_id)
        expected_models = self.manifest.get_mode_models(mode_id)
        missing_or_corrupt: list[str] = []
        valid_count = 0

        for model in expected_models:
            dest_path = self.downloader.model_file_path(mode_id, model)
            if verify_file_integrity(dest_path, model.sha256):
                valid_count += 1
            else:
                missing_or_corrupt.append(model.id)

        if not missing_or_corrupt:
            return "installed", []
        if valid_count == 0 and not self.mode_dir(mode_id).exists():
            return "not_installed", missing_or_corrupt
        return "incomplete", missing_or_corrupt

    def get_modes_summary(self) -> list[dict[str, Any]]:
        """Return per-mode status, real disk bytes, and task model breakdown.

        Intentionally omits any global disk total and any keep_previous_modes field.
        """
        config = self.config_manager.load()
        summaries: list[dict[str, Any]] = []
        for mode_id in VALID_MODES:
            status, missing_assets = self.validate_mode_integrity(mode_id)
            mode_path = self.mode_dir(mode_id)
            disk_bytes = _dir_size_bytes(mode_path)
            task_models = self.manifest.get_mode_task_models(mode_id)
            unique_models = self.manifest.get_mode_models(mode_id)
            expected_bytes = sum(model.size_bytes for model in unique_models)
            summaries.append(
                {
                    "mode": mode_id,
                    "status": status,
                    "is_active": config.active_mode == mode_id,
                    "is_installed": mode_id in config.installed_modes and status == "installed",
                    "disk_bytes": disk_bytes,
                    "expected_bytes": expected_bytes,
                    "missing_assets": missing_assets,
                    "tasks": {
                        task_name: [
                            {"id": model.id, "name": model.name, "size_bytes": model.size_bytes}
                            for model in models
                        ]
                        for task_name, models in task_models.items()
                    },
                }
            )
        return summaries

    def install_mode(
        self,
        mode_id: ModeId,
        *,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ModeDownloadPlan:
        """Atomically install all assets for mode_id without touching other modes."""
        self._check_mode_id(mode_id)
        config = self.config_manager.load()
        is_new_mode = mode_id not in config.installed_modes and not self.mode_dir(mode_id).exists()
        logger.info("Installing mode=%s is_new_mode=%s", mode_id, is_new_mode)

        plan = self.downloader.download_mode(
            mode_id,
            is_new_mode=is_new_mode,
            cancel_event=cancel_event,
            on_progress=on_progress,
        )

        # Re-read config after download in case other preferences changed.
        latest = self.config_manager.load()
        installed = list(latest.installed_modes)
        if mode_id not in installed:
            installed.append(mode_id)
        active = latest.active_mode if latest.active_mode is not None else mode_id
        self.config_manager.update(installed_modes=installed, active_mode=active)
        logger.info(
            "Mode installed: mode=%s active_mode=%s installed_modes=%s",
            mode_id,
            active,
            installed,
        )
        return plan

    def activate_mode(self, mode_id: ModeId) -> dict[str, Any]:
        """Set active_mode = mode_id after verifying installed integrity."""
        self._check_mode_id(mode_id)
        status, missing_assets = self.validate_mode_integrity(mode_id)
        if status != "installed":
            logger.warning(
                "Cannot activate mode=%s: status=%s missing_assets=%s",
                mode_id,
                status,
                missing_assets,
            )
            raise ModeIncompleteError(
                f"Mode {mode_id!r} cannot be activated (status={status})",
                details={
                    "mode": mode_id,
                    "status": status,
                    "missing_assets": missing_assets,
                },
            )
        config = self.config_manager.load()
        prev_active = config.active_mode
        installed = list(config.installed_modes)
        if mode_id not in installed:
            installed.append(mode_id)
        updated = self.config_manager.update(installed_modes=installed, active_mode=mode_id)
        logger.info(
            "Mode activated: %s -> %s (installed_modes=%s)",
            prev_active,
            updated.active_mode,
            list(updated.installed_modes),
        )
        return {
            "active_mode": updated.active_mode,
            "installed_modes": list(updated.installed_modes),
        }

    def repair_mode(
        self,
        mode_id: ModeId,
        *,
        cancel_event: threading.Event | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> ModeDownloadPlan:
        """Redownload only missing or corrupt files for mode_id."""
        self._check_mode_id(mode_id)
        status, missing = self.validate_mode_integrity(mode_id)
        logger.info(
            "Repairing mode=%s current_status=%s missing_assets=%s",
            mode_id,
            status,
            missing,
        )
        plan = self.downloader.download_mode(
            mode_id,
            is_new_mode=False,
            cancel_event=cancel_event,
            on_progress=on_progress,
        )
        config = self.config_manager.load()
        installed = list(config.installed_modes)
        if mode_id not in installed:
            installed.append(mode_id)
        active = config.active_mode if config.active_mode is not None else mode_id
        self.config_manager.update(installed_modes=installed, active_mode=active)
        logger.info(
            "Mode repaired: mode=%s active_mode=%s installed_modes=%s",
            mode_id,
            active,
            installed,
        )
        return plan

    def delete_mode(self, mode_id: ModeId) -> dict[str, Any]:
        """Atomically delete <models_dir>/<mode_id>/, even if active or last installed."""
        self._check_mode_id(mode_id)
        mode_path = self.mode_dir(mode_id)
        freed_bytes = _dir_size_bytes(mode_path)
        logger.info("Deleting mode=%s path=%s freed_bytes=%d", mode_id, mode_path, freed_bytes)
        if mode_path.exists():
            shutil.rmtree(mode_path, ignore_errors=False)

        config = self.config_manager.load()
        prev_active = config.active_mode
        remaining = [m for m in config.installed_modes if m != mode_id]
        next_active: ModeId | None
        if not remaining:
            next_active = None
        elif config.active_mode == mode_id:
            next_active = remaining[0]
        else:
            next_active = config.active_mode

        updated = self.config_manager.update(
            installed_modes=remaining,
            active_mode=next_active,
        )
        logger.info(
            "Mode deleted: mode=%s active_mode=%s->%s installed_modes=%s",
            mode_id,
            prev_active,
            updated.active_mode,
            list(updated.installed_modes),
        )
        return {
            "mode": mode_id,
            "freed_bytes": freed_bytes,
            "active_mode": updated.active_mode,
            "installed_modes": list(updated.installed_modes),
        }


__all__ = [
    "ModeManager",
    "ModeStatus",
]
