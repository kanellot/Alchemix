"""Inference backend protocol, router, and multi-runtime adapters."""

from __future__ import annotations

from alchemix.engines.base import (
    BackendName,
    HardwareBackend,
    InferenceBackend,
    ModeId,
    ModelSpec,
    ProgressCallback,
    TaskType,
)
from alchemix.engines.mlx_backend import MLXBackend
from alchemix.engines.openvino_backend import OpenVINOBackend
from alchemix.engines.ort_backend import STFT_OUTSIDE_ONNX, ORTBackend
from alchemix.engines.pytorch_backend import PyTorchBackend
from alchemix.engines.router import BackendFactory, InferenceRouter

__all__ = [
    "STFT_OUTSIDE_ONNX",
    "BackendFactory",
    "BackendName",
    "HardwareBackend",
    "InferenceBackend",
    "InferenceRouter",
    "MLXBackend",
    "ModeId",
    "ModelSpec",
    "ORTBackend",
    "OpenVINOBackend",
    "ProgressCallback",
    "PyTorchBackend",
    "TaskType",
]
