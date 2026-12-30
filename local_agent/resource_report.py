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
import threading


_SAMPLE_LOCK = threading.Lock()
_PREVIOUS_CPU = None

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



def process_uptime():
    """Actual current process age from OS creation time, not module-import age."""
    try:
        if os.name=="nt":
            class FileTime(ctypes.Structure):
                _fields_=[("low",ctypes.c_uint32),("high",ctypes.c_uint32)]
            kernel=ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype=ctypes.c_void_p
            kernel.GetProcessTimes.argtypes=[ctypes.c_void_p]+[ctypes.POINTER(FileTime)]*4
            kernel.GetProcessTimes.restype=ctypes.c_int
            creation,exit_time,kernel_time,user_time=(FileTime() for _ in range(4))
            if not kernel.GetProcessTimes(kernel.GetCurrentProcess(),ctypes.byref(creation),ctypes.byref(exit_time),ctypes.byref(kernel_time),ctypes.byref(user_time)):
                raise OSError("Process time unavailable")
            ticks=(int(creation.high)<<32)|int(creation.low)
            seconds=time.time()-(ticks/10_000_000-11_644_473_600)
            return (round(seconds,3),"Windows GetProcessTimes") if seconds>=0 else (None,"unavailable")
        if platform.system()=="Linux":
            raw=Path("/proc/self/stat").read_text()
            fields=raw[raw.rfind(")")+2:].split()
            start_ticks=int(fields[19])
            uptime=float(Path("/proc/uptime").read_text().split()[0])
            seconds=uptime-start_ticks/os.sysconf("SC_CLK_TCK")
            return (round(seconds,3),"Linux /proc self start time") if seconds>=0 else (None,"unavailable")
    except (OSError,ValueError,IndexError,AttributeError,TypeError):
        pass
    return None,"unavailable"


def process_usage():
    """Current backend process only; not host total or child/model RSS."""
    global _PREVIOUS_CPU
    now=time.monotonic()
    cpu=time.process_time()
    with _SAMPLE_LOCK:
        previous=_PREVIOUS_CPU
        _PREVIOUS_CPU=(now,cpu)
    cpu_percent=None
    if previous and now-previous[0]>=.05:
        cpu_percent=round(max(0.0,(cpu-previous[1])/(now-previous[0])*100),2)
    current=peak=None
    source="unavailable"
    try:
        if os.name=="nt":
            class Counters(ctypes.Structure):
                _fields_=[("cb",ctypes.c_ulong),("PageFaultCount",ctypes.c_ulong)]+[
                    (n,ctypes.c_size_t) for n in ("PeakWorkingSetSize","WorkingSetSize","QuotaPeakPagedPoolUsage","QuotaPagedPoolUsage","QuotaPeakNonPagedPoolUsage","QuotaNonPagedPoolUsage","PagefileUsage","PeakPagefileUsage")]
            kernel=ctypes.windll.kernel32
            kernel.GetCurrentProcess.restype=ctypes.c_void_p
            psapi=ctypes.windll.psapi
            psapi.GetProcessMemoryInfo.argtypes=[ctypes.c_void_p,ctypes.POINTER(Counters),ctypes.c_ulong]
            value=Counters();value.cb=ctypes.sizeof(value)
            if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(value),value.cb):
                current=int(value.WorkingSetSize);peak=int(value.PeakWorkingSetSize)
                source="Windows process working set"
        else:
            import resource
            peak=int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
            if platform.system()!="Darwin":peak*=1024
            if platform.system()=="Linux":
                current=int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
            source="OS self-process resident memory"
    except (OSError,AttributeError,ValueError,IndexError,ImportError):
        pass
    uptime,uptime_source=process_uptime()
    return {"current_rss_bytes":current,"peak_rss_bytes":peak,"memory_source":source,
            "cpu_seconds":round(cpu,4),"cpu_percent_interval_one_core":cpu_percent,
            "uptime_seconds":uptime,"uptime_source":uptime_source,
            "scope":"backend process only; does not include local model server, browser children or whole host"}


def model_cache(root):
    """Measure only the known app-managed local model cache; no external paths."""
    base=root/"models"
    model=base/"qwen2.5-0.5b-instruct-q4_k_m.gguf"
    try:
        if not base.exists():return {"known_model_bytes":0,"status":"not in this app-managed cache"}
        d=base.lstat()
        if _is_link(d) or not stat.S_ISDIR(d.st_mode) or base.resolve()!=base:
            return {"known_model_bytes":None,"status":"unsafe cache path refused"}
        if not model.exists():return {"known_model_bytes":0,"status":"not in this app-managed cache"}
        m=model.lstat()
        if _is_link(m) or not stat.S_ISREG(m.st_mode) or m.st_nlink!=1 or model.resolve()!=model:
            return {"known_model_bytes":None,"status":"unsafe model path refused"}
        return {"known_model_bytes":m.st_size,"status":"metadata only; integrity checked separately by launcher"}
    except OSError:
        return {"known_model_bytes":None,"status":"unavailable"}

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
        "process": process_usage(),
        "model_cache": model_cache(root),
        "enforced_quota": None,
        "configured_limits": {"local_model_stream_max_tokens": 128, "stream_output_chars": 2000,
                              "stream_timeout_seconds": 45, "research_response_bytes": 262144},
        "note": "OS-visible resources and mounted volume capacity are not guaranteed per-agent quotas. "
                "Configured limits are application boundaries, not VM or GPU allocations. No user file contents were read."
    }
