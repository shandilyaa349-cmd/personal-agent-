"""App-owned native Windows text fixture. No global input, screenshots or external windows."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
import os
import sys
import threading
import time
import uuid

# Constants are independent of Win32 import; non-Windows returns unsupported.
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_COMMAND = 0x0111
WM_SETTEXT = 0x000C
EM_SETREADONLY = 0x00CF
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_BORDER = 0x00800000
WS_EX_CLIENTEDGE = 0x00000200
ES_AUTOHSCROLL = 0x0080
ES_READONLY = 0x0800
PM_REMOVE = 1
SW_SHOWNOACTIVATE = 4
TAKEOVER_ID = 1001
CLOSE_ID = 1002


def _api():
    if sys.platform != "win32":
        raise OSError("Windows native editor unavailable")
    u = ctypes.WinDLL("user32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT,W.HWND,W.UINT,W.WPARAM,W.LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style",W.UINT),("lpfnWndProc",WNDPROC),("cbClsExtra",ctypes.c_int),
                    ("cbWndExtra",ctypes.c_int),("hInstance",W.HINSTANCE),
                    ("hIcon",W.HICON),("hCursor",W.HANDLE),("hbrBackground",W.HBRUSH),
                    ("lpszMenuName",W.LPCWSTR),("lpszClassName",W.LPCWSTR)]

    def bind(lib, name, result, *args):
        f = getattr(lib,name)
        f.argtypes = args
        f.restype = result
        return f

    bind(k,"GetModuleHandleW",W.HMODULE,W.LPCWSTR)
    bind(k,"GetCurrentThreadId",W.DWORD)
    bind(k,"ProcessIdToSessionId",W.BOOL,W.DWORD,ctypes.POINTER(W.DWORD))
    bind(u,"GetProcessWindowStation",W.HANDLE)
    bind(u,"GetThreadDesktop",W.HANDLE,W.DWORD)
    bind(u,"OpenInputDesktop",W.HANDLE,W.DWORD,W.BOOL,W.DWORD)
    bind(u,"CloseDesktop",W.BOOL,W.HANDLE)
    bind(u,"GetUserObjectInformationW",W.BOOL,W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD,ctypes.POINTER(W.DWORD))
    bind(u,"RegisterClassW",W.ATOM,ctypes.POINTER(WNDCLASS))
    bind(u,"UnregisterClassW",W.BOOL,W.LPCWSTR,W.HINSTANCE)
    bind(u,"DefWindowProcW",LRESULT,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
    bind(u,"CreateWindowExW",W.HWND,W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,ctypes.c_int,
         ctypes.c_int,ctypes.c_int,ctypes.c_int,W.HWND,W.HMENU,W.HINSTANCE,W.LPVOID)
    bind(u,"DestroyWindow",W.BOOL,W.HWND)
    bind(u,"IsWindow",W.BOOL,W.HWND)
    bind(u,"IsWindowVisible",W.BOOL,W.HWND)
    bind(u,"IsChild",W.BOOL,W.HWND,W.HWND)
    bind(u,"GetWindowThreadProcessId",W.DWORD,W.HWND,ctypes.POINTER(W.DWORD))
    bind(u,"GetClassNameW",ctypes.c_int,W.HWND,W.LPWSTR,ctypes.c_int)
    bind(u,"GetWindowTextLengthW",ctypes.c_int,W.HWND)
    bind(u,"GetWindowTextW",ctypes.c_int,W.HWND,W.LPWSTR,ctypes.c_int)
    bind(u,"SetWindowTextW",W.BOOL,W.HWND,W.LPCWSTR)
    bind(u,"SendMessageW",LRESULT,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
    bind(u,"ShowWindow",W.BOOL,W.HWND,ctypes.c_int)
    bind(u,"UpdateWindow",W.BOOL,W.HWND)
    bind(u,"PeekMessageW",W.BOOL,ctypes.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
    bind(u,"TranslateMessage",W.BOOL,ctypes.POINTER(W.MSG))
    bind(u,"DispatchMessageW",LRESULT,ctypes.POINTER(W.MSG))
    return u,k,WNDPROC,WNDCLASS


class NativeOwnedWindow:
    """Every HWND is created by this instance on its UI thread, never accepted as input."""
    def __init__(self, editor_id, on_takeover, on_close):
        self.u,self.k,self.WNDPROC,self.WNDCLASS = _api()
        self.pid = os.getpid()
        self.thread_id = self.k.GetCurrentThreadId()
        sid = W.DWORD()
        if not self.k.ProcessIdToSessionId(self.pid, ctypes.byref(sid)) or not sid.value:
            raise OSError("No interactive Windows session")
        self.session_id = sid.value
        if not self.active_input_desktop():
            raise OSError("No active interactive input desktop")
        self.cls = "PersonalAgentOwnedEditor_" + uuid.uuid4().hex
        self.instance = self.k.GetModuleHandleW(None)
        self.parent = self.edit = self.label = None
        self.closed = False
        self._registered = False
        self._on_takeover = on_takeover
        self._on_close = on_close

        @self.WNDPROC
        def handler(hwnd, msg, wp, lp):
            if msg == WM_COMMAND and (wp & 0xffff) == TAKEOVER_ID:
                self._on_takeover()
                return 0
            if msg == WM_CLOSE or (msg == WM_COMMAND and (wp & 0xffff) == CLOSE_ID):
                self._on_close()
                return 0
            if msg == WM_DESTROY:
                self.closed = True
                return 0
            return self.u.DefWindowProcW(hwnd,msg,wp,lp)

        self._proc = handler
        try:
            klass = self.WNDCLASS()
            klass.lpfnWndProc = self._proc
            klass.hInstance = self.instance
            klass.hbrBackground = 6  # COLOR_WINDOW + 1
            klass.lpszClassName = self.cls
            if not self.u.RegisterClassW(ctypes.byref(klass)):
                raise OSError("Native class registration failed")
            self._registered = True
            self.parent = self.u.CreateWindowExW(0,self.cls,"Personal Agent â€” owned editor preview",
                                                  WS_OVERLAPPEDWINDOW,100,120,600,200,
                                                  None,None,self.instance,None)
            if not self.parent:
                raise OSError("Native window creation failed")
            self.label = self._child("STATIC","Preview only. No text entered until dashboard approval.",0,14,14,550,25,2001)
            self.edit = self._child("EDIT","","edit",14,46,550,28,2002)
            self._child("BUTTON","Take over manually",0,14,86,180,28,TAKEOVER_ID)
            self._child("BUTTON","Close preview",0,210,86,160,28,CLOSE_ID)
            self.u.ShowWindow(self.parent,SW_SHOWNOACTIVATE)
            self.u.UpdateWindow(self.parent)
            if not self.owned() or not self.u.IsWindowVisible(self.parent):
                raise OSError("Visible owned native control was not verified")
        except BaseException:
            self.close()
            raise

    def _child(self, cls, caption, style, x,y,w,h,ident):
        flags = WS_CHILD|WS_VISIBLE
        ex = 0
        if style == "edit":
            flags |= ES_AUTOHSCROLL|ES_READONLY
            ex = WS_EX_CLIENTEDGE
        hwnd = self.u.CreateWindowExW(ex,cls,caption,flags,x,y,w,h,self.parent,
                                      W.HMENU(ident),self.instance,None)
        if not hwnd:
            raise OSError("Owned native child creation failed")
        return hwnd

    def active_input_desktop(self):
        # Verify Windows' current input desktop without inspecting any screen.
        # An invisible service desktop, lock screen or alternate desktop fails closed.
        def name(handle):
            if not handle:
                return None
            buf = ctypes.create_unicode_buffer(260)
            needed = W.DWORD()
            ok = self.u.GetUserObjectInformationW(handle,2,buf,ctypes.sizeof(buf),ctypes.byref(needed))
            return buf.value.casefold() if ok else None
        station = name(self.u.GetProcessWindowStation())
        thread = name(self.u.GetThreadDesktop(self.thread_id))
        active = self.u.OpenInputDesktop(0,False,1)  # DESKTOP_READOBJECTS
        if not active:
            return False
        try:
            return station == "winsta0" and thread == "default" and name(active) == thread
        finally:
            self.u.CloseDesktop(active)

    def _same_thread_process(self, hwnd):
        if not hwnd or self.k.GetCurrentThreadId() != self.thread_id or not self.u.IsWindow(hwnd):
            return False
        pid = W.DWORD()
        tid = self.u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        return tid == self.thread_id and pid.value == self.pid

    def owned(self):
        if not self._same_thread_process(self.parent) or not self._same_thread_process(self.edit):
            return False
        if not self.u.IsChild(self.parent,self.edit):
            return False
        cls = ctypes.create_unicode_buffer(64)
        return bool(self.u.GetClassNameW(self.edit,cls,len(cls))) and cls.value.casefold()=="edit"

    def proof(self):
        if not self.owned():
            raise OSError("Editor identity lost")
        return {"platform":"win32","process_id":self.pid,"ui_thread_id":self.thread_id,
                "windows_session_id":self.session_id,"window_handle":hex(self.parent),
                "control_handle":hex(self.edit),"native_visible":bool(self.u.IsWindowVisible(self.parent)),
                "target":"app_owned_edit_control","active_input_desktop":self.active_input_desktop()}

    def write_verified(self, text):
        if not self.owned() or not self.u.IsWindowVisible(self.parent) or not self.active_input_desktop():
            raise OSError("Scoped editor is no longer the visible owned target")
        if self.u.GetWindowTextLengthW(self.edit) != 0:
            raise OSError("Editor no longer empty")
        if not self.u.SetWindowTextW(self.edit,text):
            raise OSError("Native edit failed")
        size = self.u.GetWindowTextLengthW(self.edit)
        if not 1 <= size <= 240:
            raise OSError("Unexpected edit readback length")
        buf = ctypes.create_unicode_buffer(size+1)
        self.u.GetWindowTextW(self.edit,buf,len(buf))
        if not self.owned() or buf.value != text:
            raise OSError("Exact native control readback mismatch")
        self.u.SetWindowTextW(self.label,"Approved text entered and verified. Use Take over to edit manually.")
        return self.proof()

    def take_over(self):
        if self.owned() and self.active_input_desktop():
            self.u.SendMessageW(self.edit,EM_SETREADONLY,0,0)
            self.u.SetWindowTextW(self.label,"Manual takeover. Agent input and readback are disabled.")

    def pump(self):
        msg = W.MSG()
        # Bound work per iteration so STOP/expiry are checked even during UI activity.
        for _ in range(64):
            if not self.u.PeekMessageW(ctypes.byref(msg),None,0,0,PM_REMOVE):
                break
            self.u.TranslateMessage(ctypes.byref(msg))
            self.u.DispatchMessageW(ctypes.byref(msg))

    def close(self):
        if self.parent and self._same_thread_process(self.parent):
            self.u.DestroyWindow(self.parent)
        self.parent = self.edit = self.label = None
        if self._registered:
            self.u.UnregisterClassW(self.cls,self.instance)
            self._registered = False
        self.closed = True
