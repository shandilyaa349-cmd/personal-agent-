"""Bounded observe/plan/execute/verify for the single app-owned Win32 fixture."""
from __future__ import annotations

import base64
import hashlib
import json
import queue
import secrets
import sys
import threading
import time
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .desktop_editor import exact_text
from .native_computer import NativeComputerWindow


class Empty(BaseModel):
    model_config=ConfigDict(extra="forbid")


class Plan(Empty):
    observation_nonce: str=Field(min_length=1,max_length=80)
    action: Literal["click","type","scroll"]
    target: Literal["checkbox","editor"]
    text: str | None=Field(default=None,max_length=120)
    lines: int | None=Field(default=None,ge=-4,le=4,strict=True)


class Execute(Empty):
    approval_token: str=Field(min_length=1,max_length=80)


class Return(Empty):
    lease_token: str=Field(min_length=1,max_length=80)
    confirm_reset: bool=Field(strict=True)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()


def _match(provided, expected):
    return isinstance(provided,str) and isinstance(expected,str) and secrets.compare_digest(provided.encode(),expected.encode())


def _typed(plan):
    if plan.action=="click" and plan.target=="checkbox" and plan.text is None and plan.lines is None:
        return None
    if plan.action=="type" and plan.target=="editor" and plan.text is not None and plan.lines is None:
        try:
            return exact_text(plan.text)
        except ValueError:
            raise HTTPException(422,"Only bounded non-sensitive synthetic text is accepted.") from None
    if plan.action=="scroll" and plan.target=="editor" and plan.text is None and plan.lines and -4<=plan.lines<=4:
        return plan.lines
    raise HTTPException(422,"Action and target do not match the owned control plan.")


class Session:
    def __init__(self, stopped):
        self.id=secrets.token_urlsafe(24)
        self.stopped=stopped
        self.stop=threading.Event()
        self.done=threading.Event()
        self.ready=threading.Event()
        self.jobs=queue.Queue(maxsize=1)
        self.call_lock=threading.Lock()
        self.nonce=self.observed=self.before_hash=self.plan=self.lease=None
        self.observed_at=0.
        self.lease_until=0.
        self.receipts=[]
        self.initial=None
        self.until=time.monotonic()+300
        self.thread=threading.Thread(target=self._run,daemon=True,name="owned-native-computer")
        self.thread.start()

    def _active(self, *, leased=False):
        if self.stop.is_set() or self.stopped() or self.done.is_set() or time.monotonic()>=self.until:
            self.stop.set()
            raise HTTPException(423,"Owned computer fixture was stopped or expired.")
        if self.lease is not None and time.monotonic()>=self.lease_until:
            self.stop.set()
            raise HTTPException(423,"Owner lease expired; fixture is closing.")
        if self.lease is not None and not leased:
            raise HTTPException(423,"Exclusive manual takeover is active.")

    def _invalidate(self):
        self.nonce=self.observed=self.before_hash=self.plan=None

    def _observe(self,native):
        self._active()
        state=native.state()
        png=native.screenshot()
        if _digest(native.state())!=_digest(state):
            raise HTTPException(409,"Observed fixture changed while capturing; observe again.")
        self._active()
        self._invalidate()
        self.nonce=secrets.token_urlsafe(32)
        self.observed_at=time.monotonic()
        self.observed=_digest(state)
        self.before_hash=hashlib.sha256(png).hexdigest()
        return {"session_id":self.id,"scope":"app_owned_native_windows_fixture",
                "mode":"actual_win32_target_only","proof":state["proof"],
                "control_tree":state["controls"],"text":state["text"],"checked":state["checked"],
                "first_visible_line":state["first_visible_line"],
                "screenshot_png_base64":base64.b64encode(png).decode("ascii"),
                "screenshot_sha256":self.before_hash,"observation_nonce":self.nonce,
                "general_desktop_control":False,"receipts":list(self.receipts)}

    def _begin_takeover(self,native):
        self._active(leased=True)
        if self.lease is None:
            self._invalidate()
            self.lease=secrets.token_urlsafe(32)
            self.lease_until=time.monotonic()+90
            native.begin_manual()
        return {"session_id":self.id,"manual_takeover":True,"lease_token":self.lease,
                "agent_observation_enabled":False,"agent_input_enabled":False,"expires_seconds":90}

    def _dispatch(self,native,kind,payload):
        if kind=="takeover":
            return self._begin_takeover(native)
        if kind=="return":
            self._active(leased=True)
            if not _match(payload.lease_token,self.lease) or not payload.confirm_reset:
                raise HTTPException(403,"Valid owner lease and explicit fixture reset required.")
            self._invalidate()
            native.reset_manual()
            self.lease=None
            self.lease_until=0.
            return self._observe(native)
        self._active()
        if kind=="observe":
            return self._observe(native)
        if kind=="plan":
            value=_typed(payload)
            if (time.monotonic()-self.observed_at>60 or not _match(payload.observation_nonce,self.nonce)
                    or _digest(native.state())!=self.observed):
                self._invalidate()
                raise HTTPException(409,"Stale observation. Observe again before planning.")
            token=secrets.token_urlsafe(32)
            self.plan=(token,payload.action,payload.target,value,self.observed,self.before_hash,time.monotonic()+30)
            return {"session_id":self.id,"action":payload.action,"target":payload.target,"value":value,
                    "observation_nonce":self.nonce,"approval_token":token,"expires_seconds":30,
                    "before_sha256":self.before_hash,
                    "executed":False,"scope":"app_owned_native_windows_fixture"}
        if kind=="execute":
            p=self.plan
            if p is None or not _match(payload.approval_token,p[0]) or time.monotonic()>=p[6]:
                raise HTTPException(403,"Plan approval invalid, expired or already used.")
            self._invalidate()
            if _digest(native.state())!=p[4]:
                raise HTTPException(409,"Fixture changed; approved action cancelled.")
            self._active()
            native.act(p[1],p[3])
            self._active()
            after=self._observe(native)
            receipt={"id":secrets.token_urlsafe(20),"action":p[1],"target":p[2],"verified_readback":True,
                     "scope":"app_owned_native_windows_fixture","before_sha256":p[5],
                     "after_sha256":after["screenshot_sha256"],"timestamp_unix":time.time(),
                     "proof":after["proof"]}
            self.receipts.append(receipt)
            self.receipts=self.receipts[-20:]
            after["receipt"]=receipt
            after["receipts"]=list(self.receipts)
            return after
        raise HTTPException(422,"Unknown fixture operation.")

    def _run(self):
        native=None
        try:
            self._active()
            def manual():
                try:
                    self._begin_takeover(native)
                except (HTTPException,OSError):
                    self.stop.set()
            native=NativeComputerWindow(self.id,manual,self.stop.set)
            self.initial=self._observe(native)
            self.ready.set()
            while not native.closed and not self.stop.is_set():
                try:
                    self._active(leased=True)
                except HTTPException:
                    break
                native.pump()
                if self.stop.is_set():
                    break
                try:
                    kind,payload,response=self.jobs.get(timeout=.035)
                except queue.Empty:
                    continue
                try:
                    response.put(self._dispatch(native,kind,payload))
                except HTTPException as err:
                    response.put(err)
                except BaseException:
                    self.stop.set()
                    response.put(HTTPException(409,"Native fixture identity, capture or action could not be verified."))
        except BaseException:
            self.stop.set()
        finally:
            self._invalidate()
            self.lease=None
            if native is not None:
                try:
                    native.close()
                except OSError:
                    pass
            self.done.set()
            self.ready.set()

    def call(self,kind,payload=None):
        if not self.call_lock.acquire(blocking=False):
            raise HTTPException(409,"Owned fixture is processing another operation.")
        try:
            self._active(leased=True)
            result=queue.Queue(maxsize=1)
            self.jobs.put_nowait((kind,payload,result))
            try:
                response=result.get(timeout=8)
            except queue.Empty:
                self.stop.set()
                raise HTTPException(504,"Native action outcome not confirmed; fixture stopping.") from None
            if isinstance(response,HTTPException):
                raise response
            self._active(leased=True)
            return response
        finally:
            self.call_lock.release()


