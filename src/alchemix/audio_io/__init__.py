"""Audio validation, metadata, waveform peaks, and PCM_24 WAV I/O."""

from __future__ import annotations

from alchemix.audio_io.audio import (
    DEFAULT_PEAK_PAIRS,
    MAX_PEAK_PAIRS,
    MIN_PEAK_PAIRS,
    SUPPORTED_EXTENSIONS,
    TARGET_SAMPLE_RATE,
    AudioMetadata,
    AudioRecord,
    AudioService,
    compute_peaks_from_mono,
    detect_mime_type,
    parse_byte_range,
    write_wav_pcm24,
)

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
