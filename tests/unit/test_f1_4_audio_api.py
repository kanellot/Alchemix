"""Unit tests for microlote F1.4: AudioService, API auth/WS, startup hygiene, frontend audio."""

from __future__ import annotations

import math
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = ROOT / "src"
for entry in (str(ROOT), str(SRC_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from alchemix.api.server import generate_session_token, verify_session_token  # noqa: E402
from alchemix.api.ws import WS_EVENT_TYPES, EventHub, verify_ws_token  # noqa: E402
from alchemix.app import run_startup_hygiene  # noqa: E402
from alchemix.audio_io import (  # noqa: E402
    DEFAULT_PEAK_PAIRS,
    AudioService,
    parse_byte_range,
    write_wav_pcm24,
)
from alchemix.core.errors import (  # noqa: E402
    ERR_AUDIO_UNSUPPORTED_OR_CORRUPT,
    AudioUnsupportedOrCorruptError,
)


def _generate_sine_stereo(num_frames: int, sample_rate: int = 44100) -> list[list[float]]:
    left = [0.5 * math.sin(2.0 * math.pi * 440.0 * i / sample_rate) for i in range(num_frames)]
    right = [0.5 * math.cos(2.0 * math.pi * 440.0 * i / sample_rate) for i in range(num_frames)]
    return [left, right]


class TestAudioService(unittest.TestCase):
    """Verify AudioService WAV I/O, peak normalization, validation, and byte-range parsing."""

    def test_load_valid_wav_and_write_wav_pcm24_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "sine.wav"
            samples = _generate_sine_stereo(4410, sample_rate=44100)
            write_wav_pcm24(wav_path, samples, sample_rate=44100)

            self.assertTrue(wav_path.is_file())
            with wave.open(str(wav_path), "rb") as wf:
                self.assertEqual(wf.getsampwidth(), 3)
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 44100)
                self.assertEqual(wf.getnframes(), 4410)

            service = AudioService(peak_pairs=DEFAULT_PEAK_PAIRS)
            record = service.load_audio(wav_path)
            self.assertEqual(record.metadata.filename, "sine.wav")
            self.assertEqual(record.metadata.sample_rate, 44100)
            self.assertEqual(record.metadata.channels, 2)
            self.assertEqual(record.metadata.mime_type, "audio/wav")
            self.assertAlmostEqual(record.metadata.duration_sec, 0.1, places=3)

            # 2000 (min, max) pairs => 4000 interleaved floats in [-1.0, 1.0].
            self.assertEqual(len(record.peaks), DEFAULT_PEAK_PAIRS * 2)
            self.assertTrue(all(-1.0 <= p <= 1.0 for p in record.peaks))

            self.assertEqual(service.get_record(record.audio_id), record)
            peaks_payload = service.get_peaks(record.audio_id)
            self.assertIsNotNone(peaks_payload)
            assert peaks_payload is not None
            self.assertEqual(len(peaks_payload["points"]), DEFAULT_PEAK_PAIRS * 2)
            self.assertIsNone(service.get_peaks("unknown-id"))

            # register_result_track adds a distinct registered entry.
            result_rec = service.register_result_track(wav_path)
            self.assertNotEqual(result_rec.audio_id, record.audio_id)
            self.assertEqual(service.get_record(result_rec.audio_id), result_rec)

    def test_rejects_missing_corrupt_truncated_zero_duration_and_unsupported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = AudioService()

            # Missing file
            with self.assertRaises(AudioUnsupportedOrCorruptError) as ctx_missing:
                service.load_audio(root / "does_not_exist.wav")
            self.assertEqual(ctx_missing.exception.error_code, ERR_AUDIO_UNSUPPORTED_OR_CORRUPT)
            self.assertEqual(ctx_missing.exception.http_status, 422)

            # Unsupported extension
            txt_file = root / "notes.txt"
            txt_file.write_text("not audio", encoding="utf-8")
            with self.assertRaises(AudioUnsupportedOrCorruptError) as ctx_ext:
                service.load_audio(txt_file)
            self.assertEqual(ctx_ext.exception.http_status, 422)

            # Corrupt WAV
            corrupt = root / "corrupt.wav"
            corrupt.write_bytes(b"RIFF\x00\x00\x00\x00WAVEjunkdata")
            with self.assertRaises(AudioUnsupportedOrCorruptError):
                service.load_audio(corrupt)

            # Zero-duration WAV
            zero_wav = root / "zero.wav"
            with wave.open(str(zero_wav), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(b"")
            with self.assertRaises(AudioUnsupportedOrCorruptError):
                service.load_audio(zero_wav)

            # Truncated WAV (header claims 100 frames, file has 0 frame bytes)
            valid_tmp = root / "valid_tmp.wav"
            with wave.open(str(valid_tmp), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(44100)
                wf.writeframes(b"\x00\x00" * 100)
            raw_wav = valid_tmp.read_bytes()
            truncated = root / "truncated.wav"
            truncated.write_bytes(raw_wav[:44])
            with self.assertRaises(AudioUnsupportedOrCorruptError):
                service.load_audio(truncated)

    def test_parse_byte_range(self) -> None:
        self.assertIsNone(parse_byte_range(None, 100))
        self.assertIsNone(parse_byte_range("", 100))
        self.assertEqual(parse_byte_range("bytes=0-9", 100), (0, 9))
        self.assertEqual(parse_byte_range("bytes=50-", 100), (50, 99))
        self.assertEqual(parse_byte_range("bytes=0-999", 100), (0, 99))
        self.assertEqual(parse_byte_range("bytes=-20", 100), (80, 99))
        self.assertEqual(parse_byte_range("bytes=-500", 100), (0, 99))

        for bad_header, size in (
            ("bytes=100-110", 100),
            ("bytes=50-10", 100),
            ("bytes=-0", 100),
            ("bytes=-", 100),
            ("items=0-10", 100),
            ("bytes=0-1", 0),
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_header!r} for size {size}"):
                parse_byte_range(bad_header, size)


class TestApiAuthAndEventHub(unittest.TestCase):
    """Verify session/WS token verification and EventHub pub/sub."""

    def test_token_generation_and_constant_time_verification(self) -> None:
        token1 = generate_session_token()
        token2 = generate_session_token()
        self.assertGreaterEqual(len(token1), 32)
        self.assertNotEqual(token1, token2)

        self.assertTrue(verify_session_token(token1, token1))
        self.assertFalse(verify_session_token(token2, token1))
        self.assertFalse(verify_session_token(None, token1))
        self.assertFalse(verify_session_token("", token1))

        self.assertTrue(verify_ws_token(token1, token1))
        self.assertFalse(verify_ws_token("wrong", token1))
        self.assertFalse(verify_ws_token(None, token1))

    def test_event_hub_pub_sub_for_download_and_job_events(self) -> None:
        expected_types = {
            "download.progress",
            "download.completed",
            "download.cancelled",
            "download.error",
            "job.progress",
            "job.completed",
            "job.cancelled",
            "job.error",
        }
        self.assertEqual(set(WS_EVENT_TYPES), expected_types)

        hub = EventHub()
        received: list[dict[str, Any]] = []
        hub.subscribe_sync(received.append)

        hub.publish("download.progress", {"mode": "light", "bytes_downloaded": 42})
        hub.publish("job.completed", {"job_id": "abc123", "status": "completed"})
        hub.unsubscribe_sync(received.append)
        hub.publish("job.error", {"job_id": "abc123"})

        self.assertEqual(len(received), 2)
        self.assertEqual(received[0]["type"], "download.progress")
        self.assertEqual(received[0]["data"]["bytes_downloaded"], 42)
        self.assertEqual(received[1]["type"], "job.completed")
        self.assertEqual(received[1]["data"]["job_id"], "abc123")


class TestStartupHygiene(unittest.TestCase):
    """Verify run_startup_hygiene removes orphan .tmp_* and *.part safely."""

    def test_run_startup_hygiene_cleans_only_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out_dir = root / "output"
            models_dir = root / "models"

            tmp_job = out_dir / ".tmp_deadbeef"
            tmp_job.mkdir(parents=True)
            (tmp_job / "partial.wav").write_bytes(b"tmp")
            keep_out = out_dir / "song_acapella"
            keep_out.mkdir(parents=True)
            (keep_out / "song_acapella.wav").write_bytes(b"keep")

            part_file = models_dir / "light" / "mdx23c_instvoc_hq" / "model.ckpt.part"
            keep_model = models_dir / "light" / "mdx23c_instvoc_hq" / "model.ckpt"
            part_file.parent.mkdir(parents=True)
            part_file.write_bytes(b"partial")
            keep_model.write_bytes(b"valid")

            removed_tmp, removed_part = run_startup_hygiene(out_dir, models_dir)
            self.assertEqual((removed_tmp, removed_part), (1, 1))
            self.assertFalse(tmp_job.exists())
            self.assertFalse(part_file.exists())
            self.assertTrue(keep_out.exists())
            self.assertTrue(keep_model.exists())


class TestFrontendAudioEngineContracts(unittest.TestCase):
    """Static verification of frontend/src/audio/{coordinator,multitrack,waveform}.ts."""

    def test_frontend_audio_files_follow_adr_002(self) -> None:
        audio_dir = ROOT / "frontend" / "src" / "audio"
        coordinator_src = (audio_dir / "coordinator.ts").read_text(encoding="utf-8")
        multitrack_src = (audio_dir / "multitrack.ts").read_text(encoding="utf-8")
        waveform_src = (audio_dir / "waveform.ts").read_text(encoding="utf-8")

        # Coordinator enforces mutual pause & global stopAll().
        self.assertIn("stopAll()", coordinator_src)
        self.assertIn("originalPlayer", coordinator_src)
        self.assertIn("resultPlayer", coordinator_src)

        # MultiTrackPlayer uses 5 ms setTargetAtTime ramp and +0.02 lookahead.
        self.assertIn("setTargetAtTime", multitrack_src)
        self.assertIn("0.005", multitrack_src)
        self.assertIn("0.02", multitrack_src)
        self.assertIn("dispose()", multitrack_src)

        # WaveformView uses wavesurfer.js core ONLY (never commercial wavesurfer-multitrack).
        self.assertIn('from "wavesurfer.js"', waveform_src)
        self.assertNotIn('from "wavesurfer-multitrack"', waveform_src)
        self.assertNotIn("import WaveSurferMultitrack", waveform_src)
        # Exact 6-stem colors required by SPEC-TECH §2.4.
        self.assertIn("#FB7185", waveform_src)  # guitar Coral/Rose
        self.assertIn("#2DD4BF", waveform_src)  # piano Turquoise


if __name__ == "__main__":
    unittest.main()
