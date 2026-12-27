"""OS-level CPU scheduling and physical core detection utilities (pure stdlib)."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from typing import Any

PROCESS_POWER_THROTTLING = 4
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1
NORMAL_PRIORITY_CLASS = 0x00000020

_RELATION_PROCESSOR_CORE = 0
_ERROR_INSUFFICIENT_BUFFER = 122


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
    "NORMAL_PRIORITY_CLASS",
    "PROCESS_POWER_THROTTLING",
    "PROCESS_POWER_THROTTLING_CURRENT_VERSION",
    "PROCESS_POWER_THROTTLING_EXECUTION_SPEED",
    "detect_physical_cpu_cores",
    "disable_windows_power_throttling",
]
