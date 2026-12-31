"""Native scoped malware-scan and owner-reviewed local transfer.
No arbitrary path or public upload destination. Windows Defender must actually
return a clean result; an unavailable/inconclusive scanner is never a pass.
"""
from __future__ import annotations
import base64
from datetime import datetime,timezone
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
from threading import Lock,Thread
import time
import uuid
from fastapi import APIRouter,HTTPException,Request
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field
from .scoped_files import (_native,_pinned,_handle,_read,_info,READ,SHARE_R,_safe_content,_component)
MAX_SCAN_BYTES=262144
MAX_UPLOAD_BYTES=65536
router=APIRouter()
class Exact(BaseModel):
    model_config=ConfigDict(extra="forbid")
    artifact_id:str=Field(pattern=r"^[a-f0-9]{32}$")
class Approved(Exact):
    approval_token:str=Field(min_length=32,max_length=100)
class Upload(BaseModel):
    model_config=ConfigDict(extra="forbid")
    filename:str=Field(min_length=5,max_length=80)
    content_base64:str=Field(min_length=4,max_length=87384)
class ConfirmUpload(Upload):
    approval_token:str=Field(min_length=32,max_length=100)
def digest(raw):return hashlib.sha256(raw).hexdigest()
def scanner_path():
    if os.name!="nt":raise RuntimeError("Native Windows scan unavailable")
    path=Path(r"C:\Program Files\Windows Defender\MpCmdRun.exe")
    if not path.is_file() or path.is_symlink():raise RuntimeError("Native Windows scanner unavailable")
    return path
