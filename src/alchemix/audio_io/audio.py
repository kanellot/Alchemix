"""Audio validation, metadata extraction, peaks precomputation, and WAV PCM_24 I/O.

Strictly disk E/S only: Python never plays audio (ADR-002, SPEC-TECH §2.4).
"""

from __future__ import annotations

import mimetypes
import re
import struct
import uuid
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from alchemix.core.errors import AudioUnsupportedOrCorruptError

TARGET_SAMPLE_RATE = 44100
SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".wav", ".flac", ".mp3", ".ogg", ".aiff", ".aif"})
_LOSSLESS_EXTENSIONS: frozenset[str] = frozenset({".wav", ".flac", ".aiff", ".aif"})
_LOSSY_EXTENSIONS: frozenset[str] = frozenset({".mp3", ".ogg"})
DEFAULT_PEAK_PAIRS = 2000
MIN_PEAK_PAIRS = 1
MAX_PEAK_PAIRS = 4000
_BYTE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_PCM_SUBTYPE_RE = re.compile(r"^PCM_[SU]?(\d+)$")

_BIT_DEPTH_BY_SUBTYPE: dict[str, int] = {
    "PCM_S8": 8,
    "PCM_U8": 8,
    "PCM_8": 8,
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "FLOAT": 32,
    "DOUBLE": 64,
}

_MIME_BY_EXT: dict[str, str] = {
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".aiff": "audio/aiff",
    ".aif": "audio/aiff",
}


@dataclass(frozen=True)
class AudioMetadata:
    """Validated metadata for a loaded or generated audio file."""

    filename: str
    duration_sec: float
    sample_rate: int
    channels: int
    mime_type: str
    bit_depth: int | None = None
    bitrate_kbps: int | None = None


@dataclass(frozen=True)
class AudioRecord:
    """Registered audio item served by /api/v1/audio/{audio_id}/*."""

    audio_id: str
    file_path: Path
    metadata: AudioMetadata
    peaks: tuple[float, ...]

    def to_dict(self, *, include_peaks: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "audio_id": self.audio_id,
            "filename": self.metadata.filename,
            "duration_sec": round(self.metadata.duration_sec, 4),
            "sample_rate": self.metadata.sample_rate,
            "channels": self.metadata.channels,
            "mime_type": self.metadata.mime_type,
            "bit_depth": self.metadata.bit_depth,
            "bitrate_kbps": self.metadata.bitrate_kbps,
        }
        if include_peaks:
            payload["peaks"] = list(self.peaks)
        return payload


def _extract_bit_depth_from_subtype(subtype: str | None) -> int | None:
    """Extract bit depth in bits per sample from a soundfile subtype string."""
    if not subtype:
        return None
    normalized = subtype.strip().upper()
    if normalized in _BIT_DEPTH_BY_SUBTYPE:
        return _BIT_DEPTH_BY_SUBTYPE[normalized]
    match = _PCM_SUBTYPE_RE.match(normalized)
    if match:
        return int(match.group(1))
    return None


def _estimate_bitrate_kbps(file_size_bytes: int, duration_sec: float) -> int | None:
    """Estimate average bitrate in kbps from file size in bytes and duration in seconds."""
    if file_size_bytes <= 0 or duration_sec <= 0:
        return None
    return round((file_size_bytes * 8) / duration_sec / 1000)


