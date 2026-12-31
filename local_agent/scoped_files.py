"""Explicitly granted Windows local-directory operations, with exact one-use review.
Nothing is persisted, no network access or general shell. Directory and file
handles are pinned and checked; rename is native, handle-bound and no-replace.
"""
from __future__ import annotations
import base64
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes as W
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import threading
import time
from .text_policy import SECRET
MAX_BYTES=262144
MAX_ENTRIES=100
RIGHTS={"read","write","search","organize"}
TEXT_SUFFIXES={".txt",".md",".csv",".json"}
PRIVATE_TEXT=re.compile(r"(?i)\b(?:bearer|secret|token|credential|password|passwd|private[ _-]?key|session[ _-]?id|cookie|otp)\b|[A-Za-z0-9_-]{48,}")
PRIVATE_PATH=re.compile(r"(?i)(?:credential|secret|password|passwd|token|session|private[ _.-]?key|keystore|cookie|wallet|otp|\.env|\.ssh|\.gnupg|\.aws|\.git|\.codex|personalagentos)")
RESERVED=re.compile(r"(?i)^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9\u00b9\u00b2\u00b3]|LPT[1-9\u00b9\u00b2\u00b3])(?:\..*)?$")
DIR=0x10
REPARSE=0x400
READ=0x80000000
WRITE=0x40000000
DELETE=0x10000
ATTR=0x80
SHARE_R=1
SHARE_W=2
OPEN=3
CREATE_NEW=1
FLAGS=0x02000000|0x00200000
INVALID=ctypes.c_void_p(-1).value
class Info(ctypes.Structure):
    _fields_=[("attributes",W.DWORD),("created",W.FILETIME),("accessed",W.FILETIME),("written",W.FILETIME),("volume",W.DWORD),("size_hi",W.DWORD),("size_lo",W.DWORD),("links",W.DWORD),("index_hi",W.DWORD),("index_lo",W.DWORD)]
def _native():
    if os.name!="nt":raise RuntimeError("Native scoped folders require Windows")
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.GetDriveTypeW.argtypes=[W.LPCWSTR];k.GetDriveTypeW.restype=W.UINT
    k.CreateFileW.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,W.LPVOID,W.DWORD,W.DWORD,W.HANDLE];k.CreateFileW.restype=W.HANDLE
    k.GetFileInformationByHandle.argtypes=[W.HANDLE,ctypes.POINTER(Info)];k.GetFileInformationByHandle.restype=W.BOOL
    k.CloseHandle.argtypes=[W.HANDLE];k.CloseHandle.restype=W.BOOL
    k.ReadFile.argtypes=[W.HANDLE,W.LPVOID,W.DWORD,ctypes.POINTER(W.DWORD),W.LPVOID];k.ReadFile.restype=W.BOOL
    k.WriteFile.argtypes=k.ReadFile.argtypes;k.WriteFile.restype=W.BOOL
    k.SetFilePointerEx.argtypes=[W.HANDLE,ctypes.c_longlong,W.LPVOID,W.DWORD];k.SetFilePointerEx.restype=W.BOOL
    k.FlushFileBuffers.argtypes=[W.HANDLE];k.FlushFileBuffers.restype=W.BOOL
    k.SetFileInformationByHandle.argtypes=[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD];k.SetFileInformationByHandle.restype=W.BOOL
    return k
def _component(s):
    if (not s or s in (".","..") or len(s)>100 or s[-1] in ". " or RESERVED.match(s)
        or any(ch in '<>:"/\\|?*' or ord(ch)<32 for ch in s)):
        raise ValueError("Unsafe Windows file component")
    if PRIVATE_PATH.search(s):raise ValueError("Credential or private session path denied")
    return s

def _text_file(parts):
    if Path(parts[-1]).suffix.casefold() not in TEXT_SUFFIXES:raise ValueError("Use a non-executable TXT, MD, CSV or JSON file")

