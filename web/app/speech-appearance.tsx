"use client";
import { useEffect,useRef,useState } from "react";
import type { RequestFn } from "./workbench";
type Appearance={avatar:string;voice:string};
type Inventory={available:boolean;voices:{name:string;language:string}[];recognizers:{id:string;language:string}[]};
type SpeechResult={wav:string;duration_seconds:number;sha256:string;played:boolean};
type Recognition={text:string;confidence:number;recognized:boolean;provider:string};
const encoded=(bytes:Uint8Array)=>{let s="";for(let i=0;i<bytes.length;i+=32768)s+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(s)};
const post=(body:unknown):RequestInit=>({method:"POST",body:JSON.stringify(body)});
async function audioToPCM(blob:Blob):Promise<string>{
 const context=new AudioContext();
 try{
  const input=await context.decodeAudioData(await blob.arrayBuffer());
  const rate=16000,n=Math.min(Math.floor(input.duration*rate),rate*12);
  if(n<1)throw new Error("No captured audio");
  const bytes=new ArrayBuffer(44+n*2),v=new DataView(bytes),put=(o:number,s:string)=>[...s].forEach((c,i)=>v.setUint8(o+i,c.charCodeAt(0)));
  put(0,"RIFF");v.setUint32(4,36+n*2,true);put(8,"WAVE");put(12,"fmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);v.setUint32(24,rate,true);v.setUint32(28,rate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);put(36,"data");v.setUint32(40,n*2,true);
  const data=input.getChannelData(0);
  for(let i=0;i<n;i++){const s=i*input.sampleRate/rate,j=Math.min(data.length-1,Math.floor(s)),k=Math.min(data.length-1,j+1),x=Math.max(-1,Math.min(1,data[j]+(data[k]-data[j])*(s-j)));v.setInt16(44+i*2,x<0?x*32768:x*32767,true)}
  return encoded(new Uint8Array(bytes));
 }finally{await context.close()}
}
export function SpeechAppearancePanel({token,request,stopped}:{token:string;request:RequestFn;stopped:boolean}){
 const [look,setLook]=useState<Appearance>({avatar:"orbit",voice:""}),[inventory,setInventory]=useState<Inventory|null>(null),[recognizer,setRecognizer]=useState(""),[text,setText]=useState(""),[wav,setWav]=useState(""),[capture,setCapture]=useState(false),[audio,setAudio]=useState<SpeechResult|null>(null),[result,setResult]=useState<Recognition|null>(null),[busy,setBusy]=useState(false),[notice,setNotice]=useState(""),[error,setError]=useState("");
 const rec=useRef<MediaRecorder|null>(null),stream=useRef<MediaStream|null>(null),timer=useRef<number|null>(null),gen=useRef(0),alive=useRef(true);
 const haltCapture=()=>{if(timer.current!==null){window.clearTimeout(timer.current);timer.current=null}if(rec.current&&rec.current.state!=="inactive")rec.current.stop();stream.current?.getTracks().forEach(t=>t.stop());stream.current=null;rec.current=null;setCapture(false)};
 useEffect(()=>{alive.current=true;void request<Appearance>("/api/profile/appearance",token).then(a=>{if(alive.current)setLook(a)}).catch(()=>{});return()=>{alive.current=false;gen.current++;haltCapture()}},[token,request]);
 useEffect(()=>{if(stopped){gen.current++;haltCapture();setWav("");setAudio(null);setResult(null);setText("")}},[stopped]);
 useEffect(()=>{const onHidden=()=>{if(document.hidden&&rec.current){gen.current++;haltCapture();setWav("");setNotice("Microphone recording stopped when the tab was hidden.")}};document.addEventListener("visibilitychange",onHidden);return()=>document.removeEventListener("visibilitychange",onHidden)},[]);
 const run=async(f:(n:number)=>Promise<void>)=>{if(busy||stopped)return;const n=++gen.current;setBusy(true);setError("");setNotice("");try{await f(n)}catch(e){if(alive.current&&n===gen.current)setError(e instanceof Error?e.message:"Offline speech failed")}finally{if(alive.current)setBusy(false)}};
 const inspect=()=>void run(async n=>{const v=await request<Inventory>("/api/speech/inventory",token);if(n===gen.current){setInventory(v);setRecognizer(v.recognizers[0]?.id??"");setNotice(v.available?"Installed local capabilities detected.":"No installed Windows speech provider.")}});
 const saveLook=()=>void run(async n=>{const v=await request<Appearance>("/api/profile/appearance",token,post({...look,confirm:true}));if(n===gen.current){setLook(v);window.dispatchEvent(new CustomEvent("personal-agent-appearance",{detail:v.avatar}));setNotice("Appearance and voice saved.")}});
 const startCapture=()=>void run(async n=>{if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw new Error("Microphone browser support unavailable");setWav("");setResult(null);const s=await navigator.mediaDevices.getUserMedia({audio:true,video:false});if(n!==gen.current||!alive.current){s.getTracks().forEach(t=>t.stop());return}stream.current=s;
 try{const m=new MediaRecorder(s);rec.current=m;const parts:Blob[]=[];m.ondataavailable=e=>parts.push(e.data);m.onstop=()=>{void (async()=>{try{const data=await audioToPCM(new Blob(parts,{type:m.mimeType}));if(alive.current&&n===gen.current){setWav(data);setNotice("Recording ready. Transcribe only when you choose.")}}catch{if(alive.current&&n===gen.current)setError("Local audio conversion failed")}finally{s.getTracks().forEach(t=>t.stop())}})()};m.start();setCapture(true);timer.current=window.setTimeout(haltCapture,12000)}catch(e){s.getTracks().forEach(t=>t.stop());throw e}});
 const cancel=()=>{gen.current++;haltCapture();setWav("");setAudio(null);setResult(null);setNotice("Local speech cancelled; no audio retained.");void request("/api/speech/cancel",token,post({})).catch(()=>{})};
 return <section className="panel"><div className="panel-title"><h2>Appearance & offline voice</h2><span className="tag">Local only</span></div><p>Choose an original character and an installed Windows voice. No cloud speech service. Microphone capture is optional, visible and limited to twelve seconds.</p>
 <label>Assistant character<select aria-label="Assistant character" value={look.avatar} disabled={busy||stopped} onChange={e=>setLook({...look,avatar:e.target.value})}><option value="orbit">Orbit</option><option value="leaf">Leaf</option><option value="ember">Ember</option></select></label>
 <button className="btn secondary small" disabled={busy||stopped} onClick={inspect}>Detect installed speech voices</button>
 <label>Offline voice<select aria-label="Offline voice" value={look.voice} disabled={busy||stopped} onChange={e=>setLook({...look,voice:e.target.value})}><option value="">No spoken voice</option>{look.voice&&!inventory?.voices.some(v=>v.name===look.voice)&&<option value={look.voice}>{look.voice} (saved)</option>}{inventory?.voices.map(v=><option key={v.name} value={v.name}>{v.name} ({v.language})</option>)}</select></label>
 <button className="btn primary" onClick={saveLook} disabled={stopped||busy}>Save appearance and voice</button>
 <label>Text to speak (optional)<textarea value={text} maxLength={250} disabled={busy||stopped} onChange={e=>setText(e.target.value)}/></label><button className="btn secondary" disabled={stopped||busy||!text.trim()||!look.voice} onClick={()=>void run(async n=>{const v=await request<SpeechResult>("/api/speech/synthesize",token,post({text,confirm:true}));if(n===gen.current)setAudio(v)})}>Generate offline speech</button>
 {audio&&<article className="record"><p>Generated {audio.duration_seconds}s PCM audio. Play manually if desired. SHA-256: {audio.sha256}</p><audio controls preload="none" src={"data:audio/wav;base64,"+audio.wav}/></article>}
 <label>Offline recognizer<select aria-label="Offline recognizer" value={recognizer} disabled={busy||stopped} onChange={e=>setRecognizer(e.target.value)}><option value="">Detect installed recognizers first</option>{inventory?.recognizers.map(v=><option key={v.id} value={v.id}>{v.language} ({v.id})</option>)}</select></label>
 <button className="btn secondary" disabled={busy||stopped||capture||!recognizer} onClick={startCapture}>Record up to 12 seconds</button> {capture&&<button className="btn danger" onClick={haltCapture}>Stop microphone recording</button>}
 {capture&&<p role="status">Microphone is recording; recording stops automatically.</p>}
 <label>Or select your own PCM WAV (up to 20s)<input type="file" accept="audio/wav,.wav" disabled={busy||capture||stopped||!recognizer} onChange={e=>{const f=e.target.files?.[0];if(!f)return;if(f.size>2000000){setError("WAV exceeds 2 MB");return}const version=gen.current;void f.arrayBuffer().then(b=>{if(!alive.current||version!==gen.current)return;setWav(encoded(new Uint8Array(b)));setResult(null);setNotice("WAV ready for explicit review.")})}}/></label>
 <button className="btn primary" disabled={stopped||busy||capture||!wav||!recognizer} onClick={()=>void run(async n=>{const v=await request<Recognition>("/api/speech/transcribe",token,post({wav,recognizer,confirm:true}));if(n===gen.current){setResult(v);setWav("")}})}>Transcribe locally (no automatic send)</button>
 <button className="btn secondary" onClick={cancel}>Cancel and discard audio</button>
 {result&&<article className="record"><h3>Local transcript for review</h3><p>{result.recognized?result.text:"No confident speech recognized. Try text input."}</p><small>Recognition confidence {Math.round(result.confidence*100)}%. No task was sent.</small></article>}{notice&&<p role="status">{notice}</p>}{error&&<p role="alert" className="notice error">{error}</p>}</section>
}
