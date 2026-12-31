"""Explicit opt-in TLS-only localhost phone listener, independent of owner API."""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import ssl
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
import uvicorn

from .phone_store import PhoneStore, ENDPOINT
from .security_headers import PrivateAPIHeaders

PORT = 18787
MAX_BODY = 4096
BODY_TIMEOUT = 3
PATHS = {"/api/phone/pair", "/api/phone/challenge", "/api/phone/execute", "/api/phone/sync/challenge", "/api/phone/sync/execute", "/api/phone/task/challenge", "/api/phone/task/execute",
         "/api/phone/task/status/challenge", "/api/phone/task/status/execute", "/api/phone/chat/challenge", "/api/phone/chat/execute"}


class LocalTLSBoundary:
    def __init__(self, app, host_header, active):
        self.app, self.host_header, self.active = app, host_header, active

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            return
        async def reject(status, detail, *, close=False):
            # Uvicorn may close a partial TLS upload immediately after headers;
            # send an intentionally empty rejection for incomplete request bodies.
            # Header-only policy denials retain the ordinary complete JSON reply.
            response=Response(status_code=status,headers={"Connection":"close"}) if close else JSONResponse(
                status_code=status,content={"detail":detail})
            await response(scope,receive,send)
        pairs=scope.get("headers",[])
        headers=dict(pairs)
        if (scope.get("scheme")!="https" or (scope.get("client") or ("",0))[0]!="127.0.0.1" or
            headers.get(b"host")!=self.host_header or sum(k==b"host" for k,v in pairs)!=1 or
            any(h in headers for h in (b"authorization",b"cookie",b"origin",b"forwarded",b"x-forwarded-for",
                                       b"x-forwarded-host",b"x-forwarded-proto",b"transfer-encoding"))):
            await reject(403,"Private TLS bridge only")
            return
        if scope.get("path") not in PATHS or scope.get("method")!="POST":
            await reject(404,"Phone endpoint unavailable")
            return
        if not self.active():
            await reject(503,"Phone bridge unavailable")
            return
        length=headers.get(b"content-length",b"")
        if (not length.isdigit() or len(length)>4 or not 1<=int(length)<=MAX_BODY or
                sum(k==b"content-length" for k,v in pairs)!=1):
            await reject(413,"Invalid request size")
            return
        if headers.get(b"content-type",b"").split(b";",1)[0].strip()!=b"application/json":
            await reject(415,"JSON required")
            return
        if headers.get(b"content-encoding",b"identity").lower()!=b"identity":
            await reject(415,"Encoded request bodies unsupported")
            return
        # Read the entire tiny body within one absolute deadline. Do not let
        # a partial/slow request hold a request slot or reach an auth handler.
        expected=int(length)
        body=bytearray()
        deadline=time.monotonic()+BODY_TIMEOUT
        while True:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                await reject(408,"Phone request body timed out",close=True)
                return
            try:
                packet=await asyncio.wait_for(receive(),timeout=remaining)
            except asyncio.TimeoutError:
                await reject(408,"Phone request body timed out",close=True)
                return
            if packet.get("type")=="http.disconnect":
                return
            if packet.get("type")!="http.request":
                await reject(400,"Invalid phone request body",close=True)
                return
            chunk=packet.get("body",b"")
            if len(body)+len(chunk)>expected or len(body)+len(chunk)>MAX_BODY:
                await reject(413,"Invalid request size",close=True)
                return
            body.extend(chunk)
            if not packet.get("more_body",False):
                break
        if len(body)!=expected:
            await reject(400,"Invalid phone request length",close=True)
            return
        delivered=False
        async def bounded_receive():
            nonlocal delivered
            if delivered:
                return {"type":"http.disconnect"}
            delivered=True
            return {"type":"http.request","body":bytes(body),"more_body":False}
        await self.app(scope,bounded_receive,send)


