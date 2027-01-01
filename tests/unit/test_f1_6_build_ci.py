"""Unit tests for microlote F1.6: local build script, CI/CD workflows, and polish fixes."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zipfile
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_local  # noqa: E402


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_release_workflow() -> tuple[str, dict[str, Any] | None]:
    rel_text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore[import-untyped]
    except ImportError:
        return rel_text, None
    parsed = yaml.safe_load(rel_text)
    assert isinstance(parsed, dict)
    return rel_text, parsed


def _iter_workflow_run_blocks(rel_text: str, workflow: dict[str, Any] | None) -> list[str]:
    if workflow is not None:
        blocks: list[str] = []
        jobs = workflow.get("jobs", {})
        if isinstance(jobs, dict):
            for job in jobs.values():
                if not isinstance(job, dict):
                    continue
                for step in job.get("steps", []):
                    if isinstance(step, dict) and isinstance(step.get("run"), str):
                        blocks.append(step["run"])
        return blocks

    blocks = []
    lines = rel_text.splitlines()
    idx = 0
    while idx < len(lines):
        match = re.match(r"^(\s*)run:\s*\|\s*$", lines[idx])
        if not match:
            single = re.match(r"^\s*run:\s*(.+)$", lines[idx])
            if single:
                blocks.append(single.group(1))
            idx += 1
            continue
        base_indent = len(match.group(1))
        idx += 1
        block_lines: list[str] = []
        while idx < len(lines):
            line = lines[idx]
            if line.strip() and (len(line) - len(line.lstrip(" "))) <= base_indent:
                break
            block_lines.append(line)
            idx += 1
        blocks.append(textwrap.dedent("\n".join(block_lines)))
    return blocks


def _extract_embedded_python_script(rel_text: str, marker: str) -> str:
    _, workflow = _load_release_workflow()
    for block in _iter_workflow_run_blocks(rel_text, workflow):
        if marker not in block:
            continue
        match = re.search(
            r"python3?\s+-\s+<<'PY'\n(.*?)\nPY(?:\n|$)",
            block,
            flags=re.DOTALL,
        )
        if match is not None:
            return textwrap.dedent(match.group(1))
    raise AssertionError(f"Could not extract embedded Python script for marker: {marker!r}")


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
        self.assertIn("src/alchemix/platform/hardware.py", rel_paths)
        self.assertIn("src/alchemix/platform/logging_base.py", rel_paths)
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
        rel_text, workflow = _load_release_workflow()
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
        self.assertIn("shopt -s nullglob", rel_text)
        self.assertIn('if [ "${#files[@]}" -eq 0 ]; then', rel_text)
        self.assertIn('sha256sum -- "${files[@]}" > SHA256SUMS.txt', rel_text)
        self.assertIn("shell: pwsh", rel_text)
        self.assertIn("(Get-Command uv).Source", rel_text)
        self.assertIn("shell: bash", rel_text)
        self.assertIn("command -v uv", rel_text)
        self.assertIn("id: release_meta", rel_text)
        self.assertIn(
            "prerelease: ${{ steps.release_meta.outputs.prerelease == 'true' }}", rel_text
        )
        self.assertNotIn("playwright install", rel_text.lower())

        # Least-privilege permissions, workflow_dispatch inputs, and job gating.
        if workflow is not None:
            self.assertEqual(workflow.get("permissions"), {"contents": "read"})
            triggers = workflow.get("on") or workflow.get(True)
            self.assertIsInstance(triggers, dict)
            dispatch_inputs = triggers["workflow_dispatch"]["inputs"]
            self.assertEqual(dispatch_inputs["branch"]["type"], "string")
            self.assertEqual(dispatch_inputs["branch"]["default"], "")
            for platform_input in ("windows", "linux", "macos"):
                self.assertEqual(dispatch_inputs[platform_input]["type"], "boolean")
                self.assertIs(dispatch_inputs[platform_input]["default"], True)

            jobs = workflow["jobs"]
            self.assertIn("prepare", jobs)
            build_job = jobs["build"]
            self.assertEqual(build_job["needs"], "prepare")
            self.assertEqual(
                build_job["strategy"]["matrix"], "${{ fromJson(needs.prepare.outputs.matrix) }}"
            )
            checkout_step = build_job["steps"][0]
            self.assertEqual(
                checkout_step["with"]["ref"], "${{ needs.prepare.outputs.checkout_ref }}"
            )
            rename_steps = [
                step for step in build_job["steps"] if "Append branch slug" in step.get("name", "")
            ]
            self.assertEqual(len(rename_steps), 1)
            self.assertEqual(rename_steps[0]["if"], "needs.prepare.outputs.is_dispatch == 'true'")
            upload_steps = [
                step
                for step in build_job["steps"]
                if step.get("uses") == "actions/upload-artifact@v4"
            ]
            self.assertEqual(len(upload_steps), 1)
            self.assertEqual(
                upload_steps[0]["with"]["name"],
                "alchemix-${{ matrix.target }}${{ needs.prepare.outputs.artifact_suffix }}",
            )

            publish_job = jobs["publish"]
            self.assertEqual(publish_job["if"], "github.event_name == 'push'")
            self.assertEqual(publish_job["permissions"], {"contents": "write"})
        else:
            self.assertIn("workflow_dispatch:", rel_text)
            self.assertIn("permissions:\n  contents: read", rel_text)
            self.assertIn("prepare:", rel_text)
            self.assertIn("needs: prepare", rel_text)
            self.assertIn("matrix: ${{ fromJson(needs.prepare.outputs.matrix) }}", rel_text)
            self.assertIn("ref: ${{ needs.prepare.outputs.checkout_ref }}", rel_text)
            self.assertIn("if: github.event_name == 'push'", rel_text)
            self.assertIn("contents: write", rel_text)
            self.assertIn(
                "name: alchemix-${{ matrix.target }}${{ needs.prepare.outputs.artifact_suffix }}",
                rel_text,
            )
            self.assertIn("if: needs.prepare.outputs.is_dispatch == 'true'", rel_text)

        # Ensure untrusted inputs/refs are never interpolated directly inside run: scripts.
        run_blocks = _iter_workflow_run_blocks(rel_text, workflow)
        self.assertGreater(len(run_blocks), 0)
        for block in run_blocks:
            self.assertIsNone(
                re.search(r"\$\{\{\s*(?:inputs\.|github\.ref)", block),
                f"Unsafe expression found inside run block:\n{block}",
            )

    def _run_prepare_script(
        self,
        tmp_dir: Path,
        *,
        event_name: str,
        github_ref: str = "refs/heads/main",
        github_ref_name: str = "main",
        branch: str = "",
        windows: str = "true",
        linux: str = "true",
        macos: str = "true",
    ) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        rel_text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        script = _extract_embedded_python_script(rel_text, "GITHUB_OUTPUT")
        output_file = tmp_dir / "github_output.txt"
        output_file.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "EVENT_NAME": event_name,
                "GITHUB_REF": github_ref,
                "GITHUB_REF_NAME": github_ref_name,
                "INPUT_BRANCH": branch,
                "INPUT_WINDOWS": windows,
                "INPUT_LINUX": linux,
                "INPUT_MACOS": macos,
                "GITHUB_OUTPUT": str(output_file),
            }
        )
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=tmp_dir,
            env=env,
            capture_output=True,
            text=True,
        )
        outputs: dict[str, str] = {}
        for line in output_file.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                outputs[key] = value
        return proc, outputs

    def test_release_prepare_and_rename_scripts(self) -> None:
        rel_text = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        rename_script = _extract_embedded_python_script(rel_text, "BRANCH_SLUG")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. workflow_dispatch with branch override + Windows only.
            case1 = root / "case1"
            case1.mkdir()
            proc, outputs = self._run_prepare_script(
                case1,
                event_name="workflow_dispatch",
                branch="fix/v0.1.0-alpha-prod",
                windows="true",
                linux="false",
                macos="false",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(outputs["is_dispatch"], "true")
            self.assertEqual(outputs["checkout_ref"], "fix/v0.1.0-alpha-prod")
            self.assertEqual(outputs["branch_slug"], "fix-v0.1.0-alpha-prod")
            self.assertEqual(outputs["artifact_suffix"], "-fix-v0.1.0-alpha-prod")
            self.assertEqual(
                json.loads(outputs["matrix"]),
                {"include": [{"os": "windows-latest", "target": "x64-windows"}]},
            )

            # 2. push tag event: 3 OS matrix and empty branch_slug / artifact_suffix.
            case2 = root / "case2"
            case2.mkdir()
            proc, outputs = self._run_prepare_script(
                case2,
                event_name="push",
                github_ref="refs/tags/v0.1.0",
                github_ref_name="v0.1.0",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(outputs["is_dispatch"], "false")
            self.assertEqual(outputs["checkout_ref"], "refs/tags/v0.1.0")
            self.assertEqual(outputs["branch_slug"], "")
            self.assertEqual(outputs["artifact_suffix"], "")
            self.assertEqual(
                json.loads(outputs["matrix"]),
                {
                    "include": [
                        {"os": "windows-latest", "target": "x64-windows"},
                        {"os": "ubuntu-latest", "target": "x86_64-linux"},
                        {"os": "macos-15", "target": "arm64-macos"},
                    ]
                },
            )

            # 3. Branch literally named "windows" still gets suffixed and checksummed.
            case3 = root / "case3"
            dist_dir = case3 / "dist"
            dist_dir.mkdir(parents=True)
            proc, outputs = self._run_prepare_script(
                case3,
                event_name="workflow_dispatch",
                branch="windows",
                windows="true",
                linux="false",
                macos="false",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(outputs["branch_slug"], "windows")
            self.assertEqual(outputs["artifact_suffix"], "-windows")

            orig_exe = dist_dir / "Alchemix-x64-windows.exe"
            orig_exe.write_bytes(b"fake-bootstrapper-binary")
            rename_env = os.environ.copy()
            rename_env["BRANCH_SLUG"] = outputs["branch_slug"]
            rename_proc = subprocess.run(
                [sys.executable, "-c", rename_script],
                cwd=case3,
                env=rename_env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(rename_proc.returncode, 0, rename_proc.stderr)
            suffixed_exe = dist_dir / "Alchemix-x64-windows-windows.exe"
            self.assertFalse(orig_exe.exists())
            self.assertTrue(suffixed_exe.is_file())
            sums_text = (dist_dir / "SHA256SUMS.txt").read_text(encoding="utf-8").strip()
            self.assertEqual(sums_text, f"{_sha256_file(suffixed_exe)}  {suffixed_exe.name}")

            # 4. All-false platforms and invalid git refs fail fast.
            case4 = root / "case4"
            case4.mkdir()
            proc, _ = self._run_prepare_script(
                case4,
                event_name="workflow_dispatch",
                windows="false",
                linux="false",
                macos="false",
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Select at least one platform", proc.stderr)

            for bad_ref in ("-bad-flag", "fix..bad", "feat@{1}", "@", "bad branch"):
                proc, _ = self._run_prepare_script(
                    case4,
                    event_name="workflow_dispatch",
                    branch=bad_ref,
                )
                self.assertNotEqual(proc.returncode, 0, f"Expected failure for {bad_ref!r}")

            # 5. Long branch (>80 chars) truncates cleanly to <=80 chars with hash suffix.
            case5 = root / "case5"
            case5.mkdir()
            long_branch = "feature/" + ("a" * 100)
            proc, outputs = self._run_prepare_script(
                case5,
                event_name="workflow_dispatch",
                branch=long_branch,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            slug = outputs["branch_slug"]
            expected_hash = hashlib.sha256(long_branch.encode("utf-8")).hexdigest()[:6]
            self.assertLessEqual(len(slug), 80)
            self.assertTrue(slug.endswith(f"-{expected_hash}"))
            self.assertEqual(outputs["artifact_suffix"], f"-{slug}")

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
