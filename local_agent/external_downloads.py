"""Approved pinned public file retrieval; registered external bytes, download-only.

The external registry is separate from app-generated artifacts and is never
automatically rendered, executed, indexed, or uploaded. A distinct upload
fixture transfers only built-in synthetic bytes to an ephemeral local receiver.
"""
from __future__ import annotations
import hashlib
import http.client
import json
import re
import secrets
import time
import uuid
from dataclasses import dataclass,field
from datetime import datetime,timezone
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Event,Lock,Thread
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from .browser_navigation import ScopeRequest,ReadRequest,_scope
from .research import fetch_public_file,MAX_BYTES,_ResearchStopped

router=APIRouter(prefix="/external-file")
_LOCK=Lock()
_PENDING={}
_ACTIVE={}
_ID=re.compile(r"[0-9a-f]{32}\Z")
_MAX_RECORDS=16
_FIELDS="id,url,kind,mime,size,sha256,content,created_at"
_FIXTURE_NAME="synthetic-upload.txt"
_FIXTURE_BYTES=b"Personal Agent owned synthetic file upload fixture.\nNo user or external file bytes.\n"
_FIXTURE_SHA=hashlib.sha256(_FIXTURE_BYTES).hexdigest()

@dataclass
class Running:
    stop:Event=field(default_factory=Event)
    done:Event=field(default_factory=Event)
    cleanup_verified:bool=True

class Empty(BaseModel):
    model_config=ConfigDict(extra="forbid")

class UploadApproval(Empty):
    approval_token:str=Field(min_length=32,max_length=100)

def _scope_file(url):
    canonical,_,path=_scope(url)
    if path.lower().endswith(".pdf"):return canonical,"pdf","application/pdf"
    if path.lower().endswith(".txt"):return canonical,"text","text/plain"
    raise ValueError("Only explicitly approved .pdf or .txt public paths are supported")

def _content_kind(kind,mime,body):
    if not isinstance(body,bytes) or not 1<=len(body)<=MAX_BYTES:raise ValueError("External file size invalid")
    if kind=="pdf" and mime=="application/pdf":
        # Signature and EOF marker checks only. This is NOT a safe or validated PDF parser.
        if not re.match(rb"%PDF-(?:1\.[0-7]|2\.0)\r?\n",body) or not body.rstrip().endswith(b"%%EOF"):
            raise ValueError("External PDF signature or ending invalid")
    elif kind=="text" and mime=="text/plain":
        if body.startswith((b"%PDF-",b"MZ",b"PK\x03\x04",b"\x7fELF")):raise ValueError("External text has unsupported binary signature")
        text=body.decode("utf-8")
        if not text.strip() or any(not ch.isprintable() and ch not in "\t\n\r\f" for ch in text):
            raise ValueError("External text contains unsupported controls")
    else:raise ValueError("External file media kind mismatch")

def verify_external_record(ident,url,kind,mime,size,sha256,content,created_at):
    if not isinstance(ident,str) or not _ID.fullmatch(ident):raise ValueError("Invalid external artifact ID")
    if not isinstance(url,str) or _scope_file(url)!=(url,kind,mime):raise ValueError("External artifact scope mismatch")
    _content_kind(kind,mime,content)
    if type(size) is not int or size!=len(content) or not isinstance(sha256,str) or hashlib.sha256(content).hexdigest()!=sha256:
        raise ValueError("External artifact digest mismatch")
    if not isinstance(created_at,str) or len(created_at)>40 or datetime.fromisoformat(created_at).tzinfo!=timezone.utc:
        raise ValueError("External artifact timestamp invalid")
    return {"artifact_id":ident,"source_url":url,"kind":kind,"source_mime":mime,"size_bytes":size,"sha256":sha256,
        "created_at_utc":created_at,"filename":"external-"+ident[:12]+(".pdf" if kind=="pdf" else ".txt"),
        "download_url":"/api/browser-lab/external-file/"+ident+"/download","untrusted_external":True,
        "generated_artifact":False,"download_only":True,"rendered":False,"safety_scanned":False}

