"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Props={token:string;request:RequestFn;stopped:boolean};
const err=(e:unknown)=>e instanceof Error?e.message:"Local operation unavailable";
const post=(body:unknown)=>({method:"POST",body:JSON.stringify(body)});
const fmt=(s:number|null)=>s===null?"—":new Date(s*1000).toLocaleString();

type Job={id:string;role:string;enabled:boolean;next_due:number;interval_seconds:number|null;max_runs:number;payload:unknown;runs:{id:string;state:string;occurrence:number;scheduled_at:number;finished_at:number|null;result:unknown}[]};
export function SpecialistPanel({token,request,stopped}:Props){
 const [jobs,setJobs]=useState<Job[]>([]),[role,setRole]=useState("checklist_builder"),[items,setItems]=useState(""),[artifact,setArtifact]=useState(""),[delay,setDelay]=useState(0),[interval,setIntervalSec]=useState(0),[runs,setRuns]=useState(1),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[cancelId,setCancelId]=useState("");
 const key=useRef<string>("");
 const refresh=async()=>setJobs((await request<{jobs:Job[]}>("/api/specialists/jobs",token)).jobs);
 useEffect(()=>{let live=true;const update=()=>request<{jobs:Job[]}>("/api/specialists/jobs",token).then(v=>{if(live)setJobs(v.jobs)}).catch(e=>{if(live)setError(err(e))});void update();const timer=setInterval(()=>void update(),3000);return()=>{live=false;clearInterval(timer)}},[request,token]);
 const submit=async()=>{if(stopped||busy)return;setBusy(true);setError("");setNotice("");try{if(!key.current)key.current=crypto.randomUUID();const payload=role==="checklist_builder"?{items:items.split("\n").map(v=>v.trim()).filter(Boolean)}:{artifact_id:artifact.trim()};await request("/api/specialists/jobs",token,post({role,...payload,delay_seconds:delay,interval_seconds:interval||null,max_runs:interval?runs:1,idempotency_key:key.current}));key.current="";setNotice("Local job saved. Its run history reports actual completion.");await refresh()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const cancel=async()=>{if(!cancelId)return;setBusy(true);setError("");try{await request("/api/specialists/jobs/"+encodeURIComponent(cancelId)+"/cancel",token,post({}));setNotice("Future occurrences disabled. Any running lease was invalidated.");setCancelId("");await refresh()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const valid=role==="checklist_builder"?items.trim().length>0&&items.split("\n").filter(v=>v.trim()).length<=20:/^[0-9a-f]{32}$/.test(artifact.trim());
 return <section className="panel"><div className="panel-title"><h2>Local specialist workers</h2><span className="tag">2 bounded workers</span></div><p>Two independent deterministic workers handle only a supplied checklist or an exact app-generated artifact integrity check. Neither executes checklist items, accesses external accounts or invokes an unrestricted model tool.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 <form className="profile-form" onSubmit={e=>{e.preventDefault();void submit()}}>
 <label htmlFor="specialist-role">Specialist task</label><select id="specialist-role" value={role} onChange={e=>{setRole(e.target.value);key.current=""}} disabled={busy||stopped}><option value="checklist_builder">Checklist builder</option><option value="artifact_verifier">Verify generated artifact integrity</option></select>
 {role==="checklist_builder"?<><label htmlFor="specialist-items">Checklist items (one per line)</label><textarea id="specialist-items" value={items} onChange={e=>{setItems(e.target.value);key.current=""}} maxLength={4000} disabled={busy||stopped}/></>:<><label htmlFor="specialist-artifact">Exact generated artifact ID</label><input id="specialist-artifact" value={artifact} onChange={e=>{setArtifact(e.target.value);key.current=""}} maxLength={32} disabled={busy||stopped}/></>}
 <label htmlFor="specialist-delay">Delay in seconds (0–86400)</label><input id="specialist-delay" type="number" min={0} max={86400} value={delay} onChange={e=>{setDelay(Number(e.target.value));key.current=""}} disabled={busy||stopped}/>
 <label htmlFor="specialist-interval">Repeat seconds (0 for one run; otherwise 60–86400)</label><input id="specialist-interval" type="number" min={0} max={86400} value={interval} onChange={e=>{setIntervalSec(Number(e.target.value));key.current=""}} disabled={busy||stopped}/>
 {!!interval&&<><label htmlFor="specialist-runs">Maximum occurrences (1–10)</label><input id="specialist-runs" type="number" min={1} max={10} value={runs} onChange={e=>{setRuns(Number(e.target.value));key.current=""}} disabled={busy||stopped}/></>}
 <button className="btn primary" disabled={busy||stopped||!valid||delay<0||delay>86400||(interval!==0&&(interval<60||interval>86400))||runs<1||runs>10}>Schedule local specialist job</button></form>
 {jobs.map(j=><article className="record" key={j.id}><div className="record-head"><strong>{j.role.replaceAll("_"," ")}</strong><span className="chip">{j.enabled?"Enabled":"Finished / disabled"}</span></div><p>Next due: {fmt(j.next_due)} · {j.runs.length} / {j.max_runs} occurrences</p>{j.runs.map(r=><div className="workflow-step" key={r.id}><span className="chip">{r.state}</span><p>Occurrence {r.occurrence} · {fmt(r.finished_at??r.scheduled_at)}</p>{r.result!=null&&<pre className="result">{JSON.stringify(r.result,null,2)}</pre>}</div>)}{j.enabled&&<button className="btn secondary small" disabled={busy} onClick={()=>setCancelId(j.id)}>Cancel specialist job</button>}</article>)}
 {!jobs.length&&<p className="fine">No specialist jobs yet.</p>}{cancelId&&<article className="record"><h3>Cancel all future occurrences?</h3><button className="btn secondary" onClick={()=>setCancelId("")}>Keep job</button><button className="btn danger" disabled={busy} onClick={()=>void cancel()}>Confirm specialist cancellation</button></article>}</section>
}

type FixtureApproval={approval_token:string;action:"form"|"download";tab_id:string;expires_seconds:number;method:string;url:string;synthetic_value:string|null;filename:string|null;size:number|null;sha256:string|null;executed:false};
type FixtureDownload={filename:string;mime_type:string;size:number;sha256:string;content_base64:string};
type BrowserSnapshot={session_id:string;mode?:string;title:string;heading:string;field_value:string|null;owner_leased:boolean;screenshot_png_base64:string;lease_token?:string;redirect_blocked?:boolean;active_tab_id:string;active_url:string;tabs:{id:string;url:string;title:string}[];form_receipt?:string|null;approval?:FixtureApproval;verified_download?:FixtureDownload};
export function BrowserLivePanel({token,request,stopped}:Props){
 const [session,setSession]=useState<BrowserSnapshot|null>(null),[lease,setLease]=useState(""),[sample,setSample]=useState("Synthetic fixture text"),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const [approval,setApproval]=useState<FixtureApproval|null>(null),[download,setDownload]=useState<FixtureDownload|null>(null);
 const current=useRef<string>(""),alive=useRef(false),generation=useRef(0);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;++generation.current;const id=current.current;if(id)void request("/api/browser-lab/session/"+encodeURIComponent(id),token,{method:"DELETE"}).catch(()=>{});current.current=""}},[token,request]);
 useEffect(()=>{if(stopped){++generation.current;setSession(null);setLease("");setApproval(null);setDownload(null);if(current.current)setNotice("Browser actions revoked by STOP; verify native shutdown.")}},[stopped]);
 const perform=async(fn:(version:number)=>Promise<void>)=>{if(busy)return;const version=generation.current;setBusy(true);setError("");setNotice("");try{await fn(version)}catch(e){if(alive.current&&version===generation.current)setError(err(e))}finally{if(alive.current)setBusy(false)}};
 const accept=(v:BrowserSnapshot,version:number)=>{if(!alive.current||version!==generation.current){void request("/api/browser-lab/session/"+encodeURIComponent(v.session_id),token,{method:"DELETE"}).catch(()=>{});return false}setSession(v);current.current=v.session_id;if(v.lease_token)setLease(v.lease_token);if(!v.owner_leased)setLease("");setApproval(v.approval??null);if(v.verified_download)setDownload(v.verified_download);return true};
 const start=()=>perform(async version=>{if(stopped)return;setDownload(null);accept(await request<BrowserSnapshot>("/api/browser-lab/session/start",token,post({})),version)});
 const endpoint=()=>"/api/browser-lab/session/"+encodeURIComponent(current.current);
 const [lifecycle,setLifecycle]=useState("unknown");
 useEffect(()=>{
   if(busy)return;
   let cancelled=false, polling=false;
   const check=async()=>{if(polling)return;polling=true;const version=generation.current;try{
     const status=await request<{session_id:string|null;state:string;closed:boolean;closing:boolean;expires_seconds:number}>("/api/browser-lab/session/status",token);
     if(cancelled||version!==generation.current)return;
     setLifecycle(status.state);
     if(status.session_id&&status.state!=="closed"&&status.state!=="none"&&!current.current){
       current.current=status.session_id;setNotice("An owned session is still recorded. Close it before starting again.");
     }
     if(status.session_id===current.current&&status.closed&&current.current){
       ++generation.current;current.current="";setSession(null);setLease("");setApproval(null);setDownload(null);setNotice("Controlled fixture closed.");
     }else if(status.session_id===current.current&&["closing","cleanup_unconfirmed"].includes(status.state)){
       setSession(null);setLease("");setApproval(null);setDownload(null);
       if(status.state==="cleanup_unconfirmed")setNotice("Actions revoked; shutdown could not be verified. Restart local service before reopening.");
     }else if(status.state==="none"&&current.current){
       ++generation.current;current.current="";setSession(null);setLease("");setApproval(null);setDownload(null);setNotice("Previous session receipt unavailable after service restart; no active session recorded.");
     }
   }catch{if(!cancelled&&version===generation.current)setLifecycle("unknown")}finally{polling=false}};
   void check();const timer=window.setInterval(()=>void check(),1500);return()=>{cancelled=true;window.clearInterval(timer)};
 },[busy,token,request]);

 const action=(a:string,tabId?:string,approvalToken?:string)=>perform(async version=>{if(stopped||!current.current)return;
   if(!a.startsWith("preview_")&&a!=="inspect")setApproval(null);
   if(a==="approve_download")setDownload(null);
   const body={action:a,...(a==="fill"?{text:sample}:{}),...(tabId?{tab_id:tabId}:{}),...(approvalToken?{approval_token:approvalToken}:{}),...(lease?{lease_token:lease}:{})};
   const data=await request<BrowserSnapshot>(endpoint()+(lease?"/owner-action":"/action"),token,post(body));if(!accept(data,version))return;
   if(a==="try_forbidden_redirect")setNotice(data.redirect_blocked?"Forbidden redirect was blocked by the controlled browser network boundary.":"No verified redirect block reported.");
   if(a==="approve_form")setNotice(data.form_receipt?"Synthetic form receipt verified. No external form was submitted.":"No verified receipt.");
   if(a==="approve_download")setNotice(data.verified_download?"Chromium downloaded and verified the fixed synthetic report. Save it only if needed.":"No verified download.");
 });
 const takeover=()=>perform(async version=>{if(stopped||!current.current)return;if(accept(await request<BrowserSnapshot>(endpoint()+"/takeover",token,post({})),version))setNotice("Owner lease active; automation actions are denied.")});
 const giveBack=()=>perform(async version=>{if(!lease||!current.current)return;if(accept(await request<BrowserSnapshot>(endpoint()+"/return",token,post({lease_token:lease})),version)){setLease("");setNotice("Owner lease returned. New fixture actions need explicit owner request.")}});
 const close=()=>perform(async version=>{
   if(!current.current)return;
   const id=current.current, path=endpoint();
   // The backend immediately revokes every action. Do not report closed
   // until the owned native browser worker has actually terminated.
   let result=await request<{closed:boolean;closing:boolean;session_id:string;state:string}>(path,token,{method:"DELETE"});
   if(result.session_id!==id)throw new Error("Unexpected browser close receipt.");
   if(version!==generation.current)return;
   setSession(null);setLease("");setApproval(null);setDownload(null);
   const deadline=Date.now()+15000;
   while(result.closing&&!result.closed&&Date.now()<deadline&&alive.current&&version===generation.current){
     setNotice("Browser actions revoked; waiting for owned browser shutdown.");
     await new Promise(resolve=>setTimeout(resolve,250));
     if(!alive.current||version!==generation.current)return;
     result=await request<{closed:boolean;closing:boolean;session_id:string;state:string}>(path,token,{method:"DELETE"});
     if(result.session_id!==id)throw new Error("Unexpected browser close receipt.");
   }
   if(!alive.current||version!==generation.current)return;
   setLifecycle(result.state);if(result.closed){current.current="";setNotice("Controlled fixture closed.")}
   else setNotice(result.state==="cleanup_unconfirmed"?"Browser actions revoked; shutdown unconfirmed. Restart local service.":"Browser actions revoked; shutdown pending. Retry close before reopening.");
 });
 const save=async()=>{
   if(!download||stopped)return;setError("");
   try{
     if(download.filename!=="synthetic-browser-report.txt"||download.mime_type!=="text/plain"||download.size>4096)throw new Error("Unexpected fixture download.");
     const bytes=Uint8Array.from(atob(download.content_base64),c=>c.charCodeAt(0));
     const hash=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),b=>b.toString(16).padStart(2,"0")).join("");
     if(bytes.length!==download.size||hash!==download.sha256)throw new Error("Fixture download integrity check failed.");
     const href=URL.createObjectURL(new Blob([bytes],{type:"text/plain"}));const link=document.createElement("a");link.href=href;link.download=download.filename;link.click();setTimeout(()=>URL.revokeObjectURL(href),500);
   }catch(e){setError(err(e))}
 };
 const png=session?.screenshot_png_base64;
 const atHome=session?.active_url==="https://fixture.personal-agent.invalid/";
 return <section className="panel"><div className="panel-title"><h2>Live controlled browser</h2><span className="tag">{lease?"Owner takeover":session?"Fixture active":current.current?(lifecycle==="cleanup_unconfirmed"?"Cleanup unconfirmed":"Shutdown pending"):stopped?"Stopped":lifecycle==="unknown"?"Status unavailable":"Closed"}</span></div><p>Actual isolated Chromium rendering of up to three owned synthetic tabs. The deny-only proxy and exact route allowlist block outside navigation. Form and download previews require separate one-time approval; no real external form, website login, arbitrary URL, account or filesystem access.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 {!session&&(current.current?<button className="btn danger" disabled={busy} onClick={()=>void close()}>Retry close</button>:<button className="btn primary" disabled={busy||stopped} onClick={()=>void start()}>Open live fixture</button>)}
 {session&&<><div className="settings-actions" aria-label="Owned browser tabs">{(session.tabs??[]).map((tab,i)=><button className={tab.id===session.active_tab_id?"btn primary small":"btn secondary small"} key={tab.id} disabled={busy||stopped||tab.id===session.active_tab_id} onClick={()=>void action("switch_tab",tab.id)}>Tab {i+1}: {tab.title}</button>)}<button className="btn secondary small" disabled={busy||stopped||session.tabs.length>=3} onClick={()=>void action("new_tab")}>New owned tab</button><button className="btn secondary small" disabled={busy||stopped||session.tabs.length<=1} onClick={()=>void action("close_tab",session.active_tab_id)}>Close active tab</button></div>
 <div className="record"><h3>{session.title}</h3><p>{session.heading} · {session.mode??"Controlled local fixture"}</p><p className="fine prewrap">{session.active_url}</p><p className="fine">Field value: {session.field_value}</p>{session.form_receipt&&<p className="fine">Synthetic receipt: {session.form_receipt}</p>}{png&&png.length<=2500000&&/^[A-Za-z0-9+/=]+$/.test(png)&&<img alt="Actual controlled browser viewport" src={"data:image/png;base64,"+png} style={{maxWidth:"100%",height:"auto",borderRadius:8}}/>}</div>
 <label htmlFor="live-fixture-sample">Fixture sample text</label><input id="live-fixture-sample" maxLength={120} value={sample} onChange={e=>{setSample(e.target.value);setApproval(null)}} disabled={busy||stopped||!atHome}/>
 <div className="settings-actions"><button className="btn secondary" disabled={busy||stopped||!atHome} onClick={()=>void action("fill")}>{lease?"Owner fill":"Approved fixture fill"}</button><button className="btn secondary" disabled={busy||stopped||!atHome} onClick={()=>void action("click_demo")}>{lease?"Owner click":"Approved fixture click"}</button><button className="btn secondary" disabled={busy||stopped||session.active_url!=="https://fixture.personal-agent.invalid/clicked"} onClick={()=>void action("back")}>Back to fixture home</button><button className="btn secondary" disabled={busy||stopped} onClick={()=>void action("inspect")}>Inspect viewport</button><button className="btn secondary" disabled={busy||stopped} onClick={()=>void action("reset")}>Reset owned fixture</button><button className="btn secondary" disabled={busy||stopped} onClick={()=>void action("try_forbidden_redirect")}>Test blocked redirect</button></div>
 <div className="settings-actions"><button className="btn secondary" disabled={busy||stopped||!atHome||!session.field_value?.trim()} onClick={()=>void action("preview_form")}>Preview live synthetic form</button><button className="btn secondary" disabled={busy||stopped||!atHome} onClick={()=>void action("preview_download")}>Preview fixture download</button></div>
 {approval&&<article className="record"><h3>Exact fixture action approval</h3><p>{approval.method} {approval.url}</p>{approval.action==="form"?<pre className="result">{approval.synthetic_value}</pre>:<p>{approval.filename} · {approval.size} bytes · SHA-256 {approval.sha256}</p>}<p>Owned tab only. Expires in {approval.expires_seconds} seconds. No action performed yet.</p><button className="btn primary" disabled={busy||stopped||approval.tab_id!==session.active_tab_id} onClick={()=>void action(approval.action==="form"?"approve_form":"approve_download",undefined,approval.approval_token)}>{approval.action==="form"?"Confirm live synthetic submission":"Confirm synthetic download"}</button></article>}
 {download&&<article className="record"><h3>Verified synthetic download</h3><p>{download.filename} · {download.size} bytes</p><p className="fine prewrap">SHA-256 {download.sha256}</p><button className="btn secondary" disabled={busy||stopped} onClick={()=>void save()}>Save verified synthetic report</button></article>}
 <div className="settings-actions">{lease?<button className="btn primary" disabled={busy||stopped} onClick={()=>void giveBack()}>Return browser lease</button>:<button className="btn primary" disabled={busy||stopped} onClick={()=>void takeover()}>Take exclusive browser control</button>}<button className="btn danger" disabled={busy} onClick={()=>void close()}>Close fixture</button></div></>}
 </section>
}

