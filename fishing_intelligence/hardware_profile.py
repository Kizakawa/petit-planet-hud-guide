# PEP HUD — Copyright (c) 2026 LongLeo (https://github.com/LongLeo287/PEP-HUD)
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only hardware & display profiling for adaptive CPU/RAM/UI tuning.

Detects local Windows CPU threads, memory, primary display resolution, and DPI
strictly via read-only OS queries so low-power laptops (e.g. 2-core/4-thread
Intel Core i5-7200U @ 1366x768) automatically get lower WGC capture overhead,
bounded frame buffers, optimal ONNX DBNet sizing, and compact HUD layout while
higher-spec desktops keep high-cadence defaults.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import os
import sys


SUPPORTED_PERF_MODES: tuple[str, ...] = ("auto", "eco", "balanced", "performance")


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


@dataclass(frozen=True, slots=True)
class HardwareProfile:
    """Immutable performance & layout tuning profile derived from host hardware."""

    tier: str  # "eco" | "balanced" | "performance"
    logical_cpus: int
    total_ram_gb: float | None
    screen_width: int
    screen_height: int
    dpi: int
    compact_ui: bool
    poll_ms: int
    wgc_active_interval_ms: int
    wgc_idle_copy_interval_s: float
    wgc_menu_interval_ms: int
    frame_ring_size: int
    ocr_det_limit_side_len: int
    ocr_intra_threads: int
    ocr_inter_threads: int = 1

    @property
    def aspect_ratio(self) -> float:
        return round(self.screen_width / max(1, self.screen_height), 4)

    def as_dict(self) -> dict[str, object]:
        return {
            "tier": self.tier,
            "logical_cpus": self.logical_cpus,
            "total_ram_gb": round(self.total_ram_gb, 2) if self.total_ram_gb is not None else None,
            "screen": f"{self.screen_width}x{self.screen_height}",
            "aspect_ratio": self.aspect_ratio,
            "dpi": self.dpi,
            "compact_ui": self.compact_ui,
            "poll_ms": self.poll_ms,
            "wgc_active_interval_ms": self.wgc_active_interval_ms,
            "wgc_idle_copy_interval_s": self.wgc_idle_copy_interval_s,
            "wgc_menu_interval_ms": self.wgc_menu_interval_ms,
            "frame_ring_size": self.frame_ring_size,
            "ocr_det_limit_side_len": self.ocr_det_limit_side_len,
            "ocr_intra_threads": self.ocr_intra_threads,
            "ocr_inter_threads": self.ocr_inter_threads,
        }


def _detect_windows_memory_gb() -> float | None:
    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        stat = _MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        kernel32.GlobalMemoryStatusEx.argtypes = (ctypes.POINTER(_MEMORYSTATUSEX),)
        kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
        if kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)) and stat.ullTotalPhys > 0:
            return float(stat.ullTotalPhys) / float(1024 ** 3)
    except Exception:
        return None
    return None


def _detect_windows_display() -> tuple[int, int, int]:
    """Return physical primary monitor ``(width, height, dpi)`` read-only."""
    if sys.platform != "win32":
        return 1920, 1080, 96
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        set_dpi = getattr(user32, "SetProcessDpiAwarenessContext", None)
        if set_dpi is not None:
            set_dpi.argtypes = (wintypes.HANDLE,)
            set_dpi.restype = wintypes.BOOL
            try:
                set_dpi(wintypes.HANDLE(-4))
            except Exception:
                pass
        user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
        user32.GetSystemMetrics.restype = ctypes.c_int
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        dpi = 96
        get_dpi = getattr(user32, "GetDpiForSystem", None)
        if get_dpi is not None:
            get_dpi.argtypes = ()
            get_dpi.restype = wintypes.UINT
            raw_dpi = int(get_dpi())
            if 72 <= raw_dpi <= 480:
                dpi = raw_dpi
        if width >= 320 and height >= 200:
            return width, height, dpi
    except Exception:
        pass
    return 1920, 1080, 96


def normalize_perf_mode(value: object) -> str:
    token = str(value or "auto").strip().casefold()
    if token in SUPPORTED_PERF_MODES:
        return token
    return "auto"


def detect_hardware_profile(
    *,
    perf_mode: str | None = None,
    logical_cpus: int | None = None,
    total_ram_gb: float | None = None,
    screen_size: tuple[int, int] | None = None,
    dpi: int | None = None,
) -> HardwareProfile:
    """Compute an optimal runtime profile for the current host hardware."""
    cpus = max(1, int(logical_cpus if logical_cpus is not None else (os.cpu_count() or 4)))
    ram_gb = total_ram_gb if total_ram_gb is not None else _detect_windows_memory_gb()
    if screen_size is not None:
        sw, sh = max(320, int(screen_size[0])), max(200, int(screen_size[1]))
        det_dpi = int(dpi) if dpi is not None else 96
    else:
        sw, sh, det_dpi = _detect_windows_display()
        if dpi is not None:
            det_dpi = int(dpi)

    mode = normalize_perf_mode(
        perf_mode if perf_mode is not None else os.environ.get("PEP_HUD_PERF_MODE", "auto")
    )
    if mode == "auto":
        if cpus <= 4 or (ram_gb is not None and ram_gb < 10.0):
            tier = "eco"
        elif cpus >= 12 and (ram_gb is None or ram_gb >= 16.0) and sw >= 1920:
            tier = "performance"
        else:
            tier = "balanced"
    else:
        tier = mode

    compact_ui = bool(sw <= 1500 or sh <= 850)

    if tier == "eco":
        poll_ms = 150
        wgc_active_ms = 120
        wgc_idle_s = 0.16
        wgc_menu_ms = 650
        frame_ring_size = 12
        det_limit = 768 if sw <= 1600 else 896
        intra_threads = 1
    elif tier == "performance":
        poll_ms = 110
        wgc_active_ms = 100
        wgc_idle_s = 0.11
        wgc_menu_ms = 500
        frame_ring_size = 24
        det_limit = 1024
        intra_threads = 2 if cpus >= 8 else 1
    else:
        poll_ms = 125
        wgc_active_ms = 100
        wgc_idle_s = 0.125
        wgc_menu_ms = 500
        frame_ring_size = 20
        det_limit = 768 if sw <= 1600 else 1024
        intra_threads = 1

    return HardwareProfile(
        tier=tier,
        logical_cpus=cpus,
        total_ram_gb=ram_gb,
        screen_width=sw,
        screen_height=sh,
        dpi=det_dpi,
        compact_ui=compact_ui,
        poll_ms=poll_ms,
        wgc_active_interval_ms=wgc_active_ms,
        wgc_idle_copy_interval_s=wgc_idle_s,
        wgc_menu_interval_ms=wgc_menu_ms,
        frame_ring_size=frame_ring_size,
        ocr_det_limit_side_len=det_limit,
        ocr_intra_threads=intra_threads,
        ocr_inter_threads=1,
    )


_CACHED_PROFILE: HardwareProfile | None = None


def get_hardware_profile(*, refresh: bool = False) -> HardwareProfile:
    """Return the cached host :class:`HardwareProfile`."""
    global _CACHED_PROFILE
    if refresh or _CACHED_PROFILE is None:
        _CACHED_PROFILE = detect_hardware_profile()
    return _CACHED_PROFILE


__all__ = [
    "HardwareProfile",
    "SUPPORTED_PERF_MODES",
    "detect_hardware_profile",
    "get_hardware_profile",
    "normalize_perf_mode",
]
