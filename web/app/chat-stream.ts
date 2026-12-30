/** Strict, bounded parser for the local session SSE contract. */
export type StreamEvent = {event:string; data:Record<string,unknown>};
export async function consumeSSE(response:Response, onEvent:(event:StreamEvent)=>void):Promise<void> {
  if(!response.ok) {
    const value=await response.json().catch(()=>null);
    throw new Error(typeof value?.detail==="string"?value.detail:`Chat request failed (${response.status})`);
  }
  if(!response.body || !response.headers.get("content-type")?.includes("text/event-stream"))
    throw new Error("Local chat service did not return an event stream");
  const reader=response.body.getReader(); const decoder=new TextDecoder();
  let buffer=""; let terminal=false;
  function dispatch(frame:string){
    let event="message";const values:string[]=[];
    for(const line of frame.split(/\r?\n/)){
      if(line.startsWith("event:"))event=line.slice(6).trim();
      else if(line.startsWith("data:"))values.push(line.slice(5).replace(/^ /,""));
    }
    if(!values.length)return;
    const data:unknown=JSON.parse(values.join("\n"));
    if(!data||typeof data!=="object"||Array.isArray(data))throw new Error("Invalid chat event");
    if(terminal)throw new Error("Chat events received after terminal event");
    if(event==="done"||event==="error")terminal=true;
    onEvent({event,data:data as Record<string,unknown>});
  }
  try {
    while(true){
      const {done,value}=await reader.read();
      buffer+=decoder.decode(value,{stream:!done});
      let match:RegExpMatchArray|null;
      while((match=buffer.match(/\r?\n\r?\n/))){
        const offset=match.index??0;const frame=buffer.slice(0,offset);
        buffer=buffer.slice(offset+match[0].length);
        if(frame.length>65536)throw new Error("Chat event exceeds local limit");
        dispatch(frame);
      }
      if(buffer.length>65536)throw new Error("Chat event exceeds local limit");
      if(done)break;
    }
    if(buffer.trim())dispatch(buffer);
    if(!terminal)throw new Error("Chat stream ended before a verified result");
  }finally{
    // Release transport and signal disconnect to server in parsing/error paths.
    await reader.cancel().catch(()=>{});reader.releaseLock();
  }
}
