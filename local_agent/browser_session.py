"""Rendered, isolated fixture session with an explicit exclusive owner lease."""
from __future__ import annotations

import base64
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
_ORIGIN = "https://fixture.personal-agent.invalid"
_FORBIDDEN = "https://forbidden.personal-agent.invalid/"
_FRAME = """<!doctype html><html><head><title>Owned synthetic browser</title></head>
<body><h1>Owned synthetic browser</h1>
<label for="fixture-text">Synthetic text</label><input id="fixture-text" maxlength="120">
<a href="/clicked">Open fixture detail</a><a href="/redirect">Try forbidden redirect</a>
</body></html>"""
_DETAIL = """<!doctype html><html><head><title>Fixture detail</title></head>
<body><h1>Fixture detail</h1><a href="/">Return</a></body></html>"""
_CSP = {"Content-Security-Policy": "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        "Cache-Control": "no-store"}
_LOCK = Lock()
_LIVE: dict[object, "_Session"] = {}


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
    action: Literal["fill", "click_demo", "try_forbidden_redirect", "reset", "inspect"]
    text: str | None = Field(default=None, max_length=120)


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
        self.thread = Thread(target=self._worker, daemon=True)

    def usable(self):
        if (_stopped(self.app) or self.stop.is_set() or self.failed or time.monotonic() >= self.until
                or (self.lease and time.monotonic() >= self.lease_until)):
            self.stop.set()
            raise HTTPException(423, "Browser session stopped or expired. Start a new session.")

    def call(self, action, text=None):
        self.usable()
        result: queue.Queue = queue.Queue(maxsize=1)
        self.jobs.put_nowait((action, text, result))
        try:
            value = result.get(timeout=20)
        except queue.Empty:
            self.stop.set()
            raise HTTPException(504, "Fixture browser timed out.") from None
        if isinstance(value, Exception):
            self.stop.set()
            raise HTTPException(502, "Fixture browser could not complete this action.") from None
        self.usable()
        return {**value, "owner_leased": self.lease is not None}

    def _worker(self):
        try:
            from playwright.sync_api import Error, sync_playwright
            with _deny_proxy() as (proxy, proxy_denials), sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=_chrome_path(),
                    timeout=10000, proxy={"server": proxy}, headless=True,
                    args=["--proxy-bypass-list=<-loopback>", "--disable-quic",
                          "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    ctx = browser.new_context(java_script_enabled=False, service_workers="block",
                                              accept_downloads=False, viewport={"width":800,"height":450})
                    ctx.set_default_timeout(5000)
                    route_denials: list[str] = []
                    def route_fixture(route):
                        request = route.request
                        if request.url == _FORBIDDEN:
                            route_denials.append("forbidden_fixture_redirect")
                        if (self.stop.is_set() or request.method != "GET"
                                or not request.is_navigation_request() or request.frame != page.main_frame):
                            route.abort()
                            return
                        if request.url in {_ORIGIN + "/", _ORIGIN + "/clicked"}:
                            body = _FRAME if request.url.endswith("/") else _DETAIL
                            route.fulfill(status=200, content_type="text/html", body=body, headers=_CSP)
                        elif request.url == _ORIGIN + "/redirect":
                            # Actual browser redirect; outside the fixture route,
                            # the context aborts requests and the deny-only proxy
                            # independently prevents network forwarding.
                            route.fulfill(status=302, headers={**_CSP, "Location": _FORBIDDEN}, body="")
                        else:
                            route.abort()
                    ctx.route("**/*", route_fixture)
                    ctx.route_web_socket("**/*", lambda ws: ws.close())
                    browser_denials: list[str] = []
                    def record_denial(request):
                        if request.url == _FORBIDDEN and request.failure:
                            browser_denials.append("forbidden_fixture_redirect")
                    def new_page():
                        created = ctx.new_page()
                        created.on("popup", lambda popup: popup.close())
                        created.on("requestfailed", record_denial)
                        return created
                    page = new_page()
                    page.goto(_ORIGIN + "/", wait_until="domcontentloaded")
                    def snapshot(blocked=False):
                        field = page.locator("#fixture-text")
                        return {"session_id": self.id, "scope":"owned_fixture_only", "mode":"rendered_fixture_view",
                                "title": page.title(), "heading": page.locator("h1").inner_text(),
                                "field_value": field.input_value() if field.count() else None,
                                "screenshot_png_base64": base64.b64encode(page.screenshot(type="png", timeout=5000)).decode("ascii"),
                                "redirect_blocked": blocked, "owner_leased":self.lease is not None,
                                "arbitrary_browser_takeover":False}
                    self.initial = snapshot()
                    self.ready.set()
                    while not self.stop.is_set() and time.monotonic() < self.until:
                        if self.lease and time.monotonic() >= self.lease_until:
                            break
                        try:
                            action, text, output = self.jobs.get(timeout=0.25)
                        except queue.Empty:
                            continue
                        try:
                            self.usable()
                            blocked = False
                            if action == "fill":
                                page.locator("#fixture-text").fill(text)
                            elif action == "click_demo":
                                page.get_by_role("link", name="Open fixture detail").click()
                            elif action == "try_forbidden_redirect":
                                # Must never reach the forbidden page. Recovery
                                # restores the allowlisted fixture via actual navigation.
                                before = len(route_denials) + len(proxy_denials) + len(browser_denials)
                                try:
                                    page.goto(_ORIGIN + "/redirect", wait_until="domcontentloaded")
                                except Error:
                                    pass
                                blocked = len(route_denials) + len(proxy_denials) + len(browser_denials) > before
                                if not blocked:
                                    raise RuntimeError("Forbidden redirect was not blocked.")
                                # Chromium may still be committing its error page;
                                # discard the failed tab rather than racing it.
                                page.close()
                                page = new_page()
                                page.goto(_ORIGIN + "/", wait_until="domcontentloaded")
                            elif action == "reset":
                                page.goto(_ORIGIN + "/", wait_until="domcontentloaded")
                            self.usable()
                            if page.url not in {_ORIGIN + "/", _ORIGIN + "/clicked"}:
                                raise RuntimeError("Unexpected fixture URL.")
                            output.put(snapshot(blocked))
                        except Exception as exc:
                            output.put(exc)
                            self.stop.set()
                finally:
                    browser.close()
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


def _lookup(request: Request, session_id: str):
    with _LOCK:
        session = _LIVE.get(request.app)
    if session is None or session.id != session_id:
        raise HTTPException(404, "No active owned fixture session.")
    session.usable()
    return session


def _check_action(payload: Action):
    if payload.action == "fill":
        try:
            if not payload.text or any(ord(ch) < 32 for ch in payload.text):
                raise ValueError
            safe_text(payload.text)
        except ValueError:
            raise HTTPException(422, "Use non-secret synthetic text only.") from None
    elif payload.text is not None:
        raise HTTPException(422, "Text is only allowed for the fixture fill action.")


@router.post("/start")
def start(payload: Start, request: Request):
    if _stopped(request.app):
        raise HTTPException(423, "Emergency stop is active.")
    if not _chrome_path() or not importlib.util.find_spec("playwright"):
        raise HTTPException(503, "Optional local Chromium and Playwright are required.")
    with _LOCK:
        if any(item.thread.is_alive() for item in _LIVE.values()):
            raise HTTPException(409, "One owned browser session may run at a time.")
        _LIVE.clear()
        session = _Session(request.app)
        _LIVE[request.app] = session
        session.thread.start()
    if not session.ready.wait(15) or session.failed or session.initial is None:
        session.stop.set()
        raise HTTPException(502, "Unable to render the owned fixture.")
    session.usable()
    return session.initial


@router.post("/{session_id}/action")
def automatic(session_id: str, payload: Action, request: Request):
    _check_action(payload)
    session = _lookup(request, session_id)
    with session.guard:
        if session.lease is not None:
            raise HTTPException(423, "Owner has exclusive browser control.")
        return session.call(payload.action, payload.text)


@router.post("/{session_id}/takeover")
def takeover(session_id: str, payload: Start, request: Request):
    session = _lookup(request, session_id)
    with session.guard:
        session.usable()
        if session.lease is not None:
            raise HTTPException(409, "An owner lease is already active.")
        session.lease = secrets.token_urlsafe(32)
        session.lease_until = time.monotonic() + 90
        return {**session.call("inspect"), "lease_token":session.lease, "lease_expires_seconds":90}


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
        return session.call(payload.action, payload.text)


@router.post("/{session_id}/return")
def hand_back(session_id: str, payload: Lease, request: Request):
    session = _lookup(request, session_id)
    with session.guard:
        _require_lease(session, payload.lease_token)
        session.lease = None
        session.lease_until = 0
        return session.call("inspect")


@router.delete("/{session_id}")
def close(session_id: str, request: Request):
    session = _lookup(request, session_id)
    invalidate_sessions(request.app)
    session.thread.join(timeout=8)
    return {"closed": not session.thread.is_alive(), "closing": session.thread.is_alive(), "session_id":session.id}
