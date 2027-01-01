"""Managed .venv bootstrapper using uv and lockfile hash caching."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from alchemix.platform.hardware import BackendId, HardwareProfile, detect_hardware
from alchemix.platform.logging_base import (
    MAX_LOG_FILES,
    attach_file_handler,
    detach_file_handler,
    has_file_handler,
    is_diagnostic_logging_enabled,
    next_log_path,
    prune_old_logs,
    redact_secrets,
    sanitize_log_line_text,
    windows_subprocess_kwargs,
)

logger = logging.getLogger("alchemix.launcher.bootstrap")

LOCK_HASH_FILENAME = ".alchemix_lock_hash"
APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"
DEFAULT_PYTHON_VERSION = "3.12"
_SMOKE_DEVICE_STAGE_MARKER = "__ALCHEMIX_STAGE__=DEVICE"
_CORRUPT_ATTR_RE = re.compile(r"module '([A-Za-z0-9_.-]+)' has no attribute")
_MISSING_MODULE_RE = re.compile(r"No module named '([A-Za-z0-9_.-]+)'")
_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*\Z")

CommandRunner = Callable[[Sequence[str], Path | None], int]
SmokeTestFn = Callable[[Path, BackendId], bool]


def open_bootstrap_log_if_enabled(
    data_dir: Path,
    config_path: Path | None = None,
) -> logging.FileHandler | None:
    """Open a rotating bootstrap diagnostic log unless enable_diagnostic_logs is False."""
    cfg_path = Path(config_path) if config_path is not None else Path(data_dir) / "config.json"
    if not is_diagnostic_logging_enabled(cfg_path):
        return None

    logs_dir = Path(data_dir) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    prune_old_logs(logs_dir, keep=max(0, MAX_LOG_FILES - 1))
    candidate = next_log_path(logs_dir)
    return attach_file_handler(candidate, mode="a")


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome of bootstrapping the isolated Python runtime."""

    venv_dir: Path
    python_path: Path
    backend: BackendId | None
    requested_backend: BackendId | None
    synced: bool
    degraded: bool
    lock_hash: str
    hardware_profile: HardwareProfile | None = None


def get_managed_data_dir() -> Path:
    """Return the OS-standard managed data directory using stdlib only."""
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / APP_NAME_WIN_MAC
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / APP_NAME_LINUX


