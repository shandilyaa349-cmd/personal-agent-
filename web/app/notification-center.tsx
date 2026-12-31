"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type Item={id:string;source_kind:string;text:string;created_at:string;read:boolean;dismissed:boolean;browser_status:string;browser_shown_at:string|null};
type Counts={total:number;unread:number;read:number;dismissed:number};
type Result={notifications:Item[];counts:Counts;retention_days:number};
type Policy={enabled:boolean;horizon_hours:number;retention_days:number;hourly_limit:number};
type Claim={claim_id:string;notification_id:string;title:string;body:string;channel:string};
type Props={token:string;request:RequestFn;stopped:boolean};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
const empty={total:0,unread:0,read:0,dismissed:0};

export function NotificationBadge({token,request,onOpen}:{token:string;request:RequestFn;onOpen:()=>void}){
 const [unread,setUnread]=useState<number|null>(null);
 useEffect(()=>{let live=true,pending=false;setUnread(null);const load=async()=>{if(pending||!live)return;pending=true;try{const r=await request<Result>("/api/notifications?view=unread&limit=1",token);if(live)setUnread(r.counts.unread)}catch{if(live)setUnread(null)}finally{pending=false}};void load();const timer=window.setInterval(load,8000);return()=>{live=false;window.clearInterval(timer)}},[token,request]);
 return <button className="btn secondary small" type="button" aria-label={unread===null?"Open notifications":`Open notifications, ${unread} unread`} onClick={onOpen}>Notifications{unread!==null?` (${unread})`:""}</button>
}