def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS external_downloads(
        id TEXT PRIMARY KEY,url TEXT NOT NULL,kind TEXT NOT NULL,mime TEXT NOT NULL,size INTEGER NOT NULL,
        sha256 TEXT NOT NULL,content BLOB NOT NULL,created_at TEXT NOT NULL)""")

def validate_external_registry(db):
    rows=db.execute("SELECT "+_FIELDS+" FROM external_downloads LIMIT "+str(_MAX_RECORDS+1)).fetchall()
    if len(rows)>_MAX_RECORDS:raise ValueError("External artifact registry exceeds limit")
    return [verify_external_record(*row) for row in rows]

def _stopped(app):return app.state.engine.stopped()
def _cancelled(app,run):return run.stop.is_set() or _stopped(app)
def _check(app,run):
    if _cancelled(app,run):raise HTTPException(423,"Emergency STOP active; file operation cancelled.")

def invalidate_external_files(app):
    with _LOCK:
        for k in list(_PENDING):
            if _PENDING[k][0] is app:_PENDING.pop(k)
        run=_ACTIVE.get(app)
        if run:run.stop.set()
    if run and (not run.done.wait(5) or not run.cleanup_verified):
        raise RuntimeError("External file operation cleanup not confirmed")
    with _LOCK:
        if _ACTIVE.get(app) is run:_ACTIVE.pop(app,None)

def _issue(app,scope):
    with _LOCK:
        if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
        now=time.monotonic()
        for k in list(_PENDING):
            if _PENDING[k][2]<=now:_PENDING.pop(k)
        if len(_PENDING)>=32:raise HTTPException(429,"Too many pending file approvals")
        token=secrets.token_urlsafe(32);_PENDING[token]=(app,scope,now+90)
    return token

def _consume(app,scope,token):
    with _LOCK:
        if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
        grant=_PENDING.pop(token,None)
        if not grant or grant[0] is not app or grant[1]!=scope or grant[2]<=time.monotonic():
            raise HTTPException(403,"Missing, expired or mismatched file approval.")
        if any(not r.done.is_set() or not r.cleanup_verified for r in _ACTIVE.values()):
            raise HTTPException(409,"A file operation must finish cleanup first.")
        run=Running();_ACTIVE[app]=run
        return run

def _finish(app,run):
    run.done.set()
    with _LOCK:
        if run.cleanup_verified and _ACTIVE.get(app) is run:_ACTIVE.pop(app,None)

@router.post("/preview")
def preview(payload:ScopeRequest,request:Request):
    app=request.app
    if _stopped(app):raise HTTPException(423,"Emergency STOP active.")
    try:url,kind,mime=_scope_file(payload.url)
    except ValueError as exc:raise HTTPException(422,str(exc)) from None
    return {"approval_token":_issue(app,("download",url,kind,mime)),"url":url,"kind":kind,"source_mime":mime,
            "expires_seconds":90,"max_bytes":MAX_BYTES,"network_used":False,"download_only":True,
            "untrusted_external":True,"scope":"one pinned HTTPS GET; external PDF/text bytes stored separately; no open, render, execute or upload"}

@router.post("/retrieve")
def retrieve(payload:ReadRequest,request:Request):
    app=request.app
    try:url,kind,mime=_scope_file(payload.url)
    except ValueError:raise HTTPException(422,"Invalid exact public file URL.") from None
    if url!=payload.url:raise HTTPException(403,"Use the exact approved URL.")
    run=_consume(app,("download",url,kind,mime),payload.approval_token)
    try:
        with app.state.engine.tx() as db:
            _ensure(db)
            if db.execute("SELECT COUNT(*) FROM external_downloads").fetchone()[0]>=_MAX_RECORDS:
                raise HTTPException(409,"External artifact registry limit reached.")
        exact,received,body=fetch_public_file(url,mime,should_stop=lambda:_cancelled(app,run))
        if exact!=url or received!=mime:raise ValueError("External response scope mismatch")
        _content_kind(kind,mime,body)
        _check(app,run)
        ident=uuid.uuid4().hex;digest=hashlib.sha256(body).hexdigest()
        now=datetime.now(timezone.utc).isoformat()
        row=(ident,url,kind,mime,len(body),digest,body,now)
        with app.state.engine.tx() as db:
            if app.state.engine._stopped(db) or run.stop.is_set():
                raise HTTPException(423,"Cancelled before external artifact registration.")
            if db.execute("SELECT COUNT(*) FROM external_downloads").fetchone()[0]>=_MAX_RECORDS:
                raise HTTPException(409,"External artifact registry limit reached.")
            db.execute("INSERT INTO external_downloads VALUES (?,?,?,?,?,?,?,?)",row)
            saved=db.execute("SELECT "+_FIELDS+" FROM external_downloads WHERE id=?",(ident,)).fetchone()
            result=verify_external_record(*saved)
        _check(app,run)
        return {**result,"status":"registered_verified_external_download","hash_readback_verified":True,
                "content_kind_checked":True,"external_fetches":1,"credentials_used":False,"redirect_followed":False}
    except _ResearchStopped:
        raise HTTPException(423,"Emergency STOP active; file retrieval cancelled.") from None
    except (ValueError,OSError,RuntimeError):
        _check(app,run)
        raise HTTPException(502,"Approved public file could not be safely retrieved or verified.") from None
    finally:_finish(app,run)

@router.get("/registry")
def registry(request:Request):
    try:
        with request.app.state.engine.tx() as db:_ensure(db);records=validate_external_registry(db)
        return {"external_downloads":records,"max_records":_MAX_RECORDS,"max_bytes_per_file":MAX_BYTES}
    except (ValueError,TypeError):raise HTTPException(409,"External artifact registry integrity failed.") from None

@router.get("/{ident}/download")
def download(ident:str,request:Request):
    if not _ID.fullmatch(ident):raise HTTPException(404,"Unknown external artifact.")
    with request.app.state.engine.tx() as db:
        _ensure(db);row=db.execute("SELECT "+_FIELDS+" FROM external_downloads WHERE id=?",(ident,)).fetchone()
    if row is None:raise HTTPException(404,"Unknown external artifact.")
    try:result=verify_external_record(*row)
    except (ValueError,TypeError):raise HTTPException(409,"External artifact integrity failed.") from None
    return Response(row["content"],media_type="application/octet-stream",headers={
        "Content-Disposition":"attachment; filename="+result["filename"],"X-Content-Type-Options":"nosniff",
        "Content-Security-Policy":"default-src 'none'; sandbox","Cache-Control":"no-store","X-External-SHA256":result["sha256"]})

@router.post("/upload-preview")
def upload_preview(payload:Empty,request:Request):
    return {"approval_token":_issue(request.app,("synthetic_upload",_FIXTURE_SHA)),"expires_seconds":90,
        "filename":_FIXTURE_NAME,"size_bytes":len(_FIXTURE_BYTES),"sha256":_FIXTURE_SHA,
        "scope":"built-in synthetic text only; one actual multipart POST to ephemeral owned loopback receiver",
        "executed":False,"external_network_used":False,"user_files_accessed":False}

def _upload_fixture(app,run):
    _check(app,run)
    auth=secrets.token_urlsafe(32);boundary="paos-"+secrets.token_hex(16)
    body=(("--"+boundary+"\r\nContent-Disposition: form-data; name=\"file\"; filename=\""+_FIXTURE_NAME+"\"\r\n"
        "Content-Type: text/plain\r\n\r\n").encode()+_FIXTURE_BYTES+("\r\n--"+boundary+"--\r\n").encode())
    media="multipart/form-data; boundary="+boundary
    receipt=[];guard=Lock()
    class Receiver(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if (self.path!="/fixture-upload" or not secrets.compare_digest(self.headers.get("X-Fixture-Auth",""),auth)
                or self.headers.get("Content-Type")!=media or self.headers.get("Content-Length")!=str(len(body))
                or _cancelled(app,run)):
                self.send_response(403);self.end_headers();return
            self.connection.settimeout(2)
            try:actual=self.rfile.read(len(body))
            except OSError:self.send_response(400);self.end_headers();return
            with guard:
                if actual!=body or receipt or _cancelled(app,run):
                    self.send_response(403);self.end_headers();return
                # Exact verified multipart bytes contain only the fixed synthetic file.
                start=actual.index(b"\r\n\r\n")+4
                contents=actual[start:-(len(boundary)+8)]
                if contents!=_FIXTURE_BYTES:
                    self.send_response(400);self.end_headers();return
                value={"filename":_FIXTURE_NAME,"size_bytes":len(contents),"sha256":hashlib.sha256(contents).hexdigest(),"receipt_id":uuid.uuid4().hex}
                receipt.append(value)
            encoded=json.dumps(value).encode();self.send_response(200);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(encoded)));self.end_headers();self.wfile.write(encoded)
    server=ThreadingHTTPServer(("127.0.0.1",0),Receiver)
    thread=Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True)
    run.cleanup_verified=False;thread.start()
    try:
        _check(app,run)
        conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
        try:
            conn.request("POST","/fixture-upload",body,{"Content-Type":media,"X-Fixture-Auth":auth})
            response=conn.getresponse();result=json.loads(response.read(4096))
            if response.status!=200 or receipt!=[result] or result["sha256"]!=_FIXTURE_SHA:
                raise RuntimeError("Synthetic upload receipt mismatch")
        finally:conn.close()
        _check(app,run)
        return {**result,"status":"verified_synthetic_upload","actual_http_post":True,"external_network_used":False,
                "user_files_accessed":False,"external_file_uploaded":False}
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2);run.cleanup_verified=not thread.is_alive()

@router.post("/upload-approve")
def upload_approve(payload:UploadApproval,request:Request):
    app=request.app;run=_consume(app,("synthetic_upload",_FIXTURE_SHA),payload.approval_token)
    try:
        result=_upload_fixture(app,run)
        if not run.cleanup_verified:raise RuntimeError("Synthetic upload receiver cleanup unconfirmed")
        return {**result,"receiver_closed":True}
    except (OSError,ValueError,RuntimeError):
        _check(app,run)
        raise HTTPException(502,"Synthetic upload could not be completed safely.") from None
    finally:_finish(app,run)

# Exact native scanner and owner-selected scoped loopback transfer.
from .external_file_scan import router as scan_router
router.include_router(scan_router)
