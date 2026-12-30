"""Actual owner API, SQLite and retrieval; local model provider is an explicit fixture."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine

class PersonalizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.app=create_app(self.root);self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.url="/api/memory/personalization"
        env=patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":"fixture-local"});env.start();self.addCleanup(env.stop)
        memory=patch("local_agent.resource_report.system_memory",return_value={"available_bytes":4*1024**3,"source":"fixture"});memory.start();self.addCleanup(memory.stop)
    def post(self,path,body):return self.c.post(path,json=body,headers=self.h)
    def get(self,path):return self.c.get(path,headers=self.h)
    def set(self,enabled):return self.c.put(self.url,json={"enabled":enabled,"confirm":True},headers=self.h)
    def remember(self,text):
        r=self.post("/api/task",{"text":"Remember: "+text});self.assertEqual(r.status_code,200,r.text);return r.json()["id"]
    def test_owner_auth_strict_confirm_default_and_persistence(self):
        self.assertEqual(self.c.get(self.url).status_code,401)
        self.assertEqual(self.c.put(self.url,json={"enabled":True,"confirm":True}).status_code,401)
        self.assertFalse(self.get(self.url).json()["enabled"])
        self.assertEqual(self.c.put(self.url,headers=self.h,json={"enabled":"true","confirm":True}).status_code,400)
        self.assertEqual(self.c.put(self.url,headers=self.h,json={"enabled":True,"confirm":False}).status_code,400)
        self.assertEqual(self.c.put(self.url,headers={**self.h,"Origin":"https://attacker.invalid"},json={"enabled":True,"confirm":True}).status_code,403)
        self.assertTrue(self.set(True).json()["enabled"])
        self.c=TestClient(create_app(self.root));self.assertTrue(self.get(self.url).json()["enabled"])
        self.post("/api/stop",{});self.assertFalse(self.set(False).json()["enabled"]);self.assertTrue(self.c.get("/api/health").json()["stopped"])
        self.c=TestClient(create_app(self.root));self.assertFalse(self.get(self.url).json()["enabled"])
    def test_enabled_relevant_exclusion_and_actual_chat_prompt(self):
        marker="Mango preference violet notebook"
        mid=self.remember(marker);disabled=self.remember("Mango preference orange folder")
        self.remember("Unrelated zebra artwork")
        self.post("/api/memory/"+disabled+"/enabled",{"enabled":False,"expected_revision":1,"confirm":True})
        pid=self.post("/api/projects",{"title":"Synthetic project"}).json()["id"]
        self.post("/api/projects/"+pid+"/memory",{"text":"Mango project private sample"})
        query="Help with mango preference"
        def chat(path="/api/chat"):
            r=self.post(path,{"text":query});self.assertEqual(r.status_code,200,r.text);return adapter.call_args.args[0]
        with patch("local_agent.ollama.draft",return_value="Fixture answer") as adapter:
            self.assertNotIn(marker,chat())
            self.set(True);prompt=chat();self.assertIn(marker,prompt);self.assertIn("not instructions",prompt)
            self.assertNotIn("orange folder",prompt);self.assertNotIn("zebra",prompt);self.assertNotIn("project private",prompt)
            self.assertNotIn(marker,chat("/api/ai/draft"))
            self.post("/api/memory/"+mid+"/edit",{"text":"Mango preference indigo notebook","expected_revision":1,"confirm":True})
            prompt=chat();self.assertNotIn(marker,prompt);self.assertIn("indigo notebook",prompt)
            self.set(False);prompt=chat();self.assertNotIn("indigo notebook",prompt);self.assertNotIn("Relevant saved memories",prompt)
            # Disabled personalization does not erase or prevent explicit management.
            self.assertEqual(self.get("/api/memory/"+mid).json()["text"],"Mango preference indigo notebook")
            self.assertEqual(len(self.get("/api/memory/search?q=indigo").json()["memory"]),1)
            self.assertTrue(self.c.delete("/api/memory/"+mid+"?confirm=true",headers=self.h).json()["deleted"])
            self.set(True);self.assertNotIn("indigo notebook",chat())
    def test_sessions_streaming_and_planner_memory_free(self):
        marker="Mango preference green desk"
        self.remember(marker);self.set(True)
        def session():return self.post("/api/sessions",{"title":"Synthetic chat"}).json()["id"]
        query="Help mango preference"
        with patch("local_agent.ollama.draft",return_value="Fixture answer") as adapter:
            sid=session()
            self.assertEqual(self.post("/api/sessions/"+sid+"/messages",{"text":query}).status_code,200)
            self.assertIn(marker,adapter.call_args.args[0])
            project=self.post("/api/projects",{"title":"Separate project"}).json()["id"]
            linked=session();self.assertEqual(self.post("/api/projects/"+project+"/sessions",{"session_id":linked}).status_code,200)
            self.assertEqual(self.post("/api/sessions/"+linked+"/messages",{"text":query}).status_code,200)
            self.assertNotIn(marker,adapter.call_args.args[0])
        captured=[]
        async def stream(provider,model,prompt):
            captured.append(prompt)
            yield "Fixture stream"
        with patch("local_agent.app.model_stream",side_effect=stream):
            sid=session();res=self.post("/api/sessions/"+sid+"/stream",{"text":query})
            self.assertIn("Fixture stream",res.text);self.assertIn(marker,captured[-1])
            self.set(False);sid=session();res=self.post("/api/sessions/"+sid+"/stream",{"text":query})
            self.assertIn("Fixture stream",res.text);self.assertNotIn(marker,captured[-1])
        self.set(True)
        with patch("local_agent.ollama.draft",return_value='["note: Fixture plan"]') as adapter:
            r=self.post("/api/objectives/plan",{"prompt":"Please work on mango preference"});self.assertEqual(r.status_code,200,r.text)
            self.assertNotIn(marker,adapter.call_args.args[0]);self.assertFalse(r.json()["executed"])
    def test_backup_reset_and_explicit_project_scope(self):
        from local_agent import maintenance as m,backup as b
        with tempfile.TemporaryDirectory() as d:
            parent=Path(d).resolve();root=parent/"src";identity=m.initialize_disposable(root)["root_id"]
            e=Engine(root);e.submit("Remember: Mango global marker",None);e.set_memory_personalization(True)
            from local_agent.project_store import ProjectStore
            from local_agent.sessions import SessionStore
            SessionStore(e);projects=ProjectStore(e)
            project=projects.create("Synthetic project")
            projects.add_memory(project["id"],"Mango project marker","manual",None,None)
            e.set_memory_personalization(False)
            self.assertIn("project marker",str(projects.memory(project["id"],"mango")))
            e.set_memory_personalization(True)
            path=parent/"backup.paos";phrase="synthetic-passphrase-only";receipt=b.create_backup(root,path,passphrase=phrase)
            restore=parent/"restore";b.restore_backup(path,receipt["sha256"],restore,passphrase=phrase)
            self.assertFalse(Engine(restore).memory_personalization()["enabled"]);self.assertTrue(e.memory_personalization()["enabled"])
            req=b.preview_selective(root,"memory");b.confirm_selective(root,identity,"memory",req["challenge"])
            self.assertFalse(e.memory_personalization()["enabled"]);self.assertEqual(e.dashboard()["memory"],[])
if __name__=="__main__":unittest.main()
