import os
from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.tests.test_coding_workbench import git_available,spec

P="/api/coding-workbench/"
@unittest.skipUnless(git_available(),"Trusted Git unavailable")
class ActualReviewRemote(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.app=create_app(self.root);self.c=TestClient(self.app)
        self.c.headers["Authorization"]="Bearer "+self.app.state.engine.token
    def stage(self,payload):
        r=self.c.post(P+"preview",json=payload);self.assertEqual(r.status_code,200,r.text)
        rr=self.c.post(P+"approve",json={"approval_token":r.json()["approval_token"]});self.assertEqual(rr.status_code,200,rr.text)
        return rr.json()
    def make_review(self):
        created=self.stage({"action":"scaffold","spec":spec()});i=created["workspace_id"]
        self.stage({"action":"branch","workspace_id":i})
        self.stage({"action":"edit","workspace_id":i,"spec":spec("multiply",4,7)})
        self.stage({"action":"test","workspace_id":i})
        edited=self.stage({"action":"commit","workspace_id":i})
        return i,created["commit_sha"],edited["commit_sha"]
    def test_real_owned_remote_and_receipt(self):
        i,base,commit=self.make_review()
        self.assertEqual(self.c.post(P+"review/preview",json={"workspace_id":i,"remote":"https://example.com"}).status_code,400)
        p=self.c.post(P+"review/preview",json={"workspace_id":i});self.assertEqual(p.status_code,200,p.text)
        plan=p.json();self.assertEqual(plan["base_commit_sha"],base);self.assertEqual(plan["head_commit_sha"],commit)
        self.assertIn("return 4 * 7",plan["diff"]);self.assertFalse(plan["executed"])
        payload={"approval_token":plan["approval_token"],"confirm":True}
        r=self.c.post(P+"review/approve",json=payload);self.assertEqual(r.status_code,200,r.text)
        x=r.json();self.assertTrue(x["actual_git_push"]);self.assertTrue(x["destination_removed"])
        self.assertFalse(x["external_push"]);self.assertFalse(x["pull_request_submitted"]);self.assertTrue(x["pull_request_prepared"])
        self.assertEqual(x["remote_ref_sha"],commit);self.assertEqual(x["test"]["actual"],28)
        self.assertGreater(x["push_child_pid"],0);self.assertNotEqual(x["push_child_pid"],os.getpid())
        self.assertEqual(self.c.post(P+"review/approve",json=payload).status_code,403)
        report=self.c.get(P+"workspaces/"+i);self.assertEqual(report.status_code,200,report.text);self.assertEqual(report.json()["commit_sha"],commit)
    def test_stale_review_and_stop_denial(self):
        i,_,_=self.make_review()
        p=self.c.post(P+"review/preview",json={"workspace_id":i}).json()
        self.stage({"action":"edit","workspace_id":i,"spec":spec("multiply",8,2)})
        self.assertEqual(self.c.post(P+"review/approve",json={"approval_token":p["approval_token"],"confirm":True}).status_code,409)
        self.stage({"action":"test","workspace_id":i});self.stage({"action":"commit","workspace_id":i})
        p=self.c.post(P+"review/preview",json={"workspace_id":i}).json()
        self.assertEqual(self.c.post("/api/stop").status_code,200);self.assertEqual(self.c.post("/api/resume").status_code,200)
        self.assertEqual(self.c.post(P+"review/approve",json={"approval_token":p["approval_token"],"confirm":True}).status_code,403)
