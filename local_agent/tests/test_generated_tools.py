import hashlib,json,tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup,maintenance

class GeneratedToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()/"root"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root)
        self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.base="/api/generated-tools"
    def post(self,suffix,body):
        return self.c.post(self.base+suffix,json=body,headers=self.h)
    def register(self, ident,operation):
        draft={"tool_id":ident,"operation":operation}
        p=self.post("/review",draft);self.assertEqual(p.status_code,200,p.text)
        data=p.json();self.assertFalse(data["registered"]);self.assertFalse(data["executed"])
        self.assertTrue(all(v is False for v in data["manifest"]["permissions"].values()))
        arg={"draft":draft,"approval_id":data["approval_id"],"confirm":True}
        row=self.post("/test-and-register",arg);self.assertEqual(row.status_code,200,row.text)
        self.assertFalse(row.json()["enabled"]);self.assertEqual(row.json()["test_receipt"]["status"],"actual_fixture_pass")
        self.assertEqual(self.post("/test-and-register",arg).status_code,403)
        self.assertEqual(self.post("/"+ident+"/run/preview",{"text":"pear"}).status_code,403)
        target=self.post("/"+ident+"/enable/preview",{}).json()
        out=self.post("/"+ident+"/enable",{"approval_id":target["approval_id"],"confirm":True})
        self.assertTrue(out.json()["enabled"]);return out.json()
    def test_actual_registry_pure_execution_scope_and_restart(self):
        self.assertEqual(self.c.get(self.base).status_code,401)
        self.assertEqual(self.post("/review",{"tool_id":"unsafe","operation":"shell"}).status_code,400)
        self.assertEqual(self.post("/review",{"tool_id":"unsafe","operation":"word_count","code":"exec"}).status_code,400)
        for op,source,expected in [
            ("unique_lines","apple\npear\napple","apple\npear"),
            ("sort_lines","pear\napple","apple\npear"),
            ("word_count","one two three","3"),
            ("checklist","Review\nVerify","- [ ] Review\n- [ ] Verify")]:
            ident="tool-"+op;self.register(ident,op)
            path="/"+ident+"/run"
            self.assertEqual(self.post(path+"/preview",{"text":"my password secret"}).status_code,400)
            preview=self.post(path+"/preview",{"text":source});self.assertEqual(preview.status_code,200,preview.text)
            key=preview.json()["approval_id"]
            self.assertEqual(self.post(path,{"text":"different","approval_id":key,"confirm":True}).status_code,403)
            good=self.post(path,{"text":source,"approval_id":key,"confirm":True});self.assertEqual(good.status_code,200,good.text)
            self.assertEqual(good.json()["output"],expected)
            self.assertEqual(good.json()["receipt"]["output_sha256"],hashlib.sha256(expected.encode()).hexdigest())
            self.assertEqual(self.post(path,{"text":source,"approval_id":key,"confirm":True}).status_code,403)
        self.c=TestClient(create_app(self.root))
        rows=self.c.get(self.base,headers=self.h).json()["tools"]
        self.assertEqual(len(rows),4);self.assertTrue(all(r["run_count"]==1 for r in rows))
        self.assertNotIn("one two three",json.dumps(rows))
        self.assertNotIn("apple\npear\napple",json.dumps(rows))
    def test_stop_disable_and_backup(self):
        ident="tool-checklist";self.register(ident,"checklist");path="/"+ident+"/run"
        key=self.post(path+"/preview",{"text":"Inspect"}).json()["approval_id"]
        self.c.post("/api/stop",headers=self.h).raise_for_status()
        self.c.post("/api/resume",headers=self.h).raise_for_status()
        self.assertEqual(self.post(path,{"text":"Inspect","approval_id":key,"confirm":True}).status_code,403)
        key=self.post(path+"/preview",{"text":"Inspect"}).json()["approval_id"]
        self.post("/"+ident+"/disable",{"confirm":True}).raise_for_status()
        self.assertEqual(self.post(path,{"text":"Inspect","approval_id":key,"confirm":True}).status_code,403)
        self.assertIn("generated_tools",backup._TABLES)
        # Re-enable in source, then prove actual restored registry cannot execute
        # until separately reviewed again and old owner token is not accepted.
        preview=self.post("/"+ident+"/enable/preview",{}).json()
        self.post("/"+ident+"/enable",{"approval_id":preview["approval_id"],"confirm":True}).raise_for_status()
        pending=self.post(path+"/preview",{"text":"Inspect"}).json()["approval_id"]
        file=Path(self.temp.name).resolve()/"artifact.paos";phrase="synthetic-backup-passphrase"
        receipt=backup.create_backup(self.root,file,passphrase=phrase)
        self.assertTrue(receipt["verified"])
        restored=Path(self.temp.name).resolve()/"restore"
        restored_result=backup.restore_backup(file,receipt["sha256"],restored,passphrase=phrase)
        self.assertTrue(restored_result["stopped"])
        app=create_app(restored);client=TestClient(app);headers={"Authorization":"Bearer "+app.state.engine.token}
        self.assertNotEqual(headers,self.h)
        self.assertEqual(client.get(self.base,headers=self.h).status_code,401)
        client.post("/api/resume",headers=headers).raise_for_status()
        row=client.get(self.base,headers=headers).json()["tools"][0]
        self.assertFalse(row["enabled"])
        self.assertEqual(client.post(self.base+path,json={"text":"Inspect","approval_id":pending,"confirm":True},headers=headers).status_code,403)

if __name__=="__main__":unittest.main()
