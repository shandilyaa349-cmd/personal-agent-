"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";
type Tool={id:string;manifest:{operation:string};enabled:boolean;digest:string;test_receipt:unknown;run_count:number;last_receipt:unknown};
type Draft={tool_id:string;operation:string};
type Review={approval_id:string;manifest?:unknown;exact?:unknown;input?:string};
type Pending={kind:"register";draft:Draft;review:Review}|{kind:"enable"|"run";id:string;input?:string;review:Review};
const post=(body:unknown)=>({method:"POST",body:JSON.stringify(body)});
export function GeneratedToolsPanel({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const base="/api/generated-tools";
 const [id,setId]=useState(""),[operation,setOperation]=useState("unique_lines"),[items,setItems]=useState<Tool[]>([]),[selected,setSelected]=useState(""),[input,setInput]=useState(""),[pending,setPending]=useState<Pending|null>(null),[result,setResult]=useState<{output:string;receipt:unknown}|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const generation=useRef(0);
 useEffect(()=>{let live=true;void request<{tools:Tool[]}>(base,token).then(v=>{if(live)setItems(v.tools)}).catch(e=>{if(live)setError(e instanceof Error?e.message:"Local registry unavailable")});return()=>{live=false;generation.current++}},[token,request]);
 useEffect(()=>{if(stopped){generation.current++;setPending(null);setResult(null)}},[stopped]);
 const chosen=items.find(t=>t.id===selected);
 const run=async(fn:(g:number)=>Promise<void>)=>{if(busy)return;const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"Tool action failed")}finally{setBusy(false)}};
 const refresh=async(g:number)=>{const r=await request<{tools:Tool[]}>(base,token);if(g===generation.current)setItems(r.tools)};
 const edit=()=>{generation.current++;setPending(null);setResult(null)};
 const preview=()=>run(async g=>{const draft={tool_id:id.trim(),operation};const review=await request<Review>(base+"/review",token,post(draft));if(g===generation.current)setPending({kind:"register",draft,review})});
 const previewEnable=()=>run(async g=>{if(!chosen)return;const toolId=chosen.id;const review=await request<Review>(base+"/"+encodeURIComponent(toolId)+"/enable/preview",token,post({}));if(g===generation.current)setPending({kind:"enable",id:toolId,review})});
 const previewRun=()=>run(async g=>{if(!chosen||!chosen.enabled)return;const toolId=chosen.id;const review=await request<Review>(base+"/"+encodeURIComponent(toolId)+"/run/preview",token,post({text:input}));if(g===generation.current)setPending({kind:"run",id:toolId,input:review.input,review})});
 const confirm=()=>run(async g=>{if(!pending||stopped)return;const p=pending;setPending(null);if(p.kind==="register"){const row=await request<Tool>(base+"/test-and-register",token,post({draft:p.draft,approval_id:p.review.approval_id,confirm:true}));if(g===generation.current)setSelected(row.id)}else if(p.kind==="enable"){await request(base+"/"+encodeURIComponent(p.id)+"/enable",token,post({approval_id:p.review.approval_id,confirm:true}))}else{const r=await request<{output:string;receipt:unknown}>(base+"/"+encodeURIComponent(p.id)+"/run",token,post({text:p.input,approval_id:p.review.approval_id,confirm:true}));if(g===generation.current)setResult(r)}await refresh(g)});
 const disable=()=>run(async g=>{if(!chosen)return;setPending(null);await request(base+"/"+encodeURIComponent(chosen.id)+"/disable",token,post({confirm:true}));await refresh(g)});
 return <section className="panel"><h2>Reviewed local tool builder</h2><p>Generate, test and register a bounded declarative text tool. Requires separate enable approval and exact input review for every execution. No arbitrary source code, shell, file or network permissions.</p>
 {error&&<p role="alert" className="notice error">{error}</p>}
 <label>Generated tool ID<input value={id} maxLength={40} onChange={e=>{edit();setId(e.target.value)}} disabled={busy||stopped}/></label>
 <label>Operation<select value={operation} onChange={e=>{edit();setOperation(e.target.value)}} disabled={busy||stopped}><option value="unique_lines">Unique lines (preserve order)</option><option value="sort_lines">Sort lines</option><option value="word_count">Word count</option><option value="checklist">Checklist</option></select></label>
 <button className="btn secondary" disabled={busy||stopped||!id.trim()} onClick={()=>void preview()}>Preview generated tool</button>
 <label>Registered local tool<select value={selected} disabled={busy} onChange={e=>{edit();setSelected(e.target.value)}}><option value="">Select reviewed tool</option>{items.map(t=><option key={t.id} value={t.id}>{t.id}: {t.enabled?"enabled":"disabled"}</option>)}</select></label>
 {chosen&&<article className="record"><h3>{chosen.id}</h3><p>{chosen.enabled?"Enabled":"Disabled"} | Execution count: {chosen.run_count}</p><details><summary>Actual test receipt</summary><pre className="result">{JSON.stringify(chosen.test_receipt,null,2)}</pre></details>
 {!chosen.enabled?<button className="btn primary" disabled={busy||stopped} onClick={()=>void previewEnable()}>Preview enable generated tool</button>:<><label>Exact non-sensitive input<textarea value={input} maxLength={1600} onChange={e=>{edit();setInput(e.target.value)}} disabled={busy||stopped}/></label><button className="btn primary" disabled={busy||stopped||!input.trim()} onClick={()=>void previewRun()}>Preview exact tool input</button><button className="btn danger" disabled={busy} onClick={()=>void disable()}>Disable generated tool</button></>}
 </article>}
 {pending&&<article className="record"><h3>Review exact local tool action</h3><p>{pending.kind==="register"?"Actual fixed fixture test must pass before registration; stays disabled.":pending.kind==="enable"?"Enable reviewed operation only.":"Execute the exact displayed non-sensitive input; no external actions."}</p><pre className="result">{JSON.stringify(pending.review.manifest??pending.review.exact,null,2)}</pre>{"input" in pending&&pending.input&&<pre className="result">{pending.input}</pre>}
 <button className="btn primary" disabled={busy||stopped} onClick={()=>void confirm()}>{pending.kind==="register"?"Confirm actual test and register":pending.kind==="enable"?"Confirm enable tool":"Confirm exact tool execution"}</button><button className="btn secondary" onClick={()=>setPending(null)}>Cancel review</button></article>}
 {result&&<article className="record"><h3>Actual generated tool result</h3><pre className="result">{result.output}</pre><details><summary>Execution receipt</summary><pre className="result">{JSON.stringify(result.receipt,null,2)}</pre></details></article>}
 </section>
}