def scan_exact(raw,kind,should_stop):
    if type(raw) is not bytes or not 1<=len(raw)<=MAX_SCAN_BYTES or kind not in ("pdf","text"):
        raise ValueError("Scan requires bounded PDF or text bytes")
    executable=scanner_path();k=_native();started=time.monotonic()
    # No source filename, arbitrary paths, credentials, child shell, or remediation.
    with tempfile.TemporaryDirectory(prefix="paos-exact-scan-") as d:
        stage=Path(d).resolve(strict=True)
        with _pinned(k,stage) as (folder,_):
            path=folder/("sample.pdf" if kind=="pdf" else "sample.txt")
            with path.open("xb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
            with _handle(k,path,READ,SHARE_R) as (h,i):
                if _read(k,h,i)!=raw:raise RuntimeError("Scanner input readback mismatch")
                if should_stop():raise HTTPException(423,"Emergency STOP active")
                env={key:value for key,value in os.environ.items() if key.casefold() in {"systemroot","windir","systemdrive","temp","tmp","programdata","programfiles"}}
                proc=subprocess.Popen([str(executable),"-Scan","-ScanType","3","-File",str(path),"-DisableRemediation"],shell=False,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                try:
                    while True:
                        if should_stop():raise HTTPException(423,"Emergency STOP active")
                        if time.monotonic()-started>30:raise RuntimeError("Native scanner timed out")
                        try:out,_=proc.communicate(timeout=.2);break
                        except subprocess.TimeoutExpired:continue
                    if len(out)>16384:raise RuntimeError("Native scan output exceeds bound")
                    # English clean receipt only: other locales and unclear results fail closed.
                    text=out.decode("utf-8",errors="replace").casefold()
                    if proc.returncode!=0 or "scan finished" not in text or "found no threats" not in text:
                        raise RuntimeError("Scanner did not confirm an exact completed clean scan")
                    if not k.SetFilePointerEx(h,0,None,0) or _read(k,h,_info(k,h))!=raw:raise RuntimeError("Post-scan bytes changed")
                    if should_stop():raise HTTPException(423,"Emergency STOP active")
                    return {"engine":"Microsoft Defender MpCmdRun","scanner_pid":proc.pid,"scanner_exit_code":proc.returncode,
                            "status":"no_threats_reported","sha256":digest(raw),"size_bytes":len(raw),
                            "scanned_at_utc":datetime.now(timezone.utc).isoformat(),"actual_scan":True,
                            "scan_scope":"exact disposable file bytes","security_guarantee":False}
                finally:
                    if proc.poll() is None:
                        proc.kill();proc.wait(timeout=3)
def _record(app,ident):
    with app.state.engine.tx() as db:
        ext._ensure(db);row=db.execute("SELECT "+ext._FIELDS+" FROM external_downloads WHERE id=?",(ident,)).fetchone()
    if row is None:raise HTTPException(404,"Unknown external file")
    try:report=ext.verify_external_record(*row)
    except (ValueError,TypeError):raise HTTPException(409,"External artifact integrity failed") from None
    if report["size_bytes"]>MAX_SCAN_BYTES:raise HTTPException(422,"File exceeds native scan bound")
    return report,row["content"]
@router.post("/scan-preview")
def preview(payload:Exact,request:Request):
    app=request.app;report,_=_record(app,payload.artifact_id)
    return {"artifact_id":payload.artifact_id,"sha256":report["sha256"],"size_bytes":report["size_bytes"],
            "scope":"exact native Defender custom scan; no open, render or execution",
            "approval_token":ext._issue(app,("scan",payload.artifact_id,report["sha256"])),"expires_seconds":90,"executed":False}
@router.post("/scan-approve")
def approve(payload:Approved,request:Request):
    app=request.app;report,raw=_record(app,payload.artifact_id)
    run=ext._consume(app,("scan",payload.artifact_id,report["sha256"]),payload.approval_token)
    try:
        result=scan_exact(raw,report["kind"],lambda:ext._cancelled(app,run))
        ext._check(app,run)
        return {**result,"artifact_id":payload.artifact_id,"download_token":ext._issue(app,("scanned_download",payload.artifact_id,report["sha256"])),
                "download_expires_seconds":90,"untrusted_external":True,"download_only":True}
    except (OSError,RuntimeError,ValueError):
        ext._check(app,run);raise HTTPException(503,"Scanner unavailable, inconclusive or refused; no scanned-download approval issued") from None
    finally:ext._finish(app,run)
@router.post("/scanned-download")
def download_scanned(payload:Approved,request:Request):
    app=request.app;report,raw=_record(app,payload.artifact_id)
    run=ext._consume(app,("scanned_download",payload.artifact_id,report["sha256"]),payload.approval_token)
    try:
        ext._check(app,run)
        return Response(raw,media_type="application/octet-stream",headers={"Content-Disposition":"attachment; filename="+report["filename"],
              "X-Content-Type-Options":"nosniff","Content-Security-Policy":"default-src 'none'; sandbox","Cache-Control":"no-store",
              "X-External-SHA256":report["sha256"],"X-Native-Scan":"no-threats-reported"})
    finally:ext._finish(app,run)
def _upload_validation(payload):
    name=payload.filename
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,74}\.txt",name,re.IGNORECASE):raise ValueError("Use bounded simple TXT filename")
    _component(name)
    try:raw=base64.b64decode(payload.content_base64,validate=True)
    except ValueError:raise ValueError("Invalid base64")
    if not 1<=len(raw)<=MAX_UPLOAD_BYTES:raise ValueError("Upload size refused")
    _safe_content(raw);ext._content_kind("text","text/plain",raw)
    return name,raw,digest(raw)
@router.post("/owned-upload-preview")
def upload_preview(payload:Upload,request:Request):
    try:name,raw,sha=_upload_validation(payload)
    except ValueError as exc:raise HTTPException(422,str(exc)) from None
    return {"filename":name,"size_bytes":len(raw),"sha256":sha,"scope":"exact owner-selected TXT, native scan then one actual multipart POST to an owned loopback receiver; no external upload",
            "approval_token":ext._issue(request.app,("owned_transfer",name,sha)),"expires_seconds":90,"executed":False}
def _loopback_transfer(app,run,name,raw):
    auth=secrets.token_urlsafe(32);boundary="paos-"+secrets.token_hex(16)
    before=("--"+boundary+"\r\nContent-Disposition: form-data; name=\"file\"; filename=\""+name+"\"\r\nContent-Type: text/plain\r\n\r\n").encode()
    after=("\r\n--"+boundary+"--\r\n").encode()
    body=before+raw+after;media="multipart/form-data; boundary="+boundary;receipts=[];guard=Lock()
    class Receiver(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if (self.path!="/owned-upload" or not secrets.compare_digest(self.headers.get("X-Transfer-Auth",""),auth)
                or self.headers.get("Content-Type")!=media or self.headers.get("Content-Length")!=str(len(body)) or ext._cancelled(app,run)):
                self.send_response(403);self.end_headers();return
            self.connection.settimeout(2)
            try:actual=self.rfile.read(len(body))
            except OSError:self.send_response(400);self.end_headers();return
            with guard:
                if actual!=body or receipts or ext._cancelled(app,run):
                    self.send_response(403);self.end_headers();return
                contents=actual[len(before):-len(after)]
                result={"filename":name,"size_bytes":len(contents),"sha256":digest(contents),"receipt_id":uuid.uuid4().hex}
                receipts.append(result)
            encoded=json.dumps(result).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(encoded)));self.end_headers();self.wfile.write(encoded)
    server=ThreadingHTTPServer(("127.0.0.1",0),Receiver)
    thread=Thread(target=server.serve_forever,kwargs={"poll_interval":.05},daemon=True)
    run.cleanup_verified=False;thread.start()
    try:
        ext._check(app,run)
        conn=http.client.HTTPConnection("127.0.0.1",server.server_port,timeout=3)
        try:
            conn.request("POST","/owned-upload",body,{"Content-Type":media,"X-Transfer-Auth":auth})
            response=conn.getresponse();result=json.loads(response.read(4096))
            if response.status!=200 or receipts!=[result] or result["sha256"]!=digest(raw):raise RuntimeError("Transfer receipt mismatch")
        finally:conn.close()
        ext._check(app,run)
        return result
    finally:
        server.shutdown();server.server_close();thread.join(timeout=2);run.cleanup_verified=not thread.is_alive()
@router.post("/owned-upload-approve")
def upload_approve(payload:ConfirmUpload,request:Request):
    try:name,raw,sha=_upload_validation(payload)
    except ValueError as exc:raise HTTPException(422,str(exc)) from None
    app=request.app;run=ext._consume(app,("owned_transfer",name,sha),payload.approval_token)
    try:
        result=scan_exact(raw,"text",lambda:ext._cancelled(app,run))
        receipt=_loopback_transfer(app,run,name,raw)
        if not run.cleanup_verified:raise RuntimeError("Transfer cleanup unconfirmed")
        return {**receipt,"scan":result,"actual_http_post":True,"destination":"owned_ephemeral_loopback","external_upload":False,"receiver_closed":True,"stored":False}
    except (OSError,ValueError,RuntimeError):
        ext._check(app,run);raise HTTPException(503,"Approved scan/transfer could not complete safely") from None
    finally:ext._finish(app,run)

# Import after route declarations so either module can be imported first.
from . import external_downloads as ext
