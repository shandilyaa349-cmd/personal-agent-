"use client";
import {summarizeTaskProgress,type TaskProgressSource} from "./chat-followup";

export function ChatTaskProgress({tasks,connected,lastSync,stopped,onOpenTask}:{tasks:TaskProgressSource[];connected:boolean;lastSync:string|null;stopped:boolean;onOpenTask?:(id:string)=>void}){
 const summary=summarizeTaskProgress(tasks), task=summary.display;
 return <aside className="chat-task-progress" aria-label="Workspace task progress">
 <div className="chat-progress-top"><strong>{stopped?"Workspace paused":!connected?"Offline – last recorded state":summary.activeCount?summary.activeCount+" active workspace task"+(summary.activeCount===1?"":"s"):"Workspace task status"}</strong><span className="chip">{!connected?"Stale":lastSync?"Synced":"Not yet synced"}</span></div>
 {task?<><p className="chat-progress-name">{task.text}</p><div className="chat-progress-top"><span className={"chip "+task.status}>{task.status.replaceAll("_"," ")}</span>{summary.totalSteps>0&&<small>{summary.completedSteps}/{summary.totalSteps} steps completed</small>}{summary.receipts>0&&<small>{summary.receipts} recorded result{summary.receipts===1?"":"s"}</small>}</div>{summary.totalSteps>0&&<progress max={summary.totalSteps} value={summary.completedSteps} aria-label="Completed recorded task steps"/>}
 <button type="button" className="btn secondary small" disabled={!onOpenTask} onClick={()=>onOpenTask?.(task.id)}>Open task &amp; receipts</button></>:<p className="fine">{!connected?"Task snapshot unavailable or stale.":lastSync?"No active task or recorded result.":"Waiting for a verified dashboard snapshot."}</p>}
 <small className="fine">Workspace-wide, not this chat’s reply. {lastSync?"Last sync "+new Date(lastSync).toLocaleTimeString():"No verified sync yet."}</small>
 </aside>
}
