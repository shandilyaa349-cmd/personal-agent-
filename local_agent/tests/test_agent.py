import tempfile
import time
import unittest
from unittest.mock import patch
import os
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app

class AgentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.app=create_app(self.path)
        self.client=TestClient(self.app)
        self.auth={"Authorization":"Bearer "+self.app.state.engine.token}
    def tearDown(self): self.temp.cleanup()
    def task(self,text,key=None):
        return self.client.post("/api/task",headers=self.auth,json={"text":text,"idempotency_key":key})
    def dash(self): return self.client.get("/api/dashboard",headers=self.auth).json()
    def test_auth(self):
        self.assertEqual(self.client.get("/api/dashboard").status_code,401)
        self.assertEqual(self.client.post("/api/task",json={"text":"note x"}).status_code,401)
        self.assertEqual(self.client.get("/api/health").json()["mode"],"deterministic-local")
        self.assertEqual(self.client.get("/api/dashboard",headers={**self.auth,"Origin":"https://evil.example"}).status_code,403)
        self.assertEqual(self.client.get("/api/health",headers={"Host":"evil.example"}).status_code,400)
        self.assertEqual(self.client.get("/api/dashboard",headers={**self.auth,"Host":"127.0.0.1:9001","Origin":"http://127.0.0.1:9001"}).status_code,200)
        self.assertEqual(self.client.get("/api/dashboard",headers=[(b"authorization",b"Bearer "+bytes([233]))]).status_code,401)
    def test_note_memory_and_restart(self):
        a=self.task("note: Local report").json()
        self.assertEqual(a["status"],"completed")
        self.assertEqual((self.path/a["result"].split(": ")[1]).read_text(),"Local report")
        b=self.task("yaad rakho: Prefer tea").json()
        self.assertEqual(b["status"],"completed")
        self.assertEqual(self.dash()["memory"][0]["text"],"Prefer tea")
        self.assertIn("Prefer tea",self.task("list memories").json()["result"])
        self.assertNotIn(b"Prefer tea",(self.path/"agent.sqlite").read_bytes())
        self.assertEqual(TestClient(create_app(self.path)).get("/api/dashboard",headers=self.auth).json()["memory"][0]["text"],"Prefer tea")
    def test_idempotent(self):
        a=self.task("remember: BMS", "once").json()
        b=self.task("remember: BMS", "once").json()
        self.assertEqual(a["id"],b["id"])
        self.assertEqual(len(self.dash()["memory"]),1)
        self.assertEqual(self.task("note: Other","once").status_code,400)
    def test_stop_reminder_and_resume(self):
        r=self.task("remind me in 1 second: Review project").json()
        self.assertEqual(r["status"],"scheduled")
        self.client.post("/api/stop",headers=self.auth)
        time.sleep(1.2); self.app.state.engine.tick()
        self.assertEqual(self.dash()["tasks"][0]["status"],"scheduled")
        self.assertEqual(self.task("note: blocked").status_code,409)
        self.client.post("/api/resume",headers=self.auth)
        self.app.state.engine.tick();self.app.state.engine.tick()
        self.assertEqual(self.dash()["tasks"][0]["status"],"completed")
        self.assertEqual(len([e for e in self.dash()["events"] if e["kind"]=="reminder"]),1)
    def test_deletion_requires_approval(self):
        m=self.task("remember: Tea").json()
        r=self.task("delete memory "+m["id"]).json()
        self.assertEqual(r["status"],"awaiting_approval")
        self.assertEqual(len(self.dash()["memory"]),1)
        result=self.client.post("/api/tasks/"+r["id"]+"/approve",headers=self.auth)
        self.assertEqual(result.json()["status"],"completed")
        self.assertEqual(self.dash()["memory"],[])
    def test_reject_unknown_and_sensitive(self):
        self.assertEqual(self.task("send email to somebody").status_code,400)
        self.assertEqual(self.task("remember: password fake").status_code,400)
        self.assertEqual(self.task("note: OTP test").status_code,400)
        self.assertEqual(self.task("remember: 123456").status_code,400)
        self.assertEqual(self.task("remember: 123 456").status_code,400)
        self.assertEqual(self.dash()["tasks"],[])
    def test_search_cancel(self):
        self.task("remember: Tea")
        self.task("remember: Finance")
        search=self.client.get("/api/memory/search?q=finance",headers=self.auth).json()
        self.assertEqual([m["text"] for m in search["memory"]],["Finance"])
        r=self.task("remind me in 1 second: Review").json()
        cancelled=self.client.post("/api/tasks/"+r["id"]+"/cancel",headers=self.auth).json()
        self.assertEqual(cancelled["status"],"cancelled")
        self.app.state.engine.tick()
        self.assertEqual(self.dash()["tasks"][0]["status"],"cancelled")
    def test_real_lifespan_scheduler(self):
        with TestClient(self.app) as c:
            r=c.post("/api/task",headers=self.auth,json={"text":"remind me in 1 second: Review"}).json()
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                d=c.get("/api/dashboard",headers=self.auth).json()
                if d["tasks"][0]["status"]=="completed": break
                time.sleep(.2)
            self.assertEqual(d["tasks"][0]["status"],"completed")
            self.assertEqual(len([e for e in d["events"] if e["kind"]=="reminder"]),1)
    def test_reminder_recovers_after_restart(self):
        self.task("remind me in 1 second: Review project")
        time.sleep(1.1)
        with TestClient(create_app(self.path)) as restarted:
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                d=restarted.get("/api/dashboard",headers=self.auth).json()
                if d["tasks"][0]["status"]=="completed": break
                time.sleep(.2)
            self.assertEqual(d["tasks"][0]["status"],"completed")
            self.assertEqual(len([e for e in d["events"] if e["kind"]=="reminder"]),1)
    def test_model_endpoint_is_opt_in_and_non_executing(self):
        with patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":""}):
            self.assertEqual(self.client.get("/api/health").json()["model_status"],"disabled")
            self.assertEqual(self.client.post("/api/chat",headers=self.auth,json={"text":"Hello"}).status_code,503)
        with patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":"desktop-local"}), patch("local_agent.ollama.draft",return_value="Draft reply"):
            self.assertEqual(self.client.get("/api/health").json()["model_status"],"not_checked")
            r=self.client.post("/api/chat",headers=self.auth,json={"text":"Hello"})
            self.assertEqual(r.json(),{"draft":"Draft reply","model":"desktop-local","executed":False,"provider":"ollama"})
            self.assertEqual(self.dash()["tasks"],[])
            self.assertEqual(self.client.get("/api/health").json()["model_status"],"responded")
            self.client.post("/api/stop",headers=self.auth)
            self.assertEqual(self.client.post("/api/chat",headers=self.auth,json={"text":"Hello"}).status_code,409)
    def test_delete_confirmation(self):
        m=self.task("remember: Tea").json()
        self.assertEqual(self.client.delete("/api/memory/"+m["id"],headers=self.auth).status_code,409)
        self.assertTrue(self.client.delete("/api/memory/"+m["id"]+"?confirm=true",headers=self.auth).json()["deleted"])

if __name__=="__main__":unittest.main()
