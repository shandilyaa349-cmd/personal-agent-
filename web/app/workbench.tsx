"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { consumeSSE } from "./chat-stream";
import {canDispatchFollowup,type Followup,type TaskProgressSource} from "./chat-followup";
import {ChatTaskProgress} from "./chat-task-progress";
export type RequestFn = <T>(path:string,token:string,init?:RequestInit)=>Promise<T>;
type Message = {id:string;role:string;text:string;created_at:string;status:string;attachment_id?:string|null};
type Attachment={id:string;path:string;name?:string;format?:string;project_id?:string|null;content:string;sha256:string;size:number;created_at:string;content_trust:string};
type AttachmentPreview={path:string;name?:string;format?:string;project_id?:string|null;size:number;sha256:string;session_id:string;expires_seconds:number;read:false;approval_token:string};
type Session = {id:string;title:string;archived:boolean;created_at:string;updated_at:string;messages?:Message[];pinned:boolean;labels:string[];inbox_status:string;branch_source_session_id?:string|null;branch_source_message_id?:string|null;branch_copied_messages?:number;draft_text?:string|null;attachments?:Attachment[]};
type Profile = {name:string;language:string;timezone:string};
type Preferences={reply_style:string;tone:string;working_hours:{start:string;end:string;days:string[]}|null};
export type ChatActivity={phase:string;title:string}|null;
type Props = {taskProgress?:{tasks:TaskProgressSource[];connected:boolean;lastSync:string|null};onOpenTask?:(id:string)=>void;onSessionSelected?:(id:string|null)=>void;onChatActivity?:(activity:ChatActivity)=>void;token:string;request:RequestFn;stopped:boolean;onPrepare:(text:string)=>void;requestedSession?:{id:string;nonce:number}|null};
const stamp=(v:string)=>new Date(v).toLocaleString(undefined,{dateStyle:"medium",timeStyle:"short"});
const err=(e:unknown)=>e instanceof Error?e.message:"Request failed";

