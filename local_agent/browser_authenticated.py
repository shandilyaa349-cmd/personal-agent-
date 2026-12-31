"""Disposable authenticated loopback portal with an owner-controlled Chromium profile.

This is real HTTP/browser authentication, but exclusively a synthetic account.
No actual account credentials, arbitrary URLs or real transaction endpoints.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import importlib.util
import json
import os
import queue
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from .browser_session import _chrome_path

LOGIN = b"""<!doctype html><html><head><title>Disposable local login lab</title></head>
<body><h1>Disposable local login lab</h1><p>Use the synthetic lab credential only.
Never enter a real account or password.</p><form action="/signin" method="post" autocomplete="off">
<label>Synthetic account <input name="account" id="account" autocomplete="off" maxlength="40" required></label>
<label>Synthetic password <input type="password" name="secret" id="secret" autocomplete="off" maxlength="40" required></label>
<button type="submit">Sign in to disposable lab</button></form></body></html>"""
ACCOUNT = b"""<!doctype html><html><head><title>Authenticated local lab</title></head>
<body><h1>Authenticated local lab</h1><p id="verified">Synthetic account session verified</p></body></html>"""
MFA_PAGE = b"""<!doctype html><html><head><title>Disposable lab verification</title></head>
<body><h1>Separate synthetic lab verification</h1><p>Get the synthetic challenge from the owner controls. Never enter a real OTP.</p>
<form action="/mfa-verify" method="post" autocomplete="off"><label>Lab code <input name="code" id="code" maxlength="6" type="password" autocomplete="off" required></label>
<button>Verify synthetic lab code</button></form><a href="/login">Restart lab sign-in</a></body></html>"""
LAB_ACCOUNT = "lab-owner"
LAB_PASSWORD = "local-demo-only"
CSP = "default-src 'none'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
TTL = 300


@contextmanager
def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


class Portal:
    """No credentials persisted: fixed synthetic password only, ephemeral hashed cookie."""
    def __init__(self, stopped):
        self.stopped = stopped
        self.cookie_hash = None
        self.lock = threading.Lock()
        self.counts = {"successful_logins": 0, "failed_logins": 0, "authenticated_reads": 0,
                       "blocked_network": 0, "mock_reservations": 0, "mock_receipt_reads": 0,
                       "primary_logins": 0, "failed_mfa": 0, "successful_mfa": 0}
        self.lease = True
        self.origin = None
        self.permit = None
        self.quote = None
        self.receipt = None
        self.challenge = None

    def _record(self, key):
        with self.lock:
            self.counts[key] += 1

    def snapshot(self):
        with self.lock:
            return dict(self.counts)

    def allowed(self, method, target):
        return not self.stopped() and (
            (method == "GET" and target == "/account") or
            (not self.lease and self.permit == (method, target)) or
            (self.lease and (method, target) in {("GET", "/login"), ("POST", "/signin"), ("GET", "/mfa"), ("POST", "/mfa-verify")})
        )

    def owner_code(self):
        with self.lock:
            challenge = self.challenge
            if (self.stopped() or not self.lease or not challenge or challenge["until"] <= time.monotonic()
                    or challenge["attempts"] >= 3):
                raise RuntimeError("No active synthetic challenge; sign in with the lab credential first")
            return {"lab_code": challenge["code"], "synthetic_only": True,
                    "expires_seconds": max(0, int(challenge["until"] - time.monotonic()))}

    def begin_challenge(self):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.cookie_hash = None
            self.challenge = {"cookie": hashlib.sha256(token.encode()).digest(),
                              "code": str(secrets.randbelow(900000) + 100000),
                              "until": time.monotonic() + 60, "attempts": 0}
            self.counts["primary_logins"] += 1
        return token

    def verify_challenge(self, token, code):
        with self.lock:
            ch = self.challenge
            if (not ch or ch["until"] <= time.monotonic() or ch["attempts"] >= 3
                    or not token or not hmac.compare_digest(hashlib.sha256(token.encode()).digest(), ch["cookie"])):
                return None
            ch["attempts"] += 1
            if not (len(code) == 6 and code.isascii() and code.isdigit() and hmac.compare_digest(code, ch["code"])):
                self.counts["failed_mfa"] += 1
                if ch["attempts"] >= 3:
                    self.challenge = None
                return None
            self.challenge = None
            raw = secrets.token_urlsafe(32)
            self.cookie_hash = hashlib.sha256(raw.encode()).digest()
            self.counts["successful_mfa"] += 1
            self.counts["successful_logins"] += 1
            return raw

    def make_quote(self, quantity, scope):
        quote = {"item": "Synthetic lab crate", "quantity": quantity, "currency": "USD",
                 "unit_price_cents": 1250, "total_cents": quantity * 1250,
                 "scope_id": scope, "mock_only": True}
        digest = hashlib.sha256(json.dumps(quote, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.quote = {"quote": quote, "digest": digest, "nonce": secrets.token_hex(8),
                      "until": time.monotonic() + 60}
        return quote, digest

    def quote_html(self):
        item = self.quote
        q = item["quote"]
        return (f"<h1>Disposable synthetic quote</h1><p id='item'>{q['item']}</p>"
                f"<p id='quantity'>{q['quantity']}</p><p id='unit'>{q['unit_price_cents']}</p>"
                f"<p id='total'>{q['total_cents']}</p><p id='currency'>{q['currency']}</p>"
                "<p>No actual order, payment or merchant.</p><form action='/mock-reserve' method='post'>"
                f"<input type='hidden' name='digest' value='{item['digest']}'>"
                f"<input type='hidden' name='nonce' value='{item['nonce']}'>"
                "<button>Record disposable mock reservation</button></form>").encode()

    def receipt_html(self):
        item = self.receipt
        return (f"<h1>Disposable mock reservation recorded</h1><p id='receipt'>{item['id']}</p>"
                f"<p id='digest'>{item['digest']}</p><p>No payment or external order.</p>").encode()

    def handler(self):
        portal = self

        class Site(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, code, body, cookie=None):
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Security-Policy", CSP)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                if cookie:
                    self.send_header("Set-Cookie", cookie)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def cookie(self, name):
                try:
                    value = SimpleCookie(self.headers.get("Cookie", "")).get(name)
                    return value.value if value else ""
                except CookieError:
                    return ""

            def authenticated(self):
                raw = self.cookie("lab_session")
                return (len(raw) == 43 and portal.cookie_hash
                        and hmac.compare_digest(hashlib.sha256(raw.encode()).digest(), portal.cookie_hash))

            def do_GET(self):
                if not portal.allowed("GET", self.path):
                    return self.answer(403, b"Not allowed")
                if self.path == "/login":
                    return self.answer(200, LOGIN)
                if self.path == "/mfa":
                    return self.answer(200, MFA_PAGE)
                if not self.authenticated():
                    return self.answer(401, b"<h1>Authentication required</h1>")
                if self.path.startswith("/quote?"):
                    if not portal.quote or portal.quote["until"] <= time.monotonic():
                        return self.answer(403, b"Quote expired")
                    return self.answer(200, portal.quote_html())
                if self.path == "/mock-receipt":
                    if not portal.receipt:
                        return self.answer(403, b"No mock receipt")
                    portal._record("mock_receipt_reads")
                    return self.answer(200, portal.receipt_html())
                portal._record("authenticated_reads")
                return self.answer(200, ACCOUNT)

            def do_POST(self):
                if not portal.allowed("POST", self.path):
                    return self.answer(403, b"Not allowed")
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if not 0 < size <= 128:
                        raise ValueError()
                    if self.headers.get("Content-Type") != "application/x-www-form-urlencoded":
                        raise ValueError()
                    fields = parse_qs(self.rfile.read(size).decode("ascii"), strict_parsing=True,
                                      max_num_fields=2)
                    if self.path == "/mfa-verify":
                        code = fields.get("code", [""])[0]
                        raw = portal.verify_challenge(self.cookie("lab_challenge"), code) if set(fields) == {"code"} and len(fields["code"]) == 1 else None
                        if not raw:
                            return self.answer(403, b"<h1>Synthetic lab challenge rejected</h1><a href='/mfa'>Try lab verification again</a>")
                        return self.answer(200, ACCOUNT,
                                           "lab_session=" + raw + "; Path=/; Max-Age=300; HttpOnly; SameSite=Strict")
                    if self.path == "/mock-reserve":
                        if not self.authenticated():
                            return self.answer(401, b"Authentication required")
                        with portal.lock:
                            item = portal.quote
                            if (not item or portal.permit != ("POST", "/mock-reserve")
                                    or item["until"] <= time.monotonic()
                                    or fields != {"digest": [item["digest"]], "nonce": [item["nonce"]]}):
                                return self.answer(403, b"Mock quote approval mismatch")
                            portal.permit = None
                            portal.quote = None
                            portal.receipt = {"id": secrets.token_hex(16), "digest": item["digest"]}
                            portal.counts["mock_reservations"] += 1
                        return self.answer(200, portal.receipt_html())
                    if fields != {"account": [LAB_ACCOUNT], "secret": [LAB_PASSWORD]}:
                        raise ValueError()
                except (ValueError, UnicodeError):
                    if self.path in ("/mock-reserve", "/mfa-verify"):
                        return self.answer(403, b"Lab request rejected")
                    portal._record("failed_logins")
                    return self.answer(403, b"<h1>Synthetic credential rejected</h1><a href='/login'>Try again</a>")
                raw = portal.begin_challenge()
                return self.answer(200, MFA_PAGE,
                                   "lab_challenge=" + raw + "; Path=/; Max-Age=60; HttpOnly; SameSite=Strict")

        return Site

    def proxy_handler(self, port):
        portal = self
        origin = "http://127.0.0.1:" + str(port)

        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def deny(self):
                portal._record("blocked_network")
                self.send_response(403)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def forward(self):
                if not self.path.startswith(origin + "/"):
                    return self.deny()
                target = self.path[len(origin):]
                if not portal.allowed(self.command, target):
                    return self.deny()
                conn = None
                try:
                    size = int(self.headers.get("Content-Length", 0))
                    if size < 0 or size > 128 or self.headers.get("Transfer-Encoding"):
                        return self.deny()
                    body = self.rfile.read(size) if size else None
                    headers = {k: self.headers[k] for k in ("Content-Type", "Cookie") if k in self.headers}
                    # Fixed socket destination; never follows redirects or forwards arbitrary headers.
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
                    conn.request(self.command, target, body=body, headers=headers)
                    result = conn.getresponse()
                    data = result.read(16385)
                    if len(data) > 16384 or result.status not in (200, 401, 403):
                        return self.deny()
                    self.send_response(result.status)
                    for name in ("Content-Type", "Content-Security-Policy", "Cache-Control", "Referrer-Policy", "Set-Cookie"):
                        val = result.getheader(name)
                        if val:
                            self.send_header(name, val)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (OSError, ValueError, http.client.HTTPException):
                    self.deny()
                finally:
                    if conn:
                        conn.close()

            do_CONNECT = do_PUT = do_DELETE = do_HEAD = do_OPTIONS = deny
            do_GET = do_POST = forward

        return Proxy


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    confirm: bool


class Start(Approval):
    token: str = Field(min_length=43, max_length=43)


class Session(Approval):
    scope_id: str = Field(min_length=32, max_length=32)


class QuoteRequest(Session):
    quantity: int = Field(strict=True, ge=1, le=5)


class MockApproval(Session):
    quote_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class AuthBrowser:
    def __init__(self, engine, policy):
        self.engine, self.policy = engine, policy
        self.lock = threading.RLock()
        self.pending = None
        self.current = None
        # In-process QA injection only; not an API flag or general action.
        self._qa_headless = False
        self._qa_driver = None

    def preview(self):
        if self.engine.stopped():
            raise RuntimeError("Emergency STOP active")
        if not _chrome_path() or not importlib.util.find_spec("playwright"):
            raise RuntimeError("Chromium and Playwright not installed")
        with self.lock:
            if self.current and not self.current.closed:
                raise RuntimeError("Revoke existing isolated browser first")
            token = secrets.token_urlsafe(32)
            self.pending = (token, time.monotonic() + 90)
        return {"token": token, "expires_seconds": 90, "scope": "disposable_synthetic_loopback_only",
                "account": LAB_ACCOUNT, "lab_password": LAB_PASSWORD,
                "real_account_allowed": False, "browser_lifetime_seconds": TTL}

    def start(self, req):
        if not req.confirm:
            raise ValueError("Explicitly authorize the disposable native browser and scope")
        with self.lock:
            if self.engine.stopped():
                raise RuntimeError("Emergency STOP active")
            pending, self.pending = self.pending, None
            if not pending or not hmac.compare_digest(pending[0], req.token) or pending[1] < time.monotonic():
                raise ValueError("Missing or expired approved browser scope")
            if self.current and not self.current.closed:
                raise RuntimeError("Existing scoped browser active")
            ram = self.policy.snapshot()["available_bytes"]
            if ram is None or ram < 768 * 1024 * 1024:
                raise RuntimeError("Browser deferred: need at least 768 MiB available RAM")
            worker = self.policy.try_worker()
            if not worker:
                raise RuntimeError("Browser deferred: worker limit reached")
            session = BrowserRun(self, worker)
            self.current = session
            session.thread.start()
        if not session.ready.wait(16):
            session.revoked.set()
            raise RuntimeError("Browser launch timed out; revoke requested")
        if session.state != "owner_takeover":
            raise RuntimeError("Native browser launch failed")
        return session.status()

    def action(self, req, action):
        if not req.confirm:
            raise ValueError("Explicit owner confirmation required")
        with self.lock:
            session = self.current
            if not session or not hmac.compare_digest(req.scope_id, session.id):
                raise ValueError("Browser scope mismatch")
        return session.call(action, req)

    def mfa_code(self, req):
        if not req.confirm:
            raise ValueError("Confirm showing synthetic lab code only")
        with self.lock:
            session = self.current
            if not session or req.scope_id != session.id:
                raise ValueError("Browser scope mismatch")
            return session.portal.owner_code()

    def stop(self):
        with self.lock:
            self.pending = None
            session = self.current
            if session:
                session.revoked.set()
        if session and (not session.done.wait(16) or not session.closed):
            raise RuntimeError("Scoped browser cleanup not verified; retry STOP")
        return {"closed": True, "scope_revoked": True}

    def status(self):
        with self.lock:
            return self.current.status() if self.current else {"state": "none", "closed": True}


class BrowserRun:
    def __init__(self, owner, worker):
        self.owner, self.worker = owner, worker
        self.id = secrets.token_hex(16)
        self.revoked, self.ready, self.done = (threading.Event() for _ in range(3))
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.jobs = queue.Queue(maxsize=1)
        self.until = time.monotonic() + TTL
        self.state = "opening"
        self.portal = Portal(self.stopped)
        self.origin = None
        self.closed = False
        self.restart_verified = False

    def stopped(self):
        return self.revoked.is_set() or time.monotonic() >= self.until or self.owner.engine.stopped()

    def status(self):
        return {"scope_id": self.id, "state": self.state, "scope": self.origin,
                "closed": self.closed, "profile_retained": self.state in ("owner_takeover", "authenticated", "paused"),
                "browser_restart_verified": self.restart_verified, "receipts": self.portal.snapshot(),
                "real_account": False, "expires_seconds": max(0, int(self.until - time.monotonic()))}

    def call(self, action, payload):
        if self.stopped() or self.done.is_set():
            raise RuntimeError("Browser scope stopped or expired")
        output = queue.Queue(maxsize=1)
        try:
            self.jobs.put_nowait((action, payload, output))
            value = output.get(timeout=17)
        except (queue.Full, queue.Empty):
            self.revoked.set()
            raise RuntimeError("Browser action timed out or busy; revoke requested") from None
        if isinstance(value, Exception):
            raise value
        return value

    def run(self):
        profile = None
        ctx = None
        context_closed = False
        try:
            from playwright.sync_api import sync_playwright, Error
            root = self.owner.engine.root.resolve()
            with tempfile.TemporaryDirectory(prefix="auth-browser-", dir=root) as folder:
                profile = Path(folder).resolve()
                if profile.parent != root or profile.is_symlink():
                    raise RuntimeError("Private profile location not verified")
                # Product-owned profile only. Disable credential manager; cookie stays in Chromium.
                default = profile / "Default"
                default.mkdir(mode=0o700)
                (default / "Preferences").write_text(json.dumps(
                    {"credentials_enable_service": False, "profile": {"password_manager_enabled": False}}),
                    encoding="utf-8")
                with serve(self.portal.handler()) as site:
                    self.origin = "http://127.0.0.1:" + str(site.server_port)
                    with serve(self.portal.proxy_handler(site.server_port)) as proxy, sync_playwright() as pw:
                        def open_browser(path):
                            nonlocal ctx, context_closed
                            if self.stopped():
                                raise RuntimeError("Browser scope revoked")
                            ctx = pw.chromium.launch_persistent_context(
                                str(profile), executable_path=_chrome_path(), timeout=10000,
                                headless=self.owner._qa_headless, proxy={"server": f"http://127.0.0.1:{proxy.server_port}"},
                                java_script_enabled=False, service_workers="block", accept_downloads=False,
                                viewport={"width": 850, "height": 520},
                                args=["--proxy-bypass-list=<-loopback>", "--disable-quic", "--disable-background-networking",
                                      "--disable-sync", "--no-first-run", "--disable-features=PasswordManagerOnboarding",
                                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                            context_closed = False
                            page = ctx.pages[0] if ctx.pages else ctx.new_page()
                            ctx.set_default_timeout(3000)

                            def guard(route):
                                req = route.request
                                try:
                                    known = req.frame == page.main_frame
                                except Error:
                                    known = False
                                prefix = self.origin
                                if (not known or not req.is_navigation_request() or not req.url.startswith(prefix + "/")
                                        or not self.portal.allowed(req.method, req.url[len(prefix):])):
                                    self.portal._record("blocked_network")
                                    return route.abort()
                                route.continue_()

                            ctx.route("**/*", guard)
                            ctx.route_web_socket("**/*", lambda ws: ws.close())
                            ctx.on("page", lambda other: other.close() if other != page else None)
                            response = page.goto(self.origin + path, wait_until="domcontentloaded")
                            return page, response

                        def close_browser():
                            nonlocal ctx, context_closed
                            if ctx is not None:
                                ctx.close()
                                context_closed = True
                                ctx = None

                        page, response = open_browser("/login")
                        if not response or response.status != 200:
                            raise RuntimeError("Local login surface unavailable")
                        if self.owner._qa_driver is not None:
                            self.owner._qa_driver(page, self.origin)
                        self.state = "owner_takeover"
                        self.ready.set()
                        try:
                            while not self.stopped():
                                if ctx is not None:
                                    page.wait_for_timeout(100)
                                try:
                                    action, payload, reply = self.jobs.get(timeout=.1)
                                except queue.Empty:
                                    continue
                                try:
                                    if self.stopped():
                                        raise RuntimeError("Browser scope revoked")
                                    if action == "return" and self.state == "owner_takeover":
                                        self.portal.lease = False
                                        res = page.goto(self.origin + "/account", wait_until="domcontentloaded")
                                        if not res or res.status != 200 or page.locator("#verified").inner_text() != "Synthetic account session verified":
                                            self.portal.lease = True
                                            page.goto(self.origin + "/login", wait_until="domcontentloaded")
                                            raise RuntimeError("No synthetic authenticated session; sign in manually")
                                        self.state = "authenticated"
                                    elif action == "pause" and self.state == "authenticated":
                                        self.portal.quote = None
                                        self.portal.permit = None
                                        close_browser()
                                        self.state = "paused"
                                    elif action == "restart" and self.state == "paused":
                                        page, res = open_browser("/account")
                                        if not res or res.status != 200 or page.locator("#verified").inner_text() != "Synthetic account session verified":
                                            self.revoked.set()
                                            raise RuntimeError("Persisted browser cookie did not authenticate")
                                        self.restart_verified = True
                                        self.state = "authenticated"
                                    elif action == "quote" and self.state == "authenticated":
                                        quote, digest = self.portal.make_quote(payload.quantity, self.id)
                                        path = "/quote?quantity=" + str(payload.quantity)
                                        self.portal.permit = ("GET", path)
                                        try:
                                            res = page.goto(self.origin + path, wait_until="domcontentloaded")
                                            actual = {k: page.locator("#"+node).inner_text() for k, node in
                                                      (("item","item"),("quantity","quantity"),("unit_price_cents","unit"),
                                                       ("total_cents","total"),("currency","currency"))}
                                            if not res or res.status != 200 or actual != {k:str(quote[k]) for k in actual}:
                                                self.portal.quote = None
                                                raise RuntimeError("Actual displayed mock quote differs from review")
                                        finally:
                                            self.portal.permit = None
                                        reply.put({**self.status(), "quote": quote, "quote_digest": digest, "expires_seconds": 60})
                                        continue
                                    elif action == "mock_commit" and self.state == "authenticated":
                                        item = self.portal.quote
                                        if not item or item["until"] <= time.monotonic() or not hmac.compare_digest(item["digest"], payload.quote_digest):
                                            raise ValueError("Exact mock quote missing, expired or mismatched")
                                        self.portal.permit = ("POST", "/mock-reserve")
                                        try:
                                            with page.expect_navigation(wait_until="domcontentloaded"):
                                                page.get_by_role("button", name="Record disposable mock reservation").click()
                                            receipt = self.portal.receipt
                                            if (not receipt or receipt["digest"] != payload.quote_digest
                                                    or page.locator("#receipt").inner_text() != receipt["id"]):
                                                raise RuntimeError("Mock receipt not verified")
                                            self.portal.permit = ("GET", "/mock-receipt")
                                            res = page.goto(self.origin + "/mock-receipt", wait_until="domcontentloaded")
                                            if not res or res.status != 200 or page.locator("#digest").inner_text() != payload.quote_digest:
                                                raise RuntimeError("Independent mock receipt read failed")
                                        finally:
                                            self.portal.permit = None
                                            self.portal.quote = None
                                        reply.put({**self.status(), "receipt": receipt, "mock_only": True, "payment_made": False, "external_order": False})
                                        continue
                                    else:
                                        raise ValueError("Action not permitted in this owner/browser phase")
                                    reply.put(self.status())
                                except (ValueError, RuntimeError) as exc:
                                    reply.put(exc)
                        finally:
                            close_browser()
        except Exception:
            self.state = "failed"
        finally:
            with self.portal.lock:
                self.portal.challenge = None
                self.portal.cookie_hash = None
                self.portal.quote = None
                self.portal.receipt = None
                self.portal.permit = None
            self.closed = bool((profile is None or not profile.exists()) and ctx is None and
                               (context_closed or profile is None))
            self.state = "closed" if self.closed else "cleanup_unconfirmed"
            self.owner.policy.release(self.worker)
            self.ready.set()
            self.done.set()


def install_auth_browser(app, engine, policy, auth, call):
    service = AuthBrowser(engine, policy)
    app.state.auth_browser = service
    base = "/api/browser-lab/authenticated"

    @app.get(base + "/status", dependencies=[Depends(auth)])
    def status():
        return service.status()

    @app.post(base + "/preview", dependencies=[Depends(auth)])
    def preview(req: Approval):
        if not req.confirm:
            return call(lambda: (_ for _ in ()).throw(ValueError("Confirm disposable scope preview")))
        return call(service.preview)

    @app.post(base + "/start", dependencies=[Depends(auth)])
    def start(req: Start):
        return call(service.start, req)

    @app.post(base + "/return", dependencies=[Depends(auth)])
    def handback(req: Session):
        return call(service.action, req, "return")

    @app.post(base + "/pause", dependencies=[Depends(auth)])
    def pause(req: Session):
        return call(service.action, req, "pause")

    @app.post(base + "/restart", dependencies=[Depends(auth)])
    def restart(req: Session):
        return call(service.action, req, "restart")

    @app.post(base + "/mfa-code", dependencies=[Depends(auth)])
    def mfa_code(req: Session):
        return call(service.mfa_code, req)

    @app.post(base + "/quote", dependencies=[Depends(auth)])
    def quote(req: QuoteRequest):
        return call(service.action, req, "quote")

    @app.post(base + "/mock-commit", dependencies=[Depends(auth)])
    def mock_commit(req: MockApproval):
        return call(service.action, req, "mock_commit")

    @app.post(base + "/revoke", dependencies=[Depends(auth)])
    def revoke(req: Approval):
        if not req.confirm:
            return call(lambda: (_ for _ in ()).throw(ValueError("Confirm revocation")))
        return call(service.stop)

    return service
