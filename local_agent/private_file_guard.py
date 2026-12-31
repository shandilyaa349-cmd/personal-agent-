"""Bounded reads of ordinary, non-linked local credential files."""
from __future__ import annotations

import os
import stat
from pathlib import Path


def _reparse(entry):
    return bool(getattr(entry, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _ordinary(entry):
    return stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1 and not _reparse(entry)


def _identity(entry):
    return entry.st_dev, entry.st_ino


def _ancestors(path):
    """Inspect the original path components without following directory links."""
    if ".." in path.parts:
        raise ValueError("Unsafe local credential path")
    identities = []
    for parent in reversed(path.parents):
        entry = parent.lstat()
        if not stat.S_ISDIR(entry.st_mode) or _reparse(entry):
            raise ValueError("Unsafe local credential path")
        identities.append(_identity(entry))
    return tuple(identities)


def _snapshot(path):
    # Windows may expand a genuine 8.3 short filename in resolve(). Comparing
    # spelling rejects such ordinary files; compare file/ancestor identities
    # instead, but check BOTH spellings for links and reparse directories.
    parents = _ancestors(path)
    original = path.lstat()
    if not _ordinary(original):
        raise ValueError("Unsafe local credential file")
    canonical = path.resolve(strict=True)
    canonical_parents = _ancestors(canonical)
    resolved = canonical.lstat()
    if (not _ordinary(resolved) or _identity(original) != _identity(resolved)
            or parents != canonical_parents):
        raise ValueError("Unsafe local credential file")
    return _identity(original), parents


def read_private_file(path: Path, maximum: int = 1024, *, tighten_unix=False) -> bytes:
    """Reject links and replacements; chmod only the verified open file on Unix.

    This prevents accepting another file via a hardlink or symlink and bounds
    bytes read. An ordinary Windows short-name alias is not a link. This is
    not a sandbox against malicious same-owner processes.
    """
    path = Path(path).absolute()
    fd = None
    try:
        before = _snapshot(path)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_BINARY", 0))
        opened = os.fstat(fd)
        if (not _ordinary(opened) or before[0] != _identity(opened)
                or _snapshot(path) != before):
            raise ValueError("Unsafe local credential file")
        if tighten_unix and os.name != "nt":
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "rb") as handle:
            fd = None
            data = handle.read(maximum + 1)
            after = os.fstat(handle.fileno())
            if (len(data) > maximum or not _ordinary(after)
                    or _identity(after) != _identity(opened)
                    or _snapshot(path) != before):
                raise ValueError("Unsafe local credential file")
        return data
    except (OSError, RuntimeError, ValueError):
        raise ValueError("Unsafe local credential file") from None
    finally:
        if fd is not None:
            os.close(fd)
