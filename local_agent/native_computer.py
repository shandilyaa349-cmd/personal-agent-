"""Target-scoped Win32 fixture. No screen DC, global input, or caller-supplied HWND."""
from __future__ import annotations

import ctypes
from ctypes import wintypes as W
import struct
import zlib

from .native_editor import NativeOwnedWindow, WS_CHILD, WS_VISIBLE, WS_EX_CLIENTEDGE, ES_READONLY
from .owned_accessibility import (read_owned_client, ROLE_SYSTEM_TEXT, ROLE_SYSTEM_CHECKBUTTON,
                                  STATE_SYSTEM_CHECKED, STATE_SYSTEM_READONLY)

_LINES = "\r\n".join("Synthetic scrolling line " + str(i) for i in range(1, 41))
BASE_TEXT = "Owned fixture sample\r\n" + _LINES
EDIT_ID = 2002
CHECK_ID = 3001
BM_CLICK = 0x00F5
BM_GETCHECK = 0x00F0
BM_SETCHECK = 0x00F1
EM_GETFIRSTVISIBLELINE = 0x00CE
EM_LINESCROLL = 0x00B6
EM_SETREADONLY = 0x00CF
EM_SETSEL = 0x00B1
WM_CHAR = 0x0102


def _bind(lib, name, restype, *argtypes):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = restype, argtypes
    return fn


def _png(width, height, bgra):
    rows = []
    for y in range(height):
        row = bgra[y * width * 4:(y+1)*width*4]
        rgb = bytearray(width*3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        rows.append(b"\0" + rgb)
    def chunk(name, data):
        value = name + data
        return struct.pack(">I", len(data)) + value + struct.pack(">I", zlib.crc32(value) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width,height,8,2,0,0,0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows),6)) + chunk(b"IEND", b""))


class NoChange(OSError):
    """Known bounded action had no verified state change; no success receipt."""


class ManualTakeover(OSError):
    """Owned child switched to manual input before an in-flight agent operation."""


