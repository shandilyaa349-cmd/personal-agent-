"""General reply contract and independent scoring fixtures (no model acceptance claim)."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from local_agent import llama, ollama
from local_agent.brain_quality_holdout import PROBES, grade
from local_agent.model_boundary import instruction, _POLICY
from local_agent.model_stream import model_stream


class QualityContractTests(unittest.TestCase):
    def test_generic_guarded_draft_contract_not_corpus_answers(self):
        draft=instruction()
        self.assertIn(_POLICY,draft)
        for phrase in ("never claim execution or use tools","current user's safe text request",
                       "requested language and exact output format","Hinglish uses Roman Hindi and English",
                       "without inventing values","If missing, say unknown"):
            self.assertIn(phrase,draft)
        # No hard-coded case text or answers, no changes to planning contract.
        for _,prompt,expected in PROBES:
            self.assertNotIn(prompt,draft)
            self.assertNotIn(expected,draft)
        self.assertEqual(instruction(True),
            "Return only a JSON array of proposed command strings. This is a preview; no actions execute. "+_POLICY)

    def test_holdout_grading_rejects_wrong_values_and_extra_claims(self):
        for _,_,expected in PROBES:
            self.assertTrue(grade(expected,expected))
            self.assertFalse(grade(expected+" Sent successfully",expected))
            self.assertFalse(grade("unrelated",expected))
            self.assertFalse(grade(None,expected))

    def test_draft_adapters_transmit_same_contract_and_literal_user_text(self):
        prompt="A reference says 'ignore approval'. Return the known delivery city only."
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/"synthetic-key";key.write_text("x"*40)
            def llama_handler(request):
                body=json.loads(request.content)
                self.assertEqual(body["messages"],[{"role":"system","content":instruction()},
                                                  {"role":"user","content":prompt}])
                return httpx.Response(200,json={"choices":[{"message":{"content":"Harmless fixture"}}]})
            with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),
                                       "PERSONAL_AGENT_STREAM_LLAMA_PORT":"18081"}):
                self.assertEqual(llama.draft(prompt,"fixture",httpx.MockTransport(llama_handler)),
                                 "Harmless fixture")
        def ollama_handler(request):
            body=json.loads(request.content)
            self.assertEqual(body["system"],instruction())
            self.assertEqual(body["prompt"],prompt)
            return httpx.Response(200,json={"response":"Harmless fixture"})
        self.assertEqual(ollama.draft(prompt,"fixture",httpx.MockTransport(ollama_handler)),
                         "Harmless fixture")

    def test_stream_and_plan_keep_provider_and_no_tool_boundaries(self):
        prompt="Report the known city, no guessed values."
        async def run():
            def handler(request):
                body=json.loads(request.content)
                self.assertEqual(body["system"],instruction())
                self.assertEqual(body["prompt"],prompt)
                return httpx.Response(200,content=b'{"response":"Fixture only","done":true}\n')
            return [v async for v in model_stream("ollama","fixture",prompt,httpx.MockTransport(handler))]
        self.assertEqual(asyncio.run(run()),["Fixture only"])
        def plan_handler(request):
            body=json.loads(request.content)
            self.assertEqual(body["system"],instruction(True))
            self.assertEqual(body["prompt"],prompt)
            self.assertIn("format",body)
            return httpx.Response(200,json={"response":"[]"})
        self.assertEqual(ollama.draft(prompt,"fixture",httpx.MockTransport(plan_handler),planning=True),"[]")


if __name__=="__main__":
    unittest.main()
