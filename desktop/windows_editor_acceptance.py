"""Explicitly opt-in physical Windows acceptance for ONLY an owned synthetic editor."""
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
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

ROOT=Path(__file__).resolve().parents[1]
OPENER=build_opener(ProxyHandler({}))
TEXT="Synthetic approved editor fixture"


def req(base,path,token=None,body=None):
    headers={"Accept":"application/json"}
    data=None
    if token:
        headers["Authorization"]="Bearer "+token
    if body is not None:
        data=json.dumps(body).encode()
        headers["Content-Type"]="application/json"
    try:
        with OPENER.open(Request(base+path,data=data,headers=headers),timeout=8) as res:
            return res.status,json.load(res)
    except HTTPError as e:
        return e.code,None


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--confirm-owned-synthetic",action="store_true",
                        help="Authorize opening, writing and closing only the owned synthetic window.")
    args=parser.parse_args()
    if sys.platform!="win32" or not args.confirm_owned_synthetic:
        print("BLOCKED: Requires interactive Windows and explicit synthetic confirmation.")
        return 2
    with tempfile.TemporaryDirectory(prefix="personal-agent-owned-editor-") as temp:
        data=Path(temp)/"private"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        env=os.environ.copy()
        for key in ("PERSONAL_AGENT_OLLAMA_MODEL","PERSONAL_AGENT_LLAMA_MODEL","PERSONAL_AGENT_LLAMA_API_KEY_FILE"):
            env.pop(key,None)
        code="import sys,runpy;sys.path.insert(0,"+repr(str(ROOT))+");runpy.run_module('local_agent',run_name='__main__')"
        proc=subprocess.Popen([sys.executable,"-c",code,"--data-dir",str(data),"--port",str(port)],
                              cwd=ROOT,env=env,stdin=subprocess.DEVNULL)
        try:
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                try:
                    if req(base,"/api/health")[0]==200:
                        break
                except OSError:
                    time.sleep(.15)
            else:
                raise RuntimeError("Isolated backend not ready")
            token=(data/"access.token").read_text(encoding="utf-8").strip()
            prefix="/api/desktop-editor"
            def post(path,body,expected=200):
                status,result=req(base,path,token,body)
                if status!=expected:
                    raise AssertionError(f"Expected HTTP {expected}; received {status} at {path}")
                return result
            assert req(base,prefix+"/preview",None,{"text":TEXT})[0]==401
            p=post(prefix+"/preview",{"text":TEXT})
            assert not p["executed"] and p["receipt"] is None and p["state"]=="preview"
            proof=p["proof"]
            assert proof["process_id"]==proc.pid and proof["windows_session_id"]>0
            assert proof["native_visible"] and proof["active_input_desktop"]
            exact={"editor_id":p["editor_id"],"approval_token":p["approval_token"],"text":TEXT}
            post(prefix+"/approve",{**exact,"text":"Mismatched fixture"},403)
            post(prefix+"/approve",{**exact,"approval_token":"wrong"},403)
            assert req(base,prefix+"/status",token)[1]["active"]["receipt"] is None
            result=post(prefix+"/approve",exact)
            receipt=result["receipt"]
            assert result["state"]=="completed" and receipt["exact_readback"] and receipt["input_count"]==1
            import hashlib
            assert receipt["sha256"]==hashlib.sha256(TEXT.encode()).hexdigest()
            assert receipt["proof"]==proof
            post(prefix+"/approve",exact,403)
            closed=post(prefix+"/close",{"editor_id":p["editor_id"]})
            assert not closed["window_open"]
            p2=post(prefix+"/preview",{"text":"Synthetic STOP fixture"})
            exact2={"editor_id":p2["editor_id"],"approval_token":p2["approval_token"],"text":p2["text"]}
            post("/api/stop",{})
            stopped=req(base,prefix+"/status",token)[1]["active"]
            assert stopped["state"]=="cancelled" and not stopped["window_open"] and stopped["receipt"] is None
            post(prefix+"/approve",exact2,423)
            post("/api/resume",{})
            post(prefix+"/approve",exact2,423)
            print(json.dumps({"status":"PASS","platform":"physical_windows_host",
                              "transport":"actual_authenticated_loopback_HTTP","proof":proof,
                              "receipt":receipt,"checks":{"missing_auth":True,"preview_only":True,
                              "wrong_text_and_token_denied":True,"actual_native_exact_readback":True,
                              "replay_denied":True,"owned_close":True,"STOP_closes":True,
                              "no_stale_approval_after_resume":True},
                              "boundary":"app_owned_edit_control_only; no screenshots/global input",
                              "manual_takeover":"Synthetic callback regression tested separately; human click not tested",
                              "external_apps":"not tested or controlled"},indent=2))
            return 0
        finally:
            # Isolated subprocess only. Closing OS-owned windows in this process
            # cannot close any existing user application.
            proc.terminate()
            try:proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=5)


if __name__=="__main__":
    raise SystemExit(main())
