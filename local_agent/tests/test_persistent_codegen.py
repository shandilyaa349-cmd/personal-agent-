"""Actual independent arithmetic child process and durable registry acceptance."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from local_agent.reviewed_codegen import Quarantine

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup, maintenance


class PersistentCodegen(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve() / "root"
        maintenance.initialize_disposable(self.root)
        self.connect()
        self.base = "/api/generated-tools"

    def connect(self):
        self.app = create_app(self.root)
        self.c = TestClient(self.app)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}

    def post(self, path, body):
        return self.c.post(self.base + path, json=body, headers=self.h)

    def program(self, value=3):
        return {"id":"invoice_math","steps":[{"op":"add","value":value},{"op":"multiply","value":2}],
                "tests":[{"input":2,"expected":10},{"input":-2,"expected":2}]}

    def review(self, program):
        r = self.post("/arithmetic/review", {"program":program})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["executed"])
        self.assertFalse(r.json()["registered"])
        return r.json()

    def register(self, program):
        review = self.review(program)
        return self.post("/arithmetic/test-and-register", {"program":program,"approval_id":review["approval_id"],"confirm":True})

    def enable(self):
        p = self.post("/invoice_math/enable/preview", {}).json()
        r = self.post("/invoice_math/enable", {"approval_id":p["approval_id"],"confirm":True})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["enabled"])

    def run_preview(self, value):
        return self.post("/invoice_math/arithmetic/run/preview", {"value": value})

    def execute(self, value, key):
        return self.post("/invoice_math/arithmetic/run", {"value": value, "approval_id":key, "confirm":True})

    def test_build_failure_fix_persist_and_actual_typed_run(self):
        self.assertEqual(self.register(self.program(2)).status_code,409)
        self.assertEqual(self.c.get(self.base,headers=self.h).json()["tools"],[])
        draft=self.review(self.program())
        self.assertIn("value = value + (3)",draft["manifest"]["source"])
        self.assertEqual(draft["manifest"]["source_sha256"],hashlib.sha256(draft["manifest"]["source"].encode()).hexdigest())
        body={"program":self.program(),"approval_id":draft["approval_id"],"confirm":True}
        wrong={**body,"program":self.program(2)}
        self.assertEqual(self.post("/arithmetic/test-and-register",wrong).status_code,403)
        r=self.post("/arithmetic/test-and-register",body)
        self.assertEqual(r.status_code,200,r.text)
        row=r.json()
        self.assertFalse(row["enabled"])
        self.assertEqual(row["test_receipt"]["status"],"actual_independent_build_pass")
        self.assertTrue(row["test_receipt"]["independent_process"])
        self.assertTrue(row["test_receipt"]["scratch_removed"])
        self.assertEqual(row["test_receipt"]["fixture_count"],2)
        self.assertEqual(self.post("/arithmetic/test-and-register",body).status_code,403)
        self.assertEqual(self.run_preview(5).status_code,403)
        self.connect()
        self.enable()
        self.assertEqual(self.run_preview("5").status_code,400)
        self.assertEqual(self.run_preview(True).status_code,400)
        self.assertEqual(self.run_preview(1001).status_code,400)
        self.assertEqual(self.post("/invoice_math/run/preview",{"text":"5"}).status_code,400)
        p=self.run_preview(5)
        self.assertEqual(p.status_code,200,p.text)
        key=p.json()["approval_id"]
        self.assertEqual(self.execute(6,key).status_code,403)
        actual=self.execute(5,key)
        self.assertEqual(actual.status_code,200,actual.text)
        self.assertEqual(actual.json()["output"],16)
        self.assertEqual(actual.json()["receipt"]["status"],"actual_independent_execution_verified")
        self.assertTrue(actual.json()["receipt"]["independent_process"])
        self.assertEqual(actual.json()["receipt"]["output_sha256"],hashlib.sha256(b"16").hexdigest())
        self.assertEqual(self.execute(5,key).status_code,403)
        self.connect()
        row=self.c.get(self.base,headers=self.h).json()["tools"][0]
        self.assertEqual(row["run_count"],1)
        self.assertEqual(row["last_receipt"],actual.json()["receipt"])

    def test_stop_disable_and_restore(self):
        self.assertEqual(self.register(self.program()).status_code,200)
        self.enable()
        key=self.run_preview(7).json()["approval_id"]
        self.c.post("/api/stop",headers=self.h).raise_for_status()
        self.c.post("/api/resume",headers=self.h).raise_for_status()
        self.assertEqual(self.execute(7,key).status_code,403)
        key=self.run_preview(7).json()["approval_id"]
        self.post("/invoice_math/disable",{"confirm":True}).raise_for_status()
        self.assertEqual(self.execute(7,key).status_code,403)
        self.enable()
        path=Path(self.temp.name).resolve()/"artifact.paos"
        phrase="synthetic-backup-passphrase"
        receipt=backup.create_backup(self.root,path,passphrase=phrase)
        original=self.h
        restored=Path(self.temp.name).resolve()/"restore"
        result=backup.restore_backup(path,receipt["sha256"],restored,passphrase=phrase)
        self.assertTrue(result["stopped"])
        self.root=restored
        self.connect()
        self.assertNotEqual(self.h,original)
        self.c.post("/api/resume",headers=self.h).raise_for_status()
        row=self.c.get(self.base,headers=self.h).json()["tools"][0]
        self.assertFalse(row["enabled"])
        self.assertEqual(self.run_preview(7).status_code,403)
        self.enable()
        k=self.run_preview(-7).json()["approval_id"]
        r=self.execute(-7,k)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["output"],-8)

    def test_stop_after_real_child_blocks_receipt(self):
        self.assertEqual(self.register(self.program()).status_code,200)
        self.enable()
        key=self.run_preview(5).json()["approval_id"]
        real_run=Quarantine._run
        observed=[]
        def stop_before_commit(worker,program,input_value=None):
            result=real_run(worker,program,input_value)
            observed.append(result["actual"])
            self.c.post("/api/stop",headers=self.h).raise_for_status()
            return result
        with patch.object(Quarantine,"_run",stop_before_commit):
            self.assertEqual(self.execute(5,key).status_code,409)
        self.assertEqual(observed,[16])
        self.c.post("/api/resume",headers=self.h).raise_for_status()
        row=self.c.get(self.base,headers=self.h).json()["tools"][0]
        self.assertEqual(row["run_count"],0)
        self.assertIsNone(row["last_receipt"])
        self.assertEqual(self.execute(5,key).status_code,403)

    def test_no_arbitrary_code_or_scope(self):
        p=self.program()
        p["steps"][0]["op"]="__import__"
        self.assertEqual(self.post("/arithmetic/review",{"program":p}).status_code,400)
        p=self.program()
        p["source"]="import os"
        self.assertEqual(self.post("/arithmetic/review",{"program":p}).status_code,400)
        p=self.program()
        p["steps"]=[{"op":"multiply","value":1000}]*6
        self.assertEqual(self.post("/arithmetic/review",{"program":p}).status_code,400)
        self.assertEqual(self.c.post(self.base+"/arithmetic/review",json={"program":self.program()}).status_code,401)
        self.assertEqual(self.c.get(self.base,headers=self.h).json()["tools"],[])


if __name__=="__main__":
    unittest.main()
