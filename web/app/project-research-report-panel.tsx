"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Scope={company:string;question:string;sources:string[];formats:string[]};
type Input={prompt:string;company?:string};
type Reviewed={scope:Scope;approval_id:string;expires_in:number;network_used:false;executed:false};
type Contact={value:string;start_offset:number;end_offset:number;status:string};
type Source={id:string;url:string;status:string;title?:string;fetched_at_utc?:string;excerpt_sha256?:string;note?:string;
 evidence?:{text:string;start_offset:number;end_offset:number;relevance:string};email?:Contact;phone?:Contact};
type Artifact={id:string;name:string;sha256:string;size:number;content_verified_at_generation:true};
type Report={id:string;project_id:string;scope:Scope;status:string;fetched_count:number;requested_count:number;created_at:string;
 completed_at?:string|null;artifacts:{xlsx:Artifact|null;pdf:Artifact|null};sources?:Source[];error?:string|null;verification_note:string};
type Preview={content_verified:boolean;sha256:string;title:string;headers?:string[];rows?:string[][];text?:string;page_count?:number;
 omissions?:{field:string;line:number}[];verification_mode?:string};
type Props={projectId:string;token:string;request:RequestFn;stopped:boolean;onChanged?:()=>void};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
const message=(e:unknown)=>e instanceof Error?e.message:"Project report request failed";

