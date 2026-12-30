"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";
import {WorkspaceRevisionPanel} from "./workspace-revision-panel";
export type TaskSummary={id:string;text:string;status:string;kind:string;result:string|null;steps?:{index:number;text:string;status:string;result:string|null}[]};
export type EventSummary={id:string;kind:string;message:string;created_at:string};
export type ArtifactSummary={id:string;name:string;mime_type:string;size:number;task_id:string};
export type WorkspaceFileSummary={path:string;size:number};
type Preview={name:string;format:string;text:string|null};
type History={root_path:string;head:{file_path:string;digest:string;revision:number};head_text:string;versions:{file_path:string;revision:number}[]};
type Props={token:string;request:RequestFn;stopped:boolean;tasks:TaskSummary[];events:EventSummary[];artifacts:ArtifactSummary[];workspaceFiles:WorkspaceFileSummary[];selectedArtifactId?:string|null;onOpenTask?:(id:string)=>void;onChanged:()=>void};
const label=(s:string)=>s.replaceAll("_"," ");
const displayTime=(s:string)=>new Date(s).toLocaleString();
function save(data:Blob,name:string){const uri=URL.createObjectURL(data);const a=document.createElement("a");a.href=uri;a.download=name;a.click();window.setTimeout(()=>URL.revokeObjectURL(uri),1000)}
function csvRows(text:string):string[][]|null{
 const rows:string[][]=[];let row:string[]=[],cell="",quoted=false,closed=false;
 for(let i=0;i<text.length;i++){const c=text[i];if(quoted){if(c==='"'){if(text[i+1]==='"'){cell+='"';i++}else{quoted=false;closed=true}}else cell+=c;continue}
  if(c==='"'&&!cell&&!closed){quoted=true;continue}if(c===','){row.push(cell);cell="";closed=false;continue}
  if(c==='\n'||c==='\r'){if(c==='\r'&&text[i+1]==='\n')i++;row.push(cell);rows.push(row);row=[];cell="";closed=false;continue}
  if(closed||c==='"')return null;cell+=c;
 }
 if(quoted)return null;if(row.length||cell||closed){row.push(cell);rows.push(row)}return rows;
}
function TextPreview({text,path}:{text:string;path:string}){
 if(path.toLowerCase().endsWith(".csv")){const rows=csvRows(text);if(rows)return <div style={{overflowX:"auto",maxHeight:310}}><table aria-label="CSV preview"><tbody>{rows.slice(0,60).map((r,i)=><tr key={i}>{r.slice(0,20).map((c,j)=><td key={j} style={{padding:"4px 7px",border:"1px solid var(--edge)",whiteSpace:"pre-wrap"}}>{c}</td>)}</tr>)}</tbody></table>{(rows.length>60||rows.some(r=>r.length>20))&&<p>Preview limited to 60 rows and 20 columns.</p>}</div>}
 if(path.toLowerCase().endsWith(".md"))return <div aria-label="Markdown preview" style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere",maxHeight:310,overflowY:"auto"}}>{text.split(/\r?\n/).map((line,i)=>{const head=line.match(/^(#{1,6})\s+(.*)$/);if(head)return <div key={i} role="heading" aria-level={head[1].length+2} style={{fontWeight:700,fontSize:head[1].length===1?17:14}}>{head[2]}</div>;return <div key={i}>{line||"\u00a0"}</div>})}</div>;
 return <pre className="result" style={{maxHeight:310,overflowY:"auto"}}>{text}</pre>;
}
export function AssistantActivityWorkspace({token,request,stopped,tasks,events,artifacts,workspaceFiles,selectedArtifactId,onOpenTask,onChanged}:Props){
 const [tab,setTab]=useState<"activity"|"artifacts"|"revisions">("activity"),[selection,setSelection]=useState<{type:"artifact"|"workspace";id:string}|null>(null),[preview,setPreview]=useState<Preview|null>(null),[history,setHistory]=useState<History|null>(null),[pdfUrl,setPdfUrl]=useState(""),[error,setError]=useState(""),[loading,setLoading]=useState(false),[detail,setDetail]=useState<string|null>(null);
 const generation=useRef(0);const active=tasks.filter(t=>["pending","running","approved","scheduled","awaiting_approval"].includes(t.status));const current=active.find(t=>["running","approved","pending"].includes(t.status))??active[0];const selected=tasks.find(t=>t.id===detail);
 useEffect(()=>{setSelection(null);setDetail(null);setTab("activity")},[token]);
 useEffect(()=>{if(selectedArtifactId){setTab("artifacts");setSelection({type:"artifact",id:selectedArtifactId})}},[selectedArtifactId,token]);
 const getArtifact=async(id:string,signal?:AbortSignal)=>{const response=await fetch(`/api/artifacts/${encodeURIComponent(id)}/download`,{headers:{Authorization:`Bearer ${token}`},credentials:"same-origin",cache:"no-store",signal});if(!response.ok)throw new Error(`Download denied (${response.status})`);return response};
 useEffect(()=>{
  const g=++generation.current;const abort=new AbortController();let url="";setPreview(null);setHistory(null);setPdfUrl("");setError("");setLoading(false);if(!selection||!token)return;
  setLoading(true);const load=async()=>{try{
   if(selection.type==="workspace"){const h=await request<History>("/api/workspace/revisions/history?path="+encodeURIComponent(selection.id),token,{signal:abort.signal});if(g===generation.current)setHistory(h)}
   else{const p=await request<Preview>(`/api/artifacts/${encodeURIComponent(selection.id)}/preview`,token,{signal:abort.signal});if(g!==generation.current)return;setPreview(p);if(p.format==="pdf_text"){const r=await getArtifact(selection.id,abort.signal);if(!r.headers.get("content-type")?.startsWith("application/pdf"))throw new Error("Unexpected artifact MIME type");const b=await r.blob();if(g!==generation.current)return;url=URL.createObjectURL(b);setPdfUrl(url)}}
  }catch(e){if(g===generation.current&&!abort.signal.aborted)setError(e instanceof Error?e.message:"Preview unavailable")}finally{if(g===generation.current)setLoading(false)}};void load();return()=>{generation.current++;abort.abort();if(url)URL.revokeObjectURL(url)};
 },[selection,token,request]);
 const download=async()=>{const g=generation.current;try{if(selection?.type==="artifact"){const row=artifacts.find(a=>a.id===selection.id);if(!row)throw new Error("Artifact no longer registered");const r=await getArtifact(row.id);const b=await r.blob();if(g===generation.current)save(new Blob([b],{type:"application/octet-stream"}),row.name)}else if(history){save(new Blob([history.head_text],{type:"text/plain;charset=utf-8"}),history.head.file_path.split("/").at(-1)??"workspace.txt")}}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"Download failed")}};
 const inspectTask=(task:TaskSummary)=>{setDetail(task.id);onOpenTask?.(task.id)};
 return <section className="panel rail-panel" aria-label="Assistant activity and artifact workspace" style={{minWidth:0}}><div className="panel-title"><h2>Workspace</h2><span className="tag">Local evidence</span></div>
 <div role="group" aria-label="Workspace tabs" style={{display:"flex",gap:4,flexWrap:"wrap"}}>{([['activity','Activity'],['artifacts','Artifacts'],['revisions','Edit & history']] as const).map(([id,name])=><button key={id} type="button" aria-label={id==="activity"?"Workspace activity":name} aria-pressed={tab===id} className={`btn small ${tab===id?'primary':'secondary'}`} onClick={()=>setTab(id)}>{name}</button>)}</div>
 {tab==="activity"&&<><div aria-live="polite" className="record"><strong>{stopped?"Paused by owner":current?label(current.status):"No active recorded task"}</strong>{current&&<><p>{current.text}</p><button className="btn secondary small" onClick={()=>inspectTask(current)}>View current task</button></>}<p className="fine">Based on persisted task states, not an estimated progress animation.</p></div>{selected&&<article className="record"><strong>{selected.kind} · {label(selected.status)}</strong><p>{selected.text}</p>{selected.steps?.map((s)=><div key={s.index} className="workflow-step"><strong>{s.index+1}. {s.text}</strong><p>{label(s.status)}</p>{s.result&&<pre className="result">{s.result}</pre>}</div>)}{selected.result&&<pre className="result">{selected.result}</pre>}</article>}
 <h3>Recent activity</h3>{events.slice(0,6).map(e=><div className="event" key={e.id}><span className="event-dot"/><div><strong>{label(e.kind)}</strong><p>{e.message}</p><small>{displayTime(e.created_at)}</small></div></div>)}{!events.length&&<p>No recorded events yet.</p>}</>}
 {tab==="artifacts"&&<><label htmlFor="rail-artifact">Registered artifact or workspace text</label><select id="rail-artifact" value={selection?selection.type+":"+selection.id:""} onChange={e=>{const [type,...rest]=e.target.value.split(":");setSelection(type?{type:type as "artifact"|"workspace",id:rest.join(":")}:null)}}><option value="">Choose an output</option><optgroup label="Generated files">{artifacts.map(a=><option key={a.id} value={"artifact:"+a.id}>{a.name}</option>)}</optgroup><optgroup label="Workspace text">{workspaceFiles.map(f=><option key={f.path} value={"workspace:"+f.path}>{f.path}</option>)}</optgroup></select>
 {loading&&<p role="status">Reading registered file…</p>}{error&&<div role="alert" className="notice error">{error}</div>}{preview&&<article className="record"><strong>{preview.name}</strong>{preview.format==="download_only"?<p>Native preview unavailable; download the verified file.</p>:<><p className="fine">Verified file text preview (not full document formatting).</p><TextPreview text={preview.text??""} path={preview.name}/>{pdfUrl&&<details><summary>Open browser PDF preview</summary><iframe title="PDF document preview" src={pdfUrl} sandbox="" style={{width:"100%",height:380,border:"1px solid var(--edge)"}}/></details>}</>}</article>}{history&&<article className="record"><strong>{history.root_path}</strong><p className="fine">Revision {history.head.revision} · verified content</p><TextPreview text={history.head_text} path={history.head.file_path}/><button className="btn secondary small" onClick={()=>setTab("revisions")}>Edit with version history</button></article>}{(preview||history)&&<button className="btn secondary small" onClick={()=>void download()}>Download selected file</button>}{selection?.type==="artifact"&&<p className="fine">Generated binary documents are immutable. Create a new document to change content.</p>}</>}
 {tab==="revisions"&&<WorkspaceRevisionPanel token={token} request={request} stopped={stopped} initialPath={history?.root_path} onChanged={()=>{onChanged();setSelection(null)}}/>}</section>
}