export function Workbench({token,request,stopped,onPrepare,requestedSession,onSessionSelected,onChatActivity,taskProgress,onOpenTask}:Props) {
  const [sessions,setSessions]=useState<Session[]>([]);
  const [selected,setSelected]=useState<Session|null>(null);
  const [search,setSearch]=useState("");const [archived,setArchived]=useState(false);
  const [filterLabel,setFilterLabel]=useState(""),[filterStatus,setFilterStatus]=useState(""),[pinnedOnly,setPinnedOnly]=useState(false);
  const [pinned,setPinned]=useState(false),[labels,setLabels]=useState(""),[inboxStatus,setInboxStatus]=useState("open");
  const [branch,setBranch]=useState<{messageId:string;title:string;text:string}|null>(null);
  const [fileOptions,setFileOptions]=useState<{path:string;size:number;name?:string;format?:string}[]>([]),[filePath,setFilePath]=useState(""),[attachmentPreview,setAttachmentPreview]=useState<AttachmentPreview|null>(null),[attachmentId,setAttachmentId]=useState("");
  const [title,setTitle]=useState("");const [newTitle,setNewTitle]=useState("");
  const [text,setText]=useState("");const [busy,setBusy]=useState(false);
  const [mobileSessions,setMobileSessions]=useState(false),[mobileDetails,setMobileDetails]=useState(false),[mobileAttachments,setMobileAttachments]=useState(false);
  const [queued,setQueued]=useState<Followup|null>(null);const queuedRef=useRef<Followup|null>(null);
  const drafts=useRef(new Map<string,string>());const stoppedRef=useRef(stopped);stoppedRef.current=stopped;
  const clearQueue=useCallback((restore:boolean)=>{const q=queuedRef.current;queuedRef.current=null;setQueued(null);if(q&&restore)setText(q.text);return q},[]);
  const [notice,setNotice]=useState("");const [error,setError]=useState("");const [deleteId,setDeleteId]=useState<string|null>(null);
  const [stream,setStream]=useState<{sid:string;prompt:string;draft:string;phase:string}|null>(null);
  const active=useRef<{sid:string;controller:AbortController;started:boolean;cancelled:boolean}|null>(null);
  const chatMessages=useRef<HTMLDivElement|null>(null);
  const followLatest=useRef(true);const [hasNew,setHasNew]=useState(false);
  const jumpLatest=()=>{const node=chatMessages.current;if(node)node.scrollTop=node.scrollHeight;followLatest.current=true;setHasNew(false)};
  useEffect(()=>{if(followLatest.current)jumpLatest();else if(stream)setHasNew(true)},[stream,selected?.messages?.length]);
  useEffect(()=>{onChatActivity?.(stream?{phase:stream.phase,title:selected?.title??"Local conversation"}:null)},[stream?.phase,selected?.title,onChatActivity]);
  useEffect(()=>()=>onChatActivity?.(null),[onChatActivity]);
  const mounted=useRef(false);const selectedId=useRef<string|null>(null);const loadVersion=useRef(0);const listVersion=useRef(0);
  const cancelStream=useCallback(async()=>{
    const run=active.current;if(!run||run.cancelled)return;
    run.cancelled=true;
    if(mounted.current)clearQueue(selectedId.current===run.sid);
    if(mounted.current)setStream(current=>current?.sid===run.sid?{...current,phase:"Cancelling"}:current);
    try {
      if(run.started)await fetch(`/api/sessions/${encodeURIComponent(run.sid)}/cancel`,{method:"POST",headers:{Authorization:`Bearer ${token}`},credentials:"same-origin",cache:"no-store",signal:AbortSignal.timeout(2000)});
    }finally {run.controller.abort()}
  },[token,clearQueue]);
  useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;const run=active.current;if(run){run.cancelled=true;run.controller.abort()}active.current=null;queuedRef.current=null;drafts.current.clear()}},[token]);
  useEffect(()=>{if(stopped){clearQueue(true);void cancelStream().catch(()=>{});setAttachmentPreview(null);setBranch(null)}},[stopped,cancelStream,clearQueue]);
  const list=useCallback(async()=>{
    const version=++listVersion.current;
    const result=await request<{sessions:Session[]}>(`/api/sessions?q=${encodeURIComponent(search)}&include_archived=${archived}&label=${encodeURIComponent(filterLabel)}&inbox_status=${encodeURIComponent(filterStatus)}&pinned_only=${pinnedOnly}`,token);
    if(mounted.current&&version===listVersion.current)setSessions(result.sessions);
  },[request,token,search,archived,filterLabel,filterStatus,pinnedOnly]);
  useEffect(()=>{void list().catch(e=>{if(mounted.current)setError(err(e))})},[list]);
  const load=async(id:string,initial=false)=>{if(selectedId.current!==id)return null;const version=++loadVersion.current;const s=await request<Session>(`/api/sessions/${encodeURIComponent(id)}`,token);if(mounted.current&&selectedId.current===id&&version===loadVersion.current){setSelected(s);setTitle(s.title);setPinned(s.pinned);setLabels(s.labels.join(", "));setInboxStatus(s.inbox_status);if(initial){setText(drafts.current.get(id)??s.draft_text??"");drafts.current.delete(id);onSessionSelected?.(id)}return s}return null};
  const selectSession=async(id:string)=>{
    if(id===selectedId.current)return;
    const prior=selectedId.current;const priorDraft=queuedRef.current?.sid===prior?queuedRef.current.text:text;
    if(prior&&priorDraft.trim()){drafts.current.set(prior,priorDraft);if(drafts.current.size>10){const first=drafts.current.keys().next().value;if(first)drafts.current.delete(first)}}
    clearQueue(false);setMobileSessions(false);setMobileDetails(false);setMobileAttachments(false);
    selectedId.current=id;++loadVersion.current;
    followLatest.current=true;setHasNew(false);setText("");setNotice("");setError("");setStream(null);setSelected(null);setTitle("");setBranch(null);setAttachmentId("");setFileOptions([]);setFilePath("");setAttachmentPreview(null);
    await cancelStream().catch(()=>{});
    if(selectedId.current===id)await load(id,true).catch(e=>{if(mounted.current&&selectedId.current===id)setError(err(e))});
  };
  useEffect(()=>{if(requestedSession?.id)void selectSession(requestedSession.id)},[requestedSession?.id,requestedSession?.nonce]);
  const action=async(fn:()=>Promise<void>,message="")=>{
    if(busy)return;setBusy(true);setError("");setNotice("");
    try{await fn();if(message)setNotice(message);await list()}catch(e){setError(err(e))}finally{setBusy(false)}
  };
  const create=()=>action(async()=>{const prior=selectedId.current;const s=await request<Session>("/api/sessions",token,{method:"POST",body:JSON.stringify(newTitle.trim()?{title:newTitle.trim()}:{})});setNewTitle("");if(selectedId.current===prior)await selectSession(s.id)},"Session created.");
  const rename=()=>selected&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(selected.id)}/rename`,token,{method:"POST",body:JSON.stringify({title:title.trim()})});await load(selected.id)},"Session renamed.");
  const archive=()=>selected&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(selected.id)}/archive`,token,{method:"POST",body:JSON.stringify({archived:!selected.archived})});await load(selected.id)},"Session archive status changed.");
  const remove=()=>deleteId&&action(async()=>{await request(`/api/sessions/${encodeURIComponent(deleteId)}?confirm=true`,token,{method:"DELETE"});setDeleteId(null);if(selectedId.current===deleteId){setSelected(null);selectedId.current=null;++loadVersion.current;setTitle("");setText("");setAttachmentId("");setAttachmentPreview(null);setBranch(null);onSessionSelected?.(null)}},"Session deleted.");
  const saveInbox=()=>selected&&action(async()=>{await request(`/api/sessions/${selected.id}/inbox`,token,{method:"POST",body:JSON.stringify({pinned,labels:labels.split(",").map(value=>value.trim()).filter(Boolean),status:inboxStatus})});await load(selected.id)},"Inbox metadata saved.");
  const makeBranch=()=>selected&&branch&&action(async()=>{
    const prior=selected.id;const result=await request<Session>(`/api/sessions/${selected.id}/branch`,token,{method:"POST",body:JSON.stringify({message_id:branch.messageId,title:branch.title.trim()||null,text:branch.text.trim(),confirm:true})});
    if(selectedId.current===prior)await selectSession(result.id);
  },"Private branch created. Original conversation unchanged. Review the saved draft before sending.");
  const loadFiles=()=>selected&&action(async()=>{const sid=selected.id;const r=await request<{files:{path:string;size:number;name?:string;format?:string}[]}>(`/api/sessions/${selected.id}/attachment-options`,token);if(selectedId.current===sid){setFileOptions(r.files);setFilePath(r.files[0]?.path??"");setAttachmentPreview(null)}});
  const previewFile=()=>selected&&action(async()=>{const sid=selected.id;const preview=await request<AttachmentPreview>(`/api/sessions/${selected.id}/attachments/preview`,token,{method:"POST",body:JSON.stringify({path:filePath})});if(selectedId.current===sid)setAttachmentPreview(preview)});
  const attachFile=()=>selected&&attachmentPreview&&action(async()=>{
    const a=await request<Attachment>(`/api/sessions/${selected.id}/attachments/attach`,token,{method:"POST",body:JSON.stringify({path:attachmentPreview.path,approval_token:attachmentPreview.approval_token,confirm:true})});if(selectedId.current===selected.id){setAttachmentPreview(null);await load(selected.id);if(selectedId.current===selected.id)setAttachmentId(a.id)}
  },"Registered local snapshot verified and attached. It remains untrusted text; send explicitly to use it.");
  const sendPrompt=async(sid:string,submitted:string,snapshot:string)=>{
    if(active.current||stoppedRef.current||!mounted.current||selectedId.current!==sid)return;
    followLatest.current=true;setHasNew(false);
    const run={sid,controller:new AbortController(),started:false,cancelled:false};
    active.current=run;setStream({sid,prompt:submitted,draft:"",phase:"Connecting"});setError("");setNotice("");
    let finished=false,terminalStatus="",assistantId:string|null=null,accepted=false;
    let saved:Session|null=null;
    try{
      const response=await fetch(`/api/sessions/${encodeURIComponent(sid)}/stream`,{method:"POST",headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json",Accept:"text/event-stream"},body:JSON.stringify({text:submitted,...(snapshot?{attachment_id:snapshot}:{})}),credentials:"same-origin",cache:"no-store",signal:run.controller.signal});
      await consumeSSE(response,({event,data})=>{
        if(active.current!==run||run.cancelled||!mounted.current)return;
        if(event==="start"){
          if(data.session_id!==sid)throw new Error("Chat session mismatch");
          run.started=true;if(selectedId.current===sid){setText(current=>current.trim()===submitted?"":current);setAttachmentId("")}
          setStream(current=>current?.sid===sid?{...current,phase:"Generating"}:current);
        }else if(event==="delta"){
          if(!run.started||typeof data.text!=="string")throw new Error("Invalid chat delta");
          setStream(current=>current?.sid===sid?{...current,draft:(current.draft+String(data.text)).slice(0,16000)}:current);
        }else if(event==="done"){
          if(data.session_id!==sid)throw new Error("Chat session mismatch");
          finished=true;terminalStatus=typeof data.model_status==="string"?data.model_status:"unknown";
          const assistant=data.assistant;if(assistant&&typeof assistant==="object"&&"id" in assistant&&typeof assistant.id==="string")assistantId=assistant.id;
          setStream(current=>current?.sid===sid?{...current,phase:"Verifying saved reply"}:current);
          if(selectedId.current===sid)setNotice(data.assistant?"Checking saved reply. No task executed.":`Message saved - model: ${terminalStatus}`);
        }else if(event==="error"){throw new Error(typeof data.detail==="string"?data.detail:"Chat stream failed")}
      });
      accepted=true;
    }catch(e){if(!run.cancelled&&mounted.current&&selectedId.current===sid)setError(err(e))}
    finally{
      if(mounted.current&&selectedId.current===sid){
        if(!run.started)setText(current=>current.trim()?current:submitted);
        if(run.cancelled)setNotice("Cancellation requested. Saved history below is authoritative.");
        else if(!finished&&run.started)setNotice("Connection interrupted. Refreshing saved history.");
        saved=await load(sid).catch(e=>{if(mounted.current&&selectedId.current===sid)setError(err(e));return null});
        if(mounted.current&&selectedId.current===sid)setStream(null);
      }
      if(active.current===run)active.current=null;
      const q=queuedRef.current;
      if(q?.sid===sid){
        const dispatch=accepted&&canDispatchFollowup(q,{sid,selectedId:selectedId.current,mounted:mounted.current,stopped:stoppedRef.current,cancelled:run.cancelled,terminalStatus,assistantId,savedMessages:saved?.messages??null})&&saved?.archived===false;
        clearQueue(!dispatch&&mounted.current&&selectedId.current===sid);
        if(dispatch){setNotice("Verified previous reply. Sending queued follow-up.");void sendPrompt(sid,q.text,"");return;}
        if(mounted.current&&selectedId.current===sid)setNotice("Follow-up returned to your draft; preceding reply was not verified.");
      }else if(accepted&&assistantId&&saved?.messages?.some(m=>m.id===assistantId&&m.role==="assistant"&&m.status==="completed")&&mounted.current&&selectedId.current===sid)setNotice("Reply saved. No task executed.");
      if(mounted.current)await list().catch(()=>{});
    }
  };
  const send=()=>{
    if(!selected||selected.archived||stopped||busy||!text.trim())return;
    const run=active.current;
    if(run){
      if(run.sid!==selected.id||!run.started||run.cancelled||queuedRef.current)return;
      const q={sid:selected.id,text:text.trim()};queuedRef.current=q;setQueued(q);setText("");
      setNotice("One follow-up held in this open chat; not sent yet. It will send only after the exact prior reply is verified.");return;
    }
    void sendPrompt(selected.id,text.trim(),attachmentId);
  };
  return <section className="panel inbox-panel"><div className="panel-title"><div><span className="eyebrow">MULTI-SESSION WORKBENCH</span><h2>Inbox &amp; Chat</h2></div><span className="tag">Local conversations</span></div>
    {error&&<div className="notice error" role="alert">{error}</div>}{notice&&<div className="notice" role="status">{notice}</div>}
    {selected&&<div className="chat-mobile-controls"><div><strong>{selected.title}</strong><small>Local conversation</small></div><button type="button" className="btn secondary small" aria-expanded={mobileSessions} onClick={()=>setMobileSessions(v=>!v)}>{mobileSessions?"Hide conversations":"Conversations"}</button></div>}
    <div className="inbox-grid"><aside className="session-pane" data-mobile-open={!selected||mobileSessions}>
      <form onSubmit={e=>{e.preventDefault();void create()}}><label htmlFor="session-new">New session title</label><input id="session-new" placeholder="Optional title" maxLength={120} value={newTitle} onChange={e=>setNewTitle(e.target.value)}/><button className="btn primary" disabled={busy||stopped||!!stream}>+ New session</button></form>
      <label htmlFor="session-search">Find conversations</label><input id="session-search" placeholder="Search titles and messages" value={search} onChange={e=>setSearch(e.target.value)}/><label className="check-row"><input type="checkbox" checked={archived} onChange={e=>setArchived(e.target.checked)}/> Include archived</label>
      <label className="check-row"><input type="checkbox" checked={pinnedOnly} onChange={e=>setPinnedOnly(e.target.checked)}/> Pinned only</label><label htmlFor="inbox-filter-status">Filter status</label><select id="inbox-filter-status" value={filterStatus} onChange={e=>setFilterStatus(e.target.value)}><option value="">All statuses</option><option value="open">Open</option><option value="follow_up">Follow up</option><option value="done">Done</option></select><label htmlFor="inbox-filter-label">Exact label</label><input id="inbox-filter-label" value={filterLabel} maxLength={30} onChange={e=>setFilterLabel(e.target.value)}/>
      <div className="session-list">{sessions.map(s=><button key={s.id} disabled={busy} type="button" aria-current={selected?.id===s.id?"true":undefined} className={selected?.id===s.id?"session active":"session"} onClick={()=>void selectSession(s.id)}><strong>{s.pinned?"Pinned · ":""}{s.title}</strong><small>{s.inbox_status.replaceAll("_"," ")}{s.labels.length?" · "+s.labels.join(", "):""}</small><small>{stamp(s.updated_at)} {s.archived?" · Archived":""}</small></button>)}
      {!sessions.length&&<p className="fine">No matching sessions.</p>}</div>
    </aside><div className="session-chat">{selected?<><button type="button" className="btn secondary small chat-mobile-toggle" aria-expanded={mobileDetails} onClick={()=>setMobileDetails(v=>!v)}>{mobileDetails?"Hide session settings":"Session settings"}</button><div className="chat-header" data-mobile-open={mobileDetails}><label htmlFor="session-title">Session title</label><div className="chat-title-row"><input id="session-title" value={title} maxLength={120} onChange={e=>setTitle(e.target.value)}/><button className="btn secondary small" disabled={busy||!!stream||!title.trim()||title===selected.title} onClick={()=>void rename()}>Rename</button></div><div className="settings-actions"><button className="btn secondary small" disabled={busy||!!stream} onClick={()=>void archive()}>{selected.archived?"Unarchive":"Archive"}</button><button className="btn subtle-danger small" disabled={busy||!!stream} onClick={()=>setDeleteId(selected.id)}>Delete session</button></div>
      <div className="settings-actions"><label className="check-row"><input type="checkbox" checked={pinned} onChange={e=>setPinned(e.target.checked)} disabled={busy||stopped||!!stream}/> Pin session</label><label htmlFor="inbox-status">Inbox status</label><select id="inbox-status" value={inboxStatus} onChange={e=>setInboxStatus(e.target.value)} disabled={busy||stopped||!!stream}><option value="open">Open</option><option value="follow_up">Follow up</option><option value="done">Done</option></select><label htmlFor="inbox-labels">Labels (comma separated)</label><input id="inbox-labels" maxLength={155} value={labels} onChange={e=>setLabels(e.target.value)} disabled={busy||stopped||!!stream}/><button className="btn secondary small" disabled={busy||stopped||!!stream} onClick={()=>void saveInbox()}>Save inbox details</button></div>
      {selected.branch_source_session_id&&<p className="fine">Private branch from a saved user message. {selected.branch_copied_messages??0} preceding messages copied (maximum 40). Parent history preserved; attachments not copied.</p>}</div>
      {taskProgress&&<ChatTaskProgress {...taskProgress} stopped={stopped} onOpenTask={onOpenTask}/>}
      <div ref={chatMessages} className="chat-messages" aria-label="Conversation messages" role="region" tabIndex={0} onScroll={()=>{const node=chatMessages.current;if(node){followLatest.current=node.scrollHeight-node.scrollTop-node.clientHeight<48;if(followLatest.current)setHasNew(false)}}}>{(selected.messages??[]).map(m=><article key={m.id} className={"chat-message "+(m.role==="user"?"user":"assistant")}><div className="record-head"><span className="task-speaker"><span className="speaker-icon">{m.role==="user"?"Y":"✦"}</span>{m.role==="user"?"YOU":"ASSISTANT"}</span><span className="chip">{m.status}</span></div><p className="prewrap">{m.text}</p><small>{stamp(m.created_at)}</small>{m.attachment_id&&<small>Selected local snapshot: {selected.attachments?.find(a=>a.id===m.attachment_id)?.path??"Recorded attachment"}</small>}{m.role==="user"&&<><button className="btn secondary small" disabled={stopped||!!stream} onClick={()=>onPrepare(m.text)}>Prepare as task</button><button className="btn secondary small" disabled={stopped||busy||!!stream} onClick={()=>setBranch({messageId:m.id,title:("Branch: "+selected.title).slice(0,120),text:m.text})}>Edit in new branch</button></>}</article>)}
      {stream?.sid===selected.id&&<><article className="chat-message user"><div className="task-speaker">YOU</div><p className="prewrap">{stream.prompt}</p><small>Sending to local model</small></article><article className="chat-message assistant streaming-message" aria-label="Live local draft"><div className="record-head"><span className="task-speaker">ASSISTANT</span><span className="chip">{stream.phase}</span></div><p className="prewrap">{stream.draft||"Waiting for local response..."}</p><small>Live draft only; saved after verified completion.</small></article></>}
      {!(selected.messages??[]).length&&!stream&&<div className="empty"><div className="empty-symbol">✦</div><h3>Start a conversation</h3><p>Messages are stored locally. Chat is separate from task execution.</p></div>}</div>{hasNew&&<button className="btn secondary small jump-latest" type="button" onClick={jumpLatest}>Jump to latest response</button>}
      <button type="button" className="btn secondary small chat-mobile-toggle" aria-expanded={mobileAttachments} onClick={()=>setMobileAttachments(v=>!v)}>{mobileAttachments?"Hide attachments":"Registered attachments"}</button><section className="record chat-attachment-options" data-mobile-open={mobileAttachments}><div className="panel-title"><h3>Registered local attachments</h3><button className="btn secondary small" disabled={busy||stopped||!!stream||selected.archived} onClick={()=>void loadFiles()}>Load registered files</button></div><p className="fine">Only registered workspace text (including CSV) or locally generated DOCX/PDF. The entire extracted snapshot must fit 1,000 characters. Review the exact file and SHA-256; no arbitrary filesystem access, and only this conversation project scope. Attached text is untrusted and never invokes tools.</p>
      {fileOptions.length>0&&<><label htmlFor="attachment-file">Registered file</label><select id="attachment-file" value={filePath} onChange={e=>{setFilePath(e.target.value);setAttachmentPreview(null)}} disabled={busy||stopped||!!stream}>{fileOptions.map(f=><option key={f.path} value={f.path}>{f.name??f.path} · {f.size} bytes</option>)}</select><button className="btn secondary small" disabled={busy||stopped||!!stream||!filePath} onClick={()=>void previewFile()}>Preview exact attachment</button></>}
      {attachmentPreview&&<div className="workflow-step"><p>Approve local read: {attachmentPreview.name??attachmentPreview.path} · {attachmentPreview.size} bytes</p><p className="fine prewrap">SHA-256 {attachmentPreview.sha256} · Expires in {attachmentPreview.expires_seconds}s. No content read yet. Registered {attachmentPreview.format??"text"} source; the entire extracted text must fit the safe context limit.</p><button className="btn primary small" disabled={busy||stopped||!!stream} onClick={()=>void attachFile()}>Confirm attachment read</button></div>}
      {(selected.attachments??[]).map(a=><details key={a.id}><summary>{a.name??a.path} · verified snapshot</summary><pre className="result">{a.content}</pre></details>)}
      {(selected.attachments??[]).length>0&&<><label htmlFor="attachment-next">Use snapshot for next message</label><select id="attachment-next" value={attachmentId} onChange={e=>setAttachmentId(e.target.value)} disabled={busy||stopped||!!stream}><option value="">No attachment</option>{selected.attachments?.map(a=><option key={a.id} value={a.id}>{a.name??a.path}</option>)}</select></>}
      </section>
      <form className="chat-composer" onSubmit={e=>{e.preventDefault();send()}}>
      {queued&&<div className="chat-queued" role="status"><strong>Follow-up waiting locally (not sent)</strong><p className="prewrap">{queued.text}</p><button type="button" className="btn secondary small" onClick={()=>clearQueue(true)}>Return to draft</button><small>Leaving this chat disarms the queue; switching sessions keeps the draft only while this Inbox is open.</small></div>}
      <label htmlFor="session-message">{stream?"Next message draft":"Message"}</label><textarea id="session-message" placeholder={selected.archived?"Unarchive to continue":"Ask the local assistant…"} value={text} onChange={e=>setText(e.target.value)} onKeyDown={e=>{if(e.key==="Enter"&&!e.nativeEvent.isComposing&&(e.ctrlKey||e.metaKey)){e.preventDefault();void send()}}} maxLength={2000} disabled={selected.archived||stopped||!!queued||stream?.phase==="Connecting"||stream?.phase==="Cancelling"}/><div className="composer-row"><span>Optional model · no tool execution · Ctrl+Enter sends</span><button className="btn primary" disabled={busy||stopped||selected.archived||!!queued||!text.trim()||stream?.phase==="Connecting"||stream?.phase==="Cancelling"}>{busy?"Working…":stream?"Send after verified reply":"Send message"}</button>{stream&&<button type="button" className="btn danger" disabled={stream.phase==="Cancelling"||stream.phase==="Verifying saved reply"} onClick={()=>void cancelStream().catch(()=>{})}>Cancel response</button>}</div></form>
    </>:<div className="empty chat-empty"><div className="empty-symbol">✦</div><h3>Select or create a session</h3><p>Keep different conversations separate. Start a task from a message only when you choose.</p></div>}</div></div>
    {branch&&<div className="modal-wrap"><section role="dialog" aria-modal="true" aria-labelledby="branch-title" className="modal"><h2 id="branch-title">Create private conversation branch</h2><p>Keep the original conversation untouched. Copy up to 40 preceding messages, save this edited prompt as a draft, then send only if you choose. Prior attachment snapshots are not copied.</p><label htmlFor="branch-session-title">Branch title</label><input id="branch-session-title" maxLength={120} value={branch.title} onChange={e=>setBranch({...branch,title:e.target.value})}/><label htmlFor="branch-message">Edited branch prompt</label><textarea id="branch-message" maxLength={2000} value={branch.text} onChange={e=>setBranch({...branch,text:e.target.value})}/><div className="settings-actions"><button className="btn secondary" disabled={busy} onClick={()=>setBranch(null)}>Cancel</button><button className="btn primary" disabled={busy||stopped||!branch.text.trim()} onClick={()=>void makeBranch()}>Confirm private branch</button></div></section></div>}
    {deleteId&&<div className="modal-wrap"><section role="dialog" aria-modal="true" aria-labelledby="session-delete-title" className="modal"><h2 id="session-delete-title">Delete this session?</h2><p>Remove this conversation and its saved messages. Separate tasks and artifacts are unaffected.</p><div className="settings-actions"><button className="btn secondary" onClick={()=>setDeleteId(null)}>Cancel</button><button className="btn danger" disabled={busy} onClick={()=>void remove()}>Confirm session delete</button></div></section></div>}
  </section>
}
export function ProfilePanel({token,request}:Pick<Props,"token"|"request">) {
 const [profile,setProfile]=useState<Profile|null>(null),[prefs,setPrefs]=useState<Preferences|null>(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState(""),[notice,setNotice]=useState("");
 useEffect(()=>{void Promise.all([request<Profile>("/api/profile",token),request<Preferences>("/api/profile/preferences",token)]).then(([p,r])=>{setProfile(p);setPrefs(r)}).catch(e=>setError(err(e)))},[request,token]);
 const save=async(e:React.FormEvent)=>{e.preventDefault();if(!profile)return;setBusy(true);setError("");setNotice("");try{setProfile(await request<Profile>("/api/profile",token,{method:"POST",body:JSON.stringify(profile)}));setNotice("Profile saved locally.")}catch(e){setError(err(e))}finally{setBusy(false)}};
 const savePrefs=async(e:React.FormEvent)=>{e.preventDefault();if(!prefs)return;setBusy(true);setError("");setNotice("");try{setPrefs(await request<Preferences>("/api/profile/preferences",token,{method:"POST",body:JSON.stringify(prefs)}));setNotice("Preferences saved locally.")}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><h2>Local profile</h2><span className="tag">Private</span></div>{error&&<div role="alert" className="notice error">{error}</div>}{notice&&<div role="status" className="notice">{notice}</div>}{profile?<form className="profile-form" onSubmit={save}><label htmlFor="profile-name">Name</label><input id="profile-name" value={profile.name} maxLength={80} onChange={e=>setProfile({...profile,name:e.target.value})}/><label htmlFor="profile-language">Preferred language</label><select id="profile-language" value={profile.language} onChange={e=>setProfile({...profile,language:e.target.value})}><option>English</option><option>Hindi</option><option>Hinglish</option></select><label htmlFor="profile-timezone">Time zone (IANA)</label><input id="profile-timezone" value={profile.timezone} maxLength={60} onChange={e=>setProfile({...profile,timezone:e.target.value})}/><button className="btn primary" disabled={busy}>Save profile</button></form>:<p>Loading profile from the local service.</p>}
 {prefs&&<form className="profile-form" onSubmit={savePrefs}><h3>Reply and working preferences</h3><p className="fine">Enumerated tone and style influence optional local model replies only. Working hours are stored privately for reference in your chosen time zone; they do not autonomously schedule or send anything.</p><label htmlFor="reply-style">Reply style</label><select id="reply-style" value={prefs.reply_style} onChange={e=>setPrefs({...prefs,reply_style:e.target.value})}><option value="concise">Concise</option><option value="balanced">Balanced</option><option value="detailed">Detailed</option></select><label htmlFor="reply-tone">Reply tone</label><select id="reply-tone" value={prefs.tone} onChange={e=>setPrefs({...prefs,tone:e.target.value})}><option value="neutral">Neutral</option><option value="friendly">Friendly</option><option value="professional">Professional</option></select><label className="check-row"><input type="checkbox" checked={prefs.working_hours!==null} onChange={e=>setPrefs({...prefs,working_hours:e.target.checked?{start:"09:00",end:"18:00",days:["Mon","Tue","Wed","Thu","Fri"]}:null})}/> Set preferred working hours</label>
 {prefs.working_hours&&<><label htmlFor="working-start">Working start</label><input id="working-start" type="time" value={prefs.working_hours.start} onChange={e=>setPrefs({...prefs,working_hours:{...prefs.working_hours!,start:e.target.value}})}/><label htmlFor="working-end">Working end</label><input id="working-end" type="time" value={prefs.working_hours.end} onChange={e=>setPrefs({...prefs,working_hours:{...prefs.working_hours!,end:e.target.value}})}/><div className="settings-actions">{["Mon","Tue","Wed","Thu","Fri","Sat","Sun"].map(day=><label className="check-row" key={day}><input type="checkbox" checked={prefs.working_hours!.days.includes(day)} onChange={e=>setPrefs({...prefs,working_hours:{...prefs.working_hours!,days:e.target.checked?[...prefs.working_hours!.days,day]:prefs.working_hours!.days.filter(d=>d!==day)}})}/>{day}</label>)}</div></>}
 <button className="btn primary" disabled={busy}>Save reply and working preferences</button></form>}</section>
}

type LabStatus={available:boolean;scope:unknown;takeover:unknown};
type LabResult={title:string;filled:unknown;submitted:boolean;receipt:unknown;rendered:unknown;approval_token:string|null};
export function BrowserLab({token,request,stopped}:Pick<Props,"token"|"request"|"stopped">) {
 const [status,setStatus]=useState<LabStatus|null>(null);const [result,setResult]=useState<LabResult|null>(null);const [text,setText]=useState("Synthetic fixture test");const [busy,setBusy]=useState(false);const [error,setError]=useState("");const [confirm,setConfirm]=useState(false);const [approvalToken,setApprovalToken]=useState<string|null>(null);const [approvedText,setApprovedText]=useState("");
 useEffect(()=>{void request<LabStatus>("/api/browser-lab/status",token).then(setStatus).catch(e=>setError(err(e)))},[request,token]);
 const run=async(submit:boolean)=>{const input=text.trim();if(submit&&(!approvalToken||approvedText!==input))return;setBusy(true);setError("");setResult(null);setConfirm(false);try{const response=await request<LabResult>("/api/browser-lab/run",token,{method:"POST",body:JSON.stringify({text:input,...(submit?{approval:approvalToken}:{})})});setResult(response);setApprovalToken(response.approval_token);setApprovedText(input)}catch(e){setError(err(e));setApprovalToken(null)}finally{setBusy(false)}};
 const value=(v:unknown)=>typeof v==="string"?v:JSON.stringify(v,null,2)??"Not reported";
 return <section className="panel"><div className="panel-title"><div><span className="eyebrow">CONTROLLED BROWSER EXERCISE</span><h2>Browser fixture lab</h2></div><span className="tag">{status?.available?"Available":"Unavailable"}</span></div><p>Use only sample text. This isolated synthetic form is not a real website, external account, or general-purpose browser automation.</p>{error&&<div role="alert" className="notice error">{error}</div>}{status&&<dl className="diagnostics"><dt>Scope</dt><dd>{value(status.scope)}</dd><dt>Takeover</dt><dd>{value(status.takeover)}</dd></dl>}<label htmlFor="fixture-text">Synthetic fixture text</label><input id="fixture-text" value={text} onChange={e=>{setText(e.target.value);setApprovalToken(null);setResult(null)}} maxLength={120} disabled={busy||stopped}/><div className="settings-actions"><button className="btn secondary" disabled={!status?.available||!text.trim()||busy||stopped} onClick={()=>void run(false)}>Fill synthetic form</button><button className="btn primary" disabled={!status?.available||!approvalToken||approvedText!==text.trim()||busy||stopped} onClick={()=>setConfirm(true)}>Review synthetic submission</button></div>{result&&<article className="record"><h3>{result.title}</h3><dl className="diagnostics"><dt>Filled</dt><dd>{value(result.filled)}</dd><dt>Submitted</dt><dd>{result.submitted?"Yes":"No"}</dd><dt>Receipt</dt><dd>{value(result.receipt)}</dd></dl><pre className="result">{value(result.rendered)}</pre></article>}{confirm&&<div className="modal-wrap"><section className="modal" role="dialog" aria-modal="true" aria-labelledby="fixture-approve"><h2 id="fixture-approve">Submit synthetic fixture?</h2><p>This will submit only the local test form with the following previously previewed sample text. Approval expires after 120 seconds:</p><pre className="result">{text}</pre><div className="settings-actions"><button className="btn secondary" onClick={()=>setConfirm(false)}>Cancel</button><button className="btn primary" disabled={busy||stopped} onClick={()=>void run(true)}>Confirm synthetic submission</button></div></section></div>}</section>
}

type Connector={id:string;name:string;status:string;scope:string;operations:string[];approval:string;external:boolean};
type Skill={id:string;title:string;version:string;description:string;required_tools:string[];inputs:string[];permissions:string};
type Preview={steps:{text:string;kind:string}[];approval_required:true;executed:false;notice:string};
export function RegistryPanel({token,request,stopped,onPlan}:Pick<Props,"token"|"request"|"stopped">&{onPlan:(steps:string[])=>void}) {
 const [connectors,setConnectors]=useState<Connector[]>([]);const [skills,setSkills]=useState<Skill[]>([]);
 const [note,setNote]=useState("");const [skillNote,setSkillNote]=useState("");const [error,setError]=useState("");const [id,setId]=useState("");
 const [title,setTitle]=useState("");const [body,setBody]=useState("");const [preview,setPreview]=useState<Preview|null>(null);const [busy,setBusy]=useState(false);
 useEffect(()=>{void Promise.all([request<{connectors:Connector[];note:string}>("/api/registry",token),request<{skills:Skill[];note:string}>("/api/skills",token)]).then(([r,s])=>{setConnectors(r.connectors);setNote(r.note);setSkills(s.skills);setSkillNote(s.note);setId(s.skills[0]?.id??"")}).catch(e=>setError(err(e)))},[token,request]);
 const choose=skills.find(s=>s.id===id);
 const prepare=async(e:React.FormEvent)=>{e.preventDefault();setError("");setPreview(null);setBusy(true);try{const p=await request<Preview>(`/api/skills/${encodeURIComponent(id)}/preview`,token,{method:"POST",body:JSON.stringify({title,body})});setPreview(p)}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <><section className="panel"><div className="panel-title"><h2>Connector registry</h2><span className="tag">Reported by local service</span></div>{error&&<div role="alert" className="notice error">{error}</div>}<p>{note||"Loading connector registry…"}</p><div className="registry-grid">{connectors.map(c=><article className="record" key={c.id}><div className="record-head"><strong>{c.name}</strong><span className="chip">{c.status.replaceAll("_"," ")}</span></div><p>{c.scope}</p><p className="fine">Approval: {c.approval}</p>{c.operations.length>0&&<p className="fine">Operations: {c.operations.join(", ")}</p>}</article>)}</div></section><section className="panel"><div className="panel-title"><h2>Built-in skills</h2><span className="tag">Reviewed templates</span></div><p>{skillNote||"Loading skills…"}</p>{skills.length>0&&<form className="profile-form" onSubmit={prepare}><label htmlFor="skill-select">Choose skill</label><select id="skill-select" value={id} onChange={e=>{setId(e.target.value);setPreview(null)}}>{skills.map(s=><option key={s.id} value={s.id}>{s.title} · v{s.version}</option>)}</select>{choose&&<p>{choose.description}<br/><small>Permissions: {choose.permissions}</small></p>}<label htmlFor="skill-title">Skill title</label><input id="skill-title" maxLength={80} required value={title} onChange={e=>{setTitle(e.target.value);setPreview(null)}}/><label htmlFor="skill-body">Skill content</label><textarea id="skill-body" maxLength={700} required value={body} onChange={e=>{setBody(e.target.value);setPreview(null)}}/><button className="btn primary" disabled={busy||stopped||!title.trim()||!body.trim()}>Preview skill steps</button></form>}{preview&&<div className="record"><h3>Exact preview · Not executed</h3><p>{preview.notice}</p>{preview.steps.map((s,i)=><div className="workflow-step" key={i}><span className="eyebrow">Step {i+1} · {s.kind}</span><pre className="result">{s.text}</pre></div>)}<button className="btn primary" disabled={stopped} onClick={()=>onPlan(preview.steps.map(s=>s.text))}>Review in workflow planner</button></div>}</section></>
}

type NavigationPreview={url:string;host:string;path:string;method:"GET";approval_token:string;expires_seconds:number;mode:string;network_used:boolean};
type NavigationRead={url:string;title:string;excerpt:string;fetched_at_utc:string;status:string;untrusted_content:boolean;mode:string;interactive:boolean;subresources_loaded:boolean;content_trust:string};
export function NavigationReader({token,request,stopped}:Pick<Props,"token"|"request"|"stopped">){
 const [url,setUrl]=useState("");const [preview,setPreview]=useState<NavigationPreview|null>(null);const [result,setResult]=useState<NavigationRead|null>(null);const [error,setError]=useState("");const [busy,setBusy]=useState(false);
 useEffect(()=>{if(stopped)setPreview(null)},[stopped]);
 const prepare=async(e:React.FormEvent)=>{e.preventDefault();if(stopped||busy||!url.trim())return;setBusy(true);setError("");setPreview(null);setResult(null);try{setPreview(await request<NavigationPreview>("/api/browser-lab/navigation/preview",token,{method:"POST",body:JSON.stringify({url:url.trim()})}))}catch(e){setError(err(e))}finally{setBusy(false)}};
 const read=async()=>{if(!preview||stopped||busy)return;const exact=preview;setPreview(null);setBusy(true);setError("");try{setResult(await request<NavigationRead>("/api/browser-lab/navigation/read",token,{method:"POST",body:JSON.stringify({url:exact.url,approval_token:exact.approval_token})}))}catch(e){setError(err(e))}finally{setBusy(false)}};
 return <section className="panel"><div className="panel-title"><div><span className="eyebrow">SCOPED PUBLIC READ</span><h2>Read a public URL</h2></div><span className="tag">Read-only text</span></div><p>Preview an exact HTTPS target, then approve one GET request. No website controls, sign-ins, forms, images, scripts or external subresources are loaded.</p>{error&&<div role="alert" className="notice error">{error}</div>}<form className="profile-form" onSubmit={prepare}><label htmlFor="nav-read-url">Public HTTPS URL</label><input id="nav-read-url" value={url} maxLength={2048} onChange={e=>{setUrl(e.target.value);setPreview(null);setResult(null)}} disabled={busy||stopped} placeholder="https://www.iana.org/"/><button className="btn secondary" disabled={busy||stopped||!url.trim()}>Preview URL target</button></form>{preview&&<article className="record"><h3>Exact GET target</h3><p className="prewrap">{preview.url}</p><p>Approval expires in {preview.expires_seconds} seconds. Preview did not fetch the page.</p><button className="btn primary" disabled={busy||stopped} onClick={()=>void read()}>Approve public read</button></article>}{result&&<article className="record"><div className="record-head"><span className="chip">{result.status}</span><span className="tag">Untrusted text</span></div><h3>{result.title}</h3><p className="prewrap">{result.url}</p><pre className="result">{result.excerpt}</pre><p className="fine">Fetched {stamp(result.fetched_at_utc)}. Content shown as inert text, no instructions executed.</p></article>}</section>
}
