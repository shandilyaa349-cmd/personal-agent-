"""Owner-reviewed declarative local tool generation, test, registration and exact execution.

The registry never stores or runs arbitrary source code; the only interpreter is a
bounded set of pure text operations. Input/output are not retained; receipts record
counts and SHA-256 digests, never secrets, files, network access or process context.
"""
from __future__ import annotations
import hashlib
import json
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from .engine import now
from .text_policy import safe_text

DRAFT_SCOPE="local:generated_tool.test_and_register"
ENABLE_SCOPE="local:generated_tool.enable"
RUN_SCOPE="local:generated_tool.run"
Operation=Literal["unique_lines","sort_lines","word_count","checklist"]
FIXTURES={
    "unique_lines":("pear\napple\npear", "pear\napple"),
    "sort_lines":("pear\napple\ncherry", "apple\ncherry\npear"),
    "word_count":("one two\nthree four", "4"),
    "checklist":("Review\nVerify", "- [ ] Review\n- [ ] Verify"),
}
class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
class Draft(Strict):
    tool_id:str=Field(pattern=r"^[a-z][a-z0-9_-]{2,39}$")
    operation:Operation
class Approve(Strict):
    approval_id:str=Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirm:StrictBool
class TestAndRegister(Approve):
    draft:Draft
class RunInput(Strict):
    text:str=Field(min_length=1,max_length=1600)
class RunConfirm(Approve,RunInput):
    pass
class Confirm(Strict):
    confirm:StrictBool

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()
def text_digest(text):
    return hashlib.sha256(text.encode()).hexdigest()
def validated_input(text):
    try:
        text=safe_text(text)
        if len(text)>1600 or len(text.splitlines())>60:raise ValueError()
        return text
    except ValueError:
        raise HTTPException(400,"Use bounded non-sensitive text only") from None

def execute(operation,text):
    text=validated_input(text)
    lines=[v.strip() for v in text.splitlines() if v.strip()]
    if operation=="unique_lines":output="\n".join(dict.fromkeys(lines))
    elif operation=="sort_lines":output="\n".join(sorted(lines))
    elif operation=="word_count":output=str(len(text.split()))
    elif operation=="checklist":output="\n".join("- [ ] "+v for v in lines)
    else:raise HTTPException(400,"Unsupported declarative operation")
    if len(output)>2200:raise HTTPException(400,"Output limit exceeded")
    return output

def manifest(draft):
    fixture,expected=FIXTURES[draft.operation]
    return {"schema_version":1,"id":draft.tool_id,"kind":"bounded_declarative_local_tool",
            "operation":draft.operation,"input_schema":{"type":"object","properties":{"text":{"type":"string","maxLength":1600}},"required":["text"],"additionalProperties":False},
            "permissions":{"filesystem":False,"network":False,"shell":False,"credentials":False,"arbitrary_code":False},
            "test":{"input":fixture,"expected":expected},"output_type":"string","output_max_chars":2200}

