
"""Owner-authenticated signed snapshot of existing local activity events.
Detects changes to an exported receipt, not tamper-proof logging at rest.
"""
from __future__ import annotations
import hashlib,hmac,json
from typing import Literal
from fastapi import Depends,Query
from pydantic import BaseModel,ConfigDict,Field
from .engine import now

class EventDigest(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    id:str=Field(pattern=r"^[a-f0-9]{32}$")
    kind:str=Field(min_length=1,max_length=80)
    created_at:str=Field(min_length=1,max_length=80)
    ciphertext_sha256:str=Field(pattern=r"^[a-f0-9]{64}$")
class Snapshot(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    schema_version:Literal["personal-agent-audit-snapshot-v1"]
    exported_at:str=Field(min_length=1,max_length=80)
    event_count:int=Field(ge=0,le=200)
    events:list[EventDigest]=Field(max_length=200)
class Receipt(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    snapshot:Snapshot
    signature:str=Field(pattern=r"^[a-f0-9]{64}$")

def _sign(engine,data):
    body=json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
    return hmac.new(engine.key_material,b"audit-snapshot-v1\0"+body,hashlib.sha256).hexdigest()
def install_audit_snapshot(app,engine,auth):
    @app.get("/api/audit/snapshot",dependencies=[Depends(auth)])
    def snapshot(limit:int=Query(default=100,ge=1,le=200)):
        with engine.tx() as c:
            rows=c.execute("SELECT id,kind,message,created_at FROM events ORDER BY rowid DESC LIMIT ?",(limit,)).fetchall()
        events=[]
        for r in reversed(rows):
            cipher=r["message"].encode() if isinstance(r["message"],str) else bytes(r["message"])
            events.append({"id":r["id"],"kind":r["kind"],"created_at":r["created_at"],"ciphertext_sha256":hashlib.sha256(cipher).hexdigest()})
        data=Snapshot(schema_version="personal-agent-audit-snapshot-v1",exported_at=now(),event_count=len(events),events=[EventDigest(**x) for x in events]).model_dump()
        return {"snapshot":data,"signature":_sign(engine,data)}
    @app.post("/api/audit/verify",dependencies=[Depends(auth)])
    def verify(receipt:Receipt):
        data=receipt.snapshot.model_dump()
        valid=data["event_count"]==len(data["events"]) and hmac.compare_digest(_sign(engine,data),receipt.signature)
        return {"valid":valid,"scope":"Export integrity under this local workspace key only; not proof that database history was untampered before export."}
