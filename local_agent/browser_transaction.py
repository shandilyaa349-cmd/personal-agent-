"""Explicit synthetic account session restart + read-only transaction review.

The browser profile is product-created, temporary and never populated from a
real account. The only POST is a one-time synthetic fixture sign-in. There is
no purchase, payment, external navigation or real credential input.
"""
from __future__ import annotations
import importlib.util
import secrets
import tempfile
import time
from dataclasses import dataclass,field
from pathlib import Path
from threading import Event,Lock
from fastapi import APIRouter,HTTPException,Request
from pydantic import BaseModel,ConfigDict,Field
from .browser_session import _chrome_path,_deny_proxy

router=APIRouter(prefix="/transaction")
_ORIGIN="https://transaction.personal-agent.invalid"
_LOGIN=_ORIGIN+"/login"
_SIGNIN=_ORIGIN+"/signin"
_SUBMIT=_ORIGIN+"/purchase"
_FORBIDDEN="https://forbidden.personal-agent.invalid/"
_COOKIE="fixture_session"
_CSP={"Content-Security-Policy":"default-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'","Cache-Control":"no-store"}
_LOCK=Lock()
_PENDING={}
_ACTIVE={}
_LOGIN_HTML="""<!doctype html><html><head><title>Synthetic sign-in</title></head><body>
<h1>Synthetic sign-in only</h1><form method="post" action="/signin"><button type="submit">Start synthetic account session</button></form></body></html>"""
_SIGNED_HTML="""<!doctype html><html><head><title>Synthetic account</title></head><body><h1>Synthetic account authenticated</h1></body></html>"""

class Preview(BaseModel):
    model_config=ConfigDict(extra="forbid")
    quantity:int=Field(strict=True,ge=1,le=5)

class Approve(Preview):
    approval_token:str=Field(min_length=32,max_length=100)

@dataclass
class Running:
    stop:Event=field(default_factory=Event)
    done:Event=field(default_factory=Event)
    launched:Event=field(default_factory=Event)
    cleanup_verified:bool=False

def _quote(quantity):
    return {"item":"Synthetic test crate","quantity":quantity,"currency":"USD","unit_price_cents":1250,
            "total_cents":quantity*1250,"review_url":_ORIGIN+"/review?quantity="+str(quantity),
            "read_only":True,"purchase_available":False,"payment_available":False,"real_account":False}

def _running(app,run):
    if run.stop.is_set() or app.state.engine.stopped():
        raise HTTPException(423,"Emergency STOP active; transaction fixture cancelled.")

def invalidate_transaction_sessions(app):
    with _LOCK:
        for key in list(_PENDING):
            if _PENDING[key][0] is app:_PENDING.pop(key)
        running=_ACTIVE.get(app)
        if running:running.stop.set()
    if running and (not running.done.wait(5) or not running.cleanup_verified):
        raise RuntimeError("Synthetic transaction browser cleanup unconfirmed")
    with _LOCK:
        if _ACTIVE.get(app) is running:_ACTIVE.pop(app,None)

def _review_html(q):
    return ("<!doctype html><html><head><title>Read-only synthetic order</title></head><body>"
            "<h1>Read-only synthetic order</h1><p id='account'>Synthetic account authenticated</p>"
            "<p id='item'>Synthetic test crate</p><p id='quantity'>"+str(q["quantity"])+"</p>"
            "<p id='currency'>USD</p><p id='total'>"+str(q["total_cents"])+"</p>"
            "<p>No purchase or payment available.</p></body></html>")