class Manager:
    def __init__(self,engine):
        self.engine=engine
        self.lock=threading.Lock()
        self.current=None

    def start(self):
        if sys.platform!="win32":
            raise HTTPException(503,"Interactive Windows native fixture required.")
        with self.lock:
            if self.engine.stopped():
                raise HTTPException(423,"Emergency STOP active.")
            if self.current and not self.current.done.is_set():
                raise HTTPException(409,"Close the existing native fixture first.")
            self.current=Session(self.engine.stopped)
            current=self.current
        if not current.ready.wait(8) or current.initial is None or current.stop.is_set():
            current.stop.set()
            raise HTTPException(503,"Owned native window or target-only screenshot unavailable.")
        return current.initial

    def get(self,ident):
        with self.lock:
            if not self.current or self.current.id!=ident:
                raise HTTPException(404,"Unknown owned computer fixture.")
            return self.current

    def close(self,ident):
        current=self.get(ident)
        current.stop.set()
        return {"closed":current.done.wait(4),"scope":"app_owned_native_windows_fixture"}

    def stop(self):
        with self.lock:
            current=self.current
        if current:
            current.stop.set()
            if not current.done.wait(4):
                raise RuntimeError("Owned native fixture close not confirmed.")


def install_computer(app,engine,auth):
    manager=Manager(engine)
    guard=[Depends(auth)]
    @app.post("/api/computer-fixture/start",dependencies=guard)
    def start(payload:Empty):
        return manager.start()
    @app.post("/api/computer-fixture/{ident}/observe",dependencies=guard)
    def observe(ident:str,payload:Empty):
        return manager.get(ident).call("observe")
    @app.post("/api/computer-fixture/{ident}/plan",dependencies=guard)
    def plan(ident:str,payload:Plan):
        return manager.get(ident).call("plan",payload)
    @app.post("/api/computer-fixture/{ident}/execute",dependencies=guard)
    def execute(ident:str,payload:Execute):
        return manager.get(ident).call("execute",payload)
    @app.post("/api/computer-fixture/{ident}/takeover",dependencies=guard)
    def takeover(ident:str,payload:Empty):
        return manager.get(ident).call("takeover")
    @app.post("/api/computer-fixture/{ident}/return",dependencies=guard)
    def give_back(ident:str,payload:Return):
        return manager.get(ident).call("return",payload)
    @app.delete("/api/computer-fixture/{ident}",dependencies=guard)
    def close(ident:str):
        return manager.close(ident)
    return manager
