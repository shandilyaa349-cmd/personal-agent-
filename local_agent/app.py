from __future__ import annotations
import contextvars
import asyncio
import contextlib
import os
import json
import secrets
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Depends, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import Response, JSONResponse, StreamingResponse
from starlette.background import BackgroundTask
from .model_stream import model_stream
import time
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ConfigDict
from .engine import Engine, commands_from_text
from .sessions import SessionStore
from . import ollama, llama
import httpx

class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1,max_length=2000)
    idempotency_key: str | None = None

class WorkflowStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1,max_length=2000)
class WorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    steps: list[WorkflowStep] = Field(min_length=1,max_length=8)
    idempotency_key: str | None = None

class GoalRequest(WorkflowRequest):
    title: str = Field(min_length=1,max_length=120)
    daily_at_utc: str | None = None

class SessionTitle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="New conversation",min_length=1,max_length=120)
class SessionArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: bool
class MemoryPersonalization(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)
    confirm: bool = Field(strict=True)
class MemoryEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1,max_length=2000)
    expected_revision: int = Field(ge=1, strict=True)
    confirm: bool = Field(strict=True)
class MemoryEnabled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = Field(strict=True)
    expected_revision: int = Field(ge=1, strict=True)
    confirm: bool = Field(strict=True)

class ProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=80)
    language: str = Field(max_length=20)
    timezone: str = Field(max_length=120)

class SessionChatRequest(TaskRequest):
    attachment_id: str | None = Field(default=None,min_length=32,max_length=32)
class InboxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pinned: bool = Field(strict=True)
    labels: list[str] = Field(max_length=5)
    status: Literal["open","follow_up","done"]
class BranchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message_id: str = Field(min_length=32,max_length=32)
    title: str | None = Field(default=None,max_length=120)
    text: str = Field(min_length=1,max_length=2000)
    confirm: bool = Field(strict=True)
class AttachmentPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1,max_length=160)
class AttachmentCommit(AttachmentPreview):
    approval_token: str = Field(min_length=1,max_length=100)
    confirm: bool = Field(strict=True)
