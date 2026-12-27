"""OS-level CPU scheduling and physical core detection utilities (pure stdlib)."""

from __future__ import annotations

import ctypes
import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

PROCESS_POWER_THROTTLING = 4
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1
NORMAL_PRIORITY_CLASS = 0x00000020

CPU_MDXC_OVERLAP = 2
CPU_DEMUCS_SHIFTS = 1

_RELATION_PROCESSOR_CORE = 0
_ERROR_INSUFFICIENT_BUFFER = 122


@dataclass(frozen=True)
class CpuTopology:
    """Detected host CPU core topology (physical/logical, hybrid P/E-core split)."""

    physical_cores: int
    logical_cores: int
    p_cores: int
    e_cores: int
    is_hybrid: bool
    p_one_per_core_mask: int | None


@dataclass(frozen=True)
class CpuTuningPolicy:
    """Dynamic CPU inference policy derived from host topology."""

    num_threads: int
    interop_threads: int
    affinity_mask: int | None
    mdxc_overlap: int
    demucs_shifts: int
    strategy: str


class _ProcessPowerThrottlingState(ctypes.Structure):
    _fields_ = [
        ("Version", ctypes.c_uint32),
        ("ControlMask", ctypes.c_uint32),
        ("StateMask", ctypes.c_uint32),
    ]


class _LogicalProcessorInfoUnion(ctypes.Union):
    _fields_ = [
        ("Reserved", ctypes.c_uint64 * 2),
    ]


class _SystemLogicalProcessorInformation(ctypes.Structure):
    _fields_ = [
        ("ProcessorMask", ctypes.c_size_t),
        ("Relationship", ctypes.c_int),
        ("Info", _LogicalProcessorInfoUnion),
    ]


def _get_win32_kernel32() -> Any | None:
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    return getattr(windll, "kernel32", None)


def disable_windows_power_throttling() -> dict[str, Any]:
    """Disable Windows 11 EcoQoS / execution-speed power throttling for this process.

    Prevents Thread Director from pinning background/spawned CPU inference workers
    to E-cores. Safe no-op on non-Windows platforms and never raises.
    """
    if sys.platform != "win32":
        return {
            "applied": False,
            "priority_set": False,
            "throttling_disabled": False,
            "reason": "non-windows",
        }

    priority_ok = False
    throttle_ok = False
    errors: list[str] = []

    try:
        kernel32 = _get_win32_kernel32()
        if kernel32 is None:
            return {
                "applied": False,
                "priority_set": False,
                "throttling_disabled": False,
                "error": "kernel32 unavailable",
            }

        get_current_process = kernel32.GetCurrentProcess
        get_current_process.argtypes = []
        get_current_process.restype = ctypes.c_void_p

        set_priority_class = kernel32.SetPriorityClass
        set_priority_class.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        set_priority_class.restype = ctypes.c_int

        set_process_information = kernel32.SetProcessInformation
        set_process_information.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        set_process_information.restype = ctypes.c_int

        handle = get_current_process()

        try:
            priority_ok = bool(set_priority_class(handle, NORMAL_PRIORITY_CLASS))
            if not priority_ok:
                errors.append("SetPriorityClass returned 0")
        except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError) as exc:
            errors.append(f"SetPriorityClass: {exc}")

        try:
            state = _ProcessPowerThrottlingState(
                Version=PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                ControlMask=PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
                StateMask=0,
            )
            throttle_ok = bool(
                set_process_information(
                    handle,
                    PROCESS_POWER_THROTTLING,
                    ctypes.byref(state),
                    ctypes.sizeof(state),
                )
            )
            if not throttle_ok:
                errors.append("SetProcessInformation returned 0")
        except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError) as exc:
            errors.append(f"SetProcessInformation: {exc}")
    except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError) as exc:
        errors.append(str(exc))

    return {
        "applied": priority_ok or throttle_ok,
        "priority_set": priority_ok,
        "throttling_disabled": throttle_ok,
        "error": "; ".join(errors) if errors else None,
    }


