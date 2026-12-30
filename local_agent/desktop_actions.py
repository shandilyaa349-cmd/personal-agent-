"""Narrow Windows desktop dispatch. The API caller must enforce per-action approval."""
from __future__ import annotations

import ctypes
from pathlib import Path
import subprocess
import stat
import sys

ALLOWED_ACTIONS = frozenset({"open_notepad", "open_calculator", "open_workspace", "open_paint", "open_charmap", "open_files"})


def _windows_directories() -> tuple[Path, Path]:
    """Avoid resolving executables through current-directory/PATH searches."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    results = []
    for name in ("GetSystemDirectoryW", "GetWindowsDirectoryW"):
        fn = getattr(kernel, name)
        fn.argtypes = (ctypes.c_wchar_p, ctypes.c_uint)
        fn.restype = ctypes.c_uint
        buffer = ctypes.create_unicode_buffer(32768)
        length = fn(buffer, len(buffer))
        if not 0 < length < len(buffer):
            raise OSError("Could not locate Windows system directory.")
        directory = Path(buffer.value)
        if not directory.is_absolute():
            raise OSError("System directory is not absolute.")
        results.append(directory)
    return results[0], results[1]


def _plain_directory(path: Path) -> bool:
    info = path.lstat()
    return (stat.S_ISDIR(info.st_mode)
            and not path.is_symlink()
            and not getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _workspace(data_dir: Path, leaf: str = "artifacts") -> Path:
    if leaf not in ("artifacts", "workspace"):
        raise OSError("Unknown app-owned directory.")
    root = Path(data_dir)
    if not _plain_directory(root):
        raise OSError("Private data directory is not an ordinary folder.")
    base = root.resolve(strict=True)
    directory = base / leaf
    directory.mkdir(exist_ok=True)
    # Reject reparse points (including junctions) even if their target happens
    # to remain within the private parent directory.
    if not _plain_directory(directory):
        raise OSError("App-owned directory is not an ordinary folder.")
    resolved = directory.resolve(strict=True)
    if resolved.parent != base or resolved.name != leaf or not resolved.is_dir():
        raise OSError("App-owned directory is outside the private data directory.")
    return resolved


def _result(action: str, status: str, detail: str) -> dict:
    return {"action": action, "status": status, "dispatched": status == "dispatched", "detail": detail}


def execute_desktop_action(action: str, data_dir: Path) -> dict:
    # Never interpolate any user-supplied action string into a command or path.
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        return _result("unknown", "failed", "This desktop action is not allowlisted.")
    if sys.platform != "win32":
        return _result(action, "unsupported", "This desktop action requires Windows.")
    try:
        system, windows = _windows_directories()
        if action == "open_notepad":
            executable, args = system / "notepad.exe", []
        elif action == "open_calculator":
            executable, args = system / "calc.exe", []
        elif action == "open_paint":
            executable, args = system / "mspaint.exe", []
        elif action == "open_charmap":
            executable, args = system / "charmap.exe", []
        elif action == "open_files":
            executable, args = windows / "explorer.exe", [str(_workspace(data_dir, "workspace"))]
        else:
            executable, args = windows / "explorer.exe", [str(_workspace(data_dir))]
        if not executable.is_file():
            return _result(action, "failed", "Expected Windows system app was not found.")
        proc = subprocess.Popen([str(executable), *args], executable=str(executable), shell=False,
                                cwd=str(system), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                close_fds=True)
        # A created process or successful immediate exit proves dispatch only.
        # Windows apps may hand off to a separate existing app.
        code = proc.poll()
        if code is not None and code != 0:
            return _result(action, "failed", f"Windows app process exited with code {code}.")
        return _result(action, "dispatched", "Windows accepted the launch request; app UI completion is unverified.")
    except (OSError, ValueError, subprocess.SubprocessError):
        return _result(action, "failed", "Windows app dispatch failed.")
