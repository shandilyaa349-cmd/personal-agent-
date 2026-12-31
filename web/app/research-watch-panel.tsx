"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Watch={id:string;title:string;url:string;scope:string;state:string;interval_seconds:number;max_runs:number;runs_claimed:number;approval_hash:string|null;review_until_utc:string;approved_until_utc:string|null;next_due_utc:string|null;in_flight:boolean};
type Source={url:string;title:string;excerpt:string;fetched_at_utc:string;raw_body_sha256:string;raw_body_bytes:number;excerpt_sha256:string;untrusted_content:true;check_id?:string};
type Check={id:string;sequence:number;state:string;started_at:string;finished_at:string|null;result:null|{change?:string;current?:Source;previous?:Source|null;diff?:{kind:string;before:string;after:string}[];diff_truncated?:boolean;notice?:string;error?:string;error_type?:string}};
type Detail=Watch&{checks:Check[]};
const prefix="/api/research-watches";
const post=(data:unknown):RequestInit=>({method:"POST",body:JSON.stringify(data)});
const date=(value:string|null)=>value?new Date(value).toLocaleString():"—";
const terminal=["disabled","completed","expired"];

function Evidence({label,source}:{label:string;source:Source}){return <div className="record"><h5>{label}{source.check_id?` · ${source.check_id}`:""}</h5>
  <p>{source.title}</p><p><code style={{overflowWrap:"anywhere"}}>{source.url}</code></p><p>Retrieved {date(source.fetched_at_utc)} · {source.raw_body_bytes} bytes</p>
  <p className="fine" style={{overflowWrap:"anywhere"}}>Body SHA-256: {source.raw_body_sha256}<br/>Excerpt SHA-256: {source.excerpt_sha256}</p>
  <details><summary>Bounded untrusted source excerpt</summary><pre className="preview-output" style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{source.excerpt}</pre></details></div>}

