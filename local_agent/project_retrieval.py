"""Project-exclusive approved document index and versioned source citations."""
from __future__ import annotations

from collections import Counter
import math
from pathlib import Path
import re
import uuid
import httpx
from cryptography.fernet import InvalidToken
from fastapi import APIRouter,Depends,HTTPException,Request
from starlette.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from typing import Literal
from .engine import now,safe_text
from . import workspace_files as wf, document_extract as extractor, local_embedding, project_imports

MAX_DOCS=30
MAX_CHUNKS=400
INDEX_SCOPE="project:registered-document-index"


def _tokens(text):
    return re.findall(r"(?u)\b\w+\b",text.casefold())


def bm25(query,content):
    terms=set(_tokens(query))
    if not terms or not content:return [0.0]*len(content)
    counts=[Counter(_tokens(text)) for text in content]
    lengths=[sum(c.values()) for c in counts]
    avg=max(1,sum(lengths)/len(lengths))
    n=len(counts);df={term:sum(term in c for c in counts) for term in terms}
    out=[]
    for c,length in zip(counts,lengths):
        score=0.0
        for term in terms:
            tf=c[term]
            if tf:
                idf=math.log(1+(n-df[term]+.5)/(df[term]+.5))
                score+=idf*(tf*2.2)/(tf+1.2*(.25+.75*length/avg))
        out.append(score)
    return out