def install_generated_tools(app,engine,auth,review):
    router=APIRouter(prefix="/api/generated-tools",dependencies=[Depends(auth)])
    with engine.tx() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS generated_tools(id TEXT PRIMARY KEY,manifest BLOB NOT NULL,digest TEXT NOT NULL,enabled INTEGER NOT NULL,state_revision INTEGER NOT NULL,created_at TEXT NOT NULL,test_receipt BLOB NOT NULL,run_count INTEGER NOT NULL,last_receipt BLOB)""")
    def check_epoch(c,epoch):
        if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
            raise HTTPException(409,"Owner review cancelled")
    def get(c,tool_id):
        row=c.execute("SELECT * FROM generated_tools WHERE id=?",(tool_id,)).fetchone()
        if not row:raise HTTPException(404,"Unknown generated tool")
        try:
            m=json.loads(engine.dec(row["manifest"]))
            td=Draft(tool_id=tool_id,operation=m["operation"])
            if m!=manifest(td) or digest(m)!=row["digest"]:raise ValueError()
            t=json.loads(engine.dec(row["test_receipt"]))
            if t["status"]!="actual_fixture_pass" or t["manifest_digest"]!=row["digest"] or t["actual_sha256"]!=text_digest(m["test"]["expected"]):raise ValueError()
            last=json.loads(engine.dec(row["last_receipt"])) if row["last_receipt"] else None
        except Exception:raise HTTPException(409,"Generated tool record integrity failed") from None
        return {"id":tool_id,"manifest":m,"digest":row["digest"],"enabled":bool(row["enabled"]),"state_revision":row["state_revision"],"test_receipt":t,"run_count":row["run_count"],"last_receipt":last}
    def exact(c,tool_id,*,enabled=False):
        row=get(c,tool_id)
        if enabled and not row["enabled"]:raise HTTPException(403,"Generated tool disabled")
        return {"id":tool_id,"digest":row["digest"],"state_revision":row["state_revision"],"operation":row["manifest"]["operation"]}
    @router.post("/review")
    def preview(draft:Draft):
        m=manifest(draft)
        return {"manifest":m,"digest":digest(m),"executed":False,"registered":False,**review.issue(DRAFT_SCOPE,m)}
    @router.post("/test-and-register")
    def test_register(body:TestAndRegister):
        m=manifest(body.draft);epoch=review.consume(body.approval_id,DRAFT_SCOPE,m,body.confirm)
        actual=execute(m["operation"],m["test"]["input"])
        if actual!=m["test"]["expected"]:raise HTTPException(409,"Actual fixture failed; registration refused")
        receipt={"status":"actual_fixture_pass","manifest_digest":digest(m),"actual_sha256":text_digest(actual),"expected_sha256":text_digest(m["test"]["expected"]),"tested_at":now()}
        with engine.tx() as c:
            check_epoch(c,epoch)
            if c.execute("SELECT count(*) FROM generated_tools").fetchone()[0]>=30 or c.execute("SELECT 1 FROM generated_tools WHERE id=?",(m["id"],)).fetchone():
                raise HTTPException(409,"Tool limit or duplicate tool ID")
            c.execute("INSERT INTO generated_tools VALUES(?,?,?,0,0,?,?,0,NULL)",(m["id"],engine.enc(json.dumps(m)),digest(m),now(),engine.enc(json.dumps(receipt))))
            engine._event(c,"tool_tested","Declarative generated tool tested; disabled pending owner review")
            return get(c,m["id"])
    @router.get("")
    def listing():
        with engine.tx() as c:return {"tools":[get(c,r["id"]) for r in c.execute("SELECT id FROM generated_tools ORDER BY rowid DESC")]}
    @router.post("/{tool_id}/enable/preview")
    def enable_preview(tool_id:str):
        with engine.tx() as c:
            target=exact(c,tool_id)
            if get(c,tool_id)["enabled"]:raise HTTPException(409,"Already enabled")
        return {"exact":target,"enabled":False,**review.issue(ENABLE_SCOPE,target)}
    @router.post("/{tool_id}/enable")
    def enable(tool_id:str,body:Approve):
        with engine.tx() as c:target=exact(c,tool_id)
        epoch=review.consume(body.approval_id,ENABLE_SCOPE,target,body.confirm)
        with engine.tx() as c:
            check_epoch(c,epoch)
            if exact(c,tool_id)!=target or get(c,tool_id)["enabled"]:raise HTTPException(409,"Tool state changed")
            c.execute("UPDATE generated_tools SET enabled=1,state_revision=state_revision+1 WHERE id=?",(tool_id,))
            engine._event(c,"tool_enabled","Owner enabled reviewed declarative local tool")
            return get(c,tool_id)
    @router.post("/{tool_id}/run/preview")
    def run_preview(tool_id:str,body:RunInput):
        txt=validated_input(body.text)
        with engine.tx() as c:target={**exact(c,tool_id,enabled=True),"input_sha256":text_digest(txt)}
        return {"exact":target,"input":txt,"executed":False,**review.issue(RUN_SCOPE,target)}
    @router.post("/{tool_id}/run")
    def run(tool_id:str,body:RunConfirm):
        txt=validated_input(body.text)
        with engine.tx() as c:target={**exact(c,tool_id,enabled=True),"input_sha256":text_digest(txt)}
        epoch=review.consume(body.approval_id,RUN_SCOPE,target,body.confirm)
        output=execute(target["operation"],txt)
        receipt={"status":"actual_execution_verified","manifest_digest":target["digest"],"input_sha256":target["input_sha256"],"output_sha256":text_digest(output),"output_chars":len(output),"executed_at":now()}
        with engine.tx() as c:
            check_epoch(c,epoch)
            if {**exact(c,tool_id,enabled=True),"input_sha256":text_digest(txt)}!=target:raise HTTPException(409,"Tool state changed")
            c.execute("UPDATE generated_tools SET run_count=run_count+1,last_receipt=? WHERE id=?",(engine.enc(json.dumps(receipt)),tool_id))
            engine._event(c,"tool_executed","Reviewed declarative local tool actual result")
        return {"output":output,"receipt":receipt}
    @router.post("/{tool_id}/disable")
    def disable(tool_id:str,body:Confirm):
        if body.confirm is not True:raise HTTPException(409,"Explicit disable confirmation required")
        with engine.tx() as c:
            get(c,tool_id)
            c.execute("UPDATE generated_tools SET enabled=0,state_revision=state_revision+1 WHERE id=?",(tool_id,))
            return get(c,tool_id)
    app.include_router(router)
