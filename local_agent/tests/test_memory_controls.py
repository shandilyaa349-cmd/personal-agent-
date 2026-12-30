import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.engine import Engine

class MemoryControlsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.app=create_app(Path(self.temp.name));self.client=TestClient(self.app)
        self.headers={"Authorization":"Bearer "+self.app.state.engine.token}
        response=self.client.post("/api/task",headers=self.headers,json={"text":"Remember: Synthetic preference"})
        self.assertEqual(response.status_code,200)
        self.id=response.json()["id"]
        self.path="/api/memory/"+self.id

    def test_auth_and_verified_provenance(self):
        self.assertEqual(self.client.get(self.path).status_code,401)
        self.assertEqual(self.client.get("/api/memory/manage").status_code,401)
        item=self.client.get(self.path,headers=self.headers).json()
        self.assertEqual(item["source_task_id"],self.id)
        self.assertEqual(item["provenance"],"explicit_remember_task")
        self.assertEqual(item["revision"],1)
        self.assertTrue(item["enabled"])
        self.assertEqual(self.client.get("/api/memory/"+"a"*32,headers=self.headers).status_code,404)

    def test_edit_confirmation_cas_and_encryption(self):
        payload={"text":"Updated synthetic preference","expected_revision":1,"confirm":False}
        self.assertEqual(self.client.post(self.path+"/edit",headers=self.headers,json=payload).status_code,409)
        payload["confirm"]=True
        updated=self.client.post(self.path+"/edit",headers=self.headers,json=payload)
        self.assertEqual(updated.status_code,200);item=updated.json()
        self.assertEqual(item["text"],payload["text"]);self.assertEqual(item["revision"],2)
        self.assertEqual(self.client.post(self.path+"/edit",headers=self.headers,json=payload).status_code,409)
        with self.app.state.engine.tx() as connection:
            stored=connection.execute("SELECT text FROM memory WHERE id=?",(self.id,)).fetchone()[0]
        self.assertNotIn(payload["text"].encode(),stored)
        self.assertEqual(self.client.get(self.path,headers=self.headers).json()["source_task_id"],self.id)

    def test_disable_excludes_active_retrieval_but_allows_inspection(self):
        req={"enabled":False,"expected_revision":1,"confirm":True}
        disabled=self.client.post(self.path+"/enabled",headers=self.headers,json=req).json()
        self.assertFalse(disabled["enabled"]);self.assertEqual(disabled["revision"],2)
        self.assertEqual(self.client.get("/api/memory/search?q=Synthetic",headers=self.headers).json()["memory"],[])
        self.assertEqual(self.client.get("/api/memory/manage?include_disabled=false",headers=self.headers).json()["memory"],[])
        self.assertEqual(len(self.client.get("/api/memory/manage?q=Synthetic",headers=self.headers).json()["memory"]),1)
        listed=self.client.post("/api/task",headers=self.headers,json={"text":"List memories"}).json()
        self.assertEqual(listed["result"],"No memories")
        req.update(enabled=True,expected_revision=2)
        self.assertTrue(self.client.post(self.path+"/enabled",headers=self.headers,json=req).json()["enabled"])
        self.assertEqual(len(self.client.get("/api/memory/search?q=Synthetic",headers=self.headers).json()["memory"]),1)

    def test_stop_guard_and_strict_request(self):
        self.client.post("/api/stop",headers=self.headers)
        self.assertEqual(self.client.post(self.path+"/enabled",headers=self.headers,json={"enabled":False,"expected_revision":1,"confirm":True}).status_code,409)
        self.assertEqual(self.client.post(self.path+"/edit",headers=self.headers,json={"text":"Replacement","expected_revision":1,"confirm":True}).status_code,409)
        self.client.post("/api/resume",headers=self.headers)
        self.assertEqual(self.client.post(self.path+"/enabled",headers=self.headers,json={"enabled":"false","expected_revision":1,"confirm":True}).status_code,400)
        self.assertTrue(self.client.get(self.path,headers=self.headers).json()["enabled"])

    def test_additive_legacy_migration_preserves_encrypted_text(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path);engine=Engine(root)
            old_id="f"*32;old_time="2026-01-01T00:00:00+00:00"
            with engine.tx() as c:
                c.execute("DROP TABLE memory")
                c.execute("CREATE TABLE memory(id TEXT PRIMARY KEY,text BLOB NOT NULL,created_at TEXT NOT NULL)")
                c.execute("INSERT INTO memory VALUES (?,?,?)",(old_id,engine.enc("Legacy synthetic value"),old_time))
            upgraded=Engine(root);entry=upgraded.inspect_memory(old_id)
            self.assertEqual(entry["text"],"Legacy synthetic value")
            self.assertEqual(entry["updated_at"],old_time)
            self.assertEqual(entry["provenance"],"legacy_unverified")
            self.assertIsNone(entry["source_task_id"])
            self.assertEqual(Engine(root).inspect_memory(old_id),entry)

if __name__=="__main__":unittest.main()