type Tool={name:string;description:string;inputSchema:unknown};type McpPreview={tool:{name:string;arguments:Record<string,string>};approval_id:string;expires_in:number};
type Manifest={schema_version:1;skill_id:string;version:string;title:string;description:string;steps:string[]};
type SkillReview={manifest:Manifest;digest:string;approval_id:string;expires_in:number;permissions:unknown};
type InstalledSkill=Manifest&{digest:string;enabled:boolean;test_count:number;last_test_at:string|null};
type SkillStateReview={target:{skill_id:string;version:string;digest:string;previous:boolean;enabled:boolean;state_revision:number};approval_id:string;expires_in:number};
export function McpSkillPanel({token,request,stopped,onPlan}:Props&{onPlan:(steps:string[])=>void}){
 const [tools,setTools]=useState<Tool[]>([]),[selection,setSelection]=useState("workspace_fixture_list"),[fixture,setFixture]=useState("sample-note"),[preview,setPreview]=useState<McpPreview|null>(null),[result,setResult]=useState<unknown>(null),[skills,setSkills]=useState<InstalledSkill[]>([]),[skillId,setSkillId]=useState("review-notes"),[version,setVersion]=useState("1.0.0"),[title,setTitle]=useState("Review notes"),[desc,setDesc]=useState("Create a reviewed local note"),[step,setStep]=useState("note"),[stepTwo,setStepTwo]=useState(""),[stepThree,setStepThree]=useState(""),[stateReview,setStateReview]=useState<SkillStateReview|null>(null),[review,setReview]=useState<SkillReview|null>(null),[selectedSkill,setSelectedSkill]=useState(""),[inputTitle,setInputTitle]=useState(""),[inputBody,setInputBody]=useState(""),[steps,setSteps]=useState<string[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const loadSkills=async()=>setSkills((await request<{skills:InstalledSkill[]}>("/api/custom-skills",token)).skills);
 useEffect(()=>{void loadSkills().catch(e=>setError(err(e)))},[token,request]);
 useEffect(()=>{if(stopped){setPreview(null);setReview(null);setStateReview(null);setSteps([])}},[stopped]);
 const run=async(fn:()=>Promise<void>)=>{if(stopped||busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const discover=()=>run(async()=>{const r=await request<{tools:Tool[]}>("/api/mcp/discover",token);setTools(r.tools);setNotice("Actual bundled local MCP stdio discovery completed.")});
 const prepare=()=>run(async()=>{setResult(null);setPreview(await request<McpPreview>("/api/mcp/preview",token,post({name:selection,arguments:selection==="workspace_fixture_read"?{fixture_id:fixture}:{}})))});
 const approved=()=>run(async()=>{if(!preview)return;const exact=preview;setPreview(null);const r=await request<{result:unknown}>("/api/mcp/call",token,post({...exact.tool,approval_id:exact.approval_id,confirm:true}));setResult(r.result)});
 const reviewSkill=()=>run(async()=>{setReview(await request<SkillReview>("/api/custom-skills/review",token,post({schema_version:1,skill_id:skillId,version,title,description:desc,steps:[step,stepTwo,stepThree].filter(Boolean)})))});
 const installSkill=()=>run(async()=>{if(!review)return;const exact=review;setReview(null);await request("/api/custom-skills/import",token,post({manifest:exact.manifest,approval_id:exact.approval_id,confirm:true}));setNotice("Reviewed declarative skill version installed; no workflow executed.");await loadSkills()});
 const activeSkill=skills.find(s=>s.skill_id+"@"+s.version===selectedSkill&&s.enabled);
 const skillPath=(id:string,v:string)=>"/api/custom-skills/"+encodeURIComponent(id)+"/"+encodeURIComponent(v);
 const instantiate=(test=false)=>run(async()=>{if(!activeSkill)return;const r=await request<{steps:{text:string}[];tested:boolean;test_count:number}>(skillPath(activeSkill.skill_id,activeSkill.version)+(test?"/test":"/preview"),token,post({title:inputTitle,body:inputBody}));setSteps(r.steps.map(x=>x.text));if(test){setNotice("Dry-run parser test passed; no workflow executed. Test count: "+r.test_count);await loadSkills()}});
 const prepareState=(skill:InstalledSkill)=>run(async()=>{setSteps([]);setStateReview(await request<SkillStateReview>(skillPath(skill.skill_id,skill.version)+"/state/review",token,post({enabled:!skill.enabled})))});
 const applyState=()=>run(async()=>{if(!stateReview)return;const exact=stateReview;setStateReview(null);setSteps([]);await request(skillPath(exact.target.skill_id,exact.target.version)+"/state/apply",token,post({enabled:exact.target.enabled,approval_id:exact.approval_id,confirm:true}));setNotice(exact.target.enabled?"Exact skill version enabled.":"Exact skill version disabled; existing independent workflows are unchanged.");await loadSkills()});
 const prepareUpgrade=(skill:InstalledSkill)=>{setSkillId(skill.skill_id);const parts=skill.version.split(".").map(Number);setVersion(parts[2]<999?parts[0]+"."+parts[1]+"."+(parts[2]+1):parts[0]+"."+(parts[1]+1)+".0");setTitle(skill.title);setDesc(skill.description);setStep(skill.steps[0]);setStepTwo(skill.steps[1]??"");setStepThree(skill.steps[2]??"");setReview(null);setNotice("Edit and review a new immutable version. Prior versions remain unchanged.")};
 const stepOptions=<><option value="note">Note</option><option value="document">Document</option><option value="email_draft">Unsent email draft</option><option value="review_reminder">Local reminder</option></>;
 return <><section className="panel"><div className="panel-title"><h2>Local MCP connector</h2><span className="tag">Reviewed synthetic fixture only</span></div><p>This is a real fixed bundled MCP stdio protocol server. It exposes only reviewed read-only sample fixture tools. No arbitrary executables, user filesystem, network server registration or credentials.</p>{error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 <button className="btn secondary" disabled={busy||stopped} onClick={()=>void discover()}>Discover local MCP tools</button>
 {tools.length>0&&<><label htmlFor="mcp-tool">MCP tool</label><select id="mcp-tool" value={selection} onChange={e=>{setSelection(e.target.value);setPreview(null);setResult(null)}} disabled={busy||stopped}>{tools.map(t=><option value={t.name} key={t.name}>{t.name}</option>)}</select>{selection==="workspace_fixture_read"&&<><label htmlFor="mcp-fixture">Exact fixture ID</label><select id="mcp-fixture" value={fixture} onChange={e=>{setFixture(e.target.value);setPreview(null)}}><option value="sample-note">Sample note</option><option value="sample-checklist">Sample checklist</option></select></>}<button className="btn secondary" disabled={busy||stopped} onClick={()=>void prepare()}>Preview exact MCP call</button></>}
 {preview&&<article className="record"><h3>Exact tool approval</h3><pre className="result">{JSON.stringify(preview.tool,null,2)}</pre><p>Expires in {preview.expires_in} seconds.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void approved()}>Approve local MCP call</button></article>}
 {result!=null&&<article className="record"><h3>Actual MCP fixture result</h3><pre className="result">{JSON.stringify(result,null,2)}</pre></article>}</section>
 <section className="panel"><div className="panel-title"><h2>Reviewed custom skills</h2><span className="tag">Declarative only</span></div><p>Import a versioned manifest consisting of allowed local workflow steps. No executable code, hidden instructions, external permission or automatic execution.</p>
 <form className="profile-form" onSubmit={e=>{e.preventDefault();void reviewSkill()}}><label htmlFor="custom-id">Skill ID</label><input id="custom-id" value={skillId} maxLength={60} onChange={e=>{setSkillId(e.target.value);setReview(null)}}/><label htmlFor="custom-version">Version</label><input id="custom-version" value={version} onChange={e=>{setVersion(e.target.value);setReview(null)}}/><label htmlFor="custom-title">Title</label><input id="custom-title" value={title} onChange={e=>{setTitle(e.target.value);setReview(null)}}/><label htmlFor="custom-desc">Description</label><textarea id="custom-desc" value={desc} onChange={e=>{setDesc(e.target.value);setReview(null)}}/><label htmlFor="custom-step">Allowed step</label><select id="custom-step" value={step} onChange={e=>{setStep(e.target.value);setReview(null)}}>{stepOptions}</select><label htmlFor="custom-step-two">Optional second step</label><select id="custom-step-two" value={stepTwo} onChange={e=>{setStepTwo(e.target.value);setReview(null)}}><option value="">None</option>{stepOptions}</select><label htmlFor="custom-step-three">Optional third step</label><select id="custom-step-three" value={stepThree} onChange={e=>{setStepThree(e.target.value);setReview(null)}}><option value="">None</option>{stepOptions}</select><button className="btn secondary" disabled={busy||stopped}>Review skill manifest</button></form>
 {review&&<article className="record"><h3>Review this exact version</h3><pre className="result">{JSON.stringify(review.manifest,null,2)}</pre><p className="fine">Digest: {review.digest}</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void installSkill()}>Approve reviewed skill import</button></article>}
 {skills.map(skill=><article key={skill.skill_id+"@"+skill.version} className="record"><div className="record-head"><strong>{skill.title} / {skill.version}</strong><span className="chip">{skill.enabled?"Enabled":"Disabled"}</span></div><p className="fine">{skill.test_count} successful dry-run tests{skill.last_test_at?" / "+skill.last_test_at:""}</p><div className="settings-actions"><button className="btn secondary small" disabled={busy||stopped} onClick={()=>prepareUpgrade(skill)}>Prepare new version</button><button className="btn secondary small" disabled={busy||stopped} onClick={()=>void prepareState(skill)}>{skill.enabled?"Review disable":"Review enable"}</button></div></article>)}
 {stateReview&&<article className="record"><h3>Exact skill state approval</h3><p>{stateReview.target.skill_id} / {stateReview.target.version} / {stateReview.target.enabled?"Enable":"Disable"}</p><p className="fine">This changes only the selected immutable version. Existing independent workflows are unchanged.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void applyState()}>Confirm skill state change</button><button className="btn secondary" onClick={()=>setStateReview(null)}>Cancel</button></article>}
 {skills.length>0&&<form className="profile-form" onSubmit={e=>{e.preventDefault();void instantiate()}}><label htmlFor="custom-installed">Installed version</label><select id="custom-installed" value={selectedSkill} onChange={e=>{setSelectedSkill(e.target.value);setSteps([])}}><option value="">Choose installed skill</option>{skills.map(s=><option disabled={!s.enabled} key={s.skill_id+"@"+s.version} value={s.skill_id+"@"+s.version}>{s.title} · {s.version}</option>)}</select><label htmlFor="custom-input-title">Run title</label><input id="custom-input-title" value={inputTitle} onChange={e=>{setInputTitle(e.target.value);setSteps([])}}/><label htmlFor="custom-input-body">Run content</label><textarea id="custom-input-body" value={inputBody} onChange={e=>{setInputBody(e.target.value);setSteps([])}}/><button className="btn secondary" disabled={busy||stopped||!activeSkill||!inputTitle.trim()||!inputBody.trim()}>Preview reviewed skill workflow</button><button type="button" className="btn secondary" disabled={busy||stopped||!activeSkill||!inputTitle.trim()||!inputBody.trim()} onClick={()=>void instantiate(true)}>Test exact skill (dry run)</button></form>}
 {!!steps.length&&<article className="record"><h3>Exact steps — not executed</h3>{steps.map((v,i)=><pre key={i} className="result">{v}</pre>)}<button className="btn primary" disabled={stopped||!activeSkill} onClick={()=>onPlan(steps)}>Review in workflow planner</button></article>}</section></>
}
