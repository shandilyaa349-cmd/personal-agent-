"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";
type Props={token:string;request:RequestFn;stopped:boolean;workspaceId:string};
type Plan={workspace_id:string;base_commit_sha:string;head_commit_sha:string;head_ref:string;diff:string;diff_sha256:string;approval_token:string;destination:string;expires_seconds:number};
type Result={workspace_id:string;actual_git_push:boolean;external_push:boolean;destination_removed:boolean;remote_ref_sha:string;head_commit_sha:string;diff_sha256:string;pull_request_prepared:boolean;pull_request_submitted:boolean;test:{verified:boolean;actual:number;expected:number}};
const prefix="/api/coding-workbench/review/";
const post=(v:unknown):RequestInit=>({method:"POST",body:JSON.stringify(v)});
export function GitReviewPanel({token,request,stopped,workspaceId}:Props){
 const [plan,setPlan]=useState<Plan|null>(null),[result,setResult]=useState<Result|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState("");
 const generation=useRef(0),alive=useRef(false);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;generation.current++}},[]);
 useEffect(()=>{generation.current++;setPlan(null);setResult(null)},[workspaceId,token,stopped]);
 const run=async(f:(n:number)=>Promise<void>)=>{if(busy||stopped)return;const n=++generation.current;setBusy(true);setError("");try{await f(n)}catch(e){if(alive.current&&n===generation.current)setError(e instanceof Error?e.message:"Local Git review failed")}finally{if(alive.current)setBusy(false)}};
 const preview=()=>void run(async n=>{setPlan(null);setResult(null);const p=await request<Plan>(prefix+"preview",token,post({workspace_id:workspaceId}));if(n===generation.current)setPlan(p)});
 const approve=()=>void run(async n=>{if(!plan)return;const exact=plan;setPlan(null);const r=await request<Result>(prefix+"approve",token,post({approval_token:exact.approval_token,confirm:true}));if(n===generation.current){if(r.workspace_id!==exact.workspace_id||r.remote_ref_sha!==exact.head_commit_sha||r.diff_sha256!==exact.diff_sha256||!r.actual_git_push||!r.destination_removed||r.external_push)throw new Error("Exact local Git receipt mismatch");setResult(r)}});
 return <article className="record"><h3>Local review branch publication</h3><p>Use the generated workbench to create the fixed review branch, edit, test and commit a change. Review the exact base/head and proposed diff. The approved action pushes the tested exact commit to a new disposable app-owned bare Git remote, verifies its ref and bytes, then removes it. No GitHub/remote account writes.</p>
 <button className="btn secondary" disabled={busy||stopped||!workspaceId} onClick={preview}>Preview exact local Git review</button>
 {plan&&<section className="record"><p>Base {plan.base_commit_sha}</p><p>Head {plan.head_commit_sha}</p><p>{plan.head_ref} · {plan.destination}</p><pre className="preview-output">{plan.diff}</pre><p>Review SHA-256 {plan.diff_sha256}; expires in {plan.expires_seconds}s.</p><button className="btn primary" disabled={busy||stopped} onClick={approve}>Approve local Git review publication</button><button className="btn secondary" disabled={busy} onClick={()=>{generation.current++;setPlan(null)}}>Discard</button></section>}
 {result&&<section className="record"><h4>Actual local Git receipt</h4><p>Verified remote ref {result.remote_ref_sha} · actual isolated test {result.test.actual}/{result.test.expected}</p><p>Actual Git push: {String(result.actual_git_push)}. Local destination removed: {String(result.destination_removed)}. External push: {String(result.external_push)}.</p><p>Review prepared: {String(result.pull_request_prepared)}. External pull request submitted: {String(result.pull_request_submitted)}.</p></section>}
 {error&&<p role="alert" className="notice error">{error}</p>}</article>
}
