"use client";
import {useState} from "react";
export function WorkspaceMaintenancePanel(){
 const [status,setStatus]=useState("");
 const base='runtime\\python.exe -m local_agent.portable_review --data-dir "<EXACT-WORKSPACE-FOLDER>"';
 const commands=[
 {title:"Review and export encrypted workspace",cmd:base+' export "<NEW-BACKUP-FILE.paos>" --mode passphrase',note:"Verify exact source fingerprint and destination, approve export, then type a hidden passphrase. No account credentials, device authorization or imported mail."},
 {title:"Review and restore a backup into a new disposable folder",cmd:base+' import "<BACKUP-FILE.paos>" "<EXACT-SHA256>" --mode passphrase',note:"The data-dir must be the new unused destination. The restored workspace starts stopped, owner authorization rotates, and external accounts are not restored."},
 {title:"Preview old disabled memory",cmd:base+" retention disabled_memory 30",note:"Read-only preview on ordinary roots. Only disposable roots with fresh verified backup may apply exact reviewed record deletion."},
 {title:"Preview old dismissed notifications",cmd:base+" retention dismissed_notifications 30",note:"Unread, active, recent and claimed notifications remain. Other scopes, cached copies, history and previous backups are not securely erased."}
 ];
 return <section className="panel"><h2>Offline encrypted portability and retention</h2>
 <p>The live app never runs these destructive commands. Stop the agent and close its local server, then run the chosen command in the candidate's terminal. The owner sees an exact preview before any approval. No automatic age-based memory deletion is enabled.</p>
 <p>Replace placeholders manually with the exact local paths. The dashboard does not interpolate paths into a shell command.</p>
 {commands.map((item,i)=><article className="record" key={item.title}><h3>{item.title}</h3><p>{item.note}</p><pre className="preview-output">{item.cmd}</pre><button className="btn secondary" onClick={()=>void navigator.clipboard.writeText(item.cmd).then(()=>setStatus("Copied command "+(i+1)+"; review placeholders before running.")).catch(()=>setStatus("Clipboard unavailable; select and copy the displayed text."))}>Copy offline command</button></article>)}
 {status&&<p role="status">{status}</p>}</section>
}
