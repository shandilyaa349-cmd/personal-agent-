"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";
type Base={token:string;request:RequestFn;stopped:boolean};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
type ImageStatus={configured:boolean;checkpoint:string|null;memory_ready:boolean;ram_available_bytes:number|null;minimum_available_bytes:number};
type ImageReview={approval_token:string;checkpoint:string;prompt:string;seed:number;dimensions:number[];steps:number;destination:string;note:string};
type ImageReceipt={artifact_id:string;sha256:string;bytes:number;provider_receipt:string;model:string;metadata_removed:boolean};
export function LocalImagePanel({token,request,stopped,onChanged}:Base&{onChanged:()=>void}){
 const [status,setStatus]=useState<ImageStatus|null>(null),[prompt,setPrompt]=useState(""),[seed,setSeed]=useState(42),[plan,setPlan]=useState<ImageReview|null>(null),[result,setResult]=useState<ImageReceipt|null>(null),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const gen=useRef(0);
 const load=async()=>{try{setStatus(await request<ImageStatus>("/api/local-image/status",token))}catch{setError("Image provider status unavailable")}};
 useEffect(()=>{void load();return()=>{gen.current++}},[token,request]);
 useEffect(()=>{if(stopped){gen.current++;setPlan(null);setResult(null)}},[stopped]);
 const run=async(f:(n:number)=>Promise<void>)=>{if(busy)return;const n=++gen.current;setBusy(true);setError("");try{await f(n)}catch(e){if(n===gen.current)setError(e instanceof Error?e.message:"Image request failed")}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><h2>Local image model</h2><button className="btn secondary small" onClick={()=>void load()}>Refresh</button></div>
 <p>Optional owner-installed ComfyUI checkpoint, no paid API or automatic model download. Requires licensed model and at least 4 GiB available RAM.</p>
 <div className="notice">{status?.configured?(status.memory_ready?"Configured, inference not yet verified":"Configured, insufficient available RAM"):"Not configured. Image generation unavailable."}</div>
 <label>Image description<textarea value={prompt} maxLength={600} disabled={busy||stopped} onChange={e=>{setPrompt(e.target.value);setPlan(null)}}/></label>
 <label>Seed<input type="number" min={0} max={2147483647} value={seed} disabled={busy||stopped} onChange={e=>{setSeed(Number(e.target.value));setPlan(null)}}/></label>
 <button className="btn primary" disabled={busy||stopped||!prompt.trim()||!status?.configured||!status?.memory_ready} onClick={()=>void run(async n=>{const v=await request<ImageReview>("/api/local-image/preview",token,post({prompt,seed}));if(n===gen.current)setPlan(v)})}>Review exact image job</button>
 {plan&&<article className="record"><h3>Review before generation</h3><p>{plan.checkpoint} · {plan.dimensions.join(" × ")} · {plan.steps} steps · seed {plan.seed}</p><pre className="result">{plan.prompt}</pre><p>{plan.note}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void run(async n=>{const v=await request<ImageReceipt>("/api/local-image/run",token,post({prompt:plan.prompt,seed:plan.seed,approval_token:plan.approval_token}));if(n===gen.current){setResult(v);setPlan(null);onChanged()}})}>Approve local generation</button><button className="btn secondary" onClick={()=>setPlan(null)}>Cancel review</button></article>}
 {busy&&<p role="status">Waiting for local provider; no result until actual output is verified.</p>}{error&&<p role="alert" className="notice error">{error}</p>}{result&&<article className="record"><h3>Verified PNG registered in Files</h3><p>{result.bytes} bytes · SHA-256 {result.sha256}</p></article>}</section>
}
type Grant={grant_id:string;connector:string;scopes:string[];account_hint:string};
type Review={provider:string;grant_id:string;account:string;destination:string;fields:string;approval_token:string;oauth_scope_recommended:string};
export function GoogleMetadataPanel({token,request,stopped}:Base){
 const [grants,setGrants]=useState<Grant[]>([]),[provider,setProvider]=useState("gmail"),[grant,setGrant]=useState(""),[account,setAccount]=useState(""),[plan,setPlan]=useState<Review|null>(null),[result,setResult]=useState(false),[error,setError]=useState(""),[busy,setBusy]=useState(false);
 const gen=useRef(0);
 const load=async()=>{try{const v=await request<{grants:Grant[]}>("/api/connectors/vault",token);setGrants(v.grants)}catch{setError("Local credential vault unavailable")}};
 useEffect(()=>{void load();return()=>{gen.current++}},[token,request]);
 useEffect(()=>{if(stopped){gen.current++;setPlan(null);setResult(false)}},[stopped]);
 const action=async(f:(n:number)=>Promise<void>)=>{if(busy)return;const n=++gen.current;setBusy(true);setError("");try{await f(n)}catch(e){if(n===gen.current)setError(e instanceof Error?e.message:"Metadata read failed")}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><h2>Google account metadata</h2><button className="btn secondary small" onClick={()=>void load()}>Refresh grants</button></div><p>Read-only account identity for Gmail, Calendar and Drive. Provision scoped OAuth in the local vault CLI; never paste credentials here. No inbox, calendar event, Drive file or external send access.</p>
 <label>Provider<select value={provider} disabled={busy||stopped} onChange={e=>{setProvider(e.target.value);setGrant("");setPlan(null);setResult(false)}}><option value="gmail">Gmail</option><option value="calendar">Calendar</option><option value="drive">Drive</option></select></label>
 <label>Local grant<select value={grant} disabled={busy||stopped} onChange={e=>{setGrant(e.target.value);setPlan(null);setResult(false)}}><option value="">Choose one</option>{grants.filter(g=>g.connector===provider&&g.scopes.length===1&&g.scopes[0]===provider+".read").map(g=><option key={g.grant_id} value={g.grant_id}>{g.account_hint||"Protected grant"} ({g.grant_id.slice(0,8)})</option>)}</select></label>
 <label>Exact account email<input type="email" value={account} disabled={busy||stopped} onChange={e=>{setAccount(e.target.value);setPlan(null);setResult(false)}}/></label>
 <button className="btn primary" disabled={!grant||!account||busy||stopped} onClick={()=>void action(async n=>{const v=await request<Review>("/api/connectors/google/preview",token,post({provider,grant_id:grant,account}));if(n===gen.current)setPlan(v)})}>Review metadata read</button>
 {plan&&<article className="record"><h3>Exact read approval</h3><p>{plan.destination} · fields: {plan.fields}</p><p>Account: {plan.account}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void action(async n=>{const v=await request<{account_matched:boolean}>("/api/connectors/google/read",token,post({provider:plan.provider,grant_id:plan.grant_id,account:plan.account,approval_token:plan.approval_token}));if(n===gen.current){setPlan(null);setResult(v.account_matched)}})}>Approve read-only request</button><button className="btn secondary" onClick={()=>setPlan(null)}>Cancel</button></article>}
 {result&&<p role="status">Provider returned matching account identity.</p>}{error&&<p role="alert" className="notice error">{error}</p>}</section>
}
export function PublicSocialPanel({token,request,stopped}:Base){
 const [account,setAccount]=useState(""),[plan,setPlan]=useState<{account:string;destination:string;approval_token:string}|null>(null),[result,setResult]=useState<{account:string;profile_url:string;locked:boolean;bot:boolean}|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const gen=useRef(0);useEffect(()=>{if(stopped){gen.current++;setPlan(null);setResult(null)}},[stopped]);useEffect(()=>()=>{gen.current++},[]);
 const action=async(f:(n:number)=>Promise<void>)=>{if(busy)return;const n=++gen.current;setBusy(true);setError("");try{await f(n)}catch(e){if(n===gen.current)setError(e instanceof Error?e.message:"Public profile unavailable")}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><h2>Mastodon public account lookup</h2><span className="tag">Read only</span></div><p>Official public API on mastodon.social. No account login, posting, following, messages or private content.</p>
 <label>Exact local username<input value={account} maxLength={30} disabled={busy||stopped} onChange={e=>{setAccount(e.target.value);setPlan(null);setResult(null)}}/></label>
 <button className="btn primary" disabled={!account.trim()||busy||stopped} onClick={()=>void action(async n=>{const v=await request<typeof plan>("/api/connectors/mastodon/preview",token,post({account}));if(n===gen.current)setPlan(v)})}>Review public read</button>
 {plan&&<article className="record"><p>{plan.account} · {plan.destination}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void action(async n=>{const v=await request<typeof result>("/api/connectors/mastodon/read",token,post({account:plan.account,approval_token:plan.approval_token}));if(n===gen.current){setResult(v);setPlan(null)}})}>Approve read-only lookup</button><button className="btn secondary" onClick={()=>setPlan(null)}>Cancel</button></article>}
 {result&&<article className="record"><h3>Public profile returned</h3><p>{result.account} · {result.profile_url}</p><p>Locked: {String(result.locked)} · Bot: {String(result.bot)}. No authenticated account or write performed.</p></article>}
 {error&&<p role="alert" className="notice error">{error}</p>}</section>
}
