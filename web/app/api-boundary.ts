/** Transport and runtime trust boundary for the local JSON API. */
type Row = Record<string,unknown>;
const row = (v:unknown):v is Row => typeof v==="object" && v!==null && !Array.isArray(v);
const text = (v:unknown):v is string => typeof v==="string";
const nullableText = (v:unknown) => v===null || text(v);
const optionalText = (v:unknown) => v===undefined || nullableText(v);
const nonnegativeInt = (v:unknown) => typeof v==="number" && Number.isSafeInteger(v) && v>=0;
const enabledFlag = (v:unknown) => typeof v==="boolean" || v===0 || v===1;
const strings = (v:Row,keys:string[]) => keys.every(k=>text(v[k]));
const rows = (v:unknown,valid:(value:Row)=>boolean) => Array.isArray(v) && v.every(x=>row(x)&&valid(x));
const optionalRows = (v:unknown,valid:(value:Row)=>boolean) => v===undefined || rows(v,valid);

function validStep(v:Row):boolean {
 return nonnegativeInt(v.index)&&strings(v,["text","kind","status"])&&nullableText(v.result)&&optionalText(v.approval_target);
}
function validTask(v:Row):boolean {
 return strings(v,["id","text","kind","status","created_at"])&&nullableText(v.result)&&nullableText(v.due_at)&&
  optionalRows(v.steps,validStep)&&optionalText(v.approval_target)&&optionalText(v.title)&&optionalText(v.daily_at_utc)&&
  (v.enabled===undefined||enabledFlag(v.enabled))&&optionalText(v.next_due)&&optionalText(v.last_run);
}
function validGoal(v:Row):boolean {
 return strings(v,["id","title"])&&optionalText(v.status)&&optionalText(v.daily_at_utc)&&
  (v.enabled===undefined||enabledFlag(v.enabled))&&optionalText(v.next_due)&&optionalText(v.last_run)&&
  optionalRows(v.runs,r=>strings(r,["id","scheduled_at","status"])&&nullableText(r.result));
}
export function validDashboard(v:unknown):boolean {
 return row(v)&&typeof v.stopped==="boolean"&&rows(v.tasks,validTask)&&
   rows(v.memory,m=>strings(m,["id","text","created_at"])&&(m.enabled===undefined||typeof m.enabled==="boolean"))&&
   rows(v.events,e=>strings(e,["id","kind","message","created_at"]))&&
   optionalRows(v.artifacts,a=>strings(a,["id","task_id","name","mime_type","created_at"])&&nonnegativeInt(a.size))&&
   optionalRows(v.schedules,s=>strings(s,["id","expression","due_at"])&&(s.enabled===0||s.enabled===1)&&nullableText(s.last_run))&&
   optionalRows(v.workspace_files,f=>text(f.path)&&nonnegativeInt(f.size))&&optionalRows(v.goals,validGoal);
}
export function validHealth(v:unknown):boolean {
 return row(v)&&strings(v,["status","mode"])&&typeof v.stopped==="boolean"&&
   (v.model_status===undefined||text(v.model_status))&&
   (v.model_provider===undefined||v.model_provider===null||v.model_provider==="llama.cpp"||v.model_provider==="ollama");
}

/** A currently observed stop must not be masked by a previous dashboard poll. */
export function stoppedFromReceipts(dashboard:{stopped:boolean}|null,health:{stopped:boolean}|null):boolean {
 return dashboard?.stopped===true || health?.stopped===true;
}

function localApiPath(path:string):string {
 // A future caller may accidentally pass a user-supplied URL instead of an API path.
 // WHATWG URL normalization catches literal and encoded dot segments leaving /api/.
 if(!path.startsWith("/api/")||/[\\#\u0000-\u0020\u007f]/.test(path))throw new Error("Invalid local API path");
 const parsed=new URL(path,"https://local-api.invalid");
 if(parsed.origin!=="https://local-api.invalid"||!parsed.pathname.startsWith("/api/"))throw new Error("Invalid local API path");
 return parsed.pathname;
}
function isJson(r:Response):boolean {
 const mediaType=r.headers.get("content-type")?.split(";",1)[0].trim().toLowerCase()??"";
 return mediaType==="application/json" || (mediaType.startsWith("application/")&&mediaType.endsWith("+json"));
}

/** Only local relative API calls; never forward a request body/token through a redirect. */
export async function request<T>(path:string,token:string,init:RequestInit={}):Promise<T> {
 const endpoint=localApiPath(path);
 const response=await fetch(path,{
   ...init,cache:"no-store",credentials:"same-origin",mode:"same-origin",redirect:"error",
   headers:{"Content-Type":"application/json",...(token?{Authorization:"Bearer "+token}:{})}
 });
 if(!response.ok) {
   let value:unknown;
   try {if(isJson(response))value=await response.json()}catch{}
   throw new Error(row(value)&&text(value.detail)?value.detail:"Request failed ("+response.status+")");
 }
 if(!isJson(response))throw new Error("Local API returned an unexpected content type");
 let data:unknown;
 try {data=await response.json()}catch{throw new Error("Local API returned invalid JSON")}
 if((endpoint==="/api/dashboard"&&!validDashboard(data)) || (endpoint==="/api/health"&&!validHealth(data)))
   throw new Error("Local API returned an invalid "+(endpoint==="/api/dashboard"?"dashboard":"health")+" response");
 // Other endpoints retain their existing typed client contracts; only the core
 // health/dashboard projections are runtime-validated here.
 return data as T;
}
