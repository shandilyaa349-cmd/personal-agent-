"use client";
import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type ToolName="record_list"|"record_metadata"|"record_read";
type Draft={connector_id:string;server_profile:"local_records_v1";records:{id:string;text:string}[];allowed_tools:ToolName[];generation_profile?:"strict_records_v1"|null};
type Row={id:string;digest:string;enabled:boolean;record_ids:string[];tools:{name:ToolName;inputSchema:unknown;outputSchema:unknown}[];health:{state:string;last_receipt:unknown;currently_connected:boolean};call_count:number;last_call_receipt:unknown;generation?:{profile:string;fixture_count:number;auth_configuration:string;test_vectors:unknown[]}|null};
type Action="health"|"enable"|"call";
type Ticket={approval_id:string;exact:unknown;expires_in:number};
const base="/api/mcp-connectors";
const post=(value:unknown)=>({method:"POST",body:JSON.stringify(value)});
const reason=(error:unknown)=>error instanceof Error?error.message:"Local MCP request failed";
const names:ToolName[]=["record_list","record_metadata","record_read"];

export function McpManifestPanel({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const [spec,setSpec]=useState(""),[id,setId]=useState(""),[records,setRecords]=useState(""),[tools,setTools]=useState<ToolName[]>(names),[rows,setRows]=useState<Row[]>([]),[selected,setSelected]=useState(""),[tool,setTool]=useState<ToolName>("record_list"),[record,setRecord]=useState(""),[review,setReview]=useState<{manifest:unknown;approval_id:string;draft:Draft;digest:string}|null>(null),[pending,setPending]=useState<{ticket:Ticket;id:string;action:Action;body:Record<string,unknown>}|null>(null),[result,setResult]=useState<unknown>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const refresh=async()=>{const response=await request<{connectors:Row[]}>(base,token);setRows(response.connectors)};
 useEffect(()=>{let live=true;void request<{connectors:Row[]}>(base,token).then(v=>{if(live)setRows(v.connectors)}).catch(e=>{if(live)setError(reason(e))});return()=>{live=false}},[request,token]);
 useEffect(()=>{if(stopped){setReview(null);setPending(null);setResult(null)}},[stopped]);
 const changed=()=>{setReview(null);setPending(null);setResult(null)};
 const run=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");try{await fn()}catch(e){setError(reason(e))}finally{setBusy(false)}};
 const active=rows.find(r=>r.id===selected);
 const select=(row:Row)=>{changed();setSelected(row.id);setTool(row.tools[0]?.name??"record_list");setRecord(row.record_ids[0]??"")};
 const reviewDraft=()=>run(async()=>{if(stopped)return;const parsed:unknown=JSON.parse(records);if(!Array.isArray(parsed))throw new Error("Enter an array of exact record objects.");const draft:Draft={connector_id:id,server_profile:"local_records_v1",records:parsed,allowed_tools:[...tools]};const answer=await request<{manifest:unknown;approval_id:string;digest:string}>(base+"/review",token,post(draft));setReview({...answer,draft})});
 const generate=()=>run(async()=>{if(stopped)return;const answer=await request<{manifest:unknown;draft:Draft;approval_id:string;digest:string}>(base+"/generate/review",token,post({spec}));setReview(answer)});
 const install=()=>run(async()=>{if(!review||stopped)return;const exact=review;setReview(null);const row=await request<Row>(base+"/install",token,post({draft:exact.draft,approval_id:exact.approval_id,confirm:true}));await refresh();select(row)});
 const prepare=(action:Action)=>run(async()=>{if(!active||stopped)return;setResult(null);const body=action==="call"?{name:tool,arguments:tool==="record_list"?{}:{id:record}}:{};const ticket=await request<Ticket>(base+"/"+encodeURIComponent(active.id)+"/"+action+"/preview",token,post(body));setPending({ticket,id:active.id,action,body})});
 const confirm=()=>run(async()=>{if(!pending||stopped)return;const exact=pending;setPending(null);const answer=await request<unknown>(base+"/"+encodeURIComponent(exact.id)+"/"+exact.action,token,post({...exact.body,approval_id:exact.ticket.approval_id,confirm:true}));if(exact.action==="call")setResult(answer);await refresh()});
 const disable=()=>run(async()=>{if(!active)return;changed();await request(base+"/"+encodeURIComponent(active.id)+"/disable",token,post({confirm:true}));await refresh()});
 return <section className="panel" aria-label="Reviewed local MCP manifests">
  <div className="panel-title"><h2>Reviewed MCP manifests</h2><span className="tag">Read-only local profile</span></div>
  <p>Configure a bounded owner-owned record catalog. Only the bundled source-pinned records server can launch. No arbitrary commands, paths, network endpoints or credentials. Installation is disabled until an actual tool test and separate enable approval pass.</p>
  {error&&<p role="alert" className="notice error">{error}</p>}
  <form className="profile-form" onSubmit={e=>{e.preventDefault();void generate()}}>
   <label htmlFor="mcp-generate-spec">Generate connector from exact local specification</label>
   <p className="fine">The specification compiler generates a read-only manifest, tool schemas, no-auth configuration and expected result tests for every reviewed record. Literal record text is data, not executable instructions.</p>
   <textarea id="mcp-generate-spec" rows={6} maxLength={3000} value={spec} disabled={busy||stopped} onChange={e=>{setSpec(e.target.value);changed()}} placeholder={"connector: my-records\nauth: none\ntools: list, metadata, read\nrecord note: Approved local note"}/>
   <button className="btn secondary" disabled={busy||stopped||!spec.trim()}>Generate and review MCP connector</button>
  </form>
  <h3>Manual configuration</h3>
  <form className="profile-form" onSubmit={e=>{e.preventDefault();void reviewDraft()}}>
   <label htmlFor="mcp-manifest-id">Connector ID</label><input id="mcp-manifest-id" maxLength={40} value={id} disabled={busy||stopped} onChange={e=>{setId(e.target.value);changed()}} placeholder="my-records"/>
   <label htmlFor="mcp-manifest-records">Exact non-sensitive record data (JSON array)</label><textarea id="mcp-manifest-records" rows={4} maxLength={7000} value={records} disabled={busy||stopped} onChange={e=>{setRecords(e.target.value);changed()}} placeholder={'[{"id":"note","text":"Approved local note"}]'}/>
   {names.map(name=><label key={name}><input type="checkbox" checked={tools.includes(name)} disabled={busy||stopped} onChange={e=>{setTools(old=>e.target.checked?[...old,name]:old.filter(v=>v!==name));changed()}}/> {name}</label>)}
   <button className="btn secondary" disabled={busy||stopped||!id.trim()||!records.trim()||!tools.length}>Review exact MCP manifest</button>
  </form>
  {review&&<article className="record"><h3>Exact record and source scope</h3><pre className="result">{JSON.stringify(review.manifest,null,2)}</pre><p className="fine prewrap">SHA-256: {review.digest}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void install()}>Approve disabled MCP connector installation</button><button className="btn secondary" onClick={()=>setReview(null)}>Cancel review</button></article>}
  <h3>Installed MCP connectors</h3>
  {!rows.length&&<p className="fine">No reviewed local record connectors installed.</p>}
  {rows.map(row=><button key={row.id} type="button" className={row.id===selected?"btn primary small":"btn secondary small"} disabled={busy} onClick={()=>select(row)}>{row.id}: {row.enabled?"Enabled":"Disabled"}</button>)}
  {active&&<article className="record"><h3>{active.id}</h3><p>Health: {active.health.state}. Server launches only for approved operations and closes afterwards. Reads completed: {active.call_count}.</p><p className="fine prewrap">Manifest SHA-256: {active.digest}</p>
   {active.generation&&<p className="fine">Generated contract: {active.generation.fixture_count} exact test vectors, {active.generation.auth_configuration}.</p>}
   <details><summary>Reviewed tool schemas and scope</summary><pre className="result">{JSON.stringify({record_ids:active.record_ids,tools:active.tools,health:active.health,generation:active.generation},null,2)}</pre></details>
   <button type="button" className="btn secondary" disabled={busy||stopped} onClick={()=>void prepare("health")}>Review live MCP discovery and tool tests</button>
   {!active.enabled&&<button type="button" className="btn secondary" disabled={busy||stopped||active.health.state!=="verified_local_test"} onClick={()=>void prepare("enable")}>Review MCP enable</button>}
   {active.enabled&&<><label htmlFor="manifest-tool">Reviewed tool</label><select id="manifest-tool" value={tool} disabled={busy||stopped} onChange={e=>{setTool(e.target.value as ToolName);setPending(null);setResult(null)}}>{active.tools.map(t=><option key={t.name} value={t.name}>{t.name}</option>)}</select>
   {tool!=="record_list"&&<><label htmlFor="manifest-record">Exact record scope</label><select id="manifest-record" value={record} disabled={busy||stopped} onChange={e=>{setRecord(e.target.value);setPending(null);setResult(null)}}>{active.record_ids.map(v=><option key={v}>{v}</option>)}</select></>}
   <button type="button" className="btn secondary" disabled={busy||stopped||(tool!=="record_list"&&!record)} onClick={()=>void prepare("call")}>Review exact configured MCP read</button>
   <button type="button" className="btn danger" disabled={busy} onClick={()=>void disable()}>Disable MCP connector</button></>}
  </article>}
  {pending&&<article className="record"><h3>Approve exact configured MCP {pending.action}</h3><pre className="result">{JSON.stringify(pending.ticket.exact,null,2)}</pre><p>One-use approval expires in {pending.ticket.expires_in} seconds.</p><button type="button" className="btn primary" disabled={busy||stopped} onClick={()=>void confirm()}>Approve configured MCP {pending.action}</button><button className="btn secondary" onClick={()=>setPending(null)}>Cancel</button></article>}
  {result!=null&&<article className="record"><h3>Verified configured MCP read result</h3><pre className="result">{JSON.stringify(result,null,2)}</pre></article>}
 </section>
}
