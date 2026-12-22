"""Unit tests for offline-first local model resolution in PyTorchBackend (E06.2 / B01)."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

# Ensure src/ is importable when running via bare `python -m unittest`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_SRC_DIR = _REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from alchemix.engines.base import ModelSpec  # noqa: E402
from alchemix.engines.pytorch_backend import (  # noqa: E402
    PyTorchBackend,
    _is_safe_yaml_filename,
    _resolve_local_mdxc_yaml,
)

_MANIFEST_PATH = _REPO_ROOT / "manifests" / "models_manifest.json"


def _load_manifest_models() -> dict[str, dict[str, object]]:
    data = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in data["models"]}


def _make_model_spec(model_id: str, local_path: Path, entry: dict[str, object]) -> ModelSpec:
    return ModelSpec(
        model_id=model_id,
        local_path=local_path,
        engine_preference=tuple(entry["engines"]),  # type: ignore[arg-type]
        sample_rate=int(entry["sample_rate"]),  # type: ignore[arg-type]
        stems=tuple(entry["stems"]),  # type: ignore[arg-type]
    )


def _make_stub_modules(
    super_download_calls: list[str],
    super_hash_calls: list[str],
) -> dict[str, types.ModuleType]:
    """Create minimal torch and audio_separator stubs for bare Python unittest runs."""
    torch_mod = types.ModuleType("torch")
    torch_mod.set_num_threads = lambda _n: None  # type: ignore[attr-defined]

    class _FakeCuda:
        @staticmethod
        def is_available() -> bool:
            return False

        @staticmethod
        def empty_cache() -> None:
            return None

    torch_mod.cuda = _FakeCuda  # type: ignore[attr-defined]

    class _FakeSeparator:
        def __init__(self, model_file_dir: str, **_kwargs: object) -> None:
            self.model_file_dir = model_file_dir
            self.loaded_model_filename: str | None = None

        def load_model(self, model_filename: str) -> None:
            self.loaded_model_filename = model_filename

        def download_model_files(
            self, model_filename: str
        ) -> tuple[str, str, str, str, str | None]:
            super_download_calls.append(model_filename)
            return (
                model_filename,
                "FALLBACK",
                f"fallback: {model_filename}",
                f"remote/{model_filename}",
                "fallback.yaml",
            )

        def load_model_data_using_hash(self, model_path: str) -> dict[str, object]:
            super_hash_calls.append(model_path)
            return {"source": "super_hash_fallback", "path": model_path}

    audio_sep_pkg = types.ModuleType("audio_separator")
    audio_sep_mod = types.ModuleType("audio_separator.separator")
    audio_sep_mod.Separator = _FakeSeparator  # type: ignore[attr-defined]
    audio_sep_pkg.separator = audio_sep_mod  # type: ignore[attr-defined]

    return {
        "torch": torch_mod,
        "audio_separator": audio_sep_pkg,
        "audio_separator.separator": audio_sep_mod,
    }


def _primary_filename(entry: dict[str, object]) -> str:
    sources = entry["sources"]
    assert isinstance(sources, list) and sources
    raw_name = str(sources[0]["filename"])
    return Path(raw_name).name


class TestPyTorchModelResolution(unittest.TestCase):
    """Verify offline-first resolution for all 7 manifest models and edge cases."""

    def setUp(self) -> None:
        self.manifest_models = _load_manifest_models()
        self.assertEqual(len(self.manifest_models), 7)
        self.super_download_calls: list[str] = []
        self.super_hash_calls: list[str] = []
        self.stub_modules = _make_stub_modules(
            self.super_download_calls, self.super_hash_calls
        )

    def _instantiate_separator(self, spec: ModelSpec) -> object:
        backend = PyTorchBackend(device="cpu")
        with mock.patch.dict(sys.modules, self.stub_modules):
            backend.load_model(spec)
        self.assertIsNotNone(backend._separator)
        return backend._separator

    def test_all_demucs_th_models_resolve_offline(self) -> None:
        expected_th = {
            "htdemucs_v4": "htdemucs.th",
            "htdemucs_6s": "htdemucs_6s.th",
        }
        for model_id, filename in expected_th.items():
            with self.subTest(model_id=model_id):
                self.super_download_calls.clear()
                self.super_hash_calls.clear()
                entry = self.manifest_models[model_id]
                self.assertEqual(_primary_filename(entry), filename)
                self.assertEqual(entry["format"], "th")

                with tempfile.TemporaryDirectory() as tmp:
                    model_dir = Path(tmp)
                    local_path = model_dir / filename
                    local_path.write_bytes(b"fake-demucs-checkpoint")
                    spec = _make_model_spec(model_id, local_path, entry)

                    sep = self._instantiate_separator(spec)
                    with mock.patch.dict(sys.modules, self.stub_modules):
                        result = sep.download_model_files(filename)  # type: ignore[attr-defined]
                        hash_data = sep.load_model_data_using_hash(str(local_path))  # type: ignore[attr-defined]

                    expected_stem = local_path.stem
                    self.assertEqual(
                        result,
                        (
                            filename,
                            "Demucs",
                            f"Demucs (local): {expected_stem}",
                            str(local_path),
                            None,
                        ),
                    )
                    self.assertEqual(hash_data, {"models": [expected_stem]})
                    self.assertEqual(self.super_download_calls, [])
                    self.assertEqual(self.super_hash_calls, [])

    def test_all_ckpt_models_resolve_via_download_checks_catalog(self) -> None:
        ckpt_ids = [
            "mdx23c_instvoc_hq",
            "mel_band_roformer_vocals",
            "mel_band_roformer_inst",
            "bs_roformer_viperx_1297",
            "bs_roformer_sw_6s",
        ]
        for model_id in ckpt_ids:
            with self.subTest(model_id=model_id):
                self.super_download_calls.clear()
                entry = self.manifest_models[model_id]
                self.assertEqual(entry["format"], "ckpt")
                filename = _primary_filename(entry)
                catalog_yaml = f"{model_id}_catalog.yaml"

                with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as cwd_tmp:
                    model_dir = Path(tmp)
                    local_path = model_dir / filename
                    local_path.write_bytes(b"fake-ckpt")
                    expected_yaml = model_dir / catalog_yaml
                    expected_yaml.write_text("model: test\n", encoding="utf-8")

                    # Decoy same-named YAML in CWD to verify absolute resolution prevents shadowing.
                    cwd_decoy = Path(cwd_tmp) / catalog_yaml
                    cwd_decoy.write_text("model: decoy\n", encoding="utf-8")

                    section = (
                        "mdx23c_download_list"
                        if "mdx23c" in model_id
                        else "roformer_download_list"
                    )
                    catalog = {section: {model_id: {filename: catalog_yaml}}}
                    (model_dir / "download_checks.json").write_text(
                        json.dumps(catalog), encoding="utf-8"
                    )

                    spec = _make_model_spec(model_id, local_path, entry)
                    sep = self._instantiate_separator(spec)

                    with mock.patch("os.getcwd", return_value=cwd_tmp), mock.patch.dict(
                        sys.modules, self.stub_modules
                    ):
                        result = sep.download_model_files(filename)  # type: ignore[attr-defined]

                    resolved_yaml = str(expected_yaml.resolve())
                    self.assertEqual(
                        result,
                        (
                            filename,
                            "MDXC",
                            f"MDXC (local): {local_path.stem}",
                            str(local_path),
                            resolved_yaml,
                        ),
                    )
                    self.assertTrue(Path(result[4]).is_absolute())
                    self.assertTrue(Path(result[4]).is_relative_to(model_dir.resolve()))
                    self.assertEqual(self.super_download_calls, [])

    def test_all_ckpt_models_resolve_via_sibling_yaml(self) -> None:
        ckpt_ids = [
            "mdx23c_instvoc_hq",
            "mel_band_roformer_vocals",
            "mel_band_roformer_inst",
            "bs_roformer_viperx_1297",
            "bs_roformer_sw_6s",
        ]
        for model_id in ckpt_ids:
            with self.subTest(model_id=model_id):
                self.super_download_calls.clear()
                entry = self.manifest_models[model_id]
                filename = _primary_filename(entry)

                with tempfile.TemporaryDirectory() as tmp:
                    model_dir = Path(tmp)
                    local_path = model_dir / filename
                    local_path.write_bytes(b"fake-ckpt")
                    sibling_yaml = model_dir / f"{local_path.stem}.yaml"
                    sibling_yaml.write_text("model: sibling\n", encoding="utf-8")

                    spec = _make_model_spec(model_id, local_path, entry)
                    sep = self._instantiate_separator(spec)

                    with mock.patch.dict(sys.modules, self.stub_modules):
                        result = sep.download_model_files(filename)  # type: ignore[attr-defined]

                    expected_yaml = str(sibling_yaml.resolve())
                    self.assertEqual(
                        result,
                        (
                            filename,
                            "MDXC",
                            f"MDXC (local): {local_path.stem}",
                            str(local_path),
                            expected_yaml,
                        ),
                    )
                    self.assertTrue(Path(result[4]).is_absolute())
                    self.assertEqual(self.super_download_calls, [])

    def test_all_ckpt_models_fallback_when_yaml_absent(self) -> None:
        ckpt_ids = [
            "mdx23c_instvoc_hq",
            "mel_band_roformer_vocals",
            "mel_band_roformer_inst",
            "bs_roformer_viperx_1297",
            "bs_roformer_sw_6s",
        ]
        for model_id in ckpt_ids:
            with self.subTest(model_id=model_id):
                self.super_download_calls.clear()
                entry = self.manifest_models[model_id]
                filename = _primary_filename(entry)

                with tempfile.TemporaryDirectory() as tmp:
                    model_dir = Path(tmp)
                    local_path = model_dir / filename
                    local_path.write_bytes(b"fake-ckpt")

                    spec = _make_model_spec(model_id, local_path, entry)
                    sep = self._instantiate_separator(spec)

                    with mock.patch.dict(sys.modules, self.stub_modules):
                        result = sep.download_model_files(filename)  # type: ignore[attr-defined]

                    self.assertEqual(self.super_download_calls, [filename])
                    self.assertEqual(result[1], "FALLBACK")

    def test_is_safe_yaml_filename_rejects_unsafe_paths(self) -> None:
        unsafe_values = [
            "../../evil.yaml",
            r"..\..\evil.yaml",
            "/etc/foo.yaml",
            r"C:\evil.yaml",
            "C:evil.yaml",
            "sub/foo.yaml",
            r"sub\foo.yaml",
            "../model.yaml",
            "model.txt",
            "",
        ]
        for value in unsafe_values:
            with self.subTest(value=value):
                self.assertFalse(_is_safe_yaml_filename(value))

        self.assertTrue(_is_safe_yaml_filename("model.yaml"))
        self.assertTrue(_is_safe_yaml_filename("MDX23C-8KFFT-InstVoc_HQ.yaml"))

    def test_resolve_local_mdxc_yaml_rejects_tampered_download_checks(self) -> None:
        tampered_entries = [
            "../../evil.yaml",
            r"..\..\evil.yaml",
            "/etc/foo.yaml",
            r"C:\evil.yaml",
            "C:evil.yaml",
            "sub/foo.yaml",
            r"sub\foo.yaml",
            "../evil.yaml",
            "evil.txt",
            "",
        ]
        with tempfile.TemporaryDirectory() as root:
            root_path = Path(root)
            (root_path / "evil.yaml").write_text("evil: true\n", encoding="utf-8")
            model_dir = root_path / "models"
            model_dir.mkdir()
            (model_dir / "sub").mkdir()
            (model_dir / "sub" / "foo.yaml").write_text("sub: true\n", encoding="utf-8")
            model_filename = "sample_model.ckpt"
            (model_dir / model_filename).write_bytes(b"fake")

            for bad_yaml in tampered_entries:
                with self.subTest(bad_yaml=bad_yaml):
                    catalog = {
                        "roformer_download_list": {
                            "Tampered": {model_filename: bad_yaml}
                        }
                    }
                    (model_dir / "download_checks.json").write_text(
                        json.dumps(catalog), encoding="utf-8"
                    )
                    with mock.patch.dict(sys.modules, self.stub_modules):
                        resolved = _resolve_local_mdxc_yaml(model_dir, model_filename)
                    self.assertIsNone(resolved)

    def test_malformed_download_checks_json_falls_back_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            model_dir = Path(tmp)
            model_filename = "mel_band_roformer_vocals_becruily.ckpt"
            (model_dir / model_filename).write_bytes(b"fake")
            (model_dir / "download_checks.json").write_text(
                "{invalid json!!!", encoding="utf-8"
            )

            # Without sibling YAML -> returns None without raising.
            with mock.patch.dict(sys.modules, self.stub_modules):
                self.assertIsNone(_resolve_local_mdxc_yaml(model_dir, model_filename))

            # With sibling YAML -> falls back to resolved sibling path.
            sibling_yaml = model_dir / f"{Path(model_filename).stem}.yaml"
            sibling_yaml.write_text("model: sibling\n", encoding="utf-8")
            with mock.patch.dict(sys.modules, self.stub_modules):
                self.assertEqual(
                    _resolve_local_mdxc_yaml(model_dir, model_filename),
                    str(sibling_yaml.resolve()),
                )

    def test_missing_local_file_falls_back_to_super(self) -> None:
        entry = self.manifest_models["htdemucs_v4"]
        filename = _primary_filename(entry)

        with tempfile.TemporaryDirectory() as tmp:
            model_dir = Path(tmp)
            local_path = model_dir / filename
            local_path.write_bytes(b"exists-during-load")
            spec = _make_model_spec("htdemucs_v4", local_path, entry)
            sep = self._instantiate_separator(spec)

            # Remove checkpoint before download_model_files() is invoked.
            local_path.unlink()
            with mock.patch.dict(sys.modules, self.stub_modules):
                result = sep.download_model_files(filename)  # type: ignore[attr-defined]

            self.assertEqual(self.super_download_calls, [filename])
            self.assertEqual(result[1], "FALLBACK")


if __name__ == "__main__":
    unittest.main()