class Offer(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    label:str=Field(min_length=1,max_length=80)
    public_key:str=Field(min_length=122,max_length=122,pattern=r"^[A-Za-z0-9_-]+$")
    fingerprint:str=Field(pattern=r"^[0-9a-f]{64}$")
    scopes:list[str]=Field(min_length=1,max_length=5)
    confirm:StrictBool
    memory_text:str|None=Field(default=None,min_length=1,max_length=500)


class Proof(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    offer_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    signature:str=Field(min_length=11,max_length=96,pattern=r"^[A-Za-z0-9_-]+$")


class Challenge(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    device_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    operation:str=Field(min_length=1,max_length=92)


class Execution(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    device_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    challenge_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    signature:str=Field(min_length=11,max_length=96,pattern=r"^[A-Za-z0-9_-]+$")


class TaskStatusChallenge(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    device_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    scope:str=Field(pattern=r"^memory\.submit:[0-9a-f]{64}$")


class TaskChallenge(TaskStatusChallenge):
    text:str=Field(min_length=1,max_length=500)


class TaskExecution(Execution):
    text:str=Field(min_length=1,max_length=500)


class ChatChallenge(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    device_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    scope:str=Field(pattern=r"^chat\.submit:[0-9a-f]{32}$")
    request_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    text:str=Field(min_length=1,max_length=500)

class SyncRead(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    operation:str=Field(min_length=1,max_length=92)
    cursor:str|None=Field(pattern=r"^[0-9a-f]{64}$")


class SyncChallenge(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    device_id:str=Field(pattern=r"^[0-9a-f]{32}$")
    reads:list[SyncRead]=Field(min_length=1,max_length=5)


def generate_identity():
    key=ec.generate_private_key(ec.SECP256R1())
    now=dt.datetime.now(dt.timezone.utc)
    expiry=now+dt.timedelta(hours=24)
    name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,"Personal Agent USB Loopback")])
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(minutes=5))
        .not_valid_after(expiry)
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),critical=False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True,content_commitment=False,key_encipherment=False,
          data_encipherment=False,key_agreement=False,key_cert_sign=False,crl_sign=False,
          encipher_only=False,decipher_only=False),critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),critical=False)
        .sign(key,hashes.SHA256()))
    return key,cert,expiry


