import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        self.auth={"Authorization":"Bearer "+self.app.state.engine.token}
        self.engine=self.app.state.engine
    def post(self,path,body=None):
        return self.client.post(path,headers=self.auth,json=body)
    def task(self,text):
        return self.post("/api/task",{"text":text})
    def dashboard(self):
        return self.client.get("/api/dashboard",headers=self.auth).json()
    def workflow(self,steps,idem=None):
        return self.post("/api/workflows",{"steps":[{"text":v} for v in steps],"idempotency_key":idem})
    def test_workflow_preview_pause_restart_and_idempotency(self):
        steps=["remember: Tea","note: Report","document: Report\nReal local body"]
        row=self.workflow(steps,"workflow-one").json()
        self.assertEqual(row["status"],"awaiting_approval")
        self.assertEqual([s["text"] for s in row["steps"]],steps)
        self.engine.tick()
        self.assertEqual(self.dashboard()["memory"],[])
        self.assertEqual(self.workflow(steps,"workflow-one").json()["id"],row["id"])
        self.assertEqual(self.workflow(["note: Different"],"workflow-one").status_code,400)
        self.post("/api/tasks/"+row["id"]+"/approve")
        self.engine.tick()
        self.assertEqual(self.dashboard()["memory"][0]["text"],"Tea")
        self.post("/api/stop")
        self.engine.tick()
        self.assertEqual(self.dashboard()["tasks"][0]["steps"][1]["status"],"workflow_waiting")
        restarted=create_app(self.root)
        restarted.state.engine.tick()
        self.client=TestClient(restarted)
        self.post("/api/resume")
        for _ in range(4): restarted.state.engine.tick()
        result=self.dashboard()["tasks"][0]
        self.assertEqual(result["status"],"completed")
        self.assertEqual([s["status"] for s in result["steps"]],["completed"]*3)
        self.assertEqual(len(self.dashboard()["memory"]),1)
        self.assertEqual(len(list((self.root/"notes").glob("*.txt"))),1)
        self.assertEqual(len(self.dashboard()["artifacts"]),1)
    def test_explicit_workflow_cancel_and_model_plan(self):
        r=self.task("workflow: remember: Tea; note: Report").json()
        self.post("/api/tasks/"+r["id"]+"/cancel")
        self.engine.tick()
        self.assertEqual(self.dashboard()["memory"],[])
        r=self.post("/api/plan",{"text":"workflow: note: Report; remember: Tea"})
        self.assertEqual(r.json()["executed"],False)
        self.assertEqual(len(self.dashboard()["tasks"]),1)
        with patch.dict("os.environ",{"PERSONAL_AGENT_OLLAMA_MODEL":"local","PERSONAL_AGENT_LLAMA_MODEL":""}), patch("local_agent.ollama.draft",return_value='["note: Suggested text"]'):
            r=self.post("/api/plan",{"text":"Write me a note"})
            self.assertEqual(r.status_code,200)
            self.assertEqual(r.json()["steps"],[{"text":"note: Suggested text","kind":"note"}])
        with patch.dict("os.environ",{"PERSONAL_AGENT_OLLAMA_MODEL":"local","PERSONAL_AGENT_LLAMA_MODEL":""}),patch("local_agent.ollama.draft",return_value='["open app: notepad"]'):
            self.assertEqual(self.post("/api/plan",{"text":"Do something"}).status_code,422)
        self.assertEqual(self.dashboard()["memory"],[])
    def test_compound_instruction_exact_preview_and_approval(self):
        phrase="Remember that I prefer morning meetings, then create a note about weekly planning."
        expected=[{"text":"remember: I prefer morning meetings","kind":"remember"},{"text":"note: weekly planning.","kind":"note"}]
        r=self.post("/api/plan",{"text":phrase})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["steps"],expected)
        self.assertEqual(self.dashboard()["tasks"],[])
        direct=self.task(phrase).json()
        self.assertEqual(direct["status"],"awaiting_approval")
        self.assertEqual([s["text"] for s in direct["steps"]],[s["text"] for s in expected])
        self.assertEqual(self.dashboard()["memory"],[])
        self.post("/api/tasks/"+direct["id"]+"/approve")
        for _ in range(4): self.engine.tick()
        self.assertEqual(self.dashboard()["tasks"][0]["status"],"completed")
        self.assertEqual(self.dashboard()["memory"][0]["text"],"I prefer morning meetings")
        self.assertEqual(next((self.root/"notes").glob("*.txt")).read_text(),"weekly planning.")
    def test_unsupported_compound_rejected_and_document_body_literal(self):
        for separator in (", then "," and then ","; then "," phir "):
            text="remember: Tea"+separator+"send an email"
            self.assertEqual(self.post("/api/plan",{"text":text}).status_code,400)
            self.assertEqual(self.task(text).status_code,400)
        self.assertEqual(self.dashboard()["tasks"],[])
        body="email draft: Meeting\nFirst prepare, then send your own draft."
        preview=self.post("/api/plan",{"text":body}).json()
        self.assertEqual(preview["steps"],[{"text":body,"kind":"email_draft"}])
        self.assertEqual(self.post("/api/plan",{"text":"yaad rakho: Tea phir note banao: Review"}).json()["steps"],[{"text":"yaad rakho: Tea","kind":"remember"},{"text":"note banao: Review","kind":"note"}])
    def test_lone_surrogate_rejected(self):
        r=self.client.post("/api/task",headers={**self.auth,"Content-Type":"application/json"},content=b'{"text":"note: \\ud800"}')
        self.assertEqual(r.status_code,400)
    def test_artifact_download_auth_and_integrity(self):
        task=self.task("email draft: Meeting\nCan we meet tomorrow?").json()
        self.assertEqual(task["status"],"completed")
        item=self.dashboard()["artifacts"][0]
        url="/api/artifacts/"+item["id"]+"/download"
        self.assertEqual(self.client.get(url).status_code,401)
        r=self.client.get(url,headers=self.auth)
        self.assertEqual(r.status_code,200)
        self.assertIn(b"X-Unsent: 1",r.content)
        self.assertIn(item["name"],r.headers["Content-Disposition"])
        (self.root/"artifacts"/item["name"]).write_text("altered")
        self.assertEqual(self.client.get(url,headers=self.auth).status_code,409)
    def test_daily_briefing_missed_runs_coalesce_and_cancel(self):
        row=self.task("daily briefing at 08:30 UTC").json()
        self.assertEqual(row["status"],"completed")
        with self.engine.tx() as c: c.execute("UPDATE schedules SET due_at='2020-01-01T00:00:00+00:00'")
        self.post("/api/stop");self.engine.tick()
        self.assertFalse(any(e["kind"]=="daily_briefing" for e in self.dashboard()["events"]))
        self.post("/api/resume"); self.engine.tick(); self.engine.tick()
        self.assertEqual(len([e for e in self.dashboard()["events"] if e["kind"]=="daily_briefing"]),1)
        self.assertTrue(self.client.delete("/api/schedules/"+row["id"],headers=self.auth).json()["cancelled"])
    def test_external_approval_mock_transport_and_failure(self):
        self.assertEqual(self.task("research: https://localhost/").status_code,400)
        with patch("local_agent.research.research_public",return_value={"status":"fetched","url":"https://example.org/","excerpt":"Untrusted content"}) as fetch:
            row=self.task("research: https://example.org/").json()
            self.assertEqual(row["status"],"awaiting_approval")
            self.engine.tick();fetch.assert_not_called()
            self.post("/api/tasks/"+row["id"]+"/approve")
            self.engine.tick()
            fetch.assert_called_once_with("https://example.org/",should_stop=self.app.state.engine.stopped)
            self.assertEqual(self.dashboard()["tasks"][0]["status"],"completed")
        with patch("local_agent.desktop_actions.execute_desktop_action",return_value={"dispatched":False,"status":"unsupported","detail":"Unsupported"}) as dispatch:
            row=self.task("open app: notepad").json()
            self.engine.tick();dispatch.assert_not_called()
            self.post("/api/tasks/"+row["id"]+"/approve");self.engine.tick()
            self.assertEqual(self.dashboard()["tasks"][0]["status"],"failed")
            dispatch.assert_called_once()
    def test_additive_migration_preserves_baseline_data(self):
        self.task("remember: Before upgrade")
        self.task("note: Preserved note")
        with self.engine.tx() as c:
            for table in ("workflow_steps","artifacts","schedules"): c.execute("DROP TABLE "+table)
        upgraded=create_app(self.root)
        self.assertEqual(upgraded.state.engine.token,self.engine.token)
        data=upgraded.state.engine.dashboard()
        self.assertEqual(data["memory"][0]["text"],"Before upgrade")
        self.assertEqual(len(data["tasks"]),2)
        self.assertEqual(data["artifacts"],[])
        self.assertEqual(len(list((self.root/"notes").glob("*.txt"))),1)
    def test_interrupted_external_not_replayed(self):
        r=self.task("open app: notepad").json()
        with self.engine.tx() as c: c.execute("UPDATE tasks SET status='running' WHERE id=?",(r["id"],))
        restarted=create_app(self.root)
        with patch("local_agent.desktop_actions.execute_desktop_action") as dispatch:
            restarted.state.engine.tick()
            dispatch.assert_not_called()
        self.assertEqual(restarted.state.engine.dashboard()["tasks"][0]["status"],"failed")

if __name__=="__main__": unittest.main()
