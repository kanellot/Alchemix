"""Developer helper for managing isolated per-engine Python virtualenvs.

Allows testing Alchemix across CUDA, CPU, and optional ROCm/Intel XPU PyTorch backends
without overwriting the primary `.venv`. Pure Python standard library and excluded
from production release bundles.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]

ENGINE_VENV_DIRS: dict[str, str] = {
    "cuda": ".venv",
    "cpu": ".venv-cpu",
    "rocm": ".venv-rocm",
    "xpu": ".venv-xpu",
}
ENGINE_ORDER: tuple[str, ...] = ("cuda", "cpu", "rocm", "xpu")
DEFAULT_ENGINES: tuple[str, ...] = ("cuda", "cpu")

_PROBE_CODE = (
    "import json\n"
    "info = {\n"
    "    'torch': None,\n"
    "    'cuda_available': False,\n"
    "    'xpu_available': False,\n"
    "    'mps_available': False,\n"
    "}\n"
    "try:\n"
    "    import torch\n"
    "    info['torch'] = getattr(torch, '__version__', None)\n"
    "    info['cuda_available'] = bool(torch.cuda.is_available())\n"
    "    xpu_mod = getattr(torch, 'xpu', None)\n"
    "    info['xpu_available'] = bool(xpu_mod is not None and xpu_mod.is_available())\n"
    "    mps_mod = getattr(getattr(torch, 'backends', None), 'mps', None)\n"
    "    info['mps_available'] = bool(mps_mod is not None and mps_mod.is_available())\n"
    "except Exception:\n"
    "    pass\n"
    "print(json.dumps(info))\n"
)


def get_venv_python(venv_dir: Path) -> Path:
    """Return the Python interpreter path inside `venv_dir` for the current OS."""
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def get_engine_venv_dir(engine: str, repo_root: Path = REPO_ROOT) -> Path:
    """Return the resolved venv directory path for a supported engine name."""
    if engine not in ENGINE_VENV_DIRS:
        valid = ", ".join(ENGINE_ORDER)
        raise ValueError(f"Unknown engine {engine!r}. Valid engines: {valid}")
    return (repo_root / ENGINE_VENV_DIRS[engine]).resolve()


def parse_engines(
    raw: str | None,
    *,
    include_rocm: bool = False,
    include_xpu: bool = False,
) -> list[str]:
    """Parse and validate a comma-separated engine list."""
    if raw is None:
        selected = list(DEFAULT_ENGINES)
    else:
        selected = [part.strip().lower() for part in raw.split(",") if part.strip()]
        if not selected:
            valid = ", ".join(ENGINE_ORDER)
            raise ValueError(f"No engines specified. Valid engines: {valid}")

    result: list[str] = []
    for engine in selected:
        if engine not in ENGINE_VENV_DIRS:
            valid = ", ".join(ENGINE_ORDER)
            raise ValueError(f"Unknown engine {engine!r}. Valid engines: {valid}")
        if engine not in result:
            result.append(engine)

    if include_rocm and "rocm" not in result:
        result.append("rocm")
    if include_xpu and "xpu" not in result:
        result.append("xpu")
    return result


def build_sync_command(
    engine: str,
    *,
    include_dev: bool = True,
    uv_exe: str = "uv",
) -> list[str]:
    """Build the frozen `uv sync` command for a given engine extra."""
    if engine not in ENGINE_VENV_DIRS:
        valid = ", ".join(ENGINE_ORDER)
        raise ValueError(f"Unknown engine {engine!r}. Valid engines: {valid}")
    group_flags = ["--dev"] if include_dev else ["--no-default-groups"]
    return [uv_exe, "sync", "--frozen", *group_flags, "--extra", engine]


def _probe_engine_venv(venv_python: Path, *, timeout: float = 30.0) -> dict[str, Any]:
    try:
        completed = subprocess.run(
            [str(venv_python), "-c", _PROBE_CODE],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"error": f"probe timed out after {timeout:.0f}s"}
    except OSError as exc:
        return {"error": str(exc)}
    if completed.returncode != 0:
        err = (completed.stderr or completed.stdout).strip().splitlines()
        detail = err[-1] if err else f"exit code {completed.returncode}"
        return {"error": detail}
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        return {"error": "empty probe output"}
    try:
        data = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        return {"error": f"invalid probe JSON: {exc}"}
    if not isinstance(data, dict):
        return {"error": "unexpected probe payload"}
    return data


def _format_status_table(rows: list[tuple[str, str, str, str]]) -> str:
    headers = ("Engine", "Venv", "State", "Torch (CUDA/XPU/MPS)")
    all_rows = [headers, *rows]
    widths = [max(len(row[i]) for row in all_rows) for i in range(len(headers))]
    sep = "  "
    lines = [
        sep.join(cell.ljust(widths[i]) for i, cell in enumerate(headers)),
        sep.join("-" * width for width in widths),
    ]
    for row in rows:
        lines.append(sep.join(cell.ljust(widths[i]) for i, cell in enumerate(row)))
    return "\n".join(lines)


def cmd_setup(args: argparse.Namespace) -> int:
    """Create or sync per-engine virtualenvs using `uv sync --frozen`."""
    try:
        engines = parse_engines(
            args.engines,
            include_rocm=args.include_rocm,
            include_xpu=args.include_xpu,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    uv_exe: str | None = shutil.which("uv")
    if uv_exe is None:
        if args.dry_run:
            uv_exe = "uv"
        else:
            print(
                "ERROR: 'uv' executable not found on PATH. "
                "Install uv first: https://docs.astral.sh/uv/",
                file=sys.stderr,
            )
            return 1

    include_dev = not args.no_dev
    failures: list[str] = []

    for engine in engines:
        venv_dir = get_engine_venv_dir(engine, REPO_ROOT)
        cmd = build_sync_command(engine, include_dev=include_dev, uv_exe=uv_exe)
        print(f"\n=== [{engine}] -> {venv_dir} ===")
        print(f"CMD: {shlex.join(cmd)}")
        if args.dry_run:
            print(f"DRY-RUN: would set UV_PROJECT_ENVIRONMENT={venv_dir}")
            continue

        env = os.environ.copy()
        env["UV_PROJECT_ENVIRONMENT"] = str(venv_dir)
        completed = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=False)
        if completed.returncode == 0:
            print(f"OK: [{engine}] synced successfully.")
        else:
            print(
                f"FAIL: [{engine}] uv sync exited with code {completed.returncode}.",
                file=sys.stderr,
            )
            failures.append(engine)

    if failures:
        print(f"\nSetup completed with failures: {', '.join(failures)}", file=sys.stderr)
        return 1
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    """Inspect all configured engine virtualenvs and print a summary table."""
    rows: list[tuple[str, str, str, str]] = []
    errors: list[tuple[str, str]] = []
    for engine in ENGINE_ORDER:
        rel_venv = ENGINE_VENV_DIRS[engine]
        venv_dir = (REPO_ROOT / rel_venv).resolve()
        venv_python = get_venv_python(venv_dir)
        if not venv_python.is_file():
            rows.append((engine, rel_venv, "missing", "-"))
            continue

        probe = _probe_engine_venv(venv_python)
        if "error" in probe:
            rows.append((engine, rel_venv, "error", "-"))
            errors.append((engine, str(probe["error"])))
            continue

        torch_ver = probe.get("torch")
        if torch_ver:
            torch_col = (
                f"{torch_ver} "
                f"(cuda={bool(probe.get('cuda_available'))}, "
                f"xpu={bool(probe.get('xpu_available'))}, "
                f"mps={bool(probe.get('mps_available'))})"
            )
        else:
            torch_col = "-"
        rows.append((engine, rel_venv, "ready", torch_col))

    print(_format_status_table(rows))
    for engine, detail in errors:
        print(f"error [{engine}]: {detail}", file=sys.stderr)
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Launch Alchemix using the selected engine's virtualenv and backend override."""
    engine: str = args.engine
    venv_dir = get_engine_venv_dir(engine, REPO_ROOT)
    venv_python = get_venv_python(venv_dir)
    if not venv_python.is_file():
        print(
            f"ERROR: Virtualenv for engine '{engine}' not found at {venv_dir}.\n"
            f"Run: python scripts/dev_engines.py setup --engines {engine}",
            file=sys.stderr,
        )
        return 1

    extra_args = list(args.extra_args)
    if extra_args and extra_args[0] == "--":
        extra_args = extra_args[1:]

    env = os.environ.copy()
    env["ALCHEMIX_BACKEND_OVERRIDE"] = engine
    cmd = [str(venv_python), "-m", "alchemix.app", *extra_args]
    completed = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, check=False)
    return completed.returncode


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Manage isolated per-engine Python virtualenvs for Alchemix development.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    setup_parser = subparsers.add_parser(
        "setup",
        help="Sync per-engine virtualenvs using uv sync --frozen.",
    )
    setup_parser.add_argument(
        "--engines",
        default=None,
        help="Comma-separated engines to sync (default: cuda,cpu).",
    )
    setup_parser.add_argument(
        "--include-rocm",
        action="store_true",
        help="Also include the optional AMD ROCm virtualenv (.venv-rocm).",
    )
    setup_parser.add_argument(
        "--include-xpu",
        action="store_true",
        help="Also include the optional Intel XPU virtualenv (.venv-xpu).",
    )
    setup_parser.add_argument(
        "--no-dev",
        action="store_true",
        help="Use --no-default-groups instead of --dev when syncing.",
    )
    setup_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print uv sync commands without executing them.",
    )
    setup_parser.set_defaults(func=cmd_setup)

    status_parser = subparsers.add_parser(
        "status",
        help="Probe installed PyTorch packages and acceleration providers for all engine venvs.",
    )
    status_parser.set_defaults(func=cmd_status)

    run_parser = subparsers.add_parser(
        "run",
        help="Run Alchemix with ALCHEMIX_BACKEND_OVERRIDE set for the chosen engine venv.",
    )
    run_parser.add_argument(
        "engine",
        choices=ENGINE_ORDER,
        help="Target engine virtualenv to launch.",
    )
    run_parser.add_argument(
        "extra_args",
        nargs=argparse.REMAINDER,
        help="Optional extra arguments passed through to `python -m alchemix.app` (after `--`).",
    )
    run_parser.set_defaults(func=cmd_run)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
