"use client";
import {useEffect,useState} from "react";
import type {RequestFn} from "./workbench";

type Item={kind:"Loopback device"|"Private phone"|"Credential grant"|"Skill"|"Reviewed connector"|"Reviewed MCP connector"|"Generated tool",id:string,version?:string,scope:string[],active:boolean};
type Device={device_id:string;scopes:string[];revoked:boolean};
type Grant={grant_id:string;connector:string;scopes:string[]};
type Skill={skill_id:string;version:string;enabled:boolean;steps:string[]};
type ManifestRow={id:string;enabled:boolean;manifest:{target?:string;operation?:string;operations?:{id:string}[]}};
type McpRow={id:string;enabled:boolean;digest:string;state_revision:number;scope:string;record_ids:string[];tools:{name:string}[]};
type Overview= {loopback_devices:Device[];private_phone:{inventory_available:boolean;devices:Device[]};connector_grants:{available:boolean;grants:Grant[]}};
type Descriptor={scope:string;payload_sha256:string;canonical_payload_bytes:number;expires_at:string;expires_in_seconds:number;one_use:boolean};
type SkillReview={approval_id:string;expires_in:number;target:{skill_id:string;version:string;digest:string;previous:boolean;enabled:boolean;state_revision:number};review_descriptor:Descriptor};
type McpReview={approval_id:string;expires_in:number;exact:{id:string;digest:string;state_revision:number;enabled:boolean;operation:string;tool_names:string[];record_ids:string[];scope:string};review_descriptor:Descriptor};
type Pending={item:Item;deadline:number;skill?:SkillReview;mcp?:McpReview};

