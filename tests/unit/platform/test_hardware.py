"""Unit tests for stdlib hardware detection, serialization, caching, and import boundaries."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

import pytest
from scripts import build_local

from alchemix.core.runtime_backend import (
    get_cached_hardware_profile,
    reset_hardware_profile_cache,
)
from alchemix.platform.hardware import (
    HARDWARE_PROFILE_ENV_VAR,
    LINUX_KFD_FIX_CMD,
    WARN_LINUX_KFD_PERMISSIONS,
    WARN_NVIDIA_DRIVER_OUTDATED,
    WARN_ROCM_WINDOWS_WHEELS_PENDING,
    GPUAdapter,
    HardwareProfile,
    detect_hardware,
    evaluate_hardware_profile,
    is_ignored_adapter,
    is_rdna34_amd_gpu,
    is_windows_11,
    parse_compute_cap,
    parse_driver_major,
    parse_os_version_tuple,
)

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Hardware evaluation rules
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("os_name", "os_version"), [("windows", "10.0.22631"), ("linux", "6.8.0")])
def test_nvidia_outdated_driver_degrades_to_cpu_light(os_name: str, os_version: str) -> None:
    gpu = GPUAdapter("NVIDIA RTX 4070", "nvidia", 12.0, "535.98", True, 5120)

    profile = evaluate_hardware_profile(
        os_name=os_name,  # type: ignore[arg-type]
        arch="x86_64",
        os_version=os_version,
        cpu_cores_physical=8,
        ram_total_gb=32.0,
        gpus=[gpu],
    )

    assert profile.recommended_backend == "cpu"
    assert profile.allowed_modes == ("light",)
    assert "normal" in profile.mode_restrictions
    assert "studio" in profile.mode_restrictions
    assert profile.warnings[0]["code"] == WARN_NVIDIA_DRIVER_OUTDATED


@pytest.mark.parametrize(
    ("compute_cap", "expected_backend", "expected_modes"),
    [
        ("5.2", "cpu", ("light",)),
        ("6.1", "cpu", ("light",)),
        ("7.5", "cuda", ("light",)),
        ("8.9", "cuda", ("light",)),
    ],
)
def test_nvidia_compute_capability_threshold(
    compute_cap: str,
    expected_backend: str,
    expected_modes: tuple[str, ...],
) -> None:
    gpu = GPUAdapter("NVIDIA GPU", "nvidia", 4.0, "560.70", True, 5040, compute_cap=compute_cap)

    profile = evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
        cpu_cores_physical=8,
        ram_total_gb=16.0,
        gpus=[gpu],
    )

    assert profile.recommended_backend == expected_backend
    assert profile.allowed_modes == expected_modes


@pytest.mark.parametrize(
    ("vram_gb", "expected_modes", "expected_recommended", "expect_chunking_note"),
    [
        (4.0, ("light",), "light", False),
        (6.0, ("light", "normal"), "normal", False),
        (8.0, ("light", "normal", "studio"), "normal", True),
        (12.0, ("light", "normal", "studio"), "studio", False),
    ],
)
def test_cuda_vram_thresholds(
    vram_gb: float,
    expected_modes: tuple[str, ...],
    expected_recommended: str,
    expect_chunking_note: bool,
) -> None:
    gpu = GPUAdapter("NVIDIA RTX", "nvidia", vram_gb, "560.70", True, 5000)

    profile = evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
        cpu_cores_physical=8,
        ram_total_gb=32.0,
        gpus=[gpu],
    )

    assert profile.recommended_backend == "cuda"
    assert profile.allowed_modes == expected_modes
    assert profile.recommended_mode == expected_recommended
    if expect_chunking_note:
        assert "chunking" in profile.mode_restrictions["studio"].lower()
    else:
        assert "studio" not in profile.mode_restrictions or (
            "chunking" not in profile.mode_restrictions["studio"].lower()
        )


@pytest.mark.parametrize(
    ("gpu_name", "os_version", "expected_backend", "expected_modes"),
    [
        ("AMD Radeon RX 7800 XT", "10.0.22631", "rocm", ("light", "normal", "studio")),
        ("AMD Radeon RX 9070 XT", "10.0.26100", "rocm", ("light", "normal", "studio")),
        ("AMD Radeon RX 7900 XTX", "10.0.19045", "cpu", ("light",)),
        ("AMD Radeon RX 6700 XT", "10.0.22631", "cpu", ("light",)),
    ],
)
def test_windows_amd_rocm_eligibility(
    gpu_name: str,
    os_version: str,
    expected_backend: str,
    expected_modes: tuple[str, ...],
) -> None:
    gpu = GPUAdapter(gpu_name, "amd", 16.0, "24.10", True, 4160)

    profile = evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version=os_version,
        cpu_cores_physical=8,
        ram_total_gb=32.0,
        gpus=[gpu],
    )

    assert profile.recommended_backend == expected_backend
    assert profile.allowed_modes == expected_modes
    if expected_backend == "rocm":
        assert profile.warnings[0]["code"] == WARN_ROCM_WINDOWS_WHEELS_PENDING


def test_linux_amd_kfd_permissions_toggle_rocm_vs_cpu() -> None:
    amd = GPUAdapter("AMD Radeon RX 7900 XTX", "amd", 24.0, None, True, 4240)

    denied = evaluate_hardware_profile(
        os_name="linux",
        arch="x86_64",
        os_version="6.8.0",
        cpu_cores_physical=16,
        ram_total_gb=32.0,
        gpus=[amd],
        linux_kfd_accessible=False,
    )
    allowed = evaluate_hardware_profile(
        os_name="linux",
        arch="x86_64",
        os_version="6.8.0",
        cpu_cores_physical=16,
        ram_total_gb=32.0,
        gpus=[amd],
        linux_kfd_accessible=True,
    )

    assert denied.recommended_backend == "cpu"
    assert denied.allowed_modes == ("light",)
    assert denied.warnings[0]["code"] == WARN_LINUX_KFD_PERMISSIONS
    assert denied.warnings[0]["actionable_cmd"] == LINUX_KFD_FIX_CMD
    assert allowed.recommended_backend == "rocm"
    assert allowed.allowed_modes == ("light", "normal", "studio")
    assert allowed.recommended_mode == "studio"
    assert allowed.warnings == ()


def test_intel_arc_selected_over_igpu_and_ignored_software_adapters() -> None:
    basic = GPUAdapter("Microsoft Basic Render Driver", "unknown", 0.0, None, False, 100)
    llvmpipe = GPUAdapter("llvmpipe (LLVM 15.0.7)", "unknown", 0.0, None, False, 100)
    igpu = GPUAdapter("Intel UHD Graphics 770", "intel", 0.0, "31.0", False, 1000)
    arc = GPUAdapter("Intel Arc A770", "intel", 16.0, "32.0", True, 3160)

    profile = evaluate_hardware_profile(
        os_name="windows",
        arch="x86_64",
        os_version="10.0.22631",
        cpu_cores_physical=12,
        ram_total_gb=32.0,
        gpus=[basic, llvmpipe, igpu, arc],
    )

    assert profile.selected_gpu == arc
    assert profile.recommended_backend == "xpu"
    assert profile.allowed_modes == ("light", "normal", "studio")
    assert profile.recommended_mode == "studio"
    assert all(not is_ignored_adapter(g.name) for g in profile.gpus)


@pytest.mark.parametrize(
    ("arch", "os_version", "ram_gb", "expected_backend", "expected_modes", "expected_rec"),
    [
        ("arm64", "14.5", 8.0, "macos", ("light",), "light"),
        ("arm64", "14.5", 16.0, "macos", ("light", "normal"), "normal"),
        ("arm64", "14.5", 24.0, "macos", ("light", "normal", "studio"), "normal"),
        ("arm64", "14.5", 32.0, "macos", ("light", "normal", "studio"), "studio"),
        ("x86_64", "14.5", 32.0, "cpu", ("light",), "light"),
        ("arm64", "13.6", 32.0, "cpu", ("light",), "light"),
    ],
)
def test_macos_memory_tiers_and_legacy_fallback(
    arch: str,
    os_version: str,
    ram_gb: float,
    expected_backend: str,
    expected_modes: tuple[str, ...],
    expected_rec: str,
) -> None:
    profile = evaluate_hardware_profile(
        os_name="macos",
        arch=arch,  # type: ignore[arg-type]
        os_version=os_version,
        cpu_cores_physical=10,
        ram_total_gb=ram_gb,
        gpus=[],
    )

    assert profile.recommended_backend == expected_backend
    assert profile.allowed_modes == expected_modes
    assert profile.recommended_mode == expected_rec


def test_hardware_parsing_helpers() -> None:
    assert is_ignored_adapter("Microsoft Basic Render Driver") is True
    assert is_ignored_adapter("NVIDIA GeForce RTX 4070") is False
    assert parse_driver_major("560.70") == 560
    assert parse_driver_major(None) is None
    assert parse_compute_cap("8.6") == (8, 6)
    assert parse_compute_cap("invalid") is None
    assert is_windows_11("10.0.22631") is True
    assert is_windows_11("10.0.19045") is False
    assert is_rdna34_amd_gpu("AMD Radeon RX 7900 XTX") is True
    assert is_rdna34_amd_gpu("AMD Radeon RX 6700 XT") is False
    assert parse_os_version_tuple("14.5.1") == (14, 5, 1)


# ---------------------------------------------------------------------------
# JSON / dict serialization & validation
# ---------------------------------------------------------------------------


def test_hardware_profile_json_roundtrip_with_gpu(sample_hardware_profile: HardwareProfile) -> None:
    raw = sample_hardware_profile.to_json()

    restored = HardwareProfile.from_json(raw)

    assert restored == sample_hardware_profile


def test_hardware_profile_json_roundtrip_without_gpu(cpu_hardware_profile: HardwareProfile) -> None:
    raw = cpu_hardware_profile.to_json()

    restored = HardwareProfile.from_json(raw)

    assert restored == cpu_hardware_profile
    assert restored.selected_gpu is None


@pytest.mark.parametrize(
    "raw_json",
    [
        "{not-json",
        "[]",
        "{}",
        "null",
    ],
)
def test_hardware_profile_from_json_rejects_invalid_payloads(raw_json: str) -> None:
    with pytest.raises(ValueError):
        HardwareProfile.from_json(raw_json)


def test_hardware_profile_from_dict_rejects_invalid_fields(
    sample_hardware_profile: HardwareProfile,
) -> None:
    base = sample_hardware_profile.to_dict()

    bad_cases = [
        {**base, "os_name": "solaris"},
        {**base, "arch": "mips"},
        {**base, "recommended_backend": "tpu"},
        {**base, "recommended_mode": "ultra"},
        {**base, "allowed_modes": ["ultra"]},
        {**base, "cpu_cores_physical": 0},
        {**base, "cpu_cores_physical": True},
        {**base, "ram_total_gb": float("nan")},
        {**base, "ram_total_gb": -1.0},
        {**base, "gpus": [{"name": "x", "vendor": "unknown", "vram_gb": -2.0}]},
        {**base, "warnings": [{"code": 123}]},
        {**base, "mode_restrictions": {"normal": 42}},
    ]

    for payload in bad_cases:
        with pytest.raises(ValueError):
            HardwareProfile.from_dict(payload)


# ---------------------------------------------------------------------------
# Cached hardware profile environment reuse vs fallback
# ---------------------------------------------------------------------------


def test_get_cached_hardware_profile_reuses_env_without_probing(
    sample_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
    clean_hardware_cache: object,
) -> None:
    del clean_hardware_cache
    monkeypatch.setenv(HARDWARE_PROFILE_ENV_VAR, sample_hardware_profile.to_json())
    probe_calls = 0

    def fail_probe() -> HardwareProfile:
        nonlocal probe_calls
        probe_calls += 1
        raise AssertionError("detect_hardware should not be called when env payload is valid")

    monkeypatch.setattr("alchemix.core.runtime_backend.detect_hardware", fail_probe)

    first = get_cached_hardware_profile()
    second = get_cached_hardware_profile()

    assert first == sample_hardware_profile
    assert second is first
    assert probe_calls == 0


def test_get_cached_hardware_profile_falls_back_when_env_missing(
    sample_hardware_profile: HardwareProfile,
    cpu_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
    clean_hardware_cache: object,
) -> None:
    del clean_hardware_cache
    monkeypatch.delenv(HARDWARE_PROFILE_ENV_VAR, raising=False)
    responses = iter([sample_hardware_profile, cpu_hardware_profile])
    calls = 0

    def fake_detect() -> HardwareProfile:
        nonlocal calls
        calls += 1
        return next(responses)

    monkeypatch.setattr("alchemix.core.runtime_backend.detect_hardware", fake_detect)

    first = get_cached_hardware_profile()
    second = get_cached_hardware_profile()
    reset_hardware_profile_cache()
    third = get_cached_hardware_profile()

    assert first == sample_hardware_profile
    assert second is first
    assert third == cpu_hardware_profile
    assert calls == 2


def test_get_cached_hardware_profile_warns_and_falls_back_on_corrupt_env(
    cpu_hardware_profile: HardwareProfile,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    clean_hardware_cache: object,
) -> None:
    del clean_hardware_cache
    monkeypatch.setenv(HARDWARE_PROFILE_ENV_VAR, "{corrupt-json")
    monkeypatch.setattr(
        "alchemix.core.runtime_backend.detect_hardware",
        lambda: cpu_hardware_profile,
    )

    with caplog.at_level(logging.WARNING, logger="alchemix.core.runtime_backend"):
        profile = get_cached_hardware_profile()

    assert profile == cpu_hardware_profile
    assert HARDWARE_PROFILE_ENV_VAR in caplog.text


def test_detect_hardware_logs_cim_json_warning_and_summary_without_writing_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("alchemix.platform.hardware.platform.system", lambda: "Windows")
    monkeypatch.setattr("alchemix.platform.hardware.platform.machine", lambda: "AMD64")
    monkeypatch.setattr("alchemix.platform.hardware.platform.version", lambda: "10.0.22631")

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        if any("Win32_VideoController" in part for part in cmd):
            return subprocess.CompletedProcess(cmd, 0, stdout="{not-valid-json", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="missing")

    monkeypatch.setattr("alchemix.platform.hardware.subprocess.run", fake_run)

    with caplog.at_level(logging.INFO, logger="alchemix.platform.hardware"):
        profile = detect_hardware()

    assert profile.recommended_backend == "cpu"
    assert "Invalid JSON from Win32_VideoController probe" in caplog.text
    assert "recommended_backend=" in caplog.text
    assert "allowed_modes=" in caplog.text
    assert list(tmp_path.rglob("*")) == []


# ---------------------------------------------------------------------------
# AST architectural boundary guardian tests
# ---------------------------------------------------------------------------


def test_repo_stdlib_boundary_passes(repo_root: Path) -> None:
    violations = build_local.validate_platform_stdlib_boundary(repo_root)

    assert violations == []


def test_stdlib_boundary_detects_third_party_import_in_platform(tmp_path: Path) -> None:
    platform_file = tmp_path / "src" / "alchemix" / "platform" / "hardware.py"
    platform_file.parent.mkdir(parents=True)
    platform_file.write_text("import numpy\n", encoding="utf-8")

    violations = build_local.validate_platform_stdlib_boundary(tmp_path)

    assert any("numpy" in item for item in violations)


def test_stdlib_boundary_detects_core_import_in_platform(tmp_path: Path) -> None:
    platform_file = tmp_path / "src" / "alchemix" / "platform" / "logging_base.py"
    platform_file.parent.mkdir(parents=True)
    platform_file.write_text("from alchemix.core import config\n", encoding="utf-8")

    violations = build_local.validate_platform_stdlib_boundary(tmp_path)

    assert any("alchemix.core" in item for item in violations)


def test_stdlib_boundary_detects_non_stdlib_import_in_package_init(tmp_path: Path) -> None:
    init_file = tmp_path / "src" / "alchemix" / "__init__.py"
    init_file.parent.mkdir(parents=True)
    init_file.write_text("import fastapi\n", encoding="utf-8")

    violations = build_local.validate_platform_stdlib_boundary(tmp_path)

    assert any("fastapi" in item for item in violations)


def test_stdlib_boundary_detects_launcher_import_from_src_alchemix(tmp_path: Path) -> None:
    app_file = tmp_path / "src" / "alchemix" / "core" / "runtime_backend.py"
    app_file.parent.mkdir(parents=True)
    app_file.write_text("from launcher.bootstrap import bootstrap_environment\n", encoding="utf-8")

    violations = build_local.validate_platform_stdlib_boundary(tmp_path)

    assert any("launcher.bootstrap" in item for item in violations)


def test_stdlib_boundary_allows_launcher_to_import_platform_only(tmp_path: Path) -> None:
    launcher_ok = tmp_path / "launcher" / "entrypoint.py"
    launcher_ok.parent.mkdir(parents=True)
    launcher_ok.write_text(
        "import os\nfrom alchemix.platform.hardware import HardwareProfile\n",
        encoding="utf-8",
    )
    launcher_bad = tmp_path / "launcher" / "bad.py"
    launcher_bad.write_text("import requests\n", encoding="utf-8")

    violations = build_local.validate_platform_stdlib_boundary(tmp_path)

    assert len(violations) == 1
    assert "requests" in violations[0]


def test_build_local_cli_check_stdlib_boundary_exits_zero(repo_root: Path) -> None:
    completed = subprocess.run(
        [sys.executable, str(repo_root / "scripts" / "build_local.py"), "--check-stdlib-boundary"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )

    assert completed.returncode == 0
    assert "OK:" in completed.stdout
