"use client";
import {useEffect,useRef,useState} from "react";
import type {RequestFn} from "./workbench";

type PageChoice={id:string;title:string;current_revision:number};
type PinnedPage={id:string;current_revision:number;revision:number;digest:string;document:{title:string;blocks:unknown[]}};
type GoalChoice={id:string;title:string};
type Resource={id:string;source_state:string;linked_at:string};
type BoardPage=Resource&Partial<PinnedPage>&{superseded?:boolean;open_checklist_items?:number;completed_checklist_items?:number};
type BoardGoal=Resource&Partial<GoalChoice>&{enabled?:boolean;run_states?:Record<string,number>;milestones?:{id:string;title:string;status:string;progress_percent:number;next_action:string}[]};
type Board={project_id:string;pages:BoardPage[];goals:BoardGoal[];documents:{id:string;path:string;revision:number;digest:string;source_state:string}[];decision_lineages:number};
type LinkReview={kind:"page";resource:PinnedPage}|{kind:"goal";resource:GoalChoice};
const post=(body:unknown)=>({method:"POST",body:JSON.stringify(body)});
const err=(e:unknown)=>e instanceof Error?e.message:"Project board unavailable";

export function ProjectBoardPanel({token,request,projectId,stopped}:{token:string;request:RequestFn;projectId:string;stopped:boolean}){
 const [board,setBoard]=useState<Board|null>(null),[pages,setPages]=useState<PageChoice[]>([]),[goals,setGoals]=useState<GoalChoice[]>([]),[pageId,setPageId]=useState(""),[goalId,setGoalId]=useState(""),[review,setReview]=useState<LinkReview|null>(null),[unlink,setUnlink]=useState<{kind:"page"|"goal";id:string}|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 const base="/api/projects/"+encodeURIComponent(projectId)+"/board";
 const generation=useRef(0);
 const refresh=async()=>{
  const active=generation.current;
  const [result,availablePages,availableGoals]=await Promise.all([request<Board>(base,token),request<{pages:PageChoice[]}>("/api/local-pages",token),request<{goals:GoalChoice[]}>("/api/goals",token)]);
  if(result.project_id!==projectId)throw new Error("Unexpected project board response");
  if(active!==generation.current)return;
  setBoard(result);setPages(availablePages.pages);setGoals(availableGoals.goals)
 };
 useEffect(()=>{generation.current++;void refresh().catch(e=>setError(err(e)));return()=>{generation.current++}},[projectId,token,request]);
 useEffect(()=>{if(stopped){generation.current++;setReview(null);setUnlink(null)}},[stopped]);
 const run=async(fn:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError("");setNotice("");try{await fn()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const previewPage=()=>run(async()=>{if(stopped||!pageId)return;const active=generation.current;const page=await request<PinnedPage>("/api/local-pages/"+encodeURIComponent(pageId),token);if(active!==generation.current)return;if(page.id!==pageId||!/^[0-9a-f]{64}$/.test(page.digest))throw new Error("Page revision unavailable");setReview({kind:"page",resource:page})});
 const previewGoal=()=>{if(stopped)return;const goal=goals.find(g=>g.id===goalId);if(goal)setReview({kind:"goal",resource:goal})};
 const attach=()=>run(async()=>{if(stopped||!review)return;const exact=review;setReview(null);const resource=exact.resource;const payload=exact.kind==="page"?{kind:exact.kind,resource_id:resource.id,revision:exact.resource.revision,digest:exact.resource.digest,confirm:true}:{kind:exact.kind,resource_id:resource.id,confirm:true};await request(base+"/link",token,post(payload));setNotice("Exact project association saved. Nothing executed.");await refresh()});
 const remove=()=>run(async()=>{if(stopped||!unlink)return;const exact=unlink;setUnlink(null);await request(base+"/"+exact.kind+"/"+encodeURIComponent(exact.id)+"/unlink",token,post({confirm:true}));setNotice("Project association removed. Original source remains intact.");await refresh()});
 return <section className="record"><div className="panel-title"><h3>Project board</h3><button className="btn secondary small" disabled={busy} onClick={()=>void run(refresh)}>Refresh board</button></div>
 <p>Pin exact local page revisions, see current goal and milestone progress, and inspect indexed document provenance. Resource associations belong to one project at a time. They never execute work.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}
 {!board?<p>Loading selected project board...</p>:<><p className="fine">{board.documents.length} document indexes / {board.decision_lineages} decision lineages / {board.pages.length} pinned pages / {board.goals.length} linked goals</p>
 <label htmlFor={"board-page-"+projectId}>Choose owner local page</label><select id={"board-page-"+projectId} value={pageId} disabled={busy||stopped} onChange={e=>{setPageId(e.target.value);setReview(null)}}><option value="">Select page</option>{pages.map(p=><option value={p.id} key={p.id}>{p.title} / current revision {p.current_revision}</option>)}</select><button className="btn secondary small" disabled={busy||stopped||!pageId} onClick={()=>void previewPage()}>Review exact page revision</button>
 <label htmlFor={"board-goal-"+projectId}>Choose owner local goal</label><select id={"board-goal-"+projectId} value={goalId} disabled={busy||stopped} onChange={e=>{setGoalId(e.target.value);setReview(null)}}><option value="">Select goal</option>{goals.map(g=><option value={g.id} key={g.id}>{g.title}</option>)}</select><button className="btn secondary small" disabled={busy||stopped||!goalId} onClick={previewGoal}>Review goal link</button>
 {review&&<article className="record"><h4>Confirm exact project association</h4>{review.kind==="page"?<><p>{review.resource.document.title} / revision {review.resource.revision}</p><p className="fine prewrap">{review.resource.digest}</p><p>Page attachments must already be indexed in this selected project.</p></>:<p>{review.resource.title}. Linking never changes goal approval or scheduling.</p>}<button className="btn primary" disabled={busy||stopped} onClick={()=>void attach()}>Confirm project link</button><button className="btn secondary" onClick={()=>setReview(null)}>Cancel</button></article>}
 <h4>Pinned page snapshots</h4>{board.pages.map(p=><article className="record" key={p.id}>{p.source_state==="linked"&&p.document?<><strong>{p.document.title}</strong><p className="fine">Pinned revision {p.revision}{p.superseded?" / current source revision "+p.current_revision:""} / {p.open_checklist_items} open, {p.completed_checklist_items} complete</p><details><summary>Inspect exact pinned page</summary><p className="fine prewrap">{p.digest}</p><pre className="result">{JSON.stringify(p.document.blocks,null,2)}</pre></details></>:<p>Page source unavailable or no longer within project scope.</p>}<button className="btn secondary small" disabled={busy||stopped} onClick={()=>setUnlink({kind:"page",id:p.id})}>Review unlink page</button></article>)}
 <h4>Goal milestones</h4>{board.goals.map(g=><article className="record" key={g.id}>{g.source_state==="linked"?<><strong>{g.title}</strong><p className="fine">{g.enabled?"Scheduled":"Not scheduled"} / actual runs: {Object.entries(g.run_states??{}).map(([k,v])=>k+" "+v).join(", ")||"none"}</p>{(g.milestones??[]).map(m=><div key={m.id}><strong>{m.title}</strong><p>{m.status} / {m.progress_percent}% of run target</p>{m.next_action&&<p>{m.next_action}</p>}</div>)}</>:<p>Goal source unavailable.</p>}<button className="btn secondary small" disabled={busy||stopped} onClick={()=>setUnlink({kind:"goal",id:g.id})}>Review unlink goal</button></article>)}
 {unlink&&<article className="record"><p>Remove this association only? The source and its other settings are preserved.</p><button className="btn danger" disabled={busy||stopped} onClick={()=>void remove()}>Confirm unlink</button><button className="btn secondary" onClick={()=>setUnlink(null)}>Keep link</button></article>}
 <h4>Indexed document metadata</h4>{board.documents.map(d=><article className="record" key={d.id}><strong>{d.path}</strong><p className="fine">Revision {d.revision} / index metadata only, not new file verification.</p><p className="fine prewrap">{d.digest}</p></article>)}</>}
 </section>
}
