"""UI vector icon exporter and deterministic hash checker (F3.1 vector SVG + WebGL).

Modes:
  python scripts/bake_ui_assets.py --check
      Pure stdlib (< 0.1 s, 0 GPU/WebGL/browser). Verifies ui_graphics/ SHA-256
      matches frontend/public/assets/ui/bake_manifest.json.
  python scripts/bake_ui_assets.py [--write-manifest-only]
      Pure stdlib (0 browser/Playwright dependency). Exports vector SVG icons from
      ui_graphics/svg_generators/icons.js into frontend/public/assets/ui/icons/,
      ensures the offline fonts README exists, and updates
      frontend/public/assets/ui/bake_manifest.json with mode "vector_svg_and_webgl".
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
UI_GRAPHICS_DIR = REPO_ROOT / "ui_graphics"
OUTPUT_UI_DIR = REPO_ROOT / "frontend" / "public" / "assets" / "ui"
OUTPUT_ICONS_DIR = OUTPUT_UI_DIR / "icons"
OUTPUT_FONTS_DIR = REPO_ROOT / "frontend" / "public" / "fonts"
MANIFEST_PATH = OUTPUT_UI_DIR / "bake_manifest.json"
ICONS_JS_PATH = UI_GRAPHICS_DIR / "svg_generators" / "icons.js"

BAKE_MODE = "vector_svg_and_webgl"

FONTS_README = """# Local Offline Fonts (SIL OFL 1.1)

Place the following self-hosted `.woff2` font files in this directory so the
Alchemix desktop app runs 100% offline without external font requests:

- `UncialAntiqua-Regular.woff2` (Uncial Antiqua — SIL OFL 1.1)
- `Almendra-Regular.woff2` (Almendra Regular — SIL OFL 1.1)
- `Almendra-Bold.woff2` (Almendra Bold — SIL OFL 1.1)
- `Almendra-Italic.woff2` (Almendra Italic — SIL OFL 1.1)
"""

_ICON_ENTRY_RE = re.compile(r'(?:"([a-zA-Z0-9_-]+)"|([a-zA-Z0-9_-]+))\s*:\s*`(<svg[\s\S]*?</svg>)`')


def compute_ui_graphics_hash(root: Path = UI_GRAPHICS_DIR) -> tuple[str, list[str]]:
    """Compute a deterministic SHA-256 across all files in ui_graphics/."""
    if not root.is_dir():
        raise FileNotFoundError(f"ui_graphics directory not found: {root}")

    digest = hashlib.sha256()
    rel_paths: list[str] = []
    files = sorted(
        (p for p in root.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(root).as_posix(),
    )
    for file_path in files:
        rel = file_path.relative_to(root).as_posix()
        rel_paths.append(rel)
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        raw = file_path.read_bytes()
        if b"\x00" not in raw:
            raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        digest.update(raw)
        digest.update(b"\0")
    return digest.hexdigest(), rel_paths


def export_svg_icons(
    icons_js: Path = ICONS_JS_PATH,
    icons_dir: Path = OUTPUT_ICONS_DIR,
) -> list[str]:
    """Extract static vector SVG icons from icons.js and write them into icons_dir."""
    if not icons_js.is_file():
        return []
    text = icons_js.read_text(encoding="utf-8")
    svg_ns = "http://www.w3.org/2000/svg"
    icons_dir.mkdir(parents=True, exist_ok=True)
    exported: list[str] = []
    for match in _ICON_ENTRY_RE.finditer(text):
        icon_name = match.group(1) or match.group(2)
        svg_body = match.group(3).replace("${SVG_NS}", svg_ns).strip() + "\n"
        out_path = icons_dir / f"{icon_name}.svg"
        out_path.write_text(svg_body, encoding="utf-8", newline="\n")
        exported.append(out_path.relative_to(icons_dir.parent).as_posix())
    return sorted(exported)


def ensure_fonts_readme(fonts_dir: Path = OUTPUT_FONTS_DIR) -> None:
    """Create frontend/public/fonts/README.md documenting offline OFL fonts."""
    fonts_dir.mkdir(parents=True, exist_ok=True)
    readme_path = fonts_dir / "README.md"
    if not readme_path.exists():
        readme_path.write_text(FONTS_README, encoding="utf-8", newline="\n")


def write_manifest(
    source_hash: str,
    source_files: list[str],
    baked_assets: list[str],
    *,
    mode: str = BAKE_MODE,
    manifest_path: Path = MANIFEST_PATH,
) -> Path:
    """Write deterministic bake_manifest.json."""
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "0.1.1",
        "bake_mode": mode,
        "ui_graphics_sha256": source_hash,
        "source_files": source_files,
        "baked_assets": sorted(baked_assets),
    }
    manifest_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest_path


def run_check() -> int:
    """Validate that ui_graphics/ matches bake_manifest.json (0 GPU/WebGL)."""
    source_hash, _ = compute_ui_graphics_hash()
    if not MANIFEST_PATH.is_file():
        print(
            f"FAIL: Missing {MANIFEST_PATH}. Run: python scripts/bake_ui_assets.py",
            file=sys.stderr,
        )
        return 1
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"FAIL: Corrupt bake_manifest.json: {exc}", file=sys.stderr)
        return 1

    recorded = str(manifest.get("ui_graphics_sha256", "")).strip()
    if recorded != source_hash:
        print(
            "FAIL: ui_graphics/ hash mismatch!\n"
            f"  recorded: {recorded}\n"
            f"  current:  {source_hash}\n"
            "Re-run: python scripts/bake_ui_assets.py",
            file=sys.stderr,
        )
        return 1

    print(f"OK: ui_graphics/ matches bake_manifest.json ({source_hash[:12]}...)")
    return 0


def run_export_vector_manifest() -> int:
    """Export vector SVG icons + fonts README + bake_manifest.json (stdlib only)."""
    source_hash, source_files = compute_ui_graphics_hash()
    ensure_fonts_readme()
    icons = export_svg_icons()
    write_manifest(source_hash, source_files, icons, mode=BAKE_MODE)
    print(
        f"OK: Exported {len(icons)} SVG icons and wrote {MANIFEST_PATH} "
        f"(mode={BAKE_MODE}, {source_hash[:12]}...)"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Alchemix UI vector SVG icon exporter and manifest checker"
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check",
        action="store_true",
        help="Validate ui_graphics/ hash against bake_manifest.json (no GPU/browser).",
    )
    group.add_argument(
        "--write-manifest-only",
        action="store_true",
        help="Export SVG icons, fonts README, and bake_manifest.json (default behavior).",
    )
    args = parser.parse_args()

    if args.check:
        return run_check()
    return run_export_vector_manifest()


if __name__ == "__main__":
    raise SystemExit(main())
