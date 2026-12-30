"""Explicit project fact assertions, visible contradictions and versioned corrections."""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from typing import Literal
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from .engine import now,safe_text

MAX_FACT_VERSIONS=200
MAX_KEY_VERSIONS=25


class FactInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    key:str=Field(min_length=1,max_length=80)
    value:str=Field(min_length=1,max_length=600)
    mode:Literal["assert","correct"]="assert"
    expected_revision:int|None=Field(default=None,ge=1)
    source:Literal["manual","document","session"]="manual"
    document_id:str|None=Field(default=None,pattern=r"^[0-9a-f]{32}$")
    start_offset:int|None=Field(default=None,ge=0,le=60000)
    end_offset:int|None=Field(default=None,ge=1,le=60000)
    session_id:str|None=Field(default=None,pattern=r"^[0-9a-f]{32}$")
    message_id:str|None=Field(default=None,pattern=r"^[0-9a-f]{32}$")
    reason:str|None=Field(default=None,max_length=300)
    confirm:StrictBool


class ProjectFacts:
    def __init__(self,engine,retrieval):
        self.engine=engine;self.retrieval=retrieval
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_fact_versions(
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,fact_id TEXT NOT NULL,key_hash TEXT NOT NULL,
                key_text BLOB NOT NULL,revision INTEGER NOT NULL,value BLOB NOT NULL,decision TEXT NOT NULL,
                source BLOB NOT NULL,reason BLOB NOT NULL,created_at TEXT NOT NULL,
                UNIQUE(project_id,key_hash,revision))""")
            c.execute("CREATE INDEX IF NOT EXISTS project_facts_scope ON project_fact_versions(project_id,fact_id,revision)")

    def _hash(self,pid,key):
        return hmac.new(self.engine.key_material,("project-fact/v1:"+pid+":"+" ".join(key.casefold().split())).encode(),hashlib.sha256).hexdigest()

    def _source(self,c,pid,body,value):
        has_doc=any(x is not None for x in (body.document_id,body.start_offset,body.end_offset))
        has_session=any(x is not None for x in (body.session_id,body.message_id))
        if body.source=="manual":
            if has_doc or has_session:raise HTTPException(400,"Manual fact cannot contain a source identifier")
            return {"kind":"manual","note":"Explicit owner assertion; not independently verified"}
        if body.source=="document":
            if has_session or body.document_id is None or body.start_offset is None or body.end_offset is None:
                raise HTTPException(400,"Exact document and offsets required")
            row=c.execute("SELECT * FROM project_documents WHERE project_id=? AND id=?",(pid,body.document_id)).fetchone()
            if not row:raise HTTPException(404,"Source document unavailable in this project")
            meta,text,basis,parts=self.retrieval.verified(c,pid,row)
            start,end=body.start_offset,body.end_offset
            chunk=next((ch for ch in parts if ch["start_offset"]<=start<end<=ch["end_offset"]),None)
            if not chunk or end-start>600 or value not in text[start:end]:
                raise HTTPException(400,"Fact value must be verbatim in the cited indexed excerpt")
            return {"kind":"document","citation":self.retrieval.citation(row,meta,basis,start,end,chunk["page"]),
                    "quote":text[start:end],"note":"Exact excerpt supports the stored wording; not external verification"}
        if body.source=="session":
            if has_doc or not body.session_id or not body.message_id:
                raise HTTPException(400,"Exact linked source session and message required")
            if not c.execute("SELECT 1 FROM project_sessions WHERE project_id=? AND session_id=?",(pid,body.session_id)).fetchone():
                raise HTTPException(404,"Source session unavailable in this project")
            row=c.execute("SELECT role,text FROM chat_messages WHERE id=? AND session_id=?",(body.message_id,body.session_id)).fetchone()
            if not row or row["role"]!="user":
                raise HTTPException(400,"Only explicit linked user messages may support a fact")
            text=self.engine.dec(row["text"]);start=text.find(value)
            if start<0:raise HTTPException(400,"Fact value must be verbatim in linked message")
            return {"kind":"session","session_id":body.session_id,"message_id":body.message_id,
                    "start_offset":start,"end_offset":start+len(value),"quote":text[start:start+len(value)],
                    "note":"Exact linked user wording, not external verification"}
        raise HTTPException(400,"Unknown fact source")

    def _version(self,c,row):
        source=json.loads(self.engine.dec(row["source"]))
        kind=source["kind"]
        if kind=="manual":state="owner_assertion"
        elif kind=="session":
            present=c.execute("""SELECT 1 FROM chat_messages m JOIN project_sessions p ON p.session_id=m.session_id
                          WHERE p.project_id=? AND m.session_id=? AND m.id=? AND m.role='user'""",
                          (row["project_id"],source["session_id"],source["message_id"])).fetchone()
            state="recorded_citation" if present else "source_unavailable"
        else:
            cite=source["citation"]
            document=c.execute("SELECT * FROM project_documents WHERE project_id=? AND id=? AND digest=?",
                               (row["project_id"],cite["document_id"],cite["digest"])).fetchone()
            state="source_unavailable"
            if document:
                metadata=self.retrieval._metadata(c,document)
                if metadata["source_state"]!="unavailable":
                    state="historical_citation" if metadata["superseded"] else "recorded_citation"
        return {"id":row["id"],"revision":row["revision"],"value":self.engine.dec(row["value"]),
                "decision":row["decision"],"reason":self.engine.dec(row["reason"]),
                "source":source,"source_state":state,"created_at":row["created_at"]}

    def _group(self,c,rows):
        history=[self._version(c,r) for r in rows]
        active=next((v for v in reversed(history) if v["decision"] in ("asserted","corrected")),None)
        if active is None:raise HTTPException(409,"Fact history integrity unavailable")
        conflicts=[v for v in history if v["decision"]=="conflict" and v["revision"]>active["revision"]]
        return {"fact_id":rows[0]["fact_id"],"key":self.engine.dec(rows[0]["key_text"]),
                "revision":history[-1]["revision"],"active":active,"conflicts":conflicts,
                "history":history,"status":"conflict_unresolved" if conflicts else "recorded",
                "verified_truth":False}

    def add(self,pid,body):
        if body.confirm is not True:raise HTTPException(409,"Explicit owner fact confirmation required")
        try:
            key=safe_text(body.key);value=safe_text(body.value)
            reason=safe_text(body.reason) if body.reason and body.reason.strip() else ""
        except ValueError as error:raise HTTPException(400,"Use non-sensitive fact wording") from error
        if any(ch in key for ch in "\r\n\t") or not key.strip() or len(key)>80:
            raise HTTPException(400,"Fact key must be a short single line")
        if body.mode=="correct" and (body.expected_revision is None or not reason):
            raise HTTPException(409,"Correction requires exact current revision and explicit reason")
        digest=self._hash(pid,key)
        with self.engine.tx() as c:
            self.retrieval.project(c,pid)
            if self.engine._stopped(c):raise HTTPException(409,"Emergency stop active")
            rows=c.execute("SELECT * FROM project_fact_versions WHERE project_id=? AND key_hash=? ORDER BY revision",
                           (pid,digest)).fetchall()
            latest=rows[-1]["revision"] if rows else 0
            if body.expected_revision is not None and body.expected_revision!=latest:
                raise HTTPException(409,"Fact revision changed; inspect history")
            if body.mode=="correct" and not rows:raise HTTPException(409,"No previous fact to correct")
            source=self._source(c,pid,body,value)
            if rows and body.mode=="assert":
                group=self._group(c,rows)
                if value==group["active"]["value"] or any(value==v["value"] for v in group["conflicts"]):
                    return {**group,"duplicate":True}
                decision="conflict"
            elif body.mode=="correct":decision="corrected"
            else:decision="asserted"
            if len(rows)>=MAX_KEY_VERSIONS or c.execute("SELECT COUNT(*) FROM project_fact_versions WHERE project_id=?",(pid,)).fetchone()[0]>=MAX_FACT_VERSIONS:
                raise HTTPException(409,"Project fact history limit reached")
            ident=uuid.uuid4().hex;fact_id=rows[0]["fact_id"] if rows else uuid.uuid4().hex
            c.execute("INSERT INTO project_fact_versions VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (ident,pid,fact_id,digest,self.engine.enc(self.engine.dec(rows[0]["key_text"]) if rows else key),
                       latest+1,self.engine.enc(value),decision,self.engine.enc(json.dumps(source,ensure_ascii=False)),self.engine.enc(reason),now()))
            rows=c.execute("SELECT * FROM project_fact_versions WHERE project_id=? AND fact_id=? ORDER BY revision",(pid,fact_id)).fetchall()
            return {**self._group(c,rows),"duplicate":False}

    def list(self,pid):
        with self.engine.tx() as c:
            self.retrieval.project(c,pid)
            rows=c.execute("SELECT * FROM project_fact_versions WHERE project_id=? ORDER BY fact_id,revision",(pid,)).fetchall()
            groups={}
            for row in rows:groups.setdefault(row["fact_id"],[]).append(row)
            return {"facts":[self._group(c,versions) for versions in groups.values()],
                    "scope":"project_only","untrusted_content":True}

    def delete(self,pid,fid,confirm):
        if confirm is not True:raise HTTPException(409,"Explicit fact history deletion required")
        with self.engine.tx() as c:
            self.retrieval.project(c,pid)
            deleted=c.execute("DELETE FROM project_fact_versions WHERE project_id=? AND fact_id=?",(pid,fid)).rowcount
            if not deleted:raise HTTPException(404,"Project fact unavailable")
        return {"deleted":True,"versions_removed":deleted,"source_preserved":True}


def install_facts(app,engine,auth,retrieval):
    store=ProjectFacts(engine,retrieval)
    router=APIRouter(prefix="/api/projects/{pid}/facts",dependencies=[Depends(auth)])
    @router.get("")
    def listing(pid:str):return store.list(pid)
    @router.post("")
    def add(pid:str,body:FactInput):return store.add(pid,body)
    @router.delete("/{fid}")
    def delete(pid:str,fid:str,confirm:bool=False):return store.delete(pid,fid,confirm)
    app.include_router(router)
    app.state.project_facts=store
