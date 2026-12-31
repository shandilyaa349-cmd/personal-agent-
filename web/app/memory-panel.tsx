"use client";
import {useEffect,useRef,useState,useCallback} from "react";
import type {RequestFn} from "./workbench";
import {PersonalFactsPanel} from "./personal-facts-panel";
type Memory={id:string;text:string;created_at:string;updated_at:string;enabled:boolean;revision:number;source_task_id:string|null;provenance:string};
type Props={token:string;request:RequestFn;stopped:boolean;onChanged:()=>void};
const stamp=(value:string)=>new Date(value).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"});
const message=(error:unknown)=>error instanceof Error?error.message:"Memory request failed";
const source=(item:Memory)=>item.provenance==="explicit_remember_task"?"Explicit Remember task":"Legacy record · source not verified";

export function MemoryPanel({token,request,stopped,onChanged}:Props){
 const [items,setItems]=useState<Memory[]>([]);const [q,setQ]=useState("");const [includeDisabled,setIncludeDisabled]=useState(true);
 const [selected,setSelected]=useState<Memory|null>(null);const [mode,setMode]=useState<"inspect"|"edit"|"enabled"|"delete">("inspect");
 const [draft,setDraft]=useState("");const [review,setReview]=useState(false);const [busy,setBusy]=useState(false);const [loading,setLoading]=useState(true);
 const [error,setError]=useState("");const [notice,setNotice]=useState("");const [personalization,setPersonalization]=useState<boolean|null>(null);const [confirmPersonalization,setConfirmPersonalization]=useState(false);const version=useRef(0);const alive=useRef(false);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;++version.current}},[]);
 const load=useCallback(async()=>{
   const current=++version.current;setLoading(true);
   try{const response=await request<{memory:Memory[];limit:number}>(`/api/memory/manage?q=${encodeURIComponent(q)}&include_disabled=${includeDisabled}`,token);
      if(alive.current&&version.current===current)setItems(response.memory)}
   catch(e){if(alive.current&&version.current===current)setError(message(e))}
   finally{if(alive.current&&version.current===current)setLoading(false)}
 },[token,request,q,includeDisabled]);
 useEffect(()=>{const timer=setTimeout(()=>void load(),120);return()=>clearTimeout(timer)},[load]);
 useEffect(()=>{let active=true;setPersonalization(null);setConfirmPersonalization(false);
   request<{enabled:boolean}>("/api/memory/personalization",token).then(result=>{if(active)setPersonalization(result.enabled)}).catch(e=>{if(active)setError(message(e))});
   return()=>{active=false}
 },[token,request]);
 const changePersonalization=async(enabled:boolean)=>{
   if(busy)return;setBusy(true);setError("");setNotice("");
   try{const result=await request<{enabled:boolean}>("/api/memory/personalization",token,{method:"PUT",body:JSON.stringify({enabled,confirm:true})});
     if(alive.current){setPersonalization(result.enabled);setConfirmPersonalization(false);setNotice(result.enabled?"Saved-memory personalization enabled for future local chat prompts.":"Saved-memory personalization disabled for future local chat prompts.");onChanged()}}
   catch(e){if(alive.current)setError(message(e))}finally{if(alive.current)setBusy(false)}
 };
 const open=async(id:string,action:typeof mode)=>{
   if(busy)return;setBusy(true);setError("");setNotice("");setReview(false);
   try{const item=await request<Memory>(`/api/memory/${encodeURIComponent(id)}`,token);if(!alive.current)return;setSelected(item);setDraft(item.text);setMode(action)}
   catch(e){if(alive.current)setError(message(e))}finally{if(alive.current)setBusy(false)}
 };
 const mutate=async()=>{
   if(!selected||busy||stopped)return;setBusy(true);setError("");setNotice("");
   try{
      const endpoint=`/api/memory/${encodeURIComponent(selected.id)}`;
      if(mode==="delete"){
         const result=await request<{deleted:boolean}>(endpoint+"?confirm=true",token,{method:"DELETE"});
         if(!result.deleted)throw new Error("Memory was already removed; refresh the list");
         setNotice("Memory deleted.");
      }else if(mode==="edit"){
         await request<Memory>(endpoint+"/edit",token,{method:"POST",body:JSON.stringify({text:draft.trim(),expected_revision:selected.revision,confirm:true})});setNotice("Memory updated.");
      }else if(mode==="enabled"){
         await request<Memory>(endpoint+"/enabled",token,{method:"POST",body:JSON.stringify({enabled:!selected.enabled,expected_revision:selected.revision,confirm:true})});
         setNotice(selected.enabled?"Memory disabled from retrieval.":"Memory enabled for retrieval.");
      }else return;
      setSelected(null);setDraft("");setReview(false);await load();onChanged();
   }catch(e){if(alive.current){setError(message(e));setSelected(null);setDraft("");setReview(false);await load()}}
   finally{if(alive.current)setBusy(false)}
 };
 return <><PersonalFactsPanel token={token} request={request} stopped={stopped} onChanged={onChanged}/><section className="panel"><div className="panel-title"><div><span className="eyebrow">LOCAL MEMORY</span><h2>What I know</h2></div><span className="tag">{items.length} recent matches</span></div>
   <p>Memories are explicit saved facts, not hidden chat history. Disabled entries remain inspectable but are excluded from active memory retrieval. Edits and deletions do not rewrite historical tasks or conversation records.</p>
   {error&&<div className="notice error" role="alert">{error}</div>}{notice&&<div className="notice" role="status">{notice}</div>}
   <div className="notice"><h3>Saved-memory personalization: {personalization===null?"Loading":personalization?"On":"Off"}</h3><p>When enabled, relevant enabled saved facts may be included in future non-project local-model chat prompts. Off prevents this automatic retrieval without deleting anything. Explicit project search and memory management still work. Previous conversations, in-flight requests and copied task results are unchanged.</p>{personalization===true?<button className="btn secondary small" disabled={busy} onClick={()=>void changePersonalization(false)}>Disable automatic memory</button>:personalization===false?<><label className="check-row"><input type="checkbox" checked={confirmPersonalization} disabled={busy} onChange={e=>setConfirmPersonalization(e.target.checked)}/> Allow relevant saved facts in local chat prompts</label><button className="btn secondary small" disabled={busy||!confirmPersonalization} onClick={()=>void changePersonalization(true)}>Enable automatic memory</button></>:null}</div>
   <label htmlFor="memory-search">Search memory</label><input id="memory-search" placeholder="Search saved memories" maxLength={200} value={q} onChange={e=>setQ(e.target.value)}/>
   <label className="check-row memory-check"><input type="checkbox" checked={includeDisabled} onChange={e=>setIncludeDisabled(e.target.checked)}/> Include disabled memories</label>
   {loading&&<p className="fine" role="status">Loading memory records…</p>}
   {!loading&&items.length===0&&<div className="empty"><h3>No matching memories</h3><p>Use “Remember: …” to save an explicit memory.</p></div>}
   {items.map(item=><article className="record" key={item.id}><div className="record-head"><span className="eyebrow">{source(item)}</span><span className={"chip "+(item.enabled?"completed":"")}>{item.enabled?"Enabled":"Disabled"}</span></div><h3 className="prewrap">{item.text}</h3><div className="record-foot"><span>Updated {stamp(item.updated_at)} · Revision {item.revision}</span></div><div className="settings-actions"><button className="btn secondary small" disabled={busy} onClick={()=>void open(item.id,"inspect")}>Inspect</button><button className="btn secondary small" disabled={busy||stopped} onClick={()=>void open(item.id,"edit")}>Edit</button><button className="btn secondary small" disabled={busy||stopped} onClick={()=>void open(item.id,"enabled")}>{item.enabled?"Disable":"Enable"}</button><button className="btn subtle-danger small" disabled={busy||stopped} onClick={()=>void open(item.id,"delete")}>Delete</button></div></article>)}
   {selected&&<div className="modal-wrap"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="memory-dialog-title"><h2 id="memory-dialog-title">{mode==="inspect"?"Inspect memory":mode==="edit"?"Edit memory":mode==="enabled"?(selected.enabled?"Disable memory?":"Enable memory?"):"Delete memory?"}</h2>
     <dl className="diagnostics"><dt>Provenance</dt><dd>{source(selected)}</dd><dt>Source task ID</dt><dd>{selected.source_task_id??"Not available"}</dd><dt>Created</dt><dd>{stamp(selected.created_at)}</dd><dt>Updated</dt><dd>{stamp(selected.updated_at)}</dd><dt>Revision</dt><dd>{selected.revision}</dd><dt>Retrieval</dt><dd>{selected.enabled?"Enabled":"Disabled"}</dd></dl>
     <p className="prewrap">{selected.text}</p>
     {mode==="edit"&&!review&&<><label htmlFor="memory-edit">Replacement text</label><textarea id="memory-edit" value={draft} onChange={e=>setDraft(e.target.value)} maxLength={2000} disabled={busy||stopped}/></>}
     {mode==="edit"&&review&&<><p>Replace the current memory with:</p><pre className="result">{draft.trim()}</pre><p>Historical tasks are not rewritten.</p></>}
     {mode==="enabled"&&<p>{selected.enabled?"This removes the record from active retrieval without deleting it. Existing task results and chat history are unchanged.":"This makes the record available to explicit memory retrieval again."}</p>}
     {mode==="delete"&&<p>This removes the saved memory entry. Task and activity history may remain.</p>}
     <div className="settings-actions"><button className="btn secondary" disabled={busy} onClick={()=>{setSelected(null);setDraft("");setReview(false)}}>{mode==="inspect"?"Close":"Cancel"}</button>
     {mode==="edit"&&!review&&<button className="btn primary" disabled={busy||stopped||!draft.trim()||draft.trim()===selected.text} onClick={()=>setReview(true)}>Review edit</button>}
     {mode!=="inspect"&&(mode!=="edit"||review)&&<button className={mode==="delete"?"btn danger":"btn primary"} disabled={busy||stopped} onClick={()=>void mutate()}>{mode==="delete"?"Confirm delete":mode==="edit"?"Confirm edit":selected.enabled?"Confirm disable":"Confirm enable"}</button>}</div>
   </section></div>}
 </section></>
}
