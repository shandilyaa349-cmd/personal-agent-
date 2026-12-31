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
from .native_computer import NativeComputerWindow, NoChange, ManualTakeover


class Empty(BaseModel):
    model_config=ConfigDict(extra="forbid")


class Plan(Empty):
    observation_nonce: str=Field(min_length=1,max_length=80)
    action: Literal["click","type","scroll","navigate","export"]
    target: Literal["checkbox","editor"]
    text: str | None=Field(default=None,max_length=120)
    lines: int | None=Field(default=None,ge=-4,le=4,strict=True)


class Launch(Empty):
    application_id: Literal["owned_scratch_note"]

class ApproveLaunch(Launch):
    approval_token: str=Field(min_length=1,max_length=80)

class Execute(Empty):
    approval_token: str=Field(min_length=1,max_length=80)


class WorkflowPreview(Empty):
    prompt: str=Field(min_length=1,max_length=160)


def _workflow_text(prompt):
    prefix="create reviewed scratch note: "
    if not prompt.lower().startswith(prefix):
        raise HTTPException(422,"Supported objective: Create reviewed scratch note: <non-sensitive text>.")
    try:
        return exact_text(prompt[len(prefix):])
    except ValueError:
        raise HTTPException(422,"Only bounded non-sensitive scratch note text is accepted.") from None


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
    if plan.action=="navigate" and plan.target=="editor" and plan.text in ("top","bottom") and plan.lines is None:
        return plan.text
    if plan.action=="export" and plan.target=="editor" and plan.text is None and plan.lines is None:
        return None
    raise HTTPException(422,"Action and target do not match the owned control plan.")


