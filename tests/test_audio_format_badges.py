"""Unit and contract tests for audio format badge metadata (E11.3 / M01)."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import re
import struct
import sys
import tempfile
import types
import unittest
import wave
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from alchemix.audio_io.audio import (  # noqa: E402
    AudioMetadata,
    AudioRecord,
    AudioService,
    _estimate_bitrate_kbps,
    _extract_bit_depth_from_subtype,
)


def _write_pcm_wav(
    path: Path,
    *,
    sample_rate: int,
    channels: int,
    sample_width: int,
    num_frames: int = 64,
) -> None:
    """Create a valid PCM WAV file using stdlib wave."""
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        if sample_width == 2:
            frame = struct.pack("<h", 1000) * channels
        elif sample_width == 3:
            frame = b"\x10\x20\x30" * channels
        else:
            raise ValueError(f"Unsupported test sample_width: {sample_width}")
        wf.writeframes(frame * num_frames)


def _build_fake_audio_modules(
    *,
    samplerate: int,
    channels: int,
    frames: int,
    subtype: str | None,
    info_subtype: str | None = None,
) -> dict[str, Any]:
    """Build lightweight fake numpy + soundfile modules for stdlib-only tests."""

    class _FakeArray:
        def __init__(self, values: list[float]) -> None:
            self._values = values

        def tolist(self) -> list[float]:
            return list(self._values)

    def _fake_mean(_data: object, axis: int = 1) -> _FakeArray:
        del axis
        return _FakeArray([0.0, 0.25, -0.25, 0.0])

    fake_np = types.ModuleType("numpy")
    fake_np.mean = _fake_mean  # type: ignore[attr-defined]

    class _FakeSoundFile:
        def __init__(self, _path: str) -> None:
            self.samplerate = samplerate
            self.channels = channels
            self.frames = frames
            self.subtype = subtype

        def __enter__(self) -> _FakeSoundFile:
            return self

        def __exit__(self, *_args: object) -> bool:
            return False

        def read(self, dtype: str = "float32", always_2d: bool = True) -> list[list[float]]:
            del dtype, always_2d
            return [[0.0] * channels for _ in range(4)]

    fake_sf = types.ModuleType("soundfile")
    fake_sf.SoundFile = _FakeSoundFile  # type: ignore[attr-defined]
    if info_subtype is not None:

        def _fake_info(_path: str) -> types.SimpleNamespace:
            return types.SimpleNamespace(subtype=info_subtype)

        fake_sf.info = _fake_info  # type: ignore[attr-defined]
    return {"numpy": fake_np, "soundfile": fake_sf}


class TestBitDepthAndBitrateHelpers(unittest.TestCase):
    """Tests for _extract_bit_depth_from_subtype and _estimate_bitrate_kbps."""

    def test_extract_bit_depth_known_subtypes(self) -> None:
        cases = [
            ("PCM_S8", 8),
            ("PCM_U8", 8),
            ("PCM_8", 8),
            ("PCM_16", 16),
            ("PCM_24", 24),
            ("PCM_32", 32),
            ("FLOAT", 32),
            ("DOUBLE", 64),
        ]
        for subtype, expected in cases:
            with self.subTest(subtype=subtype):
                self.assertEqual(_extract_bit_depth_from_subtype(subtype), expected)

    def test_extract_bit_depth_regex_case_whitespace_and_invalid(self) -> None:
        self.assertEqual(_extract_bit_depth_from_subtype("PCM_20"), 20)
        self.assertEqual(_extract_bit_depth_from_subtype("  pcm_24  "), 24)
        self.assertEqual(_extract_bit_depth_from_subtype(" float "), 32)
        self.assertIsNone(_extract_bit_depth_from_subtype(None))
        self.assertIsNone(_extract_bit_depth_from_subtype(""))
        self.assertIsNone(_extract_bit_depth_from_subtype("   "))
        self.assertIsNone(_extract_bit_depth_from_subtype("VORBIS"))
        self.assertIsNone(_extract_bit_depth_from_subtype("MPEG_LAYER_III"))

    def test_estimate_bitrate_kbps_valid_and_invalid(self) -> None:
        # 160,000 bytes over 10.0s = 128,000 bps = 128 kbps
        self.assertEqual(_estimate_bitrate_kbps(160_000, 10.0), 128)
        # 320,000 bytes over 8.0s = 320 kbps
        self.assertEqual(_estimate_bitrate_kbps(320_000, 8.0), 320)
        # Rounding check: 1000 bytes / 1s = 8 kbps
        self.assertEqual(_estimate_bitrate_kbps(1000, 1.0), 8)

        self.assertIsNone(_estimate_bitrate_kbps(0, 10.0))
        self.assertIsNone(_estimate_bitrate_kbps(-100, 10.0))
        self.assertIsNone(_estimate_bitrate_kbps(100_000, 0.0))
        self.assertIsNone(_estimate_bitrate_kbps(100_000, -2.5))


class TestAudioMetadataAndRecordContract(unittest.TestCase):
    """Tests for AudioMetadata defaults and AudioRecord.to_dict() serialization."""

    def test_audio_metadata_backwards_compatible_defaults(self) -> None:
        meta = AudioMetadata(
            filename="song.wav",
            duration_sec=12.34567,
            sample_rate=44100,
            channels=2,
            mime_type="audio/wav",
        )
        self.assertIsNone(meta.bit_depth)
        self.assertIsNone(meta.bitrate_kbps)

    def test_audio_record_to_dict_exposes_bit_depth_and_bitrate_kbps(self) -> None:
        meta = AudioMetadata(
            filename="track.mp3",
            duration_sec=5.0,
            sample_rate=48000,
            channels=2,
            mime_type="audio/mpeg",
            bit_depth=None,
            bitrate_kbps=192,
        )
        record = AudioRecord(
            audio_id="abc123",
            file_path=Path("track.mp3"),
            metadata=meta,
            peaks=(0.0, 0.5),
        )
        payload = record.to_dict(include_peaks=True)
        self.assertIn("bit_depth", payload)
        self.assertIn("bitrate_kbps", payload)
        self.assertIsNone(payload["bit_depth"])
        self.assertEqual(payload["bitrate_kbps"], 192)
        self.assertEqual(payload["peaks"], [0.0, 0.5])

        no_peaks_payload = record.to_dict(include_peaks=False)
        self.assertIn("bit_depth", no_peaks_payload)
        self.assertIn("bitrate_kbps", no_peaks_payload)
        self.assertNotIn("peaks", no_peaks_payload)


class TestAudioServiceFormatMetadata(unittest.TestCase):
    """Tests for real WAV loading and mocked soundfile lossless/lossy loading."""

    def test_real_wav_16bit_and_24bit_via_audio_service(self) -> None:
        service = AudioService(peak_pairs=16)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wav16 = tmp / "sample_16.wav"
            wav24 = tmp / "sample_24.wav"
            _write_pcm_wav(wav16, sample_rate=44100, channels=2, sample_width=2)
            _write_pcm_wav(wav24, sample_rate=48000, channels=1, sample_width=3)

            rec16 = service.load_audio(wav16)
            self.assertEqual(rec16.metadata.sample_rate, 44100)
            self.assertEqual(rec16.metadata.bit_depth, 16)
            self.assertIsNone(rec16.metadata.bitrate_kbps)

            rec24 = service.load_audio(wav24)
            self.assertEqual(rec24.metadata.sample_rate, 48000)
            self.assertEqual(rec24.metadata.bit_depth, 24)
            self.assertIsNone(rec24.metadata.bitrate_kbps)

            # Force stdlib wave fallback explicitly by blocking soundfile import.
            with patch.dict(sys.modules, {"soundfile": None}):
                fallback_rec = service.load_audio(wav24)
                self.assertEqual(fallback_rec.metadata.sample_rate, 48000)
                self.assertEqual(fallback_rec.metadata.bit_depth, 24)
                self.assertIsNone(fallback_rec.metadata.bitrate_kbps)

    def test_mocked_soundfile_lossless_and_lossy_formats(self) -> None:
        service = AudioService(peak_pairs=8)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)

            flac_path = tmp / "test.flac"
            flac_path.write_bytes(b"fLaC-stub")
            with patch.dict(
                sys.modules,
                _build_fake_audio_modules(
                    samplerate=96000,
                    channels=2,
                    frames=96000,
                    subtype="PCM_24",
                ),
            ):
                flac_rec = service.load_audio(flac_path)
            self.assertEqual(flac_rec.metadata.bit_depth, 24)
            self.assertIsNone(flac_rec.metadata.bitrate_kbps)
            self.assertEqual(flac_rec.metadata.sample_rate, 96000)

            aiff_path = tmp / "test.aiff"
            aiff_path.write_bytes(b"FORM-stub")
            with patch.dict(
                sys.modules,
                _build_fake_audio_modules(
                    samplerate=44100,
                    channels=2,
                    frames=44100,
                    subtype=None,
                    info_subtype="PCM_16",
                ),
            ):
                aiff_rec = service.load_audio(aiff_path)
            self.assertEqual(aiff_rec.metadata.bit_depth, 16)
            self.assertIsNone(aiff_rec.metadata.bitrate_kbps)

            mp3_path = tmp / "test.mp3"
            mp3_path.write_bytes(b"\x00" * 160_000)
            with patch.dict(
                sys.modules,
                _build_fake_audio_modules(
                    samplerate=44100,
                    channels=2,
                    frames=441000,
                    subtype="MPEG_LAYER_III",
                ),
            ):
                mp3_rec = service.load_audio(mp3_path)
            self.assertIsNone(mp3_rec.metadata.bit_depth)
            self.assertEqual(mp3_rec.metadata.bitrate_kbps, 128)

            ogg_path = tmp / "test.ogg"
            ogg_path.write_bytes(b"\x00" * 120_000)
            with patch.dict(
                sys.modules,
                _build_fake_audio_modules(
                    samplerate=48000,
                    channels=2,
                    frames=240000,
                    subtype="VORBIS",
                ),
            ):
                ogg_rec = service.load_audio(ogg_path)
            self.assertIsNone(ogg_rec.metadata.bit_depth)
            self.assertEqual(ogg_rec.metadata.bitrate_kbps, 192)


class TestRoutesJobsContract(unittest.TestCase):
    """Contract checks for src/alchemix/api/routes_jobs.py track serialization."""

    def test_routes_jobs_ast_enriches_from_track_rec_to_dict(self) -> None:
        routes_path = REPO_ROOT / "src" / "alchemix" / "api" / "routes_jobs.py"
        source = routes_path.read_text(encoding="utf-8")
        tree = ast.parse(source)

        calls_to_dict_with_peaks = False
        assigns_stem = False
        assigns_file_path = False

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "to_dict"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "track_rec"
            ):
                for kw in node.keywords:
                    if (
                        kw.arg == "include_peaks"
                        and isinstance(kw.value, ast.Constant)
                        and kw.value.value is True
                    ):
                        calls_to_dict_with_peaks = True

            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if (
                        isinstance(target, ast.Subscript)
                        and isinstance(target.slice, ast.Constant)
                    ):
                        if target.slice.value == "stem":
                            assigns_stem = True
                        elif target.slice.value == "file_path":
                            assigns_file_path = True

        self.assertTrue(calls_to_dict_with_peaks)
        self.assertTrue(assigns_stem)
        self.assertTrue(assigns_file_path)

    def test_get_job_runtime_track_enrichment(self) -> None:
        modules_patch: dict[str, Any] = {}
        if importlib.util.find_spec("fastapi") is None:

            class _FakeRoute:
                def __init__(self, method: str, path: str, endpoint: Any) -> None:
                    self.methods = {method}
                    self.path = path
                    self.endpoint = endpoint

            class _FakeAPIRouter:
                def __init__(self, prefix: str = "", tags: list[str] | None = None) -> None:
                    self.prefix = prefix
                    self.tags = tags or []
                    self.routes: list[_FakeRoute] = []

                def post(self, path: str) -> Any:
                    def _decorator(fn: Any) -> Any:
                        self.routes.append(_FakeRoute("POST", f"{self.prefix}{path}", fn))
                        return fn

                    return _decorator

                def get(self, path: str) -> Any:
                    def _decorator(fn: Any) -> Any:
                        self.routes.append(_FakeRoute("GET", f"{self.prefix}{path}", fn))
                        return fn

                    return _decorator

            class _FakeHTTPException(Exception):
                def __init__(self, status_code: int, detail: str = "") -> None:
                    super().__init__(detail)
                    self.status_code = status_code
                    self.detail = detail

            fake_fastapi = types.ModuleType("fastapi")
            fake_fastapi.APIRouter = _FakeAPIRouter  # type: ignore[attr-defined]
            fake_fastapi.HTTPException = _FakeHTTPException  # type: ignore[attr-defined]
            modules_patch["fastapi"] = fake_fastapi

            if importlib.util.find_spec("pydantic") is None:
                fake_pydantic = types.ModuleType("pydantic")

                class _FakeBaseModel:
                    pass

                fake_pydantic.BaseModel = _FakeBaseModel  # type: ignore[attr-defined]
                modules_patch["pydantic"] = fake_pydantic

            fake_server = types.ModuleType("alchemix.api.server")

            class _FakeAppState:
                pass

            for attr_name, attr_val in (
                ("DEV_ORIGINS", ()),
                ("SESSION_TOKEN_HEADER", "X-Session-Token"),
                ("AppState", _FakeAppState),
                ("create_app", lambda *_a, **_kw: None),
                ("generate_session_token", lambda: ""),
                ("verify_session_token", lambda *_a, **_kw: False),
            ):
                setattr(fake_server, attr_name, attr_val)
            modules_patch["alchemix.api.server"] = fake_server

        saved_api = sys.modules.pop("alchemix.api", None)
        saved_routes_jobs = sys.modules.pop("alchemix.api.routes_jobs", None)
        try:
            with patch.dict(sys.modules, modules_patch):
                from alchemix.api.routes_jobs import build_jobs_router

                track_rec = AudioRecord(
                    audio_id="res-001",
                    file_path=Path("/tmp/vocals.wav"),
                    metadata=AudioMetadata(
                        filename="vocals.wav",
                        duration_sec=3.5,
                        sample_rate=44100,
                        channels=2,
                        mime_type="audio/wav",
                        bit_depth=24,
                        bitrate_kbps=None,
                    ),
                    peaks=(-0.5, 0.5),
                )
                job_rec = MagicMock()
                job_rec.status = "completed"
                job_rec.output_files = {"vocals": "/tmp/vocals.wav"}
                job_rec.to_dict.return_value = {"job_id": "job-1", "status": "completed"}

                state = MagicMock()
                state.job_manager.get_job.return_value = job_rec
                state.audio_service.register_result_track.return_value = track_rec

                router = build_jobs_router(state)
                get_job_ep = next(
                    route.endpoint
                    for route in router.routes
                    if getattr(route, "path", "").endswith("/{job_id}")
                    and "GET" in getattr(route, "methods", set())
                )
                with patch.object(
                    AudioRecord,
                    "to_dict",
                    autospec=True,
                    side_effect=AudioRecord.to_dict,
                ) as spy_to_dict:
                    payload = asyncio.run(get_job_ep("job-1"))

                spy_to_dict.assert_called_once_with(track_rec, include_peaks=True)
                state.audio_service.register_result_track.assert_called_once_with(
                    "/tmp/vocals.wav"
                )
                self.assertEqual(len(payload["tracks"]), 1)
                track = payload["tracks"][0]
                self.assertEqual(track["stem"], "vocals")
                self.assertEqual(track["file_path"], "/tmp/vocals.wav")
                self.assertEqual(track["bit_depth"], 24)
                self.assertIsNone(track["bitrate_kbps"])
                self.assertEqual(track["peaks"], [-0.5, 0.5])
        finally:
            sys.modules.pop("alchemix.api.routes_jobs", None)
            sys.modules.pop("alchemix.api", None)
            if saved_api is not None:
                sys.modules["alchemix.api"] = saved_api
            if saved_routes_jobs is not None:
                sys.modules["alchemix.api.routes_jobs"] = saved_routes_jobs


class TestFrontendFormatBadgeContract(unittest.TestCase):
    """Static contract tests for client.ts and MainWorkspace.ts format badges."""

    def test_client_ts_declares_bit_depth_and_bitrate_kbps(self) -> None:
        client_path = REPO_ROOT / "frontend" / "src" / "api" / "client.ts"
        source = client_path.read_text(encoding="utf-8")

        audio_match = re.search(
            r"export\s+interface\s+AudioRecord\s*\{(?P<body>.*?)\}",
            source,
            re.DOTALL,
        )
        self.assertIsNotNone(audio_match)
        assert audio_match is not None
        audio_body = audio_match.group("body")
        self.assertRegex(audio_body, r"\bbit_depth\??:\s*number\s*\|\s*null;")
        self.assertRegex(audio_body, r"\bbitrate_kbps\??:\s*number\s*\|\s*null;")

        track_match = re.search(
            r"export\s+interface\s+JobTrackResult\s*\{(?P<body>.*?)\}",
            source,
            re.DOTALL,
        )
        self.assertIsNotNone(track_match)
        assert track_match is not None
        track_body = track_match.group("body")
        self.assertRegex(track_body, r"\bbit_depth\??:\s*number\s*\|\s*null;")
        self.assertRegex(track_body, r"\bbitrate_kbps\??:\s*number\s*\|\s*null;")

    def test_main_workspace_get_format_badge_and_invocations(self) -> None:
        ws_path = REPO_ROOT / "frontend" / "src" / "ui" / "MainWorkspace.ts"
        source = ws_path.read_text(encoding="utf-8")

        fn_match = re.search(
            r"function\s+getFormatBadge\s*\([^)]*\)\s*:\s*string\s*\{(?P<body>.*?)\n\}",
            source,
            re.DOTALL,
        )
        self.assertIsNotNone(fn_match)
        assert fn_match is not None
        fn_body = fn_match.group("body")
        self.assertIn("LOSSLESS_FORMATS", fn_body)
        self.assertIn("-bit", fn_body)
        self.assertIn("LOSSY_FORMATS", fn_body)
        self.assertIn(" kbps", fn_body)

        self.assertRegex(
            source,
            r"const\s+originalBadge\b[^\n]*getFormatBadge\s*\(",
        )
        self.assertRegex(
            source,
            r"const\s+resultBadge\b[^\n]*getFormatBadge\s*\(",
        )


if __name__ == "__main__":
    unittest.main()
