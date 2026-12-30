"use client";
import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type Report={sampled_at_utc:string;runtime:{os:string;release:string;logical_cpu_visible:number|null;architecture:string;python_version:string};memory:{total_bytes:number|null;available_bytes:number|null;source:string};workspace_volume:{total_bytes:number|null;used_bytes:number|null;free_bytes:number|null};workspace:{bytes_counted:number;regular_files_counted:number;complete:boolean;entry_limit:number;skipped_or_unsafe_entries:number};enforced_quota:null;configured_limits:Record<string,number>;note:string};
const format=(n:number|null)=>n===null?"Unavailable":n>=1024**3?(n/1024**3).toFixed(2)+" GiB":(n/1024**2).toFixed(2)+" MiB";

export function ResourcePanel({token,request}:{token:string;request:RequestFn}){
 const [report,setReport]=useState<Report|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 const refresh=async()=>{setBusy(true);setError("");try{setReport(await request<Report>("/api/resources",token))}catch(e){setError(e instanceof Error?e.message:"Resource sample unavailable")}finally{setBusy(false)}};
 useEffect(()=>{void refresh()},[token,request]);
 return <section className="panel"><div className="panel-title"><h2>Local resources</h2><button className="btn secondary small" onClick={()=>void refresh()} disabled={busy}>Refresh resource sample</button></div>
 {error&&<div role="alert" className="notice error">{error}</div>}
 {!report&&<p>{busy?"Sampling local counters…":"No sample available."}</p>}
 {report&&<><dl className="diagnostics"><dt>Operating system</dt><dd>{report.runtime.os} {report.runtime.release} · {report.runtime.architecture}</dd><dt>Visible logical CPUs</dt><dd>{report.runtime.logical_cpu_visible??"Unavailable"}</dd><dt>Visible memory</dt><dd>{format(report.memory.available_bytes)} available / {format(report.memory.total_bytes)} total</dd><dt>Mounted workspace volume</dt><dd>{format(report.workspace_volume.free_bytes)} free / {format(report.workspace_volume.total_bytes)} total</dd><dt>Private data size</dt><dd>{format(report.workspace.bytes_counted)} ({report.workspace.regular_files_counted} files){report.workspace.complete?"":" · Partial bounded scan"}</dd><dt>Agent storage quota</dt><dd>Not enforced or published</dd><dt>Sampled</dt><dd>{new Date(report.sampled_at_utc).toLocaleString()}</dd></dl>
 <details><summary>Configured application limits</summary><dl className="diagnostics">{Object.entries(report.configured_limits).map(([k,v])=><div key={k}><dt>{k.replaceAll("_"," ")}</dt><dd>{v.toLocaleString()}</dd></div>)}</dl></details><p className="fine">{report.note}</p></>}
 </section>
}
