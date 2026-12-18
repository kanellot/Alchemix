"""Build-time UI asset baker and deterministic hash checker (ADR-011, SPEC-TECH §6.4).

Modes:
  python scripts/bake_ui_assets.py --check
      Pure stdlib (< 0.1 s, 0 GPU/WebGL/browser). Verifies ui_graphics/ SHA-256
      matches frontend/public/assets/ui/bake_manifest.json.
  python scripts/bake_ui_assets.py --write-manifest-only
      Pure stdlib. Exports SVG icons from ui_graphics/svg_generators/icons.js
      into frontend/public/assets/ui/icons/, writes fonts README, and updates
      frontend/public/assets/ui/bake_manifest.json.
  python scripts/bake_ui_assets.py
      Full bake via Playwright Chromium against ui_graphics/bake_harness.html.
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import io
import json
import re
import sys
import threading
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
UI_GRAPHICS_DIR = REPO_ROOT / "ui_graphics"
OUTPUT_UI_DIR = REPO_ROOT / "frontend" / "public" / "assets" / "ui"
OUTPUT_ICONS_DIR = OUTPUT_UI_DIR / "icons"
OUTPUT_FONTS_DIR = REPO_ROOT / "frontend" / "public" / "fonts"
MANIFEST_PATH = OUTPUT_UI_DIR / "bake_manifest.json"
ICONS_JS_PATH = UI_GRAPHICS_DIR / "svg_generators" / "icons.js"

FONTS_README = """# Local Offline Fonts (SIL OFL 1.1)

Place the following self-hosted `.woff2` font files in this directory so the
Alchemix desktop app runs 100% offline without external font requests:

- `UncialAntiqua-Regular.woff2` (Uncial Antiqua — SIL OFL 1.1)
- `Almendra-Regular.woff2` (Almendra Regular — SIL OFL 1.1)
- `Almendra-Bold.woff2` (Almendra Bold — SIL OFL 1.1)
- `Almendra-Italic.woff2` (Almendra Italic — SIL OFL 1.1)
"""

_ICON_ENTRY_RE = re.compile(
    r'(?:"([a-zA-Z0-9_-]+)"|([a-zA-Z0-9_-]+))\s*:\s*`(<svg[\s\S]*?</svg>)`'
)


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
        digest.update(file_path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest(), rel_paths


def export_svg_icons(
    icons_js: Path = ICONS_JS_PATH,
    icons_dir: Path = OUTPUT_ICONS_DIR,
) -> list[str]:
    """Extract static SVG icons from icons.js and write them into icons_dir."""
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
        base_dir = icons_dir.parent
        exported.append(out_path.relative_to(base_dir).as_posix())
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
    mode: str,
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


def run_write_manifest_only() -> int:
    """Export SVG icons + fonts README + bake_manifest.json using stdlib only."""
    source_hash, source_files = compute_ui_graphics_hash()
    ensure_fonts_readme()
    icons = export_svg_icons()
    write_manifest(source_hash, source_files, icons, mode="manifest_and_icons")
    print(f"OK: Exported {len(icons)} icons and wrote {MANIFEST_PATH} ({source_hash[:12]}...)")
    return 0


def run_full_bake() -> int:
    """Capture raster/9-slice/marble assets via Playwright Chromium."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "ERROR: playwright is required for full WebGL baking. "
            "Install dev dependencies or run with --write-manifest-only.",
            file=sys.stderr,
        )
        return 1

    source_hash, source_files = compute_ui_graphics_hash()
    ensure_fonts_readme()
    baked_assets = export_svg_icons()

    harness_path = UI_GRAPHICS_DIR / "bake_harness.html"
    if not harness_path.is_file():
        print(f"ERROR: Missing bake harness: {harness_path}", file=sys.stderr)
        return 1

    OUTPUT_UI_DIR.mkdir(parents=True, exist_ok=True)
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
        directory=str(UI_GRAPHICS_DIR),
    )
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    server_thread.start()
    harness_url = f"http://127.0.0.1:{port}/bake_harness.html"

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 1280, "height": 900},
                device_scale_factor=2,
            )
            page = context.new_page()
            page.goto(harness_url, wait_until="networkidle")
            asset_names: list[str] = page.evaluate("window.__ALCHEMIX_BAKE__.renderAll()")
            for name in asset_names:
                locator = page.locator(f'[data-asset="{name}"]')
                filename = name if Path(name).suffix else f"{name}.png"
                out_path = OUTPUT_UI_DIR / filename
                if out_path.suffix.lower() == ".webp":
                    from PIL import Image, ImageChops, ImageDraw

                    png_bytes = locator.screenshot(omit_background=True)
                    with Image.open(io.BytesIO(png_bytes)) as img:
                        out_img = img
                        if filename == "stone_bg_tile.webp":
                            rgba = img.convert("RGBA")
                            w, h = rgba.size
                            shifted = ImageChops.offset(rgba, w // 2, h // 2)
                            mask = Image.new("L", (w, h), 0)
                            draw = ImageDraw.Draw(mask)
                            margin_x = w // 6
                            margin_y = h // 6
                            for i in range(margin_x):
                                alpha = int(255 * (i / max(1, margin_x)))
                                draw.rectangle(
                                    [i, i, w - 1 - i, h - 1 - i],
                                    outline=alpha,
                                )
                            draw.rectangle(
                                [margin_x, margin_y, w - 1 - margin_x, h - 1 - margin_y],
                                fill=255,
                            )
                            out_img = Image.composite(rgba, shifted, mask)
                        out_img.save(out_path, format="WEBP", quality=92)
                else:
                    locator.screenshot(path=str(out_path), omit_background=True)
                baked_assets.append(out_path.relative_to(OUTPUT_UI_DIR).as_posix())
            context.close()
            browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()
        server_thread.join(timeout=2.0)

    write_manifest(source_hash, source_files, baked_assets, mode="full_playwright_bake")
    print(
        f"OK: Baked {len(baked_assets)} assets into {OUTPUT_UI_DIR} "
        f"({source_hash[:12]}...)"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Alchemix build-time UI asset baker")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--check",
        action="store_true",
        help="Validate ui_graphics/ hash against bake_manifest.json (no GPU/browser).",
    )
    group.add_argument(
        "--write-manifest-only",
        action="store_true",
        help="Export SVG icons, fonts README, and bake_manifest.json without Chromium.",
    )
    args = parser.parse_args()

    if args.check:
        return run_check()
    if args.write_manifest_only:
        return run_write_manifest_only()
    return run_full_bake()


if __name__ == "__main__":
    raise SystemExit(main())
