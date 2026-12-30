"""Bounded, owner-only resource inventory; never returns host IDs or file names."""
from __future__ import annotations

import ctypes
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import shutil
import stat
import time

MAX_SCAN_ENTRIES = 5_000
SCAN_SECONDS = 0.5


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64), ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64), ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64), ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def system_memory():
    """Physical/visible memory counters. Not agent-enforced runtime quota."""
    try:
        if os.name == "nt":
            value = _MemoryStatus()
            value.dwLength = ctypes.sizeof(value)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                raise OSError("Memory status unavailable")
            return {"total_bytes": int(value.ullTotalPhys), "available_bytes": int(value.ullAvailPhys),
                    "source": "Windows GlobalMemoryStatusEx"}
        # Linux/Unix visible values; virtual/container limits may be different.
        page_size = os.sysconf("SC_PAGE_SIZE")
        total = os.sysconf("SC_PHYS_PAGES") * page_size
        available = os.sysconf("SC_AVPHYS_PAGES") * page_size
        if total <= 0 or available < 0:
            raise OSError("Memory counters unavailable")
        return {"total_bytes": total, "available_bytes": available, "source": "Visible OS page counters"}
    except (AttributeError, OSError, ValueError, TypeError):
        return {"total_bytes": None, "available_bytes": None, "source": "unavailable"}


def _is_link(st):
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) &
                                           getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def measure_workspace(root: Path, *, clock=time.monotonic, limit=MAX_SCAN_ENTRIES):
    """Only aggregate metadata; bounded, no link traversal or arbitrary caller path."""
    remaining = [root.resolve()]
    entries = regular = bytes_seen = skipped = 0
    deadline = clock() + SCAN_SECONDS
    complete = True
    while remaining:
        if entries >= limit or clock() >= deadline:
            complete = False
            break
        directory = remaining.pop()
        try:
            current = directory.lstat()
            if _is_link(current) or not stat.S_ISDIR(current.st_mode) or directory.resolve() != directory:
                skipped += 1
                complete = False
                continue
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    if entries >= limit or clock() >= deadline:
                        complete = False
                        break
                    entries += 1
                    path = Path(entry.path)
                    try:
                        info = path.lstat()
                        if _is_link(info):
                            skipped += 1
                            complete = False
                        elif stat.S_ISDIR(info.st_mode):
                            if path.resolve().is_relative_to(root.resolve()):
                                remaining.append(path)
                            else:
                                skipped += 1
                                complete = False
                        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                            regular += 1
                            bytes_seen += info.st_size
                        else:
                            skipped += 1
                            complete = False
                    except OSError:
                        skipped += 1
                        complete = False
        except OSError:
            skipped += 1
            complete = False
    return {"bytes_counted": bytes_seen, "regular_files_counted": regular, "entries_inspected": entries,
            "skipped_or_unsafe_entries": skipped, "complete": complete and not remaining,
            "entry_limit": limit, "time_budget_seconds": SCAN_SECONDS,
            "scope": "app-owned data directory; metadata only; links and hardlinks excluded"}


def collect_resources(root: Path):
    root = root.resolve()
    try:
        disk = shutil.disk_usage(root)
        disk_data = {"total_bytes": disk.total, "used_bytes": disk.used, "free_bytes": disk.free}
    except OSError:
        disk_data = {"total_bytes": None, "used_bytes": None, "free_bytes": None}
    return {
        "sampled_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime": {"os": platform.system(), "release": platform.release(),
                    "architecture": platform.machine(), "logical_cpu_visible": os.cpu_count(),
                    "python_version": platform.python_version()},
        "memory": system_memory(),
        "workspace_volume": disk_data,
        "workspace": measure_workspace(root),
        "enforced_quota": None,
        "configured_limits": {"local_model_stream_max_tokens": 128, "stream_output_chars": 2000,
                              "stream_timeout_seconds": 45, "research_response_bytes": 262144},
        "note": "OS-visible resources and mounted volume capacity are not guaranteed per-agent quotas. "
                "Configured limits are application boundaries, not VM or GPU allocations. No files were read."
    }
