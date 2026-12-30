"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
type Workspace={id:string;branch:string};
type Spec={operation:string;left:number;right:number};
type Plan={workspace_id:string;spec:Spec;expected:number;current_git_diff:string;approved_diff:string;approval_token:string;steps:string[];interactive:boolean;approved_artifact_sha256:string|null;approved_artifact_diff:string|null};
type Acceptance={test:string;actual:number;expected:number;semantic_match:boolean};
type Result={workspace_id:string;workflow_id:string;spec:Spec;actual:number;expected:number;baseline:Acceptance|null;fixed:boolean;receipts:unknown[];commit_sha:string;branch:string;artifact_sha256:string;artifact_url:string;artifact_kind:string;interactive:boolean;visual_browser_verified:boolean};
type ReadmePlan={repository:string;destination:string;approval_token:string;authorization_note:string;approved_read_scope?:string[]};
type AuditResult={repository:string;operation:"audit";source:string;default_branch:string;commit_sha:string;git_tree_sha:string;root_entry_count:number;root_tree_signals:Record<string,boolean>;verified_subtrees:{path:string;git_tree_sha:string;entry_count:number}[];manifests:{path:string;source:string;size_bytes:number;git_blob_sha:string;sha256:string;signals:Record<string,boolean|number>}[];note:string};
type ReadmeResult={operation:"readme";repository:string;path:string;source:string;size_bytes:number;git_blob_sha:string;sha256:string;headings:string[];documentation_signals:{mentions_test:boolean;mentions_setup:boolean;mentions_license:boolean};note:string;authorization:string};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
const explain=(e:unknown)=>e instanceof Error?e.message:"Local operation failed";

