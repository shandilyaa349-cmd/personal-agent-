"""One reviewed public seed page -> exact, unfetched same-host link candidates."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import uuid
from urllib.parse import urljoin,urlsplit,quote_plus
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictBool

from .engine import now,safe_text
from . import research
from .browser_navigation import _scope as navigation_scope

SCOPE="project:public-source-discovery"
MAX_DISCOVERIES=30
MAX_CANDIDATES=16
MAX_URL=280


class DiscoveryInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    url:str=Field(min_length=1,max_length=MAX_URL)
    question:str=Field(default="Find company about, products, procurement and contact pages",min_length=1,max_length=300)


class DiscoveryRun(DiscoveryInput):
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool


_REGISTRY_HOST="find-and-update.company-information.service.gov.uk"
class RegistrySearchInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    query:str=Field(min_length=2,max_length=80)
class RegistrySearchRun(RegistrySearchInput):
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool

def registry_scope(body):
    try:q=safe_text(body.query)
    except ValueError:raise HTTPException(400,"Use non-sensitive company search words") from None
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .&'()-]{1,79}",q) or not any(ch.isalpha() for ch in q):
        raise HTTPException(400,"Use a public company name or topic, not credentials or personal identifiers")
    path="/search/companies?q="+quote_plus(q,safe="")
    return {"url":"https://"+_REGISTRY_HOST+path,"host":_REGISTRY_HOST,"question":q,"method":"GET",
            "candidate_policy":"exact_registry_company_links_only","follow_links":False,"registry_search":True}

def _registry_fetch(scope,stopped):
    """Only internally formed one-query Companies House public search GET."""
    expected=registry_scope(RegistrySearchInput(query=scope["question"]))
    if scope!=expected:raise ValueError("Invalid registry search scope")
    deadline=time.monotonic()+research.TIMEOUT_SECONDS
    research._check_stop(stopped)
    ip=research._resolve(_REGISTRY_HOST,deadline)
    research._check_stop(stopped)
    path="/search/companies?q="+quote_plus(scope["question"],safe="")
    with research._connect(_REGISTRY_HOST,ip,deadline) as sock:
        research._check_stop(stopped)
        sock.settimeout(research._remaining(deadline))
        sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {_REGISTRY_HOST}\r\n"
                      "User-Agent: PersonalAgentOS (read-only company registry search)\r\n"
                      "Accept: text/html, application/xhtml+xml\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n").encode("ascii"))
        raw=research._response(sock,deadline)
    research._check_stop(stopped)
    html=raw.decode("utf8",errors="replace")
    parser=research._Text();parser.feed(html);parser.close()
    links=research._Links();links.feed(html);links.close()
    from datetime import datetime,timezone
    return {"url":scope["url"],"title":research._clean(parser.title,300),"excerpt":research._clean(parser.body,4000),"status":"fetched",
            "fetched_at_utc":datetime.now(timezone.utc).isoformat(),"raw_body_sha256":hashlib.sha256(raw).hexdigest(),
            "links":links.items,"links_truncated":links.total>len(links.items)}

def registry_candidates(scope,links):
    if not isinstance(links,list) or len(links)>128:raise RuntimeError("Invalid registry result links")
    results=[];seen=set()
    for item in links:
        if not isinstance(item,dict):continue
        href=item.get("href");label=item.get("label")
        if not isinstance(href,str) or not isinstance(label,str) or not label.strip() or len(label)>160:continue
        if href.startswith("https://"+_REGISTRY_HOST+"/"):href=href[len("https://"+_REGISTRY_HOST):]
        if not re.fullmatch(r"/company/[A-Z0-9]{8}",href) or href in seen:continue
        if any(ord(c)<32 or 127<=ord(c)<=159 for c in label):continue
        seen.add(href)
        results.append({"url":"https://"+_REGISTRY_HOST+href,"label":label,"href":href,
                        "seed_url":scope["url"],"status":"unfetched","needs_new_approval":True,"untrusted_content":True})
    return results[:20],len(results)>20


def scope_of(body):
    try:exact,host,_=navigation_scope(body.url);question=safe_text(body.question)
    except (ValueError,UnicodeError) as error:
        raise HTTPException(400,"Use an exact simple public HTTPS seed and non-sensitive question") from error
    if len(exact)>MAX_URL or len(question)>300:
        raise HTTPException(400,"Seed or question exceeds reviewed limit")
    return {"url":exact,"host":host,"question":question,"method":"GET",
            "candidate_policy":"same_host_only","follow_links":False}


def candidates(scope,links):
    if not isinstance(links,list) or len(links)>128:raise RuntimeError("Invalid bounded source links")
    terms={x.casefold() for x in re.findall(r"\w+",scope["question"]) if len(x)>2}
    common={"about","contact","company","products","procurement","suppliers","sourcing","business","trade"}
    seen=set();results=[]
    for i,link in enumerate(links):
        if type(link) is not dict or set(link)!={"href","label"}:continue
        href,label=link["href"],link["label"]
        if (not isinstance(href,str) or not 1<=len(href)<=512 or not href.isascii()
            or href!=href.strip() or any(ord(c)<=32 or ord(c)>=127 for c in href)
            or any(x in href for x in ("?","#","%","\\")) or href.startswith("//")):
            continue
        try:partial=urlsplit(href)
        except ValueError:continue
        if partial.scheme and partial.scheme!="https":continue
        if any(x in {".",".."} for x in partial.path.split("/")):continue
        try:exact,host,path=navigation_scope(urljoin(scope["url"],href))
        except (ValueError,UnicodeError):continue
        if host!=scope["host"] or exact==scope["url"] or exact in seen or len(exact)>MAX_URL:continue
        seen.add(exact)
        if not isinstance(label,str) or len(label)>160 or any(ord(c)<32 or 127<=ord(c)<=159 for c in label):
            label=""
        tokens={x.casefold() for x in re.findall(r"\w+",label+" "+path)}
        score=len(terms&tokens)*3+len(common&tokens)
        results.append((score,i,{"url":exact,"label":label or path,"href":href,
                                  "seed_url":scope["url"],"status":"unfetched",
                                  "needs_new_approval":True,"untrusted_content":True}))
    results.sort(key=lambda item:(-item[0],item[1]))
    return [item[2] for item in results[:MAX_CANDIDATES]],len(results)>MAX_CANDIDATES


class SourceDiscoveries:
    def __init__(self,engine,review):
        self.engine=engine;self.review=review;self.slot=threading.BoundedSemaphore(1)
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_source_discoveries(
                    id TEXT PRIMARY KEY,project_id TEXT NOT NULL,request BLOB NOT NULL,
                    status TEXT NOT NULL,result BLOB NOT NULL,created_at TEXT NOT NULL,completed_at TEXT)""")
            c.execute("CREATE INDEX IF NOT EXISTS project_source_discovery_scope ON project_source_discoveries(project_id,id)")
            c.execute("UPDATE project_source_discoveries SET status='interrupted',completed_at=? WHERE status='running'",(now(),))

    def _project(self,c,pid):
        if not re.fullmatch(r"[a-f0-9]{32}",pid) or not c.execute("SELECT 1 FROM projects WHERE id=?",(pid,)).fetchone():
            raise HTTPException(404,"Project unavailable")

    def _epoch(self,c,epoch):
        if self.engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
            raise HTTPException(409,"Source discovery cancelled")

    def preview(self,pid,body):
        scope=registry_scope(body) if isinstance(body,RegistrySearchInput) else scope_of(body)
        with self.engine.tx() as c:self._project(c,pid)
        return {"scope":scope,"approval_required":True,"network_used":False,"executed":False,
                **self.review.issue(SCOPE,{"project_id":pid,"scope":scope})}

    def run(self,pid,body):
        scope=registry_scope(body) if isinstance(body,RegistrySearchInput) else scope_of(body)
        if not self.slot.acquire(blocking=False):raise HTTPException(429,"Source discovery busy")
        try:
            with self.engine.tx() as c:
                self._project(c,pid)
                if c.execute("SELECT COUNT(*) FROM project_source_discoveries WHERE project_id=?",(pid,)).fetchone()[0]>=MAX_DISCOVERIES:
                    raise HTTPException(409,"Project source discovery limit reached")
            epoch=self.review.consume(body.approval_id,SCOPE,{"project_id":pid,"scope":scope},body.confirm)
            did=uuid.uuid4().hex
            with self.engine.tx() as c:
                self._project(c,pid);self._epoch(c,epoch)
                c.execute("INSERT INTO project_source_discoveries VALUES(?,?,?,?,?,?,NULL)",
                          (did,pid,self.engine.enc(json.dumps(scope)),"running",self.engine.enc("{}"),now()))
            stopped=lambda:not self.review.valid(epoch)
            status="failed";result={"candidates":[],"network_attempted":False}
            try:
                if stopped():raise research._ResearchStopped("STOP")
                result["network_attempted"]=True
                fetched=_registry_fetch(scope,stopped) if scope.get("registry_search") else research._research_single(scope["url"],time.monotonic()+research.TIMEOUT_SECONDS,
                                                 should_stop=stopped,collect_links=True)
                if stopped():raise research._ResearchStopped("STOP")
                if (fetched.get("url")!=scope["url"] or fetched.get("status")!="fetched"
                    or not re.fullmatch(r"[0-9a-f]{64}",str(fetched.get("raw_body_sha256","")))
                    or not isinstance(fetched.get("excerpt"),str) or len(fetched["excerpt"])>4000
                    or not isinstance(fetched.get("title"),str) or len(fetched["title"])>300
                    or not isinstance(fetched.get("fetched_at_utc"),str) or len(fetched["fetched_at_utc"])>50):
                    raise RuntimeError("Invalid seed source result")
                links,truncated=(registry_candidates if scope.get("registry_search") else candidates)(scope,fetched.get("links"))
                result.update(seed={"url":scope["url"],"title":fetched["title"],"fetched_at_utc":fetched["fetched_at_utc"],
                                    "raw_body_sha256":fetched["raw_body_sha256"],
                                    "excerpt_sha256":hashlib.sha256(fetched["excerpt"].encode()).hexdigest()},
                              candidates=links,truncated=truncated or fetched.get("links_truncated") is True)
                status="fetched"
            except research._ResearchStopped:
                status="cancelled";result={"candidates":[],"network_attempted":result["network_attempted"],
                                            "error":"Emergency STOP; seed result discarded"}
            except ValueError:
                status="blocked";result["error"]="Seed URL blocked by research safety policy"
            except (RuntimeError,OSError,UnicodeError):
                result["error"]="Seed page unavailable inside reviewed limits"
            with self.engine.tx() as c:
                self._project(c,pid)
                if self.engine._stopped(c) or c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=epoch:
                    status="cancelled";result={"candidates":[],"network_attempted":result["network_attempted"],
                                              "error":"Emergency STOP; seed result discarded"}
                c.execute("UPDATE project_source_discoveries SET status=?,result=?,completed_at=? WHERE project_id=? AND id=?",
                          (status,self.engine.enc(json.dumps(result,ensure_ascii=False)),now(),pid,did))
                return self._public(c.execute("SELECT * FROM project_source_discoveries WHERE id=? AND project_id=?",(did,pid)).fetchone())
        finally:self.slot.release()

    def _public(self,row):
        scope=json.loads(self.engine.dec(row["request"]))
        result=json.loads(self.engine.dec(row["result"]))
        return {"id":row["id"],"project_id":row["project_id"],"scope":scope,"status":row["status"],
                "created_at":row["created_at"],"completed_at":row["completed_at"],**result,
                "followed_links":False,"untrusted_content":True,"verification_note":
                "Seed page fetched only if shown; candidate links are unfetched and unverified. Explicit new report approval required."}

    def list(self,pid):
        with self.engine.tx() as c:
            self._project(c,pid)
            return {"discoveries":[self._public(row) for row in c.execute(
                "SELECT * FROM project_source_discoveries WHERE project_id=? ORDER BY rowid DESC",(pid,))]}

    def get(self,pid,did):
        with self.engine.tx() as c:
            self._project(c,pid)
            row=c.execute("SELECT * FROM project_source_discoveries WHERE project_id=? AND id=?",(pid,did)).fetchone()
            if not row:raise HTTPException(404,"Project source discovery unavailable")
            return self._public(row)


def install_source_discoveries(app,engine,auth,review):
    store=SourceDiscoveries(engine,review)
    app.state.project_source_discoveries=store
    router=APIRouter(prefix="/api/projects/{pid}/source-discoveries",dependencies=[Depends(auth)])
    @router.post("/preview")
    def preview(pid:str,body:DiscoveryInput):return store.preview(pid,body)
    @router.post("/run")
    def run(pid:str,body:DiscoveryRun):return store.run(pid,body)
    @router.post("/registry/preview")
    def registry_preview(pid:str,body:RegistrySearchInput):return store.preview(pid,body)
    @router.post("/registry/run")
    def registry_run(pid:str,body:RegistrySearchRun):return store.run(pid,body)
    @router.get("")
    def listing(pid:str):return store.list(pid)
    @router.get("/{did}")
    def get(pid:str,did:str):return store.get(pid,did)
    app.include_router(router)
