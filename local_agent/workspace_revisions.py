"""Owner-approved immutable copy-on-write revisions of registered text files only."""
from __future__ import annotations
import difflib
import hashlib
import json
from pathlib import Path
import secrets
import threading
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from . import workspace_files as wf
from .engine import now, safe_text


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1,max_length=160)
    expected_head_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    text: str | None = Field(default=None,max_length=2000)
    restore_revision: int | None = Field(default=None,ge=1,le=1000)


class ApproveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1,max_length=160)
    expected_head_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    approval_id: str = Field(min_length=32,max_length=80)
    confirm: bool = Field(strict=True)


class WorkspaceRevisions:
    """Text versions are new exclusive files. Never overwrite/delete a registered file."""

    def __init__(self,engine,*,clock=time.monotonic):
        self.engine=engine
        self.clock=clock
        self.lock=threading.RLock()
        self.pending={}
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS workspace_revisions(
                root_path TEXT COLLATE NOCASE NOT NULL,revision INTEGER NOT NULL,
                file_path TEXT UNIQUE COLLATE NOCASE NOT NULL,created_at TEXT NOT NULL,
                restored_from INTEGER, PRIMARY KEY(root_path,revision))""")

    def invalidate(self):
        with self.lock:self.pending.clear()

    def _registered(self,c,path):
        try:wf.validate_path(path)
        except ValueError:raise HTTPException(400,"Invalid registered workspace path") from None
        row=c.execute("SELECT * FROM workspace_files WHERE path=?",(path,)).fetchone()
        if row is None:raise HTTPException(404,"Registered workspace file not found")
        return row

    def _read(self,c,path):
        row=self._registered(c,path)
        try:
            text=wf.read_file(self.engine.file_root,row["path"],row["size"],row["digest"])
        except (RuntimeError,OSError,ValueError,UnicodeError):
            raise HTTPException(409,"Registered file integrity or safety check failed") from None
        return row,text

    def _history(self,c,path):
        base=self._registered(c,path)
        existing=c.execute("SELECT root_path FROM workspace_revisions WHERE file_path=?",(base["path"],)).fetchone()
        root=existing["root_path"] if existing else base["path"]
        entries=c.execute("""SELECT r.root_path,r.revision,r.file_path,r.created_at,r.restored_from,w.size,w.digest
                         FROM workspace_revisions r JOIN workspace_files w ON w.path=r.file_path
                         WHERE r.root_path=? ORDER BY revision""",(root,)).fetchall()
        if not entries:
            r=self._registered(c,root)
            result=[{"root_path":root,"revision":1,"file_path":r["path"],"created_at":r["created_at"],
                     "restored_from":None,"size":r["size"],"digest":r["digest"]}]
        else:result=[dict(r) for r in entries]
        return root,result

    def history(self,path):
        with self.engine.tx() as c:
            root,entries=self._history(c,path)
            head=entries[-1]
            _,text=self._read(c,head["file_path"])
            return {"root_path":root,"versions":entries,"head":head,"head_text":text,
                    "untrusted_content":True,"scope":"registered app-owned text revisions"}

    def search(self,q):
        try:query=safe_text(q)
        except ValueError:raise HTTPException(400,"Use a short non-sensitive search term") from None
        rows=[];skipped=0
        with self.engine.tx() as c:
            registered=c.execute("SELECT path FROM workspace_files ORDER BY created_at DESC LIMIT 101").fetchall()
            truncated=len(registered)>100
            for r in registered[:100]:
                try:entry,text=self._read(c,r["path"])
                except HTTPException:skipped+=1;continue
                at=text.casefold().find(query.casefold())
                if at>=0 or query.casefold() in entry["path"].casefold():
                    excerpt=text[max(0,at-60):max(0,at-60)+180] if at>=0 else ""
                    rows.append({"path":entry["path"],"size":entry["size"],"excerpt":excerpt})
                    if len(rows)>=20:truncated=True;break
        return {"matches":rows,"scan_limit":100,"truncated":truncated,"unverified_files_skipped":skipped,
                "untrusted_content":True}

    def preview(self,req):
        if (req.text is None)==(req.restore_revision is None):
            raise HTTPException(400,"Choose exactly one edit or historical restore")
        with self.lock,self.engine.tx() as c:
            if self.engine._stopped(c):raise HTTPException(409,"Emergency STOP active")
            root,entries=self._history(c,req.path);head=entries[-1]
            if head["digest"]!=req.expected_head_digest:raise HTTPException(409,"Revision changed; refresh history")
            _,old=self._read(c,head["file_path"])
            if req.restore_revision is not None:
                source=next((r for r in entries if r["revision"]==req.restore_revision),None)
                if source is None:raise HTTPException(404,"Historical revision unavailable")
                _,body=self._read(c,source["file_path"])
                try:safe_text(body)
                except ValueError:raise HTTPException(400,"Historical content is not eligible for safe re-creation") from None
            else:
                try:body=safe_text(req.text)
                except ValueError:raise HTTPException(400,"Use bounded non-sensitive workspace text") from None
            if len(body.encode("utf-8"))>wf.MAX_BYTES:raise HTTPException(400,"Workspace byte limit exceeded")
            if body==old:raise HTTPException(409,"New text is identical to current revision")
            ts=self.clock();self.pending={k:v for k,v in self.pending.items() if v["expires"]>ts}
            if len(self.pending)>=32:raise HTTPException(429,"Too many pending revisions")
            n=head["revision"]+1
            nonce=uuid.uuid4().hex
            namespace=hashlib.sha256(root.casefold().encode()).hexdigest()[:16]
            newpath=f"revisions/{namespace}/v{n:04d}-{nonce[:12]}{Path(root).suffix.lower()}"
            wf.validate_path(newpath)
            approval=secrets.token_urlsafe(32)
            self.pending[approval]={"root":root,"head":head["digest"],"body":body,"newpath":newpath,
                                    "revision":n,"restored_from":req.restore_revision,"expires":ts+120}
            # difflib preserves content line endings; a final unterminated line must
            # not fuse with the following addition or removal in the approval preview.
            diff="".join(line if line.endswith(("\n","\r")) else line+"\n\\ No newline at end of file\n"
                         for line in difflib.unified_diff(old.splitlines(True),body.splitlines(True),fromfile=head["file_path"],tofile=newpath))
            return {"approval_id":approval,"root_path":root,"expected_head_digest":head["digest"],
                    "new_path":newpath,"revision":n,"new_text":body,"new_digest":hashlib.sha256(body.encode()).hexdigest(),
                    "diff":diff[:14000],"diff_truncated":len(diff)>14000,"expires_seconds":120,
                    "executed":False,"note":"Create a new immutable registered file. The original and every old version remain intact."}

    def approve(self,req):
        if not req.confirm:raise HTTPException(409,"Explicit approval required")
        with self.lock,self.engine.tx() as c:
            if self.engine._stopped(c):raise HTTPException(409,"Emergency STOP active")
            value=self.pending.pop(req.approval_id,None)
            if not value or value["expires"]<=self.clock() or value["root"]!=req.path or value["head"]!=req.expected_head_digest:
                raise HTTPException(403,"Missing, expired or mismatched revision approval")
            root,entries=self._history(c,req.path);head=entries[-1]
            if head["digest"]!=value["head"] or head["revision"]+1!=value["revision"]:
                raise HTTPException(409,"Revision changed; review again")
            self._read(c,head["file_path"])
            if c.execute("SELECT COUNT(*) FROM workspace_files").fetchone()[0]>=1000:
                raise HTTPException(409,"Workspace file cap reached")
            taskid=uuid.uuid4().hex;path=value["newpath"];ts=now()
            try:info=wf.create_file(self.engine.file_root,path,value["body"])
            except (RuntimeError,OSError,ValueError):raise HTTPException(409,"New exclusive file creation failed") from None
            # No existing file was modified. If a crash prevents commit, an unregistered
            # orphan is deliberately unreadable via all routes and needs owner cleanup.
            r=entries[0]
            c.execute("INSERT OR IGNORE INTO workspace_revisions VALUES(?,?,?,?,?)",(root,1,r["file_path"],r["created_at"],None))
            action={"root":root,"revision":value["revision"],"path":path,"source_digest":head["digest"],"digest":info["digest"]}
            c.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (taskid,self.engine.enc("Create immutable workspace revision"),self.engine.enc(json.dumps(action)),
                       "workspace_revision","completed",self.engine.enc("Revision verified by exact file digest"),ts,None,None,
                       hashlib.sha256(json.dumps(action,sort_keys=True).encode()).hexdigest()))
            c.execute("INSERT INTO workspace_files VALUES(?,?,?,?,?)",(path,taskid,info["size"],info["digest"],ts))
            c.execute("INSERT INTO workspace_revisions VALUES(?,?,?,?,?)",(root,value["revision"],path,ts,value["restored_from"]))
            self.engine._event(c,"workspace_revision","Registered immutable revision created: "+path)
            return {"root_path":root,"revision":value["revision"],"path":path,"digest":info["digest"],
                    "size":info["size"],"task_id":taskid,"executed":True,"original_preserved":True}


def install_workspace_revisions(app,engine,auth):
    versions=WorkspaceRevisions(engine);app.state.workspace_revisions=versions
    router=APIRouter(prefix="/api/workspace/revisions",dependencies=[Depends(auth)])
    @router.get("/history")
    def history(path:str=Query(min_length=1,max_length=160)):return versions.history(path)
    @router.get("/search")
    def search(q:str=Query(min_length=1,max_length=160)):return versions.search(q)
    @router.post("/preview")
    def preview(req:PreviewRequest):return versions.preview(req)
    @router.post("/approve")
    def approve(req:ApproveRequest):return versions.approve(req)
    app.include_router(router)
    return versions
