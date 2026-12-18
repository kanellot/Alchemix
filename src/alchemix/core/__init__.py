"""Core configuration, domain errors, and job orchestration."""

from __future__ import annotations

from typing import Any

from alchemix.core.config import AppConfig, ConfigManager, UiPreferences
from alchemix.core.errors import AlchemixError, AlchemixWarning

_LAZY_JOB_EXPORTS = {
    "JobManager",
    "JobRecord",
    "JobStatus",
    "cleanup_tmp_jobs",
    "estimate_output_bytes",
    "resolve_output_dir_and_files",
    "write_wav_pcm24",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_JOB_EXPORTS:
        from alchemix.core import jobs

        return getattr(jobs, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "AlchemixError",
    "AlchemixWarning",
    "AppConfig",
    "ConfigManager",
    "JobManager",
    "JobRecord",
    "JobStatus",
    "UiPreferences",
    "cleanup_tmp_jobs",
    "estimate_output_bytes",
    "resolve_output_dir_and_files",
    "write_wav_pcm24",
]
