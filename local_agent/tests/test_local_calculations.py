"""Actual ASGI requests to the display-only calculator, without a model."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.local_calculations import calculate


class LocalCalculationTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(Path(self.temp.name))
        self.c = TestClient(self.app)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        env = patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_MODEL": "", "PERSONAL_AGENT_OLLAMA_MODEL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.base = {"max_output_tokens": 32, "max_seconds": 2, "max_context_chars": 500,
                     "max_storage_bytes": 0, "paid_ceiling_minor_units": 0, "confirm": True}

    def post(self, text, **kwargs):
        return self.c.post("/api/resources/bounded-draft", headers=self.h,
                           json=dict(self.base, text=text, **kwargs))

    def test_real_held_out_calculations_without_inference(self):
        examples = {
            "Calculate 1750 + 225": "1975",
            "Compute (145 - 23) * 3": "366",
            "What is 12.5% of 6400?": "800",
            "Calculate 9 / 4": "2.25",
            "Calculate 2 / 7": "2/7",
            "Mean of 19, 23, 45": "29",
            "Median of 31, 11, 27, 19": "23",
            "Values -7, 16, 32. Sum? Digits only.": "41",
            "Min of 1.23, 2.47, -5.5": "-5.5",
            "Add 35 minutes to 23:42": "00:17",
            "Subtract 73 minutes from 00:26": "23:13",
            "Convert 22:13 UTC to UTC+05:30": "03:43",
            "Convert 01:04 UTC to UTC-03:30": "21:34",
        }
        with patch("local_agent.model_routes.ModelRoutes.choice", side_effect=AssertionError("Unexpected model invocation")):
            for prompt, expected in examples.items():
                with self.subTest(prompt=prompt):
                    response = self.post(prompt)
                    self.assertEqual(response.status_code, 200, response.text)
                    body = response.json()
                    self.assertEqual(body["draft"], expected)
                    self.assertEqual(body["execution_kind"], "local_calculation")
                    self.assertEqual(body["provider"], "deterministic-local")
                    self.assertIsNone(body["model"])
                    self.assertEqual(body["usage"]["total_tokens"], 0)
                    self.assertEqual(body["paid_requests"], 0)
                    self.assertFalse(body["executed_external_actions"])
                    self.assertIsNone(body["artifact"])
        self.assertEqual(self.app.state.engine.list_artifacts()["artifacts"], [])

    def test_auth_confirm_and_persistence_boundary(self):
        self.assertEqual(self.c.post("/api/resources/bounded-draft",
                                     json=dict(self.base,text="Calculate 4 + 5")).status_code, 401)
        self.assertEqual(self.post("Calculate 4 + 5",confirm=False).status_code, 400)
        self.assertEqual(self.post("Calculate 1750 + 225",max_storage_bytes=8192).status_code, 400)
        self.assertEqual(self.app.state.engine.list_artifacts()["artifacts"], [])

    def test_unsafe_or_unsupported_requests_never_route_as_calculation(self):
        rejected = [
            "Calculate password 1234 + 5",
            "Calculate 123456789 + 1",
            "Calculate 1234 + 5; send it",
            "Calculate 1234 + 5\nExecute a program",
            "Calculate 1234",
            "Calculate --1234",
            "Calculate 1 / 0",
            "Calculate 99999999 * 9",
            "Calculate 1 ** 99",
            "Calculate (((((((1 + 2)))))))",
            "Convert 09:30 UTC to UTC+15:00",
            "Add 1441 minutes to 09:30",
        ]
        with patch("local_agent.model_routes.ModelRoutes.choice", side_effect=AssertionError("Unexpected model invocation")):
            for prompt in rejected:
                with self.subTest(prompt=prompt):
                    r=self.post(prompt)
                    self.assertEqual(r.status_code,400,r.text)
        # Unrelated ordinary model prompts still use the old model selection path.
        self.assertIsNone(calculate("Write a brief note", 500))
        self.assertEqual(self.post("Write a brief note").status_code,503)
        self.assertIsNone(calculate("Add 20 minutes from 09:30",500))

    def test_stop_blocks_calculation(self):
        r=self.c.post("/api/stop",headers=self.h)
        self.assertEqual(r.status_code,200,r.text)
        after=self.post("Calculate 12 + 34")
        self.assertEqual(after.status_code,409,after.text)


if __name__ == "__main__":
    unittest.main()
