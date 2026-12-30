"""Separate Windows candidate launcher. Never stops another process or reads its token."""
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
import webbrowser
from . import launch

ROOT=Path(__file__).resolve().parent.parent
HOST="127.0.0.1"
DEFAULT_PORT=8783
PREVIEW_NAME="PersonalAgentOS-preview-v13"


def preview_data_dir():
    base=(Path(os.environ["LOCALAPPDATA"]) if os.name=="nt" and os.environ.get("LOCALAPPDATA") else Path.home()/".local"/"share").resolve()
    target=base/PREVIEW_NAME
    resolved=target.resolve()
    if resolved.parent!=base or resolved.name.casefold()!=PREVIEW_NAME.casefold():
        raise RuntimeError("Candidate data path is redirected; launch refused.")
    if resolved==launch.data_dir().resolve():
        raise RuntimeError("Candidate must not use stable application data.")
    return resolved


def test_data_dir(value):
    target=Path(value).resolve()
    relative=target.relative_to(Path(tempfile.gettempdir()).resolve())
    if len(relative.parts)!=2 or not relative.parts[0].startswith("personal-agent-candidate-test-") or relative.parts[1]!="private":
        raise ValueError("Test data must be a private child of a disposable candidate test directory.")
    if target.exists() and any(target.iterdir()):
        raise ValueError("Candidate acceptance data directory must be empty.")
    return target


def environment(local_model=False,local_image=False):
    source=os.environ
    env={k:v for k,v in source.items() if not k.upper().startswith(("PERSONAL_AGENT_","ANSU_"))}
    profile=source.get("PERSONAL_AGENT_RESOURCE_PROFILE")
    if profile is not None:
        if profile not in ("balanced","full_power"):raise RuntimeError("Invalid resource profile")
        env["PERSONAL_AGENT_RESOURCE_PROFILE"]=profile
    if local_model:
        # Only the existing explicitly started loopback llama.cpp provider may be handed in.
        for name in ("PERSONAL_AGENT_LLAMA_MODEL","PERSONAL_AGENT_LLAMA_API_KEY_FILE"):
            value=source.get(name)
            if not value:raise RuntimeError("Optional local model launcher is not configured.")
            env[name]=value
        port=source.get("PERSONAL_AGENT_STREAM_LLAMA_PORT","18087")
        if port!="18087":raise RuntimeError("Preview model must use isolated loopback port 18087.")
        env["PERSONAL_AGENT_STREAM_LLAMA_PORT"]=port
    if local_image:
        for name in ('PERSONAL_AGENT_IMAGE_ENABLED','PERSONAL_AGENT_IMAGE_LICENSE_ACK','PERSONAL_AGENT_IMAGE_CHECKPOINT'):
            value=source.get(name)
            if not value:raise RuntimeError('Optional local image provider is not configured.')
            env[name]=value
    return env


def ready(proc,url,timeout=25):
    deadline=time.monotonic()+timeout
    while proc.poll() is None and time.monotonic()<deadline:
        try:
            with launch.OPENER.open(url+"api/health",timeout=1) as response:
                health=json.load(response)
            with launch.OPENER.open(url,timeout=2) as response:
                html=response.status==200 and "text/html" in response.headers.get("Content-Type","")
            if health.get("status")=="ok" and html:return proc.poll() is None
        except (OSError,ValueError):pass
        time.sleep(.25)
    return False


def main():
    parser=argparse.ArgumentParser(description="Start isolated Personal Agent v1.2 candidate")
    parser.add_argument("--no-browser",action="store_true")
    parser.add_argument("--port",type=int,default=DEFAULT_PORT)
    parser.add_argument("--test-data-dir",help="Disposable synthetic acceptance directory only")
    parser.add_argument("--local-model",action="store_true",help=argparse.SUPPRESS)
    parser.add_argument("--phone-bridge",action="store_true",help="Explicitly enable pinned private USB-only localhost phone TLS service.")
    parser.add_argument("--local-image",action="store_true",help="Explicit opt-in for preconfigured local licensed ComfyUI provider; no download.")
    args=parser.parse_args()
    try:
        if os.name!="nt":raise RuntimeError("Windows candidate requires Windows.")
        if not 1024<=args.port<=65535 or args.port in (8765,8081,11434,18083,18084,18087,18787,8779,8780,8781,18085,8782,18086):
            raise ValueError("Select an isolated preview port, not a stable/model port.")
        if args.test_data_dir and not args.no_browser:raise ValueError("Acceptance directory requires --no-browser.")
        directory=test_data_dir(args.test_data_dir) if args.test_data_dir else preview_data_dir()
        runtime=ROOT/"runtime"/"python.exe"
        if not runtime.is_file() or not (ROOT/"web"/"out"/"index.html").is_file():
            raise RuntimeError("Portable candidate incomplete; extract the entire ZIP first.")
        if not launch.port_free(args.port):
            raise RuntimeError("Preview port occupied; no other process was stopped.")
        directory.mkdir(parents=True,exist_ok=True)
        url=f"http://{HOST}:{args.port}/"
        proc=subprocess.Popen([str(runtime),"-m","local_agent","--data-dir",str(directory),"--port",str(args.port)]+(["--phone-bridge"] if args.phone_bridge else []),cwd=ROOT,env=environment(args.local_model,args.local_image))
        try:
            if not ready(proc,url):raise RuntimeError("Isolated preview was not ready.")
            print("Candidate dashboard: "+url,flush=True)
            print("Open this candidate token file yourself: "+str(directory/"access.token"),flush=True)
            print("Keep this console open. Ctrl+C stops the owned candidate server.",flush=True)
            if not args.no_browser and not webbrowser.open(url,new=2):print("Open the candidate URL manually.")
            if args.test_data_dir:
                # Only the disposable test runner may request graceful shutdown via this marker.
                while proc.poll() is None:
                    if (directory.parent/"shutdown.request").is_file():return 0
                    time.sleep(.2)
                return proc.returncode
            return proc.wait()
        except KeyboardInterrupt:return 0
        finally:launch.terminate_owned(proc)
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc:
        print("Candidate launcher error: "+str(exc),file=sys.stderr);return 1


if __name__=="__main__":raise SystemExit(main())
