"""Zero-dependency hardware detection and mode eligibility rules (SPEC-TECH §§2.2, 3.4)."""

from __future__ import annotations

import ctypes
import json
import logging
import os
import platform
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, TypedDict

logger = logging.getLogger("alchemix.launcher.detect_hardware")

ModeId = Literal["light", "normal", "studio"]
BackendId = Literal["cuda", "rocm", "xpu", "macos", "cpu"]
OsName = Literal["windows", "linux", "macos"]
ArchName = Literal["x86_64", "arm64"]
GpuVendor = Literal["nvidia", "amd", "intel", "apple", "unknown"]

WARN_NVIDIA_DRIVER_OUTDATED = "WARN_NVIDIA_DRIVER_OUTDATED"
WARN_LINUX_KFD_PERMISSIONS = "WARN_LINUX_KFD_PERMISSIONS"
WARN_ROCM_WINDOWS_WHEELS_PENDING = "WARN_ROCM_WINDOWS_WHEELS_PENDING"

MIN_NVIDIA_DRIVER_MAJOR = 550
MIN_CUDA_COMPUTE_CAP: tuple[int, int] = (7, 5)
WIN11_MIN_BUILD = 22000
LINUX_KFD_PATH = "/dev/kfd"
LINUX_KFD_FIX_CMD = "sudo usermod -aG render,video $USER"
_BASIC_RENDER_RE = re.compile(r"microsoft\s+basic\s+render|llvmpipe|software", re.IGNORECASE)
_DRIVER_MAJOR_RE = re.compile(r"(\d+)")
_COMPUTE_CAP_RE = re.compile(r"^(\d+)\.(\d+)$")
_INTEL_DISCRETE_RE = re.compile(r"\barc\b|a[3-7]\d{2}|b[5-9]\d{2}", re.IGNORECASE)
_AMD_IGPU_RE = re.compile(
    r"radeon\s*\(?\s*tm\s*\)?\s*graphics|vega\s+\d+|radeon\s+\d{3}m\b",
    re.IGNORECASE,
)
_AMD_RDNA34_RE = re.compile(
    r"\brx\s*[79]\d{3}(?:xtx?|gre|m|s)?\b"
    r"|\b(?:pro\s*)?w7\d{3}\b"
    r"|\b(?:pro\s*)?r9\d{3}\b"
    r"|\bai\s+pro\b"
    r"|\bradeon\s*(?:\(\s*tm\s*\)\s*)?8\d{2,3}[ms]?\b"
    r"|\bryzen\s+ai\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GPUAdapter:
    """Detected graphics adapter metadata."""

    name: str
    vendor: GpuVendor
    vram_gb: float
    driver_version: str | None
    is_discrete: bool
    score: int
    compute_cap: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "vendor": self.vendor,
            "vram_gb": self.vram_gb,
            "driver_version": self.driver_version,
            "is_discrete": self.is_discrete,
            "score": self.score,
            "compute_cap": self.compute_cap,
        }


@dataclass(frozen=True)
class HardwareProfile:
    """Serializable hardware profile and deterministic mode eligibility rules."""

    os_name: OsName
    arch: ArchName
    os_version: str
    cpu_cores_physical: int
    ram_total_gb: float
    gpus: tuple[GPUAdapter, ...]
    selected_gpu: GPUAdapter | None
    recommended_backend: BackendId
    allowed_modes: tuple[ModeId, ...]
    recommended_mode: ModeId
    warnings: tuple[dict[str, str], ...]
    mode_restrictions: dict[ModeId, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "os_name": self.os_name,
            "arch": self.arch,
            "os_version": self.os_version,
            "cpu_cores_physical": self.cpu_cores_physical,
            "ram_total_gb": self.ram_total_gb,
            "gpus": [gpu.to_dict() for gpu in self.gpus],
            "selected_gpu": self.selected_gpu.to_dict() if self.selected_gpu is not None else None,
            "recommended_backend": self.recommended_backend,
            "allowed_modes": list(self.allowed_modes),
            "recommended_mode": self.recommended_mode,
            "warnings": [dict(w) for w in self.warnings],
            "mode_restrictions": dict(self.mode_restrictions),
        }


def is_ignored_adapter(name: str) -> bool:
    """Return True for software fallback adapters such as Microsoft Basic Render Driver."""
    return bool(_BASIC_RENDER_RE.search(name or ""))


