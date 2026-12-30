"""Actual approved public document, rendered in an isolated deny-network Chromium.

Only the pinned TLS reader talks to the approved public host. Chromium receives
exact source bytes locally as the one approved navigation response. This is
an inert external document snapshot, not a live or authenticated website.
"""
from __future__ import annotations
import base64
import hashlib
import importlib.util
import re
import secrets
import time
from dataclasses import dataclass,field
from threading import Event,Lock
from urllib.parse import urljoin

from fastapi import APIRouter,HTTPException,Request
from .browser_navigation import ScopeRequest,ReadRequest,_scope
from .browser_session import _chrome_path,_deny_proxy
from .research import _Text,_clean,_ResearchStopped,fetch_public_document,MAX_BYTES

router=APIRouter(prefix="/public-render")
_LOCK=Lock()
_PENDING={}
_ACTIVE={}
_CSP="default-src 'none'; script-src 'none'; style-src 'none'; img-src 'none'; connect-src 'none'; frame-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'; worker-src 'none'; font-src 'none'; media-src 'none'; frame-ancestors 'none'"

@dataclass
class Running:
    stop:Event=field(default_factory=Event)
    done:Event=field(default_factory=Event)
    cleanup_verified:bool=True
    launched:Event=field(default_factory=Event)


def _stopped(app):return bool(app.state.engine.stopped())

def _cancelled(app,run):return run.stop.is_set() or _stopped(app)

def _check(app,run):
    if _cancelled(app,run):raise HTTPException(423,"Emergency STOP active; approved render cancelled.")

def invalidate_public_render(app):
    with _LOCK:
        for key in list(_PENDING):
            if _PENDING[key][0] is app:_PENDING.pop(key)
        run=_ACTIVE.get(app)
        if run:run.stop.set()
    if run and (not run.done.wait(5) or not run.cleanup_verified):
        raise RuntimeError("Approved public render cleanup unconfirmed")
    with _LOCK:
        if _ACTIVE.get(app) is run:_ACTIVE.pop(app,None)

def _normalized(text,limit):
    return " ".join(text.split())[:limit]

def _words(text):return set(re.findall(r"[^\W\d_]{3,}",text.casefold(),flags=re.UNICODE))

def _candidate_links(url,rows):
    result=[];seen=set()
    for row in rows:
        if not isinstance(row,dict):continue
        href,label=row.get("href"),row.get("label")
        if not isinstance(href,str) or not href or len(href)>512 or not isinstance(label,str):continue
        # Never resolve a base element, protocol-relative URL, query, or fragment.
        # Reject traversal and ambiguity before urljoin can normalize them.
        if href.startswith("//") or any(x in href for x in ("?","#","\\","%")) or any(x in (".","..") for x in href.split("/")):
            continue
        if any(ord(c)<=32 or ord(c)>=127 for c in href):continue
        if "//" in href and not href.startswith("https://"):continue
        if href.startswith("https://") and "//" in href[len("https://"):]:continue
        try:
            candidate,_,_=_scope(urljoin(url,href))
        except ValueError:continue
        if candidate==url or candidate in seen:continue
        seen.add(candidate);result.append({"url":candidate,"label":_normalized(label,160),"requires_new_approval":True})
        if len(result)>=16:break
    return result


def _independent_comparison(source_title,source_text,dom_title,dom_text):
    source_words=_words(source_text);dom_words=_words(dom_text)
    overlap=len(source_words&dom_words)
    title_matches=bool(source_title and _normalized(source_title,300)==_normalized(dom_title,300))
    # Do not claim source/render agreement solely from HTTP status or screenshot.
    if not title_matches or not source_words or not dom_words or overlap<min(8,len(source_words),len(dom_words)):
        raise RuntimeError("Rendered document title/text could not be independently matched")
    return {"title_matches_source":True,"overlap_words":overlap,"dom_visible_word_count":len(dom_words)}


