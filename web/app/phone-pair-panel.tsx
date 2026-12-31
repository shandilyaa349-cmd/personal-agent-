"use client";
import {useEffect,useState} from "react";
import QRCode from "qrcode";
import type {RequestFn} from "./workbench";
type BridgeStatus={enabled:boolean;active:boolean;endpoint:string|null;certificate_sha256:string|null;transport:string;requires_fresh_pairing:boolean};
type Device={device_id:string;label:string;fingerprint:string;scopes:string[];created_at:number;revoked:boolean};
type Offer={protocol:string;endpoint:string;certificate_sha256:string;offer_id:string;fingerprint:string;scopes:string[];expires_at:number;message:string};
type ScopeKind="chat.submit"|"session.read"|"job.read"|"notification.read"|"objective.read"|"artifact.read";
const post=(b:unknown)=>({method:"POST",body:JSON.stringify(b)});
const err=(e:unknown)=>e instanceof Error?e.message:"Private phone bridge request failed";
export function PhonePairPanel({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const [status,setStatus]=useState<BridgeStatus|null>(null),[devices,setDevices]=useState<Device[]>([]),[label,setLabel]=useState("My candidate phone"),[key,setKey]=useState(""),[fingerprint,setFingerprint]=useState(""),[verified,setVerified]=useState(false),[scopeKind,setScopeKind]=useState<ScopeKind>("session.read"),[scopeId,setScopeId]=useState(""),[scopes,setScopes]=useState(["status.read"]),[offer,setOffer]=useState<Offer|null>(null),[qr,setQr]=useState(""),[deleteId,setDeleteId]=useState(""),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[error,setError]=useState("");
 const [allowMemory,setAllowMemory]=useState(false),[memoryText,setMemoryText]=useState(""),[memoryConfirmed,setMemoryConfirmed]=useState(false);
 const refresh=async()=>{const s=await request<BridgeStatus>("/api/phone-owner/status",token);setStatus(s);if(!s.active){setDevices([]);setOffer(null);return}const d=await request<{devices:Device[]}>("/api/phone-owner/devices",token);setDevices(d.devices);setOffer(o=>o&&d.devices.some(x=>x.fingerprint===o.fingerprint&&!x.revoked)?null:o)};
 useEffect(()=>{void refresh().catch(e=>setError(err(e)))},[request,token]);
 useEffect(()=>{if(stopped){setOffer(null);setAllowMemory(false);setMemoryText("");setMemoryConfirmed(false)}},[stopped]);
 useEffect(()=>{let alive=true;setQr("");if(!offer)return;const data=JSON.stringify(offer);void QRCode.toDataURL(data,{errorCorrectionLevel:"M",margin:4,width:380}).then(v=>{if(alive)setQr(v)}).catch(()=>{if(alive)setError("Local QR renderer unavailable; exact JSON transfer remains available.")});const t=setTimeout(()=>setOffer(null),Math.max(0,offer.expires_at*1000-Date.now()));return()=>{alive=false;clearTimeout(t)}},[offer]);
 const action=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const addScope=()=>{if(!/^[0-9a-f]{32}$/.test(scopeId.trim())){setError("Enter the exact 32-hex ID of a session, task, activity event, objective or registered artifact.");return}const sid=scopeId.trim();const next=scopeKind==="chat.submit"?["chat.submit:"+sid,"session.read:"+sid,"chat_progress.read:"+sid]:[scopeKind+":"+sid];const merged=[...new Set([...scopes,...next])];if(merged.length+(allowMemory?1:0)>5){setError("Remove extra grants before adding the exact background chat bundle.");return}setScopes(merged);setScopeId("")};
 const prepare=()=>action(async()=>{
   if(stopped||!status?.active||!verified||!scopes.length)return;
   const pub=key.trim(),fp=fingerprint.trim().toLowerCase();
   if(!/^[A-Za-z0-9_-]{122}$/.test(pub)||!/^[a-f0-9]{64}$/.test(fp))throw new Error("Enter Android's canonical P-256 public key and independently verified fingerprint.");
   if(!window.crypto.subtle)throw new Error("Secure browser cryptography unavailable.");
   const data=Uint8Array.from(atob(pub.replaceAll("-","+").replaceAll("_","/")+"=="),c=>c.charCodeAt(0));
   if(data.length!==91)throw new Error("Unexpected Android public key encoding.");
   const digest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",data)),n=>n.toString(16).padStart(2,"0")).join("");
   if(digest!==fp)throw new Error("Device fingerprint mismatch. No offer created.");
   let effectiveScopes=[...scopes];
   if(allowMemory){
     if(!memoryConfirmed||!memoryText||memoryText.length>500||memoryText!==memoryText.trim()||/[\u0000-\u001f\u007f]/u.test(memoryText)||effectiveScopes.length>=5)throw new Error("Review the exact non-sensitive one-line memory and leave a grant slot.");
     const memoryDigest=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(memoryText))),n=>n.toString(16).padStart(2,"0")).join("");
     effectiveScopes.push("memory.submit:"+memoryDigest);
   }
   const result=await request<Offer>("/api/phone-owner/offers",token,post({label:label.trim(),public_key:pub,fingerprint:fp,scopes:effectiveScopes,confirm:true,...(allowMemory?{memory_text:memoryText}:{})}));
   if(JSON.stringify([...result.scopes].sort())!==JSON.stringify(effectiveScopes.sort()))throw new Error("Bridge returned different grant scopes; cancel and review.");
   if(result.endpoint!=="https://127.0.0.1:18787"||result.certificate_sha256!==status.certificate_sha256||result.fingerprint!==fp)throw new Error("Bridge offer identity changed. Cancel and refresh.");
   setOffer(result);setAllowMemory(false);setMemoryText("");setMemoryConfirmed(false);setNotice("Exact short-lived pairing offer created. Transfer only to the verified phone.");
 });
 const revoke=()=>action(async()=>{if(!deleteId)return;await request("/api/phone-owner/devices/"+encodeURIComponent(deleteId),token,{method:"DELETE"});setDeleteId("");await refresh();setNotice("Phone permission revoked. Existing credentials cannot authorize further reads or submissions.")});
 return <section className="panel"><div className="panel-title"><h2>Private Android phone pairing</h2><span className="tag">{status?.active?"TLS loopback active":"Bridge disabled"}</span></div>
 <p>Private USB-only candidate transport. Laptop listener is HTTPS on 127.0.0.1:18787 only. The Android app uses a non-exportable P-256 key and pins the certificate. It never receives your laptop owner token. Physical phone acceptance remains separate.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 <button className="btn secondary small" disabled={busy} onClick={()=>void action(refresh)}>Refresh phone bridge</button>
 {!status?.active&&<p className="fine">Start the separate candidate with the explicit --phone-bridge flag. First authorize a physical phone via USB ADB debugging; only then establish the private ADB reverse link. Never port-forward this service to a LAN or the public internet.</p>}
 {status?.active&&<article className="record"><strong>Verify laptop certificate on the phone</strong><p className="prewrap">Endpoint: {status.endpoint}</p><p className="prewrap">SHA-256 certificate pin: {status.certificate_sha256}</p><p className="fine">A bridge restart rotates the certificate and requires a new pairing.</p></article>}
 {devices.map(d=><article className="record" key={d.device_id}><strong>{d.label}</strong><p className="fine">{d.scopes.join(", ")} · {d.revoked?"Revoked":"Local grant"}</p><p className="fine">Fingerprint {d.fingerprint}</p>{!d.revoked&&<button className="btn subtle-danger small" disabled={busy} onClick={()=>setDeleteId(d.device_id)}>Revoke phone</button>}</article>)}
 {!devices.length&&<p className="fine">No devices enrolled via private TLS.</p>}
 <form className="profile-form" onSubmit={e=>{e.preventDefault();void prepare()}}>
 <label htmlFor="phone-label">Phone label</label><input id="phone-label" value={label} maxLength={80} onChange={e=>{setLabel(e.target.value);setOffer(null)}} disabled={busy||stopped||!status?.active}/>
 <label htmlFor="phone-public-key">Android public key (base64url SPKI)</label><textarea id="phone-public-key" value={key} maxLength={122} onChange={e=>{setKey(e.target.value);setVerified(false);setOffer(null)}} disabled={busy||stopped||!status?.active}/>
 <label htmlFor="phone-fingerprint">Independently checked Android key fingerprint (SHA-256)</label><input id="phone-fingerprint" value={fingerprint} maxLength={64} onChange={e=>{setFingerprint(e.target.value);setVerified(false);setOffer(null)}} disabled={busy||stopped||!status?.active}/>
 <label><input type="checkbox" checked={verified} onChange={e=>setVerified(e.target.checked)} disabled={busy||stopped||!status?.active}/> I verified this exact fingerprint on the phone, separately from the pasted key</label>
 <p>Exact scoped grants. Background chat authorizes submitting drafts to one session only, with read and progress access; no tools or external actions. Objective progress contains counts and status only; artifact metadata contains registered format and size only, not file contents or download permission. No owner token:</p><p>Granted: {scopes.join(", ")}</p>
 <label htmlFor="phone-scope-type">Add an exact read or background-chat scope</label><select id="phone-scope-type" value={scopeKind} onChange={e=>setScopeKind(e.target.value as ScopeKind)} disabled={busy||stopped||!status?.active}><option value="chat.submit">Background chat for one session (submit, read and progress)</option><option value="session.read">One session</option><option value="job.read">One task</option><option value="notification.read">One activity notification</option><option value="objective.read">One objective progress (counts only)</option><option value="artifact.read">One registered artifact (type and size only)</option></select>
 <label htmlFor="phone-scope-id">Exact resource ID (32 hex)</label><input id="phone-scope-id" value={scopeId} maxLength={32} onChange={e=>setScopeId(e.target.value)} disabled={busy||stopped||!status?.active}/><button type="button" className="btn secondary" disabled={busy||stopped||!scopeId.trim()||scopes.length+(allowMemory?1:0)>=5||!status?.active} onClick={addScope}>Add exact scope</button>
 {scopes.filter(s=>s!=="status.read").map(s=><button key={s} type="button" className="btn secondary small" disabled={busy||stopped} onClick={()=>{setScopes(scopes.filter(v=>v!==s));setOffer(null)}}>Remove {s}</button>)}
 <label><input type="checkbox" checked={allowMemory} disabled={busy||stopped||!!offer||!status?.active||(!allowMemory&&scopes.length>=5)} onChange={e=>{setAllowMemory(e.target.checked);setMemoryConfirmed(false);if(!e.target.checked)setMemoryText("");}}/> Optional: authorize one exact encrypted memory task from this phone</label>
 {allowMemory&&<><label htmlFor="phone-memory-text">Exact owner-approved memory text (single line, max 500 characters)</label><input id="phone-memory-text" value={memoryText} maxLength={500} disabled={busy||stopped||!!offer||!status?.active} onChange={e=>{setMemoryText(e.target.value);setMemoryConfirmed(false)}}/><p className="fine">The phone must independently enter this exact text; only its SHA-256 digest is in the pairing offer. One local encrypted memory write and own-task status receipt; no general commands or external actions.</p><label><input type="checkbox" checked={memoryConfirmed} disabled={busy||stopped||!!offer||!memoryText.trim()} onChange={e=>setMemoryConfirmed(e.target.checked)}/> I approve this exact literal memory text for one laptop write.</label></>}
 <button className="btn primary" disabled={busy||stopped||!status?.active||!verified||!!offer||!key.trim()||!fingerprint.trim()||!label.trim()||(allowMemory&&(!memoryConfirmed||!memoryText||scopes.length>=5))}>Authorize exact phone offer</button></form>
 {offer&&<article className="record"><h3>Local pairing QR — one-time offer</h3>{qr&&<img src={qr} alt="Locally generated private phone pairing QR" style={{maxWidth:"100%",width:380,height:"auto"}}/>}<p>Expires at {new Date(offer.expires_at*1000).toLocaleTimeString()}. Verify this laptop pin independently on the phone. QR generated locally without an external service. Use the candidate app's local image import or exact JSON paste fallback.</p><pre className="result">{JSON.stringify(offer)}</pre><button className="btn secondary" disabled={busy} onClick={()=>void action(async()=>{await request("/api/phone-owner/offers/"+encodeURIComponent(offer.offer_id),token,{method:"DELETE"});setOffer(null);setNotice("Pairing offer cancelled.")})}>Cancel phone offer</button></article>}
 {deleteId&&<article className="record"><h3>Revoke this phone grant?</h3><button className="btn secondary" onClick={()=>setDeleteId("")}>Keep grant</button><button className="btn danger" disabled={busy} onClick={()=>void revoke()}>Confirm phone revocation</button></article>}
 </section>
}
