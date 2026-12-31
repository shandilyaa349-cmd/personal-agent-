"""Actual local input->checklist->reviewed output note workflow acceptance."""
import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore
from local_agent import workflow_bindings as binding


class WorkflowBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.connect()

    def connect(self):
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        self.client.headers["Authorization"]="Bearer "+self.app.state.engine.token
        self.store=ObjectiveStore(self.app.state.engine,self.app)

    def request(self):
        return {"title":"Prepare reviewed handoff","inputs":{"first":"Check shipment","second":"Confirm receipt","prefix":"Approved checklist:"},
                "steps":[{"id":"list","role":"reporting","args":{"kind":"checklist","items":[{"input":"first"},{"input":"second"}]},"depends_on":[]},
                         {"id":"save","role":"document","args":{"kind":"note","text":{"input":"prefix"}},"depends_on":["list"],"bind":{"stage_id":"list","field":"checklist_text"}},
                         {"id":"verify","role":"verification","args":{"stage_id":"save"},"depends_on":["save"]}]}

    def create(self,req=None):
        r=self.client.post("/api/objectives",json=req or self.request())
        self.assertEqual(r.status_code,200,r.text)
        out=r.json()
        self.client.post("/api/objectives/"+out["id"]+"/approve",json={"plan_hash":out["plan_hash"]}).raise_for_status()
        return out["id"]

    def review(self,rid,sid="save"):
        return self.client.post("/api/objectives/"+rid+"/steps/"+sid+"/review")

    def approve(self,rid,key,sid="save"):
        return self.client.post("/api/objectives/"+rid+"/steps/"+sid+"/approve",json={"review_hash":key})

    def test_real_typed_checklist_bound_note_review_restart_and_verification(self):
        plan=self.client.post("/api/objectives/plan",json=self.request()).json()
        self.assertEqual(plan["steps"][0]["args"]["items"],["Check shipment","Confirm receipt"])
        self.assertFalse(plan["executed"])
        rid=self.create()
        self.assertEqual(self.review(rid).status_code,400)
        self.store.tick()
        for _ in range(2):self.store.tick()
        row=self.store.get(rid)
        self.assertEqual(row["steps"][0]["state"],"completed")
        self.assertEqual(row["steps"][1]["binding_status"],"awaiting_review")
        self.assertEqual(row["steps"][1]["attempts"],0)
        self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
        result=self.review(rid)
        self.assertEqual(result.status_code,200,result.text)
        review=result.json()
        actual="Approved checklist:\n1. Check shipment\n2. Confirm receipt"
        self.assertEqual(review["exact"]["args"]["text"],actual)
        self.assertEqual(review["exact"]["dependency_sha256"],binding.sha(row["steps"][0]["result"]))
        self.assertFalse(review["executed"])
        self.assertEqual(self.approve(rid,"a"*64).status_code,400)
        self.approve(rid,review["review_hash"]).raise_for_status()
        self.assertEqual(self.approve(rid,review["review_hash"]).status_code,400)
        self.connect()
        self.assertEqual(self.store.get(rid)["steps"][1]["binding_status"],"approved")
        for _ in range(4):self.store.tick()
        out=self.store.get(rid)
        self.assertEqual(out["state"],"completed")
        self.assertEqual([s["state"] for s in out["steps"]],["completed"]*3)
        self.assertEqual([p.read_text(encoding="utf-8") for p in (self.root/"notes").glob("*.txt")],[actual])
        result=out["steps"][1]["result"]
        self.assertEqual(result["sha256"],hashlib.sha256(actual.encode()).hexdigest())
        self.assertEqual(result["binding_receipt"]["review_hash"],review["review_hash"])
        self.assertEqual(out["steps"][2]["result"]["sha256"],result["sha256"])
        self.store.tick()
        self.assertEqual(len(list((self.root/"notes").glob("*.txt"))),1)

    def test_conditional_findings_count_and_stop(self):
        steps=[{"id":"scan","role":"security","args":{"source":"import os"},"depends_on":[],"execution_mode":"isolated_process"},
               {"id":"save","role":"document","args":{"kind":"note","text":"Static scan summary"},"depends_on":["scan"],"bind":{"stage_id":"scan","field":"findings_count"},"when":{"stage_id":"scan","predicate":"findings_present"}},
               {"id":"skip","role":"document","args":{"kind":"note","text":"Not permitted"},"depends_on":["scan"],"bind":{"stage_id":"scan","field":"findings_count"},"when":{"stage_id":"scan","predicate":"findings_absent"}}]
        rid=self.create({"title":"Bound conditional scan","steps":steps})
        self.store.tick();self.store.tick()
        row=self.store.get(rid)
        self.assertTrue(row["steps"][0]["result"]["worker_receipt"]["independent_process"])
        self.assertEqual(row["steps"][2]["state"],"skipped")
        self.assertEqual(self.review(rid,"skip").status_code,400)
        review=self.review(rid).json()
        self.assertEqual(review["exact"]["args"]["text"],"Static scan summary\nStatic findings count: 1")
        self.approve(rid,review["review_hash"]).raise_for_status()
        self.client.post("/api/stop").raise_for_status()
        self.client.post("/api/resume").raise_for_status()
        self.connect();self.store.tick()
        self.assertEqual(self.store.get(rid)["state"],"cancelled")
        self.assertEqual(list((self.root/"notes").glob("*.txt")),[])

    def test_expiry_and_claimed_stage_revalidation(self):
        rid=self.create();self.store.tick()
        r=self.review(rid).json()
        with patch("local_agent.workflow_bindings.time.time",return_value=r["expires_at"]+1):
            self.assertEqual(self.approve(rid,r["review_hash"]).status_code,400)
        r=self.review(rid).json()
        self.approve(rid,r["review_hash"]).raise_for_status()
        claim=self.store._claim()
        self.assertEqual(claim[1],"save")
        with patch("local_agent.workflow_bindings.time.time",return_value=r["expires_at"]+1):
            self.store._perform(*claim)
        self.assertEqual(self.store.get(rid)["steps"][1]["state"],"waiting")
        self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
        new=self.review(rid).json()
        self.assertNotEqual(new["review_hash"],r["review_hash"])
        self.approve(rid,new["review_hash"]).raise_for_status()
        self.store.tick()
        self.assertEqual(len(list((self.root/"notes").glob("*.txt"))),1)

    def test_http_durable_scheduler_and_exact_bound_stage_approval(self):
        # Resource admission sample only; database, HTTP, scheduler and note bytes are real.
        with patch("local_agent.resource_report.system_memory",return_value={"available_bytes":3*1024**3,"source":"synthetic admission sample"}):
            app=create_app(self.root)
            with TestClient(app) as c:
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                row=c.post("/api/objectives",json=self.request()).json()
                rid=row["id"];path="/api/objectives/"+rid
                c.post(path+"/approve",json={"plan_hash":row["plan_hash"]}).raise_for_status()
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    row=c.get(path).json()
                    if row["steps"][1].get("binding_status")=="awaiting_review":break
                    time.sleep(0.1)
                self.assertEqual(row["steps"][1]["binding_status"],"awaiting_review")
                self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
                review=c.post(path+"/steps/save/review").json()
                c.post(path+"/steps/save/approve",json={"review_hash":review["review_hash"]}).raise_for_status()
                # After the approval no more action requests are sent, the background scheduler executes.
                deadline=time.monotonic()+15
                while time.monotonic()<deadline:
                    row=c.get(path).json()
                    if row["state"]=="completed":break
                    time.sleep(0.1)
                self.assertEqual(row["state"],"completed",row)
                data=next((self.root/"notes").glob("*.txt")).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(),row["steps"][2]["result"]["sha256"])
                self.assertIn(b"1. Check shipment",data)
                self.assertEqual(row["steps"][1]["result"]["binding_receipt"]["review_hash"],review["review_hash"])

    def test_invalid_inputs_and_bindings_fail_closed(self):
        req=self.request();req["inputs"]["unused"]="extra"
        self.assertEqual(self.client.post("/api/objectives",json=req).status_code,400)
        req=self.request();req["inputs"]["first"]=7
        self.assertEqual(self.client.post("/api/objectives",json=req).status_code,400)
        req=self.request();req["steps"][1]["bind"]["field"]="artifact_path"
        self.assertEqual(self.client.post("/api/objectives",json=req).status_code,400)
        req=self.request();req["steps"][1]["bind"]["field"]="findings_count"
        self.assertEqual(self.client.post("/api/objectives",json=req).status_code,400)
        req=self.request();req["steps"][1]["depends_on"]=[]
        self.assertEqual(self.client.post("/api/objectives",json=req).status_code,400)
        self.assertEqual(self.store.list()["objectives"],[])


if __name__=="__main__":unittest.main()