export function NotificationCenterPanel({token,request,stopped}:Props){
 const [view,setView]=useState<"all"|"unread"|"read"|"dismissed">("unread"),[data,setData]=useState<Result>({notifications:[],counts:empty,retention_days:30});
 const [policy,setPolicy]=useState<Policy|null>(null),[enabled,setEnabled]=useState(false),[horizon,setHorizon]=useState(24),[retention,setRetention]=useState(30),[review,setReview]=useState(false),[confirmAll,setConfirmAll]=useState(false);
 const [loading,setLoading]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState(""),[browser,setBrowser]=useState(false);
 const gen=useRef(0),alive=useRef(false),requestBusy=useRef(false),browserBusy=useRef(false),browserEnabled=useRef(false),browserBaseline=useRef(new Set<string>()),browserSince=useRef(0),previousDelivery=useRef(0),currentNotification=useRef<Notification|null>(null),ackTimer=useRef<number|null>(null),stopRef=useRef(stopped);
 stopRef.current=stopped;
 const load=async(n:number)=>{const r=await request<Result>("/api/notifications?view="+view,token);if(alive.current&&n===gen.current)setData(r);return r};
 const disableBrowser=()=>{browserEnabled.current=false;setBrowser(false);currentNotification.current?.close();currentNotification.current=null;if(ackTimer.current!==null){window.clearTimeout(ackTimer.current);ackTimer.current=null}};
 useEffect(()=>{alive.current=true;let valid=true;void request<Policy>("/api/notifications/policy",token).then(v=>{if(valid&&alive.current){setPolicy(v);setEnabled(v.enabled&&!stopRef.current);setHorizon(v.horizon_hours);setRetention(v.retention_days)}}).catch(()=>{if(valid&&alive.current)setError("Local notification policy unavailable")});return()=>{valid=false;alive.current=false;gen.current++;browserEnabled.current=false;currentNotification.current?.close();if(ackTimer.current!==null)window.clearTimeout(ackTimer.current)}},[token,request]);
 useEffect(()=>{if(stopped){disableBrowser();setReview(false);setConfirmAll(false);setEnabled(false);setPolicy(p=>p?{...p,enabled:false}:null)}},[stopped]);
 const maybeDeliver=async(r:Result)=>{
   if(!browserEnabled.current||stopped||browserBusy.current||Date.now()-previousDelivery.current<60000)return;
   if(typeof Notification==="undefined"||Notification.permission!=="granted"){disableBrowser();return}
   const item=r.notifications.find(x=>!x.read&&!x.dismissed&&x.browser_status==="none"&&!browserBaseline.current.has(x.id)&&Date.parse(x.created_at)>browserSince.current);
   if(!item)return;
   browserBusy.current=true;
   try{
     const claim=await request<Claim>("/api/notifications/"+encodeURIComponent(item.id)+"/browser-claim",token,post({confirm:true}));
     browserBaseline.current.add(item.id);previousDelivery.current=Date.now();
     let acknowledged=false;
     const ack=(shown:boolean)=>{if(acknowledged)return;acknowledged=true;if(ackTimer.current!==null){window.clearTimeout(ackTimer.current);ackTimer.current=null}if(!alive.current)return;void request("/api/notifications/"+encodeURIComponent(item.id)+"/browser-ack",token,post({claim_id:claim.claim_id,shown})).catch(()=>{})};
     if(!browserEnabled.current||!alive.current||stopped){ack(false);return}
     try{
       // Never render arbitrary notification text outside the private app.
       const native=new Notification("Personal Agent",{body:"A new local notification is available.",tag:"personal-agent:"+item.id,silent:true});
       currentNotification.current=native;
       native.onshow=()=>ack(true);native.onerror=()=>ack(false);native.onclose=()=>{if(currentNotification.current===native)currentNotification.current=null};
       ackTimer.current=window.setTimeout(()=>ack(false),12000);
     }catch{ack(false)}
   }catch{/* another tab or STOP may have consumed the one-use claim */}
   finally{browserBusy.current=false}
 };
 useEffect(()=>{let live=true;let polling=false;const n=++gen.current;const poll=async()=>{if(!live||polling||requestBusy.current)return;polling=true;try{const r=await load(n);if(live&&browserEnabled.current){const unread=view==="unread"?r:await request<Result>("/api/notifications?view=unread",token);if(live)await maybeDeliver(unread)}}catch(e){if(live)setError(e instanceof Error?e.message:"Notification list unavailable")}finally{polling=false}};void poll();const timer=window.setInterval(poll,5000);return()=>{live=false;window.clearInterval(timer)}},[token,request,view,stopped]);
 const run=async(fn:()=>Promise<void>)=>{if(requestBusy.current)return;requestBusy.current=true;setLoading(true);setError("");setNotice("");try{await fn();if(alive.current)await load(gen.current)}catch(e){if(alive.current)setError(e instanceof Error?e.message:"Notification action failed")}finally{requestBusy.current=false;if(alive.current)setLoading(false)}};
 const browserOptIn=()=>void run(async()=>{if(stopped||typeof Notification==="undefined")throw new Error("Browser notifications unsupported on this tab");const permission=await Notification.requestPermission();if(permission!=="granted")throw new Error("Browser permission not granted");const r=await request<Result>("/api/notifications?view=unread",token);if(!alive.current||stopRef.current)return;browserBaseline.current=new Set(r.notifications.map(x=>x.id));browserSince.current=Date.now();browserEnabled.current=true;previousDelivery.current=0;setBrowser(true);setNotice("Optional open-tab notifications enabled for new alerts only. No older notification will be sent.")});
 const action=(id:string,kind:"read"|"dismiss")=>void run(async()=>{const path=kind==="read"?"/api/notifications/"+id+"/read":"/api/local-suggestions/"+id+"/dismiss";await request(path,token,post({}))});
 return <section className="panel" id="notification-center" aria-label="Local notification center"><div className="panel-title"><h2>Local notification center</h2><span className="tag">{data.counts.unread} unread</span></div>
 <p>Owner-approved reminders and notifications are read from the private local service. Read and dismissed are separate. No email or remote push is connected.</p>
 <div className="settings-actions"><button className="btn secondary" disabled={loading} onClick={()=>void run(async()=>{})}>Refresh notifications</button><button className="btn secondary" disabled={loading||!data.counts.unread} onClick={()=>setConfirmAll(true)}>Review mark all read</button>{confirmAll&&<><button className="btn primary" disabled={loading} onClick={()=>void run(async()=>{await request("/api/notifications/read-all",token,post({confirm:true}));setConfirmAll(false)})}>Confirm mark all read</button><button className="btn secondary" onClick={()=>setConfirmAll(false)}>Cancel</button></>}</div>
 <label>Notification filter<select value={view} onChange={e=>setView(e.target.value as typeof view)}><option value="unread">Unread ({data.counts.unread})</option><option value="read">Read ({data.counts.read})</option><option value="dismissed">Dismissed ({data.counts.dismissed})</option><option value="all">All ({data.counts.total})</option></select></label>
 {data.notifications.map(item=><article className="record" key={item.id}><strong>{item.source_kind.replaceAll("_"," ")}</strong><p>{item.text}</p><small>{item.created_at} / {item.dismissed?"Dismissed":item.read?"Read":"Unread"}{item.browser_status!=="none"?" / browser: "+item.browser_status.replaceAll("_"," "):""}</small><div className="settings-actions">{!item.read&&!item.dismissed&&<button className="btn secondary small" disabled={loading} onClick={()=>action(item.id,"read")}>Mark notification read</button>}{!item.dismissed&&<button className="btn secondary small" disabled={loading} onClick={()=>action(item.id,"dismiss")}>Dismiss notification</button>}</div></article>)}
 {!data.notifications.length&&<p>No notifications in this filter.</p>}
 <article className="record"><h3>Proactive milestone deadline policy</h3><p>Only active, owner-authored goal milestone deadlines are considered. Each milestone alerts at most once when near and once when overdue, with a global limit of three notifications per hour. Completed and disabled goals are excluded. Suggestions never execute tasks or send outside this app.</p><label><input type="checkbox" disabled={stopped||loading} checked={enabled} onChange={e=>{setEnabled(e.target.checked);setReview(false)}}/> Opt in to relevant local deadline suggestions</label><label>Deadline horizon (hours)<input type="number" value={horizon} min={1} max={168} disabled={loading} onChange={e=>{setHorizon(Number(e.target.value));setReview(false)}}/></label><label>Dismissed notification retention<select value={retention} disabled={loading} onChange={e=>{setRetention(Number(e.target.value));setReview(false)}}><option value={7}>7 days</option><option value={30}>30 days</option><option value={90}>90 days</option></select></label><p>Older dismissed notifications are pruned. Active unread/read notifications remain; the existing 500-record cap may evict oldest dismissed records first.</p><button className="btn secondary" disabled={loading||!policy||(!Number.isInteger(horizon)||horizon<1||horizon>168)} onClick={()=>setReview(true)}>Review notification policy</button>{review&&<><p>Exact setting: deadline suggestions {enabled?"on":"off"}, horizon {horizon} hours, dismissed retention {retention} days.</p><button className="btn primary" disabled={loading||stopped&&enabled} onClick={()=>void run(async()=>{const p=await request<Policy>("/api/notifications/policy",token,post({enabled,horizon_hours:horizon,retention_days:retention,confirm:true}));setPolicy(p);setReview(false);setNotice("Local notification policy saved.")})}>Confirm notification policy</button><button className="btn secondary" onClick={()=>setReview(false)}>Discard review</button></>}</article>
 <article className="record"><h3>Optional open-tab browser notifications</h3><p>With explicit browser permission, new unread notifications may show a generic device notification while this panel is open. Content stays private. This is not remote push, email or background delivery after the tab closes. Browser-reported onshow is recorded; unconfirmed attempts are not automatically repeated.</p>{browser?<button className="btn secondary" onClick={disableBrowser}>Disable open-tab browser notifications</button>:<button className="btn secondary" disabled={stopped||loading} onClick={browserOptIn}>Enable open-tab browser notifications</button>}</article>
 {notice&&<p role="status">{notice}</p>}{error&&<p role="alert" className="notice error">{error}</p>}</section>
}
