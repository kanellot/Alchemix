"""Managed .venv bootstrapper using uv and lockfile hash caching (SPEC-TECH §2.2, ADR-003)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from launcher.detect_hardware import BackendId, HardwareProfile, detect_hardware

LOCK_HASH_FILENAME = ".alchemix_lock_hash"
APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"
DEFAULT_PYTHON_VERSION = "3.12"

CommandRunner = Callable[[Sequence[str], Path | None], int]
SmokeTestFn = Callable[[Path, BackendId], bool]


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
    if os_name == "windows" and current_backend not in {"directml", "cpu"}:
        return "directml"
    return "cpu"


def _default_command_runner(cmd: Sequence[str], cwd: Path | None) -> int:
    completed = subprocess.run(
        list(cmd),
        cwd=str(cwd) if cwd is not None else None,
        check=False,
    )
    return int(completed.returncode)


def _default_smoke_test(venv_python: Path, backend: BackendId) -> bool:
    code = (
        "import sys\n"
        f"backend = {backend!r}\n"
        "if backend in {'cuda', 'rocm', 'xpu', 'cpu'}:\n"
        "    import torch\n"
        "    _ = torch.zeros(1)\n"
        "elif backend == 'directml':\n"
        "    import onnxruntime as ort\n"
        "    assert 'DmlExecutionProvider' in ort.get_available_providers()\n"
        "elif backend == 'macos':\n"
        "    import mlx.core as mx\n"
        "    _ = mx.zeros((1,))\n"
        "sys.exit(0)\n"
    )
    completed = subprocess.run(
        [str(venv_python), "-c", code],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return completed.returncode == 0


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
) -> BootstrapResult:
    """Provision Python + isolated .venv via uv, skipping sync if uv.lock hash matches."""
    root = Path(project_dir)
    lock_path = root / "uv.lock"
    if not lock_path.exists():
        raise FileNotFoundError(f"Lockfile not found: {lock_path}")

    target_data_dir = Path(data_dir) if data_dir is not None else get_managed_data_dir()
    venv_dir = target_data_dir / ".venv"
    venv_python = get_venv_python(venv_dir)
    lock_hash_path = venv_dir / LOCK_HASH_FILENAME

    hw = profile if profile is not None else detect_hardware()
    requested_backend: BackendId = (
        backend_override if backend_override is not None else hw.recommended_backend
    )
    runner = command_runner if command_runner is not None else _default_command_runner
    smoke = smoke_test if smoke_test is not None else _default_smoke_test

    lock_hash = compute_file_sha256(lock_path)
    stored_hash = (
        lock_hash_path.read_text(encoding="utf-8").strip() if lock_hash_path.exists() else None
    )

    needs_sync = not (venv_dir.exists() and stored_hash == lock_hash)
    synced = False

    def _sync_backend(target_backend: BackendId) -> None:
        nonlocal synced
        target_data_dir.mkdir(parents=True, exist_ok=True)
        if not venv_python.exists():
            py_rc = runner([uv_executable, "python", "install", python_version], root)
            if py_rc != 0:
                raise RuntimeError(
                    f"uv python install {python_version} failed with exit code {py_rc}"
                )
        sync_cmd = [
            uv_executable,
            "sync",
            "--frozen",
            "--extra",
            target_backend,
        ]
        rc = runner(sync_cmd, root)
        if rc != 0:
            raise RuntimeError(
                f"uv sync --frozen --extra {target_backend} failed with exit code {rc}"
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
            active_backend = next_backend
            _sync_backend(active_backend)
            if not smoke(venv_python, active_backend) and active_backend != "cpu":
                active_backend = "cpu"
                _sync_backend(active_backend)

    return BootstrapResult(
        venv_dir=venv_dir,
        python_path=venv_python,
        backend=active_backend,
        requested_backend=requested_backend,
        synced=synced,
        degraded=degraded,
        lock_hash=lock_hash,
    )


__all__ = [
    "DEFAULT_PYTHON_VERSION",
    "LOCK_HASH_FILENAME",
    "BootstrapResult",
    "CommandRunner",
    "SmokeTestFn",
    "bootstrap_environment",
    "compute_file_sha256",
    "fallback_backend",
    "get_managed_data_dir",
    "get_venv_python",
]