def _detect_windows_physical_cores() -> int | None:
    try:
        kernel32 = _get_win32_kernel32()
        if kernel32 is None:
            return None

        get_info = kernel32.GetLogicalProcessorInformation
        get_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        get_info.restype = ctypes.c_int

        buf_len = ctypes.c_uint32(0)
        ok = get_info(None, ctypes.byref(buf_len))
        if ok != 0 or buf_len.value == 0:
            return None

        get_last_error = getattr(kernel32, "GetLastError", None)
        if get_last_error is not None and get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
            return None

        entry_size = ctypes.sizeof(_SystemLogicalProcessorInformation)
        if buf_len.value < entry_size:
            return None

        raw_buf = ctypes.create_string_buffer(buf_len.value)
        if not get_info(raw_buf, ctypes.byref(buf_len)):
            return None

        count = buf_len.value // entry_size
        entries = (_SystemLogicalProcessorInformation * count).from_buffer(raw_buf)
        physical = sum(1 for entry in entries if entry.Relationship == _RELATION_PROCESSOR_CORE)
        return physical if physical > 0 else None
    except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError):
        return None


def _detect_linux_physical_cores() -> int | None:
    try:
        seen: set[tuple[str, str]] = set()
        physical_id: str | None = None
        core_id: str | None = None
        with open("/proc/cpuinfo", encoding="utf-8", errors="ignore") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    if physical_id is not None and core_id is not None:
                        seen.add((physical_id, core_id))
                    physical_id = None
                    core_id = None
                    continue
                if line.startswith("physical id"):
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        physical_id = parts[1].strip()
                elif line.startswith("core id"):
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        core_id = parts[1].strip()
        if physical_id is not None and core_id is not None:
            seen.add((physical_id, core_id))
        return len(seen) if seen else None
    except OSError:
        return None


def _detect_macos_physical_cores() -> int | None:
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "hw.physicalcpu"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
        ).strip()
        val = int(out)
        return val if val > 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _detect_windows_topology() -> CpuTopology | None:
    """Query GetLogicalProcessorInformationEx for exact P/E-core topology on Windows."""
    try:
        kernel32 = _get_win32_kernel32()
        if kernel32 is None:
            return None

        get_info_ex = kernel32.GetLogicalProcessorInformationEx
        get_info_ex.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        get_info_ex.restype = ctypes.c_int

        buf_len = ctypes.c_uint32(0)
        ok = get_info_ex(_RELATION_PROCESSOR_CORE, None, ctypes.byref(buf_len))
        if ok != 0 or buf_len.value == 0:
            return None

        get_last_error = getattr(kernel32, "GetLastError", None)
        if get_last_error is not None and get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
            return None

        raw_buf = ctypes.create_string_buffer(buf_len.value)
        if not get_info_ex(_RELATION_PROCESSOR_CORE, raw_buf, ctypes.byref(buf_len)):
            return None

        data = raw_buf.raw[: buf_len.value]
        offset = 0
        # Each entry: (efficiency_class, group_count, group_num, mask, logical_count)
        cores: list[tuple[int, int, int, int, int]] = []
        while offset + 8 <= len(data):
            relationship, size = struct.unpack_from("<II", data, offset)
            if size < 48 or offset + size > len(data):
                break
            if relationship == _RELATION_PROCESSOR_CORE:
                _flags, eff_class = struct.unpack_from("<BB", data, offset + 8)
                group_count = struct.unpack_from("<H", data, offset + 30)[0]
                if group_count >= 1 and offset + 32 + 16 <= offset + size:
                    group_mask, group_num = struct.unpack_from("<QH", data, offset + 32)
                    logical_count = bin(group_mask).count("1") if group_mask else 0
                    cores.append((eff_class, group_count, group_num, group_mask, logical_count))
            offset += size

        if not cores:
            return None

        classes = sorted({c[0] for c in cores}, reverse=True)
        # On Windows, higher EfficiencyClass indicates higher-performance P-cores.
        p_class = classes[0]
        p_cores_list = [c for c in cores if c[0] == p_class]
        e_cores_list = [c for c in cores if c[0] != p_class]
        is_hybrid = len(classes) > 1

        physical_total = len(cores)
        logical_total = sum(c[4] for c in cores)
        if logical_total <= 0:
            logical_total = os.cpu_count() or physical_total

        p_one_per_core_mask: int | None = None
        if is_hybrid:
            all_in_group_zero = all(c[1] == 1 and c[2] == 0 and c[3] != 0 for c in p_cores_list)
            if all_in_group_zero:
                mask = 0
                for _eff, _gc, _gn, group_mask, _lc in p_cores_list:
                    lowest_bit = group_mask & -group_mask
                    mask |= lowest_bit
                if mask > 0:
                    p_one_per_core_mask = mask

        return CpuTopology(
            physical_cores=physical_total,
            logical_cores=logical_total,
            p_cores=len(p_cores_list),
            e_cores=len(e_cores_list),
            is_hybrid=is_hybrid,
            p_one_per_core_mask=p_one_per_core_mask,
        )
    except (OSError, AttributeError, ctypes.ArgumentError, struct.error, ValueError, TypeError):
        return None


