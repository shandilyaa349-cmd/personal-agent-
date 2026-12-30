"""LIVE-04 actual server restart, one durable local specialist result, future cancel."""
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]

def start(root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    env=os.environ.copy()
    for key in ("PERSONAL_AGENT_LLAMA_MODEL","PERSONAL_AGENT_LLAMA_API_KEY_FILE","PERSONAL_AGENT_OLLAMA_MODEL"):env.pop(key,None)
    code="import sys;sys.path.insert(0,sys.argv[1]);from local_agent.__main__ import main;sys.argv=['personal-agent','--data-dir',sys.argv[2],'--port',sys.argv[3]];main()"
    proc=subprocess.Popen([sys.executable,"-c",code,str(ROOT),str(root),str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    base=f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            if proc.poll() is not None:raise RuntimeError("candidate exited")
            try:
                r=httpx.get(base+"/api/health",timeout=.5,trust_env=False)
                if r.status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.1)
        else:raise RuntimeError("candidate not ready")
        token=(root/"access.token").read_text().strip()
        return proc,base,token
    except BaseException:
        stop(proc);raise

def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=8)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)

with tempfile.TemporaryDirectory(prefix="personal-agent-v06-live04-") as data:
    root=Path(data);proc,base,token=start(root)
    try:
        with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+token},trust_env=False,timeout=10) as c:
            r=c.post("/api/specialists/jobs",json={"role":"checklist_builder","items":["Synthetic durable checklist"],"delay_seconds":6,"interval_seconds":60,"max_runs":2,"idempotency_key":"isolated-live04"})
            r.raise_for_status();job=r.json();jid=job["id"];first_due=job["next_due"]
            assert first_due>time.time() and not job["runs"]
    finally:stop(proc)
    assert first_due>time.time(),"Test setup missed the intended initial due time"
    proc,base,token=start(root)
    try:
        with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+token},trust_env=False,timeout=10) as c:
            for _ in range(100):
                r=c.get(f"/api/specialists/jobs/{jid}");r.raise_for_status();job=r.json()
                if len(job["runs"])==1 and job["runs"][0]["state"]=="completed":break
                time.sleep(.2)
            else:raise RuntimeError("Job not completed after restart")
            assert job["runs"][0]["occurrence"]==1
            assert job["runs"][0]["result"]["checklist"][0]["item"]=="Synthetic durable checklist"
            assert not job["runs"][0]["result"]["checklist"][0]["done"]
            next_due=job["next_due"]
            r=c.post(f"/api/specialists/jobs/{jid}/cancel");r.raise_for_status()
            assert r.json()["cancelled"]
            print("Durable job",jid,"occurrence",job["runs"][0]["id"],"completed once and next occurrence cancelled.",flush=True)
    finally:stop(proc)
    proc,base,token=start(root)
    try:
        delay=max(0,next_due-time.time()+1)
        assert delay<=65
        time.sleep(delay)
        with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+token},trust_env=False,timeout=10) as c:
            final=c.get(f"/api/specialists/jobs/{jid}").json()
            assert not final["enabled"] and len(final["runs"])==1 and final["runs"][0]["state"]=="completed"
            print(f"LIVE-04 PASS: after third actual process and {delay:.1f}s waiting past cancelled due time, still one completed run; no second occurrence.")
    finally:stop(proc)
