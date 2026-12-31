"""Bounded reads of ordinary, non-linked local credential files."""
from __future__ import annotations

import os
import stat
from pathlib import Path


def _ordinary(entry):
    return (stat.S_ISREG(entry.st_mode)
            and entry.st_nlink == 1
            and not (getattr(entry, "st_file_attributes", 0)
                     & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)))


def _identity(entry):
    return entry.st_dev, entry.st_ino


def read_private_file(path: Path, maximum: int = 1024, *, tighten_unix=False) -> bytes:
    """Reject links and replacements; chmod only the verified open file on Unix.

    This prevents accepting another file via a hardlink or symlink and bounds
    bytes read. It is not a sandbox against malicious same-owner processes.
    """
    path = Path(path).absolute()
    fd = None
    try:
        before = path.lstat()
        if not _ordinary(before) or path.resolve(strict=True) != path:
            raise ValueError("Unsafe local credential file")
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_BINARY", 0))
        opened = os.fstat(fd)
        current = path.lstat()
        if (not _ordinary(opened) or not _ordinary(current)
                or _identity(before) != _identity(opened)
                or _identity(current) != _identity(opened)
                or path.resolve(strict=True) != path):
            raise ValueError("Unsafe local credential file")
        if tighten_unix and os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "rb") as handle:
            fd = None
            data = handle.read(maximum + 1)
            after = os.fstat(handle.fileno())
            current = path.lstat()
            if (len(data) > maximum or not _ordinary(after)
                    or not _ordinary(current)
                    or _identity(after) != _identity(opened)
                    or _identity(current) != _identity(opened)):
                raise ValueError("Unsafe local credential file")
        return data
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Unsafe local credential file") from None
    finally:
        if fd is not None:
            os.close(fd)