def _execute(app,run,url):
    from playwright.sync_api import Error,sync_playwright
    deadline=time.monotonic()+30
    def active():
        _check(app,run)
        if time.monotonic()>deadline:raise RuntimeError("Approved render exceeded time budget")
    try:
        active()
        canonical,html=fetch_public_document(url,should_stop=lambda:_cancelled(app,run))
        if canonical!=url or not isinstance(html,bytes) or not 1<=len(html)<=MAX_BYTES:
            raise RuntimeError("External source identity or size mismatch")
        digest=hashlib.sha256(html).hexdigest()
        parser=_Text();parser.feed(html.decode("utf-8",errors="replace"));parser.close()
        source_title=_clean(parser.title,300);source_text=_clean(parser.body,4000)
        active()
        with _deny_proxy() as (proxy,_),sync_playwright() as pw:
            run.cleanup_verified=False
            browser=pw.chromium.launch(executable_path=_chrome_path(),timeout=8000,headless=True,
                proxy={"server":proxy},args=["--proxy-bypass-list=<-loopback>","--disable-quic","--disable-background-networking",
                    "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            run.launched.set()
            try:
                ctx=browser.new_context(java_script_enabled=False,service_workers="block",accept_downloads=False,
                    viewport={"width":900,"height":550})
                ctx.set_default_timeout(3500)
                page=ctx.new_page()
                receipt={"fulfilled":0,"other_requests_blocked":0,"sockets_blocked":0}
                def route_document(route):
                    request=route.request
                    try:known=request.frame==page.main_frame
                    except Error:known=False
                    if (not _cancelled(app,run) and not receipt["fulfilled"] and known and request.is_navigation_request()
                            and request.method=="GET" and request.url==url):
                        receipt["fulfilled"]+=1
                        route.fulfill(status=200,content_type="text/html; charset=utf-8",body=html,headers={
                            "Content-Security-Policy":_CSP,"Cache-Control":"no-store","Referrer-Policy":"no-referrer",
                            "X-Content-Type-Options":"nosniff","Permissions-Policy":"camera=(), microphone=(), geolocation=()"})
                    else:
                        receipt["other_requests_blocked"]+=1
                        route.abort()
                def deny_socket(ws):
                    receipt["sockets_blocked"]+=1;ws.close()
                ctx.route("**/*",route_document)
                ctx.route_web_socket("**/*",deny_socket)
                page.on("popup",lambda popup:popup.close())
                active()
                response=page.goto(url,wait_until="domcontentloaded",timeout=5000)
                if not response or response.status!=200 or receipt["fulfilled"]!=1 or page.url!=url:
                    raise RuntimeError("Approved document navigation was not exactly fulfilled")
                active()
                received=response.body()
                if received!=html:raise RuntimeError("Chromium received different document bytes")
                dom_title=_normalized(page.title(),300)
                dom_text=_normalized(page.locator("body").inner_text(),6000)
                verification=_independent_comparison(source_title,source_text,dom_title,dom_text)
                # Fixed inspector only, despite disabled page scripts. Never eval source text.
                raw_links=page.locator("a[href]").evaluate_all("els => els.slice(0,80).map(e=>({href:e.getAttribute('href'),label:(e.innerText||'').slice(0,200)}))")
                links=_candidate_links(url,raw_links)
                screenshot=page.screenshot(type="png",timeout=4000)
                active()
                if (not screenshot.startswith(b"\x89PNG\r\n\x1a\n") or len(screenshot)>1024*1024
                        or receipt["fulfilled"]!=1 or page.url!=url or len(ctx.pages)!=1 or ctx.cookies()):
                    raise RuntimeError("Rendered document screenshot/URL/cookie invariant failed")
                outcome={"status":"verified_rendered_snapshot","url":url,"mode":"pinned_external_document_snapshot",
                    "title":dom_title,"visible_text":dom_text[:4000],"source_body_sha256":digest,
                    "source_body_bytes":len(html),"browser_received_body_sha256":hashlib.sha256(received).hexdigest(),"dom_visible_text_sha256":hashlib.sha256(dom_text.encode()).hexdigest(),
                    "verification":verification,"screenshot_png_base64":base64.b64encode(screenshot).decode(),
                    "screenshot_sha256":hashlib.sha256(screenshot).hexdigest(),"navigation_receipts":receipt,
                    "link_candidates":links,"external_fetches":1,"browser_external_requests_forwarded":0,
                    "interactive":False,"scripts_enabled":False,"subresources_loaded":False,
                    "cookies_used":False,"credential_used":False,"form_submission_available":False,
                    "arbitrary_takeover":False,"untrusted_content":True,"browser_live_website":False,
                    "note":"Rendered exact public HTML bytes via pinned TLS fetch and isolated Chromium. External images/styles/scripts, forms and navigation are blocked. Every link requires fresh scope approval."}
            finally:
                browser.close()
                run.cleanup_verified=not browser.is_connected()
        if not run.cleanup_verified:raise RuntimeError("Isolated browser cleanup unconfirmed")
        active()
        return {**outcome,"browser_closed":True}
    except _ResearchStopped:
        raise HTTPException(423,"Emergency STOP active; approved render cancelled.") from None
    except Error:
        _check(app,run)
        raise HTTPException(502,"Isolated Chromium could not safely render the approved document.") from None
    finally:
        run.done.set()


@router.get("/status")
def status(request:Request):
    with _LOCK:
        run=_ACTIVE.get(request.app)
        return {"available":bool(_chrome_path() and importlib.util.find_spec("playwright")),
            "active":bool(run and not run.done.is_set()),"cleanup_unconfirmed":bool(run and run.done.is_set() and not run.cleanup_verified),
            "mode":"pinned_external_document_snapshot"}


@router.post("/preview")
def preview(payload:ScopeRequest,request:Request):
    app=request.app
    if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
    if not _chrome_path() or not importlib.util.find_spec("playwright"):
        raise HTTPException(503,"Optional Chromium and Playwright required.")
    try:canonical,host,path=_scope(payload.url)
    except ValueError as exc:raise HTTPException(422,str(exc)) from None
    now=time.monotonic()
    with _LOCK:
        if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
        for key in list(_PENDING):
            if _PENDING[key][2]<=now:_PENDING.pop(key)
        if len(_PENDING)>=32:raise HTTPException(429,"Too many pending rendered document approvals.")
        token=secrets.token_urlsafe(32);_PENDING[token]=(app,canonical,now+90)
    return {"url":canonical,"host":host,"path":path,"method":"GET","mode":"pinned_external_document_snapshot",
        "approval_token":token,"expires_seconds":90,"network_used":False,
        "scope":"one pinned public HTTPS HTML GET; isolated offline Chromium render; no subresources, scripts, sign-in, forms, redirects or external browser requests"}


@router.post("/render")
def render(payload:ReadRequest,request:Request):
    app=request.app
    with _LOCK:
        if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
        pending=_PENDING.pop(payload.approval_token,None)
        if not pending or pending[0] is not app or pending[1]!=payload.url or pending[2]<=time.monotonic():
            raise HTTPException(403,"Missing, expired or mismatched rendered document approval.")
        if any(not r.done.is_set() or not r.cleanup_verified for r in _ACTIVE.values()):
            raise HTTPException(409,"Another approved public render must close first.")
        run=Running();_ACTIVE[app]=run
    try:
        return _execute(app,run,payload.url)
    except (ValueError,OSError,RuntimeError):
        _check(app,run)
        raise HTTPException(502,"Approved external document could not be safely fetched, rendered or verified.") from None
    finally:
        with _LOCK:
            if run.cleanup_verified and _ACTIVE.get(app) is run:_ACTIVE.pop(app,None)
