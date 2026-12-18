"""Thin bootstrapper package for hardware detection and uv environment provisioning."""

from __future__ import annotations

from launcher.detect_hardware import (
    GPUAdapter,
    HardwareProfile,
    detect_hardware,
    evaluate_hardware_profile,
)

__all__ = [
    "GPUAdapter",
    "HardwareProfile",
    "detect_hardware",
    "evaluate_hardware_profile",
]