def detect_cpu_topology() -> CpuTopology:
    """Return host CPU topology with hybrid P/E-core details when available."""
    if sys.platform == "win32":
        detected = _detect_windows_topology()
        if detected is not None:
            return detected

    physical = detect_physical_cpu_cores()
    logical = max(physical, os.cpu_count() or physical)
    return CpuTopology(
        physical_cores=physical,
        logical_cores=logical,
        p_cores=physical,
        e_cores=0,
        is_hybrid=False,
        p_one_per_core_mask=None,
    )


def compute_cpu_tuning_policy(topology: CpuTopology | None = None) -> CpuTuningPolicy:
    """Compute optimal CPU thread, affinity, and inference parameters for any host."""
    topo = topology if topology is not None else detect_cpu_topology()

    if topo.is_hybrid and topo.p_cores >= 1:
        return CpuTuningPolicy(
            num_threads=topo.p_cores,
            interop_threads=1,
            affinity_mask=topo.p_one_per_core_mask,
            mdxc_overlap=CPU_MDXC_OVERLAP,
            demucs_shifts=CPU_DEMUCS_SHIFTS,
            strategy="hybrid_pcores",
        )
    if topo.physical_cores >= 6:
        return CpuTuningPolicy(
            num_threads=max(1, topo.physical_cores - 1),
            interop_threads=1,
            affinity_mask=None,
            mdxc_overlap=CPU_MDXC_OVERLAP,
            demucs_shifts=CPU_DEMUCS_SHIFTS,
            strategy="uniform_reserve",
        )
    if topo.physical_cores >= 1:
        return CpuTuningPolicy(
            num_threads=topo.physical_cores,
            interop_threads=1,
            affinity_mask=None,
            mdxc_overlap=CPU_MDXC_OVERLAP,
            demucs_shifts=CPU_DEMUCS_SHIFTS,
            strategy="uniform_all",
        )
    return CpuTuningPolicy(
        num_threads=1,
        interop_threads=1,
        affinity_mask=None,
        mdxc_overlap=CPU_MDXC_OVERLAP,
        demucs_shifts=CPU_DEMUCS_SHIFTS,
        strategy="fallback",
    )


def apply_windows_cpu_affinity(affinity_mask: int | None) -> bool:
    """Pin current process to the specified logical CPU bitmask on Windows. Never raises."""
    if sys.platform != "win32" or affinity_mask is None or affinity_mask <= 0:
        return False
    try:
        kernel32 = _get_win32_kernel32()
        if kernel32 is None:
            return False

        get_current_process = kernel32.GetCurrentProcess
        get_current_process.argtypes = []
        get_current_process.restype = ctypes.c_void_p

        set_affinity = kernel32.SetProcessAffinityMask
        set_affinity.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        set_affinity.restype = ctypes.c_int

        return bool(set_affinity(get_current_process(), ctypes.c_size_t(affinity_mask)))
    except (OSError, AttributeError, ctypes.ArgumentError, ValueError, TypeError):
        return False


def detect_physical_cpu_cores() -> int:
    """Return the physical CPU core count (>= 1), counting hybrid P-cores and E-cores."""
    detected: int | None = None
    if sys.platform == "win32":
        detected = _detect_windows_physical_cores()
    elif sys.platform.startswith("linux"):
        detected = _detect_linux_physical_cores()
    elif sys.platform == "darwin":
        detected = _detect_macos_physical_cores()

    if detected is not None and detected >= 1:
        return detected
    return max(1, (os.cpu_count() or 2) // 2)


__all__ = [
    "CPU_DEMUCS_SHIFTS",
    "CPU_MDXC_OVERLAP",
    "NORMAL_PRIORITY_CLASS",
    "PROCESS_POWER_THROTTLING",
    "PROCESS_POWER_THROTTLING_CURRENT_VERSION",
    "PROCESS_POWER_THROTTLING_EXECUTION_SPEED",
    "CpuTopology",
    "CpuTuningPolicy",
    "apply_windows_cpu_affinity",
    "compute_cpu_tuning_policy",
    "detect_cpu_topology",
    "detect_physical_cpu_cores",
    "disable_windows_power_throttling",
]
