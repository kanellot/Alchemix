"""Standalone clean uninstaller for Alchemix (SPEC-TECH §4.4, ADR-003 / ADR-007).

100% Python standard library — zero third-party dependencies and does not require
the managed .venv. Removes managed application files, models/, .venv/, logs/, and
config.json while strictly protecting the user's exported audio directory (output_dir)
and never touching the global Python installation or system PATH.
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_NAME_WIN_MAC = "Alchemix"
APP_NAME_LINUX = "alchemix"

EXIT_OK = 0
EXIT_DELETE_ERROR = 1
EXIT_SAFETY_REFUSED = 2

DEFAULT_WAIT_TIMEOUT_S = 60.0
DEFAULT_RETRY_ATTEMPTS = 6
DEFAULT_RETRY_BASE_DELAY_S = 0.15
DEFAULT_RETRY_MAX_DELAY_S = 1.5

_CATEGORY_ORDER: tuple[str, ...] = (".venv", "models", "uv", "logs", "config.json", "app/other")


@dataclass
class UninstallBreakdown:
    """Byte breakdown of managed files targeted for removal."""

    categories: dict[str, int] = field(
        default_factory=lambda: {name: 0 for name in _CATEGORY_ORDER}
    )
    entries: list[str] = field(default_factory=list)
    protected_inside_target: list[Path] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(self.categories.values())

    def add(self, category: str, size_bytes: int) -> None:
        key = category if category in self.categories else "app/other"
        self.categories[key] += max(0, size_bytes)


@dataclass
class UninstallResult:
    """Outcome summary of an uninstall run."""

    deleted_paths: list[Path] = field(default_factory=list)
    failed_paths: list[tuple[Path, str]] = field(default_factory=list)
    bytes_freed: int = 0
    protected_output_dir: Path | None = None
    output_inside_managed: bool = False


def get_default_data_dir() -> Path:
    """Return the OS-standard managed data directory (matches core/config.py)."""
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / APP_NAME_WIN_MAC
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / APP_NAME_LINUX


def get_default_config_dir() -> Path:
    """Return the OS-standard config directory (matches core/config.py)."""
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / APP_NAME_WIN_MAC
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME_WIN_MAC
    xdg_config = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_config) if xdg_config else Path.home() / ".config"
    return base / APP_NAME_LINUX


def get_default_output_dir() -> Path:
    """Return the default Music/Alchemix output folder."""
    return Path.home() / "Music" / APP_NAME_WIN_MAC


def _resolve_path(path: Path) -> Path:
    """Resolve a path robustly without failing on non-existent targets."""
    try:
        return path.expanduser().resolve(strict=False)
    except OSError:
        return Path(os.path.abspath(str(path.expanduser())))


def _is_same_or_inside(candidate: Path, parent: Path) -> bool:
    """Return True if candidate equals parent or is located inside parent."""
    cand_res = _resolve_path(candidate)
    par_res = _resolve_path(parent)
    return cand_res == par_res or cand_res.is_relative_to(par_res)


def _is_strict_ancestor(ancestor: Path, descendant: Path) -> bool:
    """Return True if ancestor is a strict parent directory of descendant."""
    anc_res = _resolve_path(ancestor)
    desc_res = _resolve_path(descendant)
    return anc_res != desc_res and desc_res.is_relative_to(anc_res)


def _read_output_dir_from_config(config_path: Path) -> Path | None:
    """Read output_dir from config.json if it exists and is valid."""
    if not config_path.is_file():
        return None
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get("output_dir")
    if isinstance(raw, str) and raw.strip():
        return Path(raw.strip())
    return None


def resolve_protected_output_dir(
    *,
    explicit_output_dir: Path | None,
    config_dir: Path | None,
    data_dir: Path,
) -> Path:
    """Determine the protected user audio output directory to never delete."""
    if explicit_output_dir is not None:
        return _resolve_path(explicit_output_dir)

    candidates: list[Path] = []
    if config_dir is not None:
        candidates.append(config_dir / "config.json")
    candidates.append(data_dir / "config.json")

    for cfg_path in candidates:
        configured = _read_output_dir_from_config(cfg_path)
        if configured is not None:
            return _resolve_path(configured)

    return _resolve_path(get_default_output_dir())


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string (B / KB / MB / GB)."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def _classify_top_level(name: str) -> str:
    lowered = name.lower()
    if lowered == ".venv":
        return ".venv"
    if lowered == "models":
        return "models"
    if lowered == "uv":
        return "uv"
    if lowered == "logs":
        return "logs"
    if lowered == "config.json":
        return "config.json"
    return "app/other"


def _path_size_excluding_protected(path: Path, protected: Path) -> int:
    """Compute file/directory size in bytes without entering symlinks or protected."""
    if _is_same_or_inside(path, protected):
        return 0
    if path.is_symlink():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    if not path.is_dir():
        return 0

    total = 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                entry_path = Path(entry.path)
                if _is_same_or_inside(entry_path, protected):
                    continue
                if entry.is_symlink() or entry.is_file(follow_symlinks=False):
                    with contextlib.suppress(OSError):
                        total += entry.stat(follow_symlinks=False).st_size
                elif entry.is_dir(follow_symlinks=False):
                    total += _path_size_excluding_protected(entry_path, protected)
    except OSError:
        pass
    return total


def scan_managed_dirs(target_dirs: list[Path], protected_output_dir: Path) -> UninstallBreakdown:
    """Build a categorized size breakdown of all managed targets to delete."""
    breakdown = UninstallBreakdown()
    seen_targets: set[Path] = set()

    for raw_target in target_dirs:
        target = _resolve_path(raw_target)
        if target in seen_targets or not target.exists():
            continue
        seen_targets.add(target)

        if _is_same_or_inside(protected_output_dir, target):
            breakdown.protected_inside_target.append(target)

        if not target.is_dir():
            size = _path_size_excluding_protected(target, protected_output_dir)
            if not _is_same_or_inside(target, protected_output_dir):
                breakdown.add(_classify_top_level(target.name), size)
                breakdown.entries.append(str(target))
            continue

        try:
            children = sorted(target.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue

        for child in children:
            if _is_same_or_inside(child, protected_output_dir):
                continue
            category = _classify_top_level(child.name)
            size = _path_size_excluding_protected(child, protected_output_dir)
            breakdown.add(category, size)
            breakdown.entries.append(str(child))

    return breakdown


def _clear_readonly(path: str | os.PathLike[str]) -> None:
    """Clear read-only bit so Windows/POSIX can delete locked-attribute files."""
    try:
        mode = os.stat(path, follow_symlinks=False).st_mode
        os.chmod(path, mode | stat.S_IWRITE)
    except OSError:
        pass


def _handle_rmtree_error(
    func: Callable[[str], Any],
    path: str,
    _exc: BaseException,
) -> None:
    """Clear read-only bit and retry the failed filesystem call once."""
    _clear_readonly(path)
    func(path)


def _remove_file_with_retry(
    path: Path,
    *,
    max_attempts: int = DEFAULT_RETRY_ATTEMPTS,
    base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
) -> None:
    """Remove a single file or symlink with read-only clearing and retries."""
    for attempt in range(max_attempts):
        try:
            if not path.is_symlink():
                _clear_readonly(path)
            path.unlink()
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or winerror in (5, 32, 145)
            if not is_retryable or attempt + 1 >= max_attempts:
                raise
            delay = min(base_delay_s * (attempt + 1), DEFAULT_RETRY_MAX_DELAY_S)
            time.sleep(delay)


def _rmtree_with_retry(
    path: Path,
    *,
    max_attempts: int = DEFAULT_RETRY_ATTEMPTS,
    base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
) -> None:
    """Recursively remove a directory tree handling read-only flags and transient locks."""
    for attempt in range(max_attempts):
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_handle_rmtree_error)
            else:

                def _onerror(func: Callable[[str], Any], p: str, _exc_info: Any) -> None:
                    _handle_rmtree_error(func, p, BaseException())

                shutil.rmtree(path, onerror=_onerror)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or winerror in (5, 32, 145)
            if not is_retryable or attempt + 1 >= max_attempts:
                raise
            delay = min(base_delay_s * (attempt + 1), DEFAULT_RETRY_MAX_DELAY_S)
            time.sleep(delay)


def _normalize_unresolved(path: Path) -> Path:
    """Make a path absolute without resolving symlinks or junctions."""
    return Path(os.path.abspath(str(path.expanduser())))


def _is_symlink_or_junction(path: Path) -> bool:
    """Return True if path itself is a symlink or Windows junction (without following)."""
    try:
        if path.is_symlink():
            return True
    except OSError:
        return False
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            return False
    return False


def _remove_link_or_junction_with_retry(
    path: Path,
    *,
    max_attempts: int = DEFAULT_RETRY_ATTEMPTS,
    base_delay_s: float = DEFAULT_RETRY_BASE_DELAY_S,
) -> None:
    """Unlink a symlink or Windows junction without touching its target."""
    is_junction = getattr(path, "is_junction", None)
    use_rmdir = bool(callable(is_junction) and _safe_call_bool(is_junction))
    for attempt in range(max_attempts):
        try:
            if use_rmdir:
                os.rmdir(path)
            else:
                path.unlink()
            return
        except FileNotFoundError:
            return
        except (IsADirectoryError, PermissionError) as exc:
            # Windows junctions and directory symlinks may require os.rmdir.
            try:
                os.rmdir(path)
                return
            except FileNotFoundError:
                return
            except OSError:
                pass
            winerror = getattr(exc, "winerror", None)
            is_retryable = isinstance(exc, PermissionError) or winerror in (5, 32, 145)
            if not is_retryable or attempt + 1 >= max_attempts:
                raise
            delay = min(base_delay_s * (attempt + 1), DEFAULT_RETRY_MAX_DELAY_S)
            time.sleep(delay)
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            is_retryable = winerror in (5, 32, 145)
            if not is_retryable or attempt + 1 >= max_attempts:
                raise
            delay = min(base_delay_s * (attempt + 1), DEFAULT_RETRY_MAX_DELAY_S)
            time.sleep(delay)


def _safe_call_bool(fn: Callable[[], Any]) -> bool:
    try:
        return bool(fn())
    except OSError:
        return False


def _remove_directory_preserving(
    target: Path,
    protected: Path,
    result: UninstallResult,
) -> None:
    """Delete target contents while strictly preserving protected and its ancestors."""
    # Check unresolved symlink/junction BEFORE calling _resolve_path so we never
    # follow a link/junction and delete its target.
    if _is_symlink_or_junction(target):
        try:
            _remove_link_or_junction_with_retry(target)
            result.deleted_paths.append(target)
        except OSError as exc:
            result.failed_paths.append((target, str(exc)))
        return

    target_res = _resolve_path(target)
    protected_res = _resolve_path(protected)

    if not target_res.exists() and not _is_symlink_or_junction(target_res):
        return

    # If target itself IS inside or equal to protected, do not touch anything.
    if _is_same_or_inside(target_res, protected_res):
        result.output_inside_managed = True
        return

    # Safe fast path: protected is completely outside target.
    if not _is_strict_ancestor(target_res, protected_res):
        try:
            if target_res.is_dir():
                _rmtree_with_retry(target_res)
            else:
                _remove_file_with_retry(target_res)
            result.deleted_paths.append(target_res)
        except OSError as exc:
            result.failed_paths.append((target_res, str(exc)))
        return

    # Edge case: protected resides inside target. Walk selectively and keep
    # protected plus the minimal chain of parent directories leading to it.
    result.output_inside_managed = True
    try:
        children = sorted(target_res.iterdir(), key=lambda p: p.name.lower())
    except OSError as exc:
        result.failed_paths.append((target_res, str(exc)))
        return

    for child in children:
        # Check unresolved symlink/junction BEFORE resolving or recursing.
        if _is_symlink_or_junction(child):
            try:
                _remove_link_or_junction_with_retry(child)
                result.deleted_paths.append(child)
            except OSError as exc:
                result.failed_paths.append((child, str(exc)))
        elif _is_same_or_inside(child, protected_res):
            continue
        elif child.is_dir() and _is_strict_ancestor(child, protected_res):
            _remove_directory_preserving(child, protected_res, result)
        elif child.is_dir():
            try:
                _rmtree_with_retry(child)
                result.deleted_paths.append(child)
            except OSError as exc:
                result.failed_paths.append((child, str(exc)))
        else:
            try:
                _remove_file_with_retry(child)
                result.deleted_paths.append(child)
            except OSError as exc:
                result.failed_paths.append((child, str(exc)))


def has_git_checkout(target_dirs: list[Path]) -> Path | None:
    """Return the first target directory that is or resides inside a .git checkout."""
    for target in target_dirs:
        resolved = _resolve_path(target)
        for candidate in (resolved, *resolved.parents):
            if (candidate / ".git").exists():
                return target
    return None


def wait_for_pid(pid: int, timeout_s: float = DEFAULT_WAIT_TIMEOUT_S) -> bool:
    """Wait until process `pid` exits (cross-platform stdlib). Returns True if exited."""
    if pid <= 0 or pid == os.getpid():
        return True

    deadline = time.monotonic() + max(0.0, timeout_s)

    if sys.platform == "win32":
        from ctypes import wintypes

        synchronize = 0x00100000
        wait_object_0 = 0x00000000
        error_invalid_parameter = 87

        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD

        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            last_error = kernel32.GetLastError()
            if last_error == error_invalid_parameter:
                return True
            # Fallback polling if handle cannot be opened (e.g. restricted rights)
            return _poll_pid_exit(pid, deadline)
        try:
            wait_ms = max(0, int(timeout_s * 1000))
            status = kernel32.WaitForSingleObject(handle, wait_ms)
            return bool(status == wait_object_0)
        finally:
            kernel32.CloseHandle(handle)

    return _poll_pid_exit(pid, deadline)


def _poll_pid_exit(pid: int, deadline: float) -> bool:
    """POSIX / fallback PID exit polling using os.kill(pid, 0)."""
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            # Process exists but belongs to another user/privilege level.
            time.sleep(0.1)
            continue
        except OSError:
            return True
        time.sleep(0.1)
    return False


def schedule_self_removal(script_path: Path) -> None:
    """Best-effort removal of this script when running from a temp copy outside git."""
    resolved = _resolve_path(script_path)
    if not resolved.is_file():
        return
    # Never delete a script that lives inside a git checkout.
    for parent in resolved.parents:
        if (parent / ".git").exists():
            return

    try:
        resolved.unlink(missing_ok=True)
        return
    except OSError:
        pass

    if sys.platform == "win32":
        try:
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            cmd = [
                comspec,
                "/c",
                "ping",
                "-n",
                "2",
                "127.0.0.1",
                ">NUL",
                "&",
                "del",
                "/f",
                "/q",
                str(resolved),
            ]
            creationflags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            subprocess.Popen(
                cmd,
                shell=False,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=True,
            )
        except OSError:
            pass


def print_summary(
    *,
    target_dirs: list[Path],
    breakdown: UninstallBreakdown,
    protected_output_dir: Path,
    dry_run: bool,
) -> None:
    """Print a clear human-readable uninstall plan and size breakdown."""
    header = (
        "Alchemix Uninstall (DRY RUN — no files will be deleted)"
        if dry_run
        else "Alchemix Uninstall"
    )
    print(header)
    print("=" * len(header))
    print("Managed directories:")
    for d in target_dirs:
        status = "exists" if d.exists() else "not found"
        print(f"  - {d} ({status})")

    print(f"Protected output_dir (NEVER deleted): {protected_output_dir}")
    if breakdown.protected_inside_target:
        print(
            "WARNING: output_dir is located inside a managed directory! "
            "Only sibling managed entries will be removed; output_dir and all "
            "exported audio files will be preserved intact."
        )

    print("\nSize breakdown to free:")
    for category in _CATEGORY_ORDER:
        size = breakdown.categories.get(category, 0)
        print(f"  {category:<12} {format_bytes(size):>12}")
    print(f"  {'TOTAL':<12} {format_bytes(breakdown.total_bytes):>12}")

    if dry_run and breakdown.entries:
        print("\nEntries that would be removed:")
        for entry in breakdown.entries:
            print(f"  [would delete] {entry}")


def _confirm_prompt() -> bool:
    """Prompt user for explicit confirmation ([s/N]). Defaults to No."""
    try:
        answer = input("\nProceed with uninstall? [s/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
        return False
    return answer in {"s", "si", "sí", "y", "yes"}


def _discover_linux_desktop_entries(home_dir: Path) -> list[Path]:
    """Return explicit alchemix*.desktop files under ~/.local/share/applications."""
    apps_dir = home_dir / ".local" / "share" / "applications"
    if not apps_dir.is_dir() or _is_symlink_or_junction(apps_dir):
        return []
    matches: list[Path] = []
    try:
        children = sorted(apps_dir.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for child in children:
        lower_name = child.name.lower()
        if not (lower_name.startswith("alchemix") and lower_name.endswith(".desktop")):
            continue
        if child.is_file() or _is_symlink_or_junction(child):
            matches.append(child)
    return matches


def _discover_linux_icons(home_dir: Path, *, max_depth: int = 4) -> list[Path]:
    """Return explicit alchemix.* icon files under ~/.local/share/icons."""
    icons_dir = home_dir / ".local" / "share" / "icons"
    if not icons_dir.is_dir() or _is_symlink_or_junction(icons_dir):
        return []
    matches: list[Path] = []
    base_parts = len(icons_dir.parts)
    try:
        for root_str, dirnames, filenames in os.walk(icons_dir, followlinks=False):
            root_path = Path(root_str)
            depth = len(root_path.parts) - base_parts
            if depth >= max_depth:
                dirnames[:] = []
            for filename in sorted(filenames):
                file_path = root_path / filename
                if (
                    file_path.suffix
                    and file_path.stem.lower() == APP_NAME_LINUX
                    and (file_path.is_file() or _is_symlink_or_junction(file_path))
                ):
                    matches.append(file_path)
    except OSError:
        return []
    return sorted(matches, key=lambda p: str(p).lower())


def discover_os_trace_paths(
    platform_name: str | None = None,
    *,
    home: Path | None = None,
    env: dict[str, str] | None = None,
) -> list[Path]:
    """Return explicit OS-specific trace paths for macOS/Linux without blind globbing."""
    plat = platform_name if platform_name is not None else sys.platform
    if plat == "win32":
        return []

    home_dir = home if home is not None else Path.home()
    environ = env if env is not None else os.environ

    if plat == "darwin":
        lib = home_dir / "Library"
        return [
            lib / "Caches" / APP_NAME_WIN_MAC,
            lib / "Caches" / "com.alchemix.desktop",
            lib / "Logs" / APP_NAME_WIN_MAC,
            lib / "Preferences" / "com.alchemix.desktop.plist",
            lib / "Saved Application State" / "com.alchemix.desktop.savedState",
            lib / "WebKit" / "com.alchemix.desktop",
            lib / "HTTPStorages" / "com.alchemix.desktop",
        ]

    xdg_cache = environ.get("XDG_CACHE_HOME")
    cache_base = Path(xdg_cache) if xdg_cache else home_dir / ".cache"
    xdg_state = environ.get("XDG_STATE_HOME")
    state_base = Path(xdg_state) if xdg_state else home_dir / ".local" / "state"

    paths: list[Path] = [
        cache_base / APP_NAME_LINUX,
        state_base / APP_NAME_LINUX,
    ]
    paths.extend(_discover_linux_desktop_entries(home_dir))
    paths.extend(_discover_linux_icons(home_dir))
    return paths


def validate_app_path(
    app_path: Path,
    *,
    platform_name: str | None = None,
    home: Path | None = None,
) -> tuple[bool, str]:
    """Strictly validate an --app-path / APPIMAGE target before deletion."""
    plat = platform_name if platform_name is not None else sys.platform
    if plat == "win32":
        return (False, "app_path removal is managed by the Windows NSIS uninstaller")

    unresolved = _normalize_unresolved(app_path)
    if _is_symlink_or_junction(unresolved):
        return (False, "app_path must not be a symlink or junction")

    resolved = _resolve_path(unresolved)
    home_dir = _resolve_path(home if home is not None else Path.home())

    forbidden_exact = {
        _resolve_path(Path("/")),
        home_dir,
        _resolve_path(Path("/Applications")),
        _resolve_path(Path("/System")),
        _resolve_path(Path("/usr")),
        _resolve_path(Path("/bin")),
        _resolve_path(Path("/sbin")),
        _resolve_path(Path("/lib")),
        _resolve_path(Path("/lib64")),
        _resolve_path(Path("/etc")),
        _resolve_path(Path("/var")),
        _resolve_path(Path("/opt")),
        _resolve_path(Path("/home")),
        _resolve_path(Path("/Users")),
    }
    if resolved in forbidden_exact:
        return (False, f"refusing system or root path: {resolved}")

    forbidden_ancestors = (
        Path("/System"),
        Path("/usr"),
        Path("/bin"),
        Path("/sbin"),
        Path("/lib"),
        Path("/lib64"),
        Path("/etc"),
    )
    for anc in forbidden_ancestors:
        if _is_strict_ancestor(anc, resolved):
            return (False, f"refusing path inside system directory: {resolved}")

    if has_git_checkout([unresolved]) is not None:
        return (False, "app_path resides inside a .git checkout")

    lower_name = resolved.name.lower()
    if plat == "darwin":
        if not (lower_name.endswith(".app") and lower_name.startswith("alchemix")):
            return (False, f"macOS app_path must be an Alchemix*.app bundle: {resolved.name}")
        if resolved.exists() and not resolved.is_dir():
            return (False, f"macOS app_path must be a directory: {resolved}")
        return (True, "ok")

    if not (lower_name.endswith(".appimage") and "alchemix" in lower_name):
        return (False, f"Linux app_path must be an *alchemix*.AppImage file: {resolved.name}")
    if resolved.exists() and not resolved.is_file():
        return (False, f"Linux app_path must be a regular file: {resolved}")
    return (True, "ok")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Cleanly uninstall Alchemix (app, models/, .venv/, uv/, logs/, config.json, "
        "and OS traces on macOS/Linux) without touching exported audio files in output_dir."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be deleted and total space to free without deleting anything.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation prompt.",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override managed data directory (skips OS config_dir unless --config-dir is set).",
    )
    parser.add_argument(
        "--config-dir",
        type=Path,
        default=None,
        help="Override managed config directory to remove (protecting output_dir).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Override protected user audio output directory.",
    )
    parser.add_argument(
        "--app-path",
        type=Path,
        default=None,
        help="Explicit Alchemix.app (macOS) or *.AppImage (Linux) path to remove after validation.",
    )
    parser.add_argument(
        "--include-os-traces",
        action="store_true",
        help=(
            "Also remove explicit OS-specific caches/logs/preferences/desktop traces "
            "on macOS/Linux."
        ),
    )
    parser.add_argument(
        "--wait-pid",
        type=int,
        default=None,
        help="Wait for the given PID to exit before deleting files.",
    )
    parser.add_argument(
        "--remove-self",
        action="store_true",
        help="Best-effort delete this script on exit when running from a temp copy.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    explicit_data_dir = args.data_dir is not None
    explicit_config_dir = args.config_dir is not None
    include_os_traces = bool(args.include_os_traces) or not explicit_data_dir

    # Keep target paths unresolved here so _remove_directory_preserving can detect
    # top-level symlinks/junctions before resolving.
    data_dir = (
        _normalize_unresolved(args.data_dir)
        if explicit_data_dir
        else _normalize_unresolved(get_default_data_dir())
    )

    if explicit_config_dir:
        config_dir: Path | None = _normalize_unresolved(args.config_dir)
    elif explicit_data_dir:
        # Safety rule (§4.4): when --data-dir is explicitly supplied without --config-dir,
        # never touch OS config_dir.
        config_dir = None
    else:
        config_dir = _normalize_unresolved(get_default_config_dir())

    target_dirs: list[Path] = [data_dir]
    if config_dir is not None and _resolve_path(config_dir) != _resolve_path(data_dir):
        target_dirs.append(config_dir)

    if include_os_traces:
        target_dirs.extend(_normalize_unresolved(p) for p in discover_os_trace_paths())

    # Validate explicit --app-path or Linux APPIMAGE env (only when OS traces enabled
    # or --app-path was passed explicitly).
    candidate_app_path: Path | None = None
    explicit_app_path = args.app_path is not None
    if explicit_app_path:
        candidate_app_path = _normalize_unresolved(args.app_path)
    elif include_os_traces and sys.platform not in {"win32", "darwin"}:
        env_appimage = os.environ.get("APPIMAGE", "").strip()
        if env_appimage:
            candidate_app_path = _normalize_unresolved(Path(env_appimage))

    if candidate_app_path is not None:
        is_valid, reason = validate_app_path(candidate_app_path)
        if is_valid:
            target_dirs.append(candidate_app_path)
        elif explicit_app_path and has_git_checkout([candidate_app_path]) is not None:
            print(
                f"REFUSED: '{candidate_app_path}' resides inside a .git checkout. "
                "Alchemix uninstaller will never delete files inside a Git repository.",
                file=sys.stderr,
            )
            return EXIT_SAFETY_REFUSED
        else:
            print(
                f"WARNING: Ignoring unsafe app path '{candidate_app_path}' ({reason}).",
                file=sys.stderr,
            )

    # Dev-checkout safety guard (§4.4): refuse to wipe a Git repository.
    git_target = has_git_checkout(target_dirs)
    if git_target is not None:
        print(
            f"REFUSED: '{git_target}' contains a .git directory (development checkout). "
            "Alchemix uninstaller will never delete a Git repository.",
            file=sys.stderr,
        )
        return EXIT_SAFETY_REFUSED

    try:
        protected_output_dir = resolve_protected_output_dir(
            explicit_output_dir=args.output_dir,
            config_dir=config_dir,
            data_dir=data_dir,
        )

        if args.wait_pid is not None and not args.dry_run:
            print(f"Waiting for process {args.wait_pid} to exit...")
            exited = wait_for_pid(args.wait_pid, timeout_s=DEFAULT_WAIT_TIMEOUT_S)
            if not exited:
                print(
                    f"ERROR: Timed out waiting for process {args.wait_pid} to exit.",
                    file=sys.stderr,
                )
                return EXIT_DELETE_ERROR

        breakdown = scan_managed_dirs(target_dirs, protected_output_dir)
        print_summary(
            target_dirs=target_dirs,
            breakdown=breakdown,
            protected_output_dir=protected_output_dir,
            dry_run=bool(args.dry_run),
        )

        if args.dry_run:
            return EXIT_OK

        if not any(d.exists() or _is_symlink_or_junction(d) for d in target_dirs):
            print("\nNothing to remove.")
            return EXIT_OK

        if not args.yes and not _confirm_prompt():
            print("Uninstall cancelled by user. No files were deleted.")
            return EXIT_OK

        result = UninstallResult(
            bytes_freed=breakdown.total_bytes,
            protected_output_dir=protected_output_dir,
        )
        for target in target_dirs:
            _remove_directory_preserving(target, protected_output_dir, result)

        if result.failed_paths:
            print("\nSome items could not be deleted:", file=sys.stderr)
            for failed_path, reason in result.failed_paths:
                print(f"  - {failed_path}: {reason}", file=sys.stderr)
            return EXIT_DELETE_ERROR

        print(f"\nUninstall complete. Freed approximately {format_bytes(result.bytes_freed)}.")
        print(f"Preserved output_dir: {protected_output_dir}")
        return EXIT_OK
    finally:
        if args.remove_self and not args.dry_run:
            schedule_self_removal(Path(__file__))


if __name__ == "__main__":
    raise SystemExit(main())
