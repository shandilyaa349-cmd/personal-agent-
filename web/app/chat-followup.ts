export type Followup={sid:string;text:string};
export type SavedMessage={id:string;role:string;status:string};
export type FollowupEvidence={sid:string;selectedId:string|null;mounted:boolean;stopped:boolean;cancelled:boolean;terminalStatus:string;assistantId:string|null;savedMessages:SavedMessage[]|null};

/** Follow-up is only dispatched after the exact assistant receipt was read back. */
export function canDispatchFollowup(queued:Followup|null,evidence:FollowupEvidence):boolean{
 return !!queued&&queued.sid===evidence.sid&&queued.sid===evidence.selectedId&&evidence.mounted&&!evidence.stopped&&!evidence.cancelled&&
 evidence.terminalStatus==="completed"&&!!evidence.assistantId&&!!evidence.savedMessages?.some(m=>m.id===evidence.assistantId&&m.role==="assistant"&&m.status==="completed");
}

export type TaskProgressSource={id:string;text:string;status:string;kind:string;result:string|null;steps?:{index:number;text:string;status:string;result:string|null}[]};
const activeStates=new Set(["pending","queued","running","approved","paused","scheduled","awaiting_approval","waiting","retry_waiting","resource_deferred"]);
const terminalStates=new Set(["completed","failed","cancelled","blocked","interrupted","rejected","expired"]);
export function summarizeTaskProgress(tasks:TaskProgressSource[]){
 const active=tasks.filter(t=>activeStates.has(t.status));
 const latest=tasks.find(t=>terminalStates.has(t.status)&&!!((t.kind!=="objective"&&t.result)||t.steps?.some(s=>s.result)));
 const display=active.find(t=>t.status==="running")??active.find(t=>t.status==="awaiting_approval")??active[0]??latest;
 const steps=display?.steps??[];
 return {activeCount:active.length,display,completedSteps:steps.filter(s=>s.status==="completed").length,totalSteps:steps.length,receipts:steps.filter(s=>s.result!==null&&s.result!=="").length+(display?.kind!=="objective"&&display?.result?1:0)};
}
