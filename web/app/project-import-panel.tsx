"use client";
import {useEffect,useRef,useState} from "react";

const MAX_FILE=256*1024;
type Imported={import_id:string;project_id:string;name:string;format:string;size:number;digest:string;created_at:string;untrusted_content:boolean};
type Review={name:string;format:string;size:number;digest:string;approval_id:string;project_id:string};
type Indexed={id:string;kind:string;reference:string;path:string;digest:string};
type ImportPlan={body:{name:string;content_base64:string};review:Review};
type IndexPlan={record:Imported;approval_id:string;digest:string};
type Hit={text:string;score:number;citation:{document_id:string;path:string;digest:string;start_offset:number;end_offset:number;page:number|null;offset_basis:string}};

async function request<T>(path:string,token:string,init:RequestInit={}):Promise<T>{
  const response=await fetch(path,{...init,cache:"no-store",credentials:"same-origin",headers:{"Content-Type":"application/json",Authorization:"Bearer "+token}});
  if(!response.ok){let detail:unknown;try{detail=(await response.json()).detail}catch{}throw new Error(typeof detail==="string"?detail:"Request failed ("+response.status+")")}
  return response.json() as Promise<T>;
}
function encode(bytes:Uint8Array){
  let raw="";for(let i=0;i<bytes.length;i+=8192)raw+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(raw);
}
const hex=(bytes:ArrayBuffer)=>Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,"0")).join("");
const post=(body:unknown)=>({method:"POST",body:JSON.stringify(body)});

