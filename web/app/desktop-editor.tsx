"use client";

import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type Proof = {platform:string;process_id:number;ui_thread_id:number;windows_session_id:number;window_handle:string;control_handle:string;native_visible:boolean;active_input_desktop:boolean;target:string};
type Record = {editor_id:string;state:string;proof:Proof|null;receipt:{id:string;exact_readback:boolean;input_count:number;sha256:string}|null;reason:string|null;manual_takeover:boolean;agent_input_enabled:boolean;window_open:boolean};
type Preview = Record & {text:string;approval_token:string;expires_seconds:number;executed:false};
type Status = {available:boolean;scope:string;general_control:false;active:Record|null};
export function DesktopEditor({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const [text,setText]=useState("Synthetic editor sample");
 const [preview,setPreview]=useState<Preview|null>(null);
 const [status,setStatus]=useState<Status|null>(null);
 const [error,setError]=useState("");
 const [busy,setBusy]=useState(false);
 const active=status?.active;
 const msg=(e:unknown)=>e instanceof Error?e.message:"Owned editor request failed";
 const refresh=async()=>setStatus(await request<Status>("/api/desktop-editor/status",token));
 useEffect(()=>{
   let live=true;
   const poll=()=>void request<Status>("/api/desktop-editor/status",token).then(s=>{
     if(!live)return;setStatus(s);
     if(s.active?.state!=="preview")setPreview(null);
   }).catch(e=>{if(live)setError(msg(e))});
   poll();const id=setInterval(poll,1200);
   return()=>{live=false;clearInterval(id)};
 },[token,request]);
 useEffect(()=>{if(stopped)setPreview(null)},[stopped]);
 const prepare=async()=>{
   if(stopped||busy||active?.window_open)return;
   setBusy(true);setError("");setPreview(null);
   try{const p=await request<Preview>("/api/desktop-editor/preview",token,{method:"POST",body:JSON.stringify({text})});
     setPreview(p);setStatus({available:true,scope:"app_owned_native_editor",general_control:false,active:p});
   }catch(e){setError(msg(e))}finally{setBusy(false)}
 };
 const approve=async()=>{
   if(!preview||stopped||busy||active?.state!=="preview")return;
   const p=preview;setPreview(null);setBusy(true);setError("");
   try{const result=await request<Record>("/api/desktop-editor/approve",token,{method:"POST",body:JSON.stringify({editor_id:p.editor_id,approval_token:p.approval_token,text:p.text})});
     setStatus({available:true,scope:"app_owned_native_editor",general_control:false,active:result});
   }catch(e){setError(msg(e));await refresh().catch(()=>{})}finally{setBusy(false)}
 };
 const close=async()=>{
   if(!active||busy||!active.window_open)return;
   setPreview(null);setBusy(true);setError("");
   try{const result=await request<Record>("/api/desktop-editor/close",token,{method:"POST",body:JSON.stringify({editor_id:active.editor_id})});
     setStatus({available:true,scope:"app_owned_native_editor",general_control:false,active:result});
   }catch(e){setError(msg(e))}finally{setBusy(false)}
 };
 return <section className="panel">
  <div className="panel-title"><div><span className="eyebrow">LOCAL WINDOWS EDITOR</span><h2>Approved native text edit</h2></div><span className="tag">{status?.available?"Windows platform":"Unavailable / checking"}</span></div>
  <p>Open one visible, empty Personal Agent preview. Review the exact sample here, then approve one text insertion into that window. No browser tabs, other apps, global keys, mouse, clipboard, file access or screenshots. The native Take over button revokes agent input. Close or STOP discards the temporary window.</p>
  {error&&<div role="alert" className="notice error">{error}</div>}
  <label htmlFor="desktop-sample">Non-sensitive sample text</label>
  <input id="desktop-sample" value={text} maxLength={120} onChange={e=>setText(e.target.value)} disabled={busy||stopped||Boolean(active?.window_open)}/>
  <div className="actions"><button className="btn secondary" disabled={busy||stopped||!status?.available||Boolean(active?.window_open)||!text.trim()} onClick={()=>void prepare()}>Open owned preview</button>
   {active?.window_open&&<button className="btn secondary" disabled={busy} onClick={()=>void close()}>Close owned editor</button>}</div>
  {preview&&<article className="record"><h3>Review exact text before entering</h3><pre className="result">{preview.text}</pre><p>No text entered. Approval expires after {preview.expires_seconds} seconds.</p><button className="btn primary" disabled={busy||stopped||active?.state!=="preview"} onClick={()=>void approve()}>Approve this single edit</button></article>}
  {active&&<article className="record">
   <div className="record-head"><h3>{active.state.replaceAll("_"," ")}</h3><span className="chip">{active.window_open?"Owned window open":"Closed"}</span></div>
   {active.proof&&<p className="fine">OS session {active.proof.windows_session_id} · Process {active.proof.process_id} · Window {active.proof.window_handle} · Edit {active.proof.control_handle} · Verified on active Windows desktop: {active.proof.active_input_desktop&&active.proof.native_visible?"yes":"no"} (at preview)</p>}
   {active.receipt&&<><p role="status">Native control readback verified. One approved insertion, receipt {active.receipt.id}.</p><p className="fine">SHA-256 {active.receipt.sha256}</p></>}
   {active.manual_takeover&&<p>Manual takeover. Agent insertion and readback disabled.</p>}
   {active.reason&&<p>{active.reason}</p>}
  </article>}
 </section>
}
