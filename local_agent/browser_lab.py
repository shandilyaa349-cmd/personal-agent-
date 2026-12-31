"""Opt-in Chromium smoke lab. Only serves an immutable synthetic form."""
from __future__ import annotations

import importlib.util
import os
import secrets
import time
import shutil
from contextlib import contextmanager
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock, Thread
from urllib.parse import parse_qs
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .engine import safe_text

router = APIRouter(prefix="/api/browser-lab")
_SLOT = BoundedSemaphore(1)
_PENDING_LOCK = Lock()
_PENDING: dict[str, tuple[str, float, object]] = {}
# Cold Chromium launch and protocol attachment are distinct from short,
# bounded fixture interaction. Keep a finite startup budget.
_LAUNCH_TIMEOUT_MS = 25000


def _issue(text: str, scope: object) -> str:
    with _PENDING_LOCK:
        now = time.monotonic()
        for key in list(_PENDING):
            if _PENDING[key][1] <= now:
                _PENDING.pop(key)
        if len(_PENDING) >= 64:
            _PENDING.pop(next(iter(_PENDING)))
        key = secrets.token_urlsafe(32)
        _PENDING[key] = (text, now + 120, scope)
        return key


def _consume(token: str, text: str, scope: object) -> bool:
    with _PENDING_LOCK:
        entry = _PENDING.get(token)
        if entry is None:
            return False
        original, expires_at, original_scope = entry
        if expires_at <= time.monotonic():
            _PENDING.pop(token)
            return False
        if original != text or original_scope is not scope:
            return False
        _PENDING.pop(token)
        return True
_FORM = b"""<!doctype html><html><head><title>Synthetic browser fixture</title></head>
<body><h1>Synthetic browser fixture</h1><form action="/receipt" method="post">
<label for="text">Fixture text</label><input id="text" name="text" required maxlength="120">
<button type="submit">Submit synthetic fixture</button></form></body></html>"""


class BrowserLabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=120)
    approval: str | None = Field(default=None, max_length=80)


def _browser_path() -> str | None:
    configured = os.environ.get("PERSONAL_AGENT_CHROMIUM_PATH") or os.environ.get("ANSU_CHROMIUM_PATH")
    if configured:
        return configured if Path(configured).is_file() and os.access(configured, os.X_OK) else None
    system = shutil.which("chromium")
    if system == "/usr/bin/chromium" and not Path("/usr/lib/chromium/chromium").exists():
        return None
    if system:
        return system
    if os.name == "nt":
        for installed in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                          r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
            if Path(installed).is_file():
                return installed
    return None


def _available() -> bool:
    return bool(importlib.util.find_spec("playwright") and _browser_path())