export function PromptCodingPanel({token,request,stopped}:Props){
  const [prompt,setPrompt]=useState("create calculator that adds 2 and 3; expected 5");
  const [workspace,setWorkspace]=useState(""),[records,setRecords]=useState<Workspace[]>([]);
  const [interactive,setInteractive]=useState(false),[previewHtml,setPreviewHtml]=useState("");
  const [plan,setPlan]=useState<Plan|null>(null),[result,setResult]=useState<Result|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState("");
  const generation=useRef(0);
  const clear=()=>{generation.current++;setPlan(null);};
  useEffect(()=>{generation.current++;setPlan(null);setResult(null);setPreviewHtml("")},[token]);
  useEffect(()=>{if(stopped){generation.current++;setPlan(null)}},[stopped]);
  const run=async(fn:(g:number)=>Promise<void>)=>{const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(explain(e))}finally{setBusy(false)}};
  const refresh=async()=>{const r=await request<{workspaces:Workspace[]}>("/api/coding-workbench/workspaces",token);setRecords(r.workspaces)};
  const proposal=()=>run(async g=>{setPlan(null);setPreviewHtml("");const p=await request<Plan>("/api/coding-workbench/workflows/preview",token,post({prompt,interactive,...(workspace?{workspace_id:workspace}:{})}));if(g===generation.current)setPlan(p)});
  const approve=()=>run(async g=>{if(!plan)return;const exact=plan;setPlan(null);const r=await request<Result>("/api/coding-workbench/workflows/approve",token,post({approval_token:exact.approval_token}));if(g===generation.current){setResult(r);setWorkspace(r.workspace_id);await refresh()}});
  const download=(render=false)=>run(async g=>{if(!result||!/^\/api\/coding-workbench\/workflows\/[a-f0-9]{32}\/artifact$/.test(result.artifact_url))return;
    const raw=await fetch(result.artifact_url,{headers:{Authorization:"Bearer "+token},cache:"no-store",credentials:"same-origin",redirect:"error"});
    if(!raw.ok)throw new Error("Verified artifact download failed");const bytes=await raw.arrayBuffer();
    if(bytes.byteLength>65536)throw new Error("Artifact exceeded safe size");
    const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))).map(x=>x.toString(16).padStart(2,"0")).join("");
    if(digest!==result.artifact_sha256)throw new Error("Artifact digest mismatch");
    if(render){if(g===generation.current&&result.interactive&&result.visual_browser_verified)setPreviewHtml(new TextDecoder().decode(bytes));return;}
    const url=URL.createObjectURL(new Blob([bytes],{type:"text/html"}));const a=document.createElement("a");a.href=url;a.download=result.interactive?"verified-interactive-calculator.html":"verified-calculator.html";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  return <section className="panel"><h2>One-prompt generated calculator</h2><p>Only the bounded arithmetic calculator template. A real local test checks current behavior, fixes only the displayed generated diff if needed, retests and saves verified HTML, optionally with real Chromium-tested offline interaction. No generic software agent, arbitrary code, shell or external Git push.</p>
    {error&&<p className="notice error" role="alert">{error}</p>}
    <button className="btn secondary" disabled={busy||stopped} onClick={()=>void run(async()=>refresh())}>Refresh disposable workspaces</button>
    <label>Target<select value={workspace} disabled={busy} onChange={e=>{setWorkspace(e.target.value);clear()}}><option value="">New disposable calculator</option>{records.map(r=><option key={r.id} value={r.id}>{r.id.slice(0,12)} - {r.branch}</option>)}</select></label>
    <label>Supported prompt<textarea maxLength={180} value={prompt} disabled={busy} onChange={e=>{setPrompt(e.target.value);clear()}}/></label>
    <label><input type="checkbox" checked={interactive} disabled={busy||stopped} onChange={e=>{setInteractive(e.target.checked);clear()}}/> Generate interactive offline browser calculator (requires Chromium)</label>
    <button className="btn secondary" disabled={busy||stopped||!prompt.trim()} onClick={()=>void proposal()}>Preview exact workflow</button>
    {plan&&<article className="record"><h3>Review exact plan</h3><p>Expected output: {plan.expected}</p><ol>{plan.steps.map((s,i)=><li key={i}>{s}</li>)}</ol><h4>Proposed generated diff</h4><pre className="preview-output">{plan.approved_diff||"No declarative edit needed"}</pre>{plan.interactive&&<><h4>Exact approved HTML artifact (SHA-256 {plan.approved_artifact_sha256})</h4><pre className="preview-output">{plan.approved_artifact_diff}</pre></>}{plan.current_git_diff&&<><h4>Existing local diff</h4><pre className="preview-output">{plan.current_git_diff}</pre></>}<button className="btn" disabled={busy||stopped} onClick={()=>void approve()}>Approve exact workflow and local commit</button><button className="btn secondary" onClick={clear}>Discard plan</button></article>}
    {result&&<article className="record"><h3>Verified actual output: {result.actual}</h3><p>Expected: {result.expected}. {result.fixed?"Bounded generated fix applied and retested.":"No bounded fix needed."}</p>{result.baseline&&<p>Initial actual test: {result.baseline.test}, result {result.baseline.actual}, requested {result.baseline.expected}.</p>}<p>Local commit: {result.commit_sha} ({result.branch}).</p><p>{result.interactive&&result.visual_browser_verified?"Offline interactive calculator: actual Chromium-tested typed inputs and clicks.":"Static generated HTML output, not interactive or browser-render verified."}</p><button className="btn secondary" disabled={busy} onClick={()=>void download()}>Download SHA-verified HTML output</button>{result.interactive&&result.visual_browser_verified&&<button className="btn secondary" disabled={busy||stopped} onClick={()=>void download(true)}>Open isolated interactive preview</button>}{previewHtml&&result.interactive&&!stopped&&<iframe title="Verified offline calculator" sandbox="allow-scripts" srcDoc={previewHtml} style={{width:"100%",minHeight:240,border:"1px solid currentColor"}}/>}<pre className="preview-output">{JSON.stringify(result.receipts,null,2)}</pre></article>}
  </section>;
}