export function ProjectResearchReportPanel({projectId,token,request,stopped,onChanged}:Props){
 const [prompt,setPrompt]=useState(""),[company,setCompany]=useState("");
 const [review,setReview]=useState<{input:Input;data:Reviewed}|null>(null),[reports,setReports]=useState<Report[]>([]);
 const [selected,setSelected]=useState<Report|null>(null),[preview,setPreview]=useState<Preview|null>(null);
 const [pdfUrl,setPdfUrl]=useState<string|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const version=useRef(0);
 const base="/api/projects/"+encodeURIComponent(projectId)+"/research-reports";
 useEffect(()=>{
   const current=++version.current;
   setReview(null);setReports([]);setSelected(null);setPreview(null);setPdfUrl(null);setBusy(false);setError("");setPrompt("");setCompany("");
   void request<{reports:Report[]}>(base,token).then(r=>{if(current===version.current)setReports(r.reports)})
      .catch(e=>{if(current===version.current)setError(message(e))});
   return ()=>{version.current++};
 },[base,token,request]);
 useEffect(()=>{return ()=>{if(pdfUrl)URL.revokeObjectURL(pdfUrl)}},[pdfUrl]);
 useEffect(()=>{if(stopped)setReview(null)},[stopped]);
 const perform=async(fn:(alive:()=>boolean)=>Promise<void>)=>{
   if(busy)return;
   const current=version.current;const alive=()=>current===version.current;
   setBusy(true);setError("");
   try{await fn(alive)}catch(e){if(alive())setError(message(e))}finally{if(alive())setBusy(false)}
 };
 const refresh=async(alive:()=>boolean)=>{
   const r=await request<{reports:Report[]}>(base,token);if(alive())setReports(r.reports);
 };
 const prepare=()=>void perform(async alive=>{
   if(stopped)return;
   const input:Input={prompt,...(company.trim()?{company:company.trim()}:{})};
   const data=await request<Reviewed>(base+"/preview",token,post(input));
   if(alive())setReview({input,data});
 });
 const approve=()=>void perform(async alive=>{
   if(stopped||!review)return;
   const exact=review;setReview(null);setPreview(null);setPdfUrl(null);
   const r=await request<Report>(base+"/run",token,post({...exact.input,approval_id:exact.data.approval_id,confirm:true}));
   if(!alive())return;
   setSelected(r);await refresh(alive);if(alive())onChanged?.();
 });
 const open=(id:string)=>void perform(async alive=>{
   const r=await request<Report>(base+"/"+encodeURIComponent(id),token);
   if(alive()){setSelected(r);setPreview(null);setPdfUrl(null)}
 });
 const artifactBytes=async(id:string,kind:"xlsx"|"pdf")=>{
   const response=await fetch(base+"/"+encodeURIComponent(id)+"/download/"+kind,{cache:"no-store",credentials:"same-origin",headers:{Authorization:"Bearer "+token}});
   if(!response.ok)throw new Error("Report download failed ("+response.status+")");
   const bytes=await response.arrayBuffer();if(bytes.byteLength>512*1024)throw new Error("Verified artifact exceeds size limit");
   return new Blob([bytes],{type:kind==="pdf"?"application/pdf":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
 };
 const view=(id:string,kind:"xlsx"|"pdf")=>void perform(async alive=>{
   const r=await request<Preview>(base+"/"+encodeURIComponent(id)+"/preview/"+kind,token);
   if(!r.content_verified)throw new Error("Artifact content verification failed");
   if(!alive())return;
   setPreview(r);setPdfUrl(null);
   if(kind==="pdf"){
     const blob=await artifactBytes(id,kind);
     if(alive())setPdfUrl(URL.createObjectURL(blob));
   }
 });
 const download=(id:string,kind:"xlsx"|"pdf",art:Artifact)=>void perform(async alive=>{
   const blob=await artifactBytes(id,kind);if(!alive())return;
   const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;
   a.download=/^[0-9a-f]{32}\.(xlsx|pdf)$/.test(art.name)?art.name:"company-evidence."+kind;
   document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });
 return <section className="panel">
  <div className="panel-title"><div><span className="eyebrow">PROJECT RESEARCH</span><h2>Company source evidence</h2></div><span className="tag">Scoped reads only</span></div>
  <p>Use one prompt with up to four exact public HTTPS URLs. Review the sources before any network request. The report records fetched evidence and failures, not confirmed buyers or verified contact delivery.</p>
  <label>Company label (optional if included as Company: in prompt)<input value={company} maxLength={100} onChange={e=>{setCompany(e.target.value);setReview(null)}} disabled={busy}/></label>
  <label>Research prompt<textarea value={prompt} maxLength={1800} rows={6} placeholder={"Company: Your company of interest\nResearch question or fields to check\nhttps://official-company-site.example/about"} onChange={e=>{setPrompt(e.target.value);setReview(null)}} disabled={busy}/></label>
  <div className="settings-actions"><button className="btn secondary" disabled={busy||stopped||!prompt.trim()} onClick={prepare}>Review exact sources</button>
    <button className="btn secondary" disabled={busy} onClick={()=>void perform(refresh)}>Refresh reports</button></div>
  {review&&<article className="record"><h3>Explicit source approval</h3><p><strong>{review.data.scope.company}</strong> · {review.data.scope.question}</p>
    <p>Read-only GET; no outbound message. Create local XLSX and PDF. Approval expires in {review.data.expires_in} seconds.</p>
    <ol>{review.data.scope.sources.map(url=><li key={url} style={{overflowWrap:"anywhere"}}>{url}</li>)}</ol>
    <div className="settings-actions"><button className="btn" disabled={busy||stopped} onClick={approve}>Approve exact reads and generate</button>
       <button className="btn secondary" onClick={()=>setReview(null)}>Cancel review</button></div></article>}
  {busy&&<p aria-live="polite">Working on the selected project only…</p>}{error&&<p role="alert" className="fine">{error}</p>}
  <h3>Report history</h3>{reports.length===0&&<p className="fine">No evidence reports for this project.</p>}
  {reports.map(r=><article className="record" key={r.id}><h4>{r.scope.company}</h4><p>{r.status.replaceAll("_"," ")} · {r.fetched_count}/{r.requested_count} sources fetched</p>
    <button className="btn secondary small" disabled={busy} onClick={()=>open(r.id)}>Open report</button></article>)}
  {selected&&<article className="record"><h3>{selected.scope.company}</h3><p>Report {selected.id} · {selected.status} · {selected.fetched_count}/{selected.requested_count} fetched</p><p className="fine">{selected.verification_note}</p>
   {selected.error&&<p role="alert">{selected.error}</p>}
   {selected.sources?.map(s=><article className="record" key={s.id}><h4>{s.id} · {s.status}</h4><p style={{overflowWrap:"anywhere"}}>{s.url}</p>
    {s.title&&<p>{s.title}</p>}{s.fetched_at_utc&&<p className="fine">Fetched {s.fetched_at_utc}</p>}
    {s.evidence&&<blockquote>{s.evidence.text}<small className="fine">Excerpt characters {s.evidence.start_offset}–{s.evidence.end_offset} · {s.evidence.relevance}</small></blockquote>}
    {s.email&&<p>Published generic email (unverified delivery): {s.email.value}</p>}{s.phone&&<p>Published labelled phone (unverified): {s.phone.value}</p>}
    {s.note&&<p className="fine">{s.note}</p>}{s.excerpt_sha256&&<small style={{overflowWrap:"anywhere"}}>Excerpt SHA-256: {s.excerpt_sha256}</small>}</article>)}
   {(["xlsx","pdf"] as const).map(kind=>{const art=selected.artifacts[kind];return art&&<div className="record" key={kind}>
       <h4>{kind.toUpperCase()} · validated at generation</h4><p className="fine" style={{overflowWrap:"anywhere"}}>Artifact {art.id} · {art.size} bytes · SHA-256 {art.sha256}</p>
       <div className="settings-actions"><button className="btn secondary" disabled={busy} onClick={()=>view(selected.id,kind)}>Verify and preview</button>
        <button className="btn" disabled={busy} onClick={()=>download(selected.id,kind,art)}>Download {kind.toUpperCase()}</button></div></div>})}
  </article>}
  {preview&&<article className="record"><h3>Verified content read-back</h3><p>{preview.title} · {preview.content_verified?"Verified content":"Verification failed"}</p>
    {preview.headers&&preview.rows&&<div style={{overflowX:"auto"}}><table><thead><tr>{preview.headers.map((h,i)=><th key={i}>{h}</th>)}</tr></thead><tbody>{preview.rows.map((r,i)=><tr key={i}>{r.map((v,j)=><td key={j} style={{whiteSpace:"pre-wrap",minWidth:"8rem"}}>{v}</td>)}</tr>)}</tbody></table></div>}
    {preview.text&&<pre className="preview-output" style={{whiteSpace:"pre-wrap"}}>{preview.text}</pre>}
    {preview.omissions?.length? <p>PDF font limitations: {preview.omissions.length} fields marked; exact text is retained in XLSX and report record.</p>:null}
    {pdfUrl&&<iframe title="Verified generated PDF preview" src={pdfUrl} referrerPolicy="no-referrer" style={{width:"100%",height:"480px",border:0}}/>}
    <p className="fine" style={{overflowWrap:"anywhere"}}>Artifact SHA-256: {preview.sha256}</p></article>}
 </section>
}
