import base64
import json
import os
import sys
import subprocess
import unittest
from unittest.mock import patch
from local_agent.scratch_application import ScratchApplication
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from local_agent.app import create_app


class DedicatedLaunchPolicy(unittest.TestCase):
    def test_no_arbitrary_application_and_stop_revokes_launch(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            with TestClient(app) as c:
                prefix="/api/computer-fixture/launch/"
                self.assertEqual(c.post(prefix+"preview",json={"application_id":"owned_scratch_note"}).status_code,401)
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                self.assertEqual(c.post(prefix+"preview",json={"application_id":"notepad.exe"}).status_code,400)
                self.assertEqual(c.post(prefix+"preview",json={"application_id":"owned_scratch_note","pid":1}).status_code,400)
                preview=c.post(prefix+"preview",json={"application_id":"owned_scratch_note"}).json()
                self.assertFalse(preview["launched"])
                self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(c.post(prefix+"approve",json={"application_id":"owned_scratch_note","approval_token":preview["approval_token"]}).status_code,403)


class ScratchChildImport(unittest.TestCase):
    def test_isolated_child_does_not_import_web_or_crypto_dependencies(self):
        root=Path(__file__).resolve().parents[2]
        code="import sys;sys.path.insert(0,sys.argv[1]);import local_agent.scratch_application;assert 'fastapi' not in sys.modules;assert 'cryptography' not in sys.modules"
        child=subprocess.run([sys.executable,"-I","-c",code,str(root)],capture_output=True,timeout=10)
        self.assertEqual(child.returncode,0,child.stderr.decode(errors="replace"))

@unittest.skipUnless(sys.platform=="win32" and os.getenv("PERSONAL_AGENT_NATIVE_COMPUTER_LIVE")=="1",
                     "Opt-in actual Windows dedicated scratch application")
class DedicatedActual(unittest.TestCase):
    def test_actual_distinct_process_navigation_recovery_export_takeover_stop(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            with TestClient(app) as c:
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                prefix="/api/computer-fixture/launch/"
                preview=c.post(prefix+"preview",json={"application_id":"owned_scratch_note"}).json()
                request={"application_id":"owned_scratch_note","approval_token":preview["approval_token"]}
                launched=c.post(prefix+"approve",json=request)
                self.assertEqual(launched.status_code,200,launched.text[:200])
                obs=launched.json()
                self.assertTrue(obs["dedicated_process"])
                self.assertEqual(obs["application_id"],"owned_scratch_note")
                self.assertNotEqual(obs["proof"]["process_id"],os.getpid())
                self.assertEqual(c.post(prefix+"approve",json=request).status_code,403)
                pid=obs["proof"]["process_id"]
                hwnd=obs["proof"]["window_handle"]
                initial_png=obs["screenshot_png_base64"]
                path="/api/computer-fixture/"+obs["session_id"]
                def plan(o,action,target,**extra):
                    r=c.post(path+"/plan",json={"observation_nonce":o["observation_nonce"],"action":action,"target":target,**extra})
                    self.assertEqual(r.status_code,200,r.text[:200])
                    return r.json()
                def execute(p):
                    r=c.post(path+"/execute",json={"approval_token":p["approval_token"]})
                    self.assertEqual(r.status_code,200,r.text[:200])
                    n=r.json()
                    self.assertEqual(n["proof"]["process_id"],pid)
                    self.assertEqual(n["proof"]["window_handle"],hwnd)
                    return n
                recovered=execute(plan(obs,"navigate","editor",text="top"))
                self.assertTrue(recovered["recovery_required"])
                self.assertIsNone(recovered["receipt"])
                self.assertNotEqual(recovered["observation_nonce"],obs["observation_nonce"])
                self.assertEqual(c.post(path+"/plan",json={"observation_nonce":obs["observation_nonce"],"action":"navigate","target":"editor","text":"bottom"}).status_code,409)
                obs=c.post(path+"/observe",json={}).json()
                bottom=execute(plan(obs,"navigate","editor",text="bottom"))
                self.assertGreater(bottom["first_visible_line"],obs["first_visible_line"])
                self.assertNotEqual(bottom["screenshot_sha256"],obs["screenshot_sha256"])
                note=execute(plan(bottom,"type","editor",text="Authorized scratch note"))
                self.assertTrue(note["text"].startswith("Authorized scratch note"))
                dest=Path(folder)/"workspace"/"scratch-note.txt"
                p=plan(note,"export","editor")
                self.assertEqual(p["value"],{"path":"scratch-note.txt","text":"Authorized scratch note"})
                self.assertFalse(dest.exists())
                exported=execute(p)
                self.assertTrue(exported["receipt"]["file"]["exact_readback"])
                self.assertEqual(dest.read_text(),"Authorized scratch note")
                self.assertEqual(len(app.state.engine.workspace_files()["workspace_files"]),1)
                self.assertEqual(c.post(path+"/execute",json={"approval_token":p["approval_token"]}).status_code,403)
                duplicate=execute(plan(exported,"export","editor"))
                self.assertTrue(duplicate["recovery_required"])
                self.assertEqual(dest.read_text(),"Authorized scratch note")
                owner=c.post(path+"/takeover",json={}).json()
                self.assertTrue(owner["manual_takeover"])
                self.assertEqual(c.post(path+"/observe",json={}).status_code,423)
                self.assertEqual(c.post(path+"/return",json={"lease_token":owner["lease_token"],"confirm_reset":True}).status_code,200)
                exited=[]
                original=ScratchApplication.close
                def checked_close(child):
                    original(child)
                    exited.append(child.proc.pid==pid and child.proc.poll() is not None)
                with patch.object(ScratchApplication,"close",checked_close):
                    self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertEqual(exited,[True])
                if os.getenv("PERSONAL_AGENT_SCRATCH_QA_EVIDENCE")=="1":
                    output=Path(__file__).resolve().parents[2]/"qa-evidence"/"authorized-scratch-app"
                    output.mkdir(parents=True,exist_ok=True)
                    (output/"observed.png").write_bytes(base64.b64decode(initial_png))
                    (output/"verified.png").write_bytes(base64.b64decode(exported["screenshot_png_base64"]))
                    receipts=[]
                    for item in (bottom,note,exported):
                        receipt=item["receipt"]
                        selected={k:receipt[k] for k in ("action","target","verified_readback","before_sha256","after_sha256","scope")}
                        if "file" in receipt:
                            selected["file"]={k:receipt["file"][k] for k in ("path","size","sha256","exact_readback","registered_workspace")}
                        receipts.append(selected)
                    evidence={"actual_win32":True,"dedicated_child_distinct":True,
                              "child_exit_confirmed":True,"scope":"app-owned scratch note only",
                              "no_change_recovery_verified":True,"duplicate_no_overwrite_verified":True,
                              "screen_interpretation":"verified native control semantics, not OCR",
                              "receipts":receipts}
                    (output/"receipts.json").write_bytes((json.dumps(evidence,indent=2)+"\n").encode())
                self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(c.post(path+"/observe",json={}).status_code,423)
