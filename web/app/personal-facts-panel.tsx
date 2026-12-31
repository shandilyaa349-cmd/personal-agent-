"use client";
import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type Version={id:string;revision:number;value:string;decision:string;reason:string;created_at:string;source_state:string;source:{kind:string;session_id?:string;message_id?:string;quote?:string}};
type Fact={fact_id:string;kind:"fact"|"preference";key:string;revision:number;active:Version;conflicts:Version[];history:Version[];status:string};
type Session={id:string;title:string;messages?:{id:string;role:string;text:string}[]};
const label=(s:string)=>s.replaceAll("_"," ");
export function PersonalFactsPanel({token,request,stopped,onChanged}:{token:string;request:RequestFn;stopped:boolean;onChanged:()=>void}){
 const [facts,setFacts]=useState<Fact[]>([]),[kind,setKind]=useState<"fact"|"preference">("fact"),[key,setKey]=useState(""),[value,setValue]=useState(""),[reason,setReason]=useState("");
 const [source,setSource]=useState<"manual"|"session">("manual"),[sessions,setSessions]=useState<Session[]>([]),[sid,setSid]=useState(""),[messages,setMessages]=useState<NonNullable<Session["messages"]>>([]),[mid,setMid]=useState("");
 const [correction,setCorrection]=useState<Fact|null>(null),[review,setReview]=useState(false),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[error,setError]=useState("");
 const load=async()=>{const r=await request<{facts:Fact[]}>("/api/personal-facts",token);setFacts(r.facts)};
 useEffect(()=>{void load().catch(e=>setError(String(e.message??e)))},[token,request]);
 const run=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(e instanceof Error?e.message:"Personal fact operation failed")}finally{setBusy(false)}};
 const reset=()=>{setCorrection(null);setReview(false);setKey("");setValue("");setReason("");setSource("manual");setSid("");setMid("");setMessages([])};
 const chooseSource=(v:"manual"|"session")=>{setSource(v);setSid("");setMid("");setMessages([]);if(v==="session")void run(async()=>setSessions((await request<{sessions:Session[]}>("/api/sessions",token)).sessions))};
 const chooseSession=(id:string)=>{setSid(id);setMid("");setMessages([]);if(id)void run(async()=>setMessages(((await request<Session>("/api/sessions/"+encodeURIComponent(id),token)).messages??[]).filter(x=>x.role==="user")))};
 const save=()=>run(async()=>{
   const r=await request<Fact&{duplicate:boolean}>("/api/personal-facts",token,{method:"POST",body:JSON.stringify({kind,key:key.trim(),value:value.trim(),mode:correction?"correct":"assert",...(correction?{expected_revision:correction.revision}:{}),reason:reason.trim(),source,...(source==="session"?{session_id:sid,message_id:mid}:{}),confirm:true})});
   setNotice(r.duplicate?"A matching owner assertion already exists.":r.status==="conflict_unresolved"?"Contradiction preserved. Review the current and conflicting values before correcting.":"Personal fact history saved.");reset();await load();onChanged();
 });
 return <section className="panel" aria-label="Personal fact reconciliation"><div className="panel-title"><div><span className="eyebrow">OWNER-APPROVED CONTEXT</span><h2>Personal facts and preferences</h2></div><span className="tag">Versioned</span></div>
 <p className="fine">Record a named subject and its value, with an explicit personal assertion or an exact non-project user message. Contradictions remain unresolved until you review and correct the latest revision. Only current, compatible source-available values may enter opt-in local global chat; no project facts are merged and no external truth is inferred.</p>
 {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
 {facts.map(f=><article className="record" key={f.fact_id}><h3>{f.key}</h3><span className="chip">{label(f.kind)} · {label(f.status)}</span><p>Current: {f.active.value}</p><p className="fine">Revision {f.revision} · {label(f.active.source_state)}</p>
 {f.conflicts.map(c=><p role="note" key={c.id}>Unresolved assertion: {c.value} (revision {c.revision})</p>)}
 <details><summary>Review provenance and history</summary>{f.history.map(v=><div key={v.id} className="goal-box"><strong>Revision {v.revision} · {label(v.decision)}</strong><p>{v.value}</p><p className="fine">{label(v.source_state)} · {v.created_at}</p>{v.reason&&<p>Reason: {v.reason}</p>}{v.source.kind==="session"&&<p className="fine">User message {v.source.message_id} from session {v.source.session_id}: {v.source.quote}</p>}</div>)}</details>
 <div className="settings-actions"><button className="btn secondary small" disabled={busy||stopped} onClick={()=>{setReview(false);setCorrection(f);setKind(f.kind);setKey(f.key);setValue(f.active.value);setReason("");setSource("manual");setSid("");setMid("");setMessages([])}}>Correct latest fact</button>
 <button className="btn secondary small" disabled={busy||stopped} onClick={()=>void run(async()=>{if(!window.confirm("Delete this complete personal fact history? Source messages remain."))return;await request("/api/personal-facts/"+f.fact_id+"?expected_revision="+f.revision+"&confirm=true",token,{method:"DELETE"});await load();onChanged();setNotice("Personal fact history removed.")})}>Delete personal fact history</button></div></article>)}
 <form className="profile-form" onSubmit={e=>{e.preventDefault();setReview(true)}}>
 <h3>{correction?"Explicit correction to revision "+correction.revision:"Add personal assertion"}</h3>
 <label htmlFor="personal-fact-kind">Record type</label><select id="personal-fact-kind" disabled={busy||stopped||!!correction||review} value={kind} onChange={e=>setKind(e.target.value as typeof kind)}><option value="fact">Fact</option><option value="preference">Preference</option></select>
 <label htmlFor="personal-fact-key">Named subject</label><input id="personal-fact-key" maxLength={80} disabled={busy||stopped||!!correction||review} value={key} onChange={e=>setKey(e.target.value)} placeholder="Favorite fruit"/>
 <label htmlFor="personal-fact-value">Current value</label><input id="personal-fact-value" maxLength={600} disabled={busy||stopped||review} value={value} onChange={e=>setValue(e.target.value)}/>
 {correction&&<><label htmlFor="personal-fact-reason">Correction reason</label><input id="personal-fact-reason" maxLength={300} disabled={busy||stopped||review} value={reason} onChange={e=>setReason(e.target.value)}/></>}
 <label htmlFor="personal-fact-source">Provenance</label><select id="personal-fact-source" disabled={busy||stopped||review} value={source} onChange={e=>chooseSource(e.target.value as typeof source)}><option value="manual">Explicit owner assertion</option><option value="session">Verbatim user-message value</option></select>
 {source==="session"&&<><label htmlFor="personal-source-session">Source conversation</label><select id="personal-source-session" value={sid} disabled={busy||stopped||review} onChange={e=>chooseSession(e.target.value)}><option value="">Choose non-project conversation</option>{sessions.map(s=><option key={s.id} value={s.id}>{s.title}</option>)}</select><label htmlFor="personal-source-message">Exact user message</label><select id="personal-source-message" value={mid} disabled={busy||stopped||review} onChange={e=>setMid(e.target.value)}><option value="">Choose user message</option>{messages.map(m=><option key={m.id} value={m.id}>{m.text.slice(0,120)}</option>)}</select></>}
 {!review?<button className="btn primary" disabled={busy||stopped||!key.trim()||!value.trim()||!!correction&&!reason.trim()||source==="session"&&(!sid||!mid)}>Review personal fact</button>:<div className="goal-box"><h3>Confirm exact assertion</h3><p>{key}: {value}</p><p className="fine">{correction?"Replace active version only after exact revision review.":"Different existing value will be shown as an unresolved conflict."}</p><button type="button" className="btn primary" disabled={busy||stopped} onClick={()=>void save()}>Approve personal fact</button><button type="button" className="btn secondary" disabled={busy} onClick={()=>setReview(false)}>Back to review</button></div>}
 <button className="btn secondary" type="button" disabled={busy} onClick={reset}>Clear personal fact draft</button></form>
 </section>
}
