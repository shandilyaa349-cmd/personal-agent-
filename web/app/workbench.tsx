"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { consumeSSE } from "./chat-stream";
export type RequestFn = <T>(path:string,token:string,init?:RequestInit)=>Promise<T>;
type Message = {id:string;role:string;text:string;created_at:string;status:string};
type Session = {id:string;title:string;archived:boolean;created_at:string;updated_at:string;messages?:Message[]};
type Profile = {name:string;language:string;timezone:string};
type Props = {token:string;request:RequestFn;stopped:boolean;onPrepare:(text:string)=>void};
const stamp=(v:string)=>new Date(v).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"});
const err=(e:unknown)=>e instanceof Error?e.message:"Request failed";

export function Workbench({token,request,stopped,onPrepare}:Props) {
  const [sessions,setSessions]=useState<Session[]>([]);
  const [selected,setSelected]=useState<Session|null>(null);
  const [search,setSearch]=useState("");const [archived,setArchived]=useState(false);
  const [title,setTitle]=useState("");const [newTitle,setNewTitle]=useState("");
  const [text,setText]=useState("");const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");const [error,setError]=useState("");const [deleteId,setDeleteId]=useState<string|null>(null);
  const [stream,setStream]=useState<{sid:string;prompt:string;draft:string;phase:string}|null>(null);
  const active=useRef<{sid:string;controller:AbortController;started:boolean;cancelled:boolean}|null>(null);
  const chatMessages=useRef<HTMLDivElement|null>(null);
  useEffect(()=>{if(stream&&chatMessages.current)chatMessages.current.scrollTop=chatMessages.current.scrollHeight},[stream]);
  const mounted=useRef(false);const selectedId=useRef<string|null>(null);const loadVersion=useRef(0);const listVersion=useRef(0);
  const cancelStream=useCallback(async()=>{
    const run=active.current;if(!run||run.cancelled)return;
    run.cancelled=true;
    if(mounted.current)setStream(current=>current?.sid===run.sid?{...current,phase:"Cancelling"}:current);
    try {
      if(run.started)await fetch(`/api/sessions/${encodeURIComponent(run.sid)}/cancel`,{method:"POST",headers:{Authorization:`Bearer ${token}`},credentials:"same-origin",cache:"no-store",signal:AbortSignal.timeout(2000)});
    }finally {run.controller.abort()}
  },[token]);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;const run=active.current;if(run){run.cancelled=true;run.controller.abort()}active.current=null}},[token]);
  useEffect(()=>{if(stopped)void cancelStream().catch(()=>{})},[stopped,cancelStream]);
  const list=useCallback(async()=>{
    const version=++listVersion.current;
    const result=await request<{sessions:Session[]}>(`/api/sessions?q=${encodeURIComponent(search)}&include_archived=${archived}`,token);
    if(mounted.current&&version===listVersion.current)setSessions(result.sessions);
  },[request,token,search,archived]);
  useEffect(()=>{void list().catch(e=>{if(mounted.current)setError(err(e))})},[list]);
  const load=async(id:string)=>{const version=++loadVersion.current;selectedId.current=id;const s=await request<Session>(`/api/sessions/${encodeURIComponent(id)}`,token);if(mounted.current&&selectedId.current===id&&version===loadVersion.current){setSelected(s);setTitle(s.title)}};
  const selectSession=async(id:string)=>{
    if(id===selectedId.current)return;
    selectedId.current=id;++loadVersion.current;
    setText("");setNotice("");setError("");setStream(null);setSelected(null);setTitle("");
    await cancelStream().catch(()=>{});
    if(selectedId.current===id)await load(id).catch(e=>{if(mounted.current&&selectedId.current===id)setError(err(e))});
  };
  const action=async(fn:()=>Promise<void>,message="")=>{
    if(busy)return;setBusy(true);setError("");setNotice("");
    try{await fn();if(message)setNotice(message);await list()}catch(e){setError(err(e))}finally{setBusy(false)}
  };
  const create=()=>action(async()=>{const s=await request<Session>("/api/sessions",token,{method:"POST",body:JSON.stringify(newTitle.trim()?{title:newTitle.trim()}:{})});setNewTitle("");await load(s.id)},"Session created.");
  const rename=()=>selected&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(selected.id)}/rename`,token,{method:"POST",body:JSON.stringify({title:title.trim()})});await load(selected.id)},"Session renamed.");
  const archive=()=>selected&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(selected.id)}/archive`,token,{method:"POST",body:JSON.stringify({archived:!selected.archived})});await load(selected.id)},"Session archive status changed.");
  const remove=()=>deleteId&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(deleteId)}?confirm=true`,token,{method:"DELETE"});setDeleteId(null);setSelected(null);selectedId.current=null;++loadVersion.current;setTitle("");setText("")},"Session deleted.");
  const send=async()=>{
    if(!selected||selected.archived||stopped||busy||active.current||!text.trim())return;
    const sid=selected.id,submitted=text.trim(),run={sid,controller:new AbortController(),started:false,cancelled:false};
    active.current=run;setStream({sid,prompt:submitted,draft:"",phase:"Connecting"});setError("");setNotice("");
    let finished=false,terminalStatus="";
    try{
      const response=await fetch(`/api/sessions/${encodeURIComponent(sid)}/stream`,{method:"POST",headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json",Accept:"text/event-stream"},body:JSON.stringify({text:submitted}),credentials:"same-origin",cache:"no-store",signal:run.controller.signal});
      await consumeSSE(response,({event,data})=>{
        if(active.current!==run||run.cancelled||!mounted.current)return;
        if(event==="start"){
          if(data.session_id!==sid)throw new Error("Chat session mismatch");
          run.started=true;if(selectedId.current===sid)setText(current=>current.trim()===submitted?"":current);
          setStream(current=>current?.sid===sid?{...current,phase:"Generating"}:current);
        }else if(event==="delta"){
          if(!run.started||typeof data.text!=="string")throw new Error("Invalid chat delta");
          setStream(current=>current?.sid===sid?{...current,draft:(current.draft+String(data.text)).slice(0,16000)}:current);
        }else if(event==="done"){
          if(data.session_id!==sid)throw new Error("Chat session mismatch");
          finished=true;terminalStatus=typeof data.model_status==="string"?data.model_status:"unknown";
          if(selectedId.current===sid)setNotice(data.assistant?"Reply saved. No task executed.":`Message saved - model: ${terminalStatus}`);
        }else if(event==="error"){throw new Error(typeof data.detail==="string"?data.detail:"Chat stream failed")}
      });
    }catch(e){if(!run.cancelled&&mounted.current&&selectedId.current===sid)setError(err(e))}
    finally{
      if(mounted.current&&selectedId.current===sid){
        if(run.cancelled)setNotice("Cancellation requested. Saved history below is authoritative.");
        else if(!finished&&run.started)setNotice("Connection interrupted. Refreshing saved history.");
        // The authoritative session is fetched after completion or disconnect.
        await load(sid).catch(e=>{if(mounted.current&&selectedId.current===sid)setError(err(e))});
        if(mounted.current&&selectedId.current===sid)setStream(null);
      }
      if(active.current===run)active.current=null;
      if(mounted.current)await list().catch(()=>{});
    }
  };
  return <section className="panel inbox-panel"><div className="panel-title"><div><span className="eyebrow">MULTI-SESSION WORKBENCH</span><h2>Inbox &amp; Chat</h2></div><span className="tag">Local conversations</span></div>
    {error&&<div className="notice error" role="alert">{error}</div>}{notice&&<div className="notice" role="status">{notice}</div>}
    <div className="inbox-grid"><aside className="session-pane">
      <form onSubmit={e=>{e.preventDefault();void create()}}><label htmlFor="session-new">New session title</label><input id="session-new" placeholder="Optional title" maxLength={120} value={newTitle} onChange={e=>setNewTitle(e.target.value)}/><button className="btn primary" disabled={busy||stopped||!!stream}>+ New session</button></form>
      <label htmlFor="session-search">Find conversations</label><input id="session-search" placeholder="Search titles and messages" value={search} onChange={e=>setSearch(e.target.value)}/><label className="check-row"><input type="checkbox" checked={archived} onChange={e=>setArchived(e.target.checked)}/> Include archived</label>
      <div className="session-list">{sessions.map(s=><button key={s.id} disabled={busy} type="button" className={selected?.id===s.id?"session active":"session"} onClick={()=>void selectSession(s.id)}><strong>{s.title}</strong><small>{stamp(s.updated_at)} {s.archived?" · Archived":""}</small></button>)}
      {!sessions.length&&<p className="fine">No matching sessions.</p>}</div>
    </aside><div className="session-chat">{selected?<><div className="chat-header"><label htmlFor="session-title">Session title</label><div className="chat-title-row"><input id="session-title" value={title} maxLength={120} onChange={e=>setTitle(e.target.value)}/><button className="btn secondary small" disabled={busy||!!stream||!title.trim()||title===selected.title} onClick={()=>void rename()}>Rename</button></div><div className="settings-actions"><button className="btn secondary small" disabled={busy||!!stream} onClick={()=>void archive()}>{selected.archived?"Unarchive":"Archive"}</button><button className="btn subtle-danger small" disabled={busy||!!stream} onClick={()=>setDeleteId(selected.id)}>Delete session</button></div></div>
      <div ref={chatMessages} className="chat-messages" aria-label="Conversation messages">{(selected.messages??[]).map(m=><article key={m.id} className={"chat-message "+(m.role==="user"?"user":"assistant")}><div className="record-head"><span className="task-speaker"><span className="speaker-icon">{m.role==="user"?"Y":"✦"}</span>{m.role==="user"?"YOU":"ASSISTANT"}</span><span className="chip">{m.status}</span></div><p className="prewrap">{m.text}</p><small>{stamp(m.created_at)}</small>{m.role==="user"&&<button className="btn secondary small" disabled={stopped} onClick={()=>onPrepare(m.text)}>Prepare as task</button>}</article>)}
      {stream?.sid===selected.id&&<><article className="chat-message user"><div className="task-speaker">YOU</div><p className="prewrap">{stream.prompt}</p><small>Sending to local model</small></article><article className="chat-message assistant streaming-message"><div className="record-head"><span className="task-speaker">ASSISTANT</span><span className="chip">{stream.phase}</span></div><p className="prewrap">{stream.draft||"Waiting for local response..."}</p><small>Live draft only; saved after verified completion.</small></article></>}
      {!(selected.messages??[]).length&&!stream&&<div className="empty"><div className="empty-symbol">✦</div><h3>Start a conversation</h3><p>Messages are stored locally. Chat is separate from task execution.</p></div>}</div>
      <form onSubmit={e=>{e.preventDefault();void send()}}><label htmlFor="session-message">Message</label><textarea id="session-message" placeholder={selected.archived?"Unarchive to continue":"Ask the local assistant…"} value={text} onChange={e=>setText(e.target.value)} maxLength={2000} disabled={selected.archived||stopped||!!stream}/><div className="composer-row"><span>Optional model · no tool execution</span><button className="btn primary" disabled={busy||!!stream||stopped||selected.archived||!text.trim()}>{busy?"Working…":"Send message"}</button>{stream&&<button type="button" className="btn danger" disabled={stream.phase==="Cancelling"} onClick={()=>void cancelStream().catch(()=>{})}>Cancel response</button>}</div></form>
    </>:<div className="empty chat-empty"><div className="empty-symbol">✦</div><h3>Select or create a session</h3><p>Keep different conversations separate. Start a task from a message only when you choose.</p></div>}</div></div>
    {deleteId&&<div className="modal-wrap"><section role="dialog" aria-modal="true" aria-labelledby="session-delete-title" className="modal"><h2 id="session-delete-title">Delete this session?</h2><p>Remove this conversation and its saved messages. Separate tasks and artifacts are unaffected.</p><div className="settings-actions"><button className="btn secondary" onClick={()=>setDeleteId(null)}>Cancel</button><button className="btn danger" disabled={busy} onClick={()=>void remove()}>Confirm session delete</button></div></section></div>}
  </section>
}
export function ProfilePanel({token,request}:Pick<Props,"token"|"request">) {
 const [profile,setProfile]=useState<Profile|null>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [notice,setNotice]=useState("");
 useEffect(()=>{void request<Profile>("/api/profile",token).then(setProfile).catch(e=>setError(err(e)))},[request,token]);
 const save=async(e:React.FormEvent)=>{e.preventDefault();if(!profile)return;setBusy(true);setError("");setNotice("");try{setProfile(await request<Profile>("/api/profile",token,{method:"POST",body:JSON.stringify(profile)}));setNotice("Profile saved locally.")}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><h2>Local profile</h2><span className="tag">Private</span></div>{error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}{profile?<form className="profile-form" onSubmit={save}><label htmlFor="profile-name">Name</label><input id="profile-name" value={profile.name} maxLength={80} onChange={e=>setProfile({...profile,name:e.target.value})}/><label htmlFor="profile-language">Preferred language</label><select id="profile-language" value={profile.language} onChange={e=>setProfile({...profile,language:e.target.value})}><option>English</option><option>Hindi</option><option>Hinglish</option></select><label htmlFor="profile-timezone">Time zone (IANA)</label><input id="profile-timezone" value={profile.timezone} maxLength={60} onChange={e=>setProfile({...profile,timezone:e.target.value})}/><button className="btn primary" disabled={busy}>Save profile</button></form>:<p>Loading profile from the local service…</p>}</section>
}

type LabStatus={available:boolean;scope:unknown;takeover:unknown};
type LabResult={title:string;filled:unknown;submitted:boolean;receipt:unknown;rendered:unknown;approval_token:string|null};
export function BrowserLab({token,request,stopped}:Pick<Props,"token"|"request"|"stopped">) {
 const [status,setStatus]=useState<LabStatus|null>(null);const [result,setResult]=useState<LabResult|null>(null);const [text,setText]=useState("Synthetic fixture test");const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [confirm,setConfirm]=useState(false);const [approvalToken,setApprovalToken]=useState<string|null>(null);const [approvedText,setApprovedText]=useState("");
 useEffect(()=>{void request<LabStatus>("/api/browser-lab/status",token).then(setStatus).catch(e=>setError(err(e)))},[request,token]);
 const run=async(submit:boolean)=>{const input=text.trim();if(submit&&(!approvalToken||approvedText!==input))return;setBusy(true);setError("");setResult(null);setConfirm(false);try{const response=await request<LabResult>("/api/browser-lab/run",token,{method:"POST",body:JSON.stringify({text:input,...(submit?{approval:approvalToken}:{})})});setResult(response);setApprovalToken(response.approval_token);setApprovedText(input)}catch(e){setError(err(e));setApprovalToken(null)}finally{setBusy(false)}};
 const value=(v:unknown)=>typeof v==="string"?v:JSON.stringify(v,null,2)??"Not reported";
 return <section className="panel"><div className="panel-title"><div><span className="eyebrow">CONTROLLED BROWSER EXERCISE</span><h2>Browser fixture lab</h2></div><span className="tag">{status?.available?"Available":"Unavailable"}</span></div><p>Use only sample text. This isolated synthetic form is not a real website, external account, or general-purpose browser automation.</p>{error&&<div role="alert" className="notice error">{error}</div>}{status&&<dl className="diagnostics"><dt>Scope</dt><dd>{value(status.scope)}</dd><dt>Takeover</dt><dd>{value(status.takeover)}</dd></dl>}<label htmlFor="fixture-text">Synthetic fixture text</label><input id="fixture-text" value={text} onChange={e=>{setText(e.target.value);setApprovalToken(null);setResult(null)}} maxLength={120} disabled={busy||stopped}/><div className="settings-actions"><button className="btn secondary" disabled={!status?.available||!text.trim()||busy||stopped} onClick={()=>void run(false)}>Fill synthetic form</button><button className="btn primary" disabled={!status?.available||!approvalToken||approvedText!==text.trim()||busy||stopped} onClick={()=>setConfirm(true)}>Review synthetic submission</button></div>{result&&<article className="record"><h3>{result.title}</h3><dl className="diagnostics"><dt>Filled</dt><dd>{value(result.filled)}</dd><dt>Submitted</dt><dd>{result.submitted?"Yes":"No"}</dd><dt>Receipt</dt><dd>{value(result.receipt)}</dd></dl><pre className="result">{value(result.rendered)}</pre></article>}{confirm&&<div className="modal-wrap"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="fixture-approve"><h2 id="fixture-approve">Submit synthetic fixture?</h2><p>This will submit only the local test form with the following previously previewed sample text. Approval expires after 120 seconds:</p><pre className="result">{text}</pre><div className="settings-actions"><button className="btn secondary" onClick={()=>setConfirm(false)}>Cancel</button><button className="btn primary" disabled={busy||stopped} onClick={()=>void run(true)}>Confirm synthetic submission</button></div></section></div>}</section>
}

type Connector={id:string;name:string;status:string;scope:string;operations:string[];approval:string;external:boolean};
type Skill={id:string;title:string;version:string;description:string;required_tools:string[];inputs:string[];permissions:string};
type Preview={steps:{text:string;kind:string}[];approval_required:true;executed:false;notice:string};
export function RegistryPanel({token,request,stopped,onPlan}:Pick<Props,"token"|"request"|"stopped">&{onPlan:(steps:string[])=>void}) {
 const [connectors,setConnectors]=useState<Connector[]>([]);const [skills,setSkills]=useState<Skill[]>([]);
 const [note,setNote]=useState("");const [skillNote,setSkillNote]=useState("");const [error,setError]=useState("");const [id,setId]=useState("");
 const [title,setTitle]=useState("");const [body,setBody]=useState("");const [preview,setPreview]=useState<Preview|null>(null);const [busy,setBusy]=useState(false);
 useEffect(()=>{void Promise.all([request<{connectors:Connector[];note:string}>("/api/registry",token),request<{skills:Skill[];note:string}>("/api/skills",token)]).then(([r,s])=>{setConnectors(r.connectors);setNote(r.note);setSkills(s.skills);setSkillNote(s.note);setId(s.skills[0]?.id??"")}).catch(e=>setError(err(e)))},[token,request]);
 const choose=skills.find(s=>s.id===id);
 const prepare=async(e:React.FormEvent)=>{e.preventDefault();setError("");setPreview(null);setBusy(true);try{const p=await request<Preview>(`/api/skills/${encodeURIComponent(id)}/preview`,token,{method:"POST",body:JSON.stringify({title,body})});setPreview(p)}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <><section className="panel"><div className="panel-title"><h2>Connector registry</h2><span className="tag">Reported by local service</span></div>{error&&<div role="alert" className="notice error">{error}</div>}<p>{note||"Loading connector registry…"}</p><div className="registry-grid">{connectors.map(c=><article className="record" key={c.id}><div className="record-head"><strong>{c.name}</strong><span className="chip">{c.status.replaceAll("_"," ")}</span></div><p>{c.scope}</p><p className="fine">Approval: {c.approval}</p>{c.operations.length>0&&<p className="fine">Operations: {c.operations.join(", ")}</p>}</article>)}</div></section><section className="panel"><div className="panel-title"><h2>Built-in skills</h2><span className="tag">Reviewed templates</span></div><p>{skillNote||"Loading skills…"}</p>{skills.length>0&&<form className="profile-form" onSubmit={prepare}><label htmlFor="skill-select">Choose skill</label><select id="skill-select" value={id} onChange={e=>{setId(e.target.value);setPreview(null)}}>{skills.map(s=><option key={s.id} value={s.id}>{s.title} · v{s.version}</option>)}</select>{choose&&<p>{choose.description}<br/><small>Permissions: {choose.permissions}</small></p>}<label htmlFor="skill-title">Skill title</label><input id="skill-title" maxLength={80} required value={title} onChange={e=>{setTitle(e.target.value);setPreview(null)}}/><label htmlFor="skill-body">Skill content</label><textarea id="skill-body" maxLength={700} required value={body} onChange={e=>{setBody(e.target.value);setPreview(null)}}/><button className="btn primary" disabled={busy||stopped||!title.trim()||!body.trim()}>Preview skill steps</button></form>}{preview&&<div className="record"><h3>Exact preview · Not executed</h3><p>{preview.notice}</p>{preview.steps.map((s,i)=><div className="workflow-step" key={i}><span className="eyebrow">Step {i+1} · {s.kind}</span><pre className="result">{s.text}</pre></div>)}<button className="btn primary" disabled={stopped} onClick={()=>onPlan(preview.steps.map(s=>s.text))}>Review in workflow planner</button></div>}</section></>
}

type NavigationPreview={url:string;host:string;path:string;method:"GET";approval_token:string;expires_seconds:number;mode:string;network_used:boolean};
type NavigationRead={url:string;title:string;excerpt:string;fetched_at_utc:string;status:string;untrusted_content:boolean;mode:string;interactive:boolean;subresources_loaded:boolean;content_trust:string};
export function NavigationReader({token,request,stopped}:Pick<Props,"token"|"request"|"stopped">){
 const [url,setUrl]=useState("");const [preview,setPreview]=useState<NavigationPreview|null>(null);const [result,setResult]=useState<NavigationRead|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 useEffect(()=>{if(stopped)setPreview(null)},[stopped]);
 const prepare=async(e:React.FormEvent)=>{e.preventDefault();if(stopped||busy||!url.trim())return;setBusy(true);setError("");setPreview(null);setResult(null);try{setPreview(await request<NavigationPreview>("/api/browser-lab/navigation/preview",token,{method:"POST",body:JSON.stringify({url:url.trim()})}))}catch(e){setError(err(e))}finally{setBusy(false)}};
 const read=async()=>{if(!preview||stopped||busy)return;const exact=preview;setPreview(null);setBusy(true);setError("");try{setResult(await request<NavigationRead>("/api/browser-lab/navigation/read",token,{method:"POST",body:JSON.stringify({url:exact.url,approval_token:exact.approval_token})}))}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><div><span className="eyebrow">SCOPED PUBLIC READ</span><h2>Read a public URL</h2></div><span className="tag">Read-only text</span></div><p>Preview an exact HTTPS target, then approve one GET request. No website controls, sign-ins, forms, images, scripts or external subresources are loaded.</p>{error&&<div role="alert" className="notice error">{error}</div>}<form className="profile-form" onSubmit={prepare}><label htmlFor="nav-read-url">Public HTTPS URL</label><input id="nav-read-url" value={url} maxLength={2048} onChange={e=>{setUrl(e.target.value);setPreview(null);setResult(null)}} disabled={busy||stopped} placeholder="https://www.iana.org/"/><button className="btn secondary" disabled={busy||stopped||!url.trim()}>Preview URL target</button></form>{preview&&<article className="record"><h3>Exact GET target</h3><p className="prewrap">{preview.url}</p><p>Approval expires in {preview.expires_seconds} seconds. Preview did not fetch the page.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void read()}>Approve public read</button></article>}{result&&<article className="record"><div className="record-head"><span className="chip">{result.status}</span><span className="tag">Untrusted text</span></div><h3>{result.title}</h3><p className="prewrap">{result.url}</p><pre className="result">{result.excerpt}</pre><p className="fine">Fetched {stamp(result.fetched_at_utc)}. Content shown as inert text, no instructions executed.</p></article>}</section>
}