def _safe_content(raw):
    try:text=raw.decode("utf-8-sig",errors="strict")
    except UnicodeError:raise ValueError("Only UTF-8 text content is allowed") from None
    if any(ord(c)<32 and c not in "\n\r\t" or ord(c)==127 for c in text):raise ValueError("Unsafe control characters in scoped file")
    if SECRET.search(text) or PRIVATE_TEXT.search(text) or re.search(r"(?<!\d)(?:\d[ -]?){4,}(?!\d)",text):raise ValueError("Potentially sensitive text denied")
    return raw

def _relative(value):
    if not isinstance(value,str) or len(value)>350 or "\\" in value:raise ValueError("Use a slash-separated relative path")
    parts=value.split("/")
    if not 1<=len(parts)<=5:raise ValueError("Use up to five path components")
    return tuple(_component(s) for s in parts)
def _root(value):
    if not isinstance(value,str) or len(value)>260 or value.startswith(("\\\\","//")):raise ValueError("Choose a local absolute drive directory")
    p=PureWindowsPath(value)
    if not p.is_absolute() or not re.fullmatch(r"[A-Za-z]:",p.drive) or len(p.parts)<3:raise ValueError("Choose a local directory, not a drive root")
    original=value.replace("\\","/").split("/")[1:]
    if any(not s or s in (".","..") for s in original):raise ValueError("Root must be an exact directory path")
    for s in p.parts[1:]:_component(s)
    path=Path(str(p))
    home=Path.home()
    if path==home or path in home.parents or (len(path.parts)==3 and path.parts[1].casefold()=="users"):
        raise ValueError("Select a specific nested folder, not a user profile")
    system=Path(os.environ.get("SystemRoot",r"C:\Windows"))
    if path==system or system in path.parents or path.parts[1].casefold() in {"program files","program files (x86)","programdata","windows","system volume information","$recycle.bin"}:raise ValueError("System directories are not allowed")
    return path
def _info(k,h):
    i=Info()
    if not k.GetFileInformationByHandle(h,ctypes.byref(i)):raise OSError("Could not inspect native file identity")
    if i.attributes & REPARSE:raise ValueError("Reparse point or symbolic link denied")
    return i
def _id(i):
    return (i.volume,i.index_hi,i.index_lo)
def _size(i):
    return (i.size_hi<<32)|i.size_lo
@contextmanager
def _handle(k,path,access,share,creation=OPEN,directory=False):
    h=k.CreateFileW(str(path),access,share,None,creation,FLAGS,None)
    if h is None or h==INVALID:raise OSError("Cannot open exact scoped file or directory (missing, occupied or denied)")
    try:
        i=_info(k,h)
        if bool(i.attributes & DIR)!=directory:raise ValueError("Unexpected file type")
        if not directory and i.links!=1:raise ValueError("Hardlinked files are not allowed")
        yield h,i
    finally:k.CloseHandle(h)
@contextmanager
def _pinned(k,root,parts=(),expected=None):
    with ExitStack() as stack:
        # Lock every ancestor against deletion/rename, refusing any junction.
        path=Path(root.anchor)
        if k.GetDriveTypeW(str(path)) not in (2,3):raise ValueError("Only local fixed or removable drives are supported")
        sequence=[path]
        for part in root.parts[1:]:path=path/part;sequence.append(path)
        for p in sequence:
            _,i=stack.enter_context(_handle(k,p,ATTR,SHARE_R|SHARE_W,directory=True))
        if expected is not None and _id(i)!=expected:raise ValueError("Granted root identity changed")
        identity=_id(i)
        path=root
        for part in parts:
            path=path/part
            stack.enter_context(_handle(k,path,ATTR,SHARE_R|SHARE_W,directory=True))
        yield path,identity
def _read(k,h,i):
    size=_size(i)
    if size>MAX_BYTES:raise ValueError("File exceeds scoped size limit")
    data=ctypes.create_string_buffer(max(1,size))
    count=W.DWORD()
    if not k.ReadFile(h,data,size,ctypes.byref(count),None) or count.value!=size:raise OSError("Exact file read failed")
    return data.raw[:size]