export function ResearchWatchPanel({token,request,stopped}:Props){
 const [title,setTitle]=useState(""),[url,setUrl]=useState(""),[interval,setInterval]=useState(86400),[maxRuns,setMaxRuns]=useState(7);
 const [watches,setWatches]=useState<Watch[]>([]),[detail,setDetail]=useState<Detail|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const generation=useRef(0);
 useEffect(()=>{generation.current++;setWatches([]);setDetail(null);setError("");const g=generation.current;void request<{watches:Watch[]}>(prefix,token).then(r=>{if(g===generation.current)setWatches(r.watches)}).catch(e=>{if(g===generation.current)setError(e instanceof Error?e.message:"Research watch request failed")});return()=>{generation.current++}},[token,request]);
 useEffect(()=>{if(stopped){generation.current++;setDetail(null);setWatches([])}},[stopped]);
 const run=async(fn:(g:number)=>Promise<void>)=>{if(busy)return;const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"Research watch operation failed")}finally{setBusy(false)}};
 const sync=async(g:number,id?:string)=>{const r=await request<{watches:Watch[]}>(prefix,token);if(g!==generation.current)return;setWatches(r.watches);if(id){const d=await request<Detail>(prefix+"/"+encodeURIComponent(id),token);if(g===generation.current)setDetail(d)}};
 const create=()=>run(async g=>{const w=await request<Watch>(prefix,token,post({title:title.trim(),url:url.trim(),interval_seconds:interval,max_runs:maxRuns}));if(g===generation.current){setTitle("");setUrl("");await sync(g,w.id)}});
 const action=(watch:Watch,operation:string)=>run(async g=>{await request(prefix+"/"+encodeURIComponent(watch.id)+"/"+operation,token,post(operation==="approve"?{approval_hash:watch.approval_hash}:{}));await sync(g,watch.id)});
 const remove=(watch:Watch)=>{if(!window.confirm("Delete this watch and all its retained comparison history?"))return;void run(async g=>{await request(prefix+"/"+encodeURIComponent(watch.id)+"?confirm=true",token,{method:"DELETE"});if(g===generation.current)setDetail(null);await sync(g)})};
 return <section className="panel" aria-label="Public source change monitor"><h2>Public source change monitor</h2><p>Save one exact public HTTPS source, approve the frequency and maximum checks, then compare actual retrieved bytes and bounded text over time. No login, redirects, link following or outbound messages.</p>
  {error&&<p className="notice error" role="alert">{error}</p>}
  <label>Research watch title<input value={title} maxLength={120} disabled={stopped||busy} onChange={e=>setTitle(e.target.value)}/></label>
  <label>Exact source URL<input value={url} maxLength={2048} placeholder="https://www.iana.org/domains/reserved" disabled={stopped||busy} onChange={e=>setUrl(e.target.value)}/></label>
  <label>Interval seconds<input type="number" min={300} max={86400} value={interval} disabled={stopped||busy} onChange={e=>setInterval(Number(e.target.value))}/></label>
  <label>Maximum checks<input type="number" min={2} max={31} value={maxRuns} disabled={stopped||busy} onChange={e=>setMaxRuns(Number(e.target.value))}/></label>
  <button className="btn secondary" disabled={busy||stopped||!title.trim()||!url.trim()||!Number.isInteger(interval)||interval<300||interval>86400||!Number.isInteger(maxRuns)||maxRuns<2||maxRuns>31} onClick={()=>void create()}>Review research schedule</button>
  <button className="btn secondary" disabled={busy} onClick={()=>void run(g=>sync(g,detail?.id))}>Refresh research watches</button>
  {watches.map(w=><article className="record" key={w.id}><h3>{w.title}</h3><p style={{overflowWrap:"anywhere"}}>{w.url}</p><p>{w.state.replaceAll("_"," ")} · {w.runs_claimed}/{w.max_runs} attempts · every {w.interval_seconds}s {w.in_flight?" · in flight":""}</p>
    <p>Next check: {date(w.next_due_utc)} · Grant until: {date(w.approved_until_utc)}</p><p>{w.scope}</p>
    {w.state==="awaiting_approval"&&<><p>Review expires: {date(w.review_until_utc)}. Approval authorizes up to {w.max_runs} checks of this URL only, including failures, first check immediately; no renewal.</p><button className="btn" disabled={busy||stopped||!w.approval_hash} onClick={()=>void action(w,"approve")}>Approve exact research schedule</button></>}
    {w.state==="active"&&<button className="btn secondary" disabled={busy} onClick={()=>void action(w,"pause")}>Pause research watch</button>}
    {w.state==="paused"&&<button className="btn" disabled={busy||stopped||w.in_flight} onClick={()=>void action(w,"resume")}>Resume approved watch</button>}
    {!terminal.includes(w.state)&&<button className="btn danger small" disabled={busy} onClick={()=>void action(w,"disable")}>Disable research watch</button>}
    {terminal.includes(w.state)&&<button className="btn danger small" disabled={busy||w.in_flight} onClick={()=>remove(w)}>Delete watch history</button>}
    <button className="btn secondary" disabled={busy} onClick={()=>void run(g=>sync(g,w.id))}>Inspect research evidence</button>
    {detail?.id===w.id&&<div aria-label="Research comparison history"><h4>Actual check history</h4>{detail.checks.length===0&&<p>No completed checks yet.</p>}{detail.checks.map(c=><article className="record" key={c.id}><h5>Check {c.sequence} · {c.state.replaceAll("_"," ")}</h5><p>Started {date(c.started_at)} · Finished {date(c.finished_at)}</p>{c.result?.error&&<p role="status">{c.result.error}</p>}{c.result?.change&&<p>Comparison: {c.result.change.replaceAll("_"," ")}</p>}{c.result?.notice&&<p className="fine">{c.result.notice}</p>}{c.result?.previous&&<Evidence label="Previous cited snapshot" source={c.result.previous}/>} {c.result?.current&&<Evidence label="Current cited snapshot" source={c.result.current}/>} {c.result?.diff?.map((d,i)=><div className="record" key={i}><p>{d.kind}: <del>{d.before}</del> <ins>{d.after}</ins></p></div>)} {c.result?.diff_truncated&&<p>Additional fragments omitted by bound.</p>}</article>)}</div>}
  </article>)}
 </section>
}
