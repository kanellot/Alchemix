"""Core domain exceptions and warning definitions for Alchemix (SPEC-TECH §5)."""

from __future__ import annotations

from typing import Any

ERR_NO_INTERNET = "ERR_NO_INTERNET"
ERR_ASSET_UNREACHABLE = "ERR_ASSET_UNREACHABLE"
ERR_CHECKSUM_MISMATCH = "ERR_CHECKSUM_MISMATCH"
ERR_INSUFFICIENT_DISK_SPACE = "ERR_INSUFFICIENT_DISK_SPACE"
ERR_AUDIO_UNSUPPORTED_OR_CORRUPT = "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT"
ERR_NO_MODE_INSTALLED = "ERR_NO_MODE_INSTALLED"
ERR_MODE_INCOMPLETE = "ERR_MODE_INCOMPLETE"
ERR_INFERENCE_OOM = "ERR_INFERENCE_OOM"
WARN_NVIDIA_DRIVER_OUTDATED = "WARN_NVIDIA_DRIVER_OUTDATED"
WARN_LINUX_KFD_PERMISSIONS = "WARN_LINUX_KFD_PERMISSIONS"


class AlchemixError(Exception):
    """Base typed exception for all domain errors and structured warnings."""

    error_code: str = "ERR_INTERNAL"
    http_status: int = 500
    i18n_key: str = "errors.internal"
    is_warning: bool = False

    def __init__(
        self,
        message: str | None = None,
        *,
        details: dict[str, Any] | None = None,
        error_code: str | None = None,
        http_status: int | None = None,
        i18n_key: str | None = None,
    ) -> None:
        if error_code is not None:
            self.error_code = error_code
        if http_status is not None:
            self.http_status = http_status
        if i18n_key is not None:
            self.i18n_key = i18n_key
        self.details: dict[str, Any] = dict(details) if details is not None else {}
        super().__init__(message or self.error_code)

    def to_dict(self) -> dict[str, Any]:
        """Return the uniform HTTP/WS error payload required by SPEC-TECH §5."""
        return {
            "error_code": self.error_code,
            "i18n_key": self.i18n_key,
            "details": dict(self.details),
        }


class AlchemixWarning(AlchemixError):  # noqa: N818
    """Base class for non-fatal actionable warnings (HTTP 200)."""

    http_status: int = 200
    is_warning: bool = True


class NoInternetError(AlchemixError):
    error_code = ERR_NO_INTERNET
    http_status = 503
    i18n_key = "errors.no_internet"


class AssetUnreachableError(AlchemixError):
    error_code = ERR_ASSET_UNREACHABLE
    http_status = 502
    i18n_key = "errors.asset_unreachable"


class ChecksumMismatchError(AlchemixError):
    error_code = ERR_CHECKSUM_MISMATCH
    http_status = 502
    i18n_key = "errors.checksum_mismatch"


class InsufficientDiskSpaceError(AlchemixError):
    error_code = ERR_INSUFFICIENT_DISK_SPACE
    http_status = 507
    i18n_key = "errors.insufficient_disk_space"


class AudioUnsupportedOrCorruptError(AlchemixError):
    error_code = ERR_AUDIO_UNSUPPORTED_OR_CORRUPT
    http_status = 422
    i18n_key = "errors.audio_unsupported_or_corrupt"


class NoModeInstalledError(AlchemixError):
    error_code = ERR_NO_MODE_INSTALLED
    http_status = 409
    i18n_key = "errors.no_mode_installed"


class ModeIncompleteError(AlchemixError):
    error_code = ERR_MODE_INCOMPLETE
    http_status = 409
    i18n_key = "errors.mode_incomplete"


class InferenceOomError(AlchemixError):
    error_code = ERR_INFERENCE_OOM
    http_status = 500
    i18n_key = "errors.inference_oom"


class NvidiaDriverOutdatedWarning(AlchemixWarning):
    error_code = WARN_NVIDIA_DRIVER_OUTDATED
    http_status = 200
    i18n_key = "errors.warn_nvidia_driver_outdated"


class LinuxKfdPermissionsWarning(AlchemixWarning):
    error_code = WARN_LINUX_KFD_PERMISSIONS
    http_status = 200
    i18n_key = "errors.warn_linux_kfd_permissions"


ERROR_REGISTRY: dict[str, type[AlchemixError]] = {
    ERR_NO_INTERNET: NoInternetError,
    ERR_ASSET_UNREACHABLE: AssetUnreachableError,
    ERR_CHECKSUM_MISMATCH: ChecksumMismatchError,
    ERR_INSUFFICIENT_DISK_SPACE: InsufficientDiskSpaceError,
    ERR_AUDIO_UNSUPPORTED_OR_CORRUPT: AudioUnsupportedOrCorruptError,
    ERR_NO_MODE_INSTALLED: NoModeInstalledError,
    ERR_MODE_INCOMPLETE: ModeIncompleteError,
    ERR_INFERENCE_OOM: InferenceOomError,
    WARN_NVIDIA_DRIVER_OUTDATED: NvidiaDriverOutdatedWarning,
    WARN_LINUX_KFD_PERMISSIONS: LinuxKfdPermissionsWarning,
}

__all__ = [
    "ERROR_REGISTRY",
    "ERR_ASSET_UNREACHABLE",
    "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT",
    "ERR_CHECKSUM_MISMATCH",
    "ERR_INFERENCE_OOM",
    "ERR_INSUFFICIENT_DISK_SPACE",
    "ERR_MODE_INCOMPLETE",
    "ERR_NO_INTERNET",
    "ERR_NO_MODE_INSTALLED",
    "WARN_LINUX_KFD_PERMISSIONS",
    "WARN_NVIDIA_DRIVER_OUTDATED",
    "AlchemixError",
    "AlchemixWarning",
    "AssetUnreachableError",
    "AudioUnsupportedOrCorruptError",
    "ChecksumMismatchError",
    "InferenceOomError",
    "InsufficientDiskSpaceError",
    "LinuxKfdPermissionsWarning",
    "ModeIncompleteError",
    "NoInternetError",
    "NoModeInstalledError",
    "NvidiaDriverOutdatedWarning",
]
