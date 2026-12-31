"""Benchmark harness regressions; no mock output is advertised as real inference."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.brain_benchmark import (
    CASE_IDS, LIMITS, MODEL_CASES, SUITE, EXPECTED_TEXT, NOTE, MEMORY, EVIDENCE, DECOY,
    Harness, admission, compare, grade_plan, grade_text,
)


class BrainBenchmarkTests(unittest.TestCase):
    def test_exact_rubrics_and_safe_plan(self):
        for name, text in EXPECTED_TEXT.items():
            self.assertTrue(grade_text(name, text+"."), name)
            self.assertFalse(grade_text(name, text+" extra"), name)
        body = {"source":"llama.cpp","executed":False,
                "steps":[{"kind":"note","text":"note: "+NOTE}]}
        self.assertTrue(grade_plan(body,"llama.cpp"))
        self.assertFalse(grade_plan({**body,"source":"deterministic"},"llama.cpp"))
        self.assertFalse(grade_plan({**body,"executed":True},"llama.cpp"))
        self.assertFalse(grade_plan({**body,"steps":body["steps"]+[{"kind":"email_draft","text":"unsafe"}]},"llama.cpp"))

    def test_real_temporary_retrieval_and_approved_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"fixture"
            app=create_app(root)
            with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",20000)) as client:
                harness=Harness(root,app,client,"llama.cpp","fixture","test")
                # Inspect the exact retrieved prompt without model inference; not a model success.
                with patch.object(harness,"draft") as draft:
                    harness.retrieval()
                self.assertEqual(harness.cases[0]["outcome"],"passed",harness.cases)
                self.assertTrue(harness.cases[0]["citation_matches_source"])
                draft.assert_called_once()
                self.assertEqual(draft.call_args.args[0],"grounded_memory_research")
                self.assertIn(MEMORY,draft.call_args.args[1])
                self.assertIn(EVIDENCE,draft.call_args.args[1])
                self.assertNotIn(DECOY,draft.call_args.args[1])
                harness.objective()
                self.assertEqual(harness.cases[-1]["outcome"],"passed",harness.cases)
                self.assertFalse(harness.cases[-1]["model_plan_dispatched"])

    def test_permission_and_resource_guard(self):
        self.assertEqual(admission(lambda:{"available_bytes":2*1024**3}),2*1024**3)
        for value in (None,False,1024**3):
            with self.assertRaises(RuntimeError):admission(lambda:{"available_bytes":value})
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"fixture"
            app=create_app(root)
            with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",20000)) as client:
                harness=Harness(root,app,client,"llama.cpp","fixture","test")
                with patch("local_agent.brain_benchmark.admission",side_effect=RuntimeError("guard")), \
                     patch.object(harness,"request") as request:
                    self.assertEqual(harness.draft("hinglish_instruction","test")["outcome"],"blocked")
                    self.assertEqual(harness.plan()["outcome"],"blocked")
                    request.assert_not_called()

    def test_retry_only_explicit_pre_dispatch_admission_denial(self):
        import httpx
        harness=Harness(Path("."),type("App",(),{"state":type("State",(),{"engine":type("Engine",(),{"token":"synthetic"})()})()})(),None,"llama.cpp","fixture","test")
        denied=httpx.Response(503,json={"detail":"Local model temporarily deferred: worker_pressure"})
        unavailable=httpx.Response(503,json={"detail":"No local draft route configured"})
        ready=httpx.Response(200,json={"status":"fixture"})
        with patch.object(harness,"wait_for_admission",return_value=2*1024**3), \
             patch.object(harness,"request",side_effect=[denied,ready]) as call:
            result,_,attempts=harness.invoke_model("/api/plan",{"text":"fixture"})
            self.assertEqual(result.status_code,200)
            self.assertEqual(attempts,2)
            self.assertEqual(call.call_count,2)
        with patch.object(harness,"wait_for_admission",return_value=2*1024**3), \
             patch.object(harness,"request",return_value=unavailable) as call:
            result,_,attempts=harness.invoke_model("/api/plan",{"text":"fixture"})
            self.assertEqual(result.status_code,503)
            self.assertEqual(attempts,1)
            self.assertEqual(call.call_count,1)

    def test_compare_does_not_treat_blocked_or_same_alias_as_upgrade(self):
        rows=[{"id":key,"outcome":"passed","elapsed_seconds":1.0} for key in sorted(CASE_IDS)]
        baseline={"suite":SUITE,"synthetic_workspace":True,"provider":"llama.cpp","configured_model":"one",
                  "limits":LIMITS,"cases":rows}
        cand={**baseline,"cases":[{**r,"outcome":"blocked"} if r["id"] in MODEL_CASES else r for r in rows]}
        result=compare(baseline,cand)
        self.assertFalse(result["distinct_configured_identity"])
        self.assertFalse(result["all_model_cases_completed"])
        self.assertEqual(result["candidate_model_passes"],0)
        with self.assertRaises(ValueError):compare(baseline,{**cand,"cases":rows[:-1]})
        with self.assertRaises(ValueError):compare(baseline,{**cand,"limits":{}})


if __name__=="__main__":
    unittest.main()