def get_venv_python(venv_dir: Path) -> Path:
    """Return the platform-appropriate Python executable path inside a virtualenv."""
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def compute_file_sha256(path: Path) -> str:
    """Compute the SHA-256 hex digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fallback_backend(os_name: str, current_backend: BackendId) -> BackendId:
    """Select the safe degraded backend when a smoke test fails."""
    del os_name, current_backend
    return "cpu"


def find_uv_executable(search_dirs: Sequence[Path] | None = None) -> str:
    """Locate a bundled uv binary first, then fall back to PATH."""
    exe_names = ("uv.exe", "uv") if sys.platform == "win32" else ("uv",)
    candidates_dirs: list[Path] = []
    if search_dirs is not None:
        candidates_dirs.extend(Path(d) for d in search_dirs)
    meipass = getattr(sys, "_MEIPASS", None)
    if isinstance(meipass, str) and meipass:
        candidates_dirs.append(Path(meipass))
    exe_parent = Path(sys.executable).resolve().parent
    candidates_dirs.append(exe_parent)
    candidates_dirs.append(exe_parent / "bin")

    for directory in candidates_dirs:
        for name in exe_names:
            candidate = directory / name
            if candidate.is_file() and (sys.platform == "win32" or os.access(candidate, os.X_OK)):
                return str(candidate)

    which_uv = shutil.which("uv")
    if which_uv:
        return which_uv
    raise FileNotFoundError("Could not locate bundled 'uv' executable or find 'uv' on PATH.")


def _is_safe_managed_venv(venv_dir: Path, target_data_dir: Path) -> bool:
    """Return True only when venv_dir is a real `.venv` directory directly under target_data_dir."""
    is_junction = bool(getattr(venv_dir, "is_junction", lambda: False)())
    return (
        venv_dir.name == ".venv"
        and not venv_dir.is_symlink()
        and not is_junction
        and venv_dir.parent.resolve() == target_data_dir.resolve()
        and venv_dir.resolve() == (target_data_dir.resolve() / ".venv")
    )


def _tail_excerpt(text: str, limit: int = 1000) -> str:
    if limit <= 0:
        return ""
    cleaned = (text or "").strip()
    if len(cleaned) <= limit:
        return cleaned
    return f"...[truncated]\n{cleaned[-limit:]}"


def _extract_corrupt_package_name(stderr_text: str) -> str | None:
    if not stderr_text:
        return None
    match = _CORRUPT_ATTR_RE.search(stderr_text) or _MISSING_MODULE_RE.search(stderr_text)
    if match is None:
        return None
    top_level = match.group(1).split(".", 1)[0]
    if not _PACKAGE_NAME_RE.match(top_level):
        return None
    return top_level


def _emit_status(on_status: Callable[[str], None] | None, message: str) -> None:
    if on_status is None:
        return
    try:
        on_status(message)
    except Exception:
        logger.debug("Status callback failed for message %r", message, exc_info=True)


def _default_command_runner(
    cmd: Sequence[str],
    cwd: Path | None,
    env: dict[str, str] | None = None,
) -> int:
    completed = subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        env=env,
        check=False,
        **windows_subprocess_kwargs(),
    )
    return int(completed.returncode)


def _run_default_smoke_test(venv_python: Path, backend: BackendId) -> tuple[bool, str, str]:
    logger.info("Running backend smoke test: backend=%s python=%s", backend, venv_python)
    code = (
        "import sys\n"
        f"backend = {backend!r}\n"
        "import torch\n"
        f"print({_SMOKE_DEVICE_STAGE_MARKER!r}, flush=True)\n"
        "if backend in {'cuda', 'rocm'}:\n"
        "    assert torch.cuda.is_available(), f'{backend} requested but CUDA/ROCm unavailable'\n"
        "elif backend == 'xpu':\n"
        "    assert hasattr(torch, 'xpu') and torch.xpu.is_available(), 'XPU unavailable'\n"
        "elif backend == 'macos':\n"
        "    mps = getattr(torch.backends, 'mps', None)\n"
        "    assert mps is not None and mps.is_available(), 'MPS unavailable'\n"
        "elif backend == 'cpu':\n"
        "    _ = torch.zeros(1)\n"
        "else:\n"
        "    raise ValueError(f'Unsupported backend: {backend!r}')\n"
        "sys.exit(0)\n"
    )
    try:
        completed = subprocess.run(
            [str(venv_python), "-c", code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
            **windows_subprocess_kwargs(),
        )
    except subprocess.TimeoutExpired:
        logger.warning("Backend smoke test timed out after 30s: backend=%s", backend)
        return (False, "unknown", "timeout")
    except OSError as exc:
        logger.warning("Backend smoke test failed to launch: backend=%s error=%s", backend, exc)
        return (False, "unknown", str(exc))

    if completed.returncode == 0:
        logger.info("Backend smoke test passed: backend=%s", backend)
        return (True, "ok", "")

    stdout_text = completed.stdout or ""
    stderr_text = completed.stderr or ""
    logger.warning(
        "Backend smoke test failed: backend=%s exit_code=%d stdout=%s stderr=%s",
        backend,
        completed.returncode,
        sanitize_log_line_text(_tail_excerpt(redact_secrets(stdout_text))),
        sanitize_log_line_text(_tail_excerpt(redact_secrets(stderr_text))),
    )
    if _SMOKE_DEVICE_STAGE_MARKER not in stdout_text:
        return (False, "env_corrupt", stderr_text)
    return (False, "device_unavailable", stderr_text)


def bootstrap_environment(
    *,
    project_dir: Path,
    data_dir: Path | None = None,
    profile: HardwareProfile | None = None,
    backend_override: BackendId | None = None,
    uv_executable: str = "uv",
    python_version: str = DEFAULT_PYTHON_VERSION,
    command_runner: CommandRunner | None = None,
    smoke_test: SmokeTestFn | None = None,
    log_path: Path | None = None,
    on_status: Callable[[str], None] | None = None,
    force_recreate: bool = False,
) -> BootstrapResult:
    """Verify the managed .venv by uv.lock hash; sync and smoke-test only when needed.

    When the managed environment already exists and its stored lock hash matches
    ``uv.lock`` (and ``force_recreate`` is False), hardware detection, ``uv sync``,
    and the pre-launch smoke test are skipped.
    """
    handler = (
        attach_file_handler(Path(log_path), mode="a")
        if log_path is not None and not has_file_handler(Path(log_path))
        else None
    )
    try:
        _emit_status(on_status, "Checking runtime environment...")
        root = Path(project_dir)
        lock_path = root / "uv.lock"
        if not lock_path.exists():
            logger.error("Lockfile not found: %s", lock_path)
            raise FileNotFoundError(f"Lockfile not found: {lock_path}")

        target_data_dir = Path(data_dir) if data_dir is not None else get_managed_data_dir()
        venv_dir = target_data_dir / ".venv"
        venv_python = get_venv_python(venv_dir)
        lock_hash_path = venv_dir / LOCK_HASH_FILENAME

        lock_hash = compute_file_sha256(lock_path)
        stored_hash = (
            lock_hash_path.read_text(encoding="utf-8").strip() if lock_hash_path.exists() else None
        )
        needs_sync = not (venv_dir.exists() and venv_python.exists() and stored_hash == lock_hash)

        if not needs_sync and not force_recreate:
            logger.info(
                "Fast-path bootstrap: lock_hash=%s matches stored hash; "
                "skipping hardware probe, sync, and smoke test",
                lock_hash,
            )
            return BootstrapResult(
                venv_dir=venv_dir,
                python_path=venv_python,
                backend=None,
                requested_backend=None,
                synced=False,
                degraded=False,
                lock_hash=lock_hash,
                hardware_profile=profile,
            )

        if force_recreate:
            if not _is_safe_managed_venv(venv_dir, target_data_dir):
                logger.error(
                    "Refusing to remove unexpected venv path during recreate: %s", venv_dir
                )
                raise RuntimeError(f"Refusing to remove unexpected venv path: {venv_dir}")
            logger.warning("Force-recreating managed virtual environment: %s", venv_dir)
            _emit_status(on_status, "Recreating Python environment...")
            if venv_dir.exists():
                shutil.rmtree(venv_dir)

        hw = profile if profile is not None else detect_hardware()
        requested_backend: BackendId = (
            backend_override if backend_override is not None else hw.recommended_backend
        )
        logger.info(
            "Lockfile check: lock_hash=%s stored_hash=%s needs_sync=%s force_recreate=%s "
            "requested_backend=%s",
            lock_hash,
            stored_hash,
            needs_sync,
            force_recreate,
            requested_backend,
        )

        runner = command_runner
        uv_dir = target_data_dir / "uv"
        sync_env = os.environ.copy()
        sync_env["UV_PROJECT_ENVIRONMENT"] = str(venv_dir)
        sync_env["UV_PYTHON_INSTALL_DIR"] = str(uv_dir / "python")
        sync_env["UV_CACHE_DIR"] = str(uv_dir / "cache")

        def _exec_cmd(cmd: Sequence[str], cwd: Path | None) -> int:
            if runner is not None:
                return runner(cmd, cwd)
            return _default_command_runner(cmd, cwd, env=sync_env)

        synced = False

        def _sync_backend(
            target_backend: BackendId,
            *,
            reinstall_package: str | None = None,
        ) -> None:
            nonlocal synced
            target_data_dir.mkdir(parents=True, exist_ok=True)
            if not venv_python.exists():
                _emit_status(on_status, "Installing Python runtime...")
                py_cmd = [uv_executable, "python", "install", python_version]
                logger.info("Running command: %s", redact_secrets(" ".join(py_cmd)))
                py_rc = _exec_cmd(py_cmd, root)
                logger.info(
                    "Command exited with code %d: %s",
                    py_rc,
                    redact_secrets(" ".join(py_cmd)),
                )
                if py_rc != 0:
                    raise RuntimeError(
                        f"uv python install {python_version} failed with exit code {py_rc}"
                    )
            if reinstall_package is not None:
                _emit_status(on_status, f"Repairing Python environment ({reinstall_package})...")
            else:
                _emit_status(on_status, f"Installing AI dependencies ({target_backend})...")
            sync_cmd = [
                uv_executable,
                "sync",
                "--frozen",
                "--no-default-groups",
                "--extra",
                target_backend,
            ]
            if reinstall_package is not None:
                sync_cmd.extend(["--reinstall-package", reinstall_package])
            logger.info("Running command: %s", redact_secrets(" ".join(sync_cmd)))
            rc = _exec_cmd(sync_cmd, root)
            logger.info("Command exited with code %d: %s", rc, redact_secrets(" ".join(sync_cmd)))
            if rc != 0:
                raise RuntimeError(
                    f"uv sync --frozen --no-default-groups --extra {target_backend} "
                    f"failed with exit code {rc}"
                )
            venv_dir.mkdir(parents=True, exist_ok=True)
            lock_hash_path.write_text(lock_hash + "\n", encoding="utf-8")
            synced = True

        _sync_backend(requested_backend)

        active_backend: BackendId = requested_backend
        degraded = False
        if smoke_test is not None:
            _emit_status(on_status, f"Verifying {active_backend} runtime...")
            if not smoke_test(venv_python, active_backend):
                degraded = True
                next_backend = fallback_backend(hw.os_name, active_backend)
                if next_backend != active_backend:
                    logger.warning(
                        "Smoke test failed; degrading backend %s -> %s",
                        active_backend,
                        next_backend,
                    )
                    _emit_status(
                        on_status,
                        "Switching to CPU fallback..."
                        if next_backend == "cpu"
                        else f"Switching to {next_backend} fallback...",
                    )
                    active_backend = next_backend
                    _sync_backend(active_backend)
                    _emit_status(on_status, f"Verifying {active_backend} runtime...")
                    if not smoke_test(venv_python, active_backend) and active_backend != "cpu":
                        logger.warning(
                            "Smoke test failed after fallback; degrading backend %s -> cpu",
                            active_backend,
                        )
                        _emit_status(on_status, "Switching to CPU fallback...")
                        active_backend = "cpu"
                        _sync_backend(active_backend)
        else:
            _emit_status(on_status, f"Verifying {active_backend} runtime...")
            ok, reason, stderr_text = _run_default_smoke_test(venv_python, active_backend)
            if not ok and reason == "env_corrupt":
                reinstall_pkg = _extract_corrupt_package_name(stderr_text)
                if reinstall_pkg is not None:
                    logger.warning(
                        "Corrupt environment detected for backend=%s; "
                        "attempting targeted reinstall of %s",
                        active_backend,
                        reinstall_pkg,
                    )
                    try:
                        _sync_backend(active_backend, reinstall_package=reinstall_pkg)
                    except RuntimeError as exc:
                        logger.warning(
                            "Targeted reinstall of %s failed for backend=%s: %s; "
                            "falling back to clean .venv recreation",
                            reinstall_pkg,
                            active_backend,
                            sanitize_log_line_text(redact_secrets(str(exc))),
                        )
                    else:
                        _emit_status(on_status, f"Verifying {active_backend} runtime...")
                        ok, reason, stderr_text = _run_default_smoke_test(
                            venv_python, active_backend
                        )

                if not ok and reason == "env_corrupt":
                    if _is_safe_managed_venv(venv_dir, target_data_dir):
                        logger.warning(
                            "Environment still corrupt for backend=%s; recreating %s",
                            active_backend,
                            venv_dir,
                        )
                        _emit_status(on_status, "Recreating Python environment...")
                        if venv_dir.exists():
                            shutil.rmtree(venv_dir)
                        _sync_backend(active_backend)
                        _emit_status(on_status, f"Verifying {active_backend} runtime...")
                        ok, reason, stderr_text = _run_default_smoke_test(
                            venv_python, active_backend
                        )
                    else:
                        logger.error(
                            "Refusing to remove unexpected venv path during recovery: %s",
                            venv_dir,
                        )

            if not ok and reason in {"env_corrupt", "unknown"}:
                excerpt = _tail_excerpt(redact_secrets(stderr_text))
                log_hint = f" Log file: {log_path}" if log_path is not None else ""
                raise RuntimeError(
                    f"Failed to verify {active_backend} runtime environment ({reason}): "
                    f"{excerpt or 'no details available'}.{log_hint}"
                )

            if not ok and reason == "device_unavailable":
                degraded = True
                next_backend = fallback_backend(hw.os_name, active_backend)
                if next_backend != active_backend:
                    logger.warning(
                        "Smoke test failed (device_unavailable); degrading backend %s -> %s",
                        active_backend,
                        next_backend,
                    )
                    _emit_status(
                        on_status,
                        "Switching to CPU fallback..."
                        if next_backend == "cpu"
                        else f"Switching to {next_backend} fallback...",
                    )
                    active_backend = next_backend
                    _sync_backend(active_backend)
                    _emit_status(on_status, f"Verifying {active_backend} runtime...")
                    fb_ok, fb_reason, fb_stderr = _run_default_smoke_test(
                        venv_python, active_backend
                    )
                    if not fb_ok:
                        if fb_reason in {"env_corrupt", "unknown"}:
                            excerpt = _tail_excerpt(redact_secrets(fb_stderr))
                            log_hint = f" Log file: {log_path}" if log_path is not None else ""
                            raise RuntimeError(
                                f"Failed to verify fallback {active_backend} runtime environment "
                                f"({fb_reason}): {excerpt or 'no details available'}.{log_hint}"
                            )
                        if active_backend != "cpu":
                            logger.warning(
                                "Smoke test failed after fallback; degrading backend %s -> cpu",
                                active_backend,
                            )
                            _emit_status(on_status, "Switching to CPU fallback...")
                            active_backend = "cpu"
                            _sync_backend(active_backend)

        result = BootstrapResult(
            venv_dir=venv_dir,
            python_path=venv_python,
            backend=active_backend,
            requested_backend=requested_backend,
            synced=synced,
            degraded=degraded,
            lock_hash=lock_hash,
            hardware_profile=hw,
        )
        logger.info(
            "Bootstrap complete: backend=%s requested_backend=%s synced=%s degraded=%s venv_dir=%s",
            result.backend,
            result.requested_backend,
            result.synced,
            result.degraded,
            result.venv_dir,
        )
        return result
    finally:
        if handler is not None:
            detach_file_handler(handler)


__all__ = [
    "DEFAULT_PYTHON_VERSION",
    "LOCK_HASH_FILENAME",
    "BootstrapResult",
    "CommandRunner",
    "SmokeTestFn",
    "bootstrap_environment",
    "compute_file_sha256",
    "fallback_backend",
    "find_uv_executable",
    "get_managed_data_dir",
    "get_venv_python",
    "open_bootstrap_log_if_enabled",
]