export function PublicReadmeAuditPanel({token,request,stopped}:Props){
  const [owner,setOwner]=useState(""),[repo,setRepo]=useState(""),[plan,setPlan]=useState<ReadmePlan|null>(null);
  const [operation,setOperation]=useState<"readme"|"audit">("audit"),[result,setResult]=useState<ReadmeResult|AuditResult|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
  const generation=useRef(0);
  const clear=()=>{generation.current++;setPlan(null)};
  useEffect(()=>{generation.current++;setPlan(null);setResult(null)},[token]);
  useEffect(()=>{if(stopped){generation.current++;setPlan(null)}},[stopped]);
  const target=()=>({grant_id:"public",owner:owner.trim(),repo:repo.trim(),operation});
  const run=async(fn:(g:number)=>Promise<void>)=>{const g=++generation.current;setBusy(true);setError("");try{await fn(g)}catch(e){if(g===generation.current)setError(explain(e))}finally{setBusy(false)}};
  const preview=()=>run(async g=>{setPlan(null);const p=await request<ReadmePlan>("/api/connectors/github/preview",token,post(target()));if(g===generation.current)setPlan(p)});
  const read=()=>run(async g=>{if(!plan)return;const exact=plan;setPlan(null);const r=await request<ReadmeResult|AuditResult>("/api/connectors/github/read",token,post({...target(),approval_token:exact.approval_token}));if(g===generation.current)setResult(r)});
  return <section className="panel"><h2>Public GitHub repository audit</h2><p>One exact public repository: README or verified default-branch root tree, exact web/local_agent trees and fixed manifests. No credentials, nested code scan, clone, link following, writes, pushes or PR creation. Structural signals do not prove tests or security.</p><label>Audit scope<select value={operation} disabled={busy} onChange={e=>{setOperation(e.target.value==="audit"?"audit":"readme");clear();setResult(null)}}><option value="audit">Root and web/local_agent trees + allowlisted manifests</option><option value="readme">README only</option></select></label>
    {error&&<p className="notice error" role="alert">{error}</p>}
    <label>GitHub owner<input maxLength={39} value={owner} disabled={busy} onChange={e=>{setOwner(e.target.value);clear()}}/></label>
    <label>Repository name<input maxLength={100} value={repo} disabled={busy} onChange={e=>{setRepo(e.target.value);clear()}}/></label>
    <button className="btn secondary" disabled={busy||stopped||!owner.trim()||!repo.trim()} onClick={()=>void preview()}>Preview exact public repository read</button>
    {plan&&<article className="record"><p>{plan.repository}</p><p>{plan.destination}</p><p>{plan.authorization_note}</p>{plan.approved_read_scope?.map(s=><p key={s}>{s}</p>)}<button className="btn" disabled={busy||stopped} onClick={()=>void read()}>Approve exact public repository read</button><button className="btn secondary" onClick={clear}>Discard read</button></article>}
    {result?.operation==="audit"&&<article className="record"><h3>{result.repository} / {result.default_branch}</h3><p>Commit: {result.commit_sha}</p><p>Verified root tree: {result.git_tree_sha} ({result.root_entry_count} entries)</p><pre className="preview-output">{JSON.stringify(result.root_tree_signals,null,2)}</pre>{result.verified_subtrees.map(t=><p key={t.path}>{t.path}: {t.entry_count} entries; tree SHA {t.git_tree_sha}</p>)}{result.manifests.map(m=><article key={m.path}><h4>{m.path}</h4><p>{m.size_bytes} bytes; SHA: {m.git_blob_sha}</p><pre className="preview-output">{JSON.stringify(m.signals,null,2)}</pre></article>)}<p>{result.note}</p></article>}{result?.operation==="readme"&&<article className="record"><h3>{result.repository} / {result.path}</h3><p>{result.size_bytes} bytes. Source: {result.source}</p><p>Git blob SHA: {result.git_blob_sha}</p><h4>Documentation headings</h4><ul>{result.headings.map((head,i)=><li key={i}>{head}</li>)}</ul><p>Documentation mentions tests: {String(result.documentation_signals.mentions_test)}; setup: {String(result.documentation_signals.mentions_setup)}; license: {String(result.documentation_signals.mentions_license)}.</p><p>{result.note}</p></article>}
  </section>;
}