class Session:
    def __init__(self, stopped, factory=NativeComputerWindow, engine=None):
        self.factory=factory
        self.engine=engine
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
        self.shutdown_verified=False
        self.until=time.monotonic()+300
        self.thread=threading.Thread(target=self._run,daemon=True,name="owned-native-computer")
        self.thread.start()

    def lifecycle(self):
        if self.done.is_set():
            state="closed" if self.shutdown_verified and not self.thread.is_alive() else "cleanup_unconfirmed" if not self.thread.is_alive() else "closing"
        elif self.stop.is_set() or self.stopped() or time.monotonic()>=self.until or (self.lease and time.monotonic()>=self.lease_until):
            self.stop.set();state="closing"
        else:
            state="active"
        return {"session_id":self.id,"state":state,"closed":state=="closed","closing":state=="closing",
                "expires_seconds":max(0,int(self.until-time.monotonic())) if state=="active" else 0,
                "scope":"app_owned_native_windows_fixture"}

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
                "application_id":state["proof"].get("application_id","owned_fixture"),
                "dedicated_process":state["proof"].get("dedicated_process",False),
                "screen_semantics":{"checkbox_checked":state["checked"],"first_visible_line":state["first_visible_line"],
                                    "source":"verified_windows_msaa_and_native_control_readback_not_vision_ocr"},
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
        if kind=="reviewed_workflow":
            # The owner explicitly approved the exact app, click, text and export
            # before launch. Re-observe and verify every action using existing
            # one-use control gates, never accepting a model-supplied target.
            if not native.state()["proof"].get("dedicated_process"):
                raise HTTPException(422,"Dedicated Scratch Note required.")
            result=self._observe(native)
            for action,target,text in (("click","checkbox",None),("type","editor",payload),("export","editor",None)):
                native.pump()
                self._active()
                result=self._observe(native)
                planned=self._dispatch(native,"plan",Plan(observation_nonce=result["observation_nonce"],action=action,target=target,text=text))
                result=self._dispatch(native,"execute",Execute(approval_token=planned["approval_token"]))
                if result.get("recovery_required") or not (result.get("receipt") or {}).get("verified_readback"):
                    return {**result,"workflow_status":"not_completed","workflow_reason":"A stage did not produce verified readback."}
                if action=="click" and result["checked"] is not True:
                    return {**result,"workflow_status":"not_completed","workflow_reason":"Reviewed checkbox state not confirmed."}
                if action=="type" and result["text"].splitlines()[0]!=payload:
                    return {**result,"workflow_status":"not_completed","workflow_reason":"Typed first line mismatch."}
            return {**result,"workflow_status":"completed","workflow_reason":"All three owned operations independently verified."}
        if kind=="plan":
            value=_typed(payload)
            current=native.state()
            if (time.monotonic()-self.observed_at>60 or not _match(payload.observation_nonce,self.nonce)
                    or _digest(current)!=self.observed):
                self._invalidate()
                raise HTTPException(409,"Stale observation. Observe again before planning.")
            if payload.action=="export":
                if not current["proof"].get("dedicated_process") or self.engine is None:
                    raise HTTPException(422,"Export requires the approved dedicated scratch-note app.")
                try:
                    body=exact_text(current["text"].splitlines()[0])
                except (ValueError,IndexError):
                    raise HTTPException(422,"Only the bounded synthetic first line may be exported.") from None
                value={"path":"scratch-note.txt","text":body}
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
            file_receipt=None
            try:
                if p[1]=="export":
                    value=p[3]
                    task=self.engine.submit("workspace create: "+value["path"]+"\n"+value["text"],None)
                    if task["status"]!="awaiting_approval":
                        raise NoChange("Workspace task not pending.")
                    try:
                        self._active()
                        result=self.engine.approve(task["id"])
                    except BaseException:
                        # A STOP/race cannot leave a scratch export queued for
                        # execution after resume. Never remove a completed file.
                        try:
                            self.engine.cancel(task["id"])
                        except (ValueError,KeyError):
                            pass
                        raise
                    if result["status"]!="completed":
                        raise NoChange("Workspace export failed or destination exists.")
                    from .workspace_files import read_file
                    data=value["text"].encode("utf-8")
                    digest=hashlib.sha256(data).hexdigest()
                    if read_file(self.engine.file_root,value["path"],len(data),digest)!=value["text"]:
                        raise OSError("Workspace export readback mismatch.")
                    file_receipt={"path":value["path"],"size":len(data),"sha256":digest,"task_id":task["id"],
                                  "registered_workspace":True,"exact_readback":True}
                else:
                    native.act(p[1],p[3])
            except NoChange:
                after=self._observe(native)
                return {**after,"action_status":"not_completed","recovery_required":True,
                        "recovery_reason":"No verified change or export failed; observe and approve a new plan.",
                        "receipt":None}
            self._active()
            after=self._observe(native)
            receipt={"id":secrets.token_urlsafe(20),"action":p[1],"target":p[2],"verified_readback":True,
                     "scope":"app_owned_native_windows_fixture","input_transport":{"click":"win32_owned_BM_CLICK","type":"win32_owned_WM_CHAR","scroll":"win32_owned_EM_LINESCROLL","navigate":"win32_owned_EM_LINESCROLL","export":"create_only_registered_workspace"}[p[1]],"before_sha256":p[5],
                     "after_sha256":after["screenshot_sha256"],"timestamp_unix":time.time(),
                     "proof":after["proof"]}
            if file_receipt is not None:
                receipt["file"]=file_receipt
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
            native=self.factory(self.id,manual,self.stop.set)
            self.initial=self._observe(native)
            self.ready.set()
            while not native.closed and not self.stop.is_set():
                try:
                    self._active(leased=True)
                except HTTPException:
                    break
                native.pump()
                if self.stop.is_set() or native.closed:
                    break
                try:
                    kind,payload,response=self.jobs.get(timeout=.035)
                except queue.Empty:
                    continue
                try:
                    response.put(self._dispatch(native,kind,payload))
                except HTTPException as err:
                    response.put(err)
                except ManualTakeover:
                    response.put(HTTPException(423,"Exclusive manual takeover is active."))
                except BaseException:
                    self.stop.set()
                    response.put(HTTPException(409,"Native fixture identity, capture or action could not be verified."))
        except BaseException:
            self.stop.set()
        finally:
            self._invalidate()
            self.lease=None
            self.stop.set()
            if native is not None:
                # Verify only the exact owned target, never inspect other windows.
                try:
                    proc=getattr(native,"proc",None)
                    hwnd=getattr(native,"parent",None)
                    native.close()
                    if proc is not None:
                        self.shutdown_verified=proc.poll() is not None
                    elif hwnd is not None:
                        self.shutdown_verified=not native.u.IsWindow(hwnd)
                    else:
                        self.shutdown_verified=bool(native.closed)
                except BaseException:
                    self.shutdown_verified=False
            self.done.set()
            self.ready.set()

    def call(self,kind,payload=None):
        if not self.call_lock.acquire(blocking=False):
            raise HTTPException(409,"Owned fixture is processing another operation.")
        try:
            self._active(leased=True)
            result=queue.Queue(maxsize=1)
            self.jobs.put_nowait((kind,payload,result))
            deadline=time.monotonic()+(24 if kind=="reviewed_workflow" else 8)
            while True:
                try:
                    response=result.get(timeout=.1);break
                except queue.Empty:
                    self._active(leased=True)
                    if time.monotonic()>=deadline:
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
        self.launch_approval=None
        self.workflow_approval=None

    def preview_workflow(self,payload):
        text=_workflow_text(payload.prompt)
        with self.lock:
            if self.engine.stopped():
                raise HTTPException(423,"Emergency STOP active.")
            if self.current and self.current.lifecycle()["state"]!="closed":
                raise HTTPException(409,"Close existing owned fixture; unconfirmed cleanup requires local service restart.")
            token=secrets.token_urlsafe(32)
            self.launch_approval=None
            self.workflow_approval=(token,text,time.monotonic()+60)
            return {"approval_token":token,"expires_seconds":60,"application_id":"owned_scratch_note",
                    "text":text,"actions":["launch_owned_scratch","click_owned_checkbox","type_exact_text","create_only_export"],
                    "export_path":"scratch-note.txt","executed":False,"scope":"dedicated_owned_application_only"}

    def approve_workflow(self,payload):
        from .scratch_application import ScratchApplication
        with self.lock:
            plan=self.workflow_approval
            if self.engine.stopped():
                raise HTTPException(423,"Emergency STOP active.")
            if plan is None or plan[2]<=time.monotonic() or not _match(payload.approval_token,plan[0]):
                raise HTTPException(403,"Workflow approval invalid, expired or used.")
            self.workflow_approval=None
            current=self._allocate(ScratchApplication)
        self._await_start(current)
        try:
            return current.call("reviewed_workflow",plan[1])
        except HTTPException:
            current.stop.set()
            raise

    def preview_launch(self,payload):
        with self.lock:
            if self.engine.stopped():
                raise HTTPException(423,"Emergency STOP active.")
            token=secrets.token_urlsafe(32)
            self.workflow_approval=None
            self.launch_approval=(token,time.monotonic()+60)
            return {"application_id":payload.application_id,"approval_token":token,"expires_seconds":60,
                    "launched":False,"scope":"dedicated_owned_application_only"}

    def approve_launch(self,payload):
        from .scratch_application import ScratchApplication
        with self.lock:
            token=self.launch_approval
            if self.engine.stopped():
                raise HTTPException(423,"Emergency STOP active.")
            if token is None or token[1]<=time.monotonic() or not _match(payload.approval_token,token[0]):
                raise HTTPException(403,"Dedicated launch approval invalid, expired or used.")
            self.launch_approval=None
            current=self._allocate(ScratchApplication)
        return self._await_start(current)

    def _allocate(self,factory):
        # Caller holds the same lock STOP uses to invalidate launch approval
        # and stop any newly allocated child.
        if sys.platform!="win32":
            raise HTTPException(503,"Interactive Windows native fixture required.")
        if self.engine.stopped():
            raise HTTPException(423,"Emergency STOP active.")
        if self.current and self.current.lifecycle()["state"]!="closed":
            raise HTTPException(409,"Close existing owned fixture; unconfirmed cleanup requires local service restart.")
        self.launch_approval=self.workflow_approval=None
        self.current=Session(self.engine.stopped,factory,self.engine)
        return self.current

    @staticmethod
    def _await_start(current):
        if not current.ready.wait(15) or current.initial is None or current.stop.is_set():
            current.stop.set()
            raise HTTPException(503,"Owned native window or target-only screenshot unavailable.")
        return current.initial

    def start(self,factory=NativeComputerWindow):
        with self.lock:
            current=self._allocate(factory)
        return self._await_start(current)

    def get(self,ident):
        with self.lock:
            if not self.current or self.current.id!=ident:
                raise HTTPException(404,"Unknown owned computer fixture.")
            return self.current

    def close(self,ident):
        current=self.get(ident)
        current.stop.set()
        current.thread.join(timeout=1)
        return current.lifecycle()

    def lifecycle(self):
        with self.lock:current=self.current
        return current.lifecycle() if current else {"session_id":None,"state":"none","closed":False,"closing":False,"expires_seconds":0,"scope":"app_owned_native_windows_fixture"}

    def stop(self):
        with self.lock:
            self.launch_approval=None
            self.workflow_approval=None
            current=self.current
        if current:
            current.stop.set()
            current.thread.join(timeout=5)
            if current.lifecycle()["state"]!="closed":
                raise RuntimeError("Owned native fixture close not confirmed; retry STOP or restart local service.")


def install_computer(app,engine,auth):
    manager=Manager(engine)
    guard=[Depends(auth)]
    @app.get("/api/computer-fixture/status",dependencies=guard)
    def status():
        return manager.lifecycle()
    @app.post("/api/computer-fixture/workflow/preview",dependencies=guard)
    def preview_workflow(payload:WorkflowPreview):
        return manager.preview_workflow(payload)
    @app.post("/api/computer-fixture/workflow/approve",dependencies=guard)
    def approve_workflow(payload:Execute):
        return manager.approve_workflow(payload)
    @app.post("/api/computer-fixture/launch/preview",dependencies=guard)
    def preview_launch(payload:Launch):
        return manager.preview_launch(payload)
    @app.post("/api/computer-fixture/launch/approve",dependencies=guard)
    def approve_launch(payload:ApproveLaunch):
        return manager.approve_launch(payload)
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
