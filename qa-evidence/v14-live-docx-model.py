"""Optional real local Qwen streaming from one generated DOCX; never sends external data."""
import json,os,secrets,subprocess,sys,tempfile,time
from pathlib import Path
from fastapi.testclient import TestClient
from desktop import launch_local_ai as launcher
from local_agent.resource_report import system_memory
from local_agent.app import create_app
cache=Path(sys.argv[1]).resolve();archive=cache/"llama-b13815-bin-win-cpu-x64.zip";model=cache/"qwen2.5-0.5b-instruct-q4_k_m.gguf"
assert launcher.verified(archive,launcher.RUNTIME) and launcher.verified(model,launcher.MODEL)
budget=launcher.model_budget()
port=launcher.PREVIEW_MODEL_PORT
if not launcher.launch.port_free(port):raise SystemExit("BLOCKED: isolated local model port occupied")
with tempfile.TemporaryDirectory(prefix="personal-agent-v14-model-") as d:
    location=Path(d);exe=launcher.extract_runtime(archive,location/"runtime");key=secrets.token_urlsafe(32)
    kp=location/"model.access";kp.write_text(key,encoding="ascii")
    budget=launcher.model_budget()
    started=time.monotonic()
    proc=subprocess.Popen([str(exe),"--host","127.0.0.1","--port",str(port),"--model",str(model),"--alias",launcher.ALIAS,"--ctx-size",str(budget["context"]),"--threads",str(budget["threads"]),"--api-key-file",str(kp)],cwd=exe.parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    try:
        assert launcher.wait_for_model(proc,key,timeout=90,port=port)
        startup=round(time.monotonic()-started,3)
        os.environ["PERSONAL_AGENT_LLAMA_MODEL"]=launcher.ALIAS
        os.environ["PERSONAL_AGENT_LLAMA_API_KEY_FILE"]=str(kp)
        os.environ["PERSONAL_AGENT_STREAM_LLAMA_PORT"]=str(port)
        os.environ.pop("PERSONAL_AGENT_OLLAMA_MODEL",None)
        app=create_app(location/"private")
        with TestClient(app) as c:
            h={"Authorization":"Bearer "+app.state.engine.token}
            def post(url,body):
                r=c.post(url,headers=h,json=body);assert r.status_code==200,r.status_code;return r.json()
            task=post("/api/task",{"text":"document: Synthetic fruit reference\nThe unique fruit code in this document is mango."})
            if task["status"]=="awaiting_approval":task=post("/api/tasks/"+task["id"]+"/approve",{})
            assert task["status"]=="completed"
            sid=post("/api/sessions",{"title":"Synthetic DOCX reference"})["id"];base="/api/sessions/"+sid
            path="artifact:"+task["id"]
            p=post(base+"/attachments/preview",{"path":path});assert not p["read"]
            att=post(base+"/attachments/attach",{"path":p["path"],"approval_token":p["approval_token"],"confirm":True})
            assert "mango" in att["content"]
            started=time.monotonic();chunks=0;messages=[];first=None;answer=""
            with c.stream("POST",base+"/stream",headers=h,json={"text":"Based only on the selected reference, what is the fruit code? Answer the fruit name only.","attachment_id":att["id"]}) as r:
                r.raise_for_status()
                kind=""
                for line in r.iter_lines():
                    if line.startswith("event: "):kind=line[7:]
                    elif line.startswith("data: "):
                        payload=json.loads(line[6:])
                        if kind=="delta":
                            answer+=payload["text"];chunks+=1
                            if first is None:first=round(time.monotonic()-started,3)
                        if kind=="done":messages.append(payload)
            history=c.get(base,headers=h).json()
            result={"actual_model":"Qwen2.5 0.5B Q4_K_M","model_sha256":launcher.MODEL[1],"available_before_spawn_bytes":budget["available_bytes"],"startup_seconds":startup,"first_delta_seconds":first,"chunks":chunks,"response_seconds":round(time.monotonic()-started,3),"answer":answer,"persisted_history":bool(history["messages"] and history["messages"][-1]["status"]=="completed"),"semantic_matches_mango":"mango" in answer.casefold(),"actual_generated_docx":True,"external_calls":False,"synthetic_data_only":True}
            result["status"]="PASS" if result["persisted_history"] and result["semantic_matches_mango"] and chunks else "PARTIAL"
            print(json.dumps(result),flush=True)
            Path(sys.argv[2]).write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
            assert result["status"]=="PASS"
    finally:
        launcher.launch.terminate_owned(proc);assert proc.poll() is not None
