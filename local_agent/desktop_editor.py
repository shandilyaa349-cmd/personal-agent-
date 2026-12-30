"""One visible, time-limited app-owned editor; exact one-use approval and STOP."""
from __future__ import annotations

import secrets
import sys
import threading
import time
import uuid
from hashlib import sha256

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .engine import safe_text
from .native_editor import NativeOwnedWindow

PREVIEW_TTL = 120.
WINDOW_TTL = 300.


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1,max_length=120)


class Approve(Preview):
    editor_id: str = Field(min_length=32,max_length=32)
    approval_token: str = Field(min_length=1,max_length=80)


class Close(BaseModel):
    model_config = ConfigDict(extra="forbid")
    editor_id: str = Field(min_length=32,max_length=32)


def exact_text(text):
    if (len(text) > 120 or text != text.strip() or not text
            or any(not ch.isprintable() for ch in text)):
        raise ValueError("Use exact, non-sensitive, single-line sample text.")
    if safe_text(text) != text:
        raise ValueError("Use exact, non-sensitive, single-line sample text.")
    return text


class Editor:
    def __init__(self,text,stopped):
        self.id = uuid.uuid4().hex
        self.approval = secrets.token_urlsafe(32)
        self.text = text
        self.stopped = stopped
        self.created = time.monotonic()
        self.deadline = self.created+PREVIEW_TTL
        self.lock = threading.RLock()
        self.ready = threading.Event()
        self.changed = threading.Event()
        self.done = threading.Event()
        self.state = "opening"
        self.reason = None
        self.proof = None
        self.receipt = None
        self._close_requested = False
        self._thread = threading.Thread(target=self._run,name="native-owned-editor",daemon=True)
        self._thread.start()

    def snapshot(self):
        with self.lock:
            return {"editor_id":self.id,"state":self.state,"proof":self.proof,
                    "receipt":self.receipt,"reason":self.reason,
                    "manual_takeover":self.state=="taken_over",
                    "agent_input_enabled":self.state=="preview",
                    "window_open":not self.done.is_set()}

    def _manual(self, native):
        with self.lock:
            if self._close_requested or self.stopped():
                self._close_requested = True
                return
            self.approval = None
            self.text = None
            self.state = "taken_over"
            native.take_over()
            self.changed.set()

    def _close_from_window(self):
        self.close("User closed the owned preview.")

    def close(self, reason):
        with self.lock:
            self.approval = None
            self.text = None
            self._close_requested = True
            self.reason = reason
            if self.state not in {"failed","completed","taken_over"}:
                self.state = "cancelled"
            self.changed.set()

    def approve(self, token, text):
        with self.lock:
            if self.stopped() or self._close_requested:
                raise HTTPException(423,"Editor stopped.")
            if self.state != "preview" or self.approval is None or time.monotonic() >= self.deadline:
                raise HTTPException(403,"Editor approval expired, cancelled or already used.")
            if not token.isascii() or not secrets.compare_digest(token,self.approval) or text != self.text:
                raise HTTPException(403,"Approval does not match this exact editor and text.")
            self.approval = None
            self.state = "approved"
        if not self.changed.wait(4):
            self.close("Native edit did not return before the execution deadline.")
            raise HTTPException(504,"Native editor outcome could not be confirmed.")
        result = self.snapshot()
        if result["state"] != "completed" or not result["receipt"]:
            raise HTTPException(409,"Native edit was stopped or not verified.")
        return result

    def _run(self):
        native = None
        try:
            with self.lock:
                if self._close_requested or self.stopped():
                    self.state = "cancelled"
                    return
            native = NativeOwnedWindow(self.id,lambda:self._manual(native),self._close_from_window)
            with self.lock:
                self.proof = native.proof()
                if not self.proof["native_visible"] or not self.proof["active_input_desktop"]:
                    raise OSError("Preview was not visible")
                if self._close_requested or self.stopped():
                    self.state = "cancelled"
                    return
                self.state = "preview"
            self.ready.set()
            while not native.closed:
                native.pump()
                with self.lock:
                    if self._close_requested or self.stopped():
                        if self.reason is None:
                            self.reason = "Emergency stop or window closed."
                        if self.state not in {"completed","taken_over","failed"}:
                            self.state = "cancelled"
                        break
                    if time.monotonic() >= self.created+WINDOW_TTL:
                        self.reason = "Owned preview lifetime ended."
                        break
                    if self.state == "preview" and time.monotonic() >= self.deadline:
                        self.state = "cancelled"
                        self.reason = "Approval expired."
                        break
                    if self.state == "approved":
                        if time.monotonic() >= self.deadline or self.stopped():
                            self.state = "cancelled"
                            self.reason = "Approval expired or emergency stop active."
                            break
                        # Serialized on the UI thread. The target is the exact child created
                        # in this editor instance; no arbitrary HWND or global input.
                        text = self.text
                        proof = native.write_verified(text)
                        if not proof["native_visible"] or not proof["active_input_desktop"] or self.stopped():
                            raise OSError("Native edit outcome became uncertain while target or STOP changed")
                        self.receipt = {"id":uuid.uuid4().hex,"scope":"app_owned_visible_text_edit",
                                        "sha256":sha256(text.encode("utf-8")).hexdigest(),
                                        "exact_readback":True,"proof":proof,"input_count":1}
                        self.text = None
                        self.state = "completed"
                        self.changed.set()
                time.sleep(.05)
        except BaseException:
            with self.lock:
                self.state = "failed"
                self.reason = "Native Windows editor unavailable or exact readback failed."
        finally:
            if native is not None:
                try:
                    native.close()
                except OSError:
                    pass
            with self.lock:
                self.text = self.approval = None
                if self.state not in {"failed","completed","taken_over","cancelled"}:
                    self.state = "cancelled"
                self.done.set()
            self.ready.set()
            self.changed.set()


