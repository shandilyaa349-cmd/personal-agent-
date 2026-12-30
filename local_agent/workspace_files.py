"""Private app-owned text workspace. No arbitrary file-system access."""
from __future__ import annotations

import contextlib
import hashlib
import os
import re
import stat
from pathlib import Path

MAX_BYTES=8192
EXTENSIONS={".txt",".md",".csv",".json"}
RESERVED={"con","prn","aux","nul",*[f"com{i}" for i in range(1,10)],*[f"lpt{i}" for i in range(1,10)]}

def validate_path(path:str)->str:
    if not isinstance(path,str) or not 1<=len(path)<=160 or "\\" in path or path.startswith("/"):
        raise ValueError("Use a relative workspace path")
    parts=path.split("/")
    if not 1<=len(parts)<=5: raise ValueError("Use at most five workspace path components")
    for part in parts:
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}",part) or part.endswith(".") or part.split(".")[0].casefold() in RESERVED:
            raise ValueError("Unsafe workspace path")
    if Path(parts[-1]).suffix.lower() not in EXTENSIONS:
        raise ValueError("Workspace supports .txt, .md, .csv and .json")
    return path

def _plain(stat_result,mode):
    return (mode(stat_result.st_mode) and not getattr(stat_result,"st_file_attributes",0)&0x400)

def _regular(s):
    return _plain(s,stat.S_ISREG) and s.st_nlink==1

def _directory(s):
    return _plain(s,stat.S_ISDIR)

@contextlib.contextmanager
def _parent(root:Path,relative:str,create=False):
    parts=validate_path(relative).split("/")
    if os.name!="nt":
        fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            for name in parts[:-1]:
                if create:
                    try: os.mkdir(name,0o700,dir_fd=fd)
                    except FileExistsError: pass
                next_fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=next_fd
            yield fd,parts[-1]
        finally:
            os.close(fd)
    else:
        # Windows Python lacks dir_fd APIs. The workspace root is owner-private;
        # reject symlinks, junctions and all other reparse points at every level.
        current=root
        if not _directory(current.lstat()): raise RuntimeError("Unsafe workspace root")
        for name in parts[:-1]:
            current=current/name
            if create: current.mkdir(exist_ok=True)
            if not _directory(current.lstat()): raise RuntimeError("Unsafe workspace directory")
        yield None,str(current/parts[-1])

def _open_read(root,relative):
    with _parent(root,relative) as (fd,name):
        flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
        if fd is None and not _regular(Path(name).lstat()): raise RuntimeError("Unsafe workspace file")
        file_fd=os.open(name,flags,dir_fd=fd)
        try:
            info=os.fstat(file_fd)
            if not _regular(info) or info.st_size>MAX_BYTES:
                raise RuntimeError("Unsafe or oversized workspace file")
            with os.fdopen(file_fd,"rb",closefd=False) as handle: data=handle.read(MAX_BYTES+1)
            if len(data)>MAX_BYTES: raise RuntimeError("Workspace file too large")
            return data
        finally: os.close(file_fd)

def create_file(root:Path,relative:str,body:str):
    data=body.encode("utf-8")
    if not 1<=len(data)<=MAX_BYTES: raise ValueError("Invalid workspace content size")
    with _parent(root,relative,create=True) as (fd,name):
        flags=os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)
        file_fd=os.open(name,flags,0o600,dir_fd=fd)
        try:
            with os.fdopen(file_fd,"wb",closefd=False) as handle:
                handle.write(data);handle.flush();os.fsync(handle.fileno())
        finally: os.close(file_fd)
    if _open_read(root,relative)!=data: raise RuntimeError("Workspace file verification failed")
    return {"size":len(data),"digest":hashlib.sha256(data).hexdigest()}

def read_file(root:Path,relative:str,size:int,digest:str)->str:
    data=_open_read(root,relative)
    if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest:
        raise RuntimeError("Workspace file integrity check failed")
    return data.decode("utf-8")
