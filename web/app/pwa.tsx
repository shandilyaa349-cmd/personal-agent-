"use client";
import {useEffect,useState} from "react";
type InstallEvent=Event & {prompt:()=>Promise<void>;userChoice:Promise<{outcome:string}>};
let pendingInstall:InstallEvent|null=null;
export function InstallPanel(){
 const [prompt,setPrompt]=useState<InstallEvent|null>(pendingInstall);
 const [status,setStatus]=useState("");
 useEffect(()=>{
   if(window.matchMedia("(display-mode: standalone)").matches)setStatus("Running as installed app");
   const onPrompt=()=>setPrompt(pendingInstall);
   const onInstalled=()=>{setPrompt(null);setStatus("App installed")};
   window.addEventListener("personal-agent-install-ready",onPrompt);window.addEventListener("appinstalled",onInstalled);
   return()=>{window.removeEventListener("personal-agent-install-ready",onPrompt);window.removeEventListener("appinstalled",onInstalled)};
 },[]);
 return <section className="panel"><div className="panel-title"><h2>Install on this device</h2><span className="tag">Local only</span></div><p>This app can be installed using a compatible browser. Authentication remains in memory; only a public offline fallback is cached. Phone access requires a separate secure pairing process.</p>{status&&<p role="status">{status}</p>}<button className="btn primary" disabled={!prompt} onClick={()=>{if(prompt)void prompt.prompt().then(()=>prompt.userChoice).then(choice=>{setStatus(choice.outcome==="accepted"?"Install accepted":"Install dismissed");pendingInstall=null;setPrompt(null)}).catch(()=>setStatus("Install prompt unavailable"))}}>Install app</button>{!prompt&&!status&&<p className="fine">If this browser does not offer an install prompt, use its install or add-to-home-screen menu when available.</p>}</section>
}
export function PwaRegistration(){
 useEffect(()=>{
   const onPrompt=(event:Event)=>{event.preventDefault();pendingInstall=event as InstallEvent;window.dispatchEvent(new Event("personal-agent-install-ready"))};
   const onInstalled=()=>{pendingInstall=null;window.dispatchEvent(new Event("personal-agent-install-ready"))};
   window.addEventListener("beforeinstallprompt",onPrompt);window.addEventListener("appinstalled",onInstalled);
   if("serviceWorker" in navigator&&window.isSecureContext)void navigator.serviceWorker.register("/sw.js",{scope:"/"}).catch(()=>{});
   return()=>{window.removeEventListener("beforeinstallprompt",onPrompt);window.removeEventListener("appinstalled",onInstalled)};
 },[]);
 return null;
}
