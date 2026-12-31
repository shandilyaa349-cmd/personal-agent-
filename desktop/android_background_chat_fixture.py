"""Actual hosted Android UI -> signed TLS -> laptop worker -> reopened UI.

Model inference is a deliberately synthetic host adapter, held until candidate app
is closed. This proves the workflow and persisted state, not actual LLM output.
Never invoke on a physical device.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop.android_remote_task_fixture import (
    PACKAGE, RUNNER, BACKGROUND_CLASS, encode, instrument_command, require_instrument_success,
)
from fastapi.testclient import TestClient
from local_agent.app import create_app

TEXT="Write a short synthetic orchard note"
RESPONSE="Synthetic background response from hosted UI fixture."
PHONE_PORT=18787


def configure_fixture_reverse(bridge):
    """Bind a fresh host socket but preserve the exact fixed Android Host header.

    adb reverse changes only the TCP destination, not TLS identity or HTTP Host.
    The production bridge and its fixed port are never changed.
    """
    if bridge.thread is not None or bridge.socket is not None or bridge.port!=PHONE_PORT:
        raise RuntimeError("Require fresh isolated fixture bridge")
    bridge.port=0
    production_api=bridge._api
    bridge._api=lambda _bound_port: production_api(PHONE_PORT)


def verified_host_port(bridge):
    if not bridge.active() or bridge.socket is None:
        raise RuntimeError("Fixture TLS bridge not active")
    address,port=bridge.socket.getsockname()
    if address!="127.0.0.1" or not 1<=port<=65535 or port==PHONE_PORT or port!=bridge.port:
        raise RuntimeError("Fixture did not bind a distinct ephemeral loopback port")
    return port


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--serial",required=True)
    parser.add_argument("--confirm-disposable-fixture",action="store_true")
    parser.add_argument("--evidence",type=Path,required=True)
    args=parser.parse_args()
    if not args.confirm_disposable_fixture or not re.fullmatch(r"emulator-[0-9]{1,6}",args.serial):
        raise SystemExit("Refuse non-emulator or unconfirmed device")
    adb=shutil.which("adb")
    if not adb:
        sdk=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        adb=str(Path(sdk,"platform-tools","adb")) if sdk else None
    if not adb:
        raise SystemExit("ADB unavailable")

    def run(*command,timeout=90):
        # Never log arguments containing offer material or raw device output.
        return subprocess.run([adb,"-s",args.serial,*command],capture_output=True,text=True,timeout=timeout)
    def call(*command,timeout=90):
        result=run(*command,timeout=timeout)
        if result.returncode:
            raise RuntimeError("Emulator command failed: "+command[0])
        return result.stdout
    def instrument(method,**kwargs):
        out=call(*instrument_command(method,fixture_class=BACKGROUND_CLASS,**kwargs),timeout=150)
        require_instrument_success(out,method,fixture_class=BACKGROUND_CLASS)
        return out
    def value(output,name,pattern):
        found=re.findall(r"(?m)^INSTRUMENTATION_STATUS: "+name+r"=("+pattern+r")\s*$",output)
        if len(found)!=1:
            raise RuntimeError("Missing unique explicit background fixture evidence: "+name)
        return found[0]
    def absent():
        p=run("shell","pidof",PACKAGE,timeout=10)
        return p.returncode==1 and not p.stdout.strip()
    qemu=call("shell","getprop","ro.kernel.qemu").strip()
    hardware=call("shell","getprop","ro.hardware").strip()
    if qemu!="1" and hardware not in {"ranchu","goldfish"}:
        raise SystemExit("ADB target is not a verified emulator")
    if any(not call("shell","pm","path",package).strip().startswith("package:") for package in (PACKAGE,PACKAGE+".test")):
        raise SystemExit("Expected candidate and test APKs not installed")
    registered=call("shell","pm","list","instrumentation",PACKAGE)
    if "instrumentation:"+RUNNER+" (target="+PACKAGE+")" not in registered.splitlines():
        raise SystemExit("Expected instrumentation runner not registered")
    if "tcp:18787" in call("reverse","--list"):
        raise SystemExit("Existing reverse mapping present; do not replace")

    entered=threading.Event()
    release=threading.Event()
    calls=[]
    def fixture_draft(prompt,model):
        calls.append(prompt)
        entered.set()
        if not release.wait(120):
            raise RuntimeError("Hosted background fixture gate timed out")
        return RESPONSE

    reverse=False
    with tempfile.TemporaryDirectory(prefix="pa-android-background-ui-") as td:
        root=Path(td)
        key=root/"synthetic-adapter-key"
        key.write_text("x"*40,encoding="ascii")
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"synthetic-local-fixture",
                "PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),"PERSONAL_AGENT_OLLAMA_MODEL":""}), \
             patch("local_agent.resource_report.system_memory",
                   return_value={"available_bytes":2*1024**3,"source":"synthetic admission fixture"}), \
             patch("local_agent.llama.draft",side_effect=fixture_draft):
            app=create_app(root/"data",enable_phone_bridge=True)
            bridge=app.state.phone_bridge
            configure_fixture_reverse(bridge)
            with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",20000)) as owner:
                engine=app.state.engine
                headers={"Authorization":"Bearer "+engine.token}
                host_port=verified_host_port(bridge)
                try:
                    # Candidate-only preparation; never clear any device data or other app.
                    prepared=instrument("prepareBackgroundIdentity")
                    public=value(prepared,"fixture_public",r"[A-Za-z0-9_-]{122}")
                    fingerprint=value(prepared,"fixture_fingerprint",r"[a-f0-9]{64}")
                    assert hashlib.sha256(base64.urlsafe_b64decode(public+"==")).hexdigest()==fingerprint
                    session=owner.post("/api/sessions",headers=headers,json={"title":"Disposable background UI fixture"})
                    assert session.status_code==200
                    sid=session.json()["id"]
                    scopes=sorted(prefix+sid for prefix in ("chat.submit:","chat_progress.read:","session.read:"))
                    offer=owner.post("/api/phone-owner/offers",headers=headers,
                        json={"label":"Disposable Android background UI fixture","public_key":public,
                              "fingerprint":fingerprint,"scopes":scopes,"confirm":True})
                    assert offer.status_code==200
                    offer=offer.json()
                    assert offer["scopes"]==scopes and offer["certificate_sha256"]==bridge.pin
                    call("reverse","--no-rebind","tcp:18787",f"tcp:{host_port}")
                    reverse=True
                    submitted=instrument("submitThroughUi",fixtureOffer=encode(json.dumps(offer,separators=(",",":")).encode()),
                                         fixturePin=bridge.pin)
                    assert value(submitted,"fixture_background_ui_submitted",r"true")=="true"
                    did=value(submitted,"fixture_background_device",r"[a-f0-9]{32}")
                    assert entered.wait(8),"Actual host worker did not enter the synthetic model adapter"
                    with engine.tx() as c:
                        jobs=c.execute("SELECT * FROM phone_chat_jobs WHERE session_id=?",(sid,)).fetchall()
                        assert len(jobs)==1 and jobs[0]["device_id"]==did and jobs[0]["state"]=="running"
                        assert jobs[0]["digest"]==hashlib.sha256(TEXT.encode()).hexdigest()
                        message_id=jobs[0]["message_id"]
                    # Instrumentation Activity has already closed. Force-stop only
                    # the exact disposable candidate and verify its process absence
                    # before permitting the independent laptop worker to complete.
                    call("shell","am","force-stop",PACKAGE)
                    for _ in range(20):
                        if absent():
                            break
                        time.sleep(.25)
                    assert absent(),"Candidate process still present"
                    with engine.tx() as c:
                        row=c.execute("SELECT state FROM phone_chat_jobs WHERE message_id=?",(message_id,)).fetchone()
                        assert row is not None and row["state"]=="running"
                    release.set()
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        assert absent(),"Candidate reopened before host completion"
                        with engine.tx() as c:
                            row=c.execute("SELECT state,prompt FROM phone_chat_jobs WHERE message_id=?",(message_id,)).fetchone()
                        if row and row["state"] in {"completed","failed","interrupted"}:
                            break
                        time.sleep(.2)
                    assert row is not None and row["state"]=="completed" and row["prompt"] is None
                    assert absent(),"Candidate process not closed at completion"
                    persisted=owner.get("/api/sessions/"+sid,headers=headers)
                    assert persisted.status_code==200
                    messages=persisted.json()["messages"]
                    assert len(messages)==2 and messages[0]["id"]==message_id
                    assert messages[0]["text"]==TEXT and messages[1]["text"]==RESPONSE
                    assert len(calls)==1
                    reopened=instrument("reopenAndRefreshUi")
                    assert value(reopened,"fixture_background_ui_reopened",r"true")=="true"
                    assert value(reopened,"fixture_background_device",r"[a-f0-9]{32}")==did
                    proof={"status":"PASS","platform":"disposable Android API emulator UI, not physical phone",
                           "actual_signed_ui_submit":True,"app_process_absent_during_host_completion":True,
                           "host_durable_completed":True,"reopened_actual_ui_refresh":True,
                           "same_device_grant":True,"one_background_turn":True,
                           "model":"synthetic deterministic adapter; no actual model quality claim",
                           "owner_token_sent":False,"fixtures_only":True,
                           "host_loopback_ephemeral_port":True,"device_fixed_port":PHONE_PORT}
                    args.evidence.parent.mkdir(parents=True,exist_ok=True)
                    args.evidence.write_text(json.dumps(proof,indent=2),encoding="utf-8")
                    print(json.dumps(proof))
                finally:
                    release.set()
                    if reverse:
                        call("reverse","--remove","tcp:18787")


if __name__=="__main__":
    main()
