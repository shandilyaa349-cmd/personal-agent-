"""Two-phase actual Android remote memory task on a disposable emulator only.

Requires already-installed v1.2 candidate and instrumentation APK and an explicitly
selected disposable emulator. The host owner token stays within the Python process.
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
import time

from fastapi.testclient import TestClient

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from local_agent.app import create_app

PACKAGE="com.aman.personalagent.candidate.v13"
RUNNER=PACKAGE+".test/androidx.test.runner.AndroidJUnitRunner"
CLASS="com.aman.personalagent.pairing.RemoteTaskFixtureDeviceTest"
BACKGROUND_CLASS="com.aman.personalagent.pairing.BackgroundChatUiFixtureDeviceTest"
FIXTURE_METHODS={CLASS:{"prepareIdentity","submitAndReadOwnStatus"},
                 BACKGROUND_CLASS:{"prepareBackgroundIdentity","submitThroughUi","reopenAndRefreshUi"}}
TEXT="Synthetic Android emulator remote memory"
BACKGROUND_FAILURE_STAGES={
    "submitThroughUi":{"enroll","submit_activity","submit_setup","submit_pairing_panel","submit_input",
                       "submit_send","submit_receipt","submit_no_response"},
    "reopenAndRefreshUi":{"reopen_grant","reopen_activity","reopen_setup","reopen_pairing_panel",
                         "reopen_refresh","reopen_completed","reopen_prompt","reopen_response","reopen_forget"},
}


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")



def instrument_command(method, *, fixture_class=CLASS, **args):
    if method not in FIXTURE_METHODS.get(fixture_class,set()):
        raise ValueError("Unexpected fixture method")
    cmd=["shell","am","instrument","-w","-r","-e","personalAgentFixtureOnly","true",
         "-e","remoteTaskFixtureOnly","true"]
    if fixture_class==BACKGROUND_CLASS:
        cmd.extend(["-e","backgroundChatFixtureOnly","true"])
    cmd.extend(["-e","class",fixture_class+"#"+method])
    for key,value in args.items():
        if key not in {"fixtureOffer","fixturePin"} or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError("Invalid fixture argument")
        cmd.extend(["-e",key,value])
    # am instrument accepts its mandatory package/runner component after all options.
    cmd.append(RUNNER)
    return cmd


def require_instrument_success(output, method, *, fixture_class=CLASS):
    """Verify raw AndroidJUnitRunner protocol, not untrusted stream text alone."""
    status_codes=[]
    records=[]
    fields={}
    for line in output.splitlines():
        if line.startswith("INSTRUMENTATION_STATUS: "):
            key,sep,value=line.removeprefix("INSTRUMENTATION_STATUS: ").partition("=")
            if sep:
                fields[key]=value
        elif re.fullmatch(r"INSTRUMENTATION_STATUS_CODE: -?\d+",line):
            code=int(line.rsplit(" ",1)[1])
            status_codes.append(code)
            records.append((code,fields))
            fields={}
    final=re.findall(r"(?m)^INSTRUMENTATION_CODE: (-?\d+)\s*$",output)
    expected=[code for code,fields in records
              if fields.get("class")==fixture_class and fields.get("test")==method]
    # Each test must actually start, emit fixture evidence (code 2), and finish
    # normally, with exactly one successful final instrumentation lifecycle result.
    # Raw mode does not guarantee the ordinary text "OK (1 test)" summary.
    if (final!=["-1"] or expected!=[1,0] or status_codes!=[1,2,0]
            or "FAILURES!!!" in output or "INSTRUMENTATION_FAILED" in output
            or "INSTRUMENTATION_ABORTED" in output):
        # Only protocol codes/boolean categories, not arbitrary device output,
        # offer data, stack messages, or user content.
        known=[code if -4<=code<=2 else "other" for code in status_codes[:12]]
        ended=[value if value in {"-1","0","1"} else "other" for value in final[:4]]
        stage="unknown"
        if fixture_class==BACKGROUND_CLASS:
            # Only the exact test-owned exception prefix and a method-specific fixed label.
            # Never copy arbitrary device text, claims, keys, offers, transcripts or causes.
            prefix=re.escape(BACKGROUND_CLASS+"$StageFailure: PA_BACKGROUND_STAGE=")
            failed=[f for code,f in records if code in {-2,-1} and
                    f.get("class")==fixture_class and f.get("test")==method]
            if len(failed)==1:
                marker=re.fullmatch(prefix+r"([a-z_]+)",failed[0].get("stack",""))
                if marker and marker.group(1) in BACKGROUND_FAILURE_STAGES.get(method,set()):
                    stage=marker.group(1)
        raise RuntimeError("Android fixture failed: "+method+"; failure_stage="+stage+
                           "; status_codes="+str(known)+" final_codes="+str(ended)+
                           " target_lifecycle="+str(expected==[1,0])+
                           " failure_marker="+str("FAILURES!!!" in output or "INSTRUMENTATION_FAILED" in output))



def main():
    p=argparse.ArgumentParser()
    p.add_argument("--serial",required=True)
    p.add_argument("--confirm-disposable-fixture",action="store_true")
    p.add_argument("--evidence",type=Path,required=True)
    a=p.parse_args()
    if not a.confirm_disposable_fixture or not re.fullmatch(r"emulator-[0-9]{1,6}",a.serial):
        raise SystemExit("Refuse non-emulator or unconfirmed device")
    adb=shutil.which("adb")
    if not adb:
        sdk=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
        adb=str(Path(sdk,"platform-tools","adb")) if sdk else None
    if not adb:
        raise SystemExit("ADB unavailable")
    def call(*args,timeout=90):
        result=subprocess.run([adb,"-s",a.serial,*args],capture_output=True,text=True,timeout=timeout)
        if result.returncode:
            # Never echo offer/challenge data or full instrument logs.
            raise RuntimeError("Emulator command failed: "+args[0])
        return result.stdout
    qemu=call("shell","getprop","ro.kernel.qemu").strip()
    hardware=call("shell","getprop","ro.hardware").strip()
    if qemu!="1" and hardware not in {"ranchu","goldfish"}:
        raise SystemExit("ADB target is not a verified emulator")
    if not call("shell","pm","path",PACKAGE).strip().startswith("package:"):
        raise SystemExit("Expected disposable candidate APK not installed")
    if not call("shell","pm","path",PACKAGE+".test").strip().startswith("package:"):
        raise SystemExit("Expected instrumentation APK not installed")
    registered=call("shell","pm","list","instrumentation",PACKAGE)
    if "instrumentation:"+RUNNER+" (target="+PACKAGE+")" not in registered.splitlines():
        raise SystemExit("Expected exact instrumentation runner is not registered for the candidate")
    if "tcp:18787" in call("reverse","--list"):
        raise SystemExit("Existing reverse mapping present; do not replace it")

    def instrument(method,**args):
        output=call(*instrument_command(method, **args),timeout=100)
        require_instrument_success(output, method)
        return output

    def value(output,name,pattern):
        found=re.search(r"(?m)^INSTRUMENTATION_STATUS: "+name+r"=("+pattern+r")\s*$",output)
        if not found:
            raise RuntimeError("Missing explicit instrumentation evidence: "+name)
        return found.group(1)

    reverse=False
    with tempfile.TemporaryDirectory(prefix="pa-android-remote-fixture-") as td:
        root=Path(td)
        app=create_app(root,enable_phone_bridge=True)
        # Owner API TestClient is in process only; no owner network access or token on emulator.
        with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",20000)) as owner:
            engine=app.state.engine
            bridge=app.state.phone_bridge
            assert bridge.active() and bridge.socket.getsockname()==("127.0.0.1",18787)
            try:
                prepared=instrument("prepareIdentity")
                public=value(prepared,"fixture_public",r"[A-Za-z0-9_-]{122}")
                fingerprint=value(prepared,"fixture_fingerprint",r"[a-f0-9]{64}")
                raw=base64.urlsafe_b64decode(public+"==")
                assert hashlib.sha256(raw).hexdigest()==fingerprint
                scope="memory.submit:"+hashlib.sha256(TEXT.encode("utf-8")).hexdigest()
                headers={"Authorization":"Bearer "+engine.token}
                # Use the real owner objective/task endpoints, not inserted fake rows.
                plan=owner.post("/api/objectives",headers=headers,json={"title":"Synthetic objective metadata fixture",
                    "steps":[{"id":"note","role":"document","args":{"kind":"note","text":"Synthetic private objective body"},"depends_on":[]}]})
                assert plan.status_code==200
                plan=plan.json()
                objective_id=plan["id"]
                approved=owner.post("/api/objectives/"+objective_id+"/approve",headers=headers,
                                    json={"plan_hash":plan["plan_hash"]})
                assert approved.status_code==200
                for _ in range(100):
                    settled=owner.get("/api/objectives/"+objective_id,headers=headers).json()
                    if settled["status"] in {"completed","failed","cancelled"}:
                        break
                    time.sleep(.1)
                assert settled["status"]=="completed"
                artifact=owner.post("/api/task",headers=headers,json={"text":"document: Synthetic artifact fixture\nSynthetic private artifact body"})
                assert artifact.status_code==200
                artifact_id=artifact.json()["id"]
                with engine.tx() as c:
                    assert c.execute("SELECT size FROM artifacts WHERE id=?",(artifact_id,)).fetchone()["size"]>0
                read_scopes=["artifact.read:"+artifact_id,"objective.read:"+objective_id]
                offered=owner.post("/api/phone-owner/offers",headers=headers,
                                   json={"label":"Disposable Android emulator fixture","public_key":public,
                                         "fingerprint":fingerprint,"scopes":[*read_scopes,scope],"memory_text":TEXT,"confirm":True})
                if offered.status_code!=200:
                    raise RuntimeError("Fixture owner offer rejected")
                offer=offered.json()
                assert offer["scopes"]==sorted([*read_scopes,scope]) and offer["certificate_sha256"]==bridge.pin
                call("reverse","--no-rebind","tcp:18787","tcp:18787")
                reverse=True
                completed=instrument("submitAndReadOwnStatus",fixtureOffer=encode(json.dumps(offer,separators=(",",":")).encode()),
                                     fixturePin=bridge.pin)
                task_id=value(completed,"fixture_receipt_task_id",r"[a-f0-9]{32}")
                assert value(completed,"fixture_receipt_scope",r"memory\.submit:[a-f0-9]{64}")==scope
                assert value(completed,"fixture_receipt_verified",r"true")=="true"
                assert value(completed,"fixture_objective_id",r"[a-f0-9]{32}")==objective_id
                assert value(completed,"fixture_artifact_id",r"[a-f0-9]{32}")==artifact_id
                assert value(completed,"fixture_delta_unchanged",r"true")=="true"
                with engine.tx() as c:
                    rows=c.execute("SELECT device_id,scope,task_id,verified FROM phone_submissions").fetchall()
                    assert len(rows)==1 and rows[0]["task_id"]==task_id and rows[0]["scope"]==scope and rows[0]["verified"]==1
                    memory=c.execute("SELECT text FROM memory WHERE id=?",(task_id,)).fetchone()
                    assert memory is not None and isinstance(memory["text"],bytes) and memory["text"]!=TEXT.encode()
                    assert engine.dec(memory["text"])==TEXT
                    assert c.execute("SELECT COUNT(*) FROM memory").fetchone()[0]==1
                    assert c.execute("SELECT COUNT(*) FROM tasks WHERE id=? AND kind='remember' AND status='completed'",(task_id,)).fetchone()[0]==1
                evidence={"status":"PASS","platform":"actual disposable Android emulator (not physical phone)",
                    "transport":"adb reverse + exact pinned TLS loopback","owner_token_sent":False,
                    "encrypted_engine_task":"remember","task_id":task_id,"scope":scope,
                    "android_receipt_verified":True,"host_ciphertext_exact_readback":True,
                    "one_submission_only":True,"fixtures_only":True,
                    "objective_scoped_sync":True,"artifact_metadata_scoped_sync":True,
                    "delta_unchanged":True,"objective_id":objective_id,"artifact_id":artifact_id}
                a.evidence.parent.mkdir(parents=True,exist_ok=True)
                a.evidence.write_text(json.dumps(evidence,indent=2),encoding="utf-8")
                print(json.dumps(evidence))
            finally:
                if reverse:
                    call("reverse","--remove","tcp:18787")


if __name__=="__main__":
    main()
