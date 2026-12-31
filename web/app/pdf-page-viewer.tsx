"use client";
import {useEffect,useRef,useState} from "react";
import type {PDFDocumentProxy,RenderTask,PDFDocumentLoadingTask} from "pdfjs-dist";

/** Render registered generated PDF bytes only. No document actions, links or HTML. */
export function PdfPageViewer({bytes}:{bytes:ArrayBuffer}){
 const [open,setOpen]=useState(false),[doc,setDoc]=useState<PDFDocumentProxy|null>(null),[page,setPage]=useState(1),[zoom,setZoom]=useState(0),[status,setStatus]=useState(""),[error,setError]=useState("");
 const canvas=useRef<HTMLCanvasElement|null>(null);
 useEffect(()=>{
  if(!open)return;
  let active=true,loader:PDFDocumentLoadingTask|null=null;
  setDoc(null);setPage(1);setError("");setStatus("Loading verified generated PDF pages...");
  void (async()=>{
   try{
    const pdfjs=await import("pdfjs-dist");
    if(!active)return;
    pdfjs.GlobalWorkerOptions.workerSrc="/vendor/pdf.worker.min.mjs";
    loader=pdfjs.getDocument({data:new Uint8Array(bytes.slice(0)),enableXfa:false,useWasm:false,disableRange:true,standardFontDataUrl:window.location.origin+"/vendor/standard_fonts/",disableAutoFetch:true,disableStream:true,useSystemFonts:true,stopAtErrors:true,maxImageSize:2000000});
    const loaded=await loader.promise;
    if(!active)return;
    if(loaded.numPages<1||loaded.numPages>100){await loader.destroy();throw new Error("PDF exceeds the 100-page viewer limit")}
    setDoc(loaded);
   }catch(e){if(active){setError(e instanceof Error?e.message:"PDF unavailable");setStatus("")}}
  })();
  return()=>{active=false;if(loader)void loader.destroy().catch(()=>{})}
 },[bytes,open]);
 useEffect(()=>{
  if(!doc||!open||!canvas.current)return;
  let active=true,render:RenderTask|null=null;
  const target=canvas.current;setStatus("Rendering page...");setError("");
  void (async()=>{
   try{
    const selected=await doc.getPage(page);if(!active)return;
    const basic=selected.getViewport({scale:1});
    const scale=Math.min((zoom||100)/100,1800/Math.max(basic.width,basic.height));
    const viewport=selected.getViewport({scale});
    target.width=Math.ceil(viewport.width);target.height=Math.ceil(viewport.height);
    render=selected.render({canvas:target,viewport,background:"rgb(255,255,255)"});
    await render.promise;
    if(active)setStatus("Page "+page+" of "+doc.numPages+" rendered");
   }catch(e){if(active){setError(e instanceof Error?e.message:"Page render failed");setStatus("")}}
  })();
  return()=>{active=false;if(render)render.cancel()}
 },[doc,page,zoom,open]);
 return <details className="pdf-page-viewer" onToggle={e=>setOpen(e.currentTarget.open)}>
  <summary>Open browser PDF preview</summary>
  <p className="fine">Actual generated PDF page rendering. No links, scripts, attachments or document actions are enabled.</p>
  {open&&<><div className="settings-actions"><button className="btn secondary small" disabled={!doc||page<=1} onClick={()=>setPage(n=>n-1)}>Previous page</button><button className="btn secondary small" disabled={!doc||page>=doc.numPages} onClick={()=>setPage(n=>n+1)}>Next page</button><label>Zoom <select aria-label="PDF zoom" value={zoom} onChange={e=>setZoom(Number(e.target.value))}><option value={0}>Fit width</option><option value={75}>75%</option><option value={100}>100%</option><option value={150}>150%</option></select></label></div>{status&&<p role="status" className="fine">{status}</p>}{error&&<p role="alert" className="notice error">{error}. The verified text and download remain available.</p>}<div className="pdf-canvas-wrap"><canvas style={{maxWidth:zoom===0?"100%":"none",width:zoom===0?"100%":undefined}} ref={canvas} role="img" aria-label="Rendered PDF page" hidden={!!error||!doc}/></div></>}
 </details>
}
