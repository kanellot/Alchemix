"""Cross-platform local and CI Thin Bootstrapper builder (SPEC-TECH §6.4, ADR-003/009/011).

Validates the UI graphics manifest hash (< 0.1 s, 0 GPU/WebGL/browser), optionally
builds frontend/dist/, packages the release archive excluding dev-only sources,
enforces the < 80 MB size gate, writes SHA256SUMS.txt, and supports --install-local
while strictly preserving user models/, config.json, and .venv.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist"
MAX_ARTIFACT_BYTES = 80 * 1024 * 1024  # 80 MiB hard gate (ADR-003)

INCLUDED_ROOT_FILES: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
)
INCLUDED_ROOT_DIRS: tuple[str, ...] = (
    "src",
    "launcher",
    "manifests",
    "scripts",
)
INCLUDED_FRONTEND_SUBDIR = Path("frontend") / "dist"

EXCLUDED_TOP_LEVEL_NAMES: frozenset[str] = frozenset(
    {
        "ui_graphics",
        "pruebas de diseño UI",
        ".agents",
        "tests",
        ".git",
        ".github",
        "Research",
        "dist",
    }
)
EXCLUDED_REL_PATHS: frozenset[str] = frozenset(
    {
        "scripts/bake_ui_assets.py",
    }
)
PRESERVED_DATA_ITEMS: frozenset[str] = frozenset(
    {
        "models",
        "config.json",
        ".venv",
    }
)


def detect_platform_tag() -> str:
    """Return a concise OS/arch tag matching release.yml artifact naming."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    if system == "windows":
        return f"Alchemix-{arch}-windows"
    if system == "darwin":
        return f"Alchemix-{arch}-macos"
    return f"Alchemix-{arch}-linux"


def _is_excluded_rel_path(rel_posix: str) -> bool:
    if rel_posix in EXCLUDED_REL_PATHS:
        return True
    parts = Path(rel_posix).parts
    if not parts:
        return True
    if parts[0] in EXCLUDED_TOP_LEVEL_NAMES:
        return True
    if "__pycache__" in parts or rel_posix.endswith((".pyc", ".pyo")):
        return True
    return False


def collect_release_files(repo_root: Path = REPO_ROOT) -> list[tuple[Path, str]]:
    """Collect (abs_path, archive_rel_posix) pairs strictly excluding dev-only paths."""
    root = Path(repo_root).resolve()
    collected: list[tuple[Path, str]] = []

    for filename in INCLUDED_ROOT_FILES:
        candidate = root / filename
        if candidate.is_file():
            collected.append((candidate, filename))

    for dirname in INCLUDED_ROOT_DIRS:
        base_dir = root / dirname
        if not base_dir.is_dir():
            continue
        for item in sorted(base_dir.rglob("*"), key=lambda p: p.as_posix()):
            if not item.is_file():
                continue
            rel_posix = item.relative_to(root).as_posix()
            if _is_excluded_rel_path(rel_posix):
                continue
            collected.append((item, rel_posix))

    frontend_dist = root / INCLUDED_FRONTEND_SUBDIR
    if frontend_dist.is_dir():
        for item in sorted(frontend_dist.rglob("*"), key=lambda p: p.as_posix()):
            if not item.is_file():
                continue
            rel_posix = item.relative_to(root).as_posix()
            if _is_excluded_rel_path(rel_posix):
                continue
            collected.append((item, rel_posix))

    return sorted(collected, key=lambda pair: pair[1])


def compute_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_sha256_sums(artifacts: list[Path], output_dir: Path) -> Path:
    """Write SHA256SUMS.txt covering the given artifact files."""
    sums_path = Path(output_dir) / "SHA256SUMS.txt"
    lines: list[str] = []
    for artifact in sorted(artifacts, key=lambda p: p.name):
        digest = compute_sha256(artifact)
        lines.append(f"{digest}  {artifact.name}")
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return sums_path


def build_release_archive(
    *,
    repo_root: Path = REPO_ROOT,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    archive_name: str | None = None,
    max_bytes: int = MAX_ARTIFACT_BYTES,
) -> tuple[Path, Path]:
    """Package release files into a zip archive, enforce < max_bytes, write SHA256SUMS."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    name = archive_name or f"{detect_platform_tag()}.zip"
    archive_path = out_dir / name

    entries = collect_release_files(repo_root)
    with zipfile.ZipFile(archive_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for abs_path, rel_posix in entries:
            zf.write(abs_path, arcname=rel_posix)

    size_bytes = archive_path.stat().st_size
    if size_bytes >= max_bytes:
        archive_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Release artifact {archive_path.name} exceeds size gate: "
            f"{size_bytes} bytes >= {max_bytes} bytes (80 MB limit)."
        )

    sums_path = write_sha256_sums([archive_path], out_dir)
    return archive_path, sums_path


def get_default_install_dir() -> Path:
    """Return the OS-standard managed user installation directory (stdlib only)."""
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / "Alchemix"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Alchemix"
    xdg_data = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
    return base / "alchemix"


def install_local_bundle(archive_path: Path, install_dir: Path) -> Path:
    """Extract release archive into install_dir while preserving models/, config.json, .venv."""
    target = Path(install_dir).resolve()
    target.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path, mode="r") as zf:
        for member in zf.infolist():
            rel = Path(member.filename)
            if not rel.parts:
                continue
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"Unsafe archive entry path: {member.filename!r}")
            top = rel.parts[0]
            if top in PRESERVED_DATA_ITEMS:
                continue
            if _is_excluded_rel_path(member.filename):
                continue
            dest = (target / rel).resolve()
            if not dest.is_relative_to(target):
                raise ValueError(f"Archive entry escapes install directory: {member.filename!r}")
            if member.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
    return target


def _run_step(cmd: list[str], cwd: Path) -> None:
    completed = subprocess.run(cmd, cwd=str(cwd), check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"Command failed ({completed.returncode}): {' '.join(cmd)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Alchemix local/CI Thin Bootstrapper builder")
    parser.add_argument(
        "--bake",
        action="store_true",
        help="Run scripts/bake_ui_assets.py before validating manifest hash.",
    )
    parser.add_argument(
        "--skip-frontend",
        action="store_true",
        help="Skip npm run build when frontend/ has not changed.",
    )
    parser.add_argument(
        "--install-local",
        action="store_true",
        help="Extract built bundle into the local user install dir (preserves models/.venv/cfg).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Directory to write release archive and SHA256SUMS.txt (default: dist/).",
    )
    args = parser.parse_args()

    bake_script = REPO_ROOT / "scripts" / "bake_ui_assets.py"
    if args.bake:
        _run_step([sys.executable, str(bake_script)], REPO_ROOT)

    # Always validate ui_graphics/ vs bake_manifest.json (< 0.1 s, 0 GPU/WebGL).
    _run_step([sys.executable, str(bake_script), "--check"], REPO_ROOT)

    if not args.skip_frontend:
        npm_exe = shutil.which("npm") or "npm"
        _run_step([npm_exe, "--prefix", "frontend", "run", "build"], REPO_ROOT)

    archive_path, sums_path = build_release_archive(
        repo_root=REPO_ROOT,
        output_dir=args.output_dir,
    )
    size_mb = archive_path.stat().st_size / (1024 * 1024)
    print(f"OK: Built {archive_path} ({size_mb:.2f} MB < 80 MB gate)")
    print(f"OK: Wrote {sums_path}")

    if args.install_local:
        install_dir = install_local_bundle(archive_path, get_default_install_dir())
        print(f"OK: Installed locally to {install_dir} (preserved models/, config.json, .venv)")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