class NativeComputerWindow(NativeOwnedWindow):
    def __init__(self, ident, on_takeover, on_close):
        super().__init__(ident, on_takeover, on_close)
        try:
            u = self.u
            _bind(u,"MoveWindow",W.BOOL,W.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,W.BOOL)
            _bind(u,"GetClientRect",W.BOOL,W.HWND,ctypes.POINTER(W.RECT))
            _bind(u,"GetWindowRect",W.BOOL,W.HWND,ctypes.POINTER(W.RECT))
            _bind(u,"GetDlgCtrlID",ctypes.c_int,W.HWND)
            _bind(u,"GetWindowLongW",ctypes.c_long,W.HWND,ctypes.c_int)
            _bind(u,"PrintWindow",W.BOOL,W.HWND,W.HDC,W.UINT)
            if not self.owned():
                raise OSError("Owned fixture identity not verified.")
            if not u.DestroyWindow(self.edit):
                raise OSError("Could not replace original fixture edit.")
            self.edit = None
            self.edit = u.CreateWindowExW(WS_EX_CLIENTEDGE,"EDIT",BASE_TEXT,
                WS_CHILD|WS_VISIBLE|ES_READONLY|0x0004|0x0040|0x00200000,
                14,128,550,170,self.parent,W.HMENU(EDIT_ID),self.instance,None)
            if not self.edit:
                raise OSError("Could not create scrolling fixture edit.")
            self.checkbox = self._child("BUTTON","Toggle synthetic checkbox",0,14,12,240,26,CHECK_ID)
            # Set genuine native auto-checkbox button style on creation by replacing it.
            if not self._same_thread_process(self.checkbox) or not u.DestroyWindow(self.checkbox):
                raise OSError("Could not configure fixture checkbox.")
            self.checkbox = u.CreateWindowExW(0,"BUTTON","Toggle synthetic checkbox",
                WS_CHILD|WS_VISIBLE|0x0003,14,12,240,26,self.parent,W.HMENU(CHECK_ID),self.instance,None)
            if not self.checkbox:
                raise OSError("Could not create fixture checkbox.")
            u.MoveWindow(self.label,14,43,550,25,True)
            u.SetWindowTextW(self.label,"Synthetic fixture: bounded click, text and scroll only.")
            u.SetWindowTextW(self.parent,"Personal Agent owned computer fixture")
            if not u.MoveWindow(self.parent,100,120,600,360,True):
                raise OSError("Could not size the owned fixture.")
            self.verify()
            self.u.UpdateWindow(self.parent)
        except BaseException:
            self.close()
            raise

    def _control(self, target):
        if target == "editor":
            hwnd, ident, cls = self.edit, EDIT_ID, "edit"
        elif target == "checkbox":
            hwnd, ident, cls = self.checkbox, CHECK_ID, "button"
        else:
            raise OSError("Unknown fixture control.")
        name = ctypes.create_unicode_buffer(64)
        if (not self._same_thread_process(hwnd) or not self.u.IsChild(self.parent,hwnd)
                or self.u.GetDlgCtrlID(hwnd) != ident or not self.u.IsWindowVisible(hwnd)
                or not self.u.GetClassNameW(hwnd,name,len(name)) or name.value.casefold() != cls):
            raise OSError("Fixture control identity changed.")
        return hwnd

    def verify(self):
        if not self.owned() or not self.active_input_desktop() or not self.u.IsWindowVisible(self.parent):
            raise OSError("App-owned visible fixture identity lost.")
        self._control("editor")
        self._control("checkbox")
        name = ctypes.create_unicode_buffer(128)
        if not self.u.GetClassNameW(self.parent,name,len(name)) or name.value != self.cls:
            raise OSError("Unexpected owned window class.")
        return self.proof()

    def _text(self):
        hwnd = self._control("editor")
        size = self.u.GetWindowTextLengthW(hwnd)
        if not 0 <= size <= 4096:
            raise OSError("Fixture text exceeds bound.")
        buf = ctypes.create_unicode_buffer(size+1)
        self.u.GetWindowTextW(hwnd,buf,len(buf))
        return buf.value

    def _rect(self, target):
        rect = W.RECT()
        hwnd = self._control(target)
        if not self.u.GetWindowRect(hwnd,ctypes.byref(rect)):
            raise OSError("Fixture control bounds unavailable.")
        return [rect.left,rect.top,rect.right,rect.bottom]

    def state(self):
        proof = self.verify()
        if not self.u.GetWindowLongW(self._control("editor"),-16) & ES_READONLY:
            raise OSError("Manual edit active; native state not captured.")
        text = self._text()
        checked = bool(self.u.SendMessageW(self._control("checkbox"),BM_GETCHECK,0,0))
        first = int(self.u.SendMessageW(self._control("editor"),EM_GETFIRSTVISIBLELINE,0,0))
        editor_access=read_owned_client(self._control("editor"),self.parent)
        checkbox_access=read_owned_client(self._control("checkbox"),self.parent)
        if (editor_access["role_id"]!=ROLE_SYSTEM_TEXT or not editor_access["state_bits"]&STATE_SYSTEM_READONLY
                or checkbox_access["role_id"]!=ROLE_SYSTEM_CHECKBUTTON
                or bool(checkbox_access["state_bits"]&STATE_SYSTEM_CHECKED)!=checked):
            raise OSError("Actual Windows accessibility state disagrees with owned controls.")
        return {"proof":proof,"text":text,"checked":checked,"first_visible_line":first,
                "controls":[{"id":"editor","role":"edit","name":"Synthetic scrollable text",
                             "bounds_screen":self._rect("editor"),"read_only":True,
                             "accessibility":editor_access},
                            {"id":"checkbox","role":"checkbutton","name":"Toggle synthetic checkbox",
                             "bounds_screen":self._rect("checkbox"),"checked":checked,
                             "accessibility":checkbox_access}]}

    def screenshot(self):
        """Copy only the verified HWND client surface, never capture desktop pixels."""
        self.verify()
        rect = W.RECT()
        if not self.u.GetClientRect(self.parent,ctypes.byref(rect)):
            raise OSError("No owned client surface.")
        width,height = rect.right-rect.left,rect.bottom-rect.top
        if not 100 <= width <= 1024 or not 100 <= height <= 768:
            raise OSError("Owned client dimensions outside fixture bounds.")
        g=ctypes.WinDLL("gdi32",use_last_error=True)
        _bind(g,"CreateCompatibleDC",W.HDC,W.HDC)
        _bind(g,"DeleteDC",W.BOOL,W.HDC)
        _bind(g,"CreateDIBSection",W.HANDLE,W.HDC,W.LPVOID,W.UINT,ctypes.POINTER(W.LPVOID),W.HANDLE,W.DWORD)
        _bind(g,"SelectObject",W.HANDLE,W.HDC,W.HANDLE)
        _bind(g,"DeleteObject",W.BOOL,W.HANDLE)
        class Header(ctypes.Structure):
            _fields_=[("size",W.DWORD),("width",ctypes.c_long),("height",ctypes.c_long),
                       ("planes",W.WORD),("bits",W.WORD),("compression",W.DWORD),
                       ("size_image",W.DWORD),("x",ctypes.c_long),("y",ctypes.c_long),
                       ("used",W.DWORD),("important",W.DWORD)]
        header=Header(40,width,-height,1,32,0,0,0,0,0,0)
        dc=g.CreateCompatibleDC(None)  # memory DC, NOT a screen capture
        if not dc:
            raise OSError("Memory surface allocation failed.")
        bitmap=old=None
        ptr=W.LPVOID()
        try:
            bitmap=g.CreateDIBSection(dc,ctypes.byref(header),0,ctypes.byref(ptr),None,0)
            if not bitmap or not ptr:
                raise OSError("Bitmap allocation failed.")
            old=g.SelectObject(dc,bitmap)
            if not old:
                raise OSError("Could not select memory bitmap.")
            self.u.UpdateWindow(self.parent)
            # PW_CLIENTONLY + PW_RENDERFULLCONTENT: target HWND only.
            if not self.u.PrintWindow(self.parent,dc,3):
                raise OSError("Owned window print capture unavailable.")
            pixels=ctypes.string_at(ptr,width*height*4)
            if len(set(pixels[0::4]))<2 and len(set(pixels[1::4]))<2 and len(set(pixels[2::4]))<2:
                raise OSError("Owned window capture was blank.")
            self.verify()
            return _png(width,height,pixels)
        finally:
            if old:
                g.SelectObject(dc,old)
            if bitmap:
                g.DeleteObject(bitmap)
            g.DeleteDC(dc)

    def act(self, action, value):
        before=self.state()
        if action=="type":
            expected=value+"\r\n"+_LINES
            hwnd=self._control("editor")
            prefix=before["text"].split("\r\n",1)[0]
            old_units=len(prefix.encode("utf-16-le"))//2
            # Synchronous characters delivered only to this exact owned edit
            # child. Never global SendInput, clipboard, focus-stealing or an
            # arbitrary HWND. Re-lock even on a failed character sequence.
            if not self.u.SendMessageW(hwnd,EM_SETREADONLY,0,0):
                raise OSError("Could not enter owned keyboard action.")
            try:
                self.u.SendMessageW(hwnd,EM_SETSEL,0,old_units)
                raw=value.encode("utf-16-le")
                for offset in range(0,len(raw),2):
                    unit=int.from_bytes(raw[offset:offset+2],"little")
                    self.u.SendMessageW(self._control("editor"),WM_CHAR,unit,1)
            finally:
                if not self.u.SendMessageW(self._control("editor"),EM_SETREADONLY,1,0):
                    raise OSError("Could not restore owned read-only guard.")
        elif action=="click":
            self.u.SendMessageW(self._control("checkbox"),BM_CLICK,0,0)
        elif action=="scroll":
            self.u.SendMessageW(self._control("editor"),EM_LINESCROLL,0,value)
        elif action=="navigate" and value in ("top","bottom"):
            self.u.SendMessageW(self._control("editor"),EM_LINESCROLL,0,-40 if value=="top" else 40)
        else:
            raise OSError("Action outside fixture scope.")
        self.u.UpdateWindow(self.parent)
        after=self.state()
        if action=="type":
            verified=after["text"]==expected
        elif action=="click":
            verified=after["checked"]!=before["checked"]
        else:
            step=value if action=="scroll" else (-40 if value=="top" else 40)
            verified=(after["first_visible_line"]-before["first_visible_line"])*step>0
        if not verified and action in ("scroll","navigate") and before==after:
            raise NoChange("Fixture already at requested scroll boundary.")
        if not verified:
            raise OSError("Native action readback did not verify a change.")
        return after

    def begin_manual(self):
        self.verify()
        self.take_over()
        if self.u.GetWindowLongW(self._control("editor"),-16) & ES_READONLY:
            raise OSError("Manual takeover could not be verified.")

    def reset_manual(self):
        """No readback of manual contents. Return explicitly discards fixture edits."""
        self.verify()
        self.u.SendMessageW(self._control("editor"),EM_SETREADONLY,1,0)
        if not self.u.SetWindowTextW(self._control("editor"),BASE_TEXT):
            raise OSError("Owned fixture reset failed.")
        self.u.SendMessageW(self._control("checkbox"),BM_SETCHECK,0,0)
        self.u.SetWindowTextW(self.label,"Synthetic fixture: bounded click, text and scroll only.")
        self.u.UpdateWindow(self.parent)
