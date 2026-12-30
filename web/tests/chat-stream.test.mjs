import test from "node:test";
import assert from "node:assert/strict";
import {consumeSSE} from "../app/chat-stream.ts";
const encoder=new TextEncoder();
function response(chunks,status=200,headers={"content-type":"text/event-stream"}){
 const stream=new ReadableStream({start(c){for(const chunk of chunks)c.enqueue(chunk);c.close()}});
 return new Response(stream,{status,headers});
}
test("SSE reconstructs split CRLF and multibyte UTF-8",async()=>{
 const bytes=encoder.encode('event: start\r\ndata: {"session_id":"abc"}\r\n\r\nevent: delta\r\ndata: {"text":"नमस्ते"}\r\n\r\nevent: done\r\ndata: {"model_status":"completed"}\r\n\r\n');
 const chunks=Array.from(bytes,b=>Uint8Array.of(b));const events=[];
 await consumeSSE(response(chunks),e=>events.push(e));
 assert.deepEqual(events.map(e=>e.event),["start","delta","done"]);assert.equal(events[1].data.text,"नमस्ते");
});
test("missing terminal event rejects instead of claiming completion",async()=>{
 await assert.rejects(consumeSSE(response([encoder.encode('event: delta\ndata: {"text":"partial"}\n\n')]),()=>{}),/before a verified result/);
});
test("unexpected HTTP and content types reject",async()=>{
 await assert.rejects(consumeSSE(response([encoder.encode('{"detail":"Permission denied"}')],403,{"content-type":"application/json"}),()=>{}),/Permission denied/);
 await assert.rejects(consumeSSE(response([],200,{"content-type":"text/html"}),()=>{}),/did not return/);
});
test("malformed and oversized events reject",async()=>{
 await assert.rejects(consumeSSE(response([encoder.encode("event: done\ndata: broken\n\n")]),()=>{}));
 await assert.rejects(consumeSSE(response([encoder.encode("x".repeat(65537))]),()=>{}),/exceeds local limit/);
});
test("events after completion reject",async()=>{
 await assert.rejects(consumeSSE(response([encoder.encode('event: done\ndata: {}\n\nevent: delta\ndata: {"text":"late"}\n\n')]),()=>{}),/after terminal/);
});
