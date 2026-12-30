
"""Actual isolated local model and reviewed DAG test, no stable token or user data."""
import json,os,secrets,subprocess,sys,tempfile,time
from pathlib import Path
from fastapi.testclient import TestClient
from desktop import launch_local_ai as launcher
from local_agent.resource_report import system_memory
from local_agent.app import create_app

if len(sys.argv)!=2:raise SystemExit("Supply existing verified model cache directory")
cache=Path(sys.argv[1]).resolve()
archive=cache/"llama-b13815-bin-win-cpu-x64.zip"; model=cache/"qwen2.5-0.5b-instruct-q4_k_m.gguf"
if not launcher.verified(archive,launcher.RUNTIME) or not launcher.verified(model,launcher.MODEL):
    raise SystemExit("Pinned runtime/model integrity failure")
memory=system_memory()["available_bytes"]
if memory is None or memory<1536*1024*1024:raise SystemExit("BLOCKED: insufficient measured RAM for second isolated CPU model")
port=launcher.PREVIEW_MODEL_PORT
if not launcher.launch.port_free(port):raise SystemExit("BLOCKED: isolated model port occupied; no process stopped")
with tempfile.TemporaryDirectory(prefix="personal-agent-v08-model-") as d:
    path=Path(d);exe=launcher.extract_runtime(archive,path/"runtime")
    key=secrets.token_urlsafe(32);kp=path/"model.access";kp.write_text(key,encoding="ascii")
    started=time.monotonic()
    proc=subprocess.Popen([str(exe),"--host","127.0.0.1","--port",str(port),"--model",str(model),"--alias",launcher.ALIAS,"--ctx-size","1024","--threads","2","--api-key-file",str(kp)],cwd=exe.parent,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        assert launcher.wait_for_model(proc,key,timeout=90,port=port),"Isolated model did not start"
        warm=round(time.monotonic()-started,3)
        os.environ["PERSONAL_AGENT_LLAMA_MODEL"]=launcher.ALIAS
        os.environ["PERSONAL_AGENT_LLAMA_API_KEY_FILE"]=str(kp)
        os.environ["PERSONAL_AGENT_STREAM_LLAMA_PORT"]=str(port)
        os.environ.pop("PERSONAL_AGENT_OLLAMA_MODEL",None)
        root=path/"private";app=create_app(root)
        with TestClient(app) as c:
            headers={"Authorization":"Bearer "+app.state.engine.token}
            start=time.monotonic()
            reply=c.post("/api/autonomous/plan",headers=headers,json={"text":"Please plan two local steps: write a short note about a synthetic garden, then build a checklist with Review and Water. Only note and checklist."})
            latency=round(time.monotonic()-start,3)
            if reply.status_code!=200:
                print(json.dumps({"status":"FAILED","model":"Qwen 2.5 0.5B Q4_K_M","model_start_seconds":warm,"model_plan_seconds":latency,"http_status":reply.status_code,"reason":reply.json()}))
                raise SystemExit(1)
            proposal=reply.json();assert proposal["source"]=="llama.cpp" and proposal["executed"] is False
            assert c.get("/api/autonomous/runs",headers=headers).json()["runs"]==[]
            assert not list((root/"notes").glob("*.txt"))
            r=c.post("/api/autonomous/runs",headers=headers,json={"title":"Actual local model synthetic plan","steps":proposal["steps"]});r.raise_for_status()
            plan=r.json();assert plan["status"]=="awaiting_approval"
            c.post("/api/autonomous/runs/"+plan["id"]+"/approve",headers=headers,json={"plan_hash":plan["plan_hash"]}).raise_for_status()
            start=time.monotonic()
            for _ in range(120):
                result=c.get("/api/autonomous/runs/"+plan["id"],headers=headers).json()
                if result["status"] in ("completed","failed","cancelled"):break
                time.sleep(.15)
            assert result["status"]=="completed" and all(s["state"]=="completed" for s in result["steps"])
            receipt={"status":"PASS","model":"Qwen 2.5 0.5B Q4_K_M","source":"llama.cpp","model_cache_sha256":launcher.MODEL[1],"isolated_port":port,"model_start_seconds":warm,"model_plan_seconds":latency,"reviewed_execution_seconds":round(time.monotonic()-start,3),"steps":[{"tool":s["tool"],"depends_on":s["depends_on"],"state":s["state"],"attempts":s["attempts"],"result":s["result"]} for s in result["steps"]],"backend_resources":c.get("/api/resources",headers=headers).json()["process"]}
            print(json.dumps(receipt,ensure_ascii=True))
    finally:
        launcher.launch.terminate_owned(proc)
        assert proc.poll() is not None
