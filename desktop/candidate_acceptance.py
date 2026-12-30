"""Native acceptance for an extracted candidate, using only disposable synthetic data."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT=Path(__file__).resolve().parent.parent
OPENER=urllib.request.build_opener(urllib.request.ProxyHandler({}))


def verify_manifest():
    manifest=json.loads((ROOT/"PORTABLE_MANIFEST.json").read_text(encoding="utf-8"))
    if not re.fullmatch(r"[a-f0-9]{40}",manifest["source_sha"]):raise RuntimeError("Candidate source SHA missing")
    if manifest["preview_port"]==8765 or manifest["model_bundled"]:raise RuntimeError("Unsafe candidate manifest")
    for relative,expected in manifest["entry_sha256"].items():
        path=PurePosixPath(relative)
        if path.is_absolute() or ".." in path.parts or "\\" in relative or any(":" in part for part in path.parts):raise RuntimeError("Unsafe manifest path")
        file=ROOT.joinpath(*path.parts)
        if file.is_symlink() or not file.resolve().is_relative_to(ROOT.resolve()):raise RuntimeError("Candidate file redirected")
        with file.open("rb") as handle:
            if hashlib.file_digest(handle,"sha256").hexdigest()!=expected:raise RuntimeError("Candidate file hash mismatch: "+relative)
    return manifest


def get(url,token=None,method="GET",body=None,raw=False):
    headers={"Accept":"application/json"}
    if token:headers["Authorization"]="Bearer "+token
    data=None
    if body is not None:
        headers["Content-Type"]="application/json";data=json.dumps(body).encode("utf-8")
    request=urllib.request.Request(url,data=data,headers=headers,method=method)
    with OPENER.open(request,timeout=8) as response:
        return response.read() if raw else json.load(response)


def wait(fn,timeout=30):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            value=fn()
            if value:return value
        except (OSError,ValueError):pass
        time.sleep(.25)
    raise RuntimeError("Native acceptance timed out")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-synthetic",action="store_true")
    args=parser.parse_args()
    if not args.confirm_synthetic:
        print("No action performed. Use --confirm-synthetic only for a disposable candidate test.");return 2
    if sys.platform!="win32" or platform.machine().lower() not in ("amd64","x86_64"):
        print("BLOCKED: Native Windows x64 required.");return 2
    runtime=ROOT/"runtime"/"python.exe"
    if Path(sys.executable).resolve()!=runtime.resolve():
        raise RuntimeError("Run the extracted candidate's own runtime/python.exe")
    manifest=verify_manifest()
    with tempfile.TemporaryDirectory(prefix="personal-agent-candidate-test-") as temporary:
        root=Path(temporary);data=root/"private"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        # Test the actual candidate launch entry point and packaged Windows interpreter.
        proc=subprocess.Popen([sys.executable,"-m","desktop.preview_launch","--no-browser","--port",str(port),"--test-data-dir",str(data)],cwd=ROOT,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            wait(lambda:proc.poll() is None and get(base+"/api/health").get("status")=="ok")
            html=get(base+"/",raw=True)
            assert b"<html" in html and b"Personal Agent" in html
            assert get(base+"/manifest.webmanifest")["display"]=="standalone"
            token=(data/"access.token").read_text(encoding="utf-8").strip()
            try:get(base+"/api/dashboard")
            except urllib.error.HTTPError as error:assert error.code==401
            else:raise AssertionError("Authentication required")
            assert get(base+"/api/dashboard",token)["tasks"]==[]
            memory=get(base+"/api/task",token,"POST",{"text":"Remember: Synthetic native acceptance"})
            assert memory["status"]=="completed"
            workflow=get(base+"/api/workflows",token,"POST",{"steps":[{"text":"Note: Synthetic native note"},{"text":"Document: Synthetic native report\nSynthetic content"}]})
            assert workflow["status"]=="awaiting_approval"
            assert get(base+"/api/artifacts",token)["artifacts"]==[]
            get(base+"/api/tasks/"+workflow["id"]+"/approve",token,"POST")
            def completed():
                row=next((t for t in get(base+"/api/dashboard",token)["tasks"] if t["id"]==workflow["id"]),None)
                if row and row["status"]=="failed":raise AssertionError("Native workflow failed")
                return row if row and row["status"]=="completed" else None
            result=wait(completed)
            assert all(step["status"]=="completed" for step in result["steps"])
            artifacts=get(base+"/api/artifacts",token)["artifacts"]
            assert len(artifacts)==1 and artifacts[0]["name"].endswith(".docx")
            document=get(base+"/api/artifacts/"+artifacts[0]["id"]+"/download",token,raw=True)
            assert document[:2]==b"PK" and len(document)==artifacts[0]["size"]
            get(base+"/api/stop",token,"POST")
            try:get(base+"/api/task",token,"POST",{"text":"Note: Should not run"})
            except urllib.error.HTTPError as error:assert error.code==409
            else:raise AssertionError("STOP did not prevent mutation")
            get(base+"/api/resume",token,"POST")
            assert get(base+"/api/health")["stopped"] is False
            assert get(base+"/api/memory/search?q=Synthetic",token)["memory"][0]["text"]=="Synthetic native acceptance"
            print(json.dumps({"status":"PASS","source_sha":manifest["source_sha"],"native_windows_runtime":True,"isolated_candidate_launcher":True,"dashboard_served":True,"auth_guard":True,"approved_workflow":True,"docx_bytes_verified":True,"stop_resume":True,"synthetic_data_only":True,"live_model_tested":False,"native_tauri":False}))
        finally:
            (root/"shutdown.request").write_text("stop",encoding="ascii")
            try:code=proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.terminate();proc.wait(timeout=5)
                raise RuntimeError("Candidate launcher did not shut down cleanly")
            if code!=0:raise RuntimeError("Candidate launcher exited with nonzero status")
    return 0


if __name__=="__main__":raise SystemExit(main())
