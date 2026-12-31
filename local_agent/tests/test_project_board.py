"""Actual project scope, page pin, goal execution and encrypted backup tests."""
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
from local_agent import maintenance, backup
from local_agent.app import create_app
from local_agent.goal_insights import GoalInsights


class ProjectBoardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name).resolve()
        self.root = self.parent / "source"
        maintenance.initialize_disposable(self.root)
        self.app = create_app(self.root)
        self.client = TestClient(self.app)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        self.a = self.post("/api/projects", {"title":"Alpha board"})["id"]
        self.b = self.post("/api/projects", {"title":"Beta board"})["id"]

    def check(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def post(self, path, payload, status=200):
        return self.check(self.client.post(path, headers=self.h, json=payload), status)

    def get(self, path):
        return self.check(self.client.get(path, headers=self.h))

    def board(self, pid=None):
        return "/api/projects/"+(pid or self.a)+"/board"

    def page_input(self, marker="Alpha issue marker", done=False, artifact=None):
        blocks=[{"type":"paragraph","text":marker},
                {"type":"checklist","items":[{"text":"Review local decision","done":done}]}]
        if artifact:
            blocks.append({"type":"attachment","artifact_id":artifact,"label":"Reviewed document"})
        return {"title":"Synthetic project page","blocks":blocks}

    def page_link(self, page, pid=None, status=200, **overrides):
        payload={"kind":"page","resource_id":page["id"],"revision":page["current_revision"],
                 "digest":page["digest"],"confirm":True}
        payload.update(overrides)
        return self.post(self.board(pid)+"/link", payload, status)

    def goal_link(self, gid, pid=None, status=200):
        return self.post(self.board(pid)+"/link", {"kind":"goal","resource_id":gid,"confirm":True}, status)

    def index(self, pid, selector):
        base="/api/projects/"+pid+"/documents"
        review=self.post(base+"/preview", selector)
        return self.post(base+"/index", {**selector,"expected_digest":review["source"]["digest"],
                            "approval_id":review["approval_id"],"confirm":True})["document"]

    def test_scope_exact_pin_actual_goal_progress_and_restart_restore(self):
        page=self.post("/api/local-pages",self.page_input())
        beta=self.post("/api/local-pages",self.page_input("Beta issue marker"))
        self.assertEqual(self.client.get(self.board()).status_code,401)
        self.page_link(page,status=409,confirm=False)
        self.page_link(page,status=409,digest="f"*64)
        self.page_link(page)
        self.page_link(page,self.b,status=409)
        self.page_link(beta,self.b)
        # Index a real locally generated registered artifact exclusively in Alpha.
        task=self.post("/api/task",{"text":"document: Alpha board report\nScoped orchard evidence"})
        artifact=task["id"]
        doc=self.index(self.a,{"kind":"artifact","artifact_id":artifact})
        self.post("/api/projects/"+self.a+"/facts",{"key":"Decision","value":"Review orchard","confirm":True})
        self.post("/api/projects/"+self.b+"/facts",{"key":"Decision","value":"Private beta marker","confirm":True})
        linked=self.get(self.board())
        self.assertEqual(linked["documents"][0]["digest"],doc["digest"])
        self.assertEqual(linked["documents"][0]["source_state"],"index_metadata_only")
        self.assertEqual(linked["decision_lineages"],1)
        self.assertNotIn("Beta issue marker",str(linked))
        self.assertNotIn("Private beta marker",str(linked))
        self.assertEqual(self.get(self.board(self.b))["documents"],[])
        self.assertEqual(linked["pages"][0]["open_checklist_items"],1)
        revised=self.check(self.client.put("/api/local-pages/"+page["id"],headers=self.h,
                     json={"expected_revision":1,"document":self.page_input(done=True,artifact=artifact)}))
        linked=self.get(self.board())["pages"][0]
        self.assertEqual(linked["revision"],1)
        self.assertEqual(linked["current_revision"],2)
        self.assertTrue(linked["superseded"])
        self.assertEqual(linked["open_checklist_items"],1)
        self.page_link(revised)
        self.assertEqual(self.get(self.board())["pages"][0]["completed_checklist_items"],1)
        goal=self.post("/api/goals",{"title":"Alpha milestone goal","steps":[{"text":"note: Board actual output"}]})
        gid=goal["id"]
        self.post("/api/goal-insights/"+gid+"/milestones", {"title":"Run review","target_completed":1,"next_action":"Read note"})
        self.goal_link(gid)
        self.goal_link(gid,self.b,status=409)
        before=self.get(self.board())["goals"][0]
        self.assertEqual(before["milestones"][0]["progress_percent"],0)
        self.assertFalse(before["enabled"])
        self.post("/api/tasks/"+gid+"/approve",{})
        for _ in range(10):
            self.app.state.engine.tick()
        GoalInsights(self.app.state.engine).tick()
        actual=self.get(self.board())["goals"][0]
        self.assertEqual(actual["run_states"]["completed"],1)
        self.assertEqual(actual["milestones"][0]["status"],"achieved")
        self.assertEqual(actual["milestones"][0]["achieved_run_id"],gid)
        self.assertEqual(actual["milestones"][0]["progress_percent"],100)
        self.assertIn("Board actual output",[p.read_text() for p in (self.root/"notes").glob("*.txt")])
        self.assertEqual(self.get(self.board(self.b))["goals"],[])
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        after=self.get(self.board())
        self.assertEqual(after["pages"][0]["digest"],revised["digest"])
        self.assertEqual(after["goals"][0]["milestones"][0]["achieved_run_id"],gid)
        bp=self.parent/"board.paos"
        receipt=backup.create_backup(self.root,bp,passphrase="synthetic-board-pass")
        target=self.parent/"restored"
        backup.restore_backup(bp,receipt["sha256"],target,passphrase="synthetic-board-pass")
        restored=create_app(target)
        self.client=TestClient(restored)
        self.h={"Authorization":"Bearer "+restored.state.engine.token}
        after=self.get(self.board())
        self.assertEqual(after["pages"][0]["document"]["blocks"][0]["text"],"Alpha issue marker")
        self.assertEqual(after["goals"][0]["milestones"][0]["achieved_run_id"],gid)
        self.assertTrue(restored.state.engine.stopped())
        self.assertEqual(self.get(self.board(self.b))["documents"],[])

    def test_attachment_scope_unlink_stop_and_no_auto_run(self):
        artifact=self.post("/api/task",{"text":"document: Beta owned doc\nBeta scoped marker"})["id"]
        page=self.post("/api/local-pages",self.page_input("Page with document",artifact=artifact))
        self.page_link(page,status=403)
        doc=self.index(self.b,{"kind":"artifact","artifact_id":artifact})
        self.page_link(page,status=403)
        self.page_link(page,self.b)
        self.assertEqual(self.get(self.board())["pages"],[])
        self.assertEqual(self.get(self.board(self.b))["pages"][0]["document"]["blocks"][-1]["artifact_id"],artifact)
        self.check(self.client.delete("/api/projects/"+self.b+"/documents/"+doc["id"]+"?confirm=true",headers=self.h))
        self.assertEqual(self.get(self.board(self.b))["pages"][0]["source_state"],"unavailable")
        self.assertNotIn("document",self.get(self.board(self.b))["pages"][0])
        unlink=self.board(self.b)+"/page/"+page["id"]+"/unlink"
        self.post(self.board()+"/page/"+page["id"]+"/unlink",{"confirm":True},404)
        self.post(unlink,{"confirm":False},409)
        self.post("/api/stop",{})
        self.post(unlink,{"confirm":True},409)
        self.post("/api/resume",{})
        result=self.post(unlink,{"confirm":True})
        self.assertTrue(result["source_preserved"])
        self.assertEqual(self.get("/api/local-pages/"+page["id"])["digest"],page["digest"])
        self.assertEqual(self.get(self.board(self.b))["pages"],[])


if __name__=="__main__":
    unittest.main()
