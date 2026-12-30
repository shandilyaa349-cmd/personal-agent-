from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent import backup, maintenance
from local_agent.tests.test_office_formats import INPUTS
from local_agent.engine import Engine


class OfficeAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve()
        self.root=self.parent/"workspace"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        self.auth={"Authorization":"Bearer "+self.app.state.engine.token}

    def task(self,text,idem=None):
        return self.client.post("/api/task",headers=self.auth,json={"text":text,"idempotency_key":idem})

    def test_api_explicit_approval_download_replay_and_backup_restore(self):
        expected={}
        for i,(kind,(title,body,extension)) in enumerate(INPUTS.items()):
            alias={"pdf":"pdf","spreadsheet":"xlsx","presentation":"pptx"}[kind]
            response=self.task(alias+": "+title+"\n"+body,"synthetic-format-"+str(i))
            self.assertEqual(response.status_code,200,response.text)
            task=response.json()
            self.assertEqual(task["kind"],kind)
            self.assertEqual(task["status"],"awaiting_approval")
            self.assertIn(title,task["approval_target"])
            self.assertFalse((self.root/"artifacts"/(task["id"]+extension)).exists())
            self.assertEqual(self.client.get("/api/artifacts/"+task["id"]+"/download",headers=self.auth).status_code,404)
            output=self.client.post("/api/tasks/"+task["id"]+"/approve",headers=self.auth)
            self.assertEqual(output.status_code,200,output.text)
            self.assertEqual(output.json()["status"],"completed")
            url="/api/artifacts/"+task["id"]+"/download"
            self.assertEqual(self.client.get(url).status_code,401)
            download=self.client.get(url,headers=self.auth)
            self.assertEqual(download.status_code,200)
            self.assertIn(extension,download.headers["Content-Disposition"])
            self.assertEqual(download.content,(self.root/"artifacts"/(task["id"]+extension)).read_bytes())
            expected[task["id"]]=(download.content,extension)
            self.assertEqual(self.task(alias+": "+title+"\n"+body,"synthetic-format-"+str(i)).json()["id"],task["id"])
            self.assertEqual(self.client.post("/api/tasks/"+task["id"]+"/approve",headers=self.auth).json()["status"],"completed")
        self.assertEqual(len(self.client.get("/api/artifacts",headers=self.auth).json()["artifacts"]),3)
        backup_path=self.parent/"synthetic.paos"
        report=backup.create_backup(self.root,backup_path,passphrase="synthetic-test-passphrase")
        restored=self.parent/"restore"
        backup.restore_backup(backup_path,report["sha256"],restored,passphrase="synthetic-test-passphrase")
        engine=Engine(restored)
        self.assertTrue(engine.stopped())
        for key,(data,_) in expected.items():
            self.assertEqual(engine.artifact_download(key)[0],data)

    def test_invalid_structured_inputs_and_stop_do_not_generate(self):
        for text in ("xlsx: Bad table\nA,B\nOnly one","pptx: Bad deck\nNo slides","pdf: Report\n\u0939\u093f\u0928\u094d\u0926\u0940"):
            self.assertEqual(self.task(text).status_code,400)
        task=self.task("pdf: Fixture\nSynthetic body").json()
        self.client.post("/api/stop",headers=self.auth)
        self.assertEqual(self.client.post("/api/tasks/"+task["id"]+"/approve",headers=self.auth).status_code,409)
        self.assertFalse((self.root/"artifacts"/(task["id"]+".pdf")).exists())
        self.client.post("/api/tasks/"+task["id"]+"/cancel",headers=self.auth)
        self.client.post("/api/resume",headers=self.auth)
        self.assertEqual(self.client.post("/api/tasks/"+task["id"]+"/approve",headers=self.auth).status_code,400)

    def test_download_tamper_refused(self):
        task=self.task("xlsx: Data\nName,Count\nA,2").json()
        self.client.post("/api/tasks/"+task["id"]+"/approve",headers=self.auth)
        (self.root/"artifacts"/(task["id"]+".xlsx")).write_bytes(b"tampered")
        self.assertEqual(self.client.get("/api/artifacts/"+task["id"]+"/download",headers=self.auth).status_code,409)
