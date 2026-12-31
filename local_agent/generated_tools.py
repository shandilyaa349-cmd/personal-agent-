"""Owner-reviewed declarative local tool generation, test, registration and exact execution.

The registry never stores or runs arbitrary source code. Text tools use a
bounded set of pure operations; arithmetic tools use a fixed reviewed grammar.
Execution input/output are not retained; receipts record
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
from . import reviewed_codegen as codegen

DRAFT_SCOPE="local:generated_tool.test_and_register"
ENABLE_SCOPE="local:generated_tool.enable"
RUN_SCOPE="local:generated_tool.run"
ARITHMETIC_DRAFT_SCOPE="local:generated_tool.arithmetic_test_and_register"
ARITHMETIC_RUN_SCOPE="local:generated_tool.arithmetic_run"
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
class ArithmeticDraft(Strict):
    program:dict
class ArithmeticRegister(Approve,ArithmeticDraft):
    pass
class ArithmeticInput(Strict):
    value:int=Field(ge=-codegen.MAX_INT,le=codegen.MAX_INT)
class ArithmeticRun(Approve,ArithmeticInput):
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

def arithmetic_manifest(program):
    try:
        program=codegen.validate(program)
        src=codegen.source(program)
        # This grammar is affine: the domain extrema bound every result. Keep
        # JSON integers exact in JavaScript review and result displays.
        if any(abs(codegen.evaluate(program,n))>2**53-1 for n in (-codegen.MAX_INT,codegen.MAX_INT)) or any(abs(t["expected"])>2**53-1 for t in program["tests"]):
            raise ValueError()
    except (TypeError,ValueError,KeyError):
        raise HTTPException(400,"Use the bounded integer grammar and test fixtures only") from None
    return {"schema_version":1,"id":program["id"],"kind":"bounded_reviewed_arithmetic",
            "operation":"arithmetic","program":program,"source":src,"source_sha256":text_digest(src),
            "input_schema":{"type":"object","properties":{"value":{"type":"integer","minimum":-codegen.MAX_INT,"maximum":codegen.MAX_INT}},
                            "required":["value"],"additionalProperties":False},
            "permissions":{"filesystem":False,"network":False,"shell":False,"credentials":False,"arbitrary_code":False},
            "output_type":"integer","max_absolute_output":2**53-1}
def arithmetic_child(m,value=None):
    try:
        result=codegen.Quarantine()._run(m["program"],value)
    except (ValueError,RuntimeError,OSError):
        raise HTTPException(409,"Independent arithmetic worker failed; operation refused") from None
    return result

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
            if m["id"]!=tool_id or digest(m)!=row["digest"]:raise ValueError()
            t=json.loads(engine.dec(row["test_receipt"]))
            if t["manifest_digest"]!=row["digest"]:raise ValueError()
            if m["kind"]=="bounded_reviewed_arithmetic":
                if m!=arithmetic_manifest(m["program"]):raise ValueError()
                expected=[{"input":v["input"],"expected":v["expected"],"actual":codegen.evaluate(m["program"],v["input"])} for v in m["program"]["tests"]]
                if not all(v["actual"]==v["expected"] for v in expected):raise ValueError()
                if t["status"]!="actual_independent_build_pass" or t["fixture_sha256"]!=digest(expected) or t["source_sha256"]!=m["source_sha256"] or t["exit_code"]!=0 or t["independent_process"] is not True or t["scratch_removed"] is not True:raise ValueError()
            else:
                td=Draft(tool_id=tool_id,operation=m["operation"])
                if m!=manifest(td) or t["status"]!="actual_fixture_pass" or t["actual_sha256"]!=text_digest(m["test"]["expected"]):raise ValueError()
            last=json.loads(engine.dec(row["last_receipt"])) if row["last_receipt"] else None
        except Exception:raise HTTPException(409,"Generated tool record integrity failed") from None
        return {"id":tool_id,"manifest":m,"digest":row["digest"],"enabled":bool(row["enabled"]),"state_revision":row["state_revision"],"test_receipt":t,"run_count":row["run_count"],"last_receipt":last}
    def exact(c,tool_id,*,enabled=False):
        row=get(c,tool_id)
        if enabled and not row["enabled"]:raise HTTPException(403,"Generated tool disabled")
        return {"id":tool_id,"digest":row["digest"],"state_revision":row["state_revision"],"operation":row["manifest"]["operation"]}
    @router.post("/arithmetic/review")
    def arithmetic_preview(draft:ArithmeticDraft):
        m=arithmetic_manifest(draft.program)
        return {"manifest":m,"digest":digest(m),"executed":False,"registered":False,**review.issue(ARITHMETIC_DRAFT_SCOPE,m)}
    @router.post("/arithmetic/test-and-register")
    def arithmetic_register(body:ArithmeticRegister):
        m=arithmetic_manifest(body.program)
        epoch=review.consume(body.approval_id,ARITHMETIC_DRAFT_SCOPE,m,body.confirm)
        actual=arithmetic_child(m)
        if not actual["passed"] or actual["exit_code"]!=0 or not actual["independent_process"] or not actual["scratch_removed"]:
            raise HTTPException(409,"Actual independent fixture build failed; registration refused")
        receipt={"status":"actual_independent_build_pass","manifest_digest":digest(m),"source_sha256":actual["source_sha256"],
                 "fixture_sha256":digest(actual["fixtures"]),"fixture_count":len(actual["fixtures"]),"exit_code":actual["exit_code"],
                 "independent_process":True,"scratch_removed":True,"tested_at":now()}
        with engine.tx() as c:
            check_epoch(c,epoch)
            if c.execute("SELECT count(*) FROM generated_tools").fetchone()[0]>=30 or c.execute("SELECT 1 FROM generated_tools WHERE id=?",(m["id"],)).fetchone():
                raise HTTPException(409,"Tool limit or duplicate tool ID")
            c.execute("INSERT INTO generated_tools VALUES(?,?,?,0,0,?,?,0,NULL)",(m["id"],engine.enc(json.dumps(m)),digest(m),now(),engine.enc(json.dumps(receipt))))
            engine._event(c,"tool_tested","Reviewed arithmetic code tested in isolated child; disabled pending owner review")
            return get(c,m["id"])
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
    def arithmetic_target(c,tool_id,value):
        target=exact(c,tool_id,enabled=True)
        if target["operation"]!="arithmetic":raise HTTPException(400,"Choose the reviewed arithmetic tool")
        return {**target,"input_sha256":digest({"value":value})}
    @router.post("/{tool_id}/arithmetic/run/preview")
    def arithmetic_run_preview(tool_id:str,body:ArithmeticInput):
        with engine.tx() as c:target=arithmetic_target(c,tool_id,body.value)
        return {"exact":target,"value":body.value,"executed":False,**review.issue(ARITHMETIC_RUN_SCOPE,target)}
    @router.post("/{tool_id}/arithmetic/run")
    def arithmetic_run(tool_id:str,body:ArithmeticRun):
        with engine.tx() as c:
            target=arithmetic_target(c,tool_id,body.value)
            m=get(c,tool_id)["manifest"]
        epoch=review.consume(body.approval_id,ARITHMETIC_RUN_SCOPE,target,body.confirm)
        actual=arithmetic_child(m,body.value)
        if not actual["passed"] or actual["exit_code"]!=0 or not actual["independent_process"] or not actual["scratch_removed"]:
            raise HTTPException(409,"Actual independent execution failed")
        output=actual["actual"]
        receipt={"status":"actual_independent_execution_verified","manifest_digest":target["digest"],
                 "source_sha256":actual["source_sha256"],"input_sha256":target["input_sha256"],"output_sha256":digest(output),
                 "exit_code":0,"fixture_count":len(actual["fixtures"]),"independent_process":True,"scratch_removed":True,"executed_at":now()}
        with engine.tx() as c:
            check_epoch(c,epoch)
            if arithmetic_target(c,tool_id,body.value)!=target:raise HTTPException(409,"Tool state changed")
            c.execute("UPDATE generated_tools SET run_count=run_count+1,last_receipt=? WHERE id=?",(engine.enc(json.dumps(receipt)),tool_id))
            engine._event(c,"tool_executed","Reviewed arithmetic child actual result")
        return {"output":output,"receipt":receipt}
    @router.post("/{tool_id}/run/preview")
    def run_preview(tool_id:str,body:RunInput):
        txt=validated_input(body.text)
        with engine.tx() as c:
            target={**exact(c,tool_id,enabled=True),"input_sha256":text_digest(txt)}
            if target["operation"]=="arithmetic":raise HTTPException(400,"Use the typed arithmetic execution route")
        return {"exact":target,"input":txt,"executed":False,**review.issue(RUN_SCOPE,target)}
    @router.post("/{tool_id}/run")
    def run(tool_id:str,body:RunConfirm):
        txt=validated_input(body.text)
        with engine.tx() as c:
            target={**exact(c,tool_id,enabled=True),"input_sha256":text_digest(txt)}
            if target["operation"]=="arithmetic":raise HTTPException(400,"Use the typed arithmetic execution route")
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
