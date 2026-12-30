"""One reviewed prompt -> exact public source reads -> verified local evidence reports."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Literal
import re
import threading
import time
import uuid

from fastapi import APIRouter,Depends,HTTPException
from fastapi.responses import Response
from pydantic import BaseModel,ConfigDict,Field,StrictBool

from .engine import now,safe_text
from . import artifacts,research,research_report_formats as formats,workspace_files as wf
from .browser_navigation import _scope as navigation_scope

SCOPE="project:company-source-evidence-report"
MAX_REPORTS=40
MAX_URL=280
URL=re.compile(r"https://[^\s<>\"']+")
ROLE_EMAIL=re.compile(r"(?i)(?<![\w.+-])(?:info|contact|sales|support|inquiry|inquiries|enquiry|enquiries|office|trade|export|exports|import|imports|procurement|purchasing|purchase|business|hello|careers|hr)@[a-z0-9](?:[a-z0-9.-]{0,230})\.[a-z]{2,24}(?![\w-])")
PHONE=re.compile(r"(?i)\b(?:phone|telephone|tel\.?|contact number|call us|office phone)\s*:?\s*(\+[0-9][0-9 ().-]{6,24}[0-9])(?![0-9])")
NOTE="TLS fetched source only; claims, contacts and buyer demand not independently verified."


class ReportInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    prompt:str=Field(min_length=1,max_length=1800)
    company:str|None=Field(default=None,min_length=1,max_length=100)
    urls:list[str]|None=Field(default=None,min_length=1,max_length=4)
    formats:list[Literal["xlsx","pdf","docx"]]|None=Field(default=None,min_length=1,max_length=3)
    discovery_id:str|None=Field(default=None,pattern=r"^[a-f0-9]{32}$")


class RunInput(ReportInput):
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool


class BatchReportInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    prompt:str=Field(min_length=1,max_length=7500)


class BatchRunInput(BatchReportInput):
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool


def normalize_batch(body):
    """One question and exact label | URL per company, no inferred identities."""
    lines=[line.strip() for line in body.prompt.splitlines() if line.strip()]
    if not 3<=len(lines)<=21 or not lines[0].casefold().startswith("question:"):
        raise HTTPException(400,"Use Question: ... followed by 2-20 Company | https://... lines")
    try:
        question=safe_text(lines[0].split(":",1)[1])
        if len(question)>500 or URL.search(question):raise ValueError()
        labels=[];urls=[]
        for line in lines[1:]:
            if line.count("|")!=1:raise ValueError()
            label,url=(p.strip() for p in line.split("|"))
            label=safe_text(label)
            if len(label)>100 or len(url)>MAX_URL or any(ch in label for ch in "\r\n\t"):raise ValueError()
            exact,_,_=navigation_scope(url)
            if len(exact)>MAX_URL:raise ValueError()
            labels.append(label);urls.append(exact)
        if len(set(x.casefold() for x in labels))!=len(labels) or len(set(urls))!=len(urls):raise ValueError()
    except ValueError:raise HTTPException(400,"Use unique non-sensitive company labels and exact distinct simple public HTTPS URLs") from None
    return {"company":"Multi-company source evidence","question":question,"sources":urls,"company_labels":labels,
            "formats":["xlsx"],"report_version":2,"batch_mode":True}


def normalize(body):
    # Nothing in the prompt other than exact explicitly reviewed URLs can
    # trigger network. The remaining words are local lexical selection only.
    found=URL.findall(body.prompt)
    if "http://" in body.prompt.casefold():raise HTTPException(400,"Only exact HTTPS source URLs")
    if not found and not body.urls:raise HTTPException(400,"Include one to four exact public HTTPS source URLs")
    chosen=body.urls if body.urls is not None else found
    if not 1<=len(chosen)<=4:raise HTTPException(400,"Provide one to four exact source URLs")
    def canonical(items):
        out=[]
        for url in items:
            if not isinstance(url,str) or len(url)>MAX_URL:
                raise HTTPException(400,"Exact source URL exceeds reviewed limit")
            try:exact,_,_=navigation_scope(url)
            except ValueError as error:raise HTTPException(400,"Only exact simple public HTTPS host/path URLs") from error
            if len(exact)>MAX_URL:raise HTTPException(400,"Exact source URL exceeds reviewed limit")
            out.append(exact)
        if len(set(out))!=len(out):raise HTTPException(400,"Duplicate source URLs")
        return out
    urls=canonical(chosen)
    if found and body.urls is not None and canonical(found)!=urls:
        raise HTTPException(400,"Prompt and selected URLs must match exactly")
    line=re.search(r"(?im)^[ \t]*(?:company|organization):[ \t]*([^\r\n]+)",body.prompt)
    explicit=line.group(1).strip() if line else None
    if body.company and explicit and body.company.strip()!=explicit:
        raise HTTPException(400,"Company label is ambiguous")
    label=body.company or explicit
    if not label:raise HTTPException(400,"Supply a Company: label or explicit company field")
    question=URL.sub("",body.prompt)
    question=re.sub(r"(?im)^[ \t]*(?:company|organization):[ \t]*[^\r\n]+","",question).strip()
    question=re.sub(r"(?im)^\s*sources:\s*$","",question).strip()
    if not question:question="Research the supplied company sources"
    try:
        label=safe_text(label);question=safe_text(question)
    except ValueError as error:raise HTTPException(400,"Use a non-sensitive company label and question") from error
    if len(label)>100 or any(ch in label for ch in "\r\n\t") or len(question)>500:
        raise HTTPException(400,"Company or research question too long")
    selected=body.formats if body.formats is not None else ["xlsx","pdf"]
    if len(set(selected))!=len(selected):raise HTTPException(400,"Duplicate report formats")
    result={"company":label,"question":question,"sources":urls,
            "formats":[name for name in ("xlsx","pdf","docx") if name in selected],"report_version":2}
    if body.discovery_id is not None:result["discovery_id"]=body.discovery_id
    return result


def _contact(excerpt,regex,group=0):
    for match in regex.finditer(excerpt):
        value=match.group(group)
        if regex is PHONE and not 7<=sum(ch.isdigit() for ch in value)<=15:continue
        if regex is ROLE_EMAIL and (len(value)>254 or ".." in value):continue
        return {"value":value,"start_offset":match.start(group),"end_offset":match.end(group),
                "status":"published_in_retained_excerpt_not_verified"}
    return None


def _evidence(excerpt,question):
    # Deterministic literal contiguous quote, no synthesis or following page
    # instructions. When there is no keyword hit, label context only.
    terms={x.casefold() for x in re.findall(r"\w+",question) if len(x)>2 and x.casefold()
           not in {"the","and","for","with","from","company","sources","research","find","give"}}
    candidates=[]
    for match in re.finditer(r"[^.!?]+(?:[.!?]|$)",excerpt):
        raw=match.group()
        left=len(raw)-len(raw.lstrip())
        value=raw.strip()
        if not value:continue
        start=match.start()+left
        score=len(terms & {x.casefold() for x in re.findall(r"\w+",value)})
        candidates.append((score,start,value))
    if not candidates:return None
    score,start,value=max(candidates,key=lambda x:(x[0],-x[1]))
    # If the matching keyword is late in a lengthy sentence, preserve the
    # literal local window rather than claiming a cropped-out keyword.
    value=value[:260]
    hits=terms & {x.casefold() for x in re.findall(r"\w+",value)}
    return {"text":value,"start_offset":start,"end_offset":start+len(value),
            "matched_terms":sorted(hits),"relevance":"keyword_hit" if hits else "source_context_only"}


class ResearchReports:
    def __init__(self,engine,review):
        self.engine=engine;self.review=review
        self.slot=threading.BoundedSemaphore(1)
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_research_reports(
                id TEXT PRIMARY KEY,project_id TEXT NOT NULL,request BLOB NOT NULL,status TEXT NOT NULL,
                evidence BLOB NOT NULL,xlsx_id TEXT,pdf_id TEXT,created_at TEXT NOT NULL,completed_at TEXT)""")
            if "docx_id" not in {r["name"] for r in c.execute("PRAGMA table_info(project_research_reports)")}:
                c.execute("ALTER TABLE project_research_reports ADD COLUMN docx_id TEXT")
            c.execute("CREATE INDEX IF NOT EXISTS project_research_reports_scope ON project_research_reports(project_id,id)")
            c.execute("UPDATE project_research_reports SET status='interrupted',completed_at=? WHERE status='running'",(now(),))

    def _project(self,c,pid):
        if not re.fullmatch(r"[a-f0-9]{32}",pid) or not c.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
            raise HTTPException(404,"Project unavailable")

    def _discovery(self,c,pid,scope):
        did=scope.get("discovery_id")
        if did is None:return
        row=c.execute("SELECT status,request,result FROM project_source_discoveries WHERE project_id=? AND id=?",(pid,did)).fetchone()
        if not row:raise HTTPException(404,"Project source discovery unavailable")
        if row["status"]!="fetched":raise HTTPException(409,"Only fetched seed discovery may support sources")
        request=json.loads(self.engine.dec(row["request"]))
        result=json.loads(self.engine.dec(row["result"]))
        allowed={request["url"],*(x["url"] for x in result.get("candidates",[]))}
        if not set(scope["sources"])<=allowed:
            raise HTTPException(403,"Selected source not part of this project discovery; review it independently")

    def _epoch(self,c,epoch):
        if self.engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
            raise HTTPException(409,"Research report cancelled")

    def preview(self,pid,body):
        scope=normalize_batch(body) if isinstance(body,BatchReportInput) else normalize(body)
        with self.engine.tx() as c:self._project(c,pid);self._discovery(c,pid,scope)
        return {"scope":scope,"approval_required":True,"network_used":False,"executed":False,
                **self.review.issue(SCOPE,{"project_id":pid,"scope":scope})}

    def _fetch(self,scope,epoch,on_row=None):
        deadline=time.monotonic()+(150 if scope.get("batch_mode") else 30)
        sources=[]
        stopped=lambda:not self.review.valid(epoch)
        for i,url in enumerate(scope["sources"],1):
            row={"id":f"S{i}","url":url}
            if stopped():
                row.update(status="not_attempted",note="Emergency STOP; request not started")
            elif time.monotonic()>=deadline:
                row.update(status="not_attempted",note="Research time budget exhausted")
            else:
                try:
                    result=research._research_single(url,min(deadline,time.monotonic()+research.TIMEOUT_SECONDS),should_stop=stopped)
                    if stopped():
                        row.update(status="discarded",note="STOP; in-flight source result discarded")
                    else:
                        if (result.get("url")!=url or result.get("status")!="fetched" or
                            not isinstance(result.get("excerpt"),str) or len(result["excerpt"])>4000 or
                            not isinstance(result.get("title"),str) or len(result["title"])>300 or
                            not isinstance(result.get("fetched_at_utc"),str) or len(result["fetched_at_utc"])>50):
                            raise RuntimeError("Invalid reviewed source response")
                        excerpt=result["excerpt"]
                        evidence=_evidence(excerpt,scope["question"])
                        email=_contact(excerpt,ROLE_EMAIL);phone=_contact(excerpt,PHONE,1)
                        row.update(status="fetched",title=result["title"],excerpt=excerpt,
                            excerpt_sha256=hashlib.sha256(excerpt.encode()).hexdigest(),
                            fetched_at_utc=result["fetched_at_utc"],evidence=evidence,email=email,phone=phone,
                            note=NOTE+(" Context only, no keyword hit." if evidence and not evidence["matched_terms"] else ""))
                        raw_hash=result.get("raw_body_sha256")
                        raw_bytes=result.get("raw_body_bytes")
                        if re.fullmatch(r"[a-f0-9]{64}",str(raw_hash)) and type(raw_bytes) is int and 0<=raw_bytes<=research.MAX_BYTES:
                            row.update(raw_body_sha256=raw_hash,raw_body_bytes=raw_bytes)
                except research._ResearchStopped:
                    row.update(status="not_attempted",note="Emergency STOP; request not started")
                except ValueError:
                    row.update(status="blocked",note="Destination or response blocked by research safety policy")
                except (OSError,RuntimeError,UnicodeError):
                    row.update(status="failed",note="Source could not be fetched within approved limits")
            if scope.get("batch_mode"):
                # Compare a supplied company name to the returned page title
                # without claiming that corporate filings or current demand were independently validated.
                label=scope["company_labels"][i-1]
                row["company_label"]=label
                if row.get("status")=="fetched":
                    normalized=lambda x:re.sub(r"[^a-z0-9]","",x.casefold())
                    row["label_in_page_title"]=normalized(label) in normalized(row["title"])
                    row["note"]+=" Label matched returned title." if row["label_in_page_title"] else " Requested company label not independently matched to page title."
            sources.append(row)
            if on_row:on_row(sources)
        return sources

    def _report_row(self,c,pid,rid):
        self._project(c,pid)
        row=c.execute("SELECT * FROM project_research_reports WHERE project_id=? AND id=?",(pid,rid)).fetchone()
        if not row:raise HTTPException(404,"Project report unavailable")
        return row

    def _artifact_metadata(self,c,row,kind):
        aid=row[kind+"_id"]
        if not aid:return None
        art=c.execute("SELECT id,name,mime_type,size,digest FROM artifacts WHERE id=?",(aid,)).fetchone()
        if not art:return None
        base=f"/api/projects/{row['project_id']}/research-reports/{row['id']}"
        return {"id":aid,"name":art["name"],"sha256":art["digest"],"size":art["size"],
                "content_verified_at_generation":True,"preview_path":base+"/preview/"+kind,"download_path":base+"/download/"+kind}

    def _public(self,c,row,full=True):
        scope=json.loads(self.engine.dec(row["request"]))
        data=json.loads(self.engine.dec(row["evidence"]))
        result={"id":row["id"],"project_id":row["project_id"],"scope":scope,"status":row["status"],
                "created_at":row["created_at"],"completed_at":row["completed_at"],
                "fetched_count":sum(s.get("status")=="fetched" for s in data.get("sources",[])),
                "requested_count":len(scope["sources"]),
                "artifacts":{k:self._artifact_metadata(c,row,k) for k in scope["formats"]},
                "verification_note":NOTE,"untrusted_content":True,"outreach_sent":False,
                "network_used":data.get("network_attempted",any(s.get("status") in {"fetched","failed","blocked","discarded"} for s in data.get("sources",[])))}
        if full:result["sources"]=data.get("sources",[]);result["error"]=data.get("error")
        return result

    def _finish(self,c,pid,rid,status,data,xlsx=None,pdf=None,docx=None):
        c.execute("UPDATE project_research_reports SET status=?,evidence=?,xlsx_id=?,pdf_id=?,docx_id=?,completed_at=? WHERE project_id=? AND id=?",
                  (status,self.engine.enc(json.dumps(data,ensure_ascii=False)),xlsx,pdf,docx,now(),pid,rid))

    def run(self,pid,body):
        scope=normalize_batch(body) if isinstance(body,BatchReportInput) else normalize(body)
        if not self.slot.acquire(blocking=False):raise HTTPException(429,"Research report busy")
        try:
            with self.engine.tx() as c:
                self._project(c,pid);self._discovery(c,pid,scope)
                if c.execute("SELECT COUNT(*) FROM project_research_reports WHERE project_id=?",(pid,)).fetchone()[0]>=MAX_REPORTS:
                    raise HTTPException(409,"Project report limit reached")
            epoch=self.review.consume(body.approval_id,SCOPE,{"project_id":pid,"scope":scope},body.confirm)
            rid=uuid.uuid4().hex
            with self.engine.tx() as c:
                self._project(c,pid);self._epoch(c,epoch);self._discovery(c,pid,scope)
                c.execute("INSERT INTO project_research_reports(id,project_id,request,status,evidence,xlsx_id,pdf_id,created_at,completed_at,docx_id) VALUES(?,?,?,?,?,NULL,NULL,?,NULL,NULL)",
                          (rid,pid,self.engine.enc(json.dumps(scope,ensure_ascii=False)),"running",
                           self.engine.enc("{}"),now()))
            def checkpoint(rows):
                # Scope-bound durable progress; never publish a completed artifact until all verified.
                if not scope.get("batch_mode") or not self.review.valid(epoch):return
                with self.engine.tx() as c:
                    if self.engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:return
                    c.execute("UPDATE project_research_reports SET evidence=? WHERE id=? AND project_id=? AND status='running'",
                              (self.engine.enc(json.dumps({"sources":rows,"network_attempted":True},ensure_ascii=False)),rid,pid))
            sources=self._fetch(scope,epoch,checkpoint if scope.get("batch_mode") else None)
            data={"sources":sources,"network_attempted":any(s["status"] in {"fetched","failed","blocked","discarded"} for s in sources)}
            if not self.review.valid(epoch):
                with self.engine.tx() as c:
                    self._finish(c,pid,rid,"cancelled",{"sources":[],"network_attempted":data["network_attempted"],"error":"Emergency STOP; results discarded"})
                    return self._public(c,self._report_row(c,pid,rid))
            count=sum(s["status"]=="fetched" for s in sources)
            status="fetched" if count==len(sources) else "partial" if count else "failed"
            created=[]
            try:
                expected=formats.render(scope,sources)
                generated=formats.generate(expected,scope["formats"])
                ids={}
                with self.engine.tx() as c:
                    self._epoch(c,epoch)
                    for kind in scope["formats"]:
                        aid=uuid.uuid4().hex
                        task_kind={"xlsx":"spreadsheet","pdf":"pdf","docx":"document"}[kind]
                        target=self.engine.artifact_root/(aid+"."+kind)
                        if target.exists():raise RuntimeError("Unexpected artifact ID collision")
                        raw,verification=generated[kind]
                        created.append((target,raw))
                        artifact=artifacts.create_artifact(self.engine.root,aid,task_kind,expected["title"],
                             expected[{"xlsx":"csv","pdf":"pdf_body","docx":"docx_body"}[kind]])
                        if artifact["path"]!=target or artifact["size"]!=len(raw) or target.read_bytes()!=raw:
                            raise RuntimeError("Generated artifact readback failed")
                        descriptor=self.engine.enc(f"Project research evidence report {kind}")
                        digest=hashlib.sha256(raw).hexdigest()
                        request_hash=hmac.new(self.engine.key_material,("research-report:"+rid+kind).encode(),hashlib.sha256).hexdigest()
                        c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",(aid,descriptor,descriptor,task_kind,"completed",
                                  self.engine.enc("Verified local report artifact"),now(),None,None,request_hash))
                        c.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?,?)",(aid,aid,artifact["name"],artifact["mime_type"],
                                  len(raw),now(),target.name,digest))
                        ids[kind]=aid
                    data["pdf_omissions"]=expected["pdf_omissions"]
                    self._finish(c,pid,rid,status,data,ids.get("xlsx"),ids.get("pdf"),ids.get("docx"))
                    return self._public(c,self._report_row(c,pid,rid))
            except (ValueError,RuntimeError,OSError,HTTPException) as error:
                # Rollback cannot remove files already atomically published;
                # delete only this operation's random, exact verified files.
                for target,raw in created:
                    try:
                        if target.parent==self.engine.artifact_root and wf._regular(target.lstat()) and target.read_bytes()==raw:
                            target.unlink()
                    except OSError:pass
                with self.engine.tx() as c:
                    cancelled=self.engine._stopped(c) or c.execute(
                        "SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch
                    self._finish(c,pid,rid,"cancelled" if cancelled else "artifact_failed",
                         {"sources":[] if cancelled else sources,"network_attempted":data["network_attempted"],"error":"Emergency STOP; results discarded" if cancelled else "Report generation/readback failed; no artifacts registered"})
                    return self._public(c,self._report_row(c,pid,rid))
        finally:self.slot.release()

    def list(self,pid):
        with self.engine.tx() as c:
            self._project(c,pid)
            return {"reports":[self._public(c,row,False) for row in c.execute(
                "SELECT * FROM project_research_reports WHERE project_id=? ORDER BY rowid DESC",(pid,))]}

    def get(self,pid,rid):
        with self.engine.tx() as c:return self._public(c,self._report_row(c,pid,rid))

    def read_artifact(self,pid,rid,kind):
        if kind not in ("pdf","xlsx","docx"):raise HTTPException(404,"Report format unavailable")
        with self.engine.tx() as c:
            row=self._report_row(c,pid,rid);aid=row[kind+"_id"]
            if not aid:raise HTTPException(404,"Verified report artifact unavailable")
            art=c.execute("SELECT * FROM artifacts WHERE id=?",(aid,)).fetchone()
            if not art or art["name"]!=aid+"."+kind or art["path"]!=art["name"] or not 1<=art["size"]<=512*1024:
                raise HTTPException(409,"Report artifact integrity metadata invalid")
            path=self.engine.artifact_root/art["path"]
            try:
                if not wf._directory(self.engine.artifact_root.lstat()) or self.engine.artifact_root.resolve()!=self.engine.artifact_root:
                    raise RuntimeError("Unsafe report artifact directory")
                before=path.lstat()
                if not wf._regular(before) or before.st_size!=art["size"]:raise RuntimeError("Unsafe report artifact")
                fd=os.open(path,os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0))
                try:
                    info=os.fstat(fd)
                    if not wf._regular(info) or (info.st_dev,info.st_ino)!=(before.st_dev,before.st_ino):
                        raise RuntimeError("Report artifact identity changed")
                    with os.fdopen(fd,"rb",closefd=False) as handle:raw=handle.read(art["size"]+1)
                finally:os.close(fd)
                if len(raw)!=art["size"] or hashlib.sha256(raw).hexdigest()!=art["digest"]:
                    raise RuntimeError("Report artifact digest mismatch")
                expected=formats.render(json.loads(self.engine.dec(row["request"])),json.loads(self.engine.dec(row["evidence"]))["sources"])
                preview={"xlsx":formats.xlsx_read,"pdf":formats.pdf_read,"docx":formats.docx_read}[kind](raw,expected)
            except (ValueError,RuntimeError,OSError) as error:
                raise HTTPException(409,"Report artifact read-back verification failed") from error
            return raw,art["name"],art["mime_type"],preview


