
"""Actual local model attachment and edited conversation test, isolated from stable."""
import json,os,secrets,subprocess,sys,tempfile,time
from pathlib import Path
from fastapi.testclient import TestClient
from desktop import launch_local_ai as launcher
from local_agent.resource_report import system_memory
from local_agent.app import create_app
cache=Path(sys.argv[1]).resolve();archive=cache/"llama-b13815-bin-win-cpu-x64.zip";model=cache/"qwen2.5-0.5b-instruct-q4_k_m.gguf"
assert launcher.verified(archive,launcher.RUNTIME) and launcher.verified(model,launcher.MODEL)
memory=system_memory()["available_bytes"]
if memory is None or memory<1536*1024*1024:raise SystemExit("BLOCKED: insufficient measured RAM for independent local model")
port=launcher.PREVIEW_MODEL_PORT
if not launcher.launch.port_free(port):raise SystemExit("BLOCKED: isolated model port occupied")
with tempfile.TemporaryDirectory(prefix="personal-agent-v09-model-") as d:
 path=Path(d);exe=launcher.extract_runtime(archive,path/"runtime");key=secrets.token_urlsafe(32);kp=path/"model.access";kp.write_text(key,encoding="ascii")
 started=time.monotonic()
 proc=subprocess.Popen([str(exe),"--host","127.0.0.1","--port",str(port),"--model",str(model),"--alias",launcher.ALIAS,"--ctx-size","1024","--threads","2","--api-key-file",str(kp)],cwd=exe.parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 try:
  assert launcher.wait_for_model(proc,key,timeout=90,port=port)
  startup=round(time.monotonic()-started,3)
  os.environ["PERSONAL_AGENT_LLAMA_MODEL"]=launcher.ALIAS;os.environ["PERSONAL_AGENT_LLAMA_API_KEY_FILE"]=str(kp);os.environ["PERSONAL_AGENT_STREAM_LLAMA_PORT"]=str(port);os.environ.pop("PERSONAL_AGENT_OLLAMA_MODEL",None)
  root=path/"private";app=create_app(root)
  with TestClient(app) as c:
   h={"Authorization":"Bearer "+app.state.engine.token}
   def post(url,body):
    r=c.post(url,headers=h,json=body);r.raise_for_status();return r.json()
   task=post("/api/task",{"text":"workspace create: fruit-reference.txt\nThe fruit code in this note is mango."});post("/api/tasks/"+task["id"]+"/approve",{})
   sid=post("/api/sessions",{"title":"Synthetic model reference"})["id"];base="/api/sessions/"+sid
   p=post(base+"/attachments/preview",{"path":"fruit-reference.txt"})
   att=post(base+"/attachments/attach",{"path":p["path"],"approval_token":p["approval_token"],"confirm":True})
   sent=time.monotonic()
   def stream(path,body):
    with c.stream("POST",path+"/stream",headers=h,json=body) as r:
     r.raise_for_status();events=[];answer="";timings=[]
     for line in r.iter_lines():
      if not line.startswith("data: "):continue
      msg=json.loads(line[6:]);events.append(msg)
      if "text" in msg and isinstance(msg["text"],str):answer+=msg["text"];timings.append(time.monotonic()-sent)
    return answer,events,timings
   answer,events,timings=stream(base,{"text":"Based only on the selected reference, what is the fruit code? Answer the fruit name only.","attachment_id":att["id"]})
   elapsed=round(time.monotonic()-sent,3)
   source=c.get(base,headers=h).json();users=[x for x in source["messages"] if x["role"]=="user"];assert users and source["messages"][-1]["status"]=="completed"
   version=post(base+"/branch",{"message_id":users[-1]["id"],"title":"Edited synthetic branch","text":"Answer fruit only","confirm":True})
   assert version["id"]!=sid and c.get(base,headers=h).json()["messages"]==source["messages"]
   branch="/api/sessions/"+version["id"];assert c.get(branch,headers=h).json()["draft_text"]=="Answer fruit only"
   semantic="mango" in source["messages"][-1]["text"].lower()
   result={"actual_model":"Qwen 2.5 0.5B Q4_K_M","model_port":port,"model_start_seconds":startup,"response_seconds":elapsed,"chunks":len(timings),"first_delta_seconds":round(timings[0],3) if timings else None,"selected_attachment_scope":True,"final_history_verified":True,"edited_branch_original_unchanged":True,"semantic_answer_matches_mango":semantic,"actual_synthetic_answer":source["messages"][-1]["text"],"model_sha":launcher.MODEL[1]}
   print(json.dumps(result,ensure_ascii=True),flush=True)
   Path("qa-evidence/v09-live-attachment-model.json").write_bytes((json.dumps(result,indent=2)+"\n").encode())
 finally:
  launcher.launch.terminate_owned(proc);assert proc.poll() is not None