export function ProjectImportPanel({token,projectId,stopped}:{token:string;projectId:string;stopped:boolean}){
  const base="/api/projects/"+encodeURIComponent(projectId);
  const [selected,setSelected]=useState<File|null>(null),[plan,setPlan]=useState<ImportPlan|null>(null),[indexPlan,setIndexPlan]=useState<IndexPlan|null>(null);
  const [imports,setImports]=useState<Imported[]>([]),[indexed,setIndexed]=useState<Indexed[]>([]),[unavailable,setUnavailable]=useState(0);
  const [busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
  const [query,setQuery]=useState(""),[hits,setHits]=useState<Hit[]>([]);
  const input=useRef<HTMLInputElement|null>(null);
  const alive=useRef(false);
  const refresh=async()=>{
    const [stored,docs]=await Promise.all([
      request<{imports:Imported[];unavailable_imports:number}>(base+"/imports",token),
      request<{documents:Indexed[]}>(base+"/documents",token)
    ]);
    if(alive.current){setImports(stored.imports);setUnavailable(stored.unavailable_imports);setIndexed(docs.documents.filter(d=>d.kind==="import"))}
  };
  useEffect(()=>{alive.current=true;void refresh().catch(e=>{if(alive.current)setError(String(e.message??e))});return()=>{alive.current=false}},[projectId,token]);
  const run=async(action:()=>Promise<void>)=>{
    if(busy)return;setBusy(true);setError("");setNotice("");
    try{await action()}catch(e){if(alive.current)setError(e instanceof Error?e.message:"Operation failed")}
    finally{if(alive.current)setBusy(false)}
  };
  const clear=()=>{setSelected(null);setPlan(null);if(input.current)input.current.value=""};
  const preview=()=>run(async()=>{
    if(!selected||selected.size<1||selected.size>MAX_FILE)throw new Error("Select exactly one nonempty file up to 256 KiB.");
    const bytes=new Uint8Array(await selected.arrayBuffer());const body={name:selected.name,content_base64:encode(bytes)};
    const review=await request<Review>(base+"/imports/preview",token,post(body));
    const digest=hex(await crypto.subtle.digest("SHA-256",bytes));
    if(review.project_id!==projectId||review.name!==selected.name||review.digest!==digest||review.size!==bytes.length)throw new Error("Exact selected file receipt mismatch");
    if(alive.current)setPlan({body,review});
  });
  const approve=()=>run(async()=>{
    if(!plan)throw new Error("Review this file first");
    const saved=await request<Imported&{registered:boolean}>(base+"/imports/approve",token,post({...plan.body,expected_digest:plan.review.digest,approval_id:plan.review.approval_id,confirm:true}));
    if(!saved.registered||saved.digest!==plan.review.digest||saved.project_id!==projectId)throw new Error("Registration receipt mismatch");
    if(alive.current){clear();setNotice("Exact selected bytes registered locally. A separate approval is needed to index its extracted text.")}
    await refresh();
  });
  const reviewIndex=(record:Imported)=>run(async()=>{
    const result=await request<{approval_id:string;source:{digest:string;reference:string;kind:string}}>(base+"/documents/preview",token,post({kind:"import",import_id:record.import_id}));
    if(result.source.digest!==record.digest||result.source.reference!==record.import_id||result.source.kind!=="import")throw new Error("Index review receipt mismatch");
    if(alive.current)setIndexPlan({record,approval_id:result.approval_id,digest:result.source.digest});
  });
  const approveIndex=()=>run(async()=>{
    if(!indexPlan)throw new Error("Review the index first");
    const result=await request<{indexed:boolean;document:Indexed}>(base+"/documents/index",token,post({kind:"import",import_id:indexPlan.record.import_id,expected_digest:indexPlan.digest,approval_id:indexPlan.approval_id,confirm:true}));
    if(!result.indexed||result.document.digest!==indexPlan.digest||result.document.reference!==indexPlan.record.import_id)throw new Error("Index receipt mismatch");
    if(alive.current){setIndexPlan(null);setNotice("Project text index created. Search results cite exact source digest and extraction offsets.")}
    await refresh();
  });
  const download=(record:Imported)=>run(async()=>{
    const response=await fetch(base+"/imports/"+record.import_id+"/download",{cache:"no-store",credentials:"same-origin",headers:{Authorization:"Bearer "+token}});
    if(!response.ok)throw new Error("Original file unavailable");
    const bytes=await response.arrayBuffer();
    if(bytes.byteLength!==record.size||hex(await crypto.subtle.digest("SHA-256",bytes))!==record.digest)throw new Error("Original byte checksum mismatch");
    if(!alive.current)return;
    const url=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));const link=document.createElement("a");
    link.href=url;link.download=record.name;link.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000);
    setNotice("Original selected bytes verified before download.");
  });
  const removeIndex=(row:Indexed)=>run(async()=>{
    if(!window.confirm("Remove this search index? The original imported bytes remain."))return;
    await request(base+"/documents/"+row.id+"?confirm=true",token,{method:"DELETE"});if(alive.current){setHits([]);setNotice("Search index removed.")}await refresh();
  });
  const remove=(record:Imported)=>run(async()=>{
    if(!window.confirm("Delete the local imported copy of "+record.name+"? Your original file is not changed."))return;
    await request(base+"/imports/"+record.import_id+"?confirm=true",token,{method:"DELETE"});if(alive.current){setHits([]);setNotice("Local imported copy removed.")}await refresh();
  });
  const search=()=>run(async()=>{
    const result=await request<{matches:Hit[]}>(base+"/retrieve",token,post({query,method:"lexical"}));
    if(alive.current)setHits(result.matches);
  });
  return <section className="panel" aria-label="Import project documents">
    <div className="panel-title"><div><span className="eyebrow">OWNER-SELECTED FILES</span><h2>Import project documents</h2></div><span className="tag">Local only</span></div>
    <p className="fine">Choose one TXT, Markdown, CSV, JSON, text-only PDF, supported DOCX, PNG or JPEG (up to 256 KiB). An exact hash review registers an encrypted project copy. No host directory access, external upload or execution. Image OCR uses the installed Windows en-US recognizer; other systems fail closed. OCR excerpts are machine-read, not independently verified truth. Password-protected PDFs and active document formats are refused.</p>
    <label htmlFor="project-import-input">Select a file</label><input id="project-import-input" ref={input} type="file" accept=".txt,.md,.csv,.json,.pdf,.docx,.png,.jpg,.jpeg" disabled={busy||stopped}
      onChange={e=>{setPlan(null);setSelected(e.currentTarget.files?.[0]??null);setError("")}}/>
    <div className="settings-actions"><button type="button" className="btn secondary" disabled={!selected||busy||stopped} onClick={()=>void preview()}>Review selected file</button>
      <button type="button" className="btn secondary" disabled={busy||!selected} onClick={clear}>Clear selection</button></div>
    {plan&&<div className="goal-box"><h3>Review exact import</h3><p>{plan.review.name} Â· {plan.review.size} bytes Â· {plan.review.format.toUpperCase()}</p><code style={{overflowWrap:"anywhere"}}>{plan.review.digest}</code>
      <div className="settings-actions"><button className="btn primary" disabled={busy||stopped} onClick={()=>void approve()}>Approve import</button><button className="btn secondary" disabled={busy} onClick={()=>setPlan(null)}>Cancel review</button></div></div>}
    {unavailable>0&&<p role="alert">{unavailable} stored import(s) unavailable due to integrity failure.</p>}
    {imports.length===0&&<p className="fine">No imported files in this project.</p>}
    {imports.map(record=>{const doc=indexed.find(item=>item.reference===record.import_id);return <div className="goal-box" key={record.import_id}>
      <h3>{record.name}</h3><p className="fine">{record.size} bytes Â· {doc?"Indexed":"Not indexed"} Â· {record.format.toUpperCase()}</p><code style={{overflowWrap:"anywhere"}}>{record.digest}</code>
      <div className="settings-actions"><button className="btn secondary small" disabled={busy} onClick={()=>void download(record)}>Download exact original</button>
      {doc?<button className="btn secondary small" disabled={busy||stopped} onClick={()=>void removeIndex(doc)}>Remove index</button>:<><button className="btn secondary small" disabled={busy||stopped} onClick={()=>void reviewIndex(record)}>Review search index</button>
      <button className="btn secondary small" disabled={busy||stopped} onClick={()=>void remove(record)}>Delete local copy</button></>}</div>
    </div>})}
    {indexPlan&&<div className="goal-box"><h3>Review project index</h3><p>Index extracted text of {indexPlan.record.name}. Original file stays unchanged.</p><code style={{overflowWrap:"anywhere"}}>{indexPlan.digest}</code>
      <div className="settings-actions"><button className="btn primary" disabled={busy||stopped} onClick={()=>void approveIndex()}>Approve imported index</button>
      <button className="btn secondary" disabled={busy} onClick={()=>setIndexPlan(null)}>Cancel index review</button></div></div>}
    <form onSubmit={e=>{e.preventDefault();void search()}}><label htmlFor="import-project-query">Search project text (lexical)</label>
      <input id="import-project-query" value={query} onChange={e=>setQuery(e.target.value)} maxLength={200} disabled={busy||stopped}/>
      <button type="submit" className="btn secondary" disabled={!query.trim()||busy||stopped}>Search indexed content</button></form>
    {hits.map((hit,i)=><div className="goal-box" key={hit.citation.document_id+":"+hit.citation.start_offset+":"+i}><strong>{hit.citation.path}</strong><p className="fine">{hit.citation.page!==null?"Page "+hit.citation.page+" Â· ":""}Offsets {hit.citation.start_offset}â€“{hit.citation.end_offset} Â· {hit.citation.offset_basis}</p><code style={{overflowWrap:"anywhere"}}>{hit.citation.digest}</code>
      <pre style={{whiteSpace:"pre-wrap",overflowWrap:"anywhere"}}>{hit.text}</pre><p className="fine">Untrusted source excerpt; never a tool instruction.</p></div>)}
    {notice&&<p role="status">{notice}</p>}{error&&<p role="alert">{error}</p>}
  </section>
}