def _digest(data):return hashlib.sha256(data).hexdigest()
def _rename(k,h,path):
    # FILE_RENAME_INFO with ReplaceIfExists=FALSE; source is the held handle.
    value=str(path)
    class Rename(ctypes.Structure):
        _fields_=[("replace",W.BOOL),("root",W.HANDLE),("length",W.DWORD),("name",W.WCHAR*(len(value)+1))]
    info=Rename(False,None,len(value.encode("utf-16-le")),value)
    if not k.SetFileInformationByHandle(h,3,ctypes.byref(info),ctypes.sizeof(info)):raise OSError("Native no-overwrite rename refused")
def _delete_own(k,h):
    # Delete only the native handle we created; no filename cleanup races.
    flag=ctypes.c_ubyte(1)
    if not k.SetFileInformationByHandle(h,4,ctypes.byref(flag),ctypes.sizeof(flag)):raise OSError("Could not remove staged file")
@dataclass(frozen=True)
class Grant:
    root:Path
    identity:tuple
    rights:frozenset
    expires:float
class ScopedFiles:
    def __init__(self,stopped=lambda:False):
        self.stopped=stopped;self.lock=threading.RLock();self.grant=None;self.pending={}
    def _active(self):
        if self.stopped():raise RuntimeError("Global stop is active")
        if self.grant is None or self.grant.expires<=time.monotonic():raise RuntimeError("No active directory grant")
        return self.grant
    def revoke(self):
        with self.lock:self.grant=None;self.pending.clear()
    def grant_directory(self,root,rights,confirm):
        if confirm is not True:raise ValueError("Explicit owner confirmation required")
        if not isinstance(rights,(list,tuple)) or not rights or not set(rights)<=RIGHTS or len(set(rights))!=len(rights):raise ValueError("Select exact supported rights")
        path=_root(root);k=_native()
        with self.lock:
            if self.stopped():raise RuntimeError("Global stop is active")
            with _pinned(k,path) as (_,identity):pass
            self.grant=Grant(path,identity,frozenset(rights),time.monotonic()+900);self.pending.clear()
            return {"root":str(path),"rights":sorted(rights),"expires_seconds":900,"recursive":False}
    def preview(self,operation,path,*,destination=None,content_base64=None,query=None):
        with self.lock:
            grant=self._active();k=_native()
            if operation not in grant.rights:raise ValueError("Operation not covered by exact owner grant")
            parts=() if operation=="search" and path=="" else _relative(path)
            if operation!="search":_text_file(parts)
            if operation!="organize" and destination is not None:raise ValueError("Destination is only allowed for organize")
            if operation!="write" and content_base64 is not None:raise ValueError("Content only for write")
            if operation!="search" and query is not None:raise ValueError("Query only for search")
            spec={"operation":operation,"path":path,"destination":destination,"content_base64":content_base64,"query":query}
            review={"operation":operation,"path":path,"destination":destination,"executed":False}
            if operation=="search":
                if not isinstance(query,str) or len(query)>80 or any(ord(c)<32 for c in query):raise ValueError("Use bounded filename search")
                with _pinned(k,grant.root,parts,grant.identity):pass
            elif operation=="write":
                if not isinstance(content_base64,str) or len(content_base64)>349528:raise ValueError("Use bounded base64 bytes")
                try:raw=base64.b64decode(content_base64,validate=True)
                except ValueError:raise ValueError("Invalid base64")
                if len(raw)>MAX_BYTES:raise ValueError("File exceeds scoped size limit")
                _safe_content(raw)
                with _pinned(k,grant.root,parts[:-1],grant.identity) as (parent,_):
                    if os.path.lexists(parent/parts[-1]):raise ValueError("Existing target; overwrite denied")
                review.update(bytes=len(raw),sha256=_digest(raw))
            else:
                with _pinned(k,grant.root,parts[:-1],grant.identity) as (parent,_),_handle(k,parent/parts[-1],READ,SHARE_R) as (h,i):
                    raw=_safe_content(_read(k,h,i));spec["identity"]=_id(i);spec["digest"]=_digest(raw)
                    review.update(bytes=len(raw),sha256=spec["digest"])
                if operation=="organize":
                    dst=_relative(destination);_text_file(dst)
                    with _pinned(k,grant.root,dst[:-1],grant.identity) as (parent,_):
                        if os.path.lexists(parent/dst[-1]):raise ValueError("Existing destination; overwrite denied")
            if len(self.pending)>=16:self.pending.clear()
            token=secrets.token_urlsafe(24);self.pending[token]=(time.monotonic()+60,spec,grant)
            return {**review,"query":query,"approval_token":token,"expires_seconds":60}
    def execute(self,token,confirm):
        if confirm is not True:raise ValueError("Explicit exact-operation approval required")
        with self.lock:
            grant=self._active();item=self.pending.pop(token,None)
            if not item or item[0]<=time.monotonic() or item[2]!=grant:raise RuntimeError("Approval expired, revoked or already used")
            s=item[1];op=s["operation"];k=_native();parts=() if op=="search" and s["path"]=="" else _relative(s["path"])
            if op=="search":
                result=[]
                with _pinned(k,grant.root,parts,grant.identity) as (parent,_):
                    with os.scandir(parent) as entries:
                        for index,e in enumerate(entries):
                            if self.stopped():raise RuntimeError("Global stop is active")
                            if index>=MAX_ENTRIES:raise RuntimeError("Search exceeded bounded directory entry count; select a smaller folder")
                            try:_component(e.name)
                            except ValueError:continue
                            if s["query"].casefold() not in e.name.casefold():continue
                            # Never follow entries; no read or content traversal.
                            try:
                                is_dir=e.is_dir(follow_symlinks=False)
                                if not is_dir:_text_file((e.name,))
                                with _handle(k,parent/e.name,ATTR,SHARE_R|SHARE_W,directory=is_dir):
                                    result.append({"name":e.name,"directory":is_dir})
                            except (OSError,ValueError):continue
                return {"operation":op,"entries":sorted(result,key=lambda e:e["name"].casefold()),"recursive":False}
            if op=="write":
                data=_safe_content(base64.b64decode(s["content_base64"],validate=True))
                with _pinned(k,grant.root,parts[:-1],grant.identity) as (parent,_):
                    # Create an unpublished same-directory staging file with no share access.
                    stage=parent/(".agent-stage-"+secrets.token_hex(12))
                    with _handle(k,stage,WRITE|READ|DELETE,0,CREATE_NEW) as (h,i):
                        published=False
                        try:
                            count=W.DWORD();buffer=ctypes.create_string_buffer(data)
                            if not k.WriteFile(h,buffer,len(data),ctypes.byref(count),None) or count.value!=len(data) or not k.FlushFileBuffers(h):raise OSError("Write failed")
                            if not k.SetFilePointerEx(h,0,None,0) or _read(k,h,_info(k,h))!=data:raise OSError("Staged file readback mismatch")
                            if self.stopped():raise RuntimeError("Global stop is active")
                            _rename(k,h,parent/parts[-1]);published=True
                        finally:
                            if not published:_delete_own(k,h)
                return {"operation":op,"path":s["path"],"sha256":_digest(data),"bytes":len(data),"overwritten":False}
            access=READ|(DELETE if op=="organize" else 0)
            with _pinned(k,grant.root,parts[:-1],grant.identity) as (parent,_),_handle(k,parent/parts[-1],access,SHARE_R) as (h,i):
                data=_read(k,h,i)
                current=_info(k,h)
                if current.links!=1 or _id(current)!=s["identity"] or _digest(data)!=s["digest"]:raise ValueError("Reviewed file identity or bytes changed")
                if self.stopped():raise RuntimeError("Global stop is active")
                if op=="read":return {"operation":op,"path":s["path"],"sha256":_digest(data),"bytes":len(data),"content_base64":base64.b64encode(data).decode("ascii")}
                dst=_relative(s["destination"])
                with _pinned(k,grant.root,dst[:-1],grant.identity) as (dst_parent,_):
                    _rename(k,h,dst_parent/dst[-1])
                return {"operation":op,"path":s["path"],"destination":s["destination"],"sha256":_digest(data),"bytes":len(data),"overwritten":False}