def parse_driver_major(driver_version: str | None) -> int | None:
    """Extract the major version integer from a driver version string."""
    if not driver_version:
        return None
    match = _DRIVER_MAJOR_RE.search(driver_version.strip())
    if not match:
        return None
    return int(match.group(1))


def parse_compute_cap(compute_cap: str | None) -> tuple[int, int] | None:
    """Parse an NVIDIA CUDA compute capability string (e.g. '8.6') into (major, minor)."""
    if not compute_cap:
        return None
    match = _COMPUTE_CAP_RE.match(compute_cap.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)))


def is_windows_11(os_version: str) -> bool:
    """Return True if a Windows version string corresponds to Windows 11 (build >= 22000)."""
    ver = (os_version or "").strip()
    if not ver:
        return False
    parts = parse_os_version_tuple(ver)
    if len(parts) >= 3 and parts[0] == 10:
        return parts[2] >= WIN11_MIN_BUILD
    if parts and parts[0] >= 11:
        return True
    return bool(re.search(r"\b11\b", ver))


def is_rdna34_amd_gpu(name: str) -> bool:
    """Return True for AMD RDNA 3/4 GPUs and Ryzen AI / Radeon 8xx APUs."""
    return bool(_AMD_RDNA34_RE.search(name or ""))


def parse_os_version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse a dotted OS version string (e.g. '14.5.1') into an integer tuple."""
    parts: list[int] = []
    for token in re.findall(r"\d+", version_str or ""):
        parts.append(int(token))
    return tuple(parts) or (0,)


def _score_gpu(vendor: GpuVendor, is_discrete: bool, vram_gb: float) -> int:
    """Rank adapters: NVIDIA dGPU > AMD dGPU > Intel Arc dGPU > Apple Silicon > iGPU."""
    vram_bonus = int(min(vram_gb, 128.0) * 10)
    if vendor == "nvidia" and is_discrete:
        return 5000 + vram_bonus
    if vendor == "amd" and is_discrete:
        return 4000 + vram_bonus
    if vendor == "intel" and is_discrete:
        return 3000 + vram_bonus
    if vendor == "apple":
        return 2500 + vram_bonus
    if is_discrete:
        return 2000 + vram_bonus
    if vendor == "nvidia":
        return 1200 + vram_bonus
    if vendor == "amd":
        return 1100 + vram_bonus
    if vendor == "intel":
        return 1000 + vram_bonus
    return 500 + vram_bonus


def _make_adapter(
    name: str,
    vendor: GpuVendor,
    vram_gb: float,
    driver_version: str | None = None,
    *,
    is_discrete: bool | None = None,
    compute_cap: str | None = None,
) -> GPUAdapter:
    clean_name = name.strip() or "Unknown GPU"
    clean_vram = max(0.0, float(vram_gb))
    if is_discrete is None:
        if vendor == "nvidia":
            inferred_discrete = True
        elif vendor == "apple":
            inferred_discrete = False
        elif vendor == "intel":
            inferred_discrete = bool(_INTEL_DISCRETE_RE.search(clean_name))
        elif vendor == "amd":
            inferred_discrete = clean_vram >= 2.0 and not bool(_AMD_IGPU_RE.search(clean_name))
        else:
            inferred_discrete = clean_vram >= 2.0
    else:
        inferred_discrete = is_discrete
    return GPUAdapter(
        name=clean_name,
        vendor=vendor,
        vram_gb=round(clean_vram, 2),
        driver_version=driver_version.strip() if driver_version else None,
        is_discrete=inferred_discrete,
        score=_score_gpu(vendor, inferred_discrete, clean_vram),
        compute_cap=compute_cap.strip() if compute_cap else None,
    )


def _select_best_gpu(
    gpus: Sequence[GPUAdapter],
) -> tuple[tuple[GPUAdapter, ...], GPUAdapter | None]:
    filtered: list[GPUAdapter] = []
    for gpu in gpus:
        if is_ignored_adapter(gpu.name):
            logger.debug("Ignoring software/fallback GPU adapter: %r", gpu.name)
            continue
        filtered.append(gpu)
    normalized = [
        GPUAdapter(
            name=gpu.name,
            vendor=gpu.vendor,
            vram_gb=max(0.0, float(gpu.vram_gb)),
            driver_version=gpu.driver_version,
            is_discrete=gpu.is_discrete,
            score=gpu.score if gpu.score else _score_gpu(gpu.vendor, gpu.is_discrete, gpu.vram_gb),
            compute_cap=gpu.compute_cap,
        )
        for gpu in filtered
    ]
    if not normalized:
        return (), None
    ordered = sorted(
        normalized,
        key=lambda g: (1 if g.is_discrete else 0, g.score, g.vram_gb),
        reverse=True,
    )
    return tuple(ordered), ordered[0]


def _evaluate_vram_modes(
    backend: BackendId,
    vram_gb: float,
    is_discrete: bool,
) -> tuple[tuple[ModeId, ...], ModeId, dict[ModeId, str]]:
    restrictions: dict[ModeId, str] = {}

    if backend == "cpu":
        restrictions["normal"] = (
            "Normal mode requires a dedicated GPU with at least 6 GB VRAM (current backend: CPU)."
        )
        restrictions["studio"] = (
            "Studio mode requires a dedicated GPU with at least 8 GB VRAM (current backend: CPU)."
        )
        return ("light",), "light", restrictions

    effective_vram = vram_gb if is_discrete else min(vram_gb, 0.0)

    if effective_vram < 6.0:
        restrictions["normal"] = (
            f"Normal mode requires a dedicated GPU with at least 6 GB VRAM "
            f"(detected: {vram_gb:.1f} GB)."
        )
        restrictions["studio"] = (
            f"Studio mode requires a dedicated GPU with at least 8 GB VRAM "
            f"(detected: {vram_gb:.1f} GB)."
        )
        return ("light",), "light", restrictions

    if effective_vram < 8.0:
        restrictions["studio"] = (
            f"Studio mode requires at least 8 GB VRAM for BS-RoFormer-SW 6-stem "
            f"(detected: {vram_gb:.1f} GB)."
        )
        return ("light", "normal"), "normal", restrictions

    if effective_vram < 12.0:
        restrictions["studio"] = (
            f"Enabled with automatic chunking to fit {vram_gb:.1f} GB VRAM (< 12 GB)."
        )
        return ("light", "normal", "studio"), "normal", restrictions

    return ("light", "normal", "studio"), "studio", restrictions


def _evaluate_macos_modes(
    arch: ArchName,
    os_version: str,
    ram_total_gb: float,
) -> tuple[BackendId, tuple[ModeId, ...], ModeId, dict[ModeId, str]]:
    restrictions: dict[ModeId, str] = {}
    version_tuple = parse_os_version_tuple(os_version)

    if arch != "arm64" or version_tuple[0] < 14:
        reason = (
            "Requires Apple Silicon (arm64) with macOS 14.0+ for PyTorch MPS acceleration "
            f"(detected: {arch}, macOS {os_version})."
        )
        restrictions["normal"] = reason
        restrictions["studio"] = reason
        return "cpu", ("light",), "light", restrictions

    if ram_total_gb < 16.0:
        restrictions["normal"] = (
            f"Normal mode requires at least 16 GB unified memory (detected: {ram_total_gb:.0f} GB)."
        )
        restrictions["studio"] = (
            f"Studio mode requires at least 24 GB unified memory (detected: {ram_total_gb:.0f} GB)."
        )
        return "macos", ("light",), "light", restrictions

    if ram_total_gb < 24.0:
        restrictions["studio"] = (
            f"Studio mode requires at least 24 GB unified memory (detected: {ram_total_gb:.0f} GB)."
        )
        return "macos", ("light", "normal"), "normal", restrictions

    if ram_total_gb < 32.0:
        restrictions["studio"] = (
            "Enabled with conservative chunking to fit "
            f"{ram_total_gb:.0f} GB unified memory (< 32 GB)."
        )
        return "macos", ("light", "normal", "studio"), "normal", restrictions

    return "macos", ("light", "normal", "studio"), "studio", restrictions


def _log_profile_summary(profile: HardwareProfile) -> None:
    gpu_summary = [
        f"{g.name} ({g.vendor}, {g.vram_gb:.1f}GB, "
        f"discrete={g.is_discrete}, driver={g.driver_version})"
        for g in profile.gpus
    ]
    selected_name = profile.selected_gpu.name if profile.selected_gpu is not None else None
    logger.info(
        "Hardware detected: os=%s arch=%s gpus=%s selected_gpu=%r recommended_backend=%s "
        "allowed_modes=%s recommended_mode=%s warnings=%s mode_restrictions=%s",
        profile.os_name,
        profile.arch,
        gpu_summary,
        selected_name,
        profile.recommended_backend,
        list(profile.allowed_modes),
        profile.recommended_mode,
        [w.get("code") for w in profile.warnings],
        profile.mode_restrictions,
    )


def evaluate_hardware_profile(
    *,
    os_name: OsName,
    arch: ArchName,
    os_version: str,
    cpu_cores_physical: int,
    ram_total_gb: float,
    gpus: Sequence[GPUAdapter],
    linux_kfd_accessible: bool | None = None,
) -> HardwareProfile:
    """Pure, deterministic hardware evaluator implementing SPEC-TECH §§2.2 and 3.4."""
    ordered_gpus, selected_gpu = _select_best_gpu(gpus)
    warnings: list[dict[str, str]] = []
    cores = max(1, int(cpu_cores_physical))
    ram_gb = max(0.0, round(float(ram_total_gb), 2))

    if os_name == "macos":
        backend, allowed_modes, recommended_mode, restrictions = _evaluate_macos_modes(
            arch=arch,
            os_version=os_version,
            ram_total_gb=ram_gb,
        )
        profile = HardwareProfile(
            os_name=os_name,
            arch=arch,
            os_version=os_version,
            cpu_cores_physical=cores,
            ram_total_gb=ram_gb,
            gpus=ordered_gpus,
            selected_gpu=selected_gpu,
            recommended_backend=backend,
            allowed_modes=allowed_modes,
            recommended_mode=recommended_mode,
            warnings=tuple(warnings),
            mode_restrictions=restrictions,
        )
        _log_profile_summary(profile)
        return profile

    backend = "cpu"
    cpu_reason_override: str | None = None
    if selected_gpu is not None:
        vendor = selected_gpu.vendor
        if vendor == "nvidia":
            cc = parse_compute_cap(selected_gpu.compute_cap)
            driver_major = parse_driver_major(selected_gpu.driver_version)
            if cc is not None and cc < MIN_CUDA_COMPUTE_CAP:
                backend = "cpu"
                cpu_reason_override = (
                    "Requires Turing (sm_75) or newer GPU for CUDA 13.0 "
                    f"(detected compute capability {selected_gpu.compute_cap})."
                )
            elif driver_major is not None and driver_major < MIN_NVIDIA_DRIVER_MAJOR:
                warnings.append(
                    {
                        "code": WARN_NVIDIA_DRIVER_OUTDATED,
                        "i18n_key": "errors.warn_nvidia_driver_outdated",
                        "actionable_cmd": (
                            f"Update NVIDIA driver to >= {MIN_NVIDIA_DRIVER_MAJOR} "
                            f"(detected: {selected_gpu.driver_version})."
                        ),
                    }
                )
                backend = "cpu"
            else:
                backend = "cuda"
        elif vendor == "amd":
            if os_name == "windows":
                if is_windows_11(os_version) and is_rdna34_amd_gpu(selected_gpu.name):
                    backend = "rocm"
                    warnings.append(
                        {
                            "code": WARN_ROCM_WINDOWS_WHEELS_PENDING,
                            "i18n_key": "errors.warn_rocm_windows_wheels_pending",
                            "message": (
                                "AMD RDNA 3/4 detected on Windows 11. Native Windows ROCm wheels "
                                "are planned for a future update; CPU fallback may apply until "
                                "available."
                            ),
                        }
                    )
                else:
                    backend = "cpu"
                    if not is_windows_11(os_version):
                        cpu_reason_override = (
                            "AMD ROCm on Windows requires Windows 11 and an RDNA 3/4 GPU "
                            "(falling back to CPU; light mode only)."
                        )
                    else:
                        cpu_reason_override = (
                            "AMD GPU is older than RDNA 3/4 and not supported by ROCm on "
                            "Windows (falling back to CPU; light mode only)."
                        )
            else:
                has_kfd = linux_kfd_accessible
                if has_kfd is None:
                    has_kfd = os.access(LINUX_KFD_PATH, os.R_OK | os.W_OK)
                if has_kfd:
                    backend = "rocm"
                else:
                    warnings.append(
                        {
                            "code": WARN_LINUX_KFD_PERMISSIONS,
                            "i18n_key": "errors.warn_linux_kfd_permissions",
                            "actionable_cmd": LINUX_KFD_FIX_CMD,
                        }
                    )
                    backend = "cpu"
        elif vendor == "intel":
            if selected_gpu.is_discrete or "core ultra" in selected_gpu.name.lower():
                backend = "xpu"
            else:
                backend = "cpu"
        else:
            backend = "cpu"

    vram_gb = selected_gpu.vram_gb if selected_gpu is not None else 0.0
    is_discrete = selected_gpu.is_discrete if selected_gpu is not None else False
    allowed_modes, recommended_mode, restrictions = _evaluate_vram_modes(
        backend=backend,
        vram_gb=vram_gb,
        is_discrete=is_discrete,
    )
    if backend == "cpu" and cpu_reason_override:
        restrictions["normal"] = cpu_reason_override
        restrictions["studio"] = cpu_reason_override

    profile = HardwareProfile(
        os_name=os_name,
        arch=arch,
        os_version=os_version,
        cpu_cores_physical=cores,
        ram_total_gb=ram_gb,
        gpus=ordered_gpus,
        selected_gpu=selected_gpu,
        recommended_backend=backend,
        allowed_modes=allowed_modes,
        recommended_mode=recommended_mode,
        warnings=tuple(warnings),
        mode_restrictions=restrictions,
    )
    _log_profile_summary(profile)
    return profile


class _WindowsSubprocessKwargs(TypedDict, total=False):
    creationflags: int


def _windows_subprocess_kwargs() -> _WindowsSubprocessKwargs:
    """Hide console windows for child processes on Windows."""
    if sys.platform == "win32":
        return {"creationflags": int(getattr(subprocess, "CREATE_NO_WINDOW", 0))}
    return {}


def _run_cmd(args: Sequence[str], timeout: float = 5.0) -> str | None:
    try:
        completed = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            **_windows_subprocess_kwargs(),
        )
    except subprocess.TimeoutExpired:
        logger.warning("Hardware probe command timed out after %.1fs: %s", timeout, list(args))
        return None
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Hardware probe command failed: %s (%s)", list(args), exc)
        return None
    if completed.returncode != 0:
        logger.debug(
            "Hardware probe command exited %d: %s (stderr=%s)",
            completed.returncode,
            list(args),
            (completed.stderr or "").strip()[:240],
        )
        return None
    output = completed.stdout.strip()
    return output or None


def _detect_os_name() -> OsName:
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    if system == "darwin":
        return "macos"
    return "linux"


def _detect_arch() -> ArchName:
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    return "x86_64"


def _detect_ram_total_gb(os_name: OsName) -> float:
    if os_name == "windows":
        try:

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MemoryStatusEx()
            stat.dwLength = ctypes.sizeof(_MemoryStatusEx)
            windll = getattr(ctypes, "windll", None)
            if windll is not None and windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return float(stat.ullTotalPhys) / (1024**3)
        except Exception as exc:
            logger.warning("Failed to detect Windows RAM total via GlobalMemoryStatusEx: %s", exc)
    elif os_name == "macos":
        out = _run_cmd(["sysctl", "-n", "hw.memsize"])
        if out and out.isdigit():
            return int(out) / (1024**3)
    else:
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        return int(parts[1]) / (1024**2)
    logger.warning("Could not detect total RAM for os=%s; falling back to 8.0 GB", os_name)
    return 8.0


def _probe_nvidia_smi() -> list[GPUAdapter]:
    out = _run_cmd(
        [
            "nvidia-smi",
            "--query-gpu=name,memory.total,driver_version,compute_cap",
            "--format=csv,noheader,nounits",
        ]
    )
    if not out:
        out = _run_cmd(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,driver_version",
                "--format=csv,noheader,nounits",
            ]
        )
    if not out:
        return []
    adapters: list[GPUAdapter] = []
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        name, mem_mb_str, driver = parts[0], parts[1], parts[2]
        compute_cap = parts[3] if len(parts) >= 4 and parts[3] else None
        try:
            vram_gb = float(mem_mb_str) / 1024.0
        except ValueError:
            vram_gb = 0.0
        adapters.append(
            _make_adapter(
                name,
                "nvidia",
                vram_gb,
                driver_version=driver,
                is_discrete=True,
                compute_cap=compute_cap,
            )
        )
    return adapters


def _probe_windows_cim_gpus() -> list[GPUAdapter]:
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        (
            "Get-CimInstance Win32_VideoController | "
            "Select-Object Name,AdapterRAM,DriverVersion | ConvertTo-Json -Compress"
        ),
    ]
    out = _run_cmd(cmd, timeout=8.0)
    if not out:
        return []
    try:
        parsed = json.loads(out)
    except json.JSONDecodeError as exc:
        logger.warning("Invalid JSON from Win32_VideoController probe: %s", exc)
        return []
    entries = parsed if isinstance(parsed, list) else [parsed]
    adapters: list[GPUAdapter] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("Name") or "")
        if not name:
            continue
        if is_ignored_adapter(name):
            logger.debug("Ignoring Win32_VideoController adapter: %r (software/fallback)", name)
            continue
        low = name.lower()
        vendor: GpuVendor
        if "nvidia" in low:
            vendor = "nvidia"
        elif "amd" in low or "radeon" in low:
            vendor = "amd"
        elif "intel" in low:
            vendor = "intel"
        else:
            vendor = "unknown"
        raw_ram = entry.get("AdapterRAM")
        vram_gb = float(raw_ram) / (1024**3) if isinstance(raw_ram, (int, float)) else 0.0
        driver = entry.get("DriverVersion")
        adapters.append(
            _make_adapter(
                name,
                vendor,
                vram_gb,
                driver_version=str(driver) if driver else None,
            )
        )
    return adapters


def _probe_linux_gpus() -> list[GPUAdapter]:
    adapters = _probe_nvidia_smi()
    lspci_out = _run_cmd(["lspci", "-nn"])
    if not lspci_out:
        return adapters
    for line in lspci_out.splitlines():
        if not re.search(r"VGA|3D|Display", line, re.IGNORECASE):
            continue
        low = line.lower()
        if "1002:" in low:
            adapters.append(_make_adapter(line, "amd", 8.0, is_discrete=True))
        elif "8086:" in low:
            is_arc = bool(_INTEL_DISCRETE_RE.search(line))
            adapters.append(
                _make_adapter(line, "intel", 8.0 if is_arc else 0.0, is_discrete=is_arc)
            )
    return adapters


def _probe_macos_info(arch: ArchName, ram_total_gb: float) -> tuple[str, list[GPUAdapter]]:
    os_ver = _run_cmd(["sw_vers", "-productVersion"]) or platform.mac_ver()[0] or "0.0"
    if arch == "arm64":
        return os_ver, [
            _make_adapter(
                "Apple Silicon GPU",
                "apple",
                ram_total_gb,
                driver_version=os_ver,
                is_discrete=False,
            )
        ]
    return os_ver, []


def detect_hardware() -> HardwareProfile:
    """Probe the local machine using only the Python standard library."""
    os_name = _detect_os_name()
    arch = _detect_arch()
    cores = os.cpu_count() or 1
    ram_total_gb = _detect_ram_total_gb(os_name)
    linux_kfd_accessible: bool | None = None

    if os_name == "macos":
        os_version, gpus = _probe_macos_info(arch, ram_total_gb)
    elif os_name == "windows":
        os_version = platform.version()
        nvidia_gpus = _probe_nvidia_smi()
        cim_gpus = _probe_windows_cim_gpus()
        merged: list[GPUAdapter] = list(nvidia_gpus)
        nvidia_names = {g.name.lower() for g in nvidia_gpus}
        for gpu in cim_gpus:
            if gpu.vendor == "nvidia" and gpu.name.lower() in nvidia_names:
                continue
            merged.append(gpu)
        gpus = merged
    else:
        os_version = platform.release()
        gpus = _probe_linux_gpus()
        if Path(LINUX_KFD_PATH).exists():
            linux_kfd_accessible = os.access(LINUX_KFD_PATH, os.R_OK | os.W_OK)

    return evaluate_hardware_profile(
        os_name=os_name,
        arch=arch,
        os_version=os_version,
        cpu_cores_physical=cores,
        ram_total_gb=ram_total_gb,
        gpus=gpus,
        linux_kfd_accessible=linux_kfd_accessible,
    )


__all__ = [
    "LINUX_KFD_FIX_CMD",
    "MIN_CUDA_COMPUTE_CAP",
    "MIN_NVIDIA_DRIVER_MAJOR",
    "WARN_LINUX_KFD_PERMISSIONS",
    "WARN_NVIDIA_DRIVER_OUTDATED",
    "WARN_ROCM_WINDOWS_WHEELS_PENDING",
    "WIN11_MIN_BUILD",
    "ArchName",
    "BackendId",
    "GPUAdapter",
    "HardwareProfile",
    "OsName",
    "detect_hardware",
    "evaluate_hardware_profile",
    "is_ignored_adapter",
    "is_rdna34_amd_gpu",
    "is_windows_11",
    "parse_compute_cap",
    "parse_driver_major",
    "parse_os_version_tuple",
]
