"""Unit tests for microlote F1.6: local build script, CI/CD workflows, and polish fixes."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_local  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TestBuildLocal(unittest.TestCase):
    """Verify Thin Bootstrapper exclusions, <80 MB gate, SHA256SUMS, and --install-local."""

    def test_collect_release_files_excludes_dev_only_paths(self) -> None:
        entries = build_local.collect_release_files(ROOT)
        rel_paths = [rel for _, rel in entries]
        self.assertGreater(len(rel_paths), 0)

        # Must include core production files.
        self.assertIn("pyproject.toml", rel_paths)
        self.assertIn("LICENSE", rel_paths)
        self.assertIn("THIRD_PARTY_LICENSES.md", rel_paths)
        self.assertIn("manifests/models_manifest.json", rel_paths)
        self.assertIn("launcher/detect_hardware.py", rel_paths)
        self.assertIn("scripts/build_local.py", rel_paths)

        # Must strictly exclude dev-only directories and bake script.
        forbidden_prefixes = (
            "ui_graphics/",
            "pruebas de diseño UI/",
            ".agents/",
            "tests/",
            ".git/",
            ".github/",
            "Research/",
            "dist/",
        )
        for rel in rel_paths:
            self.assertNotEqual(rel, "scripts/bake_ui_assets.py")
            self.assertFalse(
                rel.startswith("scripts/packaging/"), f"Packaging file included: {rel}"
            )
            for prefix in forbidden_prefixes:
                self.assertFalse(rel.startswith(prefix), f"Forbidden path included: {rel}")

    def test_build_release_archive_sha256_and_size_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dist"
            archive_path, sums_path = build_local.build_release_archive(
                repo_root=ROOT,
                output_dir=out_dir,
                archive_name="Alchemix-test.zip",
            )
            self.assertTrue(archive_path.is_file())
            self.assertTrue(sums_path.is_file())
            self.assertLess(archive_path.stat().st_size, build_local.MAX_ARTIFACT_BYTES)

            sums_text = sums_path.read_text(encoding="utf-8").strip()
            expected_line = f"{_sha256_file(archive_path)}  {archive_path.name}"
            self.assertEqual(sums_text, expected_line)

            with zipfile.ZipFile(archive_path, "r") as zf:
                names = zf.namelist()
                self.assertIn("pyproject.toml", names)
                self.assertIn("LICENSE", names)
                self.assertIn("THIRD_PARTY_LICENSES.md", names)
                self.assertNotIn("scripts/bake_ui_assets.py", names)
                self.assertFalse(any(n.startswith("ui_graphics/") for n in names))
                self.assertFalse(any(n.startswith("tests/") for n in names))

            # Exceeding max_bytes must fail and remove the oversized archive.
            with self.assertRaises(RuntimeError):
                build_local.build_release_archive(
                    repo_root=ROOT,
                    output_dir=out_dir,
                    archive_name="Alchemix-too-big.zip",
                    max_bytes=10,
                )
            self.assertFalse((out_dir / "Alchemix-too-big.zip").exists())

    def test_install_local_bundle_preserves_user_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_path = root / "bundle.zip"
            install_dir = root / "installed_app"

            # Pre-populate user state that MUST survive updates (ADR-009).
            (install_dir / "models" / "light").mkdir(parents=True)
            model_file = install_dir / "models" / "light" / "weights.ckpt"
            model_file.write_bytes(b"user-model-weights")
            config_file = install_dir / "config.json"
            config_file.write_text('{"language": "cat"}', encoding="utf-8")
            (install_dir / ".venv" / "bin").mkdir(parents=True)
            venv_file = install_dir / ".venv" / "bin" / "python"
            venv_file.write_bytes(b"user-venv-python")

            # Build archive attempting to overwrite preserved paths + normal app file.
            with zipfile.ZipFile(archive_path, "w") as zf:
                zf.writestr("src/alchemix/__init__.py", '__version__ = "0.1.0"\n')
                zf.writestr("models/light/weights.ckpt", b"should-not-overwrite")
                zf.writestr("config.json", '{"language": "en"}')
                zf.writestr(".venv/bin/python", b"should-not-overwrite")
                zf.writestr("ui_graphics/shaders/a.glsl", "excluded")

            build_local.install_local_bundle(archive_path, install_dir)

            self.assertTrue((install_dir / "src" / "alchemix" / "__init__.py").is_file())
            self.assertFalse((install_dir / "ui_graphics").exists())
            self.assertEqual(model_file.read_bytes(), b"user-model-weights")
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"language": "cat"}')
            self.assertEqual(venv_file.read_bytes(), b"user-venv-python")


class TestWorkflowsAndIntegrationPolish(unittest.TestCase):
    """Verify CI/Release GitHub Actions workflows and F1.6 integration fixes."""

    def test_ci_workflow_runs_required_gpuless_checks(self) -> None:
        ci_text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("if [ -f .agents/hooks/check_versions.py ]", ci_text)
        self.assertIn("check_versions.py", ci_text)
        self.assertIn("bake_ui_assets.py --check", ci_text)
        self.assertIn("ruff check", ci_text)
        self.assertIn("ruff format --check", ci_text)
        self.assertIn("mypy", ci_text)
        self.assertIn("uv run --no-sync pytest tests/ -v", ci_text)
        self.assertIn("npm --prefix frontend ci", ci_text)
        self.assertIn("npm --prefix frontend run build", ci_text)
        # Must NOT run Playwright/WebGL baking or install playwright/pillow/pyinstaller in CI.
        ci_lower = ci_text.lower()
        self.assertNotIn("playwright install", ci_lower)
        for forbidden in ("playwright", "pillow", "pyinstaller"):
            self.assertNotIn(forbidden, ci_lower)

    def test_bake_harness_removed_from_repo_and_manifest(self) -> None:
        self.assertFalse((ROOT / "ui_graphics" / "bake_harness.html").exists())
        manifest_path = ROOT / "frontend" / "public" / "assets" / "ui" / "bake_manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertNotIn("bake_harness.html", manifest.get("source_files", []))
        self.assertNotIn("bake_harness.html", manifest.get("baked_assets", []))

    def test_release_workflow_matrix_and_artifacts(self) -> None:
        rel_text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        for runner in ("windows-latest", "ubuntu-latest", "macos-15"):
            self.assertIn(runner, rel_text)
        self.assertIn("uv sync --only-group packaging --frozen", rel_text)
        self.assertIn(
            "--no-default-groups --only-group packaging --frozen"
            " python scripts/build_local.py --format native --uv-binary",
            rel_text,
        )
        for pattern in (
            "Alchemix-*.exe",
            "Alchemix-*.AppImage",
            "Alchemix-*.dmg",
            "SHA256SUMS.txt",
        ):
            self.assertIn(pattern, rel_text)
        self.assertIn(
            "sha256sum Alchemix-*.exe Alchemix-*.AppImage Alchemix-*.dmg > SHA256SUMS.txt",
            rel_text,
        )
        self.assertIn("shell: pwsh", rel_text)
        self.assertIn("(Get-Command uv).Source", rel_text)
        self.assertIn("shell: bash", rel_text)
        self.assertIn("command -v uv", rel_text)
        self.assertIn("id: release_meta", rel_text)
        self.assertIn(
            "prerelease: ${{ steps.release_meta.outputs.prerelease == 'true' }}", rel_text
        )
        self.assertNotIn("playwright install", rel_text.lower())

    def test_packaging_files_and_nsis_safety(self) -> None:
        packaging_dir = ROOT / "scripts" / "packaging"
        for rel in (
            "alchemix.spec",
            "windows/alchemix.nsi",
            "linux/alchemix.desktop",
            "linux/AppRun",
        ):
            self.assertTrue((packaging_dir / rel).is_file(), f"Missing packaging file: {rel}")

        nsi_text = (packaging_dir / "windows" / "alchemix.nsi").read_text(encoding="utf-8")
        self.assertNotIn("MUI_PAGE_DIRECTORY", nsi_text)
        self.assertNotIn('RMDir /r "$INSTDIR"', nsi_text)

    def test_detect_native_artifact_name_and_resolve_uv_binary(self) -> None:
        with (
            mock.patch.object(build_local.platform, "system", return_value="Windows"),
            mock.patch.object(build_local.platform, "machine", return_value="AMD64"),
        ):
            self.assertEqual(build_local.detect_native_artifact_name(), "Alchemix-x64-windows.exe")
        with (
            mock.patch.object(build_local.platform, "system", return_value="Linux"),
            mock.patch.object(build_local.platform, "machine", return_value="x86_64"),
        ):
            self.assertEqual(
                build_local.detect_native_artifact_name(), "Alchemix-x86_64-linux.AppImage"
            )
        with (
            mock.patch.object(build_local.platform, "system", return_value="Darwin"),
            mock.patch.object(build_local.platform, "machine", return_value="arm64"),
        ):
            self.assertEqual(build_local.detect_native_artifact_name(), "Alchemix-arm64-macos.dmg")

        with tempfile.TemporaryDirectory() as tmp:
            fake_uv = Path(tmp) / "uv.exe"
            fake_uv.write_bytes(b"uv")
            self.assertEqual(build_local.resolve_uv_binary(fake_uv), fake_uv.resolve())
            with self.assertRaises(FileNotFoundError):
                build_local.resolve_uv_binary(Path(tmp) / "missing-uv.exe")

        with (
            mock.patch.object(build_local.shutil, "which", return_value=None),
            self.assertRaises(FileNotFoundError),
        ):
            build_local.resolve_uv_binary(None)

    def test_integration_polish_models_dir_and_peaks_points(self) -> None:
        routes_sys = (ROOT / "src" / "alchemix" / "api" / "routes_system.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('payload["models_dir"] = str(state.models_dir)', routes_sys)

        api_client = (ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
        self.assertIn("raw.points ?? raw.peaks ?? []", api_client)


if __name__ == "__main__":
    unittest.main()
