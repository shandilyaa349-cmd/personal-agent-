"""Dedicated, explicitly launched app-owned Scratch Note process; private typed pipes only."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

from .text_policy import exact_text
from .native_computer import NativeComputerWindow, NoChange, ManualTakeover

_MAX_REPLY=2*1024*1024
_BOOTSTRAP="import sys;sys.path.insert(0,sys.argv[1]);from local_agent.scratch_application import child;child()"


def child():
    incoming=queue.Queue(maxsize=1)
    closing=threading.Event()
    def reader():
        try:
            while not closing.is_set():
                line=sys.stdin.buffer.readline(8193)
                if not line or len(line)>8192:
                    break
                incoming.put(json.loads(line),timeout=2)
        except Exception:
            pass
        finally:
            closing.set()
    threading.Thread(target=reader,daemon=True).start()
    native=None
    manual=False
    def send(value):
        data=json.dumps(value,ensure_ascii=True,separators=(",",":")).encode()
        if len(data)>_MAX_REPLY:
            raise OSError("Reply over bound.")
        sys.stdout.buffer.write(data+b"\n")
        sys.stdout.buffer.flush()
    def takeover():
        nonlocal manual
        if not manual:
            native.begin_manual()
            manual=True
    try:
        native=NativeComputerWindow("scratch-application",takeover,closing.set)
        native.verify()
        native.u.SetWindowTextW(native.parent,"Personal Agent Authorized Scratch Note")
        send({"proof":native.verify(),"value":{"launched":True}})
        until=time.monotonic()+300
        while not closing.is_set() and not native.closed and time.monotonic()<until:
            native.pump()
            try:
                req=incoming.get(timeout=.035)
            except queue.Empty:
                continue
            if closing.is_set():
                break
            try:
                if not isinstance(req,dict) or set(req)!={"op","value"}:
                    raise OSError("Invalid request.")
                op,val=req["op"],req["value"]
                native.verify()
                if op=="close":
                    send({"proof":native.verify(),"value":{"closed":True}})
                    break
                elif op=="pump":
                    value={"manual":manual}
                elif op=="takeover":
                    takeover()
                    value={"manual":True}
                elif op=="return" and manual:
                    native.reset_manual()
                    manual=False
                    value={"manual":False}
                elif manual:
                    # A real native takeover may land between the parent's
                    # pump reply and this queued operation. Revoke input/readback
                    # without closing the owner-controlled child or reading text.
                    send({"proof":native.verify(),"manual_takeover":True})
                    continue
                elif op=="state":
                    value=native.state()
                elif op=="screenshot":
                    value=base64.b64encode(native.screenshot()).decode("ascii")
                elif op=="act" and isinstance(val,list) and len(val)==2:
                    action,arg=val
                    if action=="type":
                        arg=exact_text(arg)
                    elif action=="click" and arg is None:
                        pass
                    elif action=="scroll" and type(arg) is int and 0<abs(arg)<=4:
                        pass
                    elif action=="navigate" and arg in ("top","bottom"):
                        pass
                    else:
                        raise OSError("Unknown target action.")
                    value=native.act(action,arg)
                else:
                    raise OSError("Unknown child operation.")
                send({"proof":native.verify(),"value":value})
            except NoChange:
                send({"proof":native.verify(),"no_change":True})
            except Exception:
                send({"failed":True})
                break
    finally:
        closing.set()
        if native is not None:
            native.close()


class ScratchApplication:
    """Pin the exact Popen process and the exact HWND/control proof it created."""

    application_id="owned_scratch_note"

    def __init__(self, ident, on_takeover, on_close):
        self.closed=False
        self._manual=False
        self._on_takeover=on_takeover
        root=Path(__file__).resolve().parent.parent
        executable=Path(sys.executable).resolve()
        if not executable.is_file():
            raise OSError("Trusted runtime missing.")
        env={k:v for k,v in os.environ.items() if k.casefold() in
             {"systemroot","windir","temp","tmp","path","systemdrive","userprofile","localappdata"}}
        self.proc=subprocess.Popen([str(executable),"-c",_BOOTSTRAP,str(root)],executable=str(executable),
                    shell=False,cwd=str(root),stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                    env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),close_fds=True)
        self._replies=queue.Queue(maxsize=2)
        self._pin=None
        self._reader=threading.Thread(target=self._read,daemon=True)
        self._reader.start()
        try:
            self._receive(timeout=8)
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            while True:
                line=self.proc.stdout.readline(_MAX_REPLY+2)
                if not line or len(line)>_MAX_REPLY+1:
                    break
                self._replies.put(json.loads(line),timeout=2)
        except Exception:
            pass
        finally:
            try:
                self._replies.put_nowait(None)
            except queue.Full:
                pass

    def _receive(self,timeout=3):
        try:
            value=self._replies.get(timeout=timeout)
        except queue.Empty:
            raise OSError("Dedicated application response timeout.") from None
        if not isinstance(value,dict) or value.get("failed") or self.proc.poll() is not None:
            raise OSError("Dedicated application unavailable.")
        proof=value.get("proof") or {}
        if (proof.get("process_id")!=self.proc.pid or not proof.get("active_input_desktop")
                or not proof.get("native_visible")):
            raise OSError("Dedicated application PID or native target proof failed.")
        pin=tuple(proof.get(k) for k in ("process_id","ui_thread_id","windows_session_id","window_handle","control_handle"))
        if any(v is None for v in pin) or (self._pin is not None and self._pin!=pin):
            raise OSError("Dedicated window identity changed.")
        self._pin=pin
        if value.get("manual_takeover") is True:
            if not self._manual:
                self._manual=True
                self._on_takeover()
            raise ManualTakeover("Native manual lease revoked the in-flight operation.")
        if value.get("no_change"):
            raise NoChange("Dedicated action produced no verified change.")
        return value["value"]

    def _call(self,op,value=None):
        if self.closed or self.proc.poll() is not None:
            raise OSError("Dedicated application closed.")
        self.proc.stdin.write(json.dumps({"op":op,"value":value},ensure_ascii=True).encode()+b"\n")
        self.proc.stdin.flush()
        return self._receive()

    def pump(self):
        value=self._call("pump")
        if value["manual"] and not self._manual:
            self._manual=True
            self._on_takeover()

    def state(self):
        state=self._call("state")
        if state["proof"]["process_id"]!=self.proc.pid:
            raise OSError("Dedicated state PID mismatch.")
        state["proof"]["application_id"]=self.application_id
        state["proof"]["dedicated_process"]=True
        return state

    def screenshot(self):
        return base64.b64decode(self._call("screenshot"),validate=True)

    def act(self,action,value):
        self._call("act",[action,value])
        return self.state()

    def begin_manual(self):
        if not self._manual:
            self._call("takeover")
            self._manual=True

    def reset_manual(self):
        self._call("return")
        self._manual=False

    def close(self):
        if self.closed:
            return
        self.closed=True
        # Closing the request pipe signals this exact child to close its HWND.
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=2)
        except (OSError,subprocess.TimeoutExpired):
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=2)
        finally:
            self.proc.stdout.close()
