"""Memory and core count of the machine that will run ORCA (Windows host or WSL)."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache

from orcanvas.runtime.tools import ToolConfig, _win_subprocess_kwargs


@dataclass(frozen=True)
class Resources:
    cores: int | None
    memory_mb: int | None


def _host_memory_mb() -> int | None:
    if sys.platform == "win32":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullTotalPhys // (1024 * 1024))
        return None
    try:
        return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1024 * 1024))
    except (ValueError, OSError, AttributeError):
        return None


@lru_cache(maxsize=8)
def _wsl_resources(distro: str) -> Resources | None:
    cmd = ["wsl.exe", *(["-d", distro] if distro else []), "--exec", "sh", "-c",
           "nproc; grep MemTotal /proc/meminfo"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=8, **_win_subprocess_kwargs()).stdout
        lines = out.split("\n")
        return Resources(int(lines[0].strip()), int(lines[1].split()[1]) // 1024)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def machine_resources(cfg: ToolConfig | None = None) -> Resources:
    """Cores and memory where ``cfg`` runs ORCA (inside the WSL VM for WSL tools)."""
    if cfg is not None and cfg.mode == "wsl" and sys.platform == "win32":
        res = _wsl_resources(cfg.distro.strip())
        if res is not None:
            return res
    return Resources(os.cpu_count(), _host_memory_mb())
