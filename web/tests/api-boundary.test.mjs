import {createServer} from "node:http";
import test from "node:test";
import assert from "node:assert/strict";
import {request,validDashboard,validHealth,stoppedFromReceipts} from "../app/api-boundary.ts";

const goodDashboard={
 stopped:false,
 tasks:[{id:"task",text:"Review",kind:"workflow",status:"awaiting_approval",result:null,created_at:"2026-01-01",due_at:null,
   steps:[{index:0,text:"Inspect",kind:"note",status:"pending",result:null,approval_target:null}]}],
 memory:[{id:"m",text:"Synthetic",created_at:"2026-01-01",enabled:true}],
 events:[{id:"e",kind:"task",message:"Synthetic event",created_at:"2026-01-01"}],
 artifacts:[{id:"a",task_id:"task",name:"report.docx",mime_type:"application/octet-stream",size:45,created_at:"2026-01-01"}],
 schedules:[{id:"s",expression:"09:00",due_at:"2026-01-01",enabled:1,last_run:null}],
 workspace_files:[{path:"projects/note.txt",size:10}],
 goals:[{id:"g",title:"Goal",status:"approved",enabled:true,daily_at_utc:null,next_due:null,last_run:null,runs:[]}]
};
const health={status:"ok",mode:"deterministic-local",stopped:true,model_provider:"llama.cpp",model_status:"responded"};

test("dashboard and health guards reject malformed values, preserve legitimate optional fields",()=>{
 assert.equal(validDashboard(goodDashboard),true);
 assert.equal(validDashboard({stopped:false,tasks:[],memory:[],events:[]}),true);
 assert.equal(validHealth(health),true);
 for(const bad of [null,[],{}, {...goodDashboard,stopped:"false"},{...goodDashboard,tasks:{bad:true}},
   {...goodDashboard,tasks:[{...goodDashboard.tasks[0],status:null}]},{...goodDashboard,tasks:[{...goodDashboard.tasks[0],steps:{}}]},
   {...goodDashboard,memory:null},{...goodDashboard,events:[null]},{...goodDashboard,artifacts:[{...goodDashboard.artifacts[0],size:-1}]},
   {...goodDashboard,goals:[{...goodDashboard.goals[0],runs:"bad"}]}])assert.equal(validDashboard(bad),false,JSON.stringify(bad));
 for(const bad of [null,{}, {...health,stopped:"true"},{...health,model_provider:"unverified-external"}])assert.equal(validHealth(bad),false);
});
test("a fresh stop receipt cannot be masked by stale dashboard",()=>{
 assert.equal(stoppedFromReceipts({stopped:false},{stopped:true}),true);
 assert.equal(stoppedFromReceipts({stopped:true},{stopped:false}),true);
 assert.equal(stoppedFromReceipts({stopped:false},{stopped:false}),false);
 assert.equal(stoppedFromReceipts(null,{stopped:true}),true);
});

test("real local HTTP boundary rejects invalid envelopes, redirect and absolute/unscoped targets",async()=>{
 let requests=[];
 const server=createServer((req,res)=>{
   let body="";
   req.on("data",chunk=>body+=chunk);
   req.on("end",()=>{
     requests.push({path:req.url,authorization:req.headers.authorization,body});
     if(req.url==="/api/redirect"){res.statusCode=307;res.setHeader("location","/outside-api");res.end();return;}
     if(req.url==="/api/html"){res.setHeader("content-type","text/html");res.end("<html>fake</html>");return;}
     res.setHeader("content-type","application/json; charset=utf-8");
     if(req.url==="/api/dashboard")res.end(JSON.stringify(goodDashboard));
     else if(req.url==="/api/dashboard?bad=true")res.end(JSON.stringify({...goodDashboard,tasks:{bad:true}}));
     else if(req.url==="/api/health")res.end(JSON.stringify(health));
     else if(req.url==="/api/health?bad=true")res.end(JSON.stringify({...health,stopped:"true"}));
     else if(req.url==="/api/invalid-json")res.end("{");
     else if(req.url==="/api/forbidden"){res.statusCode=403;res.end(JSON.stringify({detail:"Denied by owner"}))}
     else res.end('{"ok":true}');
   });
 });
 await new Promise(resolve=>server.listen(0,"127.0.0.1",resolve));
 const origin="http://127.0.0.1:"+server.address().port;
 const realFetch=globalThis.fetch;
 // Resolve relative requests just as the browser does; response bytes, status,
 // authorization header and redirect behavior still travel through real HTTP.
 globalThis.fetch=(path,init)=>realFetch(new URL(path,origin),init);
 try{
  assert.deepEqual(await request("/api/dashboard","synthetic-owner"),goodDashboard);
  assert.deepEqual(await request("/api/health",""),health);
  assert.equal(requests[0].authorization,"Bearer synthetic-owner");
  assert.equal(requests[1].authorization,undefined);
  await assert.rejects(request("/api/dashboard?bad=true","synthetic-owner"),/invalid dashboard response/);
  await assert.rejects(request("/api/health?bad=true",""),/invalid health response/);
  await assert.rejects(request("/api/html","synthetic-owner"),/unexpected content type/);
  await assert.rejects(request("/api/invalid-json","synthetic-owner"),/invalid JSON/);
  await assert.rejects(request("/api/forbidden","synthetic-owner"),/Denied by owner/);
  const before=requests.length;
  for(const bad of [origin+"/outside-api","//127.0.0.1/outside-api","/outside-api","/api/../outside-api","/api/%2e%2e/outside-api","/api/test#fragment","/api/\\../outside-api"])
    await assert.rejects(request(bad,"synthetic-owner"),/Invalid local API path/);
  assert.equal(requests.length,before);
  await assert.rejects(request("/api/redirect","synthetic-owner",{method:"POST",body:'{"synthetic":"private input"}'}));
  assert.equal(requests.length,before+1);
  assert.deepEqual(requests.at(-1),{path:"/api/redirect",authorization:"Bearer synthetic-owner",body:'{"synthetic":"private input"}'});
  assert.equal(requests.some(r=>r.path==="/outside-api"),false);
 }finally{
  globalThis.fetch=realFetch;await new Promise(resolve=>server.close(resolve));
 }
});
