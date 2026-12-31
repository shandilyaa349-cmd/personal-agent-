"""Tamper-evident local audit chain. No request payload, bearer, raw URLs or response content.

An owner holding the workspace key can forge the chain. Keep a detached
checkpoint to detect database truncation/rollback; this is not external anchoring.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import sqlite3
from datetime import datetime,timezone
from fastapi import Depends,Query
from pydantic import BaseModel,ConfigDict,Field

ZERO="0"*64
MAX_RECORDS=100000
ROUTE_RE=re.compile(r"/api/[A-Za-z0-9_/{}/-]{1,180}\Z")
KIND_RE=re.compile(r"[a-zA-Z0-9_-]{1,80}\Z")
HEX_RE=re.compile(r"[a-f0-9]{64}\Z")
ID_RE=re.compile(r"[a-f0-9]{32}\Z")
METHODS={"POST","PUT","DELETE","PATCH"}

class AuditError(RuntimeError):pass

def _stamp():return datetime.now(timezone.utc).isoformat()

def _sign(key,domain,data):
    value=json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(key,b"personal-agent-audit-v2\0"+domain+b"\0"+value,hashlib.sha256).hexdigest()

def _head_sig(key,count,tag,legacy):
    return _sign(key,b"head",[count,tag,legacy])

def _record_sig(key,seq,kind,operation,status,event_id,event_digest,stamp,prev):
    return _sign(key,b"record",[seq,kind,operation,status,event_id,event_digest,stamp,prev])

def _event_digest(event_id,kind,cipher,stamp):
    if isinstance(cipher,str):cipher=cipher.encode()
    return hashlib.sha256(json.dumps([event_id,kind,hashlib.sha256(bytes(cipher)).hexdigest(),stamp],
                                     ensure_ascii=True,separators=(",",":")).encode()).hexdigest()

def _tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('audit_journal','audit_journal_head')")}

def initialize(c,key):
    existing=_tables(c)
    if existing:
        # A partial/missing authenticated head is a fault, not a reason to silently re-seal history.
        return
    c.execute("""CREATE TABLE audit_journal(seq INTEGER PRIMARY KEY,kind TEXT NOT NULL,operation TEXT NOT NULL,
        status INTEGER,event_id TEXT UNIQUE,event_digest TEXT,created_at TEXT NOT NULL,previous_tag TEXT NOT NULL,tag TEXT NOT NULL)""")
    c.execute("""CREATE TABLE audit_journal_head(id INTEGER PRIMARY KEY CHECK(id=1),record_count INTEGER NOT NULL,
        head_tag TEXT NOT NULL,legacy_events INTEGER NOT NULL,signature TEXT NOT NULL)""")
    legacy=c.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    if legacy>MAX_RECORDS:
        # Decline unbounded migration; verification remains unavailable.
        return
    c.execute("INSERT INTO audit_journal_head VALUES(1,0,?,?,?)",(ZERO,legacy,_head_sig(key,0,ZERO,legacy)))
    for r in c.execute("SELECT id,kind,message,created_at FROM events ORDER BY rowid").fetchall():
        _append(c,key,"legacy_event",r[1],None,r[0],_event_digest(*r),r[3])

def _head(c,key):
    if _tables(c)!={"audit_journal","audit_journal_head"}:raise AuditError("Audit ledger incomplete")
    row=c.execute("SELECT record_count,head_tag,legacy_events,signature FROM audit_journal_head WHERE id=1").fetchone()
    if row is None:raise AuditError("Audit head missing")
    count,tag,legacy,sig=row
    if (type(count)is not int or type(legacy)is not int or not 0<=count<=MAX_RECORDS or not 0<=legacy<=MAX_RECORDS
       or not isinstance(tag,str) or not HEX_RE.fullmatch(tag) or not isinstance(sig,str)
       or not hmac.compare_digest(_head_sig(key,count,tag,legacy),sig)):
        raise AuditError("Audit head authentication failed")
    last=c.execute("SELECT seq,tag FROM audit_journal ORDER BY seq DESC LIMIT 1").fetchone()
    if (last is None and (count!=0 or tag!=ZERO)) or (last is not None and (last[0],last[1])!=(count,tag)):
        raise AuditError("Audit head/tail mismatch")
    return count,tag,legacy

def _append(c,key,kind,operation,status,event_id,event_digest,stamp):
    count,prev,legacy=_head(c,key)
    if count>=MAX_RECORDS:raise AuditError("Audit capacity reached")
    seq=count+1
    tag=_record_sig(key,seq,kind,operation,status,event_id,event_digest,stamp,prev)
    c.execute("INSERT INTO audit_journal VALUES(?,?,?,?,?,?,?,?,?)",
        (seq,kind,operation,status,event_id,event_digest,stamp,prev,tag))
    c.execute("UPDATE audit_journal_head SET record_count=?,head_tag=?,signature=? WHERE id=1",
              (seq,tag,_head_sig(key,seq,tag,legacy)))

def append_event(c,engine,event_id,kind,cipher,stamp):
    # Preserve the real event and safety operation if audit storage is corrupt.
    # A missing record is observable as an invalid chain; no history is repaired silently.
    c.execute("SAVEPOINT audit_append")
    try:
        if not KIND_RE.fullmatch(kind) or not ID_RE.fullmatch(event_id):raise AuditError("Unexpected event metadata")
        _append(c,engine.key_material,"event",kind,None,event_id,_event_digest(event_id,kind,cipher,stamp),stamp)
    except (sqlite3.Error,AuditError,TypeError,ValueError):
        c.execute("ROLLBACK TO audit_append");c.execute("RELEASE audit_append")
        engine.audit_faults=getattr(engine,"audit_faults",0)+1
    else:c.execute("RELEASE audit_append")

def append_http(engine,method,route,status):
    if method not in METHODS or not isinstance(route,str) or not ROUTE_RE.fullmatch(route):return
    if type(status)is not int or not 100<=status<=599:return
    try:
        with engine.tx() as c:
            _append(c,engine.key_material,"owner_http",method+" "+route,status,None,None,_stamp())
    except (sqlite3.Error,AuditError,TypeError,ValueError,RuntimeError):
        engine.audit_faults=getattr(engine,"audit_faults",0)+1

def validate(c,key):
    count,head,legacy=_head(c,key)
    if legacy>count:raise AuditError("Audit legacy count mismatch")
    records=c.execute("SELECT * FROM audit_journal ORDER BY seq LIMIT ?",(MAX_RECORDS+1,)).fetchall()
    if len(records)!=count:raise AuditError("Audit record count mismatch")
    events=iter(c.execute("SELECT id,kind,message,created_at FROM events ORDER BY rowid"))
    prev=ZERO
    for number,r in enumerate(records,1):
        seq,kind,operation,status,event_id,digest,stamp,previous,tag=r
        if (seq!=number or previous!=prev or not isinstance(tag,str)
           or not hmac.compare_digest(_record_sig(key,*r[:-1]),tag)):
            raise AuditError("Audit chain authentication failed")
        if kind in {"event","legacy_event"}:
            actual=next(events,None)
            if (actual is None or status is not None or actual[0]!=event_id or actual[1]!=operation or
                actual[3]!=stamp or _event_digest(*actual)!=digest or
                kind!=("legacy_event" if number<=legacy else "event")):
                raise AuditError("Audit event identity or ciphertext mismatch")
        elif kind=="owner_http":
            parts=operation.split(" ",1)
            if (number<=legacy or len(parts)!=2 or parts[0] not in METHODS or not ROUTE_RE.fullmatch(parts[1]) or
                type(status)is not int or not 100<=status<=599 or event_id is not None or digest is not None):
                raise AuditError("Audit HTTP metadata invalid")
        else:raise AuditError("Unknown audit record kind")
        prev=tag
    if next(events,None) is not None or prev!=head:raise AuditError("Audit event coverage or head mismatch")
    return count,head,legacy

def checkpoint(key,count,tag):
    value={"version":1,"record_count":count,"head_tag":tag}
    return {**value,"signature":_sign(key,b"checkpoint",value)}

class Checkpoint(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    version:int=Field(ge=1,le=1)
    record_count:int=Field(ge=0,le=MAX_RECORDS)
    head_tag:str=Field(pattern=r"^[a-f0-9]{64}$")
    signature:str=Field(pattern=r"^[a-f0-9]{64}$")

class JournalMiddleware:
    """Only successful owner authentication can mark a request for the ledger."""
    def __init__(self,app,engine):self.app=app;self.engine=engine
    async def __call__(self,scope,receive,send):
        if scope.get("type")!="http" or scope.get("method") not in METHODS:
            return await self.app(scope,receive,send)
        status=500
        async def capture(message):
            nonlocal status
            if message["type"]=="http.response.start":status=message["status"]
            await send(message)
        try:await self.app(scope,receive,capture)
        finally:
            if scope.get("state",{}).get("audit_owner") is True:
                route=getattr(scope.get("route"),"path",None)
                # Fixed framework route template, never requested path or query.
                import asyncio
                await asyncio.to_thread(append_http,self.engine,scope["method"],route,status)

def install_journal(app,engine,auth):
    app.add_middleware(JournalMiddleware,engine=engine)
    @app.get("/api/audit/journal",dependencies=[Depends(auth)])
    def inspect(limit:int=Query(default=25,ge=1,le=100)):
        try:
            with engine.tx() as c:
                count,tag,legacy=validate(c,engine.key_material)
                rows=c.execute("SELECT seq,kind,operation,status,created_at,tag FROM audit_journal ORDER BY seq DESC LIMIT ?",(limit,)).fetchall()
                errors=getattr(engine,"audit_faults",0)
                return {"valid":errors==0,"record_count":count,"legacy_events":legacy,
                        "process_audit_faults":errors,"checkpoint":checkpoint(engine.key_material,count,tag) if errors==0 else None,
                        "recent":[dict(row) for row in rows],
                        "scope":"Local authenticated chain; HTTP status records outcomes, not external side effects. Detached checkpoint detects rollback."}
        except (AuditError,sqlite3.Error,ValueError,TypeError,AttributeError):
            return {"valid":False,"checkpoint":None,"recent":[],"process_audit_faults":getattr(engine,"audit_faults",0),
                    "scope":"Audit integrity unavailable; emergency STOP remains available."}

    @app.post("/api/audit/journal/verify",dependencies=[Depends(auth)])
    def verify(old:Checkpoint):
        value=old.model_dump();sig=value.pop("signature")
        if not hmac.compare_digest(_sign(engine.key_material,b"checkpoint",value),sig):
            return {"valid":False,"extends_checkpoint":False,"reason":"Checkpoint signature invalid under this workspace key"}
        try:
            with engine.tx() as c:
                count,_,_=validate(c,engine.key_material)
                tag=ZERO
                if old.record_count:
                    row=c.execute("SELECT tag FROM audit_journal WHERE seq=?",(old.record_count,)).fetchone()
                    tag=row[0] if row else None
                ok=old.record_count<=count and tag==old.head_tag and not getattr(engine,"audit_faults",0)
                return {"valid":bool(ok),"extends_checkpoint":bool(ok),"record_count":count,
                        "reason":"Current chain contains exact prior checkpoint" if ok else "Checkpoint absent, rollback or integrity fault"}
        except (AuditError,sqlite3.Error,ValueError,TypeError,AttributeError):
            return {"valid":False,"extends_checkpoint":False,"reason":"Current journal integrity failed"}
