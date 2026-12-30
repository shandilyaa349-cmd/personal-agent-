"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Format="xlsx"|"pdf"|"docx";
type Scope={company:string;question:string;sources:string[];formats:Format[];discovery_id?:string;company_labels?:string[];batch_mode?:boolean};
type Input={prompt:string;company?:string;formats?:Format[];discovery_id?:string};
type Reviewed={scope:Scope;approval_id:string;expires_in:number;network_used:false;executed:false};
type Contact={value:string;start_offset:number;end_offset:number;status:string};
type Source={id:string;url:string;status:string;company_label?:string;label_in_page_title?:boolean;title?:string;fetched_at_utc?:string;excerpt_sha256?:string;raw_body_sha256?:string;note?:string;
 evidence?:{text:string;start_offset:number;end_offset:number;relevance:string};email?:Contact;phone?:Contact};
type Artifact={id:string;name:string;sha256:string;size:number;content_verified_at_generation:true};
type Report={id:string;project_id:string;scope:Scope;status:string;fetched_count:number;requested_count:number;created_at:string;
 completed_at?:string|null;artifacts:Partial<Record<Format,Artifact|null>>;sources?:Source[];error?:string|null;verification_note:string};
type Preview={content_verified:boolean;sha256:string;title:string;headers?:string[];rows?:string[][];text?:string;page_count?:number;
 omissions?:{field:string;line:number}[];verification_mode?:string};
type SeedInput={url:string;question:string}|{query:string};
type SeedReview={scope:{url:string;host:string;question:string;method:string;candidate_policy:string;follow_links:false};approval_id:string;expires_in:number};
type Candidate={url:string;label:string;href:string;seed_url:string;status:"unfetched";needs_new_approval:true};
type Discovery={id:string;project_id:string;scope:{url:string;question:string;registry_search?:boolean};status:string;seed?:{url:string;title:string;fetched_at_utc:string;raw_body_sha256:string};candidates?:Candidate[];error?:string;followed_links:false;verification_note:string};
type Props={projectId:string;token:string;request:RequestFn;stopped:boolean;onChanged?:()=>void};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
const message=(e:unknown)=>e instanceof Error?e.message:"Project report request failed";

