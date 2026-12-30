"""LIVE-01: actual configured local inference, cancellation, process restart.
Use a disposable app data directory; existing model must be independently running.
No keys are printed or stored in this script.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

import httpx

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from local_agent.llama import configured_model
assert configured_model(), "An actual configured local llama.cpp provider is required"

def choose_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        return sock.getsockname()[1]

def start(data):
    port=choose_port()
    code="import sys;sys.path.insert(0,sys.argv[1]);from local_agent.__main__ import main;sys.argv=['personal-agent','--data-dir',sys.argv[2],'--port',sys.argv[3]];main()"
    proc=subprocess.Popen([sys.executable,"-c",code,str(root),str(data),str(port)],
                          cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    base=f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            if proc.poll() is not None:raise RuntimeError("Candidate service stopped before readiness")
            try:
                with httpx.Client(timeout=.5,trust_env=False) as client:
                    health=client.get(base+"/api/health")
                    if health.status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.1)
        else:raise RuntimeError("Candidate service readiness timeout")
        token=(data/"access.token").read_text(encoding="utf-8").strip()
        return proc,base,token
    except BaseException:
        stop(proc)
        raise

def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait(timeout=5)
    if proc.stderr:proc.stderr.close()

def consumer(client,control,sid,text,should_cancel=False):
    t=time.monotonic()
    events=[];event=None;cancelled=False;post_ack_deltas=0
    with client.stream("POST",f"/api/sessions/{sid}/stream",json={"text":text}) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line.startswith("event: "):event=line[7:]
            elif line.startswith("data: "):
                value=json.loads(line[6:])
                events.append((event,value,time.monotonic()-t))
                if event=="delta" and cancelled:post_ack_deltas+=1
                if event=="delta" and should_cancel and not cancelled:
                    c=control.post(f"/api/sessions/{sid}/cancel");c.raise_for_status()
                    assert c.json()["cancelled"]
                    cancelled=True
    return events,cancelled,post_ack_deltas

with tempfile.TemporaryDirectory(prefix="personal-agent-v06-live01-") as tmp:
    data=Path(tmp)
    proc,base,token=start(data)
    try:
        headers={"Authorization":"Bearer "+token}
        with httpx.Client(base_url=base,headers=headers,timeout=55,trust_env=False) as client, httpx.Client(base_url=base,headers=headers,timeout=10,trust_env=False) as control:
            assert client.get("/api/health").json()["model_provider"]=="llama.cpp"
            a=client.post("/api/sessions",json={"title":"Live synthetic chat"}).json()["id"]
            events,_,_=consumer(client,control,a,"List eight different fruit names, separated by commas.")
            deltas=[item for item in events if item[0]=="delta"]
            assert len(deltas)>=2 and events[-1][1]["model_status"]=="completed"
            saved=client.get(f"/api/sessions/{a}").json()["messages"]
            assert len(saved)==2 and saved[-1]["role"]=="assistant"
            b=client.post("/api/sessions",json={"title":"Live synthetic cancel"}).json()["id"]
            events,cancelled,post=consumer(client,control,b,"Write a long numbered list from one to sixty, one item per line.",True)
            assert cancelled and events[-1][1]["model_status"]=="cancelled" and events[-1][1].get("assistant") is None
            assert post==0, f"Unexpected deltas following cancellation acknowledgment: {post}"
            assert len(client.get(f"/api/sessions/{b}").json()["messages"])==1
            print(f"Actual Qwen streamed {len(deltas)} deltas; first {deltas[0][2]:.2f}s, last {deltas[-1][2]:.2f}s. Cancel confirmed; 0 deltas after ack.")
    finally:stop(proc)
    proc,base,token2=start(data)
    try:
        # The local owner access remains valid for the same local workspace.
        assert token2==token
        with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+token2},timeout=10,trust_env=False) as client:
            assert client.get(f"/api/sessions/{a}").json()["messages"]==saved
            interrupted=client.get(f"/api/sessions/{b}").json()["messages"]
            assert len(interrupted)==1 and interrupted[0]["role"]=="user"
            assert not client.get("/api/dashboard").json()["tasks"]
            print("LIVE-01 PASS: distinct actual candidate service processes, final chat retained, cancelled partial absent, no executed tasks.")
    finally:stop(proc)
