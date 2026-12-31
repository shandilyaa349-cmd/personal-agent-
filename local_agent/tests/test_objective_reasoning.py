"""Deterministic stream-fault tests. These are not real-model acceptance."""
import asyncio
import hashlib
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore, parse_commands, validate_objective
from local_agent.resource_policy import ResourcePolicy, MIB
from local_agent.document_extract import docx


class ObjectiveReasoningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name))
        self.engine = self.app.state.engine
        self.policy = ResourcePolicy(sample=lambda: {"available_bytes": 1024*MIB, "source":"test"})
        self.store = ObjectiveStore(self.engine, self.app, self.policy)
        self.store.model_choice = lambda: ("llama.cpp", "fixture-model", None)

    def prepare(self, commands):
        row = self.store.create("Reviewed specialist test", parse_commands(commands, allow_public=True))
        self.store.approve(row["id"], row["plan_hash"])
        return row["id"]

    def test_two_separate_reviews_one_shared_model_slot_and_report(self):
        prompts=[]
        self.policy.set_model_limits({"max_output_tokens":64,"max_seconds":10,"max_context_chars":1200})
        async def stream(provider,model,prompt):
            from local_agent.model_budget import effective_budget
            budget=effective_budget(provider,streaming=True,prompt=prompt)
            self.assertEqual((budget.tokens,budget.seconds,budget.context_chars),(64,10,1200))
            prompts.append(prompt)
            self.assertEqual(self.policy.snapshot()["model_active"],1)
            self.assertEqual(self.policy.snapshot()["worker_active"],0)
            yield "Analyst draft" if "Act as an analyst" in prompt else "Critic draft"
        rid=self.prepare(["analyst: Compare choices","critic: Compare choices","report: Draft review"])
        with patch("local_agent.objective_reasoning.model_stream",side_effect=stream):
            self.store.tick()
            self.store.tick()
        self.store.tick()
        result=self.store.get(rid)
        self.assertEqual(result["state"],"completed")
        self.assertEqual(len(prompts),2)
        self.assertNotEqual(prompts[0],prompts[1])
        self.assertIn("Compare choices",prompts[0])
        first,second,report=result["steps"]
        self.assertEqual(first["result"]["draft"],"Analyst draft")
        self.assertEqual(second["result"]["draft"],"Critic draft")
        for row in (first,second):
            self.assertFalse(row["result"]["executed_actions"])
            self.assertFalse(row["result"]["fact_verified"])
            self.assertEqual(row["result"]["draft_sha256"],hashlib.sha256(row["result"]["draft"].encode()).hexdigest())
        data,_,_=self.engine.artifact_download(report["result"]["artifact_id"])
        verified=docx(data)[0]
        self.assertIn("Analyst draft",verified)
        self.assertIn("Critic draft",verified)
        self.assertIn("not fact verified",verified)
        self.assertEqual(self.policy.snapshot()["model_active"],0)

    def test_cancel_stream_discard_late_output_and_release_slot(self):
        started=threading.Event()
        closed=threading.Event()
        async def stream(*args):
            try:
                yield "Partial draft"
                started.set()
                await asyncio.sleep(20)
                yield "Late draft"
            finally:
                closed.set()
        rid=self.prepare(["analyst: Draft an idea"])
        with patch("local_agent.objective_reasoning.model_stream",side_effect=stream):
            thread=threading.Thread(target=self.store.tick)
            thread.start()
            try:
                self.assertTrue(started.wait(5))
                self.store.cancel(rid)
                thread.join(5)
                self.assertFalse(thread.is_alive())
                self.assertTrue(closed.is_set())
                result=self.store.get(rid)
                self.assertEqual(result["state"],"cancelled")
                self.assertIsNone(result["steps"][0]["result"])
                self.assertEqual(self.policy.snapshot()["model_active"],0)
            finally:
                self.store.cancel(rid)
                thread.join(5)

    def test_wrong_schema_or_unconfigured_model_fails_closed(self):
        for args in ({"question":"x"*601},{"question":"Review report","tool":"send"}):
            with self.assertRaises(ValueError):
                validate_objective([{"id":"a","role":"model_analyst","args":args,"depends_on":[]}])
        rid=self.prepare(["critic: Review choices"])
        self.store.model_choice=lambda:None
        self.store.tick()
        outcome=self.store.get(rid)
        self.assertEqual(outcome["state"],"failed")
        self.assertEqual(outcome["steps"][0]["result"]["status"],"model_unavailable")

    def test_low_memory_admission_defers_no_claimed_draft(self):
        self.policy=ResourcePolicy(sample=lambda:{"available_bytes":400*MIB,"source":"test"})
        self.store.policy=self.policy
        rid=self.prepare(["analyst: Review choices"])
        with patch("local_agent.objective_reasoning.model_stream") as stream:
            self.store.tick()
            stream.assert_not_called()
        row=self.store.get(rid)["steps"][0]
        self.assertEqual(row["attempts"],0)
        self.assertEqual(row["state"],"retry")
        self.assertIsNone(row["result"])
