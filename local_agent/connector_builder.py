
"""Reviewed declarative public GitHub connector manifests, never executable plugins."""
from __future__ import annotations
import hashlib,json,re,uuid
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from .github_readonly import GitHubRepositoryReader,GitHubReadError,repository_target
from .engine import now

SCOPE="local:connector.manifest"
TEST_SCOPE="local:connector.test"
class Draft(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    connector_id:str=Field(pattern=r"^[a-z][a-z0-9_-]{2,39}$")
    owner:str=Field(min_length=1,max_length=39)
    repo:str=Field(min_length=1,max_length=100)
    operations:list[Literal["metadata","issues","pulls"]]=Field(min_length=1,max_length=3)
class Install(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    draft:Draft
    approval_id:str=Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirm:StrictBool
class TestRequest(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    operation:Literal["metadata","issues","pulls"]
class TestConfirm(TestRequest):
    approval_id:str=Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    confirm:StrictBool
class Disable(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    confirm:StrictBool

def manifest(draft):
    try:target=repository_target(draft.owner,draft.repo)
    except GitHubReadError:raise HTTPException(400,"Invalid exact GitHub repository") from None
    if len(draft.operations)!=len(set(draft.operations)):raise HTTPException(400,"Duplicate operation")
    ops=sorted(draft.operations)
    return {"schema_version":1,"connector_id":draft.connector_id,"provider":"github_public_read_only","target":target,
            "auth":{"type":"none","credential_storage":"none"},"operations":[{"id":op,"http_method":"GET","target":"https://api.github.com/repos/"+target+("" if op=="metadata" else "/"+op+"?state=all&per_page=5&sort=updated&direction=desc"),"input_schema":{"type":"object","additionalProperties":False},"returns":"bounded untrusted summaries only","side_effects":False} for op in ops],
            "test_plan":["validate canonical exact repository and no credential","require separate exact TEST approval","GET fixed endpoint","verify response scope and bounded output","record result count without external body or credentials"],"dynamic_code":False}
def digest(m):return hashlib.sha256(json.dumps(m,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()).hexdigest()

def install_connector_builder(app,engine,auth,review):
    router=APIRouter(prefix="/api/connector-builder",dependencies=[Depends(auth)])
    with engine.tx() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS connector_manifests(id TEXT PRIMARY KEY,manifest BLOB NOT NULL,digest TEXT NOT NULL,enabled INTEGER NOT NULL,state_revision INTEGER NOT NULL,created_at TEXT NOT NULL,test_count INTEGER NOT NULL,last_receipt BLOB)""")
    reader=GitHubRepositoryReader(None)
    def get(c,id):
        row=c.execute("SELECT * FROM connector_manifests WHERE id=?",(id,)).fetchone()
        if not row:raise HTTPException(404,"Unknown reviewed connector")
        try:
            m=json.loads(engine.dec(row["manifest"]))
            draft=Draft(connector_id=id,owner=m["target"].split("/")[0],repo=m["target"].split("/")[1],operations=[o["id"] for o in m["operations"]])
            if manifest(draft)!=m or digest(m)!=row["digest"]:raise ValueError()
        except Exception:raise HTTPException(409,"Connector manifest integrity failed") from None
        receipt=json.loads(engine.dec(row["last_receipt"])) if row["last_receipt"] else None
        health={"state":"disabled" if not row["enabled"] else "last_operation_receipt_available" if receipt else "not_tested",
                "last_tested_operation":receipt["operation"] if receipt else None,"remote_health":"not_checked_now",
                "network_used":False,"all_operations_verified":False}
        return {"id":id,"manifest":m,"digest":row["digest"],"enabled":bool(row["enabled"]),"state_revision":row["state_revision"],"test_count":row["test_count"],"last_receipt":receipt,"health":health}
    @router.post("/review")
    def preview(draft:Draft):
        m=manifest(draft);return {"manifest":m,"digest":digest(m),"installed":False,"executed":False,**review.issue(SCOPE,m)}
    @router.post("/install")
    def install(body:Install):
        m=manifest(body.draft);epoch=review.consume(body.approval_id,SCOPE,m,body.confirm)
        with engine.tx() as c:
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:raise HTTPException(409,"Review cancelled")
            if c.execute("SELECT count(*) FROM connector_manifests").fetchone()[0]>=20 or c.execute("SELECT 1 FROM connector_manifests WHERE id=?",(m["connector_id"],)).fetchone():raise HTTPException(409,"Connector limit or duplicate identity")
            c.execute("INSERT INTO connector_manifests VALUES(?,?,?,1,0,?,0,NULL)",(m["connector_id"],engine.enc(json.dumps(m)),digest(m),now()))
            return get(c,m["connector_id"])
    @router.get("")
    def list_all():
        with engine.tx() as c:return {"connectors":[get(c,row["id"]) for row in c.execute("SELECT id FROM connector_manifests ORDER BY rowid DESC")]}
    def exact_test(id,op):
        with engine.tx() as c:
            row=get(c,id)
            if not row["enabled"] or op not in [x["id"] for x in row["manifest"]["operations"]]:raise HTTPException(403,"Connector disabled or operation not authorized")
            return {"id":id,"operation":op,"target":row["manifest"]["target"],"digest":row["digest"],"state_revision":row["state_revision"]}
    @router.post("/{id}/test/preview")
    def test_preview(id:str,body:TestRequest):
        exact=exact_test(id,body.operation);return {"exact":exact,"executed":False,**review.issue(TEST_SCOPE,exact)}
    @router.post("/{id}/test")
    def test(id:str,body:TestConfirm):
        exact=exact_test(id,body.operation);epoch=review.consume(body.approval_id,TEST_SCOPE,exact,body.confirm)
        def cancelled():
            if not review.valid(epoch):return True
            try:return exact_test(id,body.operation)!=exact
            except HTTPException:return True
        try:
            o,r=exact["target"].split("/")
            result=reader.read_public_metadata(o,r,should_abort=cancelled) if body.operation=="metadata" else reader.read_public_work(o,r,body.operation,should_abort=cancelled)
        except GitHubReadError:raise HTTPException(409 if cancelled() else 502,"Reviewed public test cancelled or failed") from None
        if cancelled():raise HTTPException(409,"Review cancelled; response discarded")
        record={"operation":body.operation,"source":result["source"],"status":"actual_read_verified","count":len(result.get("items",[])) if body.operation!="metadata" else 1,"tested_at":now(),"credential_exposed":False}
        with engine.tx() as c:
            current=get(c,id)
            if engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch or not current["enabled"] or current["state_revision"]!=exact["state_revision"]:raise HTTPException(409,"Review cancelled")
            c.execute("UPDATE connector_manifests SET test_count=test_count+1,last_receipt=? WHERE id=?",(engine.enc(json.dumps(record)),id))
        return {"receipt":record,"result":result}
    @router.post("/{id}/disable")
    def disable(id:str,body:Disable):
        if body.confirm is not True:raise HTTPException(409,"Explicit disable confirmation required")
        with engine.tx() as c:
            get(c,id);c.execute("UPDATE connector_manifests SET enabled=0,state_revision=state_revision+1 WHERE id=?",(id,))
            return get(c,id)
    app.include_router(router)
