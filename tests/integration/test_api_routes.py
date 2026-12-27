"""Integration tests for FastAPI POST/PATCH JSON routing and OpenAPI schema."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.api.server import AppState, create_app  # noqa: E402
from alchemix.core.config import ConfigManager  # noqa: E402
from alchemix.installer.manifest import load_manifest  # noqa: E402

HAS_TESTCLIENT = (
    importlib.util.find_spec("fastapi") is not None
    and importlib.util.find_spec("httpx") is not None
)


@unittest.skipUnless(HAS_TESTCLIENT, "fastapi and httpx required for TestClient tests")
class TestFastApiJsonRouting(unittest.TestCase):
    """Ensure POST/PATCH routes accept JSON bodies (not query params named 'body')."""

    def test_post_and_patch_endpoints_bind_json_body(self) -> None:
        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state = AppState(
                config_manager=ConfigManager(config_path=tmp_path / "config.json"),
                manifest=load_manifest(),
                models_dir=tmp_path / "models",
            )
            client = TestClient(create_app(state))
            headers = {"X-Session-Token": state.session_token}

            # PATCH /api/v1/system/config
            resp = client.patch(
                "/api/v1/system/config",
                json={"language": "cat"},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            self.assertEqual(resp.json()["language"], "cat")
            self.assertEqual(resp.json()["models_dir"], str(tmp_path / "models"))

            # POST /api/v1/models/plan (use "light" so GPU-less CI runners allow it)
            resp = client.post(
                "/api/v1/models/plan",
                json={"mode": "light"},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            plan = resp.json()
            self.assertEqual(plan["mode"], "light")
            self.assertGreater(plan["total_bytes"], 0)
            self.assertGreater(plan["disk_free_bytes"], 0)

            # POST /api/v1/audio/load with nonexistent path -> domain 422, not body query error
            resp = client.post(
                "/api/v1/audio/load",
                json={"file_path": str(tmp_path / "missing.wav")},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 422, resp.text)
            self.assertEqual(resp.json()["error_code"], "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT")

            # POST /api/v1/jobs with unknown audio_id -> 404, not body query error
            resp = client.post(
                "/api/v1/jobs",
                json={"audio_id": "nonexistent", "task": "acapella"},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 404, resp.text)

            # Verify OpenAPI schema exposes requestBody for all JSON POST/PATCH routes.
            openapi = client.get("/openapi.json").json()
            for path, method in (
                ("/api/v1/system/config", "patch"),
                ("/api/v1/system/open-folder", "post"),
                ("/api/v1/models/plan", "post"),
                ("/api/v1/models/download", "post"),
                ("/api/v1/audio/load", "post"),
                ("/api/v1/jobs", "post"),
            ):
                op = openapi["paths"][path][method]
                self.assertIn("requestBody", op, f"Missing requestBody on {method.upper()} {path}")

    def test_websocket_delivers_download_progress_and_completed(self) -> None:
        import threading
        import time

        from fastapi.testclient import TestClient

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            state = AppState(
                config_manager=ConfigManager(config_path=tmp_path / "config.json"),
                manifest=load_manifest(),
                models_dir=tmp_path / "models",
            )
            client = TestClient(create_app(state))

            with client.websocket_connect(f"/ws/events?token={state.session_token}") as ws:

                def _publish() -> None:
                    time.sleep(0.05)
                    state.event_hub.publish(
                        "download.progress",
                        {
                            "download_id": "dl-1",
                            "mode": "studio",
                            "stage": "downloading",
                            "bytes_downloaded": 512,
                            "total_bytes": 1024,
                            "speed_bps": 256,
                            "eta_sec": 2,
                        },
                    )
                    state.event_hub.publish(
                        "download.completed",
                        {
                            "download_id": "dl-1",
                            "mode": "studio",
                            "stage": "completed",
                            "bytes_downloaded": 1024,
                            "total_bytes": 1024,
                            "speed_bps": 512,
                            "eta_sec": 0,
                        },
                    )

                worker = threading.Thread(target=_publish)
                worker.start()
                ev1 = ws.receive_json()
                ev2 = ws.receive_json()
                worker.join(timeout=2.0)

            self.assertEqual(ev1["type"], "download.progress")
            self.assertEqual(ev1["data"]["download_id"], "dl-1")
            self.assertEqual(ev2["type"], "download.completed")
            self.assertEqual(ev2["data"]["bytes_downloaded"], 1024)

    def test_upload_audio_and_select_audio_file_fallback(self) -> None:
        import urllib.parse

        from fastapi.testclient import TestClient

        from alchemix.audio_io.audio import write_wav_pcm24

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            wav_path = tmp_path / "track.wav"
            write_wav_pcm24(wav_path, [[0.0] * 4410, [0.0] * 4410], sample_rate=44100)
            wav_bytes = wav_path.read_bytes()

            state = AppState(
                config_manager=ConfigManager(config_path=tmp_path / "config.json"),
                manifest=load_manifest(),
                models_dir=tmp_path / "models",
            )
            client = TestClient(create_app(state))
            headers = {"X-Session-Token": state.session_token}

            # Native dialog without window returns supported=False cleanly.
            sel = client.post("/api/v1/system/select-audio-file", headers=headers)
            self.assertEqual(sel.status_code, 200, sel.text)
            self.assertEqual(sel.json(), {"path": None, "supported": False})

            # Drag-and-drop upload handles spaces/parentheses in filename.
            display_name = "12 - Test Song (feat. Artist).wav"
            up = client.post(
                "/api/v1/audio/upload",
                content=wav_bytes,
                headers={
                    **headers,
                    "X-Filename": urllib.parse.quote(display_name),
                    "Content-Type": "audio/wav",
                },
            )
            self.assertEqual(up.status_code, 200, up.text)
            data = up.json()
            self.assertEqual(data["filename"], display_name)
            self.assertEqual(data["sample_rate"], 44100)
            self.assertGreater(len(data["peaks"]), 0)

            # Reject empty upload cleanly with domain 422.
            bad = client.post(
                "/api/v1/audio/upload",
                content=b"",
                headers={**headers, "X-Filename": "empty.wav"},
            )
            self.assertEqual(bad.status_code, 422, bad.text)
            self.assertEqual(bad.json()["error_code"], "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT")