class WorkingHours(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: str = Field(min_length=5,max_length=5)
    end: str = Field(min_length=5,max_length=5)
    days: list[Literal["Mon","Tue","Wed","Thu","Fri","Sat","Sun"]] = Field(min_length=1,max_length=7)
class ProfilePreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reply_style: Literal["concise","balanced","detailed"]
    tone: Literal["neutral","friendly","professional"]
    working_hours: WorkingHours | None = None

class ModelRouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["auto","ollama","llama.cpp","disabled"]
    confirm: bool = Field(strict=True)

class ModelBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_output_tokens: int = Field(strict=True,ge=16,le=256)
    max_seconds: int = Field(strict=True,ge=1,le=45)
    max_context_chars: int = Field(strict=True,ge=256,le=2000)
    confirm: bool = Field(strict=True)

class DailyModelAllowanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid",strict=True)
    requested_output_allowance: int = Field(ge=16,le=1000000)
    confirm: bool


class ResourceProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: Literal["balanced","full_power"]
    confirm: bool = Field(strict=True)

class SpecialistRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str = Field(max_length=40)
    items: list[str] | None = Field(default=None,max_length=20)
    artifact_id: str | None = Field(default=None,max_length=32)
    delay_seconds: int = Field(default=0,ge=0,le=86400)
    interval_seconds: int | None = Field(default=None,ge=60,le=86400)
    max_runs: int = Field(default=1,ge=1,le=10)
    execution_mode: Literal["in_process","isolated_process"] = "in_process"
    idempotency_key: str | None = Field(default=None,max_length=100)

def create_app(root: Path | None = None, *, enable_phone_bridge: bool = False) -> FastAPI:
    engine=Engine(root or Path(os.getenv("PERSONAL_AGENT_DATA_DIR",str(Path.home()/".personal-agent-os"))))
    from .resource_policy import ResourcePolicy, ResourceDeferred, owner_profile, save_owner_profile
    from .model_budget import owner_limits,save_owner_limits,budget_scope,effective_budget
    policy=ResourcePolicy(profile=owner_profile(engine),model_limits=owner_limits(engine))
    sessions=SessionStore(engine,policy)
    from .phone_bridge import PhoneBridge, install_phone_owner
    phone_bridge=PhoneBridge(engine,sessions) if enable_phone_bridge else None
    control_lock=threading.RLock()
    stop_incomplete=False
    from .specialists import Specialists
    specialists=Specialists(engine,policy)
    from .autonomous import AutonomousRuns, install_autonomous
    autonomous=AutonomousRuns(engine,policy)
    from .goal_insights import GoalInsights, install_insights
    insights=GoalInsights(engine)
    from .connector_access import ConnectorAccess
    connector_access=ConnectorAccess(engine)
    from .local_image import LocalImageService
    local_image=LocalImageService(engine,policy=policy)
    from .speech_windows import SpeechService, install_speech
    speech=SpeechService(engine)
    from .audio_notes import AudioNotes, install_audio_notes
    audio_notes=AudioNotes(engine,speech)
    @contextlib.asynccontextmanager
    async def lifespan(application):
        async def scheduler():
            while True:
                try: await asyncio.to_thread(engine.tick)
                except Exception: pass  # durable pending rows remain retriable
                await asyncio.sleep(1)
        async def specialist_scheduler():
            while True:
                try: await asyncio.to_thread(specialists.tick)
                except Exception: pass
                try: await asyncio.to_thread(autonomous.tick)
                except Exception: pass
                try: await asyncio.to_thread(insights.tick)
                except Exception: pass
                try: await asyncio.to_thread(objectives.tick)
                except Exception: pass
                await asyncio.sleep(.5)
        if phone_bridge is not None: await asyncio.to_thread(phone_bridge.start)
        async def phone_chat_scheduler():
            while True:
                if phone_bridge is not None and phone_bridge.active():
                    try:await asyncio.to_thread(phone_bridge.store.chat.tick,choose_model)
                    except Exception:pass
                await asyncio.sleep(.5)
        phone_chat_runner=asyncio.create_task(phone_chat_scheduler()) if phone_bridge is not None else None
        runner=asyncio.create_task(scheduler())
        specialist_runner=asyncio.create_task(specialist_scheduler())
        try: yield
        finally:
            if phone_bridge is not None: await asyncio.to_thread(phone_bridge.stop)
            if phone_chat_runner is not None:
                phone_chat_runner.cancel()
                with contextlib.suppress(asyncio.CancelledError):await phone_chat_runner
            await asyncio.to_thread(desktop_editor.stop)
            await asyncio.to_thread(computer_fixture.stop)
            await asyncio.to_thread(native_notepad.stop)
            await asyncio.to_thread(coding_workbench.stop)
            local_image.invalidate()
            speech.invalidate()
            audio_notes.stop()
            await asyncio.to_thread(auth_browser.stop)
            scope_files.revoke()
            signed_events.stop()
            runner.cancel()
            specialist_runner.cancel()
            with contextlib.suppress(asyncio.CancelledError): await specialist_runner
            specialists.close()
            with contextlib.suppress(asyncio.CancelledError): await runner
            from .browser_session import invalidate_sessions
            from .browser_transaction import invalidate_transaction_sessions
            from .browser_public_render import invalidate_public_render
            from .external_downloads import invalidate_external_files
            try:
                invalidate_external_files(application)
            finally:
                try:
                    invalidate_public_render(application)
                finally:
                    try:
                        invalidate_transaction_sessions(application)
                    finally:
                        invalidate_sessions(application)
    app=FastAPI(title="Personal Agent",lifespan=lifespan)
    app.state.engine=engine
    app.state.phone_bridge=phone_bridge
    app.state.connector_access=connector_access
    app.state.local_image=local_image
    from .security_headers import PrivateAPIHeaders
    app.add_middleware(PrivateAPIHeaders)
    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        # Never echo malformed or potentially sensitive request values.
        return JSONResponse(status_code=400,content={"detail":"Invalid request fields or text"})
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost","testserver"])
    app.add_middleware(CORSMiddleware,allow_origins=["http://127.0.0.1:3000","http://localhost:3000","http://tauri.localhost","https://tauri.localhost"],allow_credentials=False,allow_methods=["GET","POST","PUT","DELETE"],allow_headers=["Authorization","Content-Type"])
    from .auth_monitor import OwnerAuthMonitor, install_security_monitor
    owner_auth_monitor=OwnerAuthMonitor(engine)
    app.state.owner_auth_monitor=owner_auth_monitor
    def auth(request: Request,authorization: str | None=Header(default=None),origin: str | None=Header(default=None)):
        owner_auth_monitor.require(authorization,origin,request.headers.get("host",""))
        request.scope.setdefault("state",{})["audit_owner"]=True
    def call(fn,*args):
        try: return fn(*args)
        except ValueError as e: raise HTTPException(400,str(e))
        except KeyError: raise HTTPException(404,"Task not found")
        except RuntimeError as e: raise HTTPException(409,str(e))
    from .model_routes import ModelRoutes
    from .model_budget import usage_scope
    from .model_daily_usage import DailyModelUsage
    model_state={};role_usage={}
    routes=ModelRoutes(engine)
    model_daily_usage=DailyModelUsage(engine)
    app.state.model_daily_usage=model_daily_usage
    def record_role_usage(role,provider,model,usage):
        model_state[(provider,model)]="responded"
        role_usage[role]=dict(usage,provider=provider,model=model)
    def configured_model_choice(role="draft"):
        return routes.choice(role)
    def choose_model(role="draft"):
        choice=configured_model_choice(role)
        if choice is None:return None
        provider,model,draft=choice
        def guarded_draft(*args,**kwargs):
            token=None;reservation=None;usage={};outcome="failed"
            try:
                try:token=policy.try_model()
                except ResourceDeferred:
                    model_daily_usage.pressure_deferred(role)
                    raise
                with budget_scope(policy.model_limits(),engine.stopped),usage_scope() as usage:
                    reservation=model_daily_usage.reserve(role,effective_budget(provider).tokens)
                    result=draft(*args,**kwargs)
                    record_role_usage(role,provider,model,usage)
                    outcome="completed"
                    return result
            except ResourceDeferred:
                raise
            except (httpx.HTTPError,RuntimeError,TimeoutError):
                model_state[(provider,model)]="unreachable_or_invalid"
                raise
            finally:
                try:
                    if reservation is not None:model_daily_usage.finish(reservation,outcome,usage)
                finally:
                    if token is not None:policy.release(token)
        return provider,model,guarded_draft
    @app.get("/api/specialists/jobs",dependencies=[Depends(auth)])
    def specialist_list(): return call(specialists.list)
    @app.post("/api/specialists/jobs",dependencies=[Depends(auth)])
    def specialist_create(req:SpecialistRequest): return call(specialists.create,req.role,req.items,req.artifact_id,req.delay_seconds,req.interval_seconds,req.max_runs,req.idempotency_key,req.execution_mode)
    @app.get("/api/specialists/jobs/{jid}",dependencies=[Depends(auth)])
    def specialist_get(jid:str): return call(specialists.get,jid)
    @app.post("/api/specialists/jobs/{jid}/cancel",dependencies=[Depends(auth)])
    def specialist_cancel(jid:str): return call(specialists.cancel,jid)
    @app.get("/api/profile",dependencies=[Depends(auth)])
    def profile(): return call(sessions.profile)
    @app.post("/api/profile",dependencies=[Depends(auth)])
    def set_profile(req:ProfileRequest): return call(sessions.set_profile,req.name,req.language,req.timezone)
    @app.get("/api/profile/preferences",dependencies=[Depends(auth)])
    def profile_preferences(): return call(sessions.preferences)
    @app.post("/api/profile/preferences",dependencies=[Depends(auth)])
    def set_profile_preferences(req:ProfilePreferences):
        return call(sessions.set_preferences,req.reply_style,req.tone,req.working_hours.model_dump() if req.working_hours else None)
    @app.get("/api/sessions",dependencies=[Depends(auth)])
    def session_list(q:str="",include_archived:bool=False,label:str="",inbox_status:str="",pinned_only:bool=False):
        return call(sessions.list,q,include_archived,label,inbox_status,pinned_only)
    @app.post("/api/sessions",dependencies=[Depends(auth)])
    def session_create(req:SessionTitle): return call(sessions.create,req.title)
    @app.get("/api/sessions/{sid}",dependencies=[Depends(auth)])
    def session_get(sid:str): return call(sessions.get,sid)
    @app.post("/api/sessions/{sid}/rename",dependencies=[Depends(auth)])
    def session_rename(sid:str,req:SessionTitle): return call(sessions.rename,sid,req.title)
    @app.post("/api/sessions/{sid}/archive",dependencies=[Depends(auth)])
    def session_archive(sid:str,req:SessionArchive): return call(sessions.archive,sid,req.archived)
    @app.delete("/api/sessions/{sid}",dependencies=[Depends(auth)])
    def session_delete(sid:str,confirm:bool=False):
        if not confirm: raise HTTPException(409,"Explicit deletion confirmation required")
        return call(sessions.delete,sid)
    @app.post("/api/sessions/{sid}/inbox",dependencies=[Depends(auth)])
    def session_inbox(sid:str,req:InboxRequest): return call(sessions.update_inbox,sid,req.pinned,req.labels,req.status)
    @app.post("/api/sessions/{sid}/branch",dependencies=[Depends(auth)])
    def session_branch(sid:str,req:BranchRequest):
        if not req.confirm:raise HTTPException(409,"Explicit branch confirmation required")
        return call(sessions.branch,sid,req.message_id,req.text,req.title)
    @app.get("/api/sessions/{sid}/attachment-options",dependencies=[Depends(auth)])
    def attachment_options(sid:str):return call(sessions.attachment_options,sid)
    @app.post("/api/sessions/{sid}/attachments/preview",dependencies=[Depends(auth)])
    def attachment_preview(sid:str,req:AttachmentPreview):return call(sessions.preview_attachment,sid,req.path)
    @app.post("/api/sessions/{sid}/attachments/attach",dependencies=[Depends(auth)])
    def attachment_commit(sid:str,req:AttachmentCommit):
        if not req.confirm:raise HTTPException(409,"Explicit attachment confirmation required")
        return call(sessions.attach,sid,req.path,req.approval_token)
    @app.post("/api/sessions/{sid}/cancel",dependencies=[Depends(auth)])
    def session_cancel(sid:str): return call(sessions.cancel,sid)
    @app.post("/api/sessions/{sid}/stream",dependencies=[Depends(auth)])
    async def session_stream(sid:str,req:SessionChatRequest,request:Request):
        mid,prompt=await asyncio.to_thread(call,sessions.begin,sid,req.text,req.attachment_id)
        def event(name,value): return "event: "+name+"\ndata: "+json.dumps(value,ensure_ascii=True)+"\n\n"
        async def generate():
            stream=None;pending=None;finished=False;answer="";status="model_unavailable";model_token=None;deadline=time.monotonic()+45
            reservation=None;stream_usage={}
            try:
                yield event("start",{"session_id":sid,"user_id":mid})
                choice=choose_model("stream")
                if choice:
                    provider,model,_=choice
                    try:model_token=policy.try_model()
                    except ResourceDeferred:
                        model_daily_usage.pressure_deferred("stream")
                        raise
                    with budget_scope(policy.model_limits()),usage_scope() as stream_usage:
                        request_budget=effective_budget(provider,streaming=True)
                        deadline=time.monotonic()+request_budget.seconds
                        reservation=model_daily_usage.reserve("stream",request_budget.tokens)
                        stream=model_stream(provider,model,prompt)
                        stream_context=contextvars.copy_context()
                    while True:
                        if not await asyncio.to_thread(sessions.active,sid,mid) or await request.is_disconnected():
                            status="cancelled";break
                        if time.monotonic()>deadline: status="model_unavailable";model_state[(provider,model)]="unreachable_or_invalid";break
                        if pending is None:pending=asyncio.create_task(anext(stream),context=stream_context.copy())
                        done,_=await asyncio.wait({pending},timeout=.2)
                        if not done:continue
                        try:part=pending.result()
                        except StopAsyncIteration:
                            status="completed";record_role_usage("stream",provider,model,stream_usage);break
                        finally:pending=None
                        if not await asyncio.to_thread(sessions.active,sid,mid):status="cancelled";break
                        answer+=part
                        yield event("delta",{"text":part})
                result=await asyncio.to_thread(sessions.finish,sid,mid,answer if status=="completed" else None,status)
                finished=True
                yield event("done",result)
            except ResourceDeferred:
                result=await asyncio.to_thread(sessions.finish,sid,mid,None,"resource_deferred")
                finished=True;yield event("done",result)
            except (ValueError,httpx.HTTPError,RuntimeError,TimeoutError):
                if model_token is not None:model_state[(provider,model)]="unreachable_or_invalid"
                result=await asyncio.to_thread(sessions.finish,sid,mid,None,"model_unavailable")
                finished=True;yield event("done",result)
            except KeyError:
                finished=True;yield event("error",{"detail":"Session no longer exists"})
            finally:
                try:
                    if pending and not pending.done():
                        pending.cancel()
                        with contextlib.suppress(asyncio.CancelledError,Exception):await pending
                    if stream is not None:
                        with contextlib.suppress(asyncio.CancelledError,Exception):await stream.aclose()
                finally:
                    try:
                        if reservation is not None:
                            outcome=("completed" if status=="completed" else "cancelled" if status=="cancelled" or not finished else "failed")
                            model_daily_usage.finish(reservation,outcome,stream_usage)
                    finally:
                        if model_token is not None:policy.release(model_token)
                    if not finished:
                        # Synchronous bounded transaction survives ASGI cancellation scope.
                        with contextlib.suppress(Exception):sessions.finish(sid,mid,None,"interrupted")
        def cleanup():
            if sessions.active(sid,mid):
                with contextlib.suppress(Exception):sessions.finish(sid,mid,None,"interrupted")
        return StreamingResponse(generate(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"},background=BackgroundTask(cleanup))
    @app.post("/api/sessions/{sid}/messages",dependencies=[Depends(auth)])
    def session_message(sid:str,req:SessionChatRequest):
        mid,prompt=call(sessions.begin,sid,req.text,req.attachment_id)
        answer=None;status="model_unavailable"
        try:
            choice=choose_model()
            if choice:
                provider,model,draft_fn=choice
                answer=draft_fn(prompt,model)
                status="completed"
                model_state[(provider,model)]="responded"
        except ResourceDeferred:
            status="resource_deferred"
        except (ValueError,httpx.HTTPError,RuntimeError):
            status="model_unavailable"
        return call(sessions.finish,sid,mid,answer,status)
    @app.post("/api/chat",dependencies=[Depends(auth)])
    @app.post("/api/ai/draft",dependencies=[Depends(auth)])
    def ai_draft(req:TaskRequest,request:Request):
        if engine.stopped(): raise HTTPException(409,"Emergency stop active")
        try:
            choice=choose_model()
            if not choice: raise HTTPException(503,"Local model not configured")
            provider,model,draft_fn=choice
            prompt=engine.personalized_chat_prompt(req.text,policy.context_budget()) if request.url.path=="/api/chat" else req.text
            answer=draft_fn(prompt,model)
            model_state[(provider,model)]="responded"
            if engine.stopped(): raise HTTPException(409,"Emergency stop active; draft discarded")
            return {"draft":answer,"model":model,"executed":False,"provider":provider}
        except ResourceDeferred as e: raise HTTPException(503,str(e))
        except ValueError as e: raise HTTPException(400,str(e))
        except (httpx.HTTPError,RuntimeError):
            model_state[(provider,model)]="unreachable_or_invalid"
            raise HTTPException(502,"Local model unavailable or invalid response")
    @app.post("/api/plan",dependencies=[Depends(auth)])
    def propose_plan(req:TaskRequest):
        if engine.stopped(): raise HTTPException(409,"Emergency stop active")
        text=req.text.strip()
        source="deterministic"
        explicit=commands_from_text(text)
        try:
            prepared=engine.validate_workflow(explicit)
        except ValueError as error:
            if text.lower().startswith("workflow:") or len(explicit)>1: raise HTTPException(400,str(error))
            try:
                choice=choose_model("planning")
                if not choice: raise HTTPException(503,"Use explicit workflow commands or configure local model")
                provider,model,draft_fn=choice
                from .engine import safe_text
                safe_text(text)
                prefix=('Convert request to JSON command array. Example: "Save a note saying buy milk" => ["note: buy milk"]. '
                        'Allowed: remember: TEXT; note: TEXT; list memories; remind me in N minutes: TEXT; '
                        'document: TITLE newline BODY; email draft: SUBJECT newline BODY; workspace list; workspace read: PATH; workspace create: PATH newline BODY. '
                        'Unsupported request => []. No invented details. Request: ')
                answer=draft_fn(prefix+text,model,planning=True)
                parsed=json.loads(answer)
                if not isinstance(parsed,list) or not all(isinstance(v,str) for v in parsed): raise ValueError("Invalid model proposal")
                prepared=engine.validate_workflow(parsed)
                if any(p[1] not in ("remember","note","list_memory","reminder","document","email_draft","workspace_list","workspace_read","workspace_create") for p in prepared):
                    raise ValueError("Proposed action not allowed")
                source=provider
            except ResourceDeferred as e:
                raise HTTPException(503,str(e))
            except (ValueError,RuntimeError,httpx.HTTPError):
                raise HTTPException(422,"Local model did not produce a valid safe plan")
        if engine.stopped(): raise HTTPException(409,"Emergency stop active")
        return {"steps":[{"text":p[0],"kind":p[1]} for p in prepared],"executed":False,"source":source}
    @app.get("/api/health")
    def health():
        provider=None
        try:
            choice=configured_model_choice()
            if choice:
                provider,model,_=choice
                state=model_state.get((provider,model),"not_checked") if policy.snapshot()["model_allowed"] else "resource_deferred"
            else: state="disabled"
        except ValueError: state="invalid_configuration"
        return {"status":"ok","version":"1.2.0-candidate","mode":"deterministic-local","stopped":engine.stopped(),"model_status":state,"model_provider":provider}
    @app.get("/api/resources",dependencies=[Depends(auth)])
    def resources():
        from .resource_report import collect_resources
        result=collect_resources(engine.root)
        result["policy"]=policy.snapshot()
        with specialists.lock:
            result["workers"]={"specialist_running":sum(not f.done() for f in specialists.futures),
                               "specialist_limit":result["policy"]["worker_limit"],"scheduler_process":"local only",
                               "always_on_cloud":False}
        result["workers"]["autonomous_run_states"]=autonomous.metrics()["run_states"]
        result["workers"]["autonomous_step_states"]=autonomous.metrics()["step_states"]
        return result
    @app.get("/api/resources/model-budget",dependencies=[Depends(auth)])
    def resource_model_budget():
        route={"provider":None,"model":None,"status":"disabled","fallback":"none"}
        try:
            choice=configured_model_choice()
            if choice:
                provider,model,_=choice
                with budget_scope(policy.model_limits()):
                    route={"provider":provider,"model":model,"status":model_state.get((provider,model),"not_checked"),"fallback":"none","roles":{role:{"max_output_tokens":b.tokens,"max_seconds":b.seconds,"max_context_chars":b.context_chars} for role,b in (("draft",effective_budget(provider)),("planning",effective_budget(provider)),("stream",effective_budget(provider,streaming=True)))}}
        except ValueError:route["status"]="invalid_configuration"
        role_routes=routes.report(model_state)
        with budget_scope(policy.model_limits()):
            for name,row in role_routes.items():
                if name in ("draft","planning","stream","model_analyst","model_critic") and row["provider"]:
                    b=effective_budget(row["provider"],streaming=name in ("stream","model_analyst","model_critic"))
                    row["limits"]={"max_output_tokens":b.tokens,"max_seconds":b.seconds,"max_context_chars":b.context_chars}
                    usage=role_usage.get(name)
                    if usage and (usage["provider"],usage["model"])==(row["provider"],row["model"]):
                        row["last_usage"]=usage;row["status"]="responded"
        route["roles"]={name:row["limits"] for name,row in role_routes.items() if "limits" in row}
        return {"limits":policy.model_limits(),"route":route,"role_routes":role_routes,"paid_ceiling_minor_units":0,"admission":policy.snapshot()["model_admission_reason"],
                "daily_usage":call(model_daily_usage.report)}
    @app.get("/api/resources/model-usage",dependencies=[Depends(auth)])
    def model_usage():return call(model_daily_usage.report)
    @app.put("/api/resources/model-usage",dependencies=[Depends(auth)])
    def set_model_usage(req:DailyModelAllowanceRequest):
        if not req.confirm:raise HTTPException(400,"Explicit owner confirmation required")
        with control_lock:call(model_daily_usage.set_allowance,req.requested_output_allowance)
        return call(model_daily_usage.report)
    @app.put("/api/resources/model-budget",dependencies=[Depends(auth)])
    def update_model_budget(req:ModelBudgetRequest):
        if req.confirm is not True:raise HTTPException(400,"Explicit owner confirmation required")
        with control_lock:call(save_owner_limits,engine,policy,req.model_dump(exclude={"confirm"}))
        return resource_model_budget()
    @app.put("/api/resources/model-route/{role}",dependencies=[Depends(auth)])
    def set_model_route(role:str,req:ModelRouteRequest):
        if req.confirm is not True:raise HTTPException(400,"Explicit owner confirmation required")
        with control_lock:call(routes.save,role,req.provider)
        return resource_model_budget()
    @app.get("/api/resources/profile",dependencies=[Depends(auth)])
    def resource_profile(): return policy.snapshot()
    @app.put("/api/resources/profile",dependencies=[Depends(auth)])
    def update_resource_profile(req:ResourceProfileRequest):
        if req.confirm is not True:raise HTTPException(400,"Explicit owner confirmation required")
        with control_lock:return call(save_owner_profile,engine,policy,req.profile)
    @app.get("/api/dashboard",dependencies=[Depends(auth)])
    def dashboard(): return engine.dashboard()
    @app.post("/api/task",dependencies=[Depends(auth)])
    def task(req:TaskRequest): return call(engine.submit,req.text,req.idempotency_key)
    @app.post("/api/workflows",dependencies=[Depends(auth)])
    def workflow(req:WorkflowRequest): return call(engine.submit_workflow,[s.text for s in req.steps],req.idempotency_key)
    @app.post("/api/goals",dependencies=[Depends(auth)])
    def goal(req:GoalRequest): return call(engine.submit_goal,req.title,[step.text for step in req.steps],req.daily_at_utc,req.idempotency_key)
    @app.get("/api/goals",dependencies=[Depends(auth)])
    def goals(): return call(engine.list_goals)
    @app.delete("/api/goals/{goal_id}",dependencies=[Depends(auth)])
    def cancel_goal(goal_id:str): return call(engine.cancel_goal,goal_id)
    @app.get("/api/workspace",dependencies=[Depends(auth)])
    def workspace(): return call(engine.workspace_files)
    @app.get("/api/artifacts",dependencies=[Depends(auth)])
    def artifacts(): return call(engine.list_artifacts)
    @app.get("/api/artifacts/{artifact_id}/preview",dependencies=[Depends(auth)])
    def artifact_preview(artifact_id:str):
        from .artifact_preview import preview
        return call(preview,engine,artifact_id)
    @app.get("/api/artifacts/{artifact_id}/download",dependencies=[Depends(auth)])
    def download(artifact_id:str):
        data,name,mime=call(engine.artifact_download,artifact_id)
        return Response(content=data,media_type=mime,headers={"Content-Disposition":f'attachment; filename="{name}"',"X-Content-Type-Options":"nosniff"})
    @app.delete("/api/schedules/{schedule_id}",dependencies=[Depends(auth)])
    def cancel_schedule(schedule_id:str): return call(engine.cancel_schedule,schedule_id)
    @app.post("/api/tasks/{task_id}/approve",dependencies=[Depends(auth)])
    def approve(task_id:str): return call(engine.approve,task_id)
    @app.post("/api/tasks/{task_id}/cancel",dependencies=[Depends(auth)])
    def cancel(task_id:str): return call(engine.cancel,task_id)
    @app.get("/api/memory/personalization",dependencies=[Depends(auth)])
    def memory_personalization(): return call(engine.memory_personalization)
    @app.put("/api/memory/personalization",dependencies=[Depends(auth)])
    def update_memory_personalization(req:MemoryPersonalization):
        if req.confirm is not True:raise HTTPException(400,"Explicit owner confirmation required")
        return call(engine.set_memory_personalization,req.enabled)
    @app.get("/api/memory/search",dependencies=[Depends(auth)])
    def search(q:str=Query(min_length=1,max_length=200)): return call(engine.search_memory,q)
    @app.get("/api/memory/manage",dependencies=[Depends(auth)])
    def manage_memory(q:str=Query(default="",max_length=200),include_disabled:bool=True):
        return call(engine.manage_memory,q,include_disabled)
    @app.get("/api/memory/{memory_id}",dependencies=[Depends(auth)])
    def inspect_memory(memory_id:str): return call(engine.inspect_memory,memory_id)
    @app.post("/api/memory/{memory_id}/edit",dependencies=[Depends(auth)])
    def edit_memory(memory_id:str,req:MemoryEdit):
        if not req.confirm: raise HTTPException(409,"Explicit confirmation required")
        return call(engine.edit_memory,memory_id,req.text,req.expected_revision)
    @app.post("/api/memory/{memory_id}/enabled",dependencies=[Depends(auth)])
    def set_memory_enabled(memory_id:str,req:MemoryEnabled):
        if not req.confirm: raise HTTPException(409,"Explicit confirmation required")
        return call(engine.set_memory_enabled,memory_id,req.enabled,req.expected_revision)
    @app.post("/api/stop",dependencies=[Depends(auth)])
    def stop():
        nonlocal stop_incomplete
        from .browser_lab import invalidate_browser_approvals
        # Serialise STOP and resume: an immediate resume must not slip in before
        # all independently scoped approval/lease invalidations have finished.
        with control_lock:
            result = engine.set_stop(True)
            failures = []
            for name, cleanup in (
                ("sessions", sessions.cancel_all),
                ("phone_chat", lambda: phone_bridge.store.chat.stop() if phone_bridge is not None and phone_bridge.store is not None else None),
                ("specialists", specialists.stop_running),
                ("autonomous", autonomous.stop),
                ("objectives", objectives.stop),
                ("goal_insights", insights.stop),
                ("owned_desktop_editor", desktop_editor.stop),
                ("owned_computer_fixture", computer_fixture.stop),
                ("owned_native_notepad", native_notepad.stop),
                ("coding_workbench", coding_workbench.stop),
                ("connector_approval", connector_access.invalidate),
                ("local_image_approval", local_image.invalidate),
                ("offline_speech", speech.invalidate),
                ("audio_notes", audio_notes.stop),
                ("authenticated_browser_scope", auth_browser.stop),
                ("scoped_folder_grant", scope_files.revoke),
                ("signed_local_events", signed_events.stop),
                ("workspace_revision_approval", workspace_revisions.invalidate),
                ("browser_approval_and_leases", lambda: invalidate_browser_approvals(app)),
            ):
                try: cleanup()
                except Exception: failures.append(name)
            stop_incomplete=bool(failures)
            if failures:
                return JSONResponse(status_code=503,content={"detail":"Emergency STOP set; cleanup requires attention. Retry STOP before resuming.", "stopped":True,"cleanup_failed":failures})
            return {**result,"cleanup":"local_leases_invalidated"}
    @app.post("/api/resume",dependencies=[Depends(auth)])
    def resume():
        with control_lock:
            if stop_incomplete:
                raise HTTPException(409,"Retry emergency STOP cleanup before resuming")
            result=engine.set_stop(False)
            coding_workbench.resume()
            return result
    @app.delete("/api/memory/{memory_id}",dependencies=[Depends(auth)])
    def delete(memory_id:str,confirm:bool=Query(default=False)):
        if not confirm: raise HTTPException(409,"Explicit confirmation required")
        return call(engine.delete_memory,memory_id)
    from .desktop_editor import install_editor
    desktop_editor=install_editor(app,engine,auth)
    from .workspace_revisions import install_workspace_revisions
    workspace_revisions=install_workspace_revisions(app,engine,auth)
    install_autonomous(app,autonomous,auth,call,choose_model)
    install_insights(app,insights,auth,call)
    from .project_store import install_projects
    install_projects(app,engine,auth,call)
    from .computer_fixture import install_computer
    computer_fixture=install_computer(app,engine,auth)
    from .native_notepad import install_notepad
    native_notepad=install_notepad(app,engine,auth)
    from .coding_workbench import install_workbench
    coding_workbench=install_workbench(app,engine,auth)
    from .device_pairing import install_pairing
    install_pairing(app,engine,sessions,auth)
    from .browser_lab import router as browser_lab_router
    app.include_router(browser_lab_router,dependencies=[Depends(auth)])
    from .browser_authenticated import install_auth_browser
    auth_browser=install_auth_browser(app,engine,policy,auth,call)
    from .capability_registry import router as registry_router
    app.include_router(registry_router,dependencies=[Depends(auth)])
    from .audit_snapshot import install_audit_snapshot
    install_audit_snapshot(app,engine,auth)
    from .audit_journal import install_journal
    install_journal(app,engine,auth)
    app.include_router(connector_access.router,dependencies=[Depends(auth)])
    app.include_router(local_image.router,dependencies=[Depends(auth)])
    from .mcp_local import install_mcp
    from .custom_skills import install_custom_skills
    local_review=install_mcp(app,engine,auth)
    from .mcp_manifest import install_mcp_manifests
    install_mcp_manifests(app,engine,auth,local_review)
    from .bounded_model_task import install_bounded_model_task
    install_bounded_model_task(app,engine,policy,auth,local_review,choose_model)
    install_custom_skills(app,engine,auth,local_review)
    from .connector_builder import install_connector_builder
    install_connector_builder(app,engine,auth,local_review)
    from .generated_tools import install_generated_tools
    install_generated_tools(app,engine,auth,local_review)
    from .local_pages import install_local_pages
    install_local_pages(app,engine,auth)
    from .project_retrieval import install_retrieval
    from .project_facts import install_facts
    retrieval=install_retrieval(app,engine,auth,local_review,policy)
    retrieval.model_receipt=routes.record_semantic
    install_facts(app,engine,auth,retrieval)
    from .personal_facts import install_personal_facts
    install_personal_facts(app,engine,auth)
    from .objectives import ObjectiveStore, install_objectives
    objectives=ObjectiveStore(engine,app,policy)
    install_objectives(app,objectives,auth,call,choose_model)
    objectives.model_receipt=record_role_usage
    objectives.model_daily_usage=model_daily_usage
    from .project_research_reports import install_research_reports
    install_research_reports(app,engine,auth,local_review)
    install_phone_owner(app,phone_bridge,auth)
    install_speech(app,speech,auth,call)
    install_audio_notes(app,audio_notes,auth,call)
    from .scoped_files_api import install_scoped_files
    scope_files=install_scoped_files(app,engine,auth)
    from .signed_events import install_signed_events
    signed_events=install_signed_events(app,engine,auth)
    install_security_monitor(app,owner_auth_monitor,auth,connector_access,phone_bridge)
    web_root=Path(__file__).resolve().parent.parent / "web" / "out"
    if web_root.is_dir() and (web_root / "index.html").is_file():
        app.mount("/",StaticFiles(directory=web_root,html=True),name="dashboard")
    return app
