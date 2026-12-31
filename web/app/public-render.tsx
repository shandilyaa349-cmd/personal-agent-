"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Plan={url:string;host:string;path:string;approval_token:string;expires_seconds:number;scope:string;network_used:boolean};
type Rendered={url:string;title:string;status:string;visible_text:string;source_body_bytes:number;source_body_sha256:string;browser_received_body_sha256:string;dom_visible_text_sha256:string;screenshot_png_base64:string;screenshot_sha256:string;verification:{title_matches_source:boolean;overlap_words:number;dom_visible_word_count:number};link_candidates:{url:string;label:string;requires_new_approval:boolean}[];note:string;browser_closed:boolean};
const prefix="/api/browser-lab/public-render";
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
export function PublicRenderPanel({token,request,stopped}:Props){
  const [url,setUrl]=useState("https://www.iana.org/domains/reserved"),[plan,setPlan]=useState<Plan|null>(null),[result,setResult]=useState<Rendered|null>(null),[verifiedImage,setVerifiedImage]=useState("");
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const generation=useRef(0);
  const clear=()=>{generation.current++;setPlan(null)};
  useEffect(()=>{generation.current++;setPlan(null);setResult(null);setVerifiedImage("")},[token]);
  useEffect(()=>{if(stopped){generation.current++;setPlan(null)}},[stopped]);
  const run=async(fn:(g:number)=>Promise<void>)=>{const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"Public render failed")}finally{setBusy(false)}};
  const preview=()=>run(async g=>{setPlan(null);const p=await request<Plan>(prefix+"/preview",token,post({url:url.trim()}));if(g===generation.current)setPlan(p)});
  const render=()=>run(async g=>{if(!plan)return;const exact=plan;setPlan(null);setResult(null);setVerifiedImage("");
    const r=await request<Rendered>(prefix+"/render",token,post({url:exact.url,approval_token:exact.approval_token}));
    if(r.url!==exact.url||!r.browser_closed||r.source_body_sha256!==r.browser_received_body_sha256||r.screenshot_png_base64.length>1400000)throw new Error("Verified render receipt mismatch");
    const bytes=Uint8Array.from(atob(r.screenshot_png_base64),v=>v.charCodeAt(0));
    if(bytes.length<8||bytes[0]!==137||bytes[1]!==80||bytes[2]!==78||bytes[3]!==71)throw new Error("Invalid screenshot");
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))).map(b=>b.toString(16).padStart(2,"0")).join("");
    if(sha!==r.screenshot_sha256)throw new Error("Screenshot integrity mismatch");
    if(g===generation.current){setResult(r);setVerifiedImage("data:image/png;base64,"+r.screenshot_png_base64)}
  });
  return <section className="panel"><h2>Rendered public HTTPS document</h2><p>One explicitly approved pinned public HTTPS read, followed by actual isolated Chromium rendering. This is an inert snapshot: no live page scripts, remote assets, logins, forms, redirects or interactive external browser control.</p>
    {error&&<p className="notice error" role="alert">{error}</p>}
    <label>Exact public HTTPS URL<input value={url} maxLength={512} disabled={busy||stopped} onChange={e=>{setUrl(e.target.value);clear()}}/></label>
    <button className="btn secondary" disabled={busy||stopped||!url.trim()} onClick={()=>void preview()}>Preview read-only render scope</button>
    {plan&&<article className="record"><h3>Approve exactly this destination</h3><p>{plan.url}</p><p>{plan.scope}</p><button className="btn" disabled={busy||stopped} onClick={()=>void render()}>Approve exact public document render</button><button className="btn secondary" disabled={busy} onClick={clear}>Discard</button></article>}
    {result&&<article className="record"><h3>{result.title}</h3><p>{result.url}</p><p>{result.source_body_bytes} source bytes; verified exact browser response SHA: {result.browser_received_body_sha256}</p><p>Independent title match: {String(result.verification.title_matches_source)}; {result.verification.overlap_words} matching words. Browser closed: {String(result.browser_closed)}.</p>{verifiedImage&&<img alt="Verified isolated rendered snapshot of public document" src={verifiedImage} style={{maxWidth:"100%",height:"auto"}}/>}<p>{result.note}</p><pre className="preview-output">{result.visible_text}</pre>
    <h4>Choose another document (fresh approval required)</h4>{result.link_candidates.map(link=><button className="btn secondary" key={link.url} disabled={busy||stopped} title={link.url} onClick={()=>{setUrl(link.url);clear()}}>{link.label||link.url}</button>)}</article>}
  </section>;
}