def detect_mime_type(path: Path) -> str:
    """Return the HTTP Content-Type for a supported audio path."""
    ext = path.suffix.lower()
    if ext in _MIME_BY_EXT:
        return _MIME_BY_EXT[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def parse_byte_range(range_header: str | None, total_size: int) -> tuple[int, int] | None:
    """Parse an HTTP Range header into an inclusive (start, end) byte tuple.

    Returns None when no Range header is supplied. Raises ValueError for invalid
    or unsatisfiable ranges.
    """
    if not range_header:
        return None
    if total_size <= 0:
        raise ValueError("Cannot satisfy byte range on empty content")
    match = _BYTE_RANGE_RE.match(range_header.strip())
    if not match:
        raise ValueError(f"Malformed Range header: {range_header!r}")
    start_str, end_str = match.group(1), match.group(2)
    if not start_str and not end_str:
        raise ValueError(f"Empty Range header: {range_header!r}")

    if not start_str:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            raise ValueError("Suffix byte range length must be positive")
        start = max(0, total_size - suffix_len)
        return start, total_size - 1

    start = int(start_str)
    end = int(end_str) if end_str else total_size - 1
    if start >= total_size or start < 0 or end < start:
        raise ValueError(f"Unsatisfiable Range {range_header!r} for size {total_size}")
    return start, min(end, total_size - 1)


def compute_peaks_from_mono(
    mono_samples: list[float],
    num_pairs: int = DEFAULT_PEAK_PAIRS,
) -> tuple[float, ...]:
    """Downsample mono samples in [-1, 1] into interleaved (min, max) pairs."""
    if not mono_samples:
        return ()
    target_pairs = max(MIN_PEAK_PAIRS, min(MAX_PEAK_PAIRS, int(num_pairs)))
    total = len(mono_samples)
    if total <= target_pairs:
        out: list[float] = []
        for val in mono_samples:
            clamped = max(-1.0, min(1.0, float(val)))
            out.append(round(clamped, 5))
            out.append(round(clamped, 5))
        return tuple(out)

    step = total / target_pairs
    peaks: list[float] = []
    for i in range(target_pairs):
        lo = int(i * step)
        hi = int((i + 1) * step)
        if hi <= lo:
            hi = min(total, lo + 1)
        bucket = mono_samples[lo:hi]
        min_v = max(-1.0, min(1.0, min(bucket)))
        max_v = max(-1.0, min(1.0, max(bucket)))
        peaks.append(round(min_v, 5))
        peaks.append(round(max_v, 5))
    return tuple(peaks)


def _decode_wav_stdlib(path: Path) -> tuple[list[list[float]], int, int, float, int]:
    try:
        with wave.open(str(path), "rb") as wf:
            channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            sample_rate = wf.getframerate()
            num_frames = wf.getnframes()
            if channels <= 0 or sample_rate <= 0 or num_frames <= 0:
                raise AudioUnsupportedOrCorruptError(
                    f"Invalid or empty WAV file: {path.name}",
                    details={"file_path": str(path)},
                )
            raw = wf.readframes(num_frames)
    except AudioUnsupportedOrCorruptError:
        raise
    except (wave.Error, EOFError, OSError, struct.error) as exc:
        raise AudioUnsupportedOrCorruptError(
            f"Corrupt or unsupported WAV file: {path.name}",
            details={"file_path": str(path), "reason": str(exc)},
        ) from exc

    frame_size = channels * sample_width
    actual_frames = len(raw) // frame_size if frame_size > 0 else 0
    if actual_frames <= 0:
        raise AudioUnsupportedOrCorruptError(
            f"Truncated WAV file: {path.name}",
            details={"file_path": str(path)},
        )

    channel_data: list[list[float]] = [[] for _ in range(channels)]
    pos = 0
    if sample_width == 1:
        for _ in range(actual_frames):
            for ch in range(channels):
                channel_data[ch].append((raw[pos] - 128) / 128.0)
                pos += 1
    elif sample_width == 2:
        for _ in range(actual_frames):
            for ch in range(channels):
                val = struct.unpack_from("<h", raw, pos)[0]
                channel_data[ch].append(val / 32768.0)
                pos += 2
    elif sample_width == 3:
        for _ in range(actual_frames):
            for ch in range(channels):
                b0, b1, b2 = raw[pos], raw[pos + 1], raw[pos + 2]
                val = b0 | (b1 << 8) | (b2 << 16)
                if val & 0x800000:
                    val -= 0x1000000
                channel_data[ch].append(val / 8388608.0)
                pos += 3
    elif sample_width == 4:
        for _ in range(actual_frames):
            for ch in range(channels):
                val = struct.unpack_from("<i", raw, pos)[0]
                channel_data[ch].append(val / 2147483648.0)
                pos += 4
    else:
        raise AudioUnsupportedOrCorruptError(
            f"Unsupported WAV sample width ({sample_width} bytes): {path.name}",
            details={"file_path": str(path), "sample_width": sample_width},
        )

    duration_sec = actual_frames / float(sample_rate)
    bit_depth = sample_width * 8
    return channel_data, sample_rate, channels, duration_sec, bit_depth


def _read_audio_with_metadata(
    path: Path,
    num_peak_pairs: int = DEFAULT_PEAK_PAIRS,
) -> tuple[AudioMetadata, tuple[float, ...]]:
    if not path.is_file():
        raise AudioUnsupportedOrCorruptError(
            f"Audio file not found: {path}",
            details={"file_path": str(path)},
        )
    ext = path.suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise AudioUnsupportedOrCorruptError(
            f"Unsupported audio format {ext!r}; expected WAV, FLAC, or MP3.",
            details={"file_path": str(path), "extension": ext},
        )

    try:
        import numpy as np
        import soundfile as sf

        with sf.SoundFile(str(path)) as snd:
            sr = int(snd.samplerate)
            channels = int(snd.channels)
            frames = int(snd.frames)
            if sr <= 0 or channels <= 0 or frames <= 0:
                raise AudioUnsupportedOrCorruptError(
                    f"Audio file has invalid metadata or zero duration: {path.name}",
                    details={"file_path": str(path)},
                )
            raw_subtype = getattr(snd, "subtype", None)
            subtype = raw_subtype if isinstance(raw_subtype, str) else None
            data = snd.read(dtype="float32", always_2d=True)
            mono = np.mean(data, axis=1).tolist()
            duration_sec = frames / float(sr)
            peaks = compute_peaks_from_mono(mono, num_pairs=num_peak_pairs)
            bit_depth: int | None = None
            bitrate_kbps: int | None = None
            if ext in _LOSSLESS_EXTENSIONS:
                if not subtype and hasattr(sf, "info"):
                    info = sf.info(str(path))
                    info_subtype = getattr(info, "subtype", None)
                    subtype = info_subtype if isinstance(info_subtype, str) else None
                bit_depth = _extract_bit_depth_from_subtype(subtype)
            elif ext in _LOSSY_EXTENSIONS:
                bitrate_kbps = _estimate_bitrate_kbps(path.stat().st_size, duration_sec)
            metadata = AudioMetadata(
                filename=path.name,
                duration_sec=duration_sec,
                sample_rate=sr,
                channels=channels,
                mime_type=detect_mime_type(path),
                bit_depth=bit_depth,
                bitrate_kbps=bitrate_kbps,
            )
            return metadata, peaks
    except AudioUnsupportedOrCorruptError:
        raise
    except ImportError:
        if ext != ".wav":
            raise AudioUnsupportedOrCorruptError(
                f"Decoding {ext} requires soundfile/libsndfile.",
                details={"file_path": str(path), "extension": ext},
            ) from None
        channels_data, sr, channels, duration_sec, bit_depth = _decode_wav_stdlib(path)
        num_frames = len(channels_data[0])
        mono = [
            sum(channels_data[ch][i] for ch in range(channels)) / float(channels)
            for i in range(num_frames)
        ]
        peaks = compute_peaks_from_mono(mono, num_pairs=num_peak_pairs)
        metadata = AudioMetadata(
            filename=path.name,
            duration_sec=duration_sec,
            sample_rate=sr,
            channels=channels,
            mime_type=detect_mime_type(path),
            bit_depth=bit_depth,
            bitrate_kbps=None,
        )
        return metadata, peaks
    except Exception as exc:
        raise AudioUnsupportedOrCorruptError(
            f"Corrupt or unsupported audio file: {path.name}",
            details={"file_path": str(path), "reason": str(exc)},
        ) from exc


def write_wav_pcm24(
    path: Path,
    audio: Any,
    sample_rate: int = TARGET_SAMPLE_RATE,
) -> Path:
    """Write audio as 24-bit linear PCM WAV (soundfile with stdlib wave fallback)."""
    from alchemix.core.jobs import write_wav_pcm24 as _core_write_wav_pcm24

    return _core_write_wav_pcm24(path, audio, sample_rate=sample_rate)


class AudioService:
    """Disk-only audio validation, peak computation, and audio_id registry."""

    def __init__(self, *, peak_pairs: int = DEFAULT_PEAK_PAIRS) -> None:
        self.peak_pairs = max(MIN_PEAK_PAIRS, min(MAX_PEAK_PAIRS, int(peak_pairs)))
        self._records: dict[str, AudioRecord] = {}

    def load_audio(self, file_path: Path | str) -> AudioRecord:
        """Validate file_path, extract metadata + peaks, and register an audio_id."""
        path = Path(file_path)
        metadata, peaks = _read_audio_with_metadata(path, num_peak_pairs=self.peak_pairs)
        audio_id = uuid.uuid4().hex[:16]
        record = AudioRecord(
            audio_id=audio_id,
            file_path=path.resolve(),
            metadata=metadata,
            peaks=peaks,
        )
        self._records[audio_id] = record
        return record

    def register_result_track(self, file_path: Path | str) -> AudioRecord:
        """Register a generated output stem WAV in the audio_id registry."""
        return self.load_audio(file_path)

    def get_record(self, audio_id: str) -> AudioRecord | None:
        """Return the AudioRecord for audio_id, or None if not found."""
        return self._records.get(audio_id)

    def get_peaks(self, audio_id: str) -> dict[str, Any] | None:
        """Return the compact peaks payload for /api/v1/audio/{audio_id}/peaks."""
        record = self._records.get(audio_id)
        if record is None:
            return None
        return {
            "sample_rate": record.metadata.sample_rate,
            "duration_sec": round(record.metadata.duration_sec, 4),
            "points": list(record.peaks),
        }

    def load_stereo_float32(
        self,
        file_path: Path | str,
        target_sr: int = TARGET_SAMPLE_RATE,
    ) -> Any:
        """Decode and normalize audio to float32 stereo (2, N) at target_sr."""
        import numpy as np
        import soundfile as sf

        path = Path(file_path)
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        # Convert to (channels, samples)
        if data.shape[1] == 1:
            stereo = np.repeat(data, 2, axis=1).T
        elif data.shape[1] >= 2:
            stereo = data[:, :2].T
        else:
            raise AudioUnsupportedOrCorruptError(
                f"Audio file has zero channels: {path.name}",
                details={"file_path": str(path)},
            )
        if int(sr) != int(target_sr):
            from scipy import signal

            stereo = signal.resample_poly(stereo, target_sr, sr, axis=-1).astype(np.float32)
        return stereo


__all__ = [
    "DEFAULT_PEAK_PAIRS",
    "MAX_PEAK_PAIRS",
    "MIN_PEAK_PAIRS",
    "SUPPORTED_EXTENSIONS",
    "TARGET_SAMPLE_RATE",
    "AudioMetadata",
    "AudioRecord",
    "AudioService",
    "compute_peaks_from_mono",
    "detect_mime_type",
    "parse_byte_range",
    "write_wav_pcm24",
]