export function ProjectResearchReportPanel({projectId,token,request,stopped,onChanged}:Props){
 const [prompt,setPrompt]=useState(""),[company,setCompany]=useState(""),[batch,setBatch]=useState(false);
 const [formats,setFormats]=useState<Format[]>(["xlsx","pdf"]),[seedUrl,setSeedUrl]=useState(""),[seedQuestion,setSeedQuestion]=useState("Find contact, about and product pages"),[registry,setRegistry]=useState(false),[registryQuery,setRegistryQuery]=useState("");
 const [seedReview,setSeedReview]=useState<{input:SeedInput;data:SeedReview;registry:boolean}|null>(null),[discovery,setDiscovery]=useState<Discovery|null>(null);
 const [discoveryHistory,setDiscoveryHistory]=useState<Discovery[]>([]),[links,setLinks]=useState<string[]>([]),[discoveryId,setDiscoveryId]=useState<string|null>(null);
 const [review,setReview]=useState<{input:Input;data:Reviewed;batch:boolean}|null>(null),[reports,setReports]=useState<Report[]>([]);
 const [selected,setSelected]=useState<Report|null>(null),[preview,setPreview]=useState<Preview|null>(null);
 const [pdfUrl,setPdfUrl]=useState<string|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const version=useRef(0);
 const base="/api/projects/"+encodeURIComponent(projectId)+"/research-reports";
 const discoveryBase="/api/projects/"+encodeURIComponent(projectId)+"/source-discoveries";
 useEffect(()=>{
   const current=++version.current;
   setReview(null);setReports([]);setSelected(null);setPreview(null);setPdfUrl(null);setBusy(false);setError("");setPrompt("");setCompany("");setBatch(false);setFormats(["xlsx","pdf"]);setSeedUrl("");setRegistry(false);setRegistryQuery("");setSeedQuestion("Find contact, about and product pages");setSeedReview(null);setDiscovery(null);setDiscoveryHistory([]);setLinks([]);setDiscoveryId(null);
   void request<{reports:Report[]}>(base,token).then(r=>{if(current===version.current)setReports(r.reports)})
      .catch(e=>{if(current===version.current)setError(message(e))});
   void request<{discoveries:Discovery[]}>(discoveryBase,token).then(r=>{if(current===version.current)setDiscoveryHistory(r.discoveries)}).catch(e=>{if(current===version.current)setError(message(e))});
   return ()=>{version.current++};
 },[base,discoveryBase,token,request]);
 useEffect(()=>{return ()=>{if(pdfUrl)URL.revokeObjectURL(pdfUrl)}},[pdfUrl]);
 useEffect(()=>{if(stopped){setReview(null);setSeedReview(null)}},[stopped]);
 useEffect(()=>{
   if(!busy||!batch||stopped)return;
   let live=true,current=version.current;
   const timer=setInterval(()=>{void request<{reports:Report[]}>(base,token).then(r=>{if(live&&current===version.current)setReports(r.reports)}).catch(()=>{})},4000);
   return()=>{live=false;clearInterval(timer)};
 },[busy,batch,stopped,base,token,request]);

 const perform=async(fn:(alive:()=>boolean)=>Promise<void>)=>{
   if(busy)return;
   const current=version.current;const alive=()=>current===version.current;
   setBusy(true);setError("");
   try{await fn(alive)}catch(e){if(alive())setError(message(e))}finally{if(alive())setBusy(false)}
 };
 const refresh=async(alive:()=>boolean)=>{
   const r=await request<{reports:Report[]}>(base,token);if(alive())setReports(r.reports);
 };
 const prepareSeed=()=>void perform(async alive=>{
   if(stopped)return;
   const input:SeedInput=registry?{query:registryQuery.trim()}:{url:seedUrl.trim(),question:seedQuestion.trim()};
   const data=await request<SeedReview>(discoveryBase+(registry?"/registry/preview":"/preview"),token,post(input));
   if(alive())setSeedReview({input,data,registry});
 });
 const approveSeed=()=>void perform(async alive=>{
   if(stopped||!seedReview)return;
   const exact=seedReview;setSeedReview(null);setLinks([]);
   const result=await request<Discovery>(discoveryBase+(exact.registry?"/registry/run":"/run"),token,post({...exact.input,approval_id:exact.data.approval_id,confirm:true}));
   if(!alive())return;setDiscovery(result);
   const history=await request<{discoveries:Discovery[]}>(discoveryBase,token);if(alive())setDiscoveryHistory(history.discoveries);
 });
 const openDiscovery=(id:string)=>void perform(async alive=>{
   const r=await request<Discovery>(discoveryBase+"/"+encodeURIComponent(id),token);
   if(alive()){setDiscovery(r);setLinks([]);setSeedReview(null)}
 });
 const useLinks=()=>{
   if(!discovery||links.length===0||stopped)return;
   if(discovery.scope.registry_search){
      const chosen=discovery.candidates?.filter(c=>links.includes(c.url))??[];
      if(chosen.length>=2){setBatch(true);setCompany("");setPrompt("Question: Research public company status and registered activity\n"+chosen.map(c=>c.label+" | "+c.url).join("\n"));setDiscoveryId(null)}
      else if(chosen.length===1){setBatch(false);setCompany(chosen[0].label);setPrompt("Research public company status\n"+chosen[0].url);setDiscoveryId(discovery.id)}
   }else{setBatch(false);setPrompt(seedQuestion.trim()+"\n"+links.join("\n"));setDiscoveryId(discovery.id)}
   setReview(null);
 };
 const prepare=()=>void perform(async alive=>{
   if(stopped)return;
   const input:Input=batch?{prompt}:{prompt,formats,...(company.trim()?{company:company.trim()}:{}),...(discoveryId?{discovery_id:discoveryId}:{})};
   const data=await request<Reviewed>(base+(batch?"/batch/preview":"/preview"),token,post(input));
   if(alive())setReview({input,data,batch});
 });
 const approve=()=>void perform(async alive=>{
   if(stopped||!review)return;
   const exact=review;setReview(null);setPreview(null);setPdfUrl(null);
   const r=await request<Report>(base+(exact.batch?"/batch/run":"/run"),token,post({...exact.input,approval_id:exact.data.approval_id,confirm:true}));
   if(!alive())return;
   setSelected(r);await refresh(alive);if(alive())onChanged?.();
 });
 const open=(id:string)=>void perform(async alive=>{
   const r=await request<Report>(base+"/"+encodeURIComponent(id),token);
   if(alive()){setSelected(r);setPreview(null);setPdfUrl(null)}
 });
 const artifactBytes=async(id:string,kind:Format)=>{
   const response=await fetch(base+"/"+encodeURIComponent(id)+"/download/"+kind,{cache:"no-store",credentials:"same-origin",headers:{Authorization:"Bearer "+token}});
   if(!response.ok)throw new Error("Report download failed ("+response.status+")");
   const bytes=await response.arrayBuffer();if(bytes.byteLength>512*1024)throw new Error("Verified artifact exceeds size limit");
   return new Blob([bytes],{type:kind==="pdf"?"application/pdf":kind==="docx"?"application/vnd.openxmlformats-officedocument.wordprocessingml.document":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
 };
 const view=(id:string,kind:Format)=>void perform(async alive=>{
   const r=await request<Preview>(base+"/"+encodeURIComponent(id)+"/preview/"+kind,token);
   if(!r.content_verified)throw new Error("Artifact content verification failed");
   if(!alive())return;
   setPreview(r);setPdfUrl(null);
   if(kind==="pdf"){
     const blob=await artifactBytes(id,kind);
     if(alive())setPdfUrl(URL.createObjectURL(blob));
   }
 });
 const download=(id:string,kind:Format,art:Artifact)=>void perform(async alive=>{
   const blob=await artifactBytes(id,kind);if(!alive())return;
   const url=URL.createObjectURL(blob);const a=document.createElement("a");a.href=url;
   a.download=/^[0-9a-f]{32}\.(xlsx|pdf|docx)$/.test(art.name)?art.name:"company-evidence."+kind;
   document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 });
 return <section className="panel">
  <div className="panel-title"><div><span className="eyebrow">PROJECT RESEARCH</span><h2>Company source evidence</h2></div><span className="tag">Scoped reads only</span></div>
  <p>Use one prompt with up to four exact public HTTPS URLs, or an exact 20-company batch. Review the sources before any network request. The report records fetched evidence and failures, not confirmed buyers or verified contact delivery.</p>
  <article className="record"><h3>Discover candidate pages</h3><p>Use an approved exact seed or the fixed public UK Companies House registry search. Results are candidates only, never fetched without separate approval.</p>
    <label><input type="checkbox" checked={registry} disabled={busy} onChange={e=>{setRegistry(e.target.checked);setSeedReview(null)}}/> Search official UK company registry</label>
    {registry?<label>Public company search words<input value={registryQuery} maxLength={80} placeholder="HSBC HOLDINGS" disabled={busy} onChange={e=>{setRegistryQuery(e.target.value);setSeedReview(null)}}/></label>:<>
    <label>Exact public seed URL<input value={seedUrl} maxLength={280} onChange={e=>{setSeedUrl(e.target.value);setSeedReview(null)}} disabled={busy} placeholder="https://official-site.example/about"/></label>
    <label>Candidate page keywords<input value={seedQuestion} maxLength={300} onChange={e=>{setSeedQuestion(e.target.value);setSeedReview(null)}} disabled={busy}/></label></>}
    <button className="btn secondary" disabled={busy||stopped||(registry?!registryQuery.trim():!seedUrl.trim()||!seedQuestion.trim())} onClick={prepareSeed}>{registry?"Review official registry search":"Review seed GET"}</button>
    {seedReview&&<article className="record"><h4>Approve exact seed</h4><p style={{overflowWrap:"anywhere"}}>{seedReview.data.scope.url}</p>
      <p className="fine">Same-host links only; no link following. Approval expires in {seedReview.data.expires_in}s.</p>
      <div className="settings-actions"><button className="btn" disabled={busy||stopped} onClick={approveSeed}>Approve seed read</button><button className="btn secondary" onClick={()=>setSeedReview(null)}>Cancel</button></div></article>}
    {discoveryHistory.length>0&&<label>Previous project discoveries<select value={discovery?.id??""} onChange={e=>{if(e.target.value)openDiscovery(e.target.value)}} disabled={busy}><option value="">Select saved discovery</option>{discoveryHistory.map(d=><option key={d.id} value={d.id}>{d.status} · {d.scope.url}</option>)}</select></label>}
    {discovery&&<article className="record"><p>{discovery.status} · {discovery.candidates?.length??0} candidate links</p>
      {discovery.seed&&<p className="fine" style={{overflowWrap:"anywhere"}}>Seed SHA-256: {discovery.seed.raw_body_sha256}</p>}
      {discovery.error&&<p role="alert">{discovery.error}</p>}
      {discovery.candidates?.map(c=><label key={c.url} style={{display:"block",overflowWrap:"anywhere"}}><input type="checkbox" checked={links.includes(c.url)} disabled={busy||stopped||(!links.includes(c.url)&&links.length>=(discovery.scope.registry_search?20:4))} onChange={e=>setLinks(v=>e.target.checked?[...v,c.url]:v.filter(x=>x!==c.url))}/> {c.label} · {c.url} (unfetched)</label>)}
      <button className="btn secondary" disabled={busy||stopped||!links.length} onClick={useLinks}>Use selected links in a new report review</button></article>}
  </article>
  <label><input type="checkbox" checked={batch} disabled={busy} onChange={e=>{setBatch(e.target.checked);setPrompt("");setReview(null);setDiscoveryId(null)}}/> Multi-company Excel batch (2–20 exact labels and URLs)</label>
  <label>Company label (optional if included as Company: in prompt)<input value={company} maxLength={100} onChange={e=>{setCompany(e.target.value);setReview(null)}} disabled={busy}/></label>
  <label>Research prompt<textarea value={prompt} maxLength={batch?7500:1800} rows={batch?12:6} placeholder={batch?"Question: Find registered business details\nCompany A | https://official-site.example/about\nCompany B | https://other-site.example/about":"Company: Your company of interest\nResearch question or fields to check\nhttps://official-company-site.example/about"} onChange={e=>{setPrompt(e.target.value);setReview(null);setDiscoveryId(null)}} disabled={busy}/></label>
  {discoveryId&&<p className="fine">Linked to a selected project discovery. Editing the prompt switches to independently entered exact sources.</p>}
  {!batch&&<fieldset><legend>Report formats</legend>{(["xlsx","pdf","docx"] as const).map(kind=><label key={kind} style={{display:"inline-flex",marginRight:"1rem",gap:".4rem"}}><input type="checkbox" checked={formats.includes(kind)} disabled={busy} onChange={e=>{setFormats(v=>e.target.checked?[...v,kind]:v.filter(k=>k!==kind));setReview(null)}}/>{kind.toUpperCase()}</label>)}</fieldset>}
  <div className="settings-actions"><button className="btn secondary" disabled={busy||stopped||!prompt.trim()||(!batch&&!formats.length)} onClick={prepare}>Review exact sources</button>
    <button className="btn secondary" disabled={busy} onClick={()=>void perform(refresh)}>Refresh reports</button></div>
  {review&&<article className="record"><h3>Explicit source approval</h3><p><strong>{review.data.scope.company}</strong> · {review.data.scope.question}</p>
    <p>Read-only GET; no outbound message. Create selected local {review.data.scope.formats.join(", ").toUpperCase()} artifacts. Approval expires in {review.data.expires_in} seconds.</p>
    <ol>{review.data.scope.sources.map((url,i)=><li key={url} style={{overflowWrap:"anywhere"}}>{review.data.scope.company_labels?.[i]?review.data.scope.company_labels[i]+" | ":""}{url}</li>)}</ol>
    <div className="settings-actions"><button className="btn" disabled={busy||stopped} onClick={approve}>Approve exact reads and generate</button>
       <button className="btn secondary" onClick={()=>setReview(null)}>Cancel review</button></div></article>}
  {busy&&<p aria-live="polite">Working on the selected project only…</p>}{error&&<p role="alert" className="fine">{error}</p>}
  <h3>Report history</h3>{reports.length===0&&<p className="fine">No evidence reports for this project.</p>}
  {reports.map(r=><article className="record" key={r.id}><h4>{r.scope.company}</h4><p>{r.status.replaceAll("_"," ")} · {r.fetched_count}/{r.requested_count} sources fetched</p>
    <button className="btn secondary small" disabled={busy} onClick={()=>open(r.id)}>Open report</button></article>)}
  {selected&&<article className="record"><h3>{selected.scope.company}</h3><p>Report {selected.id} · {selected.status} · {selected.fetched_count}/{selected.requested_count} fetched</p><p className="fine">{selected.verification_note}</p>
   {selected.error&&<p role="alert">{selected.error}</p>}
   {selected.sources?.map(s=><article className="record" key={s.id}><h4>{s.company_label??s.id} · {s.status}</h4><p style={{overflowWrap:"anywhere"}}>{s.url}</p>
    {s.title&&<p>{s.title}</p>}{s.fetched_at_utc&&<p className="fine">Fetched {s.fetched_at_utc}</p>}
    {s.evidence&&<blockquote>{s.evidence.text}<small className="fine">Excerpt characters {s.evidence.start_offset}–{s.evidence.end_offset} · {s.evidence.relevance}</small></blockquote>}
    {s.email&&<p>Published generic email (unverified delivery): {s.email.value}</p>}{s.phone&&<p>Published labelled phone (unverified): {s.phone.value}</p>}
    {s.note&&<p className="fine">{s.note}</p>}{s.raw_body_sha256&&<p className="fine" style={{overflowWrap:"anywhere"}}>Raw body SHA-256: {s.raw_body_sha256}</p>}{s.excerpt_sha256&&<small style={{overflowWrap:"anywhere"}}>Excerpt SHA-256: {s.excerpt_sha256}</small>}</article>)}
   {selected.scope.formats.map(kind=>{const art=selected.artifacts[kind];return art&&<div className="record" key={kind}>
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
