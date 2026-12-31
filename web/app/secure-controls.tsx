"use client";

import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";
import {WorkspaceMaintenancePanel} from "./workspace-maintenance-panel";

type Grant={grant_id:string;connector:string;scopes:string[];status:string};
type VaultInfo={available:boolean;grants:Grant[];provisioning:string};
type RepoPreview={repository:string;grant_id:string;destination:string;approval_token:string;expires_seconds:number;operation_scope?:string};
type RepoResult={repository:string;private:boolean;archived:boolean;default_branch:string;source:string;status:string;authorization:string};
type Device={device_id:string;label:string;fingerprint:string;scopes:string[];revoked:boolean};
type Offer={offer_id:string;fingerprint:string;expires_at:number;message:string;scopes:string[]};
type WorkResult={repository:string;operation:string;source:string;items:{number:number;title:string;state:string;url:string;updated_at:string|null}[];note:string};
type Props={token:string;request:RequestFn;stopped:boolean};
const message=(e:unknown)=>e instanceof Error?e.message:"Local request failed";

export function SecureControls({token,request,stopped}:Props) {
 const [vault,setVault]=useState<VaultInfo|null>(null);
 const [devices,setDevices]=useState<Device[]>([]);
 const [grant,setGrant]=useState("");const [owner,setOwner]=useState("");const [repo,setRepo]=useState("");
 const [operation,setOperation]=useState("metadata");const [work,setWork]=useState<WorkResult|null>(null);
 const [preview,setPreview]=useState<RepoPreview|null>(null);const [result,setResult]=useState<RepoResult|null>(null);
 const [label,setLabel]=useState("");const [publicKey,setPublicKey]=useState("");const [fingerprint,setFingerprint]=useState("");
 const [offer,setOffer]=useState<Offer|null>(null);const [pendingRevoke,setPendingRevoke]=useState<{id:string;kind:"grant"|"device"}|null>(null);
 const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [notice,setNotice]=useState("");
 const refresh=async()=>{
   const [v,d]=await Promise.all([request<VaultInfo>("/api/connectors/vault",token),request<{devices:Device[]}>("/api/pairing/devices",token)]);
   setVault(v);setDevices(d.devices);setOffer(current=>current&&d.devices.some(device=>device.fingerprint===current.fingerprint&&!device.revoked)?null:current);setGrant(current=>current==="public"||v.grants.some(g=>g.grant_id===current)?current:"");
 };
 useEffect(()=>{void refresh().catch(e=>setError(message(e)))},[token,request]); // owner session only
 useEffect(()=>{if(stopped){setPreview(null);setOffer(null)}},[stopped]);
 useEffect(()=>{if(!offer)return;const id=setTimeout(()=>setOffer(null),Math.max(0,offer.expires_at*1000-Date.now()));return()=>clearTimeout(id)},[offer]);
 const action=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(message(e))}finally{setBusy(false)}};
 const createPreview=()=>action(async()=>{
   if(stopped||!grant)return;
   setPreview(null);setResult(null);setWork(null);
   setPreview(await request<RepoPreview>("/api/connectors/github/preview",token,{method:"POST",body:JSON.stringify({grant_id:grant,owner:owner.trim(),repo:repo.trim(),operation})}));
 });
 const read=()=>action(async()=>{
   if(stopped||!preview)return;
   const exact=preview;setPreview(null);
   const [o,r]=exact.repository.split("/");
   const payload={grant_id:exact.grant_id,owner:o,repo:r,operation:exact.operation_scope??"metadata",approval_token:exact.approval_token};
   if(payload.operation==="metadata")setResult(await request<RepoResult>("/api/connectors/github/read",token,{method:"POST",body:JSON.stringify(payload)}));
   else setWork(await request<WorkResult>("/api/connectors/github/read",token,{method:"POST",body:JSON.stringify(payload)}));
 });
 const createOffer=()=>action(async()=>{
   if(stopped||!label.trim()||!publicKey.trim())return;
   const key=publicKey.trim();
   if(!/^[A-Za-z0-9_-]{43}$/.test(key)||!/^[a-fA-F0-9]{64}$/.test(fingerprint.trim()))throw new Error("A valid public key and independently verified 64-character fingerprint are required.");
   const raw=Uint8Array.from(atob(key.replaceAll("-","+").replaceAll("_","/")+"="),c=>c.charCodeAt(0));
   if(raw.length!==32||!window.crypto.subtle)throw new Error("Secure browser cryptography unavailable.");
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",raw)),n=>n.toString(16).padStart(2,"0")).join("");
   if(digest!==fingerprint.trim().toLowerCase())throw new Error("Fingerprint does not match the device public key. No offer created.");
   setOffer(await request<Offer>("/api/pairing/offers",token,{method:"POST",body:JSON.stringify({label:label.trim(),public_key:key,scopes:["status.read"]})}));
   setNotice("Local status-only offer created. No device enrolled yet.");
 });
 const revoke=()=>action(async()=>{
   if(!pendingRevoke)return;const p=pendingRevoke;
   await request(p.kind==="grant"?"/api/connectors/vault/"+encodeURIComponent(p.id)+"/revoke":"/api/pairing/devices/"+encodeURIComponent(p.id),token,{method:p.kind==="grant"?"POST":"DELETE"});
   setPendingRevoke(null);setPreview(null);setResult(null);await refresh();setNotice("Local permission revoked.");
 });
 return <><section className="panel"><div className="panel-title"><h2>Credential vault</h2><span className="tag">{vault?.available?"Windows protected":"Unavailable / not checked"}</span></div>
 <p>Credentials are stored separately from chat by Windows DPAPI. Add a repository-scoped GitHub credential only through the local interactive vault CLI. This dashboard never accepts a password or API token. No live account is implied by a local grant.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 <button className="btn secondary small" disabled={busy} onClick={()=>void action(refresh)}>Refresh local grants and devices</button>
 {vault?.grants.map(g=><article className="record" key={g.grant_id}><strong>{g.connector} · {g.scopes.join(", ")}</strong><p className="fine">Grant {g.grant_id.slice(-8)} · {g.status}</p><button className="btn subtle-danger small" disabled={busy} onClick={()=>setPendingRevoke({id:g.grant_id,kind:"grant"})}>Revoke grant</button></article>)}
 {!vault?.grants.length&&<p className="fine">No local credential grants provisioned.</p>}
 <form className="profile-form" onSubmit={e=>{e.preventDefault();void createPreview()}}>
 <label htmlFor="vault-grant">Exact GitHub read grant</label><select id="vault-grant" value={grant} onChange={e=>{setGrant(e.target.value);setOperation("metadata");setPreview(null);setResult(null);setWork(null)}} disabled={busy||stopped}><option value="">Choose read scope</option><option value="public">Public repository metadata (no credential)</option>{(vault?.grants??[]).filter(g=>g.connector==="github"&&g.scopes.includes("github.read")).map(g=><option key={g.grant_id} value={g.grant_id}>GitHub · {g.grant_id.slice(-8)}</option>)}</select>
 {grant==="public"&&<><label htmlFor="vault-operation">Public repository read type</label><select id="vault-operation" value={operation} disabled={busy||stopped} onChange={e=>{setOperation(e.target.value);setPreview(null);setResult(null);setWork(null)}}><option value="metadata">Repository metadata</option><option value="issues">Recent public issues</option><option value="pulls">Recent public pull requests</option></select></>}
 <label htmlFor="vault-owner">Repository owner</label><input id="vault-owner" value={owner} maxLength={39} onChange={e=>{setOwner(e.target.value);setPreview(null);setResult(null);setWork(null)}} disabled={busy||stopped}/>
 <label htmlFor="vault-repo">Repository name</label><input id="vault-repo" value={repo} maxLength={100} onChange={e=>{setRepo(e.target.value);setPreview(null);setResult(null);setWork(null)}} disabled={busy||stopped}/>
 <button className="btn secondary" disabled={busy||stopped||!grant||!owner.trim()||!repo.trim()}>{operation==="metadata"?"Preview exact metadata read":"Preview exact public work read"}</button></form>
 {preview&&<article className="record"><h3>Approve one read-only request</h3><p>{preview.destination}</p><p>Expires in {preview.expires_seconds} seconds. Only this exact read, no file, message or write permission.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void read()}>{preview.operation_scope==="metadata"||!preview.operation_scope?"Approve GitHub metadata read":"Approve public GitHub work read"}</button></article>}
 {result&&<article className="record"><h3>{result.repository}</h3><p>Default branch: {result.default_branch} · {result.private?"Private":"Public"} · {result.archived?"Archived":"Active"}</p><p className="fine">Fetched read-only from {result.source}. {result.authorization==="public_no_credential"?"No credential was sent.":"Vault grant used."} Untrusted external metadata.</p></article>}
 {work&&<article className="record"><h3>Public {work.operation==="issues"?"issues":"pull requests"}: {work.repository}</h3><p className="fine">{work.note}</p>{work.items.length===0?<p>No matching records in this bounded page.</p>:work.items.map(item=><article key={item.number} className="record"><strong>#{item.number} {item.title}</strong><p>{item.state} · {item.updated_at??"Date unavailable"}</p><p className="fine">{item.url}</p></article>)}<p className="fine">Read-only, untrusted external content. {work.source}</p></article>}
 </section><section className="panel"><div className="panel-title"><h2>Local device permissions</h2><span className="tag">Loopback only</span></div>
 <p>No phone connection or private tunnel is enabled. This is an owner-side status-only pairing foundation. Use a separately verified device public key; never paste a private key or share the owner access token.</p>
 {devices.map(d=><article className="record" key={d.device_id}><strong>{d.label}</strong><p className="fine">{d.scopes.join(", ")} · {d.revoked?"Revoked":"Enrolled locally"}</p>{!d.revoked&&<button className="btn subtle-danger small" disabled={busy} onClick={()=>setPendingRevoke({id:d.device_id,kind:"device"})}>Revoke device access</button>}</article>)}
 {!devices.length&&<p className="fine">No devices enrolled.</p>}
 <form className="profile-form" onSubmit={e=>{e.preventDefault();void createOffer()}}>
 <label htmlFor="device-label">Device label</label><input id="device-label" value={label} maxLength={80} disabled={busy||stopped||!!offer} onChange={e=>setLabel(e.target.value)}/>
 <label htmlFor="device-key">Device public key (base64url)</label><input id="device-key" value={publicKey} maxLength={43} disabled={busy||stopped||!!offer} onChange={e=>setPublicKey(e.target.value)}/>
 <label htmlFor="device-fingerprint">Fingerprint independently checked on device (SHA-256 hex)</label><input id="device-fingerprint" value={fingerprint} maxLength={64} disabled={busy||stopped||!!offer} onChange={e=>setFingerprint(e.target.value)}/>
 <p>Grant: status.read only. No conversation, file, task, connector or terminal access.</p>
 <button className="btn secondary" disabled={busy||stopped||!!offer||!label.trim()||!publicKey.trim()||!fingerprint.trim()}>Verify fingerprint and create local offer</button></form>
 {offer&&<article className="record"><h3>One-time local offer</h3><p>Expires at {new Date(offer.expires_at*1000).toLocaleTimeString()}. Use only the trusted local channel documented for a secure client. No phone transport is available in this build.</p><pre className="result">{JSON.stringify(offer,null,2)}</pre><button className="btn secondary" disabled={busy} onClick={()=>void action(async()=>{await request("/api/pairing/offers/"+encodeURIComponent(offer.offer_id),token,{method:"DELETE"});setOffer(null);setNotice("Pairing offer cancelled.")})}>Cancel offer</button></article>}
 </section><WorkspaceMaintenancePanel/>{pendingRevoke&&<div className="modal-wrap"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="confirm-local-revoke"><h2 id="confirm-local-revoke">Revoke local permission?</h2><p>This prevents future authorized reads. It cannot recall already dispatched or received data.</p><div className="settings-actions"><button className="btn secondary" onClick={()=>setPendingRevoke(null)}>Keep permission</button><button className="btn danger" disabled={busy} onClick={()=>void revoke()}>Confirm revocation</button></div></section></div>}</>
}
