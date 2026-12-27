"""Managed .venv bootstrapper using uv and lockfile hash caching (SPEC-TECH §2.2, ADR-003)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from launcher.detect_hardware import BackendId, HardwareProfile, detect_hardware

logger = logging.getLogger("alchemix.launcher.bootstrap")

LOCK_HASH_FILENAME = ".alchemix_lock_hash"
APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"
DEFAULT_PYTHON_VERSION = "3.12"
MAX_LOG_FILES = 5
LOG_FILE_PREFIX = "alchemix_"
LOG_FILE_SUFFIX = ".log"
_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"

_TOKEN_QUERY_RE = re.compile(
    r"""(?i)((?<![a-z0-9])token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^&\s\r\n"',;)\]}])+)"""
)
_SESSION_HEADER_RE = re.compile(
    r"""(?i)(x-session-token(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)
_AUTH_HEADER_RE = re.compile(
    r"""(?i)(authorization(?:\\"|["'])?\s*[:=]\s*(?:\\"|["'])?)(?!\[REDACTED\])((?:(?!\\")[^\s\r\n"',;}\]])(?:(?!\\")[^\r\n"',;}\]])*)"""
)

CommandRunner = Callable[[Sequence[str], Path | None], int]
SmokeTestFn = Callable[[Path, BackendId], bool]


def _redact_secrets(text: str) -> str:
    if not text:
        return text
    redacted = _TOKEN_QUERY_RE.sub(r"\1[REDACTED]", text)
    redacted = _SESSION_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    return redacted


def _sanitize_single_line(text: str) -> str:
    return text.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")


class _SecretRedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        with contextlib.suppress(Exception):
            rendered = record.getMessage()
            redacted = _redact_secrets(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = None
        if isinstance(record.exc_text, str):
            record.exc_text = _redact_secrets(record.exc_text)
        return True


class _RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _redact_secrets(super().format(record))


def _prune_old_logs(logs_dir: Path, keep: int) -> int:
    if not logs_dir.exists():
        return 0
    keep_count = max(0, int(keep))
    candidates: list[tuple[float, str, Path]] = []
    for entry in logs_dir.iterdir():
        if not entry.is_file():
            continue
        if not (entry.name.startswith(LOG_FILE_PREFIX) and entry.name.endswith(LOG_FILE_SUFFIX)):
            continue
        try:
            mtime = entry.stat().st_mtime
        except OSError:
            continue
        candidates.append((mtime, entry.name, entry))
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    removed = 0
    for _, _, old_path in candidates[keep_count:]:
        try:
            old_path.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def _has_file_handler(log_path: Path) -> bool:
    target = str(log_path.resolve())
    root_alchemix = logging.getLogger("alchemix")
    for existing in root_alchemix.handlers:
        if isinstance(existing, logging.FileHandler):
            try:
                if str(Path(existing.baseFilename).resolve()) == target:
                    return True
            except OSError:
                continue
    return False


def _attach_file_handler(log_path: Path, mode: str = "a") -> logging.FileHandler:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_path, mode=mode, encoding="utf-8")
    handler.setLevel(logging.INFO)
    handler.setFormatter(_RedactingFormatter(_LOG_FORMAT))
    handler.addFilter(_SecretRedactingFilter())
    root_alchemix = logging.getLogger("alchemix")
    if root_alchemix.level == logging.NOTSET or root_alchemix.level > logging.INFO:
        root_alchemix.setLevel(logging.INFO)
    root_alchemix.addHandler(handler)
    return handler


def _detach_file_handler(handler: logging.FileHandler) -> None:
    root_alchemix = logging.getLogger("alchemix")
    with contextlib.suppress(Exception):
        root_alchemix.removeHandler(handler)
    with contextlib.suppress(Exception):
        handler.flush()
    with contextlib.suppress(Exception):
        handler.close()


def open_bootstrap_log_if_enabled(
    data_dir: Path,
    config_path: Path | None = None,
) -> logging.FileHandler | None:
    """Open a rotating bootstrap diagnostic log unless enable_diagnostic_logs is False."""
    cfg_path = Path(config_path) if config_path is not None else Path(data_dir) / "config.json"
    enabled = True
    if cfg_path.exists():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("enable_diagnostic_logs") is False:
                enabled = False
        except Exception:
            enabled = True
    if not enabled:
        return None

    logs_dir = Path(data_dir) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    _prune_old_logs(logs_dir, keep=max(0, MAX_LOG_FILES - 1))
    stem = datetime.now().strftime(f"{LOG_FILE_PREFIX}%Y-%m-%d_%H-%M-%S_%f")
    candidate = logs_dir / f"{stem}{LOG_FILE_SUFFIX}"
    counter = 1
    while candidate.exists():
        candidate = logs_dir / f"{stem}_{counter:03d}{LOG_FILE_SUFFIX}"
        counter += 1
    return _attach_file_handler(candidate, mode="a")


@dataclass(frozen=True)
class BootstrapResult:
    """Outcome of bootstrapping the isolated Python runtime."""

    venv_dir: Path
    python_path: Path
    backend: BackendId
    requested_backend: BackendId
    synced: bool
    degraded: bool
    lock_hash: str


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
            if candidate.is_file() and (
                sys.platform == "win32" or os.access(candidate, os.X_OK)
            ):
                return str(candidate)

    which_uv = shutil.which("uv")
    if which_uv:
        return which_uv
    raise FileNotFoundError("Could not locate bundled 'uv' executable or find 'uv' on PATH.")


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
    )
    return int(completed.returncode)


def _default_smoke_test(venv_python: Path, backend: BackendId) -> bool:
    logger.info("Running backend smoke test: backend=%s python=%s", backend, venv_python)
    code = (
        "import sys\n"
        f"backend = {backend!r}\n"
        "import torch\n"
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
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired:
        logger.warning("Backend smoke test timed out after 30s: backend=%s", backend)
        return False
    except OSError as exc:
        logger.warning("Backend smoke test failed to launch: backend=%s error=%s", backend, exc)
        return False

    if completed.returncode == 0:
        logger.info("Backend smoke test passed: backend=%s", backend)
        return True

    logger.warning(
        "Backend smoke test failed: backend=%s exit_code=%d stdout=%s stderr=%s",
        backend,
        completed.returncode,
        _sanitize_single_line(_redact_secrets((completed.stdout or "").strip()[:1000])),
        _sanitize_single_line(_redact_secrets((completed.stderr or "").strip()[:1000])),
    )
    return False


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
) -> BootstrapResult:
    """Provision Python + isolated .venv via uv, skipping sync if uv.lock hash matches."""
    handler = (
        _attach_file_handler(Path(log_path), mode="a")
        if log_path is not None and not _has_file_handler(Path(log_path))
        else None
    )
    try:
        root = Path(project_dir)
        lock_path = root / "uv.lock"
        if not lock_path.exists():
            logger.error("Lockfile not found: %s", lock_path)
            raise FileNotFoundError(f"Lockfile not found: {lock_path}")

        target_data_dir = Path(data_dir) if data_dir is not None else get_managed_data_dir()
        venv_dir = target_data_dir / ".venv"
        venv_python = get_venv_python(venv_dir)
        lock_hash_path = venv_dir / LOCK_HASH_FILENAME

        hw = profile if profile is not None else detect_hardware()
        requested_backend: BackendId = (
            backend_override if backend_override is not None else hw.recommended_backend
        )
        runner = command_runner
        smoke = smoke_test if smoke_test is not None else _default_smoke_test
        sync_env = os.environ.copy()
        sync_env["UV_PROJECT_ENVIRONMENT"] = str(venv_dir)

        def _exec_cmd(cmd: Sequence[str], cwd: Path | None) -> int:
            if runner is not None:
                return runner(cmd, cwd)
            return _default_command_runner(cmd, cwd, env=sync_env)

        lock_hash = compute_file_sha256(lock_path)
        stored_hash = (
            lock_hash_path.read_text(encoding="utf-8").strip() if lock_hash_path.exists() else None
        )

        needs_sync = not (venv_dir.exists() and stored_hash == lock_hash)
        logger.info(
            "Lockfile check: lock_hash=%s stored_hash=%s needs_sync=%s requested_backend=%s",
            lock_hash,
            stored_hash,
            needs_sync,
            requested_backend,
        )
        synced = False

        def _sync_backend(target_backend: BackendId) -> None:
            nonlocal synced
            target_data_dir.mkdir(parents=True, exist_ok=True)
            if not venv_python.exists():
                py_cmd = [uv_executable, "python", "install", python_version]
                logger.info("Running command: %s", _redact_secrets(" ".join(py_cmd)))
                py_rc = _exec_cmd(py_cmd, root)
                logger.info(
                    "Command exited with code %d: %s",
                    py_rc,
                    _redact_secrets(" ".join(py_cmd)),
                )
                if py_rc != 0:
                    raise RuntimeError(
                        f"uv python install {python_version} failed with exit code {py_rc}"
                    )
            sync_cmd = [
                uv_executable,
                "sync",
                "--frozen",
                "--no-default-groups",
                "--extra",
                target_backend,
            ]
            logger.info("Running command: %s", _redact_secrets(" ".join(sync_cmd)))
            rc = _exec_cmd(sync_cmd, root)
            logger.info("Command exited with code %d: %s", rc, _redact_secrets(" ".join(sync_cmd)))
            if rc != 0:
                raise RuntimeError(
                    f"uv sync --frozen --no-default-groups --extra {target_backend} "
                    f"failed with exit code {rc}"
                )
            venv_dir.mkdir(parents=True, exist_ok=True)
            lock_hash_path.write_text(lock_hash + "\n", encoding="utf-8")
            synced = True

        if needs_sync:
            _sync_backend(requested_backend)

        active_backend = requested_backend
        degraded = False
        if not smoke(venv_python, active_backend):
            degraded = True
            next_backend = fallback_backend(hw.os_name, active_backend)
            if next_backend != active_backend:
                logger.warning(
                    "Smoke test failed; degrading backend %s -> %s",
                    active_backend,
                    next_backend,
                )
                active_backend = next_backend
                _sync_backend(active_backend)
                if not smoke(venv_python, active_backend) and active_backend != "cpu":
                    logger.warning(
                        "Smoke test failed after fallback; degrading backend %s -> cpu",
                        active_backend,
                    )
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
            _detach_file_handler(handler)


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
