"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Step={id:string;role:string;args:unknown;depends_on:string[];when?:{stage_id:string;predicate:string};execution_mode?:string;state:string;attempts:number;started_at:number|null;finished_at:number|null;result:unknown};
type Objective={id:string;project_id:string|null;source:string;plan_hash:string;state:string;status:string;created_at:number;updated_at:number;notify_terminal?:boolean;conversation_delivery?:{session_id:string;state:string;message_id:string|null}|null;title:string;prompt:string|null;steps:Step[];progress:{completed:number;total:number;failed:number;skipped?:number}};
type Project={id:string;title:string;sessions?:string[]};
type Conversation={id:string;title:string;archived:boolean};
const message=(error:unknown)=>error instanceof Error?error.message:"Objective request failed.";
const post=(payload:unknown)=>({method:"POST",body:JSON.stringify(payload)});
const terminal=new Set(["completed","failed","cancelled"]);
const stageTime=(value:number|null|undefined)=>typeof value==="number"?new Date(value*1000).toLocaleString():"not recorded";
export function ObjectivePanel({token,request,stopped,selectedObjectiveId}:{token:string;request:RequestFn;stopped:boolean;selectedObjectiveId?:string|null}){
 const [objectives,setObjectives]=useState<Objective[]>([]),[projects,setProjects]=useState<Project[]>([]),[project,setProject]=useState(""),[prompt,setPrompt]=useState(""),[title,setTitle]=useState(""),[selected,setSelected]=useState(""),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[confirm,setConfirm]=useState(false),[notifyTerminal,setNotifyTerminal]=useState(false),[conversations,setConversations]=useState<Conversation[]>([]),[deliverySession,setDeliverySession]=useState("");
 useEffect(()=>{if(selectedObjectiveId){setSelected(selectedObjectiveId);setConfirm(false)}},[selectedObjectiveId]);
 const active=useRef(true),idempotency=useRef("");
 const refresh=async()=>{const data=await request<{objectives:Objective[]}>("/api/objectives",token);if(active.current)setObjectives(data.objectives)};
 useEffect(()=>{active.current=true;let live=true;
  const poll=async()=>{try{const data=await request<{objectives:Objective[]}>("/api/objectives",token);if(live)setObjectives(data.objectives)}catch(e){if(live)setError(message(e))}};
  void poll();void request<{projects:Project[]}>("/api/projects",token).then(v=>{if(live)setProjects(v.projects)}).catch(e=>{if(live)setError(message(e))});
  void request<{sessions:Conversation[]}>("/api/sessions",token).then(v=>{if(live)setConversations(v.sessions)}).catch(e=>{if(live)setError(message(e))});
  const timer=setInterval(()=>void poll(),2000);return()=>{live=false;active.current=false;clearInterval(timer)}
 },[token,request]);
 const act=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){if(active.current)setError(message(e))}finally{if(active.current)setBusy(false)}};
 const preview=()=>act(async()=>{if(stopped||!prompt.trim())return;if(!idempotency.current)idempotency.current=crypto.randomUUID();const obj=await request<Objective>("/api/objectives",token,post({prompt:prompt.trim(),...(title.trim()?{title:title.trim()}:{}),...(project?{project_id:project}:{}),idempotency_key:idempotency.current,notify_terminal:notifyTerminal,...(deliverySession?{delivery_session:deliverySession}:{})}));idempotency.current="";setSelected(obj.id);setConfirm(false);setNotice("Objective saved for review. No actions executed by preview.");await refresh()});
 const perform=(obj:Objective,action:"approve"|"pause"|"resume"|"cancel")=>act(async()=>{await request("/api/objectives/"+encodeURIComponent(obj.id)+"/"+action,token,post(action==="approve"?{plan_hash:obj.plan_hash}:{}));setConfirm(false);setNotice(action==="approve"?"Exact plan approved. Progress below comes from the actual persisted worker.":action==="cancel"?"Cancellation requested; completed receipts are retained.":action==="pause"?"Pause requested; see persisted stage state.":"Resume requested; see persisted stage state.");await refresh()});
 const chosen=objectives.find(o=>o.id===selected),state=chosen?.state??chosen?.status??"";
 return <section className="panel" aria-label="Persistent objective engine">
  <div className="panel-title"><h2>One-prompt objective</h2><span className="tag">Durable local worker</span></div>
  <p>Preview a bounded plan, review the exact actions, then let the local worker run. Closing this panel does not cancel a queued task. The worker requires the local service to remain available; unsupported requests cannot secretly gain tool permissions.</p>
  <form className="profile-form" onSubmit={event=>{event.preventDefault();void preview()}}>
   <label htmlFor="objective-project">Project scope</label><select id="objective-project" value={project} onChange={e=>{setProject(e.target.value);setDeliverySession("");idempotency.current=""}} disabled={busy||stopped}><option value="">General local workspace</option>{projects.map(p=><option key={p.id} value={p.id}>{p.title}</option>)}</select>
   <label htmlFor="objective-title">Objective title (optional)</label><input id="objective-title" maxLength={120} value={title} onChange={e=>{setTitle(e.target.value);idempotency.current=""}} disabled={busy||stopped}/>
   <label htmlFor="objective-prompt">What should the agent do?</label><textarea id="objective-prompt" value={prompt} maxLength={1500} onChange={e=>{setPrompt(e.target.value);idempotency.current=""}} rows={4} disabled={busy||stopped} placeholder="Describe the requested local workflow"/>
   <button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>{setPrompt("workflow: note: Prepare report; checklist: Review|Check evidence");idempotency.current=""}}>Use bounded local workflow example</button>
   <button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>{setPrompt("Research https://www.iana.org/domains/reserved | Explain reserved domains and then make a report");idempotency.current=""}}>Use public source-to-report example (select project)</button>
   <button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>{setPrompt("workflow: independent security scan: import os; if stage_1 findings present: note: Review flagged constructs; if stage_1 findings absent: note: No flagged constructs; report: Static review evidence");idempotency.current=""}}>Use independent conditional workflow example</button>
   <button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>{setPrompt("workflow: analyst: Evaluate the tradeoff between a short checklist and a detailed report; critic: Challenge the tradeoff between a short checklist and a detailed report; report: Specialist advisory drafts");idempotency.current=""}}>Use local analyst and critic example (configured model)</button>
   <label className="fine"><input type="checkbox" checked={notifyTerminal} disabled={busy||stopped} onChange={e=>{setNotifyTerminal(e.target.checked);idempotency.current=""}}/> Notify me in the local suggestions feed when this objective completes or fails (no external notifications).</label>
   <label htmlFor="objective-delivery">Return terminal receipt to conversation (optional)</label><select id="objective-delivery" value={deliverySession} onChange={e=>{setDeliverySession(e.target.value);idempotency.current=""}} disabled={busy||stopped}><option value="">Keep in objective history only</option>{conversations.filter(c=>!c.archived&&(project?projects.find(p=>p.id===project)?.sessions?.includes(c.id):!projects.some(p=>p.sessions?.includes(c.id)))).map(c=><option key={c.id} value={c.id}>{c.title}</option>)}</select>
   <p className="fine">A completed or failed objective delivers one verified summary with artifact IDs and bounded checklist results to the selected conversation, even after closing this panel. Scope and exact destination are included in the approval hash.</p>
   <button className="btn primary" disabled={busy||stopped||!prompt.trim()}>Preview objective plan</button>
  </form>
  {error&&<p role="alert" className="notice error">{error}</p>}{notice&&<p role="status" className="notice">{notice}</p>}
  <h3>Persisted objectives</h3>
  {!objectives.length&&<p className="fine">No objective records yet.</p>}
  <div className="settings-actions">{objectives.map(o=><button type="button" className={o.id===selected?"btn primary small":"btn secondary small"} key={o.id} aria-pressed={o.id===selected} onClick={()=>{setSelected(o.id);setConfirm(false)}}>{o.title}: {o.state??o.status}</button>)}</div>
  {chosen&&<article className="record" aria-label="Selected objective evidence">
    <div className="record-head"><h3>{chosen.title}</h3><span className="chip">{state}</span></div>
    <p className="fine">Project: {projects.find(p=>p.id===chosen.project_id)?.title??(chosen.project_id?"Scoped project":"General")} | Planner: {chosen.source} | Local terminal suggestion: {chosen.notify_terminal?"Enabled":"Off"}</p>
    <p className="fine prewrap">Objective ID: {chosen.id} | Exact plan SHA-256: {chosen.plan_hash}</p>
    {chosen.conversation_delivery&&<p className="fine prewrap">Exact conversation destination: {conversations.find(c=>c.id===chosen.conversation_delivery?.session_id)?.title??"Selected conversation"} ({chosen.conversation_delivery.session_id}) | Delivery: {chosen.conversation_delivery.state}</p>}
    <p>{chosen.prompt}</p>
    <label htmlFor="objective-progress">Completed stages: {chosen.progress.completed} / {chosen.progress.total}; failed: {chosen.progress.failed}; skipped: {chosen.progress.skipped??0}; running: {chosen.steps.filter(s=>s.state==="running").length}; waiting/retry: {chosen.steps.filter(s=>s.state==="waiting"||s.state==="retry").length}</label><progress id="objective-progress" value={chosen.progress.completed+(chosen.progress.skipped??0)} max={Math.max(1,chosen.progress.total)}/>
    {chosen.steps.map(s=><div className="workflow-step" key={s.id}><div className="record-head"><strong>{s.role.replaceAll("_"," ")}: {s.id}</strong><span className="chip">{s.state}</span></div><p className="fine">Dependencies: {s.depends_on.join(", ")||"none"} | Attempts: {s.attempts} | Mode: {s.execution_mode??"in-process"}</p>{s.when&&<p className="fine">Reviewed condition: {s.when.stage_id} {s.when.predicate.replaceAll("_"," ")}</p>}<p className="fine">Started: {stageTime(s.started_at)} | Finished: {stageTime(s.finished_at)}</p><details><summary>Exact stage arguments</summary><pre className="result">{JSON.stringify(s.args,null,2)}</pre></details>{s.result!=null&&<details open><summary>Actual recorded stage result</summary><pre className="result">{JSON.stringify(s.result,null,2)}</pre></details>}</div>)}
    <div className="settings-actions">
    {state==="awaiting_approval"&&!confirm&&<button className="btn primary" type="button" disabled={busy||stopped} onClick={()=>setConfirm(true)}>Review and approve exact plan</button>}
    {state==="awaiting_approval"&&confirm&&<><button className="btn primary" type="button" disabled={busy||stopped} onClick={()=>void perform(chosen,"approve")}>Confirm exact objective</button><button type="button" className="btn secondary" onClick={()=>setConfirm(false)}>Keep pending</button></>}
    {["queued","running","approved"].includes(state)&&<button className="btn secondary" type="button" disabled={busy||stopped} onClick={()=>void perform(chosen,"pause")}>Pause objective</button>}
    {state==="paused"&&<button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>void perform(chosen,"resume")}>Resume objective</button>}
    {!terminal.has(state)&&<button className="btn danger" type="button" disabled={busy} onClick={()=>void perform(chosen,"cancel")}>Cancel objective</button>}
    </div>
  </article>}
 </section>
}
