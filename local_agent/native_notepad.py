"""Exact new classic Windows Notepad process, disposable draft only.

No caller-supplied path/HWND, screen DC, global pointer, keyboard, clipboard,
file opening/saving, or existing process attachment. Every observed mutation
requires a one-use exact approval. Closing discards this temporary draft.
"""
from __future__ import annotations
import base64, ctypes, hashlib, json, os, secrets, subprocess, sys, threading, time
from ctypes import wintypes as W
from pathlib import Path
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .native_computer import _png, _bind
from .owned_accessibility import _client_properties, ROLE_SYSTEM_TEXT
from .desktop_editor import exact_text

SAMPLE="\r\n".join('Disposable Notepad line '+str(i) for i in range(1,61))

class Notepad:
    def __init__(self,stopped=lambda:False):
        self.stopped=stopped
        if sys.platform!='win32':raise OSError('Classic Windows Notepad required')
        self.u=ctypes.WinDLL('user32',use_last_error=True);u=self.u
        self.k=ctypes.WinDLL('kernel32',use_last_error=True)
        _bind(self.k,'GetSystemDirectoryW',W.UINT,W.LPWSTR,W.UINT)
        system=ctypes.create_unicode_buffer(32768)
        if not self.k.GetSystemDirectoryW(system,len(system)):raise OSError('System directory unavailable')
        exe=Path(system.value)/'notepad.exe'
        if not exe.is_file():raise OSError('Classic Notepad unavailable')
        _bind(u,'GetWindowThreadProcessId',W.DWORD,W.HWND,ctypes.POINTER(W.DWORD))
        _bind(u,'IsWindowVisible',W.BOOL,W.HWND);_bind(u,'IsWindow',W.BOOL,W.HWND)
        _bind(u,'IsChild',W.BOOL,W.HWND,W.HWND);_bind(u,'GetClassNameW',ctypes.c_int,W.HWND,W.LPWSTR,ctypes.c_int)
        _bind(u,'GetWindowRect',W.BOOL,W.HWND,ctypes.POINTER(W.RECT));_bind(u,'GetClientRect',W.BOOL,W.HWND,ctypes.POINTER(W.RECT))
        _bind(u,'SendMessageTimeoutW',W.LPARAM,W.HWND,W.UINT,W.WPARAM,W.LPARAM,W.UINT,W.UINT,ctypes.POINTER(ctypes.c_size_t))
        _bind(u,'MoveWindow',W.BOOL,W.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,W.BOOL)
        _bind(u,'SetWindowPos',W.BOOL,W.HWND,W.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,W.UINT)
        _bind(u,'PrintWindow',W.BOOL,W.HWND,W.HDC,W.UINT)
        _bind(u,'UpdateWindow',W.BOOL,W.HWND)
        callback=ctypes.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
        _bind(u,'EnumWindows',W.BOOL,callback,W.LPARAM);_bind(u,'EnumChildWindows',W.BOOL,W.HWND,callback,W.LPARAM)
        self.callback=callback;self.parent=self.edit=None;self.job=None
        startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=4 # SW_SHOWNOACTIVATE
        self.proc=subprocess.Popen([str(exe)],startupinfo=startup,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
        try:
            self._own_job()
            deadline=time.monotonic()+8
            while time.monotonic()<deadline and self.proc.poll() is None and not self.stopped():
                windows=[]
                @callback
                def top(hwnd,_):
                    if self._pid(hwnd)==self.proc.pid and u.IsWindowVisible(hwnd) and self._class(hwnd).casefold()=='notepad':windows.append(hwnd)
                    return True
                u.EnumWindows(top,0)
                if len(windows)==1:
                    parent=windows[0];edits=[]
                    @callback
                    def child(hwnd,_):
                        if self._pid(hwnd)==self.proc.pid and u.IsWindowVisible(hwnd) and self._class(hwnd).casefold()=='edit':edits.append(hwnd)
                        return True
                    u.EnumChildWindows(parent,child,0)
                    if len(edits)==1:self.parent,self.edit=parent,edits[0];break
                time.sleep(.1)
            self.verify()
            if self.text()!='':raise OSError('Fresh Notepad is not an empty disposable draft')
            if not u.SetWindowPos(self.parent,None,100,120,640,360,0x0010|0x0004):raise OSError('Owned application sizing failed')
            self.replace(SAMPLE);self.msg(0xB1,0,0)
            self.msg(0xB6,0,-100)
        except BaseException:
            self.close();raise
    def _own_job(self):
        # Kill-on-close job makes an abrupt owner process exit discard this
        # deliberately ephemeral Notepad only. Fail closed if nested job denied.
        class Basic(ctypes.Structure):
            _fields_=[('per_process',ctypes.c_longlong),('per_job',ctypes.c_longlong),('flags',W.DWORD),('min',ctypes.c_size_t),('max',ctypes.c_size_t),('active',W.DWORD),('affinity',ctypes.c_size_t),('priority',W.DWORD),('scheduling',W.DWORD)]
        class IO(ctypes.Structure):
            _fields_=[(n,ctypes.c_ulonglong) for n in ('read_ops','write_ops','other_ops','read_bytes','write_bytes','other_bytes')]
        class Extended(ctypes.Structure):
            _fields_=[('basic',Basic),('io',IO),('process_memory',ctypes.c_size_t),('job_memory',ctypes.c_size_t),('peak_process',ctypes.c_size_t),('peak_job',ctypes.c_size_t)]
        k=self.k;_bind(k,'CreateJobObjectW',W.HANDLE,W.LPVOID,W.LPCWSTR);_bind(k,'SetInformationJobObject',W.BOOL,W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD);_bind(k,'AssignProcessToJobObject',W.BOOL,W.HANDLE,W.HANDLE);_bind(k,'CloseHandle',W.BOOL,W.HANDLE)
        job=k.CreateJobObjectW(None,None)
        if not job:raise OSError('Scoped process job could not be created')
        self.job=job;settings=Extended();settings.basic.flags=0x2000
        if not k.SetInformationJobObject(job,9,ctypes.byref(settings),ctypes.sizeof(settings)) or not k.AssignProcessToJobObject(job,W.HANDLE(int(self.proc._handle))):raise OSError('Scoped process job assignment unavailable')
    def _pid(self,hwnd):
        pid=W.DWORD();self.u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid));return pid.value
    def _class(self,hwnd):
        b=ctypes.create_unicode_buffer(64);self.u.GetClassNameW(hwnd,b,len(b));return b.value
    def verify(self):
        if self.proc.poll() is not None or not self.parent or not self.edit:raise OSError('Exact new Notepad process unavailable')
        if any(self._pid(h)!=self.proc.pid or not self.u.IsWindowVisible(h) for h in (self.parent,self.edit)) or not self.u.IsChild(self.parent,self.edit) or self._class(self.parent).lower()!='notepad' or self._class(self.edit).lower()!='edit':raise OSError('Exact Notepad HWND identity changed')
    def msg(self,m,w=0,l=0):
        if self.stopped():raise OSError("Emergency STOP active")
        self.verify();out=ctypes.c_size_t()
        if not self.u.SendMessageTimeoutW(self.edit,m,w,l,0x2|0x8,750,ctypes.byref(out)):raise OSError('Target Notepad message not confirmed')
        return out.value
    def text(self):
        n=self.msg(0x000e)
        if not 0<=n<=4096:raise OSError('Draft exceeds safe bound')
        b=ctypes.create_unicode_buffer(n+1);got=self.msg(0x000d,n+1,ctypes.addressof(b))
        if got!=n:raise OSError('Draft changed during readback')
        return b.value
    def replace(self,text):
        b=ctypes.create_unicode_buffer(text)
        if not self.msg(0x000c,0,ctypes.addressof(b)) or self.text()!=text:raise OSError('Target draft replacement unverified')
    def state(self):
        self.verify(); text=self.text();access=_client_properties(self.edit);self.verify()
        if access['role_id']!=ROLE_SYSTEM_TEXT:raise OSError('Notepad MSAA editor role mismatch')
        bounds=W.RECT()
        if not self.u.GetWindowRect(self.edit,ctypes.byref(bounds)):raise OSError('Editor bounds unavailable')
        return {'text':text,'first_visible_line':self.msg(0xCE),'selection':self.msg(0xB0),'control_tree':[{'id':'editor','role':'edit','native_class':'Edit','accessibility':access,'bounds_screen':[bounds.left,bounds.top,bounds.right,bounds.bottom]}]}
    def screenshot(self):
        if self.stopped():raise OSError("Emergency STOP active")
        self.verify();rect=W.RECT()
        if not self.u.GetClientRect(self.parent,ctypes.byref(rect)):raise OSError('Owned client unavailable')
        width,height=rect.right,rect.bottom
        if not 100<=width<=1024 or not 100<=height<=768:raise OSError('Window client outside approved bounded size')
        g=ctypes.WinDLL('gdi32',use_last_error=True)
        _bind(g,'CreateCompatibleDC',W.HDC,W.HDC);_bind(g,'DeleteDC',W.BOOL,W.HDC)
        _bind(g,'CreateDIBSection',W.HANDLE,W.HDC,W.LPVOID,W.UINT,ctypes.POINTER(W.LPVOID),W.HANDLE,W.DWORD)
        _bind(g,'SelectObject',W.HANDLE,W.HDC,W.HANDLE);_bind(g,'DeleteObject',W.BOOL,W.HANDLE)
        class Header(ctypes.Structure):
            _fields_=[('size',W.DWORD),('width',ctypes.c_long),('height',ctypes.c_long),('planes',W.WORD),('bits',W.WORD),('compression',W.DWORD),('size_image',W.DWORD),('x',ctypes.c_long),('y',ctypes.c_long),('used',W.DWORD),('important',W.DWORD)]
        header=Header(40,width,-height,1,32,0,0,0,0,0,0);dc=g.CreateCompatibleDC(None);ptr=W.LPVOID();bitmap=old=None
        if not dc:raise OSError('Memory surface unavailable')
        try:
            bitmap=g.CreateDIBSection(dc,ctypes.byref(header),0,ctypes.byref(ptr),None,0)
            if not bitmap or not ptr:raise OSError('Bitmap unavailable')
            old=g.SelectObject(dc,bitmap)
            if not old or not self.u.PrintWindow(self.parent,dc,3):raise OSError('Notepad client print unavailable')
            raw=ctypes.string_at(ptr,width*height*4)
            if all(len(set(raw[i::4]))<2 for i in range(3)):raise OSError('Blank Notepad client screenshot')
            self.verify();return _png(width,height,raw)
        finally:
            if old:g.SelectObject(dc,old)
            if bitmap:g.DeleteObject(bitmap)
            g.DeleteDC(dc)
    def act(self,action,value,before):
        if action=='type':
            old=before['text'].split('\r\n',1)[0];self.msg(0xB1,0,len(old.encode('utf-16-le'))//2)
            raw=value.encode('utf-16-le')
            for i in range(0,len(raw),2):self.msg(0x102,int.from_bytes(raw[i:i+2],'little'),1)
            expected=value+'\r\n'+before['text'].split('\r\n',1)[1]
        elif action=='scroll':self.msg(0xB6,0,value);expected=before['text']
        elif action=='click':
            self.msg(0xB1,0,0);self.msg(0x201,1,10|(10<<16));self.msg(0x202,0,10|(10<<16));expected=before['text']
        else:raise OSError('Unsupported target operation')
        after=self.state()
        if after['text']!=expected:raise OSError('Exact text readback mismatch')
        if action=='scroll' and (after['first_visible_line']-before['first_visible_line'])*value<=0:raise OSError('Native scrolling did not change viewport')
        if action=='click' and after['selection']==0:raise OSError('Target-only pointer click did not change caret')
        return after
    def close(self):
        # Terminate only Popen-owned disposable process; no PID lookup or reused PID.
        if self.proc.poll() is None:self.proc.terminate();self.proc.wait(timeout=5)
        if self.job:self.k.CloseHandle(self.job);self.job=None
        if self.proc.poll() is None or self.parent and self.u.IsWindow(self.parent) and self._pid(self.parent)==self.proc.pid:raise OSError('Owned Notepad shutdown not confirmed')

class Empty(BaseModel):model_config=ConfigDict(extra='forbid')
class Approve(Empty):token:str=Field(min_length=1,max_length=80)
class Return(Approve):
    confirm_discard:Literal[True]
class Plan(Empty):
    observation_nonce:str=Field(min_length=1,max_length=80)
    action:Literal['type','scroll','click']
    text:str|None=Field(default=None,max_length=120)
    lines:int|None=Field(default=None,ge=-4,le=4,strict=True)

def digest(state):return hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()
def same(a,b):return isinstance(a,str) and isinstance(b,str) and secrets.compare_digest(a.encode(),b.encode())
class Manager:
    def __init__(self,engine):self.engine=engine;self.lock=threading.RLock();self.native=None;self.launch=None;self.plan=None;self.obs=None;self.lease=None;self.ident=None
    def active(self,ident):
        if self.engine.stopped():raise HTTPException(423,'Emergency stop active')
        if not self.native or not same(ident,self.ident):raise HTTPException(404,'Unknown scoped Notepad session')
        if self.lease:raise HTTPException(423,'Exclusive manual lease active')
        self.native.verify()
    def status(self):
        if self.native and self.native.proc.poll() is not None:self.stop()
        return {'session_id':self.ident if self.native else None,'manual':bool(self.lease),'state':'open' if self.native else 'closed'}
    def preview(self):
        if self.engine.stopped():raise HTTPException(423,'Emergency stop active')
        if self.native:raise HTTPException(409,'Close existing scoped Notepad first')
        self.launch=(secrets.token_urlsafe(24),time.monotonic()+60)
        return {'token':self.launch[0],'expires_seconds':60,'application':'new classic Windows Notepad','scope':'disposable unsaved draft; target-only controls; close discards draft; no existing window/file'}
    def start(self,payload):
        launch=self.launch;self.launch=None
        if self.engine.stopped():raise HTTPException(423,'Emergency stop active')
        if not launch or not same(payload.token,launch[0]) or launch[1]<time.monotonic() or self.native:raise HTTPException(403,'Exact launch approval invalid')
        self.native=Notepad(self.engine.stopped);self.ident=secrets.token_urlsafe(24)
        try:
            if self.engine.stopped():raise HTTPException(423,'Emergency stop active')
            return self.observe(self.ident)
        except BaseException:
            self.stop();raise
    def observe(self,ident):
        self.active(ident);self.plan=None;state=self.native.state();png=self.native.screenshot()
        self.obs=(secrets.token_urlsafe(24),digest(state),time.monotonic()+45)
        return {**state,'session_id':ident,'observation_nonce':self.obs[0],'screenshot_png_base64':base64.b64encode(png).decode(),'screenshot_sha256':hashlib.sha256(png).hexdigest(),'scope':'owned_new_classic_notepad_process'}
    def prepare(self,ident,p):
        self.active(ident); obs=self.obs;self.obs=None;self.plan=None
        if not obs or not same(p.observation_nonce,obs[0]) or obs[2]<time.monotonic() or digest(self.native.state())!=obs[1]:raise HTTPException(409,'Fresh observation required')
        if p.action=='type' and p.text is not None and p.lines is None:
            try:value=exact_text(p.text)
            except ValueError:raise HTTPException(422,'Bounded non-sensitive draft text required') from None
        elif p.action=='scroll' and p.text is None and p.lines:value=p.lines
        elif p.action=='click' and p.lines is None and p.text is None:value=None
        else:raise HTTPException(422,'Invalid typed scoped action')
        self.plan=(secrets.token_urlsafe(24),time.monotonic()+30,obs[1],p.action,value)
        return {'token':self.plan[0],'expires_seconds':30,'action':p.action,'value':value,'target':'exact new Notepad edit control'}
    def execute(self,ident,p):
        self.active(ident);plan=self.plan;self.plan=None
        if not plan or not same(p.token,plan[0]) or plan[1]<time.monotonic():raise HTTPException(403,'Exact action approval invalid')
        before=self.native.state()
        if digest(before)!=plan[2]:raise HTTPException(409,'Observed state changed')
        self.native.act(plan[3],plan[4],before)
        return {**self.observe(ident),'verified_readback':True,'action':plan[3]}
    def takeover(self,ident):
        self.active(ident);self.obs=self.plan=None;self.lease=secrets.token_urlsafe(24);return {'token':self.lease,'manual':True}
    def giveback(self,ident,p):
        if self.engine.stopped() or not self.native or not same(ident,self.ident) or not same(p.token,self.lease):raise HTTPException(403,'Manual lease invalid')
        self.native.replace(SAMPLE);self.native.msg(0xB1,0,0);self.native.msg(0xB6,0,-100);self.lease=None
        return self.observe(ident)
    def stop(self):
        with self.lock:
            self.launch=self.plan=self.obs=self.lease=None
            if self.native:self.native.close();self.native=None
    def close(self,ident):
        if not same(ident,self.ident):raise HTTPException(404,'Unknown exact Notepad session')
        self.stop();return {'closed':True,'session_id':ident}

def install_notepad(app,engine,auth):
    mgr=Manager(engine);guard=[Depends(auth)]
    def run(fn,*args):
        with mgr.lock:
            try:return fn(*args)
            except OSError:raise HTTPException(503,'Exact native operation unavailable or unverified') from None
    @app.get('/api/native-notepad/status',dependencies=guard)
    def status():return run(mgr.status)
    @app.post('/api/native-notepad/preview',dependencies=guard)
    def preview(p:Empty):return run(mgr.preview)
    @app.post('/api/native-notepad/start',dependencies=guard)
    def start(p:Approve):return run(mgr.start,p)
    @app.post('/api/native-notepad/{ident}/observe',dependencies=guard)
    def observe(ident:str,p:Empty):return run(mgr.observe,ident)
    @app.post('/api/native-notepad/{ident}/plan',dependencies=guard)
    def plan(ident:str,p:Plan):return run(mgr.prepare,ident,p)
    @app.post('/api/native-notepad/{ident}/execute',dependencies=guard)
    def execute(ident:str,p:Approve):return run(mgr.execute,ident,p)
    @app.post('/api/native-notepad/{ident}/takeover',dependencies=guard)
    def takeover(ident:str,p:Empty):return run(mgr.takeover,ident)
    @app.post('/api/native-notepad/{ident}/return',dependencies=guard)
    def giveback(ident:str,p:Return):return run(mgr.giveback,ident,p)
    @app.delete('/api/native-notepad/{ident}',dependencies=guard)
    def close(ident:str):return run(mgr.close,ident)
    return mgr
