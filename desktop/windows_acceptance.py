"""Manual opt-in native Windows acceptance using an isolated synthetic backend."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ACTIONS = ("notepad", "calculator", "workspace", "paint", "charmap", "files")


def request(url, token=None, method="GET", body=None):
    headers = {"Accept": "application/json"}
    if token: headers["Authorization"] = "Bearer " + token
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    with OPENER.open(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=5) as res:
        return json.load(res)


def wait(predicate, timeout=15):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        try:
            value = predicate()
            if value: return value
        except (OSError, ValueError):
            pass
        time.sleep(.25)
    raise RuntimeError("Acceptance check timed out")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic", action="store_true", help="Explicitly authorize selected benign app launches on your Windows desktop.")
    parser.add_argument("--actions", nargs="+", choices=ACTIONS, default=["notepad", "calculator", "workspace"])
    args = parser.parse_args()
    if sys.platform != "win32":
        print("BLOCKED: Native Windows acceptance requires Windows.")
        return 2
    if not args.confirm_synthetic:
        print("No action performed. To authorize synthetic launches, rerun with --confirm-synthetic.")
        return 2
    with tempfile.TemporaryDirectory(prefix="personal-agent-windows-test-") as temp:
        data = Path(temp)/"private"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        env=os.environ.copy()
        for key in ("PERSONAL_AGENT_OLLAMA_MODEL","PERSONAL_AGENT_LLAMA_MODEL","PERSONAL_AGENT_LLAMA_API_KEY_FILE"):
            env.pop(key,None)
        proc=subprocess.Popen([sys.executable,"-m","local_agent","--data-dir",str(data),"--port",str(port)],cwd=ROOT,env=env)
        try:
            wait(lambda: request(base+"/api/health").get("status")=="ok")
            token=(data/"access.token").read_text(encoding="utf-8").strip()
            # Verify cancellation, not dispatch, on an independent proposal.
            rejected=request(base+"/api/task",token,"POST",{"text":"open app: notepad"})
            assert rejected["status"]=="awaiting_approval"
            request(base+"/api/tasks/"+rejected["id"]+"/cancel",token,"POST")
            try:
                request(base+"/api/task",token,"POST",{"text":"open app: cmd.exe"})
            except urllib.error.HTTPError as e:
                assert e.code==400
            else: raise AssertionError("Arbitrary command was accepted.")
            def by_id(task_id):
                dash=request(base+"/api/dashboard",token)
                return next((task for task in dash["tasks"] if task["id"]==task_id),None)
            assert by_id(rejected["id"])["status"]=="cancelled"
            failures=0
            for name in args.actions:
                task=request(base+"/api/task",token,"POST",{"text":"open app: "+name})
                assert task["status"]=="awaiting_approval"
                time.sleep(1.1)
                assert by_id(task["id"])["status"]=="awaiting_approval"
                request(base+"/api/tasks/"+task["id"]+"/approve",token,"POST")
                def finished():
                    row=by_id(task["id"])
                    return row if row and row["status"] in ("completed","failed") else None
                result=wait(finished)
                print(name+":",result["status"],result.get("result"))
                if result["status"]!="completed": failures+=1
            print("Manual check: verify the expected app windows yourself. Acceptance uses temporary synthetic data only; launched apps are not forcibly closed.")
            return 1 if failures else 0
        finally:
            proc.terminate()
            try: proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=5)


if __name__=="__main__":
    raise SystemExit(main())