@contextmanager
def _fixture(expected: str, allow_submit: bool, stopped: Callable[[], bool] = lambda: False):
    receipts: list[str] = []
    receipt_lock = Lock()
    auth_token = secrets.token_urlsafe(32)

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _respond(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; form-action 'self'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _authorized(self) -> bool:
            return secrets.compare_digest(
                self.headers.get("X-Fixture-Auth", "").encode(), auth_token.encode()
            )

        def do_GET(self):  # noqa: N802
            if not self._authorized():
                self._respond(403, b"")
                return
            self._respond(200, _FORM) if self.path == "/" else self._respond(404, b"")

        def do_POST(self):  # noqa: N802
            if not self._authorized() or self.path != "/receipt" or not allow_submit or stopped():
                self._respond(403, b"")
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    raise ValueError("Invalid fixture body length")
                self.connection.settimeout(2)
                values = parse_qs(self.rfile.read(size).decode("ascii"), max_num_fields=1)
            except (ValueError, OSError):
                self._respond(400, b"")
                return
            if values != {"text": [expected]}:
                self._respond(400, b"")
                return
            with receipt_lock:
                if receipts or stopped():
                    self._respond(403, b"")
                    return
                receipt = uuid4().hex
                receipts.append(receipt)
            self._respond(200, f'<output id="receipt">{receipt}</output>'.encode("ascii"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    worker.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", receipts, auth_token
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=1)


@router.get("/status")
def browser_status():
    return {"available": _available(), "scope": "synthetic_local_fixture", "takeover": "blocked"}


@router.post("/run")
def run_browser(payload: BrowserLabRequest, request: Request):
    def stopped() -> bool:
        state = getattr(getattr(request.app.state, "engine", None), "stopped", False)
        return bool(state() if callable(state) else state)

    if stopped():
        raise HTTPException(423, "Emergency stop is active.")
    if not payload.text.strip() or any(ord(c) < 32 for c in payload.text):
        raise HTTPException(422, "Use nonblank, single-line synthetic fixture text.")
    try:
        safe_text(payload.text)
    except ValueError:
        raise HTTPException(422, "Use synthetic fixture text only; never include credentials or secrets.") from None
    if not _available():
        raise HTTPException(503, "Optional Playwright and system Chromium are required.")
    if not _SLOT.acquire(blocking=False):
        raise HTTPException(429, "The synthetic browser lab is busy.")
    try:
        approved = payload.approval is not None
        if payload.approval is not None and not _consume(payload.approval, payload.text, request.app):
            raise HTTPException(403, "Synthetic fixture approval is invalid, expired or already used.")
        try:
            from playwright.sync_api import Error, sync_playwright
        except ImportError:
            raise HTTPException(503, "Optional Playwright and system Chromium are required.") from None
        phase = "driver_start"
        try:
            with _fixture(payload.text, approved, stopped) as (origin, receipts, auth_token), sync_playwright() as pw:
                if stopped():
                    raise HTTPException(423, "Emergency stop is active.")
                phase = "browser_launch"
                browser = pw.chromium.launch(
                    executable_path=_browser_path(), timeout=_LAUNCH_TIMEOUT_MS,
                    proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
                )
                try:
                    if stopped():
                        raise HTTPException(423, "Emergency stop is active.")
                    phase = "context_setup"
                    ctx = browser.new_context(service_workers="block", accept_downloads=False,
                                              extra_http_headers={"X-Fixture-Auth": auth_token})
                    ctx.set_default_timeout(2500)
                    allowed = {("GET", origin + "/")}
                    if approved:
                        allowed.add(("POST", origin + "/receipt"))
                    ctx.route("**/*", lambda route: route.continue_() if (
                        route.request.method, route.request.url
                    ) in allowed else route.abort())
                    phase = "fixture_navigation"
                    page = ctx.new_page()
                    response = page.goto(origin + "/", wait_until="domcontentloaded")
                    if not response or response.status != 200:
                        raise HTTPException(502, "The fixture did not render.")
                    phase = "fixture_interaction"
                    if stopped():
                        raise HTTPException(423, "Emergency stop is active.")
                    title = page.title()
                    field = page.get_by_label("Fixture text")
                    field.fill(payload.text)
                    filled = field.input_value() == payload.text
                    if not filled:
                        raise HTTPException(502, "The fixture field did not retain the input.")
                    receipt = None
                    if approved:
                        if stopped():
                            raise HTTPException(423, "Emergency stop is active.")
                        with page.expect_navigation(wait_until="domcontentloaded"):
                            page.get_by_role("button", name="Submit synthetic fixture").click()
                        receipt = page.locator("#receipt").inner_text()
                        if receipts != [receipt]:
                            raise HTTPException(502, "No fixture submission receipt matched.")
                    return {"title": title, "filled": filled, "rendered": True,
                            "submitted": bool(receipt), "receipt": receipt,
                            "approval_token": None if approved else _issue(payload.text, request.app)}
                finally:
                    try:
                        browser.close()
                    except Error:
                        phase = "browser_cleanup"
                        raise
        except Error:
            # Report only bounded stage names, not raw driver logs or paths.
            raise HTTPException(502, f"Chromium could not complete the synthetic fixture ({phase}).") from None
    finally:
        _SLOT.release()

# Inert scoped public navigation (separate from the synthetic Chromium fixture).
from .browser_navigation import router as navigation_router
router.include_router(navigation_router)
from .browser_session import router as fixture_session_router
router.include_router(fixture_session_router)
from .browser_transaction import router as transaction_router
router.include_router(transaction_router)
from .browser_public_render import router as public_render_router
router.include_router(public_render_router)
from .external_downloads import router as external_file_router
router.include_router(external_file_router)

def invalidate_browser_approvals(app: object) -> None:
    from .browser_navigation import invalidate_scope
    with _PENDING_LOCK:
        for token in list(_PENDING):
            if _PENDING[token][2] is app:
                _PENDING.pop(token)
    invalidate_scope(app)
    from .external_downloads import invalidate_external_files
    try:
        invalidate_external_files(app)
    finally:
        _invalidate_other_browsers(app)


def _invalidate_other_browsers(app):
    from .browser_session import invalidate_sessions
    from .browser_transaction import invalidate_transaction_sessions
    from .browser_public_render import invalidate_public_render
    try:
        invalidate_public_render(app)
    finally:
        try:
            invalidate_transaction_sessions(app)
        finally:
            invalidate_sessions(app)
