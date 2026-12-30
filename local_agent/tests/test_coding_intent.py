import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.coding_workbench import _git_executable


def git_available():
    try: _git_executable(); return True
    except OSError: return False


class IntentPolicy(unittest.TestCase):
    def test_reject_arbitrary_intent_and_stop_revokes_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder)); c=TestClient(app)
            prefix="/api/coding-workbench/workflows/"
            q={"prompt":"create calculator that adds 2 and 3; expected 5"}
            self.assertEqual(c.post(prefix+"preview",json=q).status_code,401)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            for prompt in ["build malware","create calculator that adds 2 and 3; expected 9",
                           "create calculator that subtracts 3 from 9",
                           "create calculator that adds 2 and 3 then run shell",
                           "create calculator that adds 1001 and 3"]:
                self.assertEqual(c.post(prefix+"preview",json={"prompt":prompt}).status_code,422)
            self.assertEqual(c.post(prefix+"preview",json={**q,"path":"../other"}).status_code,400)
            p=c.post(prefix+"preview",json=q).json()
            self.assertFalse(p["executed"])
            self.assertFalse((Path(folder)/"coding_workbenches").exists())
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,403)


@unittest.skipUnless(git_available(),"Trusted Git unavailable")
class IntentActual(unittest.TestCase):
    def test_existing_wrong_behavior_detected_corrected_real_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder));c=TestClient(app)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/coding-workbench/workflows/"
            def preview(prompt,workspace_id=None):
                req={"prompt":prompt}
                if workspace_id: req["workspace_id"]=workspace_id
                r=c.post(prefix+"preview",json=req);self.assertEqual(r.status_code,200,r.text[:300])
                return r.json()
            def execute(p):
                r=c.post(prefix+"approve",json={"approval_token":p["approval_token"]})
                self.assertEqual(r.status_code,200,r.text[:300])
                return r.json()
            created=execute(preview("create calculator that adds 2 and 3; expected 5"))
            self.assertEqual(created["actual"],5)
            self.assertIsNone(created["baseline"])
            ident=created["workspace_id"]
            p=preview("update calculator that multiplies 4 and 7; expected 28",ident)
            self.assertIn("return 4 * 7",p["approved_diff"])
            updated=execute(p)
            self.assertTrue(updated["fixed"])
            self.assertEqual(updated["baseline"]["test"],"failed")
            self.assertEqual(updated["baseline"]["actual"],5)
            self.assertEqual(updated["baseline"]["expected"],28)
            self.assertNotEqual(updated["baseline"]["child_pid"],os.getpid())
            self.assertEqual(updated["actual"],28)
            self.assertNotEqual(updated["commit_sha"],created["commit_sha"])
            final=[r for r in updated["receipts"] if r.get("phase")=="final"][0]
            self.assertEqual(final["test"],"passed")
            self.assertTrue(final["semantic_match"])
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":p["approval_token"]}).status_code,403)
            artifact=c.get(updated["artifact_url"])
            self.assertEqual(artifact.status_code,200)
            self.assertEqual(hashlib.sha256(artifact.content).hexdigest(),updated["artifact_sha256"])
            self.assertIn(b"<output id='result'>28</output>",artifact.content)
            self.assertNotIn(b"<script",artifact.content)
            self.assertFalse(updated["visual_browser_verified"])
            self.assertIn("default-src 'none'",artifact.headers["content-security-policy"])
            self.assertEqual(TestClient(app).get(updated["artifact_url"]).status_code,401)
            stale=preview("update calculator that adds 4 and 7; expected 11",ident)
            other=preview("update calculator that adds 2 and 4; expected 6",ident)
            execute(other)
            self.assertEqual(c.post(prefix+"approve",json={"approval_token":stale["approval_token"]}).status_code,409)
            # Actual generated artifact and redacted receipts only, no owner files.
            if os.getenv("PERSONAL_AGENT_INTENT_QA_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"one-prompt-calculator"
                out.mkdir(parents=True,exist_ok=True)
                (out/"verified-calculator.html").write_bytes(artifact.content)
                def redact(value):
                    if isinstance(value,dict):
                        return {k:redact(v) for k,v in value.items() if k not in {"child_pid","workspace_id","workflow_id","artifact_url"}}
                    if isinstance(value,list): return [redact(v) for v in value]
                    return value
                (out/"receipts.json").write_bytes((json.dumps(redact(updated),indent=2)+"\n").encode())


    def test_encrypted_backup_restore_exact_static_artifact(self):
        from local_agent import backup, maintenance
        with tempfile.TemporaryDirectory() as folder:
            parent=Path(folder).resolve()
            root=parent/"intent-source"
            maintenance.initialize_disposable(root)
            app=create_app(root)
            c=TestClient(app);c.headers["Authorization"]="Bearer "+app.state.engine.token
            p=c.post("/api/coding-workbench/workflows/preview",json={"prompt":"create calculator that adds 2 and 3; expected 5"}).json()
            response=c.post("/api/coding-workbench/workflows/approve",json={"approval_token":p["approval_token"]})
            self.assertEqual(response.status_code,200,response.text[:200])
            result=response.json()
            original=c.get(result["artifact_url"]).content
            path=parent/"intent-backup.paos"
            phrase="synthetic-intent-backup-passphrase"
            created=backup.create_backup(root,path,passphrase=phrase)
            destination=parent/"intent-restored"
            backup.restore_backup(path,created["sha256"],destination,passphrase=phrase)
            restored=create_app(destination)
            self.assertTrue(restored.state.engine.stopped())
            self.assertNotEqual(restored.state.engine.token,app.state.engine.token)
            rc=TestClient(restored);rc.headers["Authorization"]="Bearer "+restored.state.engine.token
            artifact=rc.get(result["artifact_url"])
            self.assertEqual(artifact.status_code,200,artifact.text[:200])
            self.assertEqual(artifact.content,original)
            # Even a matching replacement digest cannot transform the generated
            # static artifact into arbitrary HTML.
            bad=b"<script>not approved</script>"
            digest=hashlib.sha256(bad).hexdigest()
            with restored.state.engine.tx() as db:
                record=db.execute("SELECT result FROM coding_intent_workflows WHERE id=?",(result["workflow_id"],)).fetchone()[0]
                value=json.loads(record);value["artifact_sha256"]=digest;value["artifact_bytes"]=len(bad)
                db.execute("UPDATE coding_intent_workflows SET result=?,artifact=?,sha256=? WHERE id=?",(json.dumps(value),bad,digest,result["workflow_id"]))
            self.assertEqual(rc.get(result["artifact_url"]).status_code,409)
