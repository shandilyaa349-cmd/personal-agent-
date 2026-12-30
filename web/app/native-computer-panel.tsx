"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Observation={session_id:string;scope:string;control_tree:unknown;text:string;checked:boolean;first_visible_line:number;screenshot_png_base64:string;screenshot_sha256:string;observation_nonce:string;receipts:{id:string;action:string;target:string;verified_readback:boolean;after_sha256:string}[]};
type Plan={session_id:string;action:string;target:string;value:unknown;approval_token:string;expires_seconds:number};
const err=(e:unknown)=>e instanceof Error?e.message:"Owned fixture unavailable";
const post=(b:unknown)=>({method:"POST",body:JSON.stringify(b)});
export function NativeComputerPanel({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const [obs,setObs]=useState<Observation|null>(null),[lease,setLease]=useState(""),[plan,setPlan]=useState<Plan|null>(null),[action,setAction]=useState("click"),[text,setText]=useState("Synthetic local sample"),[lines,setLines]=useState(3),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const id=useRef("");
 useEffect(()=>()=>{if(id.current)void request("/api/computer-fixture/"+encodeURIComponent(id.current),token,{method:"DELETE"}).catch(()=>{});id.current=""},[token,request]);
 useEffect(()=>{if(stopped){setObs(null);setPlan(null);setLease("");id.current=""}},[stopped]);
 const endpoint=()=>"/api/computer-fixture/"+encodeURIComponent(id.current);
 const run=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const accept=(o:Observation)=>{setObs(o);setPlan(null);id.current=o.session_id};
 const start=()=>run(async()=>{if(stopped)return;accept(await request<Observation>("/api/computer-fixture/start",token,post({})))});
 const observe=()=>run(async()=>{if(stopped||lease||!id.current)return;accept(await request<Observation>(endpoint()+"/observe",token,post({})))});
 const prepare=()=>run(async()=>{if(stopped||lease||!obs)return;setPlan(await request<Plan>(endpoint()+"/plan",token,post({observation_nonce:obs.observation_nonce,action,target:action==="click"?"checkbox":"editor",...(action==="type"?{text}:action==="scroll"?{lines}:{})})))});
 const execute=()=>run(async()=>{if(stopped||lease||!plan)return;const p=plan;setPlan(null);accept(await request<Observation>(endpoint()+"/execute",token,post({approval_token:p.approval_token})));setNotice("Actual owned-control readback verified.")});
 const takeover=()=>run(async()=>{if(stopped||!obs)return;const r=await request<{lease_token:string}>(endpoint()+"/takeover",token,post({}));setLease(r.lease_token);setObs(null);setPlan(null);setNotice("Exclusive human lease active: agent screenshot and input disabled.")});
 const giveBack=()=>run(async()=>{if(stopped||!lease)return;accept(await request<Observation>(endpoint()+"/return",token,post({lease_token:lease,confirm_reset:true})));setLease("");setNotice("Owned fixture reset and lease returned. New observation required.")});
 const close=()=>run(async()=>{if(id.current){const r=await request<{closed:boolean}>(endpoint(),token,{method:"DELETE"});if(!r.closed)throw new Error("Close not yet confirmed; use global STOP.");}id.current="";setObs(null);setLease("");setPlan(null);setNotice("Owned native fixture closed.")});
 const png=obs?.screenshot_png_base64;
 return <section className="panel"><div className="panel-title"><h2>Observed Windows computer fixture</h2><span className="tag">{lease?"Exclusive human lease":obs?"Owned viewport":"Closed"}</span></div>
 <p>Real owned Win32 client-only screenshot and semantic child-control tree. Each observed nonce authorizes one exact click/type/scroll after review. No global pointer/keyboard, other app window, arbitrary screen capture, clipboard, terminal or remote control.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 {!obs&&!lease&&<button className="btn primary" disabled={busy||stopped} onClick={()=>void start()}>Open native computer fixture</button>}
 {obs&&<><article className="record"><h3>Verified owned observation</h3>{png&&png.length<=3000000&&/^[A-Za-z0-9+/=]+$/.test(png)&&<img src={"data:image/png;base64,"+png} alt="Actual owned Windows fixture client area" style={{maxWidth:"100%",height:"auto"}}/>}<p>Checkbox: {obs.checked?"Checked":"Unchecked"} · First visible editor line: {obs.first_visible_line}</p><pre className="result">{obs.text}</pre><details><summary>Owned control tree and screenshot receipt</summary><pre className="result">{JSON.stringify(obs.control_tree,null,2)}</pre><p className="fine">SHA-256 {obs.screenshot_sha256}</p></details></article>
 <button className="btn secondary small" disabled={busy||stopped} onClick={()=>void observe()}>Observe owned window</button><label htmlFor="native-action">Scoped native action</label><select id="native-action" value={action} disabled={busy||stopped} onChange={e=>{setAction(e.target.value);setPlan(null)}}><option value="click">Click owned checkbox</option><option value="type">Type into owned editor</option><option value="scroll">Scroll owned editor</option></select>
 {action==="type"&&<><label htmlFor="native-plan-text">Approved non-sensitive text</label><textarea id="native-plan-text" value={text} maxLength={120} onChange={e=>{setText(e.target.value);setPlan(null)}} disabled={busy||stopped}/></>}
 {action==="scroll"&&<><label htmlFor="native-scroll">Editor lines</label><input id="native-scroll" type="number" min={-10} max={10} value={lines} onChange={e=>{setLines(Number(e.target.value));setPlan(null)}} disabled={busy||stopped}/></>}
 <button className="btn secondary" disabled={busy||stopped} onClick={()=>void prepare()}>Plan exact observed action</button>
 {plan&&<article className="record"><h3>Review exact native plan</h3><p>{plan.action} · {plan.target} · {String(plan.value??"")}</p><p>One-use approval expires in {plan.expires_seconds} seconds. Changed observations fail closed.</p><button className="btn primary" disabled={stopped||busy} onClick={()=>void execute()}>Approve and verify native action</button></article>}
 {obs.receipts.map(r=><article key={r.id} className="record"><strong>{r.action} {r.target}</strong><p>{r.verified_readback?"Verified readback":"Unconfirmed"} · {r.id}</p></article>)}
 <button className="btn secondary" disabled={busy||stopped} onClick={()=>void takeover()}>Take exclusive native control</button></>}
 {lease&&<article className="record"><h3>Human control active</h3><p>Agent observation and input revoked. Returning control discards temporary fixture edits; no user files are affected.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void giveBack()}>Confirm reset and return control</button></article>}
 {!!id.current&&<button className="btn danger" disabled={busy} onClick={()=>void close()}>Close owned computer fixture</button>}
 </section>
}
