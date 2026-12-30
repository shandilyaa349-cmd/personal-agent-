from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from local_agent.app import create_app

class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=create_app(Path(self.tmp.name));self.client=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.base="/api/workspace/revisions"
        r=self.client.post("/api/task",headers=self.h,json={"text":"workspace create: plans/today.md\nOriginal synthetic checklist"})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.client.post("/api/tasks/"+r.json()["id"]+"/approve",headers=self.h).json()["status"],"completed")
    def history(self,path="plans/today.md"):
        r=self.client.get(self.base+"/history",params={"path":path},headers=self.h);self.assertEqual(r.status_code,200)
        return r.json()
    def preview(self,**kw):
        hist=self.history();r=self.client.post(self.base+"/preview",headers=self.h,json={"path":hist["root_path"],"expected_head_digest":hist["head"]["digest"],**kw})
        self.assertEqual(r.status_code,200,r.text);return r.json()
    def req(self,p):return {"approval_id":p["approval_id"],"path":p["root_path"],"expected_head_digest":p["expected_head_digest"],"confirm":True}
    def test_version_restore_preserves_actual_file_bytes(self):
        p=self.preview(text="Updated synthetic checklist")
        self.assertIn("Updated synthetic checklist",p["diff"])
        self.assertIn("-Original synthetic checklist",p["diff"].splitlines())
        self.assertIn("+Updated synthetic checklist",p["diff"].splitlines())
        self.assertEqual(p["diff"].count("\\ No newline at end of file"),2)
        self.assertFalse((self.app.state.engine.file_root/p["new_path"]).exists())
        done=self.client.post(self.base+"/approve",headers=self.h,json=self.req(p))
        self.assertEqual(done.status_code,200,done.text)
        self.assertTrue(done.json()["original_preserved"])
        self.assertEqual((self.app.state.engine.file_root/"plans/today.md").read_text(),"Original synthetic checklist")
        self.assertEqual((self.app.state.engine.file_root/done.json()["path"]).read_text(),"Updated synthetic checklist")
        self.assertEqual(self.history()["head_text"],"Updated synthetic checklist")
        self.assertEqual(self.client.post(self.base+"/approve",headers=self.h,json=self.req(p)).status_code,403)
        restore=self.preview(restore_revision=1)
        rr=self.client.post(self.base+"/approve",headers=self.h,json=self.req(restore));self.assertEqual(rr.status_code,200,rr.text)
        self.assertEqual(self.history()["head_text"],"Original synthetic checklist")
        self.assertEqual(len(self.history()["versions"]),3)
        # Real fresh store and registered file search survives recreation.
        fresh=create_app(Path(self.tmp.name))
        c=TestClient(fresh)
        self.assertEqual(c.get(self.base+"/history",params={"path":"plans/today.md"},headers=self.h).json()["head_text"],"Original synthetic checklist")
        self.assertGreaterEqual(len(c.get(self.base+"/search",params={"q":"synthetic"},headers=self.h).json()["matches"]),3)
    def test_stale_parallel_and_stop_never_write(self):
        a=self.preview(text="Revision one");b=self.preview(text="Revision two")
        self.assertEqual(self.client.post(self.base+"/approve",headers=self.h,json=self.req(a)).status_code,200)
        self.assertEqual(self.client.post(self.base+"/approve",headers=self.h,json=self.req(b)).status_code,409)
        self.assertFalse((self.app.state.engine.file_root/b["new_path"]).exists())
        c=self.preview(text="Not executed after STOP")
        self.client.post("/api/stop",headers=self.h);self.client.post("/api/resume",headers=self.h)
        self.assertEqual(self.client.post(self.base+"/approve",headers=self.h,json=self.req(c)).status_code,403)
        self.assertFalse((self.app.state.engine.file_root/c["new_path"]).exists())
    def test_unregistered_path_auth_tamper_and_scope(self):
        root=self.app.state.engine.file_root
        (root/"unregistered.txt").write_text("Synthetic never exposed")
        self.assertEqual(self.client.get(self.base+"/history",params={"path":"plans/today.md"}).status_code,401)
        self.assertEqual(self.client.get(self.base+"/history",params={"path":"../memory.key"},headers=self.h).status_code,400)
        self.assertEqual(self.client.get(self.base+"/history",params={"path":"unregistered.txt"},headers=self.h).status_code,404)
        self.assertEqual(self.client.get(self.base+"/search",params={"q":"never exposed"},headers=self.h).json()["matches"],[])
        (root/"plans/today.md").write_text("tampered")
        self.assertEqual(self.client.get(self.base+"/history",params={"path":"plans/today.md"},headers=self.h).status_code,409)