export function PermissionRevocationPanel({token,request}:{token:string;request:RequestFn}){
 const [items,setItems]=useState<Item[]>([]),[notice,setNotice]=useState<string[]>([]),[pending,setPending]=useState<Pending|null>(null),[busy,setBusy]=useState(false),[message,setMessage]=useState(""),[refreshCount,setRefreshCount]=useState(0);
 useEffect(()=>{
  let active=true;setBusy(true);setPending(null);
  void Promise.allSettled([
   request<Overview>("/api/security/status",token),
   request<{skills:Skill[]}>("/api/custom-skills",token),
   request<{connectors:ManifestRow[]}>("/api/connector-builder",token),
   request<{tools:ManifestRow[]}>("/api/generated-tools",token),
   request<{connectors:McpRow[]}>("/api/mcp-connectors",token)
  ]).then(([security,skills,connectors,tools,mcp])=>{
   if(!active)return;
   const rows:Item[]=[], errors:string[]=[];
   if(security.status==="fulfilled"){
    const s=security.value;
    s.loopback_devices.forEach(d=>rows.push({kind:"Loopback device",id:d.device_id,scope:d.scopes,active:!d.revoked}));
    if(s.private_phone.inventory_available)s.private_phone.devices.forEach(d=>rows.push({kind:"Private phone",id:d.device_id,scope:d.scopes,active:!d.revoked}));else errors.push("Private phone inventory unavailable while transport is inactive.");
    if(s.connector_grants.available)s.connector_grants.grants.forEach(g=>rows.push({kind:"Credential grant",id:g.grant_id,scope:[g.connector,...g.scopes],active:true}));else errors.push("Credential vault inventory unavailable.");
   }else errors.push("Device and credential inventory unavailable.");
   if(skills.status==="fulfilled")skills.value.skills.forEach(s=>rows.push({kind:"Skill",id:s.skill_id,version:s.version,scope:s.steps,active:s.enabled}));else errors.push("Skill inventory unavailable.");
   if(connectors.status==="fulfilled")connectors.value.connectors.forEach(r=>rows.push({kind:"Reviewed connector",id:r.id,scope:[r.manifest.target??"",...(r.manifest.operations??[]).map(o=>o.id)],active:r.enabled}));else errors.push("Reviewed connector inventory unavailable.");
   if(tools.status==="fulfilled")tools.value.tools.forEach(r=>rows.push({kind:"Generated tool",id:r.id,scope:[r.manifest.operation??""],active:r.enabled}));else errors.push("Generated tool inventory unavailable.");
   if(mcp.status==="fulfilled")mcp.value.connectors.forEach(r=>rows.push({kind:"Reviewed MCP connector",id:r.id,scope:[r.scope,...r.tools.map(o=>o.name),"Record IDs: "+r.record_ids.join(", ")],active:r.enabled}));else errors.push("Reviewed MCP connector inventory unavailable.");
   setItems(rows);setNotice(errors);
  }).finally(()=>{if(active)setBusy(false)});
  return ()=>{active=false};
 },[request,token,refreshCount]);
 const review=async(item:Item)=>{
  if(busy||!item.active)return;setBusy(true);setMessage("");setPending(null);
  try{
   const skill=item.kind==="Skill"?await request<SkillReview>("/api/custom-skills/"+encodeURIComponent(item.id)+"/"+encodeURIComponent(item.version??"")+"/state/review",token,{method:"POST",body:JSON.stringify({enabled:false})}):undefined;
   const mcp=item.kind==="Reviewed MCP connector"?await request<McpReview>("/api/mcp-connectors/"+encodeURIComponent(item.id)+"/disable/preview",token,{method:"POST"}):undefined;
   if(mcp&&(!mcp.exact.enabled||mcp.exact.id!==item.id||mcp.exact.operation!=="disable"))throw new Error("MCP target changed");
   setPending({item,skill,mcp,deadline:performance.now()+Math.min(60,skill?.expires_in??mcp?.expires_in??60)*1000});
  }catch{setMessage("Unable to review permission revocation. Refresh and try again.")}
  finally{setBusy(false)}
 };
 const execute=async()=>{
  if(busy||!pending)return;
  if(performance.now()>=pending.deadline){setPending(null);setMessage("Review expired. Review the exact permission again.");return}
  const {item,skill,mcp}=pending;setBusy(true);setMessage("");
  const id=encodeURIComponent(item.id);
  try{
   let actual:boolean;
   if(item.kind==="Loopback device"||item.kind==="Private phone"){
    const path=item.kind==="Loopback device"?"/api/pairing/devices/":"/api/phone-owner/devices/";
    actual=(await request<{revoked:boolean}>(path+id,token,{method:"DELETE"})).revoked===true;
   }else if(item.kind==="Credential grant"){
    actual=(await request<{revoked:boolean}>("/api/connectors/vault/"+id+"/revoke",token,{method:"POST"})).revoked===true;
   }else if(item.kind==="Skill"){
    if(!skill)throw new Error("Missing server review");
    const result=await request<{enabled:boolean;changed:boolean}>("/api/custom-skills/"+id+"/"+encodeURIComponent(item.version??"")+"/state/apply",token,{method:"POST",body:JSON.stringify({enabled:false,approval_id:skill.approval_id,confirm:true})});
    actual=result.enabled===false;
   }else if(item.kind==="Reviewed MCP connector"){
    if(!mcp)throw new Error("Missing server MCP review");
    const result=await request<{enabled:boolean;state_revision:number}>("/api/mcp-connectors/"+id+"/disable/reviewed",token,{method:"POST",body:JSON.stringify({approval_id:mcp.approval_id,confirm:true})});
    actual=result.enabled===false&&result.state_revision===mcp.exact.state_revision+1;
   }else{
    const path=item.kind==="Reviewed connector"?"/api/connector-builder/":"/api/generated-tools/";
    actual=(await request<{enabled:boolean}>(path+id+"/disable",token,{method:"POST",body:JSON.stringify({confirm:true})})).enabled===false;
   }
   setMessage(actual?"Confirmed by local service: permission revoked or disabled.":"The local service did not confirm revocation. Check refreshed inventory.");
  }catch{setMessage("Revocation was not confirmed. Refresh and review again.")}
  finally{setPending(null);setBusy(false);setRefreshCount(n=>n+1)}
 };
 return <section className="record" aria-label="Permission controls">
  <h3>Permission controls</h3><p className="fine">Inventory and revocation of existing grants only. No unrestricted standing authorization exists. Skills and tools still require separate action approval. Revocation prevents future use of the selected grant; it does not undo completed actions or invalidate a provider token outside this app.</p>
  <button className="btn secondary small" disabled={busy} onClick={()=>setRefreshCount(n=>n+1)}>Refresh permissions</button>
  {notice.map(n=><p className="fine" key={n}>{n}</p>)}
  {!busy&&!items.length&&<p>No permission records available.</p>}
  {items.map(item=><article className="record" key={item.kind+"-"+item.id+"-"+(item.version??"")}><h4>{item.kind}: {item.id}{item.version?" @ "+item.version:""}</h4><p>{item.active?"Enabled":"Revoked or disabled"} | {item.scope.join(", ")||"No scope details"}</p>
    {item.active&&<button className="btn secondary small" disabled={busy} onClick={()=>void review(item)}>Review permission revocation</button>}
  </article>)}
  {pending&&<article className="record"><h4>Review exact revocation</h4><dl className="diagnostics"><dt>Target</dt><dd>{pending.item.kind}: {pending.item.id}{pending.item.version?" @ "+pending.item.version:""}</dd><dt>Scope</dt><dd>{pending.item.scope.join(", ")}</dd><dt>Action</dt><dd>Disable or revoke access only; no external write.</dd><dt>Expiry</dt><dd>Confirm within 60 seconds{pending.skill||pending.mcp?" (server approval also expires)":" (local review window)"}</dd>
   {pending.skill&&<><dt>Reviewed revision</dt><dd>{pending.skill.target.state_revision}</dd><dt>Payload SHA-256</dt><dd>{pending.skill.review_descriptor.payload_sha256}</dd></>}
   {pending.mcp&&<><dt>Reviewed revision</dt><dd>{pending.mcp.exact.state_revision}</dd><dt>Manifest SHA-256</dt><dd>{pending.mcp.exact.digest}</dd><dt>Reviewed scope</dt><dd>{pending.mcp.exact.scope}</dd><dt>Reviewed tools</dt><dd>{pending.mcp.exact.tool_names.join(", ")}</dd><dt>Reviewed record IDs</dt><dd>{pending.mcp.exact.record_ids.join(", ")}</dd><dt>Payload SHA-256</dt><dd>{pending.mcp.review_descriptor.payload_sha256}</dd></>}
  </dl><div className="settings-actions"><button className="btn secondary" disabled={busy} onClick={()=>setPending(null)}>Cancel</button><button className="btn danger" disabled={busy} onClick={()=>void execute()}>Confirm exact permission revocation</button></div></article>}
  {message&&<p role="status">{message}</p>}
 </section>
}
