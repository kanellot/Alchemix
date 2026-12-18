"""Integration tests verifying manifests/models_manifest.json is production-ready."""

from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.installer.manifest import load_manifest  # noqa: E402

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class TestModelsManifestProductionReady(unittest.TestCase):
    """Ensure manifests/models_manifest.json contains real verified entries."""

    def test_no_placeholders_and_verified_sources(self) -> None:
        manifest = load_manifest()
        self.assertGreaterEqual(len(manifest.models), 7)
        for model in manifest.models.values():
            self.assertEqual(model.license, "MIT")
            self.assertFalse(model.gated)
            self.assertGreater(model.size_bytes, 0)
            self.assertRegex(
                model.sha256,
                SHA256_RE,
                f"Model {model.id} sha256 is not a real 64-hex digest",
            )
            self.assertGreaterEqual(
                len(model.sources),
                2,
                f"Model {model.id} should provide a primary source and a mirror",
            )
            for source in model.sources:
                if source.repo_id is not None:
                    self.assertNotIn("public-mirror", source.repo_id)
                if source.url is not None:
                    self.assertTrue(source.url.startswith("https://"))
            # primary_filename must always be a clean basename without subfolders.
            self.assertNotIn("/", model.primary_filename)
            self.assertNotIn("\\", model.primary_filename)