class ProjectRetrieval:
    def __init__(self,engine,review,policy=None):
        self.engine=engine;self.review=review;self.policy=policy
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_documents(
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,kind TEXT NOT NULL,reference TEXT NOT NULL,
                path TEXT NOT NULL,root_path TEXT NOT NULL,source_key TEXT NOT NULL,revision INTEGER NOT NULL,
                digest TEXT NOT NULL,size INTEGER NOT NULL,format TEXT NOT NULL,offset_basis TEXT NOT NULL,
                chunk_count INTEGER NOT NULL,indexed_at TEXT NOT NULL,
                UNIQUE(project_id,kind,reference,digest))""")
            c.execute("CREATE INDEX IF NOT EXISTS project_documents_scope ON project_documents(project_id,source_key)")
            c.execute("""CREATE TABLE IF NOT EXISTS project_document_chunks(
                document_id TEXT NOT NULL,ordinal INTEGER NOT NULL,start_offset INTEGER NOT NULL,
                end_offset INTEGER NOT NULL,page INTEGER,text BLOB NOT NULL,PRIMARY KEY(document_id,ordinal))""")
        self.imports=project_imports.Imports(engine,review,self)

    def project(self,c,pid):
        if not re.fullmatch(r"[0-9a-f]{32}",pid) or not c.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
            raise HTTPException(404,"Project unavailable")

    def _epoch(self,c,epoch):
        if self.engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
            raise HTTPException(409,"Retrieval cancelled")

    def _source(self,c,pid,kind,reference,*,read=False,exclusive=True):
        self.project(c,pid)
        if kind=="workspace":
            try:wf.validate_path(reference)
            except ValueError as error:raise HTTPException(400,"Use a registered relative workspace path") from error
            row=c.execute("SELECT * FROM workspace_files WHERE path=?",(reference,)).fetchone()
            if not row:raise HTTPException(404,"Registered workspace document unavailable")
            path=row["path"]
            rev=c.execute("SELECT root_path,revision FROM workspace_revisions WHERE file_path=?",(path,)).fetchone()
            root=rev["root_path"] if rev else path
            version=rev["revision"] if rev else 1
            head=c.execute("SELECT MAX(revision) FROM workspace_revisions WHERE root_path=?",(root,)).fetchone()[0] or 1
            key="workspace:"+root.casefold()
            meta={"kind":kind,"path":path,"reference":path,"root_path":root,"revision":version,
                  "head_revision":head,"digest":row["digest"],"size":row["size"],
                  "format":Path(path).suffix.lower()[1:]}
            reader=lambda:wf.read_file(self.engine.file_root,path,row["size"],row["digest"])
        elif kind=="artifact":
            if not re.fullmatch(r"[0-9a-f]{32}",reference):raise HTTPException(400,"Invalid registered artifact ID")
            row=c.execute("SELECT * FROM artifacts WHERE id=?",(reference,)).fetchone()
            if not row:raise HTTPException(404,"Registered artifact unavailable")
            association=c.execute("""SELECT project_id FROM project_template_runs WHERE task_id=?
                OR task_id IN (SELECT parent_id FROM workflow_steps WHERE child_id=?)""",(row["task_id"],row["task_id"])).fetchall()
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='objective_steps'").fetchone():
                association+=c.execute("SELECT r.project_id FROM objective_steps s JOIN objective_runs r ON r.id=s.run_id WHERE s.receipt_id=? AND r.project_id IS NOT NULL",(row["task_id"],)).fetchall()
            if any(r["project_id"]!=pid for r in association):
                raise HTTPException(403,"Artifact belongs to another project")
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_research_reports'").fetchone():
                report=c.execute("SELECT project_id FROM project_research_reports WHERE xlsx_id=? OR pdf_id=? OR docx_id=?",(reference,reference,reference)).fetchone()
                if report and report["project_id"]!=pid:
                    raise HTTPException(403,"Research report artifact belongs to another project")
            fmt=Path(row["name"]).suffix.lower()[1:]
            mime={"docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document","pdf":"application/pdf"}.get(fmt)
            if not mime or row["mime_type"]!=mime:
                raise HTTPException(400,"Only registered generated DOCX/PDF artifacts may be indexed")
            key="artifact:"+reference
            logical="artifacts/"+row["name"]
            meta={"kind":kind,"path":logical,"reference":reference,"root_path":logical,"revision":1,
                  "head_revision":1,"digest":row["digest"],"size":row["size"],"format":fmt}
            reader=lambda:extractor.artifact_bytes(self.engine,row)
        elif kind=="import":
            upload,extracted=self.imports.read(c,pid,reference)
            key="import:"+reference
            logical="imports/"+reference+"/"+upload["name"]
            meta={"kind":kind,"path":logical,"reference":reference,"root_path":logical,"revision":1,
                  "head_revision":1,"digest":upload["digest"],"size":upload["size"],"format":upload["format"]}
            reader=lambda:extracted
        else:raise HTTPException(400,"Unknown registered document source")
        if exclusive and c.execute("SELECT 1 FROM project_documents WHERE source_key=? AND project_id!=?",(key,pid)).fetchone():
            raise HTTPException(403,"Document lineage already belongs to another project")
        if not read:return meta,key,None
        try:return meta,key,reader()
        except (ValueError,RuntimeError,OSError,UnicodeError) as error:
            raise HTTPException(409,"Registered document integrity or safety failed") from error

    def preview(self,pid,kind,reference):
        epoch=self.review.epoch()
        with self.engine.tx() as c:
            self._epoch(c,epoch)
            meta,_,_=self._source(c,pid,kind,reference,read=True)
        return {"source":meta,"executed":False,"approval_required":True,
                **self.review.issue(INDEX_SCOPE,{"project_id":pid,"source":meta})}

    def index(self,pid,kind,reference,expected,approval,confirm):
        with self.engine.tx() as c:
            meta,key,_=self._source(c,pid,kind,reference)
        if expected!=meta["digest"]:raise HTTPException(409,"Registered source digest changed; review again")
        epoch=self.review.consume(approval,INDEX_SCOPE,{"project_id":pid,"source":meta},confirm)
        with self.engine.tx() as c:
            self._epoch(c,epoch)
            actual,key,data=self._source(c,pid,kind,reference,read=True)
            if actual!=meta:raise HTTPException(409,"Document version changed; review again")
            existing=c.execute("SELECT * FROM project_documents WHERE project_id=? AND kind=? AND reference=? AND digest=?",
                               (pid,kind,meta["reference"],meta["digest"])).fetchone()
            if existing:return {"document":self._metadata(c,existing,meta),"indexed":True,"already_indexed":True}
            try:text,basis,ranges=data if kind=="import" else extractor.extract(meta["format"],data);chunks=extractor.chunks(text,ranges)
            except (ValueError,RuntimeError,OSError,UnicodeError) as error:
                raise HTTPException(400,"Document extraction unavailable or unsafe") from error
            if c.execute("SELECT COUNT(*) FROM project_documents WHERE project_id=?",(pid,)).fetchone()[0]>=MAX_DOCS:
                raise HTTPException(409,"Project document limit reached")
            total=c.execute("SELECT COALESCE(SUM(chunk_count),0) FROM project_documents WHERE project_id=?",(pid,)).fetchone()[0]
            if total+len(chunks)>MAX_CHUNKS:
                raise HTTPException(409,"Project document chunk limit reached")
            did=uuid.uuid4().hex
            c.execute("INSERT INTO project_documents VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (did,pid,kind,meta["reference"],meta["path"],meta["root_path"],key,meta["revision"],
                       meta["digest"],meta["size"],meta["format"],basis,len(chunks),now()))
            for ordinal,ch in enumerate(chunks):
                c.execute("INSERT INTO project_document_chunks VALUES(?,?,?,?,?,?)",
                    (did,ordinal,ch["start_offset"],ch["end_offset"],ch["page"],self.engine.enc(ch["text"])))
            row=c.execute("SELECT * FROM project_documents WHERE id=?",(did,)).fetchone()
            return {"document":self._metadata(c,row,meta),"indexed":True,"already_indexed":False}

    def _metadata(self,c,row,meta=None):
        fields={name:row[name] for name in ("id","project_id","kind","path","reference","root_path","revision",
                                            "digest","size","format","offset_basis","chunk_count","indexed_at")}
        try:
            if meta is None:meta,_,_=self._source(c,row["project_id"],row["kind"],row["reference"])
            if any(meta[x]!=row[x] for x in ("path","root_path","revision","digest","size","format")):
                raise HTTPException(409,"Indexed source metadata changed")
            fields.update(head_revision=meta["head_revision"],superseded=meta["head_revision"]!=row["revision"],
                          source_state="registered_unverified")
        except HTTPException:
            fields.update(head_revision=None,superseded=None,source_state="unavailable")
        return fields

    def list(self,pid):
        with self.engine.tx() as c:
            self.project(c,pid)
            return {"documents":[self._metadata(c,row) for row in c.execute(
                "SELECT * FROM project_documents WHERE project_id=? ORDER BY indexed_at DESC,id",(pid,))]}

    def delete(self,pid,did,confirm):
        if confirm is not True:raise HTTPException(409,"Explicit index removal confirmation required")
        with self.engine.tx() as c:
            self.project(c,pid)
            if not c.execute("SELECT 1 FROM project_documents WHERE project_id=? AND id=?",(pid,did)).fetchone():
                raise HTTPException(404,"Project document unavailable")
            c.execute("DELETE FROM project_document_chunks WHERE document_id=?",(did,))
            c.execute("DELETE FROM project_documents WHERE id=? AND project_id=?",(did,pid))
        return {"deleted":True,"source_preserved":True}

    def verified(self,c,pid,row):
        meta,key,data=self._source(c,pid,row["kind"],row["reference"],read=True)
        if key!=row["source_key"] or any(meta[k]!=row[k] for k in ("path","root_path","revision","digest","size","format")):
            raise HTTPException(409,"Indexed source metadata changed")
        try:text,basis,ranges=data if row["kind"]=="import" else extractor.extract(meta["format"],data);expected=extractor.chunks(text,ranges)
        except (ValueError,RuntimeError,OSError,UnicodeError) as error:
            raise HTTPException(409,"Indexed source extraction unavailable") from error
        if basis!=row["offset_basis"] or len(expected)!=row["chunk_count"]:
            raise HTTPException(409,"Indexed source extraction changed")
        stored=c.execute("SELECT * FROM project_document_chunks WHERE document_id=? ORDER BY ordinal",(row["id"],)).fetchall()
        if len(stored)!=len(expected):
            raise HTTPException(409,"Indexed document chunks unavailable")
        for i,(st,ch) in enumerate(zip(stored,expected)):
            if (st["ordinal"]!=i or any(st[k]!=ch[k] for k in ("start_offset","end_offset","page")) or
                self.engine.dec(st["text"])!=ch["text"]):
                raise HTTPException(409,"Indexed document chunk integrity failed")
        return meta,text,basis,expected

    def citation(self,row,meta,basis,start,end,page=None):
        return {"document_id":row["id"],"kind":row["kind"],"path":meta["path"],"revision":meta["revision"],
                "digest":meta["digest"],"start_offset":start,"end_offset":end,"offset_basis":basis,
                "head_revision":meta["head_revision"],"page":page}

    def _snapshot(self,c,pid,include):
        self.project(c,pid);items=[];stale=0;unavailable=0
        for row in c.execute("SELECT * FROM project_documents WHERE project_id=? ORDER BY id",(pid,)).fetchall():
            try:
                meta,text,basis,parts=self.verified(c,pid,row)
            except (HTTPException,ValueError,RuntimeError,OSError,InvalidToken):
                unavailable+=1;continue
            if meta["head_revision"]!=meta["revision"]:
                stale+=1
                if not include:continue
            for ch in parts:
                items.append({"citation":self.citation(row,meta,basis,ch["start_offset"],ch["end_offset"],ch["page"]),
                              "text":ch["text"]})
        return items,stale,unavailable

    def retrieve(self,pid,query,method,limit,include):
        try:query=safe_text(query)
        except ValueError as error:raise HTTPException(400,"Use a non-sensitive document query") from error
        if len(query)>200 or not _tokens(query):raise HTTPException(400,"Use a short searchable query")
        epoch=self.review.epoch()
        with self.engine.tx() as c:
            self._epoch(c,epoch)
            snapshot=self._snapshot(c,pid,include)
        items,stale,unavailable=snapshot
        texts=[r["text"] for r in items]
        provider=None
        if method=="semantic":
            if not items:raise HTTPException(409,"No eligible indexed chunks for semantic retrieval")
            def check():
                if not self.review.valid(epoch):raise HTTPException(409,"Retrieval cancelled")
            from .resource_policy import ResourceDeferred
            token=None
            try:
                if self.policy is not None:token=self.policy.try_model()
                scores,provider=local_embedding.similarity(query,texts,check,minilm_root=self.engine.root.parent/"PersonalAgentOS-semantic-model")
            except ResourceDeferred as error:
                check();raise HTTPException(503,str(error)) from error
            except (RuntimeError,ValueError,httpx.HTTPError) as error:
                check();raise HTTPException(503,"Configured local embedding provider unavailable or unsupported") from error
            finally:
                if token is not None:self.policy.release(token)
            labels={"local_minilm":"local_minilm_embeddings","local_qwen3_embeddings":"local_qwen3_embeddings",None:"local_ollama_embeddings"}
            if provider.get("provider") not in labels:raise HTTPException(503,"Unknown local embedding provider receipt")
            label=labels[provider.get("provider")]
        else:
            scores=bm25(query,texts);label="lexical_bm25"
        # Recheck all exact source associations, digest and scope before
        # returning any result (especially after local model processing).
        with self.engine.tx() as c:
            self._epoch(c,epoch)
            if self._snapshot(c,pid,include)!=snapshot:raise HTTPException(409,"Indexed source changed; retrieve again")
        ranked=sorted(range(len(items)),key=lambda i:(-scores[i],items[i]["citation"]["document_id"],items[i]["citation"]["start_offset"]))
        matches=[{**items[i],"score":round(scores[i],6)} for i in ranked if scores[i]>0][:limit]
        if provider is not None and getattr(self,"model_receipt",None) is not None:self.model_receipt(provider)
        return {"method":label,"matches":matches,"stale_documents":stale,"unavailable_documents":unavailable,
                "provider":provider,"untrusted_content":True,"executed":False}


class Selector(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    kind:Literal["workspace","artifact","import"]
    path:str|None=Field(default=None,max_length=160)
    artifact_id:str|None=Field(default=None,pattern=r"^[a-f0-9]{32}$")
    import_id:str|None=Field(default=None,pattern=r"^[a-f0-9]{32}$")
    def ref(self):
        if self.kind=="workspace" and self.path is not None and self.artifact_id is None and self.import_id is None:return self.path
        if self.kind=="artifact" and self.artifact_id is not None and self.path is None and self.import_id is None:return self.artifact_id
        if self.kind=="import" and self.import_id is not None and self.path is None and self.artifact_id is None:return self.import_id
        raise HTTPException(400,"Choose exactly one registered source selector")


class IndexInput(Selector):
    expected_digest:str=Field(pattern=r"^[a-f0-9]{64}$")
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool


class SearchInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    query:str=Field(min_length=1,max_length=200)
    method:Literal["lexical","semantic"]="lexical"
    limit:int=Field(default=5,ge=1,le=8)
    include_superseded:bool=False


def install_retrieval(app,engine,auth,review,policy=None):
    store=ProjectRetrieval(engine,review,policy)
    router=APIRouter(prefix="/api/projects/{pid}",dependencies=[Depends(auth)])
    @router.post("/imports/preview")
    async def import_preview(pid:str,request:Request):
        body=await project_imports.parse_request(request,project_imports.Input)
        return await run_in_threadpool(store.imports.preview,pid,body)
    @router.post("/imports/approve")
    async def import_approve(pid:str,request:Request):
        body=await project_imports.parse_request(request,project_imports.Approve)
        return await run_in_threadpool(store.imports.approve,pid,body)
    @router.get("/imports")
    def import_list(pid:str):return store.imports.listing(pid)
    @router.get("/imports/{ident}/download")
    def import_download(pid:str,ident:str):
        meta,data=store.imports.download(pid,ident)
        return Response(data,media_type="application/octet-stream",headers={
            "Content-Disposition":"attachment; filename="+chr(34)+meta["name"]+chr(34),
            "X-Imported-SHA256":meta["digest"],"Content-Security-Policy":"default-src 'none'; sandbox"})
    @router.delete("/imports/{ident}")
    def import_delete(pid:str,ident:str,confirm:bool=False):return store.imports.delete(pid,ident,confirm)
    @router.post("/documents/preview")
    def preview(pid:str,body:Selector):return store.preview(pid,body.kind,body.ref())
    @router.post("/documents/index")
    def index(pid:str,body:IndexInput):return store.index(pid,body.kind,body.ref(),body.expected_digest,body.approval_id,body.confirm)
    @router.get("/documents")
    def listing(pid:str):return store.list(pid)
    @router.delete("/documents/{did}")
    def delete(pid:str,did:str,confirm:bool=False):return store.delete(pid,did,confirm)
    @router.post("/retrieve")
    def retrieve(pid:str,body:SearchInput):return store.retrieve(pid,body.query,body.method,body.limit,body.include_superseded)
    app.include_router(router)
    app.state.project_retrieval=store
    return store
