"""Rendered, isolated fixture session with an explicit exclusive owner lease."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import queue
import secrets
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .engine import safe_text

router = APIRouter(prefix="/session")
from .browser_fixture_policy import (ORIGIN as _ORIGIN,FORBIDDEN as _FORBIDDEN,HOME,DETAIL,RECEIPT,DOWNLOAD,
    FRAME as _FRAME,DETAIL_HTML as _DETAIL,CSP as _CSP,DOWNLOAD_NAME,DOWNLOAD_BYTES,DOWNLOAD_SHA,
    ApprovalGate,receipt_html,exact_form_body)
_LOCK = Lock()
_LIVE: dict[object, "_Session"] = {}
_LAUNCH_TIMEOUT_MS = 25000
# Includes driver startup, launch, context creation and first real snapshot.
_STARTUP_TIMEOUT_SECONDS = 45


def _chrome_path() -> str | None:
    from .browser_lab import _browser_path
    configured = _browser_path()
    if configured:
        return configured
    if os.name == "nt":
        for path in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
            if Path(path).is_file():
                return path
    return None


def _stopped(app) -> bool:
    return bool(app.state.engine.stopped())


@contextmanager
def _deny_proxy():
    """A local HTTP proxy that never forwards any byte to an upstream."""
    rejected: list[str] = []
    class Deny(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def deny(self):
            if self.path in {_FORBIDDEN, "forbidden.personal-agent.invalid:443"}:
                rejected.append("forbidden_fixture_redirect")
            self.send_response(403)
            self.send_header("Connection", "close")
            self.end_headers()

        do_CONNECT = do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = deny

    server = ThreadingHTTPServer(("127.0.0.1", 0), Deny)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", rejected
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Action(Start):
    action: Literal["fill", "select_choice", "scroll_down", "scroll_up", "click_demo", "try_forbidden_redirect", "reset", "inspect", "new_tab", "switch_tab", "close_tab", "back", "preview_form", "approve_form", "preview_download", "approve_download"]
    text: str | None = Field(default=None, max_length=120)
    tab_id: str | None = Field(default=None,max_length=50)
    approval_token: str | None = Field(default=None,max_length=100)


class OwnerAction(Action):
    lease_token: str = Field(min_length=1, max_length=100)


class Lease(Start):
    lease_token: str = Field(min_length=1, max_length=100)


class _Session:
    def __init__(self, app):
        self.app = app
        self.id = secrets.token_urlsafe(24)
        self.guard = Lock()
        self.stop = Event()
        self.ready = Event()
        self.jobs: queue.Queue = queue.Queue(maxsize=1)
        self.until = time.monotonic() + 300
        self.lease: str | None = None
        self.lease_until = 0.0
        self.initial = None
        self.failed = False
        self.startup_phase = "driver_start"
        self.shutdown_verified = False
        self.thread = Thread(target=self._worker, daemon=True)

    def lifecycle(self):
        alive=self.thread.is_alive()
        if not alive:
            state="closed" if self.shutdown_verified else "cleanup_unconfirmed"
        elif self.stop.is_set() or _stopped(self.app) or self.failed or time.monotonic()>=self.until or (self.lease and time.monotonic()>=self.lease_until):
            self.stop.set();state="closing"
        else:
            state="active"
        return {"session_id":self.id,"state":state,"closed":state=="closed","closing":state=="closing",
                "expires_seconds":max(0,int(self.until-time.monotonic())) if state=="active" else 0}

    def usable(self):
        if (_stopped(self.app) or self.stop.is_set() or self.failed or time.monotonic() >= self.until
                or (self.lease and time.monotonic() >= self.lease_until)):
            self.stop.set()
            raise HTTPException(423, "Browser session stopped or expired. Start a new session.")

    def call(self, action, text=None, tab_id=None, approval_token=None):
        self.usable()
        result: queue.Queue = queue.Queue(maxsize=1)
        self.jobs.put_nowait((action, text, tab_id, approval_token, result))
        deadline=time.monotonic()+20
        while True:
            try:
                value=result.get(timeout=.1);break
            except queue.Empty:
                self.usable()
                if time.monotonic()>=deadline:
                    self.stop.set()
                    raise HTTPException(504,"Fixture browser timed out; shutdown requested.") from None
        if isinstance(value, HTTPException):
            raise value
        if isinstance(value, Exception):
            self.stop.set()
            raise HTTPException(502, "Fixture browser could not complete this action.") from None
        self.usable()
        return {**value, "owner_leased": self.lease is not None}

    def _worker(self):
        try:
            from playwright.sync_api import Error, sync_playwright
            with _deny_proxy() as (proxy, proxy_denials), sync_playwright() as pw:
                self.usable()
                self.startup_phase = "browser_launch"
                browser = pw.chromium.launch(executable_path=_chrome_path(),
                    timeout=_LAUNCH_TIMEOUT_MS, proxy={"server": proxy}, headless=True,
                    args=["--proxy-bypass-list=<-loopback>", "--disable-quic",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    self.usable()
                    self.startup_phase = "context_setup"
                    ctx = browser.new_context(java_script_enabled=False,service_workers="block",
                                              accept_downloads=True,viewport={"width":800,"height":450})
                    ctx.set_default_timeout(5000)
                    route_denials=[];browser_denials=[]
                    tabs={};active_id=None;gate=ApprovalGate();network_grant=None

                    def route_fixture(route):
                        request=route.request
                        if request.url==_FORBIDDEN:route_denials.append("forbidden_fixture_redirect")
                        try:
                            known_main=any(request.frame==owned.main_frame for owned in tabs.values())
                        except Error:known_main=False
                        if self.stop.is_set() or _stopped(self.app) or not request.is_navigation_request() or not known_main:
                            route.abort();return
                        if request.method=="POST" and request.url==RECEIPT and network_grant and network_grant["action"]=="form":
                            if request.frame!=tabs[network_grant["tab"]].main_frame or network_grant.get("used") or not exact_form_body(request.post_data,network_grant["field"]):
                                route.abort();return
                            network_grant["used"]=True;receipt=secrets.token_hex(16);network_grant["receipt"]=receipt
                            route.fulfill(status=200,content_type="text/html",body=receipt_html(receipt),headers=_CSP);return
                        if request.method!="GET":route.abort();return
                        if request.url==DOWNLOAD and network_grant and network_grant["action"]=="download":
                            if request.frame!=tabs[network_grant["tab"]].main_frame or network_grant.get("used"):
                                route.abort();return
                            network_grant["used"]=True
                            route.fulfill(status=200,body=DOWNLOAD_BYTES,headers={**_CSP,"Content-Type":"text/plain; charset=utf-8","Content-Disposition":'attachment; filename="'+DOWNLOAD_NAME+'"'});return
                        if request.url in {HOME,DETAIL}:
                            route.fulfill(status=200,content_type="text/html",body=_FRAME if request.url==HOME else _DETAIL,headers=_CSP)
                        elif request.url==_ORIGIN+"/redirect":
                            route.fulfill(status=302,headers={**_CSP,"Location":_FORBIDDEN},body="")
                        else:route.abort()
                    ctx.route("**/*",route_fixture)
                    ctx.route_web_socket("**/*",lambda ws:ws.close())

                    def record_denial(request):
                        if request.url==_FORBIDDEN and request.failure:browser_denials.append("forbidden_fixture_redirect")

                    def new_page(tab_id=None):
                        identifier=tab_id or secrets.token_urlsafe(12)
                        created=ctx.new_page();tabs[identifier]=created
                        created.on("popup",lambda popup:popup.close())
                        created.on("requestfailed",record_denial)
                        created.goto(HOME,wait_until="domcontentloaded")
                        return identifier

                    def snapshot(blocked=False,**extra):
                        page=tabs[active_id];field=page.locator("#fixture-text");receipt=page.locator("#receipt");choice=page.locator("#fixture-choice")
                        return {"session_id":self.id,"scope":"owned_fixture_only","mode":"rendered_fixture_view",
                                "title":page.title(),"heading":page.locator("h1").inner_text(),
                                "field_value":field.input_value() if field.count() else None,
                                "choice_value":choice.input_value() if choice.count() else None,"scroll_y":page.evaluate("Math.round(window.scrollY)"),
                                "form_receipt":receipt.inner_text() if receipt.count() else None,
                                "active_tab_id":active_id,"active_url":page.url,
                                "tabs":[{"id":key,"url":value.url,"title":value.title()} for key,value in tabs.items()],
                                "screenshot_png_base64":base64.b64encode(page.screenshot(type="png",timeout=5000)).decode("ascii"),
                                "redirect_blocked":blocked,"owner_leased":self.lease is not None,
                                "arbitrary_browser_takeover":False,**extra}

                    self.usable()
                    self.startup_phase = "fixture_navigation"
                    active_id=new_page()
                    self.startup_phase = "initial_snapshot"
                    self.initial=snapshot()
                    self.usable()
                    self.startup_phase = "ready"
                    self.ready.set()
                    while not self.stop.is_set() and time.monotonic()<self.until:
                        if self.lease and time.monotonic()>=self.lease_until:break
                        try:action,text,tab_id,approval_token,output=self.jobs.get(timeout=.25)
                        except queue.Empty:continue
                        try:
                            self.usable();page=tabs[active_id];blocked=False;extra={}
                            if action not in {"inspect","preview_form","preview_download","approve_form","approve_download"}:gate.invalidate()
                            if action in {"fill","select_choice","click_demo","preview_form","preview_download","approve_form","approve_download"} and page.url!=HOME:
                                raise HTTPException(409,"Return to the owned fixture home first.")
                            if action=="fill":page.locator("#fixture-text").fill(text)
                            elif action=="select_choice":page.locator("#fixture-choice").select_option(value=text)
                            elif action in {"scroll_down","scroll_up"}:
                                before_scroll=page.evaluate("Math.round(window.scrollY)")
                                max_scroll=page.evaluate("Math.max(0,document.documentElement.scrollHeight-window.innerHeight)")
                                direction=1 if action=="scroll_down" else -1
                                if (direction>0 and before_scroll<max_scroll) or (direction<0 and before_scroll>0):
                                    expected=max(0,min(max_scroll,before_scroll+420*direction))
                                    # Fixed owned-page scroll target avoids asynchronous wheel races.
                                    page.evaluate("y => window.scrollTo({top:y,behavior:'instant'})",expected)
                                    page.wait_for_function("y => Math.abs(window.scrollY-y)<=1",arg=expected,timeout=2500)
                            elif action=="click_demo":page.get_by_role("link",name="Open fixture detail").click()
                            elif action=="new_tab":
                                if len(tabs)>=3:raise HTTPException(409,"Owned fixture supports up to three tabs.")
                                active_id=new_page()
                            elif action in {"switch_tab","close_tab"}:
                                if tab_id not in tabs:raise HTTPException(404,"Unknown owned fixture tab.")
                                if action=="switch_tab":
                                    active_id=tab_id;tabs[active_id].bring_to_front()
                                else:
                                    if len(tabs)==1:raise HTTPException(409,"Close the fixture session to close its last tab.")
                                    closing=tabs.pop(tab_id);closing.close()
                                    if tab_id==active_id:active_id=next(iter(tabs));tabs[active_id].bring_to_front()
                            elif action=="back":
                                # Only the owned detail-to-home history transition is allowed.
                                if page.url!=DETAIL:raise HTTPException(409,"Back is available from the owned detail page.")
                                page.go_back(wait_until="domcontentloaded")
                                if page.url!=HOME:raise RuntimeError("Unexpected owned history destination")
                            elif action=="try_forbidden_redirect":
                                before=len(route_denials)+len(proxy_denials)+len(browser_denials)
                                try:page.goto(_ORIGIN+"/redirect",wait_until="domcontentloaded")
                                except Error:pass
                                blocked=len(route_denials)+len(proxy_denials)+len(browser_denials)>before
                                if not blocked:raise RuntimeError("Forbidden redirect was not blocked")
                                page.close();new_page(active_id)
                            elif action=="reset":page.goto(HOME,wait_until="domcontentloaded")
                            elif action in {"preview_form","preview_download"}:
                                kind="form" if action=="preview_form" else "download"
                                try:extra["approval"]=gate.preview(kind,active_id,page.locator("#fixture-text").input_value() if kind=="form" else None)
                                except ValueError as exc:raise HTTPException(409,str(exc)) from None
                            elif action in {"approve_form","approve_download"}:
                                kind="form" if action=="approve_form" else "download"
                                field=page.locator("#fixture-text").input_value() if kind=="form" else None
                                try:gate.consume(approval_token,kind,active_id,field)
                                except ValueError as exc:raise HTTPException(403,str(exc)) from None
                                network_grant={"action":kind,"tab":active_id,"field":field,"used":False}
                                try:
                                    self.usable()
                                    if kind=="form":
                                        with page.expect_navigation(wait_until="domcontentloaded"):
                                            page.get_by_role("button",name="Submit synthetic form").click()
                                        if not network_grant.get("used") or page.locator("#receipt").inner_text()!=network_grant.get("receipt"):
                                            raise RuntimeError("Synthetic form receipt mismatch")
                                    else:
                                        with page.expect_download(timeout=5000) as pending:
                                            page.get_by_role("link",name="Download fixture report").click()
                                        downloaded=pending.value
                                        try:
                                            path=downloaded.path()
                                            if not network_grant.get("used") or downloaded.suggested_filename!=DOWNLOAD_NAME or path.stat().st_size!=len(DOWNLOAD_BYTES):
                                                raise RuntimeError("Unexpected fixture download")
                                            data=path.read_bytes()
                                            if hashlib.sha256(data).hexdigest()!=DOWNLOAD_SHA:raise RuntimeError("Fixture download integrity mismatch")
                                            extra["verified_download"]={"filename":DOWNLOAD_NAME,"mime_type":"text/plain","size":len(data),"sha256":DOWNLOAD_SHA,
                                                                        "content_base64":base64.b64encode(data).decode("ascii")}
                                        finally:downloaded.delete()
                                finally:network_grant=None
                            self.usable()
                            if tabs[active_id].url not in {HOME,DETAIL,RECEIPT}:raise RuntimeError("Unexpected fixture URL.")
                            output.put(snapshot(blocked,**extra))
                        except HTTPException as exc:output.put(exc)
                        except Exception as exc:
                            output.put(exc);self.stop.set()
                finally:
                    try:
                        browser.close()
                    finally:
                        # A disconnected browser plus terminated worker is our
                        # actual closure proof. Errors are not successful receipts.
                        self.shutdown_verified=not browser.is_connected()
        except Exception:
            self.failed = True
        finally:
            self.stop.set()
            self.ready.set()


def invalidate_sessions(app):
    with _LOCK:
        session = _LIVE.get(app)
    if session:
        session.stop.set()
        session.thread.join(timeout=5)
        if session.lifecycle()["state"]!="closed":
            raise RuntimeError("Owned Chromium shutdown not confirmed; retry STOP or restart local service.")


def _lookup(request: Request, session_id: str):
    with _LOCK:
        session = _LIVE.get(request.app)
    if session is None or session.id != session_id:
        raise HTTPException(404, "No active owned fixture session.")
    session.usable()
    return session


def _check_action(payload: Action):
    if payload.action=="fill":
        try:
            if not payload.text or any(ord(ch)<32 for ch in payload.text):raise ValueError
            safe_text(payload.text)
        except ValueError:raise HTTPException(422,"Use non-secret synthetic text only.") from None
    elif payload.action=="select_choice":
        if payload.text not in {"alpha","beta"}:raise HTTPException(422,"Choose an exact fixture option.")
    elif payload.text is not None:raise HTTPException(422,"Text is only allowed for fixture fill or exact select.")
    if ((payload.action in {"switch_tab","close_tab"} and not payload.tab_id) or (payload.action not in {"switch_tab","close_tab"} and payload.tab_id is not None)):
        raise HTTPException(422,"An exact owned tab ID is required only for switch/close.")
    if ((payload.action in {"approve_form","approve_download"} and not payload.approval_token) or (payload.action not in {"approve_form","approve_download"} and payload.approval_token is not None)):
        raise HTTPException(422,"Exact approval token is required only for approved fixture actions.")


@router.post("/start")
def start(payload: Start, request: Request):
    if _stopped(request.app):
        raise HTTPException(423, "Emergency stop is active.")
    if not _chrome_path() or not importlib.util.find_spec("playwright"):
        raise HTTPException(503, "Optional local Chromium and Playwright are required.")
    with _LOCK:
        if _stopped(request.app):raise HTTPException(423,"Emergency stop is active.")
        if any(item.lifecycle()["state"]!="closed" for item in _LIVE.values()):
            raise HTTPException(409,"Close existing owned browser; unconfirmed cleanup requires local service restart.")
        _LIVE.clear()
        session = _Session(request.app)
        _LIVE[request.app] = session
        session.thread.start()
    deadline=time.monotonic()+_STARTUP_TIMEOUT_SECONDS
    while not session.ready.wait(.1):
        if session.stop.is_set() or _stopped(request.app):
            session.stop.set()
            raise HTTPException(423, "Browser startup stopped; cleanup requested.")
        if time.monotonic()>=deadline:
            session.stop.set()
            raise HTTPException(502, f"Unable to render the owned fixture ({session.startup_phase} timeout); cleanup requested.")
    if session.failed or session.initial is None:
        session.stop.set()
        # Do not release ownership unless the worker has a real disconnect
        # receipt. Allow a short bounded join for teardown after failed render.
        session.thread.join(timeout=2)
        raise HTTPException(502, f"Unable to render the owned fixture ({session.startup_phase}).")
    session.usable()
    return session.initial


@router.get("/status")
def lifecycle_status(request: Request):
    with _LOCK:
        session=_LIVE.get(request.app)
    return session.lifecycle() if session else {"session_id":None,"state":"none","closed":False,"closing":False,"expires_seconds":0}


@router.post("/{session_id}/action")
def automatic(session_id: str, payload: Action, request: Request):
    _check_action(payload)
    session = _lookup(request, session_id)
    with session.guard:
        if session.lease is not None:
            raise HTTPException(423, "Owner has exclusive browser control.")
        return session.call(payload.action,payload.text,payload.tab_id,payload.approval_token)


@router.post("/{session_id}/takeover")
def takeover(session_id: str, payload: Start, request: Request):
    session = _lookup(request, session_id)
    with session.guard:
        session.usable()
        if session.lease is not None:
            raise HTTPException(409, "An owner lease is already active.")
        session.lease = secrets.token_urlsafe(32)
        session.lease_until = time.monotonic() + 90
        return {**session.call("lease_changed"), "lease_token":session.lease, "lease_expires_seconds":90}


def _require_lease(session, token):
    session.usable()
    if session.lease is None or not secrets.compare_digest(session.lease.encode(), token.encode()):
        raise HTTPException(403, "Valid owner lease required.")


@router.post("/{session_id}/owner-action")
def owner_action(session_id: str, payload: OwnerAction, request: Request):
    _check_action(payload)
    session = _lookup(request, session_id)
    with session.guard:
        _require_lease(session, payload.lease_token)
        return session.call(payload.action,payload.text,payload.tab_id,payload.approval_token)


@router.post("/{session_id}/return")
def hand_back(session_id: str, payload: Lease, request: Request):
    session = _lookup(request, session_id)
    with session.guard:
        _require_lease(session, payload.lease_token)
        session.lease = None
        session.lease_until = 0
        return session.call("lease_changed")


@router.delete("/{session_id}")
def close(session_id: str, request: Request):
    # Exact owner-scoped session cleanup is repeatable after STOP/expiry.
    # Do not call usable(): that boundary must reject actions, not cleanup.
    with _LOCK:
        session = _LIVE.get(request.app)
        if session is None or session.id != session_id:
            raise HTTPException(404, "No matching owned fixture session.")
        session.stop.set()
    session.thread.join(timeout=1)
    return session.lifecycle()
