import hashlib
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.document_extract import docx
from local_agent import requirements_review as review


class ReviewedRequirements(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.app = create_app(self.root)
        self.headers = {"Authorization": "Bearer " + self.app.state.engine.token}

    @staticmethod
    def requirement(mode, *states):
        return {"kind": "requirements", "mode": mode, "checks": [
            {"name": f"criterion {n}", "state": state}
            for n, state in enumerate(states, 1)
        ]}

    def finish(self, c, row):
        ident = row["id"]
        response = c.post(f"/api/objectives/{ident}/approve", headers=self.headers, json={"plan_hash": row["plan_hash"]})
        self.assertEqual(response.status_code, 200, response.text)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            result = c.get("/api/objectives/" + ident, headers=self.headers).json()
            if result["state"] in {"completed", "failed", "cancelled"}:
                return result
            time.sleep(.1)
        self.fail("Objective did not settle")

    def test_actual_planning_approval_decision_branch_note_and_report(self):
        # A held-out physical inventory workflow with no external operation.
        prompt = (
            "workflow: review requirements: all | packaging=met | origin=unknown; "
            "if stage_1 requirements met: note: Ready for next local review; "
            "if stage_1 requirements unknown: note: Confirm missing origin; "
            "report: Shipment evidence review"
        )
        with TestClient(self.app) as c:
            req = {"prompt": prompt}
            self.assertEqual(c.post("/api/objectives/plan", json=req).status_code, 401)
            preview = c.post("/api/objectives/plan", headers=self.headers, json=req)
            self.assertEqual(preview.status_code, 200, preview.text)
            plan = preview.json()
            self.assertEqual(plan["source"], "deterministic")
            self.assertFalse(plan["executed"])
            self.assertEqual(plan["steps"][0]["args"]["checks"], [
                {"name": "packaging", "state": "met"},
                {"name": "origin", "state": "unknown"},
            ])
            row_resp = c.post("/api/objectives", headers=self.headers, json=req)
            self.assertEqual(row_resp.status_code, 200, row_resp.text)
            row = row_resp.json()
            self.assertEqual(row["state"], "awaiting_approval")
            self.assertEqual(list((self.root / "notes").glob("*.txt")), [])
            self.assertEqual(list((self.root / "artifacts").glob("*")), [])
            bad = c.post("/api/objectives/"+row["id"]+"/approve", headers=self.headers, json={"plan_hash": "0"*64})
            self.assertEqual(bad.status_code, 400)
            out = self.finish(c, row)
            self.assertEqual(out["state"], "completed", out)
            first, denied, allowed, report = out["steps"]
            self.assertEqual(first["result"]["decision"], "unknown")
            self.assertFalse(first["result"]["claims_verified"])
            self.assertFalse(first["result"]["authorization_granted"])
            self.assertFalse(first["result"]["external_actions"])
            self.assertEqual(denied["state"], "skipped")
            self.assertFalse(denied["result"]["executed"])
            self.assertEqual(denied["result"]["observed_decision"], "unknown")
            self.assertEqual(allowed["state"], "completed")
            self.assertEqual(allowed["result"]["condition_receipt"]["observed_decision"], "unknown")
            files = list((self.root / "notes").glob("*.txt"))
            self.assertEqual(len(files), 1)
            self.assertEqual(files[0].read_text(encoding="utf-8"), "Confirm missing origin")
            response = c.get("/api/artifacts/"+report["result"]["artifact_id"]+"/download", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(hashlib.sha256(response.content).hexdigest(), report["result"]["sha256"])
            text=docx(response.content)[0]
            self.assertIn("Prerequisite decision (owner-supplied, not independently verified): unknown (all)", text)
            self.assertIn("Requirement: origin = unknown", text)
            self.assertIn("Stage stage_2: skipped", text)

    def test_actual_typed_any_and_not_met_review_receipts(self):
        # Different owner-supplied criteria; not sourced from the benchmark.
        cases = [
            ("any", "met", [{"name":"manual route","state":"not_met","evidence":"Unavailable"},{"name":"alternate route","state":"met","evidence":"Owner checked"}]),
            ("all", "not_met", [{"name":"floor ready","state":"unknown"},{"name":"inspection","state":"not_met","evidence":"Inspection missing"}]),
            ("any", "unknown", [{"name":"updated inventory","state":"unknown"},{"name":"stock confirmation","state":"not_met"}]),
        ]
        with TestClient(self.app) as c:
            for mode, expected, checks in cases:
                with self.subTest(mode=mode, expected=expected):
                    req = {"title":"Synthetic prerequisite decision", "steps":[
                        {"id":"check","role":"verification","args":{"kind":"requirements","mode":mode,"checks":checks},"depends_on":[]},
                        {"id":"report","role":"reporting","args":{"kind":"report","title":"Decision evidence"},"depends_on":["check"]},
                    ]}
                    response = c.post("/api/objectives", headers=self.headers, json=req)
                    self.assertEqual(response.status_code, 200, response.text)
                    out = self.finish(c, response.json())
                    self.assertEqual(out["state"], "completed", out)
                    result = out["steps"][0]["result"]
                    self.assertEqual(result["decision"], expected)
                    self.assertEqual(result["checks"], checks)
                    self.assertEqual(review.observe(result,"requirements_"+expected),(True,{"observed_decision":expected}))
                    tampered = dict(result, authorization_granted=True)
                    with self.assertRaises(ValueError):review.observe(tampered,"requirements_"+expected)
                    receipt=out["steps"][1]["result"]
                    artifact=c.get("/api/artifacts/"+receipt["artifact_id"]+"/download",headers=self.headers)
                    self.assertEqual(artifact.status_code,200)
                    self.assertIn("Prerequisite decision (owner-supplied, not independently verified): "+expected,docx(artifact.content)[0])

    def test_truth_table_and_invalid_inputs_fail_closed(self):
        cases = [
            ("all", ("met","met"), "met"),
            ("all", ("met","unknown"), "unknown"),
            ("all", ("unknown","not_met"), "not_met"),
            ("any", ("unknown","met"), "met"),
            ("any", ("unknown","not_met"), "unknown"),
            ("any", ("not_met","not_met"), "not_met"),
        ]
        for mode,states,expected in cases:
            with self.subTest(mode=mode,states=states):
                self.assertEqual(review.evaluate(self.requirement(mode,*states))["decision"],expected)
        invalid = [
            self.requirement("all"),
            self.requirement("majority","met"),
            self.requirement("all","probably"),
            {"kind":"requirements","mode":"all","checks":[{"name":"A","state":"met"},{"name":"a","state":"unknown"}]},
            {"kind":"requirements","mode":"all","checks":[{"name":"A","state":"met","credential":"secret"}]},
            {"kind":"requirements","mode":"all","checks":[{"name":"A","state":"met","evidence":"password: example-secret"}]},
        ]
        with TestClient(self.app) as c:
            for args in invalid:
                response = c.post("/api/objectives/plan", headers=self.headers, json={"steps":[{"id":"check","role":"verification","args":args,"depends_on":[]}]})
                self.assertEqual(response.status_code, 400, response.text)
            source={"id":"check","role":"verification","args":self.requirement("all","met"),"depends_on":[]}
            gates=[
                {"id":"external","role":"communication","args":{"subject":"Draft","body":"Local draft"},"depends_on":["check"],"when":{"stage_id":"check","predicate":"requirements_met"}},
                {"id":"remind","role":"automation","args":{"seconds":5,"text":"Reminder"},"depends_on":["check"],"when":{"stage_id":"check","predicate":"requirements_met"}},
                {"id":"incorrect","role":"document","args":{"kind":"note","text":"Wrong predicate source"},"depends_on":["check"],"when":{"stage_id":"check","predicate":"findings_present"}},
            ]
            for gate in gates:
                response=c.post("/api/objectives/plan",headers=self.headers,json={"steps":[source,gate]})
                self.assertEqual(response.status_code,400,response.text)
            self.assertEqual(c.post("/api/objectives/plan",headers=self.headers,json={"prompt":"workflow: review requirements: all | label=met; if stage_1 requirements absent: note: Invalid"}).status_code,400)
            self.assertEqual(c.get("/api/objectives",headers=self.headers).json()["objectives"],[])
