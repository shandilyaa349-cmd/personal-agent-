"use client";
import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type Device={device_id:string;scopes:string[];created_at:string;revoked:boolean};
type Grant={grant_id:string;connector:string;scopes:string[];created_at:string;status:string};
type Alert={id:string;kind:string;created_at:string;message:string};
type SecurityStatus={owner_auth:{mode:string;separate_browser_sessions:boolean;session_limit:number;browser_sessions:{session_id:string;created_at:string;expires_in_seconds:number}[];window_seconds:number;rejected_request_limit:number;valid_owner_blocked_by_invalid_attempts:boolean;successful_requests_this_process:number;failed_attempts_current_window:number;invalid_token_current_window:number;invalid_origin_current_window:number;throttled_current_window:number;alert_persistence_errors_this_process:number;last_success_at:string|null;seconds_remaining:number},recent_alerts:Alert[],loopback_devices:Device[],private_phone:{active:boolean;inventory_available:boolean;devices:Device[]},connector_grants:{available:boolean;grants:Grant[];inventory_error?:string},scope_note:string};

export function SecurityMonitorPanel({token,request}:{token:string;request:RequestFn}){
 const [report,setReport]=useState<SecurityStatus|null>(null);
 const [error,setError]=useState(""); const [refreshing,setRefreshing]=useState(false);
 const [refreshCount,setRefreshCount]=useState(0);
 const [pendingRevoke,setPendingRevoke]=useState<string|null>(null);const [revokeBusy,setRevokeBusy]=useState(false);
 const revoke=async()=>{if(!pendingRevoke||revokeBusy)return;setRevokeBusy(true);setError("");try{await request(`/api/security/sessions/${encodeURIComponent(pendingRevoke)}`,token,{method:"DELETE"});setPendingRevoke(null);setRefreshCount(n=>n+1)}catch{setError("Session revocation failed. The master owner credential or that exact session is required.")}finally{setRevokeBusy(false)}};
 useEffect(()=>{
   let active=true;setRefreshing(true);setError("");
   void request<SecurityStatus>("/api/security/status",token).then(value=>{if(active)setReport(value)}).catch(()=>{if(active){setReport(null);setError("Local security inventory unavailable. Retry the owner connection.")}}).finally(()=>{if(active)setRefreshing(false)});
   return ()=>{active=false};
 },[token,request,refreshCount]);
 const devices=(rows:Device[])=>rows.map(d=><article className="record" key={d.device_id}><h3>Device {d.device_id.slice(0,8)}</h3><p>{d.revoked?"Revoked":"Grant present"} Â· {d.scopes.join(", ")}</p></article>);
 return <section className="panel" aria-label="Local security monitor"><div className="panel-title"><div><span className="eyebrow">OWNER SECURITY</span><h2>Authentication &amp; grant inventory</h2></div><button className="btn secondary small" disabled={refreshing} onClick={()=>setRefreshCount(n=>n+1)}>{refreshing?"Refreshingâ€¦":"Refresh security"}</button></div>
  <p className="fine">Redacted local authentication observations and optional individually revocable browser sessions. Master bearer requests are still supported; they are not separate browser sessions.</p>
  {error&&<p role="alert">{error}</p>}{!report&&!error&&<p role="status">Reading security statusâ€¦</p>}
  {report&&<><dl className="diagnostics"><dt>Auth mode</dt><dd>Master local bearer + optional ephemeral sessions</dd><dt>Rejected requests (current window)</dt><dd>{report.owner_auth.failed_attempts_current_window}</dd><dt>Rate-limited requests</dt><dd>{report.owner_auth.throttled_current_window}</dd><dt>Window limit</dt><dd>{report.owner_auth.rejected_request_limit} rejections / {report.owner_auth.window_seconds}s</dd><dt>Valid owner access</dt><dd>Unaffected by invalid-attempt throttling</dd><dt>Authenticated requests (process)</dt><dd>{report.owner_auth.successful_requests_this_process}</dd></dl>
  {report.owner_auth.alert_persistence_errors_this_process>0&&<p role="alert">Security alert persistence errors were observed: {report.owner_auth.alert_persistence_errors_this_process}. Rejected requests remain denied.</p>}
  <h3>Ephemeral owner browser sessions</h3>{report.owner_auth.browser_sessions.length?report.owner_auth.browser_sessions.map(session=><article className="record" key={session.session_id}><h3>Session {session.session_id.slice(0,8)}</h3><p>Expires in {session.expires_in_seconds} seconds (at last refresh)</p><button className="btn secondary small" disabled={revokeBusy} onClick={()=>setPendingRevoke(session.session_id)}>Review revocation</button>{pendingRevoke===session.session_id&&<><p className="fine">Revoke exact session {session.session_id}? New requests from that credential will be rejected. In-flight actions are not recalled.</p><div className="settings-actions"><button className="btn secondary" disabled={revokeBusy} onClick={()=>setPendingRevoke(null)}>Cancel</button><button className="btn danger" disabled={revokeBusy} onClick={()=>void revoke()}>Confirm session revocation</button></div></>}</article>):<p>No ephemeral sessions currently issued.</p>}
  <p className="fine">The master owner credential can revoke any session; a browser session credential can revoke only itself. Sessions expire and disappear when the local service stops.</p>
  <h3>Recent authentication alerts</h3>{report.recent_alerts.length?report.recent_alerts.map(e=><article className="event" key={e.id}><span className="event-dot"/><div><span className="eyebrow">{e.kind}</span><p>{e.message}</p><small>{e.created_at}</small></div></article>):<p>No stored owner authentication alerts.</p>}
  <h3>Loopback device grants</h3>{report.loopback_devices.length?devices(report.loopback_devices):<p>No enrolled loopback device grants.</p>}
  <h3>Private phone grants</h3>{report.private_phone.inventory_available?(report.private_phone.devices.length?devices(report.private_phone.devices):<p>No enrolled private phone grants.</p>):<p>Private phone transport inactive; its inventory is unavailable.</p>}
  <h3>Connector grants</h3>{!report.connector_grants.available?<p>Local credential vault unavailable.</p>:report.connector_grants.grants.length?report.connector_grants.grants.map(g=><article className="record" key={g.grant_id}><h3>{g.connector}: {g.grant_id.slice(0,8)}</h3><p>{g.status} Â· {g.scopes.join(", ")}</p></article>):<p>No local credential grants.</p>}
  <p className="fine">Use the existing device and connector controls below to explicitly revoke a grant. Security counters reset on server restart; stored alerts remain in the owner activity history.</p></>}
 </section>;
}
