"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Artifact={artifact_id:string;source_url:string;kind:string;source_mime:string;size_bytes:number;sha256:string;filename:string;download_url:string;untrusted_external:boolean;generated_artifact:boolean;download_only:boolean};
type Plan={url:string;kind:string;max_bytes:number;scope:string;approval_token:string};
type UploadPlan={filename:string;size_bytes:number;sha256:string;scope:string;approval_token:string};
type UploadResult={filename:string;size_bytes:number;sha256:string;receipt_id:string;actual_http_post:boolean;receiver_closed:boolean;external_network_used:boolean;user_files_accessed:boolean;external_file_uploaded:boolean};
type ScanPlan={artifact_id:string;sha256:string;size_bytes:number;scope:string;approval_token:string};
type ScanReceipt={artifact_id:string;sha256:string;status:string;engine:string;download_token:string;actual_scan:boolean};
type OwnedReceipt={filename:string;size_bytes:number;sha256:string;scan:{status:string;engine:string};actual_http_post:boolean;receiver_closed:boolean;external_upload:boolean};
const prefix="/api/browser-lab/external-file";
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
export function ExternalFilePanel({token,request,stopped}:Props){
  const [url,setUrl]=useState("https://www.rfc-editor.org/rfc/rfc2606.txt"),[plan,setPlan]=useState<Plan|null>(null),[records,setRecords]=useState<Artifact[]>([]);
  const [uploadPlan,setUploadPlan]=useState<UploadPlan|null>(null),[uploadResult,setUploadResult]=useState<UploadResult|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const [scanPlan,setScanPlan]=useState<ScanPlan|null>(null),[scanned,setScanned]=useState<ScanReceipt|null>(null);
  const [selected,setSelected]=useState<{filename:string;content_base64:string}|null>(null),[ownedPlan,setOwnedPlan]=useState<UploadPlan|null>(null),[ownedReceipt,setOwnedReceipt]=useState<OwnedReceipt|null>(null);
  const generation=useRef(0);
  const clear=()=>{generation.current++;setPlan(null);setUploadPlan(null);setScanPlan(null);setScanned(null);setOwnedPlan(null)};
  useEffect(()=>{generation.current++;setPlan(null);setUploadPlan(null);setRecords([]);setUploadResult(null);setScanPlan(null);setScanned(null);setSelected(null);setOwnedPlan(null);setOwnedReceipt(null)},[token]);
  useEffect(()=>{if(stopped){generation.current++;setPlan(null);setUploadPlan(null);setScanPlan(null);setScanned(null);setSelected(null);setOwnedPlan(null);setOwnedReceipt(null)}},[stopped]);
  const run=async(fn:(g:number)=>Promise<void>)=>{const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(e instanceof Error?e.message:"File operation failed")}finally{setBusy(false)}};
  const refresh=()=>run(async g=>{const r=await request<{external_downloads:Artifact[]}>(prefix+"/registry",token);if(g===generation.current)setRecords(r.external_downloads)});
  const preview=()=>run(async g=>{setPlan(null);const p=await request<Plan>(prefix+"/preview",token,post({url:url.trim()}));if(g===generation.current)setPlan(p)});
  const retrieve=()=>run(async g=>{if(!plan)return;const exact=plan;setPlan(null);const r=await request<Artifact>(prefix+"/retrieve",token,post({url:exact.url,approval_token:exact.approval_token}));if(g===generation.current)setRecords(old=>[r,...old.filter(a=>a.artifact_id!==r.artifact_id)])});
  const download=(a:Artifact)=>run(async()=>{if(!a.untrusted_external||a.generated_artifact||!a.download_only||!/^\/api\/browser-lab\/external-file\/[a-f0-9]{32}\/download$/.test(a.download_url)||!/^external-[a-f0-9]{12}\.(pdf|txt)$/.test(a.filename))throw new Error("Invalid external file receipt");
    const response=await fetch(a.download_url,{headers:{Authorization:"Bearer "+token},cache:"no-store",credentials:"same-origin",redirect:"error"});if(!response.ok)throw new Error("External file integrity check failed");
    const bytes=await response.arrayBuffer();if(bytes.byteLength!==a.size_bytes||bytes.byteLength>262144)throw new Error("External file size mismatch");
    const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))).map(b=>b.toString(16).padStart(2,"0")).join("");
    if(sha!==a.sha256)throw new Error("External file digest mismatch");
    const blob=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));const link=document.createElement("a");link.href=blob;link.download=a.filename;link.click();setTimeout(()=>URL.revokeObjectURL(blob),1000);
  });
  const proposeScan=(a:Artifact)=>run(async g=>{setScanPlan(null);setScanned(null);const p=await request<ScanPlan>(prefix+"/scan-preview",token,post({artifact_id:a.artifact_id}));if(g===generation.current)setScanPlan(p)});
  const approveScan=()=>run(async g=>{if(!scanPlan)return;const p=scanPlan;setScanPlan(null);const r=await request<ScanReceipt>(prefix+"/scan-approve",token,post({artifact_id:p.artifact_id,approval_token:p.approval_token}));if(g===generation.current)setScanned(r)});
  const saveScanned=(a:Artifact)=>run(async g=>{if(!scanned||scanned.artifact_id!==a.artifact_id||scanned.sha256!==a.sha256||!scanned.actual_scan||scanned.status!=="no_threats_reported")throw new Error("No verified scanner receipt");const exact=scanned;setScanned(null);
    const r=await fetch(prefix+"/scanned-download",{method:"POST",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:JSON.stringify({artifact_id:a.artifact_id,approval_token:exact.download_token}),cache:"no-store",credentials:"same-origin",redirect:"error"});
    if(!r.ok||r.headers.get("X-Native-Scan")!=="no-threats-reported")throw new Error("Scanned download refused");const bytes=await r.arrayBuffer();const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))).map(b=>b.toString(16).padStart(2,"0")).join("");if(sha!==a.sha256||bytes.byteLength!==a.size_bytes||!/^external-[a-f0-9]{12}\.(pdf|txt)$/.test(a.filename))throw new Error("Scanned bytes digest mismatch");if(g!==generation.current)return;const blob=URL.createObjectURL(new Blob([bytes],{type:"application/octet-stream"}));const link=document.createElement("a");link.href=blob;link.download=a.filename;link.click();setTimeout(()=>URL.revokeObjectURL(blob),1000);
  });
  const selectOwned=(file:File|undefined)=>run(async g=>{setSelected(null);setOwnedPlan(null);setOwnedReceipt(null);if(!file)return;if(file.size<1||file.size>65536||!/\.txt$/i.test(file.name))throw new Error("Choose one non-sensitive TXT up to 64 KiB");const raw=new Uint8Array(await file.arrayBuffer());let binary="";for(let i=0;i<raw.length;i+=4096)binary+=String.fromCharCode(...raw.subarray(i,i+4096));if(g===generation.current)setSelected({filename:file.name,content_base64:btoa(binary)})});
  const previewOwned=()=>run(async g=>{if(!selected)return;const p=await request<UploadPlan>(prefix+"/owned-upload-preview",token,post(selected));if(g===generation.current)setOwnedPlan(p)});
  const approveOwned=()=>run(async g=>{if(!selected||!ownedPlan)return;const p=ownedPlan,file=selected;setOwnedPlan(null);setSelected(null);const r=await request<OwnedReceipt>(prefix+"/owned-upload-approve",token,post({...file,approval_token:p.approval_token}));if(g===generation.current)setOwnedReceipt(r)});
  const proposeUpload=()=>run(async g=>{setUploadPlan(null);const p=await request<UploadPlan>(prefix+"/upload-preview",token,post({}));if(g===generation.current)setUploadPlan(p)});
  const approveUpload=()=>run(async g=>{if(!uploadPlan)return;const exact=uploadPlan;setUploadPlan(null);const r=await request<UploadResult>(prefix+"/upload-approve",token,post({approval_token:exact.approval_token}));if(g===generation.current)setUploadResult(r)});
  return <section className="panel"><h2>External PDF / text download</h2><p>Only one exact approved public HTTPS .pdf or .txt URL, up to 256 KiB, with pinned TLS retrieval and SHA verification. External files are untrusted, download-only and never opened or uploaded by the assistant. Choose the native exact-file Defender scan for a verified scan receipt; an unavailable or inconclusive scan is never a pass.</p>
    {error&&<p className="notice error" role="alert">{error}</p>}
    <label>Exact public file URL<input value={url} maxLength={512} disabled={busy||stopped} onChange={e=>{setUrl(e.target.value);clear()}}/></label><button className="btn secondary" disabled={busy||stopped||!url.trim()} onClick={()=>void preview()}>Preview external file retrieval</button>
    {plan&&<article className="record"><p>{plan.url}</p><p>{plan.scope}</p><button className="btn" disabled={busy||stopped} onClick={()=>void retrieve()}>Approve exact retrieval</button><button className="btn secondary" onClick={clear}>Discard</button></article>}
    <button className="btn secondary" disabled={busy} onClick={()=>void refresh()}>Refresh external artifact registry</button>
    {records.map(a=><article className="record" key={a.artifact_id}><h3>{a.filename}</h3><p>{a.source_url}</p><p>{a.size_bytes} bytes; SHA-256 {a.sha256}</p><p>Untrusted external file; clean scanner receipt does not guarantee safety.</p><button className="btn secondary" disabled={busy||stopped} onClick={()=>void proposeScan(a)}>Review native file scan</button><button className="btn secondary" disabled={busy} onClick={()=>void download(a)}>Download unscanned verified bytes</button>
    {scanPlan?.artifact_id===a.artifact_id&&<article className="record"><p>{scanPlan.scope} · SHA-256 {scanPlan.sha256}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void approveScan()}>Approve exact native scan</button></article>}
    {scanned?.artifact_id===a.artifact_id&&<article className="record"><h4>Actual native scan receipt</h4><p>{scanned.engine} · {scanned.status} · SHA-256 {scanned.sha256}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void saveScanned(a)}>Download exact scanned bytes</button></article>}</article>)}
    <h3>Owner-selected safe local transfer</h3><p>Choose a non-sensitive TXT up to 64 KiB. Native scan then exact multipart transfer to an ephemeral application-owned loopback receiver; no external site upload or arbitrary destination.</p><label>Exact selected TXT<input type="file" accept=".txt,text/plain" disabled={busy||stopped} onChange={e=>void selectOwned(e.target.files?.[0])}/></label>
    {selected&&<p>Selected: {selected.filename}</p>}<button className="btn secondary" disabled={busy||stopped||!selected} onClick={()=>void previewOwned()}>Review selected TXT transfer</button>
    {ownedPlan&&<article className="record"><p>{ownedPlan.filename}, {ownedPlan.size_bytes} bytes; SHA-256 {ownedPlan.sha256}</p><p>{ownedPlan.scope}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void approveOwned()}>Approve exact scan and transfer</button><button className="btn secondary" onClick={clear}>Discard</button></article>}
    {ownedReceipt&&<article className="record"><h4>Actual scoped transfer receipt</h4><p>{ownedReceipt.filename} · SHA-256 {ownedReceipt.sha256} · {ownedReceipt.scan.status}</p><p>Actual HTTP POST: {String(ownedReceipt.actual_http_post)}. Receiver closed: {String(ownedReceipt.receiver_closed)}. External upload: {String(ownedReceipt.external_upload)}.</p></article>}
    <h3>Owned synthetic upload fixture</h3><p>Transfers only the fixed built-in synthetic text to an ephemeral local receiver. No user files, downloaded public files, or external site upload.</p><button className="btn secondary" disabled={busy||stopped} onClick={()=>void proposeUpload()}>Preview synthetic upload</button>
    {uploadPlan&&<article className="record"><p>{uploadPlan.filename}, {uploadPlan.size_bytes} bytes; SHA-256 {uploadPlan.sha256}</p><p>{uploadPlan.scope}</p><button className="btn" disabled={busy||stopped} onClick={()=>void approveUpload()}>Approve synthetic upload</button><button className="btn secondary" onClick={clear}>Discard</button></article>}
    {uploadResult&&<article className="record"><h4>Verified synthetic upload receipt</h4><p>{uploadResult.filename}, {uploadResult.size_bytes} bytes; SHA-256 {uploadResult.sha256}</p><p>Actual local HTTP POST: {String(uploadResult.actual_http_post)}. Receiver closed: {String(uploadResult.receiver_closed)}.</p></article>}
  </section>;
}
