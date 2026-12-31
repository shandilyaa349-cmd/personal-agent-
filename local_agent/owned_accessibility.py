"""Native MSAA properties from exact app-owned Windows controls, not desktop enumeration."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
import os
import sys
import uuid

ROLE_SYSTEM_TEXT=0x2a
ROLE_SYSTEM_CHECKBUTTON=0x2c
STATE_SYSTEM_CHECKED=0x10
STATE_SYSTEM_READONLY=0x40
VT_I4=3
OBJID_CLIENT=0xfffffffc


class _Record(ctypes.Structure):
    _fields_=[("record",ctypes.c_void_p),("info",ctypes.c_void_p)]


class _Values(ctypes.Union):
    _fields_=[("lVal",ctypes.c_long),("ptr",ctypes.c_void_p),("record",_Record),("llVal",ctypes.c_longlong)]


class _Variant(ctypes.Structure):
    _anonymous_=("value",)
    _fields_=[("vt",ctypes.c_ushort),("reserved1",ctypes.c_ushort),("reserved2",ctypes.c_ushort),("reserved3",ctypes.c_ushort),("value",_Values)]


def _bind(lib,name,result,*args):
    fn=getattr(lib,name)
    fn.restype=result
    fn.argtypes=args
    return fn


def read_owned_client(window,parent):
    """Role/state for CHILDID_SELF of a same-thread/process child, fail closed."""
    if sys.platform!="win32" or not window or not parent:
        raise OSError("Windows MSAA owned client required.")
    user=ctypes.WinDLL("user32",use_last_error=True)
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    tid=_bind(kernel,"GetCurrentThreadId",W.DWORD)()
    window_thread=_bind(user,"GetWindowThreadProcessId",W.DWORD,W.HWND,ctypes.POINTER(W.DWORD))
    visible=_bind(user,"IsWindowVisible",W.BOOL,W.HWND)
    for hwnd in (window,parent):
        pid=W.DWORD()
        if window_thread(hwnd,ctypes.byref(pid))!=tid or pid.value!=os.getpid() or not visible(hwnd):
            raise OSError("MSAA ownership verification failed.")
    if not _bind(user,"IsChild",W.BOOL,W.HWND,W.HWND)(parent,window):
        raise OSError("MSAA child relationship not verified.")
    return _client_properties(window)


def _client_properties(window):
    """Internal provider read; caller must independently pin permitted HWND identity."""
    oleacc=ctypes.WinDLL("oleacc")
    ole32=ctypes.WinDLL("ole32")
    oleaut=ctypes.WinDLL("oleaut32")
    com_init=_bind(ole32,"CoInitializeEx",ctypes.c_long,ctypes.c_void_p,W.DWORD)
    uninit=_bind(ole32,"CoUninitialize",None)
    variant_clear=_bind(oleaut,"VariantClear",ctypes.c_long,ctypes.POINTER(_Variant))
    result=com_init(None,2)
    if result not in (0,1):
        raise OSError("MSAA COM initialization failed.")
    pointer=ctypes.c_void_p()
    release=None
    try:
        iid=(ctypes.c_ubyte*16).from_buffer_copy(uuid.UUID("618736e0-3c3d-11cf-810c-00aa00389b71").bytes_le)
        get=_bind(oleacc,"AccessibleObjectFromWindow",ctypes.c_long,W.HWND,W.DWORD,ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p))
        if get(window,OBJID_CLIENT,ctypes.byref(iid),ctypes.byref(pointer))!=0 or not pointer.value:
            raise OSError("MSAA client unavailable.")
        vtbl=ctypes.cast(pointer,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release=ctypes.WINFUNCTYPE(W.ULONG,ctypes.c_void_p)(vtbl[2])
        prop_type=ctypes.WINFUNCTYPE(ctypes.c_long,ctypes.c_void_p,_Variant,ctypes.POINTER(_Variant))
        child=_Variant()
        child.vt=VT_I4
        child.lVal=0  # CHILDID_SELF only, no traversal into arbitrary providers
        fields={}
        for index,label in ((13,"role_id"),(14,"state_bits")):
            output=_Variant()
            try:
                if prop_type(vtbl[index])(pointer,child,ctypes.byref(output))!=0 or output.vt!=VT_I4:
                    raise OSError("MSAA native role or state not available.")
                fields[label]=int(output.lVal)
            finally:
                variant_clear(ctypes.byref(output))
        return {"provider":"windows_msaa",**fields}
    finally:
        if release is not None:release(pointer)
        uninit()
