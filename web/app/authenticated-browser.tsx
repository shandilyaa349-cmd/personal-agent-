"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Review={token:string;expires_seconds:number;account:string;lab_password:string;scope:string};
type LabCode={lab_code:string;expires_seconds:number;synthetic_only:boolean};
type Quote={quote:{item:string;quantity:number;unit_price_cents:number;total_cents:number;currency:string};quote_digest:string};
type MockReceipt={receipt:{id:string;digest:string};mock_only:boolean;payment_made:boolean;external_order:boolean};
type Status={scope_id?:string;scope?:string;state:string;closed:boolean;profile_retained?:boolean;browser_restart_verified?:boolean;receipts?:Record<string,number>;expires_seconds?:number};
const base="/api/browser-lab/authenticated";
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});

export function AuthenticatedBrowserPanel({token,request,stopped}:Props){
 const [status,setStatus]=useState<Status>({state:"none",closed:true}),[review,setReview]=useState<Review|null>(null),[labCode,setLabCode]=useState<LabCode|null>(null),[busy,setBusy]=useState(false),[quantity,setQuantity]=useState(2),[quote,setQuote]=useState<Quote|null>(null),[receipt,setReceipt]=useState<MockReceipt|null>(null),[error,setError]=useState("");
 const generation=useRef(0);
 const load=()=>request<Status>(base+"/status",token);
 useEffect(()=>{const n=++generation.current;setReview(null);setLabCode(null);setQuote(null);setReceipt(null);void load().then(v=>{if(n===generation.current)setStatus(v)}).catch(()=>{});return()=>{generation.current++}},[token,request]);
 useEffect(()=>{if(stopped){generation.current++;setReview(null);setLabCode(null);setQuote(null);setReceipt(null);void load().then(setStatus).catch(()=>{})}},[stopped]);
 const run=async(fn:(n:number)=>Promise<void>)=>{if(busy)return;const n=++generation.current;setBusy(true);setError("");try{await fn(n)}catch(e){if(n===generation.current)setError(e instanceof Error?e.message:"Scoped browser unavailable")}finally{setBusy(false)}};
 const ask=()=>void run(async n=>{const r=await request<Review>(base+"/preview",token,post({confirm:true}));if(n===generation.current)setReview(r)});
 const start=()=>void run(async n=>{if(!review)return;const r=await request<Status>(base+"/start",token,post({confirm:true,token:review.token}));if(n===generation.current){setReview(null);setStatus(r)}});
 const act=(action:string)=>void run(async n=>{if(!status.scope_id)return;setQuote(null);setLabCode(null);const r=await request<Status>(base+"/"+action,token,post({confirm:true,scope_id:status.scope_id}));if(n===generation.current)setStatus(r)});
 const revoke=()=>void run(async n=>{await request(base+"/revoke",token,post({confirm:true}));const r=await load();if(n===generation.current){setReview(null);setLabCode(null);setQuote(null);setStatus(r)}});
 const showLabCode=()=>void run(async n=>{if(!status.scope_id)return;setLabCode(null);const r=await request<LabCode>(base+"/mfa-code",token,post({scope_id:status.scope_id,confirm:true}));if(n===generation.current){setLabCode(r);window.setTimeout(()=>setLabCode(current=>current?.lab_code===r.lab_code?null:current),r.expires_seconds*1000)}});
 const previewQuote=()=>void run(async n=>{if(!status.scope_id)return;setReceipt(null);const r=await request<Quote>(base+"/quote",token,post({scope_id:status.scope_id,quantity,confirm:true}));if(n===generation.current)setQuote(r)});
 const commitMock=()=>void run(async n=>{if(!status.scope_id||!quote)return;const r=await request<MockReceipt>(base+"/mock-commit",token,post({scope_id:status.scope_id,quote_digest:quote.quote_digest,confirm:true}));if(n===generation.current){setQuote(null);setReceipt(r);const fresh=await load();if(n===generation.current)setStatus(fresh)}});
 return <section className="panel"><div className="panel-title"><h2>Isolated sign-in lab</h2><span className="tag">Synthetic only</span></div>
 <p>Open a separate laptop Chromium profile for an actual disposable local HTTP account. No real account or credential allowed. Only the exact temporary loopback portal can be reached. Cross-origin traffic is blocked; profile expires after five minutes or revoke.</p>
 <p>Status: <strong>{status.state.replace(/_/g," ")}</strong>. {status.scope&&<>Exact portal: {status.scope}.</>}</p>
 {error&&<p role="alert" className="notice error">{error}</p>}
 <button className="btn secondary" disabled={busy} onClick={()=>void run(async n=>{const r=await load();if(n===generation.current)setStatus(r)})}>Refresh scoped session</button>
 {status.closed&&<button className="btn secondary" disabled={busy||stopped} onClick={ask}>Review owner-operated login scope</button>}
 {review&&<article className="record"><h3>Authorize disposable local login only</h3><p>In the isolated Chromium window, manually enter the lab account <code>{review.account}</code> and synthetic password <code>{review.lab_password}</code>. Never enter a real account. After the lab password is accepted, manually enter a separate synthetic lab challenge obtained in this owner workspace. The assistant does not take screenshots or type login credentials. The browser profile is private to this lab.</p><button className="btn primary" disabled={busy||stopped} onClick={start}>Approve and open owner-controlled login window</button><button className="btn secondary" disabled={busy} onClick={()=>setReview(null)}>Discard preview</button></article>}
 {status.state==="owner_takeover"&&<article className="record"><h3>Manual owner takeover</h3><p>Sign in directly in the separate Chromium login window using synthetic account <code>lab-owner</code> and lab password <code>local-demo-only</code>. After the separate synthetic verification screen appears, reveal the disposable lab code below and enter it yourself in Chromium. Never enter a real OTP. Then explicitly return control to verify the read-only authenticated page. No account content is captured during sign-in.</p><button className="btn secondary" disabled={busy||stopped} onClick={showLabCode}>Show synthetic lab code (not a real OTP)</button>{labCode&&<p>Disposable lab code: <code>{labCode.lab_code}</code>. Expires in {labCode.expires_seconds} seconds. Enter only in the synthetic lab.</p>}<button className="btn primary" disabled={busy||stopped} onClick={()=>act("return")}>I completed synthetic sign-in; return control</button></article>}
 {status.state==="authenticated"&&<article className="record"><p>Actual local authenticated page read verified. {status.browser_restart_verified&&"Cookie persisted across an approved Chromium restart."}</p><button className="btn secondary" disabled={busy||stopped} onClick={()=>act("pause")}>Close browser, retain this isolated profile until expiry</button></article>}
 {status.state==="authenticated"&&<article className="record"><h3>Disposable mock reservation practice</h3><p>No real merchant, payment, purchase, external account or order. This is a local practice transaction requiring separate approval of exact terms.</p><label>Mock quantity<select value={quantity} disabled={busy||stopped} onChange={e=>{setQuantity(Number(e.target.value));setQuote(null)}}>{[1,2,3,4,5].map(n=><option key={n} value={n}>{n}</option>)}</select></label><button className="btn secondary" disabled={busy||stopped} onClick={previewQuote}>Review exact mock quote</button>
 {quote&&<div><p>{quote.quote.quantity} x {quote.quote.item} at {(quote.quote.unit_price_cents/100).toFixed(2)} = {(quote.quote.total_cents/100).toFixed(2)} {quote.quote.currency}. Approval expires after one minute.</p><p>Quote SHA-256: {quote.quote_digest}</p><button className="btn primary" disabled={busy||stopped} onClick={commitMock}>Approve exact disposable mock reservation (no purchase)</button><button className="btn secondary" onClick={()=>setQuote(null)} disabled={busy}>Discard quote</button></div>}
 {receipt&&<div><p>Independently read back the disposable local receipt: {receipt.receipt.id}. Payment: {String(receipt.payment_made)}. External order: {String(receipt.external_order)}.</p></div>}</article>}
 {status.state==="paused"&&<button className="btn primary" disabled={busy||stopped} onClick={()=>act("restart")}>Approve restarting same profile and verify session</button>}
 {!status.closed&&<button className="btn danger" disabled={busy} onClick={revoke}>Revoke scope and delete private browser profile</button>}
 {status.receipts&&<pre className="preview-output">{JSON.stringify(status.receipts,null,2)}</pre>}
 </section>
}
