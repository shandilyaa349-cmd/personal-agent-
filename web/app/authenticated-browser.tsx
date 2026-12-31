"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Review={token:string;expires_seconds:number;account:string;lab_password:string;scope:string};
type Status={scope_id?:string;scope?:string;state:string;closed:boolean;profile_retained?:boolean;browser_restart_verified?:boolean;receipts?:Record<string,number>;expires_seconds?:number};
const base="/api/browser-lab/authenticated";
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});

export function AuthenticatedBrowserPanel({token,request,stopped}:Props){
 const [status,setStatus]=useState<Status>({state:"none",closed:true}),[review,setReview]=useState<Review|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const generation=useRef(0);
 const load=()=>request<Status>(base+"/status",token);
 useEffect(()=>{const n=++generation.current;setReview(null);void load().then(v=>{if(n===generation.current)setStatus(v)}).catch(()=>{});return()=>{generation.current++}},[token,request]);
 useEffect(()=>{if(stopped){generation.current++;setReview(null);void load().then(setStatus).catch(()=>{})}},[stopped]);
 const run=async(fn:(n:number)=>Promise<void>)=>{if(busy)return;const n=++generation.current;setBusy(true);setError("");try{await fn(n)}catch(e){if(n===generation.current)setError(e instanceof Error?e.message:"Scoped browser unavailable")}finally{setBusy(false)}};
 const ask=()=>void run(async n=>{const r=await request<Review>(base+"/preview",token,post({confirm:true}));if(n===generation.current)setReview(r)});
 const start=()=>void run(async n=>{if(!review)return;const r=await request<Status>(base+"/start",token,post({confirm:true,token:review.token}));if(n===generation.current){setReview(null);setStatus(r)}});
 const act=(action:string)=>void run(async n=>{if(!status.scope_id)return;const r=await request<Status>(base+"/"+action,token,post({confirm:true,scope_id:status.scope_id}));if(n===generation.current)setStatus(r)});
 const revoke=()=>void run(async n=>{await request(base+"/revoke",token,post({confirm:true}));const r=await load();if(n===generation.current){setReview(null);setStatus(r)}});
 return <section className="panel"><div className="panel-title"><h2>Isolated sign-in lab</h2><span className="tag">Synthetic only</span></div>
 <p>Open a separate laptop Chromium profile for an actual disposable local HTTP account. No real account or credential allowed. Only the exact temporary loopback portal can be reached. Cross-origin traffic is blocked; profile expires after five minutes or revoke.</p>
 <p>Status: <strong>{status.state.replace(/_/g," ")}</strong>. {status.scope&&<>Exact portal: {status.scope}.</>}</p>
 {error&&<p role="alert" className="notice error">{error}</p>}
 <button className="btn secondary" disabled={busy} onClick={()=>void run(async n=>{const r=await load();if(n===generation.current)setStatus(r)})}>Refresh scoped session</button>
 {status.closed&&<button className="btn secondary" disabled={busy||stopped} onClick={ask}>Review owner-operated login scope</button>}
 {review&&<article className="record"><h3>Authorize disposable local login only</h3><p>In the isolated Chromium window, manually enter the lab account <code>{review.account}</code> and synthetic password <code>{review.lab_password}</code>. Never enter a real account. The assistant does not take screenshots or type login credentials. The browser profile is private to this lab.</p><button className="btn primary" disabled={busy||stopped} onClick={start}>Approve and open owner-controlled login window</button><button className="btn secondary" disabled={busy} onClick={()=>setReview(null)}>Discard preview</button></article>}
 {status.state==="owner_takeover"&&<article className="record"><h3>Manual owner takeover</h3><p>Sign in directly in the separate Chromium login window using the synthetic lab account. Then explicitly return control to verify the read-only authenticated page. No account content is captured during sign-in.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>act("return")}>I completed synthetic sign-in; return control</button></article>}
 {status.state==="authenticated"&&<article className="record"><p>Actual local authenticated page read verified. {status.browser_restart_verified&&"Cookie persisted across an approved Chromium restart."}</p><button className="btn secondary" disabled={busy||stopped} onClick={()=>act("pause")}>Close browser, retain this isolated profile until expiry</button></article>}
 {status.state==="paused"&&<button className="btn primary" disabled={busy||stopped} onClick={()=>act("restart")}>Approve restarting same profile and verify session</button>}
 {!status.closed&&<button className="btn danger" disabled={busy} onClick={revoke}>Revoke scope and delete private browser profile</button>}
 {status.receipts&&<pre className="preview-output">{JSON.stringify(status.receipts,null,2)}</pre>}
 </section>
}
