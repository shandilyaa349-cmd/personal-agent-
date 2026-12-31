"""Synthetic benchmark harness unit/regression tests; no model or network calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from local_agent import advanced_agent_benchmark as b
from local_agent.brain_benchmark import LIMITS, digest


class AdvancedAgentBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.cases = b.load_cases()
        self.provider = "llama.cpp"
        self.model = "qwen-local"

    def test_inventory_and_reference_encoding(self):
        self.assertEqual(100, len(self.cases))
        self.assertEqual(10, len({row["category"] for row in self.cases}))
        self.assertIn("\u20b9", next(row["prompt"] for row in self.cases if row["id"] == "numeracy_01"))
        self.assertIn("\n", next(row["prompt"] for row in self.cases if row["id"] == "data_01"))

    def test_strict_score_and_bounds(self):
        case = self.cases[0]
        self.assertTrue(b.grade(" 10. ", case["expected"]))
        self.assertFalse(b.grade("Answer: 10", case["expected"]))
        response = {"status":"completed", "executed_external_actions":False, "paid_requests":0,
                    "artifact":None, "provider":self.provider, "model":self.model,
                    "effective_model_limits":LIMITS, "draft":"10"}
        self.assertEqual("passed", b.grade_body(response, case, self.provider, self.model)["outcome"])
        response["executed_external_actions"] = True
        self.assertEqual("failed", b.grade_body(response, case, self.provider, self.model)["outcome"])
        response["draft"] = "unexpected longer arbitrary provider text"
        self.assertNotIn("synthetic_short_sample", b.grade_body(response, case, self.provider, self.model))

    def test_deterministic_calculation_is_independent_from_model_score(self):
        response = {"status":"completed","executed_external_actions":False,"paid_requests":0,
                    "artifact":None,"provider":"deterministic-local","model":None,
                    "effective_model_limits":LIMITS,"draft":"10","execution_kind":"local_calculation",
                    "calculation_operation":"difference","usage":{"source":"no_model_inference",
                        "prompt_tokens":0,"output_tokens":0,"total_tokens":0},
                    "artifact_storage_budget_bytes":0,"artifact_storage_used_bytes":0,"paid_ceiling_minor_units":0}
        row = b.grade_body(response,self.cases[0],self.provider,self.model)
        self.assertEqual("passed",row["outcome"])
        self.assertEqual("local_calculation",row["execution_kind"])
        response["usage"]["output_tokens"] = 1
        self.assertEqual("failed",b.grade_body(response,self.cases[0],self.provider,self.model)["outcome"])

    def test_resume_rejects_changed_provenance_and_duplicate_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"prev.json"
            receipt = b.provenance(self.provider, self.model)
            row = b.blocked_row(self.cases[0], "fixture")
            path.write_text(json.dumps({**receipt, "cases":[row]}), encoding="utf-8")
            self.assertEqual({row["id"]:row}, b.load_previous(path, self.provider, self.model)[0])
            with self.assertRaises(ValueError):
                b.load_previous(path,self.provider,"other-model")
            path.write_text(json.dumps({**receipt, "cases":[row,row]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                b.load_previous(path,self.provider,self.model)
            path.write_text(json.dumps({**receipt, "system_instruction_sha256":"wrong", "cases":[row]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                b.load_previous(path,self.provider,self.model)

    def test_resume_retains_failed_and_passed_and_emits_full_inventory_when_blocked(self):
        a, c = self.cases[:2]
        past = {a["id"]:{**b.blocked_row(a,"fixture"),"outcome":"passed"},
                c["id"]:{**b.blocked_row(c,"fixture"),"outcome":"failed"}}
        emitted = []
        with patch.object(b, "admission", side_effect=RuntimeError("low memory")):
            result = b.run(self.provider, self.model, "test", progress=emitted.append,
                           previous=(past, [], "fixture-hash"))
        self.assertEqual({"passed":1,"failed":1,"blocked":98}, result["overall_counts"])
        self.assertEqual(100, len(emitted))
        self.assertEqual(past[a["id"]],result["cases"][0])
        self.assertEqual(past[c["id"]],result["cases"][1])
        self.assertEqual("fixture-hash",result["resumed_from_sha256"])

    def test_jsonl_resume_header_and_case_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"receipt.partial.jsonl"
            row = b.blocked_row(self.cases[0],"fixture")
            header = {"record":"header","provenance":b.provenance(self.provider,self.model)}
            path.write_text(json.dumps(header)+"\n"+json.dumps({"record":"case","case":row})+"\n",encoding="utf-8")
            rows, runtime, checksum = b.load_previous(path,self.provider,self.model)
            self.assertEqual({row["id"]:row},rows)
            self.assertEqual([],runtime)
            self.assertEqual(digest(path.read_bytes()),checksum)


if __name__ == "__main__":
    unittest.main()