class EditorManager:
    def __init__(self,stopped):
        self.stopped = stopped
        self.current = None
        self.lock = threading.Lock()

    def status(self):
        with self.lock:
            return {"available":sys.platform=="win32","scope":"app_owned_native_editor",
                    "general_control":False,"active":self.current.snapshot() if self.current else None}

    def preview(self,text):
        if sys.platform != "win32":
            raise HTTPException(503,"The native editor requires an interactive Windows desktop.")
        if self.stopped():
            raise HTTPException(423,"Emergency stop is active.")
        try:
            exact_text(text)
        except ValueError as exc:
            raise HTTPException(422,str(exc)) from None
        with self.lock:
            if self.stopped():
                raise HTTPException(423,"Emergency stop is active.")
            if self.current and not self.current.done.is_set():
                raise HTTPException(409,"Close the current owned editor first.")
            editor = Editor(text,self.stopped)
            self.current = editor
        if not editor.ready.wait(4):
            editor.close("Native preview creation timed out.")
            raise HTTPException(503,"Native preview timed out.")
        with editor.lock:
            if editor.state != "preview" or self.stopped():
                editor.close("Native preview unavailable or stopped.")
                raise HTTPException(503,"Native visible preview was not verified.")
            return {**editor.snapshot(),"text":text,"approval_token":editor.approval,
                    "expires_seconds":int(PREVIEW_TTL),"executed":False}

    def get(self,editor_id):
        with self.lock:
            if not self.current or self.current.id != editor_id:
                raise HTTPException(404,"Unknown owned editor.")
            return self.current

    def approve(self,payload):
        return self.get(payload.editor_id).approve(payload.approval_token,payload.text)

    def close(self,editor_id):
        editor = self.get(editor_id)
        editor.close("Closed by owner.")
        if not editor.done.wait(4):
            raise HTTPException(503,"Editor close not yet confirmed.")
        return editor.snapshot()

    def stop(self):
        with self.lock:
            editor = self.current
        if editor is not None:
            editor.close("Emergency stop or agent shutdown.")
            editor.done.wait(4)


def install_editor(app,engine,auth):
    manager = EditorManager(engine.stopped)

    @app.get("/api/desktop-editor/status",dependencies=[Depends(auth)])
    def status():
        return manager.status()

    @app.post("/api/desktop-editor/preview",dependencies=[Depends(auth)])
    def preview(payload: Preview):
        return manager.preview(payload.text)

    @app.post("/api/desktop-editor/approve",dependencies=[Depends(auth)])
    def approve(payload: Approve):
        return manager.approve(payload)

    @app.post("/api/desktop-editor/close",dependencies=[Depends(auth)])
    def close(payload: Close):
        return manager.close(payload.editor_id)

    return manager
