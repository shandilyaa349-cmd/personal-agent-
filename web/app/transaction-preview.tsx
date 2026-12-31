"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Quote={item:string;quantity:number;currency:string;unit_price_cents:number;total_cents:number;review_url:string};
type Plan={approval_token:string;expires_seconds:number;quote:Quote;steps:string[];executed:boolean};
type Receipt={status:string;quote:Quote;rendered:boolean;profile_restarted:boolean;cookie_persisted:boolean;authenticated_review:boolean;profile_removed:boolean;browser_contexts_closed:number;real_credentials_used:boolean;real_account_connected:boolean;purchase_submitted:boolean;payment_made:boolean;receipts:Record<string,number>};
const prefix="/api/browser-lab/transaction";
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
const money=(cents:number)=>"$"+(cents/100).toFixed(2);

export function TransactionPreviewPanel({token,request,stopped}:Props){
  const [quantity,setQuantity]=useState(2),[plan,setPlan]=useState<Plan|null>(null),[result,setResult]=useState<Receipt|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const generation=useRef(0);
  const clear=()=>{generation.current++;setPlan(null)};
  useEffect(()=>{generation.current++;setPlan(null);setResult(null)},[token]);
  useEffect(()=>{if(stopped){generation.current++;setPlan(null)}},[stopped]);
  const run=async(fn:(g:number)=>Promise<void>)=>{const g=++generation.current;setError("");setBusy(true);try{await fn(g)}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"Synthetic review failed")}finally{setBusy(false)}};
  const preview=()=>run(async g=>{setPlan(null);setResult(null);const p=await request<Plan>(prefix+"/preview",token,post({quantity}));if(g===generation.current)setPlan(p)});
  const approve=()=>run(async g=>{if(!plan)return;const exact=plan;setPlan(null);const r=await request<Receipt>(prefix+"/approve",token,post({quantity:exact.quote.quantity,approval_token:exact.approval_token}));if(g===generation.current)setResult(r)});
  return <section className="panel"><h2>Isolated account and transaction review fixture</h2>
    <p>Optional real Chromium. The fixture uses a synthetic account cookie in a new temporary browser profile, restarts that profile, reads an exact fictional quote and cleans up. No real credentials, accounts, payment, purchase or external website.</p>
    {error&&<p className="notice error" role="alert">{error}</p>}
    <label>Synthetic test crate quantity<select value={quantity} disabled={busy||stopped} onChange={e=>{setQuantity(Number(e.target.value));clear()}}>{[1,2,3,4,5].map(n=><option key={n}>{n}</option>)}</select></label>
    <button className="btn secondary" disabled={busy||stopped} onClick={()=>void preview()}>Preview exact read-only review</button>
    {plan&&<article className="record"><h3>Review and authorize synthetic fixture only</h3><p>{plan.quote.quantity} × {plan.quote.item} at {money(plan.quote.unit_price_cents)} = {money(plan.quote.total_cents)} USD</p><p>{plan.quote.review_url}</p><ol>{plan.steps.map((step,i)=><li key={i}>{step}</li>)}</ol><button className="btn" disabled={busy||stopped} onClick={()=>void approve()}>Approve exact synthetic sign-in and review</button><button className="btn secondary" disabled={busy} onClick={clear}>Discard approval</button></article>}
    {result&&<article className="record"><h3>Verified synthetic review: {money(result.quote.total_cents)} USD</h3><p>Cookie survived restart: {String(result.cookie_persisted)}. Authenticated read: {String(result.authenticated_review)}. Profile removed: {String(result.profile_removed)}.</p><p>Purchase submitted: {String(result.purchase_submitted)}. Payment made: {String(result.payment_made)}.</p><pre className="preview-output">{JSON.stringify(result.receipts,null,2)}</pre></article>}
  </section>;
}
