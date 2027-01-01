"""Shared pytest fixtures for Alchemix unit, launcher, and integration tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from alchemix.core.config import ConfigManager
from alchemix.core.runtime_backend import reset_hardware_profile_cache
from alchemix.platform.hardware import GPUAdapter, HardwareProfile, evaluate_hardware_profile


@pytest.fixture
def repo_root() -> Path:
    """Return the repository root directory."""
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    """Create and return an isolated data directory under ``tmp_path``."""
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


@pytest.fixture
def models_dir(tmp_data_dir: Path) -> Path:
    """Create and return an isolated models directory under ``tmp_data_dir``."""
    target = tmp_data_dir / "models"
    target.mkdir(parents=True, exist_ok=True)
    return target


@pytest.fixture
def logs_dir(tmp_data_dir: Path) -> Path:
    """Return an isolated logs directory path under ``tmp_data_dir``."""
    return tmp_data_dir / "logs"


@pytest.fixture
def config_manager(tmp_data_dir: Path) -> ConfigManager:
    """Return a ``ConfigManager`` backed by an isolated ``config.json``."""
    return ConfigManager(config_path=tmp_data_dir / "config.json")


@pytest.fixture
def sample_gpu_adapter() -> GPUAdapter:
    """Return a representative discrete NVIDIA GPU adapter."""
    return GPUAdapter(
        name="NVIDIA GeForce RTX 4070",
        vendor="nvidia",
        vram_gb=12.0,
        driver_version="560.70",
        is_discrete=True,
        score=5120,
        compute_cap="8.9",
    )


@pytest.fixture
def sample_hardware_profile(sample_gpu_adapter: GPUAdapter) -> HardwareProfile:
    """Return a deterministic CUDA-capable Windows 11 hardware profile."""
    return evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
        cpu_cores_physical=8,
        ram_total_gb=32.0,
        gpus=[sample_gpu_adapter],
    )


@pytest.fixture
def cpu_hardware_profile() -> HardwareProfile:
    """Return a deterministic CPU-only Windows 11 hardware profile."""
    return evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
        cpu_cores_physical=8,
        ram_total_gb=16.0,
        gpus=[],
    )


@pytest.fixture
def clean_hardware_cache() -> Iterator[None]:
    """Reset the process-wide hardware profile cache before and after a test."""
    reset_hardware_profile_cache()
    yield
    reset_hardware_profile_cache()
