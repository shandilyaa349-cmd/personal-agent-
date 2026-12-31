"""Owner-reviewed real Git publication to a disposable app-owned bare remote.

No caller-controlled repository, remote URL, Git command, executable, or branch.
The generated source tree is inspected by the existing manifest boundary.
"""
from __future__ import annotations
import hashlib
import re
import secrets
import tempfile
import time
from pathlib import Path
from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .coding_workbench import _git_executable,_generated,_manifest,_ordinary_dir
BRANCH="workbench-review"
REF="refs/heads/"+BRANCH
class PreviewRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    workspace_id:str=Field(pattern=r"^[a-f0-9]{32}$")
class ApproveRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    approval_token:str=Field(min_length=32,max_length=80)
    confirm:bool=Field(strict=True)
class ReviewRemote:
    def __init__(self,worker):
        self.worker=worker
        self.pending={}
    def invalidate(self):self.pending.clear()
    def _inspect(self,ident):
        w=self.worker
        w._active();row=w._row(ident);root=w._path(row)
        if row["branch"]!=BRANCH or w._diff(root):raise HTTPException(409,"Use the clean fixed workbench-review branch")
        commit,_=w._git(root,"rev-parse","HEAD");base,_=w._git(root,"rev-parse","refs/heads/workbench")
        commit=commit.strip();base=base.strip()
        if commit!=row["commit_sha"] or not re.fullmatch(r"[a-f0-9]{40,64}",base):raise OSError("Unconfirmed Git identity")
        branch,_=w._git(root,"branch","--show-current")
        if branch.strip()!=BRANCH:raise OSError("Git branch identity mismatch")
        if base==commit:raise HTTPException(409,"Review branch must contain a committed change")
        # Fixed base must be ancestor of reviewed commit; no unrelated histories.
        w._git(root,"merge-base","--is-ancestor",base,commit)
        diff,_=w._git(root,"diff","--no-ext-diff","--no-textconv",base,commit,"--","app.py","spec.json")
        if not diff.strip():raise HTTPException(409,"Review diff is empty")
        for name,expected in _generated(row["spec"]).items():
            content,_=w._git(root,"show",commit+":"+name)
            if content.encode()!=expected:raise OSError("Commit bytes differ from registered source")
        _manifest(root,row["manifest"])
        return row,root,base,commit,diff
    def preview(self,ident):
        with self.worker.lock:
            row,_,base,commit,diff=self._inspect(ident);now=time.monotonic()
            for key in list(self.pending):
                if self.pending[key][4]<=now:self.pending.pop(key)
            if len(self.pending)>=16:self.pending.pop(next(iter(self.pending)))
            token=secrets.token_urlsafe(32)
            self.pending[token]=(ident,row["generation"],base,commit,now+90,hashlib.sha256(diff.encode()).hexdigest())
            return {"workspace_id":ident,"generation":row["generation"],"base_commit_sha":base,"head_commit_sha":commit,
                    "head_ref":REF,"diff":diff,"diff_sha256":self.pending[token][5],"approval_token":token,
                    "expires_seconds":90,"executed":False,"destination":"new disposable app-owned local bare Git remote (not GitHub)","external_push":False}
    def _local_git(self,root,*args):
        # The file protocol is enabled ONLY for commands with a generated private
        # destination. The caller never controls args; all network protocols disabled.
        executable=str(_git_executable())
        flags=["-c","core.hooksPath="+__import__("os").devnull,"-c","core.autocrlf=false","-c","core.fsmonitor=false",
               "-c","gc.auto=0","-c","maintenance.auto=false","-c","commit.gpgSign=false",
               "-c","protocol.allow=never","-c","protocol.file.allow=always","-c","credential.helper="]
        return self.worker.runner.run([executable,*flags,*args],root)
    def approve(self,token,confirm):
        if not confirm:raise HTTPException(400,"Explicit review approval required")
        w=self.worker
        with w.lock:
            w._active()
            draft=self.pending.pop(token,None)
            if not draft or time.monotonic()>=draft[4]:raise HTTPException(403,"Review approval invalid, expired or used")
            ident,generation,base,commit,_,diff_hash=draft
            row,root,actual_base,actual_commit,diff=self._inspect(ident)
            if row["generation"]!=generation or base!=actual_base or commit!=actual_commit or hashlib.sha256(diff.encode()).hexdigest()!=diff_hash:
                raise HTTPException(409,"Reviewed commit changed; obtain fresh approval")
            # Repeat actual fixed generated test against exactly committed bytes.
            test=w._test(root,row["spec"])
            _manifest(root,row["manifest"])
            with tempfile.TemporaryDirectory(prefix="paos-owned-review-") as temporary:
                container=Path(temporary).resolve(strict=True);_ordinary_dir(container)
                remote=container/"review.git";remote.mkdir(mode=0o700);_ordinary_dir(remote)
                self._local_git(remote,"init","--bare","--template=","--initial-branch="+BRANCH,".")
                w._active()
                # Exact SHA refspec, destination fixed to the just-created private remote.
                _,push_pid=self._local_git(root,"push","--no-verify",str(remote),commit+":"+REF)
                remote_sha,_=self._local_git(remote,"rev-parse",REF)
                remote_sha=remote_sha.strip()
                if remote_sha!=commit:raise OSError("Destination commit receipt mismatch")
                refs,_=self._local_git(remote,"for-each-ref","--format=%(refname)")
                if refs.strip()!=REF:raise OSError("Unexpected destination ref")
                for name,expected in _generated(row["spec"]).items():
                    received,_=self._local_git(remote,"show",remote_sha+":"+name)
                    if received.encode()!=expected:raise OSError("Destination content receipt mismatch")
                _manifest(root,row["manifest"])
                w._active()
            # The actual destination was removed, and no persistent remote is configured.
            return {"workspace_id":ident,"action":"local_git_review","verified":True,"actual_git_push":True,
                    "external_push":False,"destination":"disposable local bare Git remote","destination_removed":not container.exists(),
                    "head_ref":REF,"base_commit_sha":base,"head_commit_sha":commit,"remote_ref_sha":remote_sha,
                    "diff_sha256":diff_hash,"diff":diff,"push_child_pid":push_pid,"test":test,
                    "pull_request_prepared":True,"pull_request_submitted":False,"remote_url_configured":False}
def install_review_routes(app,worker,auth):
    review=ReviewRemote(worker);deps=[Depends(auth)]
    @app.post("/api/coding-workbench/review/preview",dependencies=deps)
    def preview(payload:PreviewRequest):
        try:return review.preview(payload.workspace_id)
        except (ValueError,OSError,RuntimeError,UnicodeError):raise HTTPException(409,"Review workspace integrity or local Git unavailable") from None
    @app.post("/api/coding-workbench/review/approve",dependencies=deps)
    def approve(payload:ApproveRequest):
        try:return review.approve(payload.approval_token,payload.confirm)
        except (ValueError,OSError,RuntimeError,UnicodeError):raise HTTPException(409,"Exact local review publication could not be confirmed") from None
    return review
