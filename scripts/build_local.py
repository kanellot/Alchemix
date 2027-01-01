"""Cross-platform local and CI Thin Bootstrapper builder (SPEC-TECH §6.4, ADR-003/009/011).

Validates the UI graphics manifest hash (< 0.1 s, 0 GPU/WebGL/browser), optionally
builds frontend/dist/, packages the release archive excluding dev-only sources,
enforces the < 80 MB size gate, writes SHA256SUMS.txt, and supports --install-local
while strictly preserving user models/, config.json, and .venv.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist"
MAX_ARTIFACT_BYTES = 80 * 1024 * 1024  # 80 MiB hard gate
_STDLIB_MODULES: frozenset[str] = frozenset(sys.stdlib_module_names) | {"__future__"}

INCLUDED_ROOT_FILES: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "LICENSE",
    "THIRD_PARTY_LICENSES.md",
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
        "scripts/dev_engines.py",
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
    if len(parts) >= 2 and parts[0] == "scripts" and parts[1] == "packaging":
        return True
    return "__pycache__" in parts or rel_posix.endswith((".pyc", ".pyo"))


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


def _is_stdlib_or_prefix(module_name: str, allowed_prefixes: tuple[str, ...]) -> bool:
    if not module_name:
        return False
    root = module_name.split(".", 1)[0]
    if root in _STDLIB_MODULES:
        return True
    return any(
        module_name == prefix or module_name.startswith(f"{prefix}.") for prefix in allowed_prefixes
    )


def _resolve_import_targets(
    node: ast.Import | ast.ImportFrom, package_parts: list[str]
) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level == 0:
        if node.module:
            return [node.module]
        return [alias.name for alias in node.names]

    trim = node.level - 1
    if trim > len(package_parts):
        return ["<relative-escape>"]
    base_parts = package_parts[: len(package_parts) - trim]
    if node.module:
        return [".".join([*base_parts, node.module])]
    return [".".join([*base_parts, alias.name]) for alias in node.names]


def _module_package_parts(file_path: Path, import_root: Path) -> list[str]:
    return list(file_path.relative_to(import_root).parts[:-1])


def _check_file_imports(
    file_path: Path,
    repo_root: Path,
    import_root: Path,
    allowed_prefixes: tuple[str, ...],
    *,
    forbid_prefixes: tuple[str, ...] = (),
) -> list[str]:
    rel_display = file_path.relative_to(repo_root).as_posix()
    try:
        source = file_path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=rel_display)
    except (OSError, SyntaxError) as exc:
        return [f"{rel_display}: failed to parse file ({exc})"]

    package_parts = _module_package_parts(file_path, import_root)
    violations: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for target in _resolve_import_targets(node, package_parts):
            if forbid_prefixes and any(
                target == prefix or target.startswith(f"{prefix}.") for prefix in forbid_prefixes
            ):
                violations.append(f"{rel_display}:{node.lineno}: forbidden import '{target}'")
                continue
            if allowed_prefixes and not _is_stdlib_or_prefix(target, allowed_prefixes):
                violations.append(
                    f"{rel_display}:{node.lineno}: disallowed non-stdlib import '{target}'"
                )
    return violations


def validate_platform_stdlib_boundary(repo_root: Path = REPO_ROOT) -> list[str]:
    """Check stdlib-only and directional import boundaries across platform, app, and launcher.

    Enforces:
      - ``src/alchemix/__init__.py`` and ``src/alchemix/platform/**/*.py`` import only
        Python stdlib modules or ``alchemix.platform.*``.
      - ``launcher/**/*.py`` imports only Python stdlib modules, ``launcher.*``, or
        ``alchemix.platform.*``.
      - No module under ``src/alchemix/`` imports ``launcher`` or ``launcher.*``.
    """
    root = Path(repo_root).resolve()
    src_root = root / "src"
    violations: list[str] = []

    alchemix_init = src_root / "alchemix" / "__init__.py"
    if alchemix_init.is_file():
        violations.extend(
            _check_file_imports(
                alchemix_init,
                root,
                src_root,
                ("alchemix.platform",),
            )
        )

    platform_dir = src_root / "alchemix" / "platform"
    if platform_dir.is_dir():
        for py_file in sorted(platform_dir.rglob("*.py")):
            violations.extend(
                _check_file_imports(
                    py_file,
                    root,
                    src_root,
                    ("alchemix.platform",),
                )
            )

    launcher_dir = root / "launcher"
    if launcher_dir.is_dir():
        for py_file in sorted(launcher_dir.rglob("*.py")):
            violations.extend(
                _check_file_imports(
                    py_file,
                    root,
                    root,
                    ("launcher", "alchemix.platform"),
                )
            )

    alchemix_dir = src_root / "alchemix"
    if alchemix_dir.is_dir():
        for py_file in sorted(alchemix_dir.rglob("*.py")):
            violations.extend(
                _check_file_imports(
                    py_file,
                    root,
                    src_root,
                    (),
                    forbid_prefixes=("launcher",),
                )
            )

    return violations


def _assert_stdlib_boundary(repo_root: Path) -> None:
    violations = validate_platform_stdlib_boundary(repo_root)
    if violations:
        details = "\n".join(f"  - {item}" for item in violations)
        raise RuntimeError(f"Stdlib import boundary validation failed:\n{details}")


def build_release_archive(
    *,
    repo_root: Path = REPO_ROOT,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    archive_name: str | None = None,
    max_bytes: int = MAX_ARTIFACT_BYTES,
) -> tuple[Path, Path]:
    """Package release files into a zip archive, enforce < max_bytes, write SHA256SUMS."""
    _assert_stdlib_boundary(repo_root)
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


def detect_native_artifact_name() -> str:
    """Return the single-file native executable/installer name for the current OS."""
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    if system == "windows":
        return f"Alchemix-{arch}-windows.exe"
    if system == "darwin":
        return f"Alchemix-{arch}-macos.dmg"
    linux_arch = "x86_64" if arch == "x64" else arch
    return f"Alchemix-{linux_arch}-linux.AppImage"


def stage_payload(dest_dir: Path, repo_root: Path = REPO_ROOT) -> Path:
    """Copy all release payload files into dest_dir, excluding dev-only paths."""
    target = Path(dest_dir).resolve()
    target.mkdir(parents=True, exist_ok=True)
    for abs_path, rel_posix in collect_release_files(repo_root):
        out_path = target / rel_posix
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(abs_path, out_path)
    return target


def resolve_uv_binary(explicit_path: Path | None = None) -> Path:
    """Resolve the uv binary path to bundle into native release artifacts."""
    if explicit_path is not None:
        candidate = Path(explicit_path).resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Specified --uv-binary not found: {candidate}")
        return candidate
    found = shutil.which("uv")
    if found:
        return Path(found).resolve()
    raise FileNotFoundError("Could not locate 'uv' binary. Pass --uv-binary explicitly.")


def _enforce_size_gate(artifact_path: Path, max_bytes: int) -> None:
    size_bytes = artifact_path.stat().st_size
    if size_bytes >= max_bytes:
        artifact_path.unlink(missing_ok=True)
        raise RuntimeError(
            f"Release artifact {artifact_path.name} exceeds size gate: "
            f"{size_bytes} bytes >= {max_bytes} bytes (80 MB limit)."
        )


def _read_project_version(repo_root: Path) -> str:
    pyproject = repo_root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            project = data.get("project")
            if isinstance(project, dict) and isinstance(project.get("version"), str):
                return str(project["version"])
        except (OSError, tomllib.TOMLDecodeError):
            pass
    return "0.1.0"


def _find_makensis() -> str:
    found = shutil.which("makensis")
    if found:
        return found
    for fallback in (
        Path(r"C:\Program Files (x86)\NSIS\makensis.exe"),
        Path(r"C:\Program Files\NSIS\makensis.exe"),
    ):
        if fallback.is_file():
            return str(fallback)
    raise FileNotFoundError("NSIS 'makensis' executable not found on PATH or standard locations.")


def _find_appimagetool() -> str:
    env_override = os.environ.get("APPIMAGETOOL", "").strip()
    if env_override and Path(env_override).is_file():
        return env_override
    found = shutil.which("appimagetool")
    if found:
        return found
    fallback = Path("/tmp/appimagetool")
    if fallback.is_file():
        return str(fallback)
    raise FileNotFoundError("Could not locate 'appimagetool' executable.")


def _run_step_with_env(cmd: list[str], cwd: Path, env: dict[str, str] | None = None) -> None:
    completed = subprocess.run(cmd, cwd=str(cwd), env=env, check=False)
    if completed.returncode != 0:
        raise RuntimeError(f"Command failed ({completed.returncode}): {' '.join(cmd)}")


def build_native_artifact(
    *,
    repo_root: Path = REPO_ROOT,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    uv_binary: Path | None = None,
    max_bytes: int = MAX_ARTIFACT_BYTES,
) -> tuple[Path, Path]:
    """Build single-file native executable/installer (.exe/.AppImage/.dmg) with bundled uv."""
    root = Path(repo_root).resolve()
    _assert_stdlib_boundary(root)
    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    uv_path = resolve_uv_binary(uv_binary)
    artifact_name = detect_native_artifact_name()
    artifact_path = out_dir / artifact_name

    spec_path = root / "scripts" / "packaging" / "alchemix.spec"
    if not spec_path.is_file():
        raise FileNotFoundError(f"PyInstaller spec not found: {spec_path}")

    with tempfile.TemporaryDirectory(prefix="alchemix_build_") as tmp:
        tmp_path = Path(tmp)
        payload_dir = stage_payload(tmp_path / "payload", root)
        pyi_dist = tmp_path / "pyi_dist"
        pyi_work = tmp_path / "pyi_work"

        pyi_env = os.environ.copy()
        pyi_env["ALCHEMIX_STAGED_PAYLOAD"] = str(payload_dir)
        pyi_env["ALCHEMIX_UV_BINARY"] = str(uv_path)
        _run_step_with_env(
            [
                sys.executable,
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--clean",
                "--distpath",
                str(pyi_dist),
                "--workpath",
                str(pyi_work),
                str(spec_path),
            ],
            root,
            env=pyi_env,
        )

        onedir = pyi_dist / "Alchemix"
        system = platform.system().lower()
        if system == "windows":
            makensis = _find_makensis()
            nsi_script = root / "scripts" / "packaging" / "windows" / "alchemix.nsi"
            icon_path = root / "src" / "alchemix" / "assets" / "alchemix.ico"
            version = _read_project_version(root)
            _run_step_with_env(
                [
                    makensis,
                    f"/DPAYLOAD_DIR={onedir}",
                    f"/DOUTFILE={artifact_path}",
                    f"/DICON_PATH={icon_path}",
                    f"/DVERSION={version}",
                    str(nsi_script),
                ],
                root,
            )
        elif system == "darwin":
            dmg_stage = tmp_path / "dmg_stage"
            dmg_stage.mkdir(parents=True, exist_ok=True)
            app_bundle = pyi_dist / "Alchemix.app"
            shutil.copytree(app_bundle, dmg_stage / "Alchemix.app", symlinks=True)
            applications_link = dmg_stage / "Applications"
            if not applications_link.exists():
                applications_link.symlink_to("/Applications")
            _run_step_with_env(
                [
                    "hdiutil",
                    "create",
                    "-volname",
                    "Alchemix",
                    "-srcfolder",
                    str(dmg_stage),
                    "-ov",
                    "-format",
                    "UDZO",
                    str(artifact_path),
                ],
                root,
            )
        else:
            appdir = tmp_path / "Alchemix.AppDir"
            usr_bin = appdir / "usr" / "bin"
            usr_bin.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(onedir, usr_bin, symlinks=True)

            apprun_src = root / "scripts" / "packaging" / "linux" / "AppRun"
            apprun_dst = appdir / "AppRun"
            shutil.copy2(apprun_src, apprun_dst)
            apprun_dst.chmod(apprun_dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

            desktop_src = root / "scripts" / "packaging" / "linux" / "alchemix.desktop"
            shutil.copy2(desktop_src, appdir / "alchemix.desktop")

            icon_src = root / "src" / "alchemix" / "assets" / "alchemix.png"
            shutil.copy2(icon_src, appdir / "alchemix.png")

            tool_env = os.environ.copy()
            tool_env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
            machine = platform.machine().lower()
            tool_env["ARCH"] = "aarch64" if machine in {"arm64", "aarch64"} else "x86_64"
            _run_step_with_env(
                [_find_appimagetool(), str(appdir), str(artifact_path)],
                root,
                env=tool_env,
            )

    _enforce_size_gate(artifact_path, max_bytes)
    sums_path = write_sha256_sums([artifact_path], out_dir)
    return artifact_path, sums_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Alchemix local/CI Thin Bootstrapper builder")
    parser.add_argument(
        "--check-stdlib-boundary",
        action="store_true",
        help="Validate stdlib-only and directional import boundaries without building.",
    )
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
    parser.add_argument(
        "--format",
        choices=("zip", "native"),
        default="zip",
        help="Artifact format: 'zip' (dev parity, default) or 'native' (.exe/.AppImage/.dmg).",
    )
    parser.add_argument(
        "--uv-binary",
        type=Path,
        default=None,
        help="Path to the uv/uv.exe binary to bundle when building with --format native.",
    )
    args = parser.parse_args()

    if args.check_stdlib_boundary:
        violations = validate_platform_stdlib_boundary(REPO_ROOT)
        if violations:
            print("Stdlib import boundary validation failed:", file=sys.stderr)
            for item in violations:
                print(f"  - {item}", file=sys.stderr)
            return 1
        print("OK: Stdlib import boundary check passed.")
        return 0

    bake_script = REPO_ROOT / "scripts" / "bake_ui_assets.py"
    if args.bake:
        _run_step([sys.executable, str(bake_script)], REPO_ROOT)

    # Always validate ui_graphics/ vs bake_manifest.json (< 0.1 s, 0 GPU/WebGL).
    _run_step([sys.executable, str(bake_script), "--check"], REPO_ROOT)

    if not args.skip_frontend:
        npm_exe = shutil.which("npm") or "npm"
        _run_step([npm_exe, "--prefix", "frontend", "run", "build"], REPO_ROOT)

    if args.format == "native":
        if args.install_local:
            raise ValueError("--install-local is only supported with --format zip.")
        archive_path, sums_path = build_native_artifact(
            repo_root=REPO_ROOT,
            output_dir=args.output_dir,
            uv_binary=args.uv_binary,
        )
    else:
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
