"""Owner-selected PNG/JPEG text extraction using the installed Windows OCR API.

No executable or script is selected by the user, no paths are sent to the
recognizer, and no image is rendered or uploaded. The only child is the
trusted Windows PowerShell executable running a fixed in-memory WinRT command.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import subprocess
import threading
import time
import zlib

MAX_INPUT=256*1024
MAX_OUTPUT=256*1024
MAX_PIXELS=2_500_000
MAX_DIM=2048
MEMORY_LIMIT=256*1024*1024
MIN_AVAILABLE=512*1024*1024
_SLOT=threading.BoundedSemaphore(1)

def _dimension(width,height):
    if not 1<=width<=MAX_DIM or not 1<=height<=MAX_DIM or width*height>MAX_PIXELS:
        raise ValueError("Image dimensions exceed local OCR limit")
    return width,height

def _png(data):
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):raise ValueError("Invalid PNG signature")
    pos=8;size=None;idat=False;count=0
    # No compressed metadata, animated images, arbitrary auxiliary streams,
    # or palette mode. Data itself is decoded only inside the limited child.
    allowed={b"IHDR",b"IDAT",b"IEND",b"pHYs",b"sRGB",b"gAMA",b"cHRM",b"bKGD",b"tRNS"}
    while pos+12<=len(data):
        length=int.from_bytes(data[pos:pos+4],"big");f=data[pos+4:pos+8];end=pos+12+length
        count+=1
        if count>256 or f not in allowed or end>len(data):raise ValueError("Unsafe PNG chunk")
        content=data[pos+8:pos+8+length]
        if zlib.crc32(f+content)&0xffffffff!=int.from_bytes(data[pos+8+length:end],"big"):
            raise ValueError("Invalid PNG chunk CRC")
        if size is None:
            if f!=b"IHDR" or length!=13:raise ValueError("PNG header missing")
            w,h,depth,color,compression,filter_method,interlace=struct.unpack(">IIBBBBB",content)
            if depth!=8 or color not in (0,2,6) or compression!=0 or filter_method!=0 or interlace!=0:
                raise ValueError("Unsupported PNG raster encoding")
            size=_dimension(w,h)
        elif f==b"IHDR":raise ValueError("Duplicate PNG header")
        if f==b"IDAT":idat=True
        if f==b"IEND":
            if length or end!=len(data) or not idat:raise ValueError("Invalid PNG ending")
            return size
        pos=end
    raise ValueError("PNG incomplete")

def _jpeg(data):
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError("Invalid JPEG signature")
    frame=None;pos=2;count=0
    while pos+4<len(data):
        if data[pos]!=255:raise ValueError("Invalid JPEG segment")
        while pos<len(data) and data[pos]==255:pos+=1
        if pos>=len(data)-2:raise ValueError("Invalid JPEG segment marker")
        marker=data[pos];pos+=1;count+=1
        # Restrict to ordinary 8-bit JFIF/JPEG coding. Exclude EXIF/ICC/
        # embedded thumbnail metadata and unusual frame schemes.
        if count>128 or marker not in {0xc0,0xc1,0xc2,0xc4,0xdb,0xdd,0xda,0xe0,0xee,0xfe}:
            raise ValueError("Unsupported JPEG segment")
        length=int.from_bytes(data[pos:pos+2],"big");end=pos+length
        if length<2 or end>len(data)-2:raise ValueError("Invalid JPEG segment length")
        content=data[pos+2:end]
        if marker in {0xc0,0xc1,0xc2}:
            if frame is not None or len(content)<6 or content[0]!=8 or content[5] not in (1,3) or len(content)!=6+3*content[5]:
                raise ValueError("Unsupported JPEG frame")
            frame=_dimension(int.from_bytes(content[3:5],"big"),int.from_bytes(content[1:3],"big"))
        if marker==0xe0 and not content.startswith(b"JFIF\x00"):raise ValueError("Unsupported JPEG metadata")
        if marker==0xee and not content.startswith(b"Adobe"):raise ValueError("Unsupported JPEG metadata")
        if marker==0xda:
            if frame is None or end>=len(data)-2:raise ValueError("JPEG scan missing")
            return frame
        pos=end
    raise ValueError("JPEG incomplete")

def validate_image(fmt,data):
    if not isinstance(data,bytes) or not 1<=len(data)<=MAX_INPUT:raise ValueError("Image size exceeds local OCR limit")
    if fmt=="png":return _png(data)
    if fmt in ("jpg","jpeg"):return _jpeg(data)
    raise ValueError("Unsupported image type")

_SCRIPT=r"""
$ErrorActionPreference="Stop";$ProgressPreference="SilentlyContinue"
[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[void][Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
[void][Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods()|Where-Object { $_.Name -eq "AsTask" -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 }|Select-Object -First 1
function Await-Op($Operation,$Type){$task=$asTask.MakeGenericMethod($Type).Invoke($null,@($Operation));return $task.GetAwaiter().GetResult()}
$bytes=[Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())
if($bytes.Length -lt 1 -or $bytes.Length -gt 262144){throw "Image byte limit"}
$sha=[Security.Cryptography.SHA256]::Create()
try {$digest=([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace("-","").ToLowerInvariant()}finally{$sha.Dispose()}
$stream=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer=[Windows.Storage.Streams.DataWriter]::new($stream.GetOutputStreamAt(0))
$writer.WriteBytes($bytes)
[void](Await-Op $writer.StoreAsync() ([uint32]))
[void]$writer.DetachStream();$writer.Dispose();$stream.Seek(0)
$decoder=Await-Op ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$w=[int]$decoder.PixelWidth;$h=[int]$decoder.PixelHeight
if($w -lt 1 -or $h -lt 1 -or $w -gt 2048 -or $h -gt 2048 -or ($w*$h) -gt 2500000){throw "Image dimension limit"}
$language=[Windows.Globalization.Language]::new("en-US")
$ocr=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
if($null -eq $ocr){throw "Local en-US OCR unavailable"}
$bitmap=Await-Op ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
try{
    $result=Await-Op ($ocr.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $text=[string]$result.Text
    if($text.Length -gt 60000){throw "OCR text limit"}
    $answer=[ordered]@{digest=$digest;pid=$PID;width=$w;height=$h;language="en-US";text=$text}
    [Console]::WriteLine(($answer|ConvertTo-Json -Compress))
}finally{$bitmap.Dispose();$stream.Dispose()}
"""

def _trusted_executable():
    if os.name!="nt":raise RuntimeError("Local Windows OCR unavailable on this OS")
    import ctypes as ct
    win=ct.create_unicode_buffer(32768)
    n=ct.windll.kernel32.GetWindowsDirectoryW(win,len(win))
    if not 1<=n<len(win):raise RuntimeError("Windows directory unavailable")
    path=Path(win.value)/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise RuntimeError("Trusted Windows OCR runner unavailable")
    with path.open("rb") as handle:
        if handle.read(2)!=b"MZ":raise RuntimeError("Trusted Windows runner is not a PE executable")
    return path

def _limit_child(proc,*,memory_limit=MEMORY_LIMIT):
    if memory_limit not in (MEMORY_LIMIT,1536*1024**2):raise ValueError("Unsupported native worker memory limit")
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
    kernel.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];kernel.AssignProcessToJobObject.restype=w.BOOL
    kernel.CloseHandle.argtypes=[w.HANDLE];kernel.CloseHandle.restype=w.BOOL
    handle=kernel.CreateJobObjectW(None,None)
    info=Ext();info.BasicLimitInformation.LimitFlags=0x100|0x8|0x2000
    info.BasicLimitInformation.ActiveProcessLimit=1;info.ProcessMemoryLimit=memory_limit
    if not handle:raise RuntimeError("OCR worker memory cap unavailable")
    if not kernel.SetInformationJobObject(handle,9,ct.byref(info),ct.sizeof(info)) or not kernel.AssignProcessToJobObject(handle,int(proc._handle)):
        kernel.CloseHandle(handle);raise RuntimeError("OCR worker memory cap unavailable")
    return lambda:kernel.CloseHandle(handle)

def extract_image(fmt,data,check):
    dimensions=validate_image(fmt,data)
    if os.name!="nt":raise RuntimeError("Local Windows OCR unavailable on this OS")
    from .resource_report import system_memory
    available=system_memory().get("available_bytes")
    if type(available) is not int or available<MIN_AVAILABLE:raise RuntimeError("Local OCR deferred by memory policy")
    if not _SLOT.acquire(blocking=False):raise RuntimeError("Local OCR worker already active")
    proc=None;close_job=None
    try:
        check()
        exe=_trusted_executable()
        env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
        proc=subprocess.Popen([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-Command",_SCRIPT],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=str(exe.parent),env=env,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        close_job=_limit_child(proc)  # no image bytes handed to runner before job assignment
        payload=base64.b64encode(data);deadline=time.monotonic()+15
        while True:
            check()
            if time.monotonic()>=deadline:raise RuntimeError("OCR deadline exceeded")
            try:out,_=proc.communicate(payload,timeout=.2);break
            except subprocess.TimeoutExpired:payload=None
        check()
        if proc.returncode!=0 or not 1<=len(out)<=MAX_OUTPUT:raise ValueError("Local Windows OCR unavailable")
        value=json.loads(out)
        if (not isinstance(value,dict) or set(value)!={"digest","pid","width","height","language","text"} or
            value["digest"]!=hashlib.sha256(data).hexdigest() or value["pid"]!=proc.pid or proc.pid==os.getpid() or
            (value["width"],value["height"])!=dimensions or value["language"]!="en-US" or
            not isinstance(value["text"],str) or not value["text"].strip() or len(value["text"])>60000):
            raise ValueError("Local OCR result receipt mismatch")
        text=value["text"]
        return text,"import_windows_ocr_en_us_v1",[(1,0,len(text))]
    finally:
        if close_job is not None:close_job()
        if proc is not None and proc.poll() is None:
            proc.kill();proc.wait(timeout=2)
        if proc is not None:
            if proc.stdin and not proc.stdin.closed:proc.stdin.close()
            if proc.stdout and not proc.stdout.closed:proc.stdout.close()
        _SLOT.release()
