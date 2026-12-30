import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import os
from fastapi.testclient import TestClient
from local_agent.app import create_app

class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.app=create_app(self.root);self.c=TestClient(self.app);self.h={"Authorization":"Bearer "+self.app.state.engine.token}
    def post(self,path,obj):return self.c.post(path,headers=self.h,json=obj)
    def session(self,title):return self.post("/api/sessions",{"title":title}).json()
    def test_history_restart_archive_search_delete(self):
        s=self.session("Interview prep");sid=s["id"];path="/api/sessions/"+sid
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":""}):
            r=self.post(path+"/messages",{"text":"Prepare a marketing question"}).json()
        self.assertIsNone(r["assistant"]);self.assertEqual(r["model_status"],"model_unavailable")
        self.assertNotIn(b"Prepare a marketing question",(self.root/"agent.sqlite").read_bytes())
        self.c=TestClient(create_app(self.root))
        self.assertEqual(self.c.get(path,headers=self.h).json()["messages"][0]["text"],"Prepare a marketing question")
        self.assertEqual(len(self.c.get("/api/sessions?q=marketing",headers=self.h).json()["sessions"]),1)
        self.assertEqual(self.post(path+"/rename",{"title":"Renamed"}).json()["title"],"Renamed")
        self.post(path+"/archive",{"archived":True})
        self.assertEqual(self.c.get("/api/sessions",headers=self.h).json()["sessions"],[])
        self.assertEqual(len(self.c.get("/api/sessions?include_archived=true",headers=self.h).json()["sessions"]),1)
        self.assertEqual(self.post(path+"/messages",{"text":"Hello"}).status_code,409)
        self.assertEqual(self.c.delete(path,headers=self.h).status_code,409)
        self.assertTrue(self.c.delete(path+"?confirm=true",headers=self.h).json()["deleted"])
        self.assertEqual(self.c.get(path,headers=self.h).status_code,404)
    def test_scoped_model_context_and_no_tools(self):
        a=self.session("First");b=self.session("Second")
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":"local"}),patch("local_agent.ollama.draft",return_value="Draft answer") as model:
            self.post("/api/sessions/"+a["id"]+"/messages",{"text":"Marker alpha"})
            self.post("/api/sessions/"+b["id"]+"/messages",{"text":"Marker beta"})
            result=self.post("/api/sessions/"+a["id"]+"/messages",{"text":"What next?"}).json()
            self.assertEqual(result["assistant"]["text"],"Draft answer")
            prompt=model.call_args.args[0]
            self.assertIn("Marker alpha",prompt);self.assertNotIn("Marker beta",prompt)
        self.assertEqual(self.c.get("/api/dashboard",headers=self.h).json()["tasks"],[])
    def test_auth_profile_stop_and_validation(self):
        self.assertEqual(self.c.get("/api/sessions").status_code,401)
        self.assertEqual(self.c.get("/api/profile").status_code,401)
        profile={"name":"Aman","language":"Hinglish","timezone":"UTC"}
        self.assertEqual(self.post("/api/profile",profile).json(),profile)
        self.assertEqual(TestClient(create_app(self.root)).get("/api/profile",headers=self.h).json(),profile)
        self.assertEqual(self.post("/api/profile",{**profile,"timezone":"../invalid"}).status_code,400)
        s=self.session("Chat")
        self.post("/api/stop",{})
        self.assertEqual(self.post("/api/sessions/"+s["id"]+"/messages",{"text":"Hello"}).status_code,409)
        self.post("/api/resume",{})
        self.assertEqual(self.post("/api/sessions/"+s["id"]+"/messages",{"text":"remember password secret"}).status_code,400)
    def test_failed_provider_keeps_user_message(self):
        s=self.session("Chat")
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":"local"}),patch("local_agent.ollama.draft",side_effect=RuntimeError("unavailable")):
            r=self.post("/api/sessions/"+s["id"]+"/messages",{"text":"Hello"}).json()
        self.assertEqual(r["model_status"],"model_unavailable");self.assertIsNone(r["assistant"])
        self.assertEqual(len(self.c.get("/api/sessions/"+s["id"],headers=self.h).json()["messages"]),1)

if __name__=="__main__":unittest.main()
