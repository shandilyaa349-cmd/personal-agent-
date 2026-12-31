"""Actual personal fact provenance, explicit correction and encrypted recovery."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup,maintenance

class PersonalFactsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name).resolve();self.root=self.parent/"app"
        self.rid=maintenance.initialize_disposable(self.root)["root_id"]
        self.app=create_app(self.root);self.engine=self.app.state.engine
        self.client=TestClient(self.app);self.headers={"Authorization":"Bearer "+self.engine.token}
    def post(self,path,data):return self.client.post(path,json=data,headers=self.headers)
    def get(self,path):return self.client.get(path,headers=self.headers)
    def fact(self,value,**extra):
        return self.post("/api/personal-facts",{"kind":"preference","key":"Favorite fruit","value":value,"confirm":True,**extra})
    def session_source(self,text):
        sid=self.post("/api/sessions",{"title":"Synthetic owner context"}).json()["id"]
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":""}):
            r=self.post("/api/sessions/"+sid+"/messages",{"text":text})
        self.assertEqual(r.status_code,200,r.text)
        return {"source":"session","session_id":sid,"message_id":r.json()["user"]["id"]}
    def personalization(self,enabled=True):
        r=self.client.put("/api/memory/personalization",json={"enabled":enabled,"confirm":True},headers=self.headers)
        self.assertEqual(r.status_code,200,r.text)
    def prompt(self):
        return self.engine.personalized_chat_prompt("What is my favorite fruit?",2000)
    def test_actual_cross_conversation_conflict_latest_explicit_correction(self):
        old=self.post("/api/task",{"text":"remember: My favorite fruit is Apple."})
        self.assertEqual(old.status_code,200,old.text)
        first=self.session_source("My favorite fruit is Banana.")
        self.assertEqual(self.fact("Banana",confirm=False,**first).status_code,409)
        created=self.fact("Banana",**first);self.assertEqual(created.status_code,200,created.text)
        group=created.json();self.assertEqual(group["active"]["source_state"],"exact_user_message")
        self.assertEqual(group["active"]["source"]["quote"],"Banana")
        self.assertNotIn("Banana",self.prompt())
        second=self.session_source("My favorite fruit is Mango.")
        conflict=self.fact("Mango",**second);self.assertEqual(conflict.status_code,200,conflict.text)
        self.assertEqual(conflict.json()["status"],"conflict_unresolved")
        self.assertEqual(conflict.json()["active"]["value"],"Banana")
        self.personalization();ctx=self.prompt()
        for word in ("Apple","Banana","Mango"):self.assertNotIn(word,ctx)
        self.assertEqual(self.fact("Mango",mode="correct",expected_revision=1,reason="Owner correction",**second).status_code,409)
        corrected=self.fact("Mango",mode="correct",expected_revision=2,reason="Owner correction",**second)
        self.assertEqual(corrected.status_code,200,corrected.text)
        self.assertEqual(corrected.json()["revision"],3);self.assertFalse(corrected.json()["conflicts"])
        ctx=self.prompt();self.assertIn("Favorite fruit: Mango",ctx)
        self.assertNotIn("Apple",ctx);self.assertNotIn("Banana",ctx)
        self.assertNotIn(b"Mango",(self.root/"agent.sqlite").read_bytes())
        self.app=create_app(self.root);self.engine=self.app.state.engine;self.client=TestClient(self.app)
        self.assertIn("Mango",self.prompt())
        self.assertEqual(len(self.get("/api/personal-facts").json()["facts"][0]["history"]),3)
        self.personalization(False);self.assertNotIn("Mango",self.prompt())

    def test_verbatim_user_source_project_isolation_and_later_link(self):
        source=self.session_source("Preferred fruit is Peach.")
        self.assertEqual(self.fact("Pineapple",**source).status_code,400)
        created=self.fact("Peach",**source);self.assertEqual(created.status_code,200,created.text)
        self.personalization();self.assertIn("Peach",self.prompt())
        project=self.post("/api/projects",{"title":"Synthetic project"})
        self.assertEqual(project.status_code,200,project.text)
        pid=project.json()["id"]
        linked=self.post("/api/projects/"+pid+"/sessions",{"session_id":source["session_id"]})
        self.assertEqual(linked.status_code,200,linked.text)
        self.assertEqual(self.fact("Peach",**source).status_code,403)
        self.assertNotIn("Peach",self.prompt())
        self.assertEqual(self.get("/api/personal-facts").json()["facts"][0]["active"]["source_state"],"source_unavailable")
        self.assertEqual(self.client.get("/api/personal-facts").status_code,401)

    def test_tamper_and_delete_revision(self):
        r=self.fact("Pear");self.assertEqual(r.status_code,200,r.text);record=r.json()
        endpoint="/api/personal-facts/"+record["fact_id"]
        self.assertEqual(self.client.delete(endpoint+"?expected_revision=1",headers=self.headers).status_code,409)
        self.assertEqual(self.client.delete(endpoint+"?expected_revision=2&confirm=true",headers=self.headers).status_code,409)
        with self.engine.tx() as c:c.execute("UPDATE personal_fact_versions SET revision=2")
        self.assertEqual(self.get("/api/personal-facts").status_code,409)
        self.personalization();self.assertNotIn("Pear",self.prompt())

    def test_encrypted_backup_restore_and_session_lineage_selective_reset(self):
        source=self.session_source("My favorite fruit is Papaya.")
        self.fact("Papaya",**source).raise_for_status()
        self.fact("Guava",mode="correct",expected_revision=1,reason="Explicit correction").raise_for_status()
        self.post("/api/personal-facts",{"kind":"fact","key":"Study topic","value":"Accounting","confirm":True}).raise_for_status()
        dest=self.parent/"sealed.paos";phrase="synthetic-personal-passphrase"
        receipt=backup.create_backup(self.root,dest,passphrase=phrase)
        self.assertNotIn(b"Guava",dest.read_bytes())
        restored=self.parent/"restored";backup.restore_backup(dest,receipt["sha256"],restored,passphrase=phrase)
        restored_app=create_app(restored);rh={"Authorization":"Bearer "+restored_app.state.engine.token}
        rc=TestClient(restored_app);facts=rc.get("/api/personal-facts",headers=rh).json()["facts"]
        self.assertEqual(len(facts),2);self.assertTrue(any(f["active"]["value"]=="Guava" for f in facts))
        # Original disposable root still has a fresh receipt. Selective removal
        # erases the entire sourced lineage, not only the newest session quote.
        challenge=backup.preview_selective(self.root,"conversations")
        backup.confirm_selective(self.root,self.rid,"conversations",challenge["challenge"])
        facts=self.get("/api/personal-facts").json()["facts"]
        self.assertEqual([f["active"]["value"] for f in facts],["Accounting"])
        fresh=self.parent/"second.paos";backup.create_backup(self.root,fresh,passphrase=phrase)
        p=backup.preview_selective(self.root,"memory")
        backup.confirm_selective(self.root,self.rid,"memory",p["challenge"])
        self.assertEqual(self.get("/api/personal-facts").json()["facts"],[])

if __name__=="__main__":unittest.main()
