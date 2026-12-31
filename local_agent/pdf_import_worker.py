"""Fixed PDF text-only extraction child; bounded input/output, memory and deadline."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
from io import BytesIO

MAX_INPUT=256*1024
MAX_OUTPUT=256*1024
MAX_TEXT=60000
MEMORY_LIMIT=192*1024*1024
_SLOT=threading.BoundedSemaphore(1)

def _limit_process():
    if os.name=="nt":
        import ctypes as ct
        from ctypes import wintypes as w
        class Basic(ct.Structure):
            _fields_=[("PerProcessUserTimeLimit",ct.c_int64),("PerJobUserTimeLimit",ct.c_int64),
                       ("LimitFlags",w.DWORD),("MinimumWorkingSetSize",ct.c_size_t),("MaximumWorkingSetSize",ct.c_size_t),
                       ("ActiveProcessLimit",w.DWORD),("Affinity",ct.c_size_t),("PriorityClass",w.DWORD),("SchedulingClass",w.DWORD)]
        class Io(ct.Structure):
            _fields_=[(n,ct.c_uint64) for n in ("ReadOperationCount","WriteOperationCount","OtherOperationCount",
                                             "ReadTransferCount","WriteTransferCount","OtherTransferCount")]
        class Ext(ct.Structure):
            _fields_=[("BasicLimitInformation",Basic),("IoInfo",Io),("ProcessMemoryLimit",ct.c_size_t),
                     ("JobMemoryLimit",ct.c_size_t),("PeakProcessMemoryUsed",ct.c_size_t),("PeakJobMemoryUsed",ct.c_size_t)]
        kernel=ct.WinDLL("kernel32",use_last_error=True)
        kernel.CreateJobObjectW.argtypes=[ct.c_void_p,w.LPCWSTR];kernel.CreateJobObjectW.restype=w.HANDLE
        kernel.SetInformationJobObject.argtypes=[w.HANDLE,ct.c_int,ct.c_void_p,w.DWORD];kernel.SetInformationJobObject.restype=w.BOOL
        kernel.GetCurrentProcess.restype=w.HANDLE
        kernel.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];kernel.AssignProcessToJobObject.restype=w.BOOL
        handle=kernel.CreateJobObjectW(None,None)
        info=Ext();info.BasicLimitInformation.LimitFlags=0x100|0x8
        info.BasicLimitInformation.ActiveProcessLimit=1;info.ProcessMemoryLimit=MEMORY_LIMIT
        if not handle or not kernel.SetInformationJobObject(handle,9,ct.byref(info),ct.sizeof(info)) or not kernel.AssignProcessToJobObject(handle,kernel.GetCurrentProcess()):
            raise RuntimeError("PDF worker could not establish memory limit")
        # Keep the job handle alive until process exit.
        return handle
    import resource
    resource.setrlimit(resource.RLIMIT_AS,(MEMORY_LIMIT,MEMORY_LIMIT))
    resource.setrlimit(resource.RLIMIT_CPU,(4,5))
    return True

def _extract(data):
    from pypdf import PdfReader
    if not 1<=len(data)<=MAX_INPUT or not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)\r?\n",data) or not data.rstrip().endswith(b"%%EOF"):
        raise ValueError("Unsupported PDF")
    reader=PdfReader(BytesIO(data),strict=True)
    if reader.is_encrypted:raise ValueError("Encrypted PDF unsupported")
    root=reader.trailer["/Root"].get_object()
    if any(k in root for k in ("/OpenAction","/AA","/AcroForm","/Names","/AF")):
        raise ValueError("Interactive or embedded PDF unsupported")
    if not 1<=len(reader.pages)<=12:raise ValueError("PDF page limit")
    pieces=[];ranges=[];offset=0
    for number,page in enumerate(reader.pages,1):
        if any(k in page for k in ("/AA","/Annots","/AF")):
            raise ValueError("Annotated/interactive PDF unsupported")
        text=page.extract_text() or ""
        # PDF form-feed is a page separator, not part of retrieved excerpt.
        text=text.replace("\f","\n")
        if pieces:offset+=2
        if len(text)+offset>MAX_TEXT:raise ValueError("PDF text limit")
        pieces.append(text);ranges.append((number,offset,offset+len(text)));offset+=len(text)
    text="\n\n".join(pieces)
    if not text.strip():raise ValueError("No text layer; OCR unavailable")
    return {"digest":hashlib.sha256(data).hexdigest(),"text":text,"ranges":ranges,"pid":os.getpid()}

def main():
    try:
        _limit_process()
        if len(sys.argv)==2:
            # A Windows venv redirector launches another PID. The parent uses the
            # actual base interpreter and its own trusted venv package directory.
            support=Path(sys.argv[1]).resolve(strict=True)
            if not support.is_dir() or support.name!="site-packages" or not (support/"pypdf"/"__init__.py").is_file():
                raise ValueError("Approved local PDF parser unavailable")
            sys.path.insert(0,str(support))
        elif len(sys.argv)!=1:raise ValueError("Unexpected worker arguments")
        data=sys.stdin.buffer.read(MAX_INPUT+1)
        value=_extract(data);out=json.dumps(value,ensure_ascii=False,separators=(",",":")).encode()
        if len(out)>MAX_OUTPUT:raise ValueError("PDF output limit")
        sys.stdout.buffer.write(out);sys.stdout.buffer.flush();return 0
    except Exception:return 1

def extract_pdf(data,check):
    if not 1<=len(data)<=MAX_INPUT:raise ValueError("PDF input limit")
    if not _SLOT.acquire(blocking=False):raise RuntimeError("PDF extraction already active")
    proc=None
    try:
        check()
        script=Path(__file__).resolve(strict=True)
        env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
        command=[sys.executable,"-I","-B",str(script)]
        if os.name=="nt" and sys.prefix!=sys.base_prefix:
            import sysconfig
            support=Path(sysconfig.get_path("purelib")).resolve(strict=True)
            if not support.is_relative_to(Path(sys.prefix).resolve(strict=True)) or not (support/"pypdf"/"__init__.py").is_file():
                raise RuntimeError("Approved local PDF parser unavailable")
            command=[sys._base_executable,"-I","-B",str(script),str(support)]
        proc=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,cwd=script.parent,env=env,
                              creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0) if os.name=="nt" else 0)
        deadline=time.monotonic()+8
        payload=data
        while True:
            check()
            if time.monotonic()>=deadline:raise RuntimeError("PDF extraction deadline exceeded")
            try:
                out,_=proc.communicate(payload,timeout=.2);break
            except subprocess.TimeoutExpired:payload=None
        check()
        if proc.returncode!=0 or not 1<=len(out)<=MAX_OUTPUT:raise ValueError("PDF text extraction unavailable")
        result=json.loads(out)
        if (not isinstance(result,dict) or set(result)!={"digest","text","ranges","pid"} or
            result["digest"]!=hashlib.sha256(data).hexdigest() or result["pid"]!=proc.pid or proc.pid==os.getpid()):
            raise ValueError("PDF extraction receipt mismatch")
        return result["text"],"import_pdf_page_text_v1",result["ranges"]
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill();proc.wait(timeout=2)
        if proc is not None:
            if proc.stdin and not proc.stdin.closed:proc.stdin.close()
            if proc.stdout and not proc.stdout.closed:proc.stdout.close()
        _SLOT.release()

if __name__=="__main__":raise SystemExit(main())
