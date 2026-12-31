"""Verified immutable workflow history, legacy migration, and local real run."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import maintenance, backup


class TemplateHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve(); self.root=self.parent/"source"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root)
        self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.a=self.post("/api/projects",{"title":"Alpha"})["id"]
        self.b=self.post("/api/projects",{"title":"Beta"})["id"]
        self.t=self.post("/api/projects/"+self.a+"/templates",{"title":"Reviewed first","steps":[{"text":"note: Actual first approved snapshot"}]})["id"]

    def check(self,r,status=200):
        self.assertEqual(r.status_code,status,r.text);return r.json()
    def post(self,path,payload,status=200):
        return self.check(self.c.post(path,headers=self.h,json=payload),status)
    def get(self,path,status=200):
        return self.check(self.c.get(path,headers=self.h),status)
    def path(self,pid=None):
        return "/api/projects/"+(pid or self.a)+"/templates/"+self.t
    def revise(self):
        return self.post(self.path()+"/revise",{"expected_revision":1,"title":"Reviewed second",
                                 "steps":[{"text":"note: Later immutable snapshot"}]})

    def test_real_approval_snapshot_and_exact_history_restart_backup(self):
        first=self.get(self.path()+"/versions")
        self.assertEqual(first["versions"][0]["origin"],"created")
        self.assertEqual(first["versions"][0]["steps"],["note: Actual first approved snapshot"])
        self.assertFalse(first["missing_earlier_history"])
        self.assertEqual(self.c.get(self.path()+"/versions").status_code,401)
        self.get(self.path(self.b)+"/versions",404)
        queued=self.post(self.path()+"/run",{"expected_revision":1,"idempotency_key":"version-run"})
        self.assertEqual(queued["status"],"awaiting_approval")
        self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
        self.revise()
        hist=self.get(self.path()+"/versions")
        self.assertEqual([v["revision"] for v in hist["versions"]],[2,1])
        self.assertEqual(hist["versions"][1],first["versions"][0])
        self.assertEqual(hist["versions"][0]["origin"],"revised")
        self.assertEqual(hist["versions"][0]["steps"],["note: Later immutable snapshot"])
        self.post(self.path()+"/run",{"expected_revision":1},409)
        self.post("/api/tasks/"+queued["id"]+"/approve",{})
        for _ in range(10): self.app.state.engine.tick()
        notes=[f.read_text() for f in (self.root/"notes").glob("*.txt")]
        self.assertEqual(notes,["Actual first approved snapshot"])
        self.post(self.path()+"/disable",{"expected_revision":2})
        expected=self.get(self.path()+"/versions")
        self.assertEqual([v["origin"] for v in expected["versions"]],["disabled","revised","created"])
        self.assertEqual(expected["versions"][1:],hist["versions"])
        self.post(self.path()+"/run",{"expected_revision":3},409)
        self.app=create_app(self.root); self.c=TestClient(self.app)
        self.assertEqual(self.get(self.path()+"/versions"),expected)
        self.assertNotIn(b"Actual first approved snapshot",(self.root/"agent.sqlite").read_bytes())
        bp=self.parent/"workflow-backup.paos"
        receipt=backup.create_backup(self.root,bp,passphrase="synthetic-workflow-history")
        target=self.parent/"restored"
        backup.restore_backup(bp,receipt["sha256"],target,passphrase="synthetic-workflow-history")
        self.app=create_app(target);self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.assertEqual(self.get(self.path()+"/versions"),expected)
        self.assertTrue(self.app.state.engine.stopped())

    def test_history_limit_preserves_disable_safety_slot(self):
        with patch("local_agent.project_template_history.MAX_TEMPLATE_VERSIONS",3):
            self.revise()
            self.post(self.path()+"/revise",{"expected_revision":2,"title":"Beyond limit",
                       "steps":[{"text":"note: Must not be saved"}]},409)
            unchanged=self.get(self.path()+"/versions")
            self.assertEqual(unchanged["current_revision"],2)
            self.post(self.path()+"/disable",{"expected_revision":2})
            final=self.get(self.path()+"/versions")
            self.assertEqual([v["origin"] for v in final["versions"]],["disabled","revised","created"])
            self.assertFalse(final["versions"][0]["enabled"])

    def test_legacy_history_not_invented_and_tamper_denied(self):
        self.revise()
        # Simulate the previously shipped schema with only the current head.
        with self.app.state.engine.tx() as c:
            c.execute("DROP TABLE project_template_versions")
        self.app=create_app(self.root);self.c=TestClient(self.app)
        legacy=self.get(self.path()+"/versions")
        self.assertTrue(legacy["missing_earlier_history"])
        self.assertEqual([v["revision"] for v in legacy["versions"]],[2])
        self.assertEqual(legacy["versions"][0]["origin"],"legacy_current")
        with self.app.state.engine.tx() as c:
            row=c.execute("SELECT title FROM project_templates WHERE id=?",(self.t,)).fetchone()
            original=row["title"]
            c.execute("UPDATE project_templates SET title=? WHERE id=?",(self.app.state.engine.enc("Tampered title"),self.t))
        self.get(self.path()+"/versions",409)
        self.post(self.path()+"/run",{"expected_revision":2},409)
        with self.app.state.engine.tx() as c:
            c.execute("UPDATE project_templates SET title=? WHERE id=?",(original,self.t))
            c.execute("UPDATE project_template_versions SET digest=? WHERE template_id=?",("0"*64,self.t))
        self.get(self.path()+"/versions",409)
        self.post(self.path()+"/run",{"expected_revision":2},409)


if __name__=="__main__":unittest.main()
