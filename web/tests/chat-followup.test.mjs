import test from "node:test";
import assert from "node:assert/strict";
import {canDispatchFollowup,summarizeTaskProgress} from "../app/chat-followup.ts";

const queued={sid:"one",text:"next exact question"};
const evidence={sid:"one",selectedId:"one",mounted:true,stopped:false,cancelled:false,terminalStatus:"completed",assistantId:"reply",savedMessages:[{id:"reply",role:"assistant",status:"completed"}]};
test("only exact saved completed assistant receipt permits explicitly queued follow-up",()=>{
 assert.equal(canDispatchFollowup(queued,evidence),true);
 assert.equal(canDispatchFollowup(null,evidence),false);
 for(const invalid of [
  {selectedId:"other"},{sid:"other"},{mounted:false},{stopped:true},{cancelled:true},
  {terminalStatus:"resource_deferred"},{terminalStatus:"model_unavailable"},{assistantId:null},
  {savedMessages:null},{savedMessages:[]},{savedMessages:[{id:"wrong",role:"assistant",status:"completed"}]},
  {savedMessages:[{id:"reply",role:"assistant",status:"pending"}]},
  {savedMessages:[{id:"reply",role:"user",status:"completed"}]}
 ]) assert.equal(canDispatchFollowup(queued,{...evidence,...invalid}),false,JSON.stringify(invalid));
});
test("task progress counts only observed completed steps and recorded receipts",()=>{
 const rows=[{id:"old",text:"previous",status:"completed",kind:"note",result:"actual"},
  {id:"wait",text:"review",status:"awaiting_approval",kind:"workflow",result:null},
  {id:"run",text:"current",status:"running",kind:"workflow",result:null,steps:[
   {index:0,text:"done",status:"completed",result:"saved"},
   {index:1,text:"in progress",status:"running",result:null},
   {index:2,text:"not run",status:"queued",result:null}]}];
 const actual=summarizeTaskProgress(rows);
 assert.equal(actual.activeCount,2);assert.equal(actual.display.id,"run");assert.equal(actual.completedSteps,1);assert.equal(actual.totalSteps,3);assert.equal(actual.receipts,1);
 assert.equal(summarizeTaskProgress([rows[0]]).display.id,"old");
 assert.equal(summarizeTaskProgress([]).display,undefined);
});

test("objective progress summary is not mislabelled as a receipt",()=>{
 const objective={id:"o",kind:"objective",status:"running",text:"objective",result:'{"completed":0,"total":2}',steps:[]};
 assert.equal(summarizeTaskProgress([objective]).receipts,0);
 assert.equal(summarizeTaskProgress([{...objective,status:"completed"}]).display,undefined);
});