def install_research_reports(app,engine,auth,review):
    from .project_source_discovery import install_source_discoveries
    install_source_discoveries(app,engine,auth,review)
    store=ResearchReports(engine,review)
    app.state.project_research_reports=store
    router=APIRouter(prefix="/api/projects/{pid}/research-reports",dependencies=[Depends(auth)])
    @router.post("/preview")
    def preview(pid:str,body:ReportInput):return store.preview(pid,body)
    @router.post("/run")
    def run(pid:str,body:RunInput):return store.run(pid,body)
    @router.post("/batch/preview")
    def batch_preview(pid:str,body:BatchReportInput):return store.preview(pid,body)
    @router.post("/batch/run")
    def batch_run(pid:str,body:BatchRunInput):return store.run(pid,body)
    @router.get("")
    def listing(pid:str):return store.list(pid)
    @router.get("/{rid}")
    def get(pid:str,rid:str):return store.get(pid,rid)
    @router.get("/{rid}/preview/{kind}")
    def artifact_preview(pid:str,rid:str,kind:str):return store.read_artifact(pid,rid,kind)[3]
    @router.get("/{rid}/download/{kind}")
    def download(pid:str,rid:str,kind:str):
        raw,name,mime,_=store.read_artifact(pid,rid,kind)
        return Response(content=raw,media_type=mime,headers={"Content-Disposition":f'attachment; filename="{name}"',"X-Content-Type-Options":"nosniff"})
    app.include_router(router)
