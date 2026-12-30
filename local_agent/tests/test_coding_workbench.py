import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.coding_workbench import Runner, _git_executable


def spec(op="add",left=2,right=3):
    return {"operation":op,"left":left,"right":right}


class RunnerSafety(unittest.TestCase):
    def test_actual_child_timeout_and_stop(self):
        executable=str(Path(sys.executable).resolve())
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with self.assertRaises(HTTPException) as timeout:
                Runner(lambda:False).run([executable,"-I","-S","-c","import time; time.sleep(3)"],root,timeout=.1)
            self.assertEqual(timeout.exception.status_code,504)
            stopped=threading.Event()
            timer=threading.Timer(.2,stopped.set)
            timer.start()
            try:
                with self.assertRaises(HTTPException) as stop:
                    Runner(stopped.is_set).run([executable,"-I","-S","-c","import time; time.sleep(3)"],root)
                self.assertEqual(stop.exception.status_code,423)
            finally:
                timer.cancel()

    def test_actual_child_output_is_bounded(self):
        executable=str(Path(sys.executable).resolve())
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(HTTPException) as too_large:
                Runner(lambda:False).run([executable,"-I","-S","-c","print('a'*70000)"],Path(folder))
            self.assertEqual(too_large.exception.status_code,504)


class WorkbenchPolicy(unittest.TestCase):
    def test_auth_scope_and_stop_release(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            c=TestClient(app)
            prefix="/api/coding-workbench/"
            payload={"action":"scaffold","spec":spec()}
            self.assertEqual(c.post(prefix+"preview",json=payload).status_code,401)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            self.assertEqual(c.post(prefix+"preview",json={**payload,"path":"../elsewhere"}).status_code,400)
            self.assertEqual(c.post(prefix+"preview",json={"action":"scaffold","spec":{"operation":"exec","left":2,"right":3}}).status_code,400)
            self.assertEqual(c.post(prefix+"preview",json={"action":"scaffold","spec":{**spec(),"code":"print(1)"}}).status_code,400)
            self.assertEqual(c.post(prefix+"preview",json={"action":"scaffold","spec":spec(left=True)}).status_code,400)
            self.assertEqual(c.get(prefix+"workspaces/"+"a"*32).status_code,404)
            p=c.post(prefix+"preview",json=payload).json()
            self.assertFalse(p["executed"])
            self.assertFalse((Path(folder)/"coding_workbenches").exists())
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,403)


def git_available():
    try: _git_executable(); return True
    except OSError: return False


@unittest.skipUnless(git_available(),"Trusted local Git unavailable")
class WorkbenchActual(unittest.TestCase):
    def test_scaffold_edit_test_commit_branch_and_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            c=TestClient(app)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/coding-workbench/"
            def preview(payload):
                r=c.post(prefix+"preview",json=payload)
                self.assertEqual(r.status_code,200,r.text[:300])
                self.assertFalse(r.json()["executed"])
                return r.json()
            def execute(p):
                r=c.post(prefix+"approve",json={"approval_token":p["approval_token"]})
                self.assertEqual(r.status_code,200,r.text[:300])
                self.assertTrue(r.json()["receipt"]["verified"])
                return r.json()
            p=preview({"action":"scaffold","spec":spec()})
            self.assertEqual(c.get(prefix+"workspaces").json()["workspaces"],[])
            created=execute(p)
            ident=created["workspace_id"]
            self.assertEqual(created["receipt"]["initial_test"]["actual"],5)
            self.assertNotEqual(created["receipt"]["initial_test"]["child_pid"],os.getpid())
            self.assertEqual(created["git_diff"],"")
            self.assertFalse(created["remote_push_available"])
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,403)
            p1=preview({"action":"edit","workspace_id":ident,"spec":spec("multiply",4,7)})
            p2=preview({"action":"edit","workspace_id":ident,"spec":spec("subtract",9,1)})
            self.assertIn("return 4 * 7",p1["diff"])
            edited=execute(p1)
            self.assertIn("return 4 * 7",edited["git_diff"])
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p2["approval_token"]}).status_code,409)
            self.assertEqual(c.post(prefix+"preview",json={"action":"commit","workspace_id":ident}).status_code,409)
            tested=execute(preview({"action":"test","workspace_id":ident}))
            self.assertEqual(tested["receipt"]["actual"],28)
            self.assertEqual(tested["receipt"]["syntax"],"passed")
            self.assertNotEqual(tested["receipt"]["child_pid"],os.getpid())
            committed=execute(preview({"action":"commit","workspace_id":ident}))
            self.assertNotEqual(created["commit_sha"],committed["commit_sha"])
            self.assertEqual(committed["git_diff"],"")
            branched=execute(preview({"action":"branch","workspace_id":ident}))
            self.assertEqual(branched["branch"],"workbench-review")
            self.assertEqual(branched["commit_sha"],committed["commit_sha"])
            self.assertEqual([r["action"] for r in branched["receipt_history"]],["branch","commit","test","edit","scaffold"])
            if os.getenv("PERSONAL_AGENT_CODING_QA_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"coding-workbench"
                out.mkdir(parents=True,exist_ok=True)
                receipts=[]
                for receipt in reversed(branched["receipt_history"]):
                    r={k:v for k,v in receipt.items() if k!="child_pid"}
                    if receipt.get("child_pid"):
                        r["distinct_child_pid_confirmed"]=receipt["child_pid"]!=os.getpid()
                    if "initial_test" in r:
                        initial=r["initial_test"]
                        r["initial_test"]={k:v for k,v in initial.items() if k!="child_pid"}
                        r["initial_test"]["distinct_child_pid_confirmed"]=initial["child_pid"]!=os.getpid()
                    receipts.append(r)
                evidence={"real_local_git":True,"generated_only":True,"remote_push_available":False,
                          "initial_commit":created["commit_sha"],"final_commit":committed["commit_sha"],
                          "final_branch":branched["branch"],"receipts":receipts,"actual_git_diff":edited["git_diff"]}
                (out/"receipts.json").write_bytes((json.dumps(evidence,indent=2)+"\n").encode())
            root=Path(folder)/"coding_workbenches"/ident
            self.assertFalse((root/".git"/"hooks").exists())
            # A hardlink to synthetic external test data is NOT opened or run.
            outside=Path(folder)/"other-synthetic.txt"
            outside.write_text("outside test fixture")
            os.link(outside,root/"outside.txt")
            self.assertEqual(c.get(prefix+"workspaces/"+ident).status_code,409)
            self.assertEqual(c.post(prefix+"preview",json={"action":"test","workspace_id":ident}).status_code,409)
            self.assertEqual(outside.read_text(),"outside test fixture")
            (root/"outside.txt").unlink()
            (root/"app.py").write_text("def calculate():\n    return 999\n")
            self.assertEqual(c.post(prefix+"preview",json={"action":"test","workspace_id":ident}).status_code,409)

    def test_git_configuration_tamper_before_execution(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            c=TestClient(app)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/coding-workbench/"
            p=c.post(prefix+"preview",json={"action":"scaffold","spec":spec()}).json()
            created=c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).json()
            ident=created["workspace_id"]
            root=Path(folder)/"coding_workbenches"/ident
            p=c.post(prefix+"preview",json={"action":"branch","workspace_id":ident}).json()
            with (root/".git"/"config").open("ab") as f:
                f.write(b"\n[user]\nname = synthetic altered identity\n")
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,409)
            self.assertEqual(c.get(prefix+"workspaces/"+ident).status_code,409)
