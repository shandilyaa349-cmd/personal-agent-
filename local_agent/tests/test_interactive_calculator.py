import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.interactive_calculator import artifact,accept,verify_receipt,_available
from local_agent.coding_intent import verify_artifact_record
from local_agent.tests.test_coding_intent import git_available


class InteractivePolicy(unittest.TestCase):
    def test_arbitrary_html_rejected_before_launch(self):
        spec={"operation":"add","left":2,"right":3}
        with self.assertRaises(ValueError):
            accept(spec,artifact(spec)+b"<script>fetch('https://example.org')</script>",lambda:None)

    def test_receipt_rejects_false_result(self):
        spec={"operation":"add","left":2,"right":3}
        with self.assertRaises(ValueError):
            verify_receipt(spec,artifact(spec),{"test":"passed","vectors":[]})


@unittest.skipUnless(_available() and git_available(),"Optional actual Chromium/Git unavailable")
class InteractiveActual(unittest.TestCase):
    def test_exact_approval_actual_browser_download_and_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp));c=TestClient(app)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/coding-workbench/workflows/"
            def preview(prompt,workspace=None):
                q={"prompt":prompt,"interactive":True}
                if workspace:q["workspace_id"]=workspace
                response=c.post(prefix+"preview",json=q)
                self.assertEqual(response.status_code,200,response.text)
                p=response.json()
                self.assertIn("<script>",p["approved_artifact_diff"])
                self.assertFalse(p["executed"])
                return p
            def approve(p):
                response=c.post(prefix+"approve",json={"approval_token":p["approval_token"]})
                self.assertEqual(response.status_code,200,response.text)
                r=response.json()
                self.assertTrue(r["interactive"])
                self.assertTrue(r["visual_browser_verified"])
                self.assertEqual(r["artifact_sha256"],p["approved_artifact_sha256"])
                self.assertEqual(r["browser_receipt"]["network_requests"],0)
                self.assertEqual(len(r["browser_receipt"]["vectors"]),5)
                self.assertTrue(all(v["actual"]==v["expected"] for v in r["browser_receipt"]["vectors"]))
                response=c.get(r["artifact_url"]);self.assertEqual(response.status_code,200)
                self.assertEqual(hashlib.sha256(response.content).hexdigest(),r["artifact_sha256"])
                self.assertIn("connect-src 'none'",response.headers["content-security-policy"])
                self.assertIn("sandbox allow-scripts",response.headers["content-security-policy"])
                self.assertEqual(verify_artifact_record(r["workflow_id"],r["workspace_id"],json.dumps(r),response.content,r["artifact_sha256"])["actual"],r["actual"])
                return r,response.content
            p=preview("create calculator that adds 2 and 3; expected 5")
            first,_=approve(p)
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,403)
            second,data=approve(preview("update calculator that multiplies 4 and 7; expected 28",first["workspace_id"]))
            self.assertEqual(second["baseline"]["test"],"failed")
            self.assertEqual(second["baseline"]["actual"],5)
            self.assertEqual(second["actual"],28)
            self.assertTrue(second["fixed"])
            self.assertNotEqual(first["commit_sha"],second["commit_sha"])
            pending=preview("update calculator that adds 1 and 1; expected 2",first["workspace_id"])
            c.post("/api/stop");c.post("/api/resume")
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":pending["approval_token"]}).status_code,403)
            if os.getenv("PERSONAL_AGENT_INTERACTIVE_QA_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"v10-interactive-calculator"
                out.mkdir(parents=True,exist_ok=True)
                (out/"calculator.html").write_bytes(data)
                keep={"browser_receipt":second["browser_receipt"],"actual":second["actual"],"expected":second["expected"],
                      "fixed":second["fixed"],"baseline_test":second["baseline"]["test"],"baseline_actual":second["baseline"]["actual"],
                      "artifact_sha256":second["artifact_sha256"],"commit_sha":second["commit_sha"]}
                (out/"receipt.json").write_bytes((json.dumps(keep,indent=2)+"\n").encode())

    def test_encrypted_interactive_backup_restore(self):
        from local_agent import backup,maintenance
        with tempfile.TemporaryDirectory() as tmp:
            parent=Path(tmp).resolve()
            root=parent/"interactive-source"
            maintenance.initialize_disposable(root)
            app=create_app(root);c=TestClient(app)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/coding-workbench/workflows/"
            p=c.post(prefix+"preview",json={"prompt":"create calculator that adds 2 and 3; expected 5","interactive":True})
            self.assertEqual(p.status_code,200,p.text)
            r=c.post(prefix+"approve",json={"approval_token":p.json()["approval_token"]})
            self.assertEqual(r.status_code,200,r.text)
            result=r.json();original=c.get(result["artifact_url"]).content
            phrase="synthetic-interactive-backup-passphrase"
            path=parent/"interactive-backup.paos"
            created=backup.create_backup(root,path,passphrase=phrase)
            destination=parent/"interactive-restored"
            backup.restore_backup(path,created["sha256"],destination,passphrase=phrase)
            restored=create_app(destination);rc=TestClient(restored)
            self.assertTrue(restored.state.engine.stopped())
            self.assertNotEqual(restored.state.engine.token,app.state.engine.token)
            rc.headers["Authorization"]="Bearer "+restored.state.engine.token
            artifact_response=rc.get(result["artifact_url"])
            self.assertEqual(artifact_response.status_code,200,artifact_response.text[:200])
            self.assertEqual(artifact_response.content,original)
            self.assertEqual(hashlib.sha256(original).hexdigest(),result["artifact_sha256"])
            self.assertIn("script-src 'sha256-",artifact_response.headers["content-security-policy"])
            with restored.state.engine.tx() as db:
                row=db.execute("SELECT result FROM coding_intent_workflows WHERE id=?",(result["workflow_id"],)).fetchone()
                record=json.loads(row[0]);record["browser_receipt"]["vectors"][0]["actual"]="wrong"
                db.execute("UPDATE coding_intent_workflows SET result=? WHERE id=?",(json.dumps(record),result["workflow_id"]))
            self.assertEqual(rc.get(result["artifact_url"]).status_code,409)