def _execute(app,run,quantity):
    from playwright.sync_api import Error,sync_playwright
    q=_quote(quantity)
    cookie=secrets.token_urlsafe(32)
    profile=None
    records={"login_post":0,"authenticated_review":0,"blocked_mutation":0,"blocked_external":0}
    browser_closed=[False,False]
    browser_opened=[False,False]
    launching=False
    deadline=time.monotonic()+45
    def active():
        _running(app,run)
        if time.monotonic()>deadline:raise HTTPException(504,"Synthetic transaction review timed out.")
    try:
        with tempfile.TemporaryDirectory(prefix="paos-transaction-") as folder:
            profile=Path(folder)
            # Never use an installed user's Chrome/Edge profile.
            with _deny_proxy() as (proxy,denials),sync_playwright() as pw:
                def start(index):
                    nonlocal launching
                    active()
                    launching=True
                    context=pw.chromium.launch_persistent_context(str(profile),executable_path=_chrome_path(),
                        timeout=10000,headless=True,proxy={"server":proxy},java_script_enabled=False,
                        service_workers="block",accept_downloads=False,viewport={"width":800,"height":450},
                        args=["--proxy-bypass-list=<-loopback>","--disable-quic","--disable-background-networking",
                              "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                    browser_opened[index]=True
                    launching=False
                    run.launched.set()
                    return context
                def install(ctx,phase):
                    page=ctx.pages[0] if ctx.pages else ctx.new_page()
                    ctx.set_default_timeout(4000)
                    def route_fixture(route):
                        request=route.request
                        if request.url==_SUBMIT:
                            records["blocked_mutation"]+=1;route.abort();return
                        if request.url==_FORBIDDEN:
                            records["blocked_external"]+=1;route.abort();return
                        try:known=request.frame==page.main_frame
                        except Error:known=False
                        if run.stop.is_set() or app.state.engine.stopped() or not known or not request.is_navigation_request():
                            route.abort();return
                        if phase==1 and request.method=="GET" and request.url==_LOGIN:
                            route.fulfill(status=200,content_type="text/html",body=_LOGIN_HTML,headers=_CSP);return
                        if (phase==1 and request.method=="POST" and request.url==_SIGNIN
                            and records["login_post"]==0 and request.post_data in ("",None)):
                            records["login_post"]+=1
                            route.fulfill(status=200,content_type="text/html",body=_SIGNED_HTML,headers={**_CSP,
                                "Set-Cookie":_COOKIE+"="+cookie+"; Max-Age=600; Path=/; Secure; HttpOnly; SameSite=Strict"});return
                        if phase==2 and request.method=="GET" and request.url==q["review_url"]:
                            header=request.all_headers().get("cookie","")
                            if header!=_COOKIE+"="+cookie:
                                route.fulfill(status=403,body="Synthetic session missing");return
                            records["authenticated_review"]+=1
                            route.fulfill(status=200,content_type="text/html",body=_review_html(q),headers=_CSP);return
                        route.abort()
                    ctx.route("**/*",route_fixture)
                    ctx.route_web_socket("**/*",lambda ws:ws.close())
                    page.on("popup",lambda popup:popup.close())
                    return page
                def exact_cookie(ctx):
                    values=ctx.cookies(_ORIGIN)
                    return (len(values)==1 and values[0]["name"]==_COOKIE and values[0]["value"]==cookie
                        and values[0]["httpOnly"] is True and values[0]["secure"] is True
                        and values[0]["expires"]>time.time())
                first=start(0)
                try:
                    phase1=install(first,1)
                    if first.cookies():raise RuntimeError("Fixture profile was not fresh")
                    active();phase1.goto(_LOGIN,wait_until="domcontentloaded")
                    active()
                    with phase1.expect_navigation(wait_until="domcontentloaded"):
                        phase1.get_by_role("button",name="Start synthetic account session").click()
                    if phase1.locator("h1").inner_text()!="Synthetic account authenticated" or not exact_cookie(first):
                        raise RuntimeError("Synthetic signin cookie not verified")
                finally:
                    first.close();browser_closed[0]=True
                active()
                second=start(1)
                try:
                    page=install(second,2)
                    if not exact_cookie(second):raise RuntimeError("Persistent session cookie not restored")
                    active()
                    response=page.goto(q["review_url"],wait_until="domcontentloaded")
                    if not response or response.status!=200 or page.locator("#account").inner_text()!="Synthetic account authenticated":
                        raise RuntimeError("Authenticated review not verified")
                    actual={"item":page.locator("#item").inner_text(),"quantity":int(page.locator("#quantity").inner_text()),
                        "currency":page.locator("#currency").inner_text(),"total_cents":int(page.locator("#total").inner_text())}
                    if actual!={key:q[key] for key in actual}:raise RuntimeError("Displayed quote differs from approved preview")
                    # Both are read-only GET navigation probes to fictional endpoints; no purchase POST exists.
                    for url in (_SUBMIT,_FORBIDDEN):
                        active()
                        try:page.goto(url,wait_until="domcontentloaded")
                        except Error:pass
                    if records["blocked_mutation"]!=1 or records["blocked_external"]!=1:
                        raise RuntimeError("Fixture boundary did not reject forbidden paths")
                    active()
                finally:
                    second.close();browser_closed[1]=True
        if profile is None or profile.exists() or not all(browser_closed):
            raise RuntimeError("Fixture profile cleanup unconfirmed")
        run.cleanup_verified=True
        if records["login_post"]!=1 or records["authenticated_review"]!=1:
            raise RuntimeError("Unexpected fixture request count")
        active()
        return {"status":"verified_synthetic_transaction_review","quote":q,"rendered":True,
                "profile_restarted":True,"cookie_persisted":True,"authenticated_review":True,
                "profile_removed":True,"browser_contexts_closed":2,"real_credentials_used":False,
                "real_account_connected":False,"purchase_submitted":False,"payment_made":False,
                "network_policy":"deny_all_external; fixture responses fulfilled locally",
                "receipts":records,"human_approval":"exact synthetic login and read-only review",
                "arbitrary_browser_takeover":False}
    except Error:
        raise HTTPException(502,"Synthetic Chromium transaction fixture did not complete.") from None
    finally:
        # Cleanup proof remains false on browser or filesystem failure; STOP then
        # refuses to report a complete cleanup until service restart if needed.
        if profile is None or (not profile.exists() and not launching and browser_closed==browser_opened):
            run.cleanup_verified=True
        run.done.set()

@router.get("/status")
def status(request:Request):
    with _LOCK:
        current=_ACTIVE.get(request.app)
        return {"available":bool(_chrome_path() and importlib.util.find_spec("playwright")),
                "active":bool(current and not current.done.is_set()),"cleanup_unconfirmed":bool(current and current.done.is_set() and not current.cleanup_verified),
                "scope":"synthetic_only_no_real_account_or_payment"}

@router.post("/preview")
def preview(payload:Preview,request:Request):
    app=request.app
    if app.state.engine.stopped():raise HTTPException(423,"Emergency STOP active.")
    if not _chrome_path() or not importlib.util.find_spec("playwright"):
        raise HTTPException(503,"Optional Chromium and Playwright required.")
    now=time.monotonic()
    with _LOCK:
        if app.state.engine.stopped():raise HTTPException(423,"Emergency STOP active.")
        for key in list(_PENDING):
            if _PENDING[key][2]<=now:_PENDING.pop(key)
        if len(_PENDING)>=32:raise HTTPException(429,"Too many pending fixture approvals.")
        if any(not item.done.is_set() or not item.cleanup_verified for item in _ACTIVE.values()):
            raise HTTPException(409,"Existing transaction fixture must finish and close.")
        token=secrets.token_urlsafe(32)
        _PENDING[token]=(app,payload.quantity,now+90)
    return {"approval_token":token,"expires_seconds":90,"quote":_quote(payload.quantity),
            "steps":["create fresh temporary isolated browser profile","synthetic sign-in only",
                     "close and relaunch same profile; verify synthetic cookie",
                     "read approved exact quote; reject external/checkout paths","close and delete profile"],
            "executed":False,"purchase_submitted":False}

@router.post("/approve")
def approve(payload:Approve,request:Request):
    app=request.app
    with _LOCK:
        if app.state.engine.stopped():raise HTTPException(423,"Emergency STOP active.")
        pending=_PENDING.pop(payload.approval_token,None)
        if not pending or pending[0] is not app or pending[1]!=payload.quantity or pending[2]<=time.monotonic():
            raise HTTPException(403,"Missing, expired or mismatched synthetic review approval.")
        if any(not item.done.is_set() or not item.cleanup_verified for item in _ACTIVE.values()):
            raise HTTPException(409,"Existing transaction fixture must finish and close.")
        run=Running();_ACTIVE[app]=run
    try:
        return _execute(app,run,payload.quantity)
    except (OSError,ValueError,RuntimeError):
        raise HTTPException(502,"Synthetic transaction fixture did not complete or cleanup could not be verified.") from None
    finally:
        with _LOCK:
            if run.cleanup_verified and _ACTIVE.get(app) is run:_ACTIVE.pop(app,None)