class PhoneBridge:
    """One lifetime, no ADB/network/firewall changes; the fixed TLS socket is local."""
    def __init__(self, engine, sessions, *, test_port=None):
        self.engine=engine
        self.sessions=sessions
        self.port=PORT if test_port is None else test_port
        self.key,self.cert,self.expiry=generate_identity()
        self.pin=hashlib.sha256(self.cert.public_bytes(serialization.Encoding.DER)).hexdigest()
        self.cert_pem=self.cert.public_bytes(serialization.Encoding.PEM)
        self.store=None
        self.thread=None
        self.server=None
        self.socket=None
        self.ready=False
        self.failed=False

    def active(self):
        return bool(self.ready and self.thread and self.thread.is_alive() and
                    dt.datetime.now(dt.timezone.utc)<self.expiry)

    def status(self):
        return {"enabled":True,"active":self.active(),"endpoint":ENDPOINT if self.active() else None,
                "certificate_sha256":self.pin if self.active() else None,
                "transport":"usb-private-loopback-tls" if self.active() else "disabled",
                "requires_fresh_pairing":True}

    def _api(self,port):
        app=FastAPI(title="Private phone bridge",openapi_url=None,docs_url=None,redoc_url=None)
        app.add_middleware(LocalTLSBoundary,host_header=f"127.0.0.1:{port}".encode("ascii"),active=self.active)
        app.add_middleware(PrivateAPIHeaders,max_body=None)
        @app.exception_handler(RequestValidationError)
        async def invalid(request,error):
            return JSONResponse(status_code=400,content={"detail":"Invalid phone request"})

        @app.post("/api/phone/pair")
        def pair(req:Proof): return self.store.pair(req.offer_id,req.signature)

        @app.post("/api/phone/challenge")
        def challenge(req:Challenge): return self.store.challenge(req.device_id,req.operation)

        @app.post("/api/phone/execute")
        def execute(req:Execution): return self.store.execute(req.device_id,req.challenge_id,req.signature)

        @app.post("/api/phone/sync/challenge")
        def sync_challenge(req:SyncChallenge):
            return self.store.sync_challenge(req.device_id,[read.model_dump() for read in req.reads])

        @app.post("/api/phone/sync/execute")
        def sync_execute(req:Execution):
            return self.store.sync_execute(req.device_id,req.challenge_id,req.signature)
        @app.post("/api/phone/task/challenge")
        def task_challenge(req:TaskChallenge): return self.store.task_challenge(req.device_id,req.scope,req.text)

        @app.post("/api/phone/task/execute")
        def task_execute(req:TaskExecution): return self.store.task_execute(req.device_id,req.challenge_id,req.signature,req.text)

        @app.post("/api/phone/task/status/challenge")
        def task_status_challenge(req:TaskStatusChallenge): return self.store.task_challenge(req.device_id,req.scope,status=True)

        @app.post("/api/phone/task/status/execute")
        def task_status(req:Execution): return self.store.task_status(req.device_id,req.challenge_id,req.signature)
        @app.post("/api/phone/chat/challenge")
        def chat_challenge(req:ChatChallenge): return self.store.chat_challenge(req.device_id,req.scope,req.request_id,req.text)
        @app.post("/api/phone/chat/execute")
        def chat_execute(req:TaskExecution): return self.store.chat_execute(req.device_id,req.challenge_id,req.signature,req.text)
        return app

    def _run(self):
        try:
            self.server.run(sockets=[self.socket])
        except (Exception,SystemExit):
            self.failed=True

    def start(self):
        if self.key is None or self.thread is not None:
            raise RuntimeError("Phone bridge must start once")
        try:
            self.socket=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            self.socket.bind(("127.0.0.1",self.port))
            self.port=self.socket.getsockname()[1]
            # The private key is never stored as plaintext. Load into SSL context
            # first, then remove the encrypted temporary files before listening.
            with tempfile.TemporaryDirectory(prefix="phone-tls-",dir=self.engine.root) as td:
                key_path=Path(td)/"key.pem"
                cert_path=Path(td)/"cert.pem"
                password=secrets.token_urlsafe(48)
                key_path.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,
                                     serialization.PrivateFormat.PKCS8,
                                     serialization.BestAvailableEncryption(password.encode("ascii"))))
                cert_path.write_bytes(self.cert_pem)
                if os.name!="nt":
                    os.chmod(key_path,0o600)
                    os.chmod(cert_path,0o600)
                config=uvicorn.Config(self._api(self.port),host="127.0.0.1",port=self.port,
                      ssl_certfile=str(cert_path),ssl_keyfile=str(key_path),ssl_keyfile_password=password,
                      ssl_version=ssl.PROTOCOL_TLS_SERVER,ssl_ciphers="ECDHE+AESGCM:ECDHE+CHACHA20",
                      log_level="warning",access_log=False,proxy_headers=False,ws="none",
                      timeout_keep_alive=3,limit_concurrency=16,timeout_graceful_shutdown=3)
                config.load()
                config.ssl.minimum_version=ssl.TLSVersion.TLSv1_2
                config.ssl_keyfile_password=None
                self.key=None
            self.socket.listen(16)
            self.store=PhoneStore(self.engine,self.sessions,self.pin)
            self.server=uvicorn.Server(config)
            self.thread=threading.Thread(target=self._run,daemon=True,name="private-phone-tls")
            self.thread.start()
            deadline=time.monotonic()+8
            while not self.server.started:
                if self.failed or not self.thread.is_alive() or time.monotonic()>=deadline:
                    raise RuntimeError("Private TLS bridge could not start")
                time.sleep(.025)
            self.ready=True
        except (Exception,SystemExit) as exc:
            self.stop()
            raise RuntimeError("Private phone bridge could not start; no public fallback") from exc

    def stop(self):
        self.ready=False
        if self.store is not None:self.store.chat.stop()
        self.key=None
        if self.server is not None:
            self.server.should_exit=True
        if self.thread is not None:
            self.thread.join(timeout=5)
            if self.thread.is_alive():
                self.server.force_exit=True
                self.thread.join(timeout=2)
        if self.socket is not None:
            self.socket.close()


def install_phone_owner(app, bridge, owner_auth):
    def owner_local(request:Request):
        if (request.client is None or request.client.host!="127.0.0.1" or
            any(h in request.headers for h in ("forwarded","x-forwarded-for","x-forwarded-host","x-forwarded-proto"))):
            raise HTTPException(403,"Phone owner management is direct loopback only")
    router=APIRouter(prefix="/api/phone-owner",dependencies=[Depends(owner_local),Depends(owner_auth)])

    def store():
        if bridge is None or not bridge.active():
            raise HTTPException(503,"Launch with explicit --phone-bridge to enable private USB transport")
        return bridge.store

    @router.get("/status")
    def status():
        return bridge.status() if bridge is not None else {"enabled":False,"active":False,"endpoint":None,
            "certificate_sha256":None,"transport":"disabled","requires_fresh_pairing":True}

    @router.post("/offers")
    def offer(req:Offer): return store().offer(req.label,req.public_key,req.fingerprint,req.scopes,req.confirm,req.memory_text)

    @router.get("/devices")
    def devices(): return store().devices()

    @router.delete("/devices/{device_id}")
    def revoke(device_id:str): return store().revoke(device_id)

    @router.delete("/offers/{offer_id}")
    def cancel(offer_id:str): return store().cancel_offer(offer_id)

    app.include_router(router)
