"""One explicitly approved local draft task with bounded delivery artifact, no external actions."""
from __future__ import annotations
from typing import Literal
import hashlib
import time
import uuid
import httpx
from fastapi import Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field
from .model_budget import budget_scope,usage_scope,effective_budget
from .resource_policy import ResourceDeferred
from .engine import safe_text
from .artifacts import create_artifact
from .local_calculations import calculate

class BoundedDraftRequest(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    text:str=Field(min_length=1,max_length=2000)
    max_output_tokens:int=Field(ge=16,le=256)
    max_seconds:int=Field(ge=1,le=45)
    max_context_chars:int=Field(ge=256,le=2000)
    max_storage_bytes:int=Field(ge=0,le=65536)
    paid_ceiling_minor_units:int=Field(ge=0,le=0)
    confirm:bool

def install_bounded_model_task(app,engine,policy,auth,review,choose_model):
    @app.post("/api/resources/bounded-draft",dependencies=[Depends(auth)])
    def bounded_draft(req:BoundedDraftRequest):
        if not req.confirm:raise HTTPException(400,"Explicit owner confirmation required")
        started=time.monotonic()
        epoch=review.epoch()
        limit_values={k:min(getattr(req,k),policy.model_limits()[k]) for k in ("max_output_tokens","max_seconds","max_context_chars")}
        deadline=started+limit_values["max_seconds"]
        def active():
            return time.monotonic()<deadline and review.valid(epoch)
        def ensure_active():
            if not active():raise RuntimeError("Task time budget exceeded or request cancelled")
        artifact=None;published=None
        try:
            # Explicit display-only calculations avoid inference and sensitive-text
            # persistence. All other requests follow the unchanged draft policy.
            if req.max_storage_bytes == 0:
                result=calculate(req.text,limit_values["max_context_chars"])
                if result is not None:
                    answer,operation=result
                    ensure_active()
                    return {"status":"completed","provider":"deterministic-local","model":None,
                            "draft":answer,"execution_kind":"local_calculation","calculation_operation":operation,
                            "effective_model_limits":limit_values,"elapsed_seconds":round(time.monotonic()-started,3),
                            "usage":{"source":"no_model_inference","prompt_tokens":0,"output_tokens":0,"total_tokens":0},
                            "artifact":None,"artifact_storage_budget_bytes":0,"artifact_storage_used_bytes":0,
                            "paid_ceiling_minor_units":0,"paid_requests":0,"executed_external_actions":False,
                            "scope":"Explicit bounded calculation only; no model inference, stored artifact or external action."}
            text=safe_text(req.text)
            with budget_scope(limit_values,cancelled=lambda:not active()),usage_scope() as usage:
                choice=choose_model("draft")
                if choice is None:raise ResourceDeferred("No local draft route configured")
                provider,model,run=choice
                b=effective_budget(provider,prompt=text)
                effective={"max_output_tokens":b.tokens,"max_seconds":b.seconds,"max_context_chars":b.context_chars}
                # Provider-local ceilings are stricter than the requested whole-task cap.
                answer=safe_text(run(text,model))
                ensure_active()
                if req.max_storage_bytes:
                    aid=uuid.uuid4().hex
                    # Serialize publication with STOP; no network or inference under this lock.
                    with engine.lock:
                        with engine.tx() as c:
                            row=c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()
                            if engine._stopped(c) or row[0]!=epoch or time.monotonic()>=deadline:raise RuntimeError("Task time budget exceeded or request cancelled")
                            artifact=create_artifact(engine.root,aid,"document","Local AI advisory draft",answer,max_bytes=req.max_storage_bytes)
                            if time.monotonic()>=deadline:raise RuntimeError("Task time budget exceeded before delivery")
                            engine._store_artifact(c,aid,artifact["path"],artifact["name"],artifact["mime_type"])
                            engine._event(c,"bounded_local_draft","Owner-confirmed bounded local draft artifact created")
                            published={"id":aid,"size_bytes":artifact["size"],"sha256":hashlib.sha256(artifact["path"].read_bytes()).hexdigest()}
                            if time.monotonic()>=deadline:raise RuntimeError("Task time budget exceeded before delivery")
                        if time.monotonic()>=deadline:
                            # OS fsync/commit cannot be interrupted safely. Fail closed
                            # before releasing the registry lock and remove our own output.
                            with engine.tx() as c:
                                c.execute("DELETE FROM artifacts WHERE id=?",(aid,))
                                engine._event(c,"bounded_local_draft_timeout","Late local draft artifact withheld")
                            artifact["path"].unlink(missing_ok=True)
                            raise RuntimeError("Task deadline elapsed before publication completed")
                else:ensure_active()
                return {"status":"completed","provider":provider,"model":model,"draft":answer,"effective_model_limits":effective,
                        "elapsed_seconds":round(time.monotonic()-started,3),"usage":dict(usage),"artifact":published,
                        "artifact_storage_budget_bytes":req.max_storage_bytes,"artifact_storage_used_bytes":published["size_bytes"] if published else 0,
                        "paid_ceiling_minor_units":0,"paid_requests":0,"executed_external_actions":False,
                        "scope":"Local advisory draft and optional registered DOCX only; database/audit overhead and provider process disk allocation are not included."}
        except Exception as error:
            # The only cleanup target is our freshly created, verified private artifact.
            # If the transaction failed it has no registered artifact record.
            if artifact is not None:
                with engine.tx() as c:
                    if not c.execute("SELECT 1 FROM artifacts WHERE id=?",(aid,)).fetchone():
                        artifact["path"].unlink(missing_ok=True)
            if isinstance(error,ResourceDeferred):raise HTTPException(503,str(error)) from None
            if isinstance(error,ValueError):raise HTTPException(400,str(error)) from None
            if isinstance(error,(RuntimeError,httpx.HTTPError,TimeoutError)):raise HTTPException(409,"Local draft failed, cancelled, or exceeded budget") from None
            raise
