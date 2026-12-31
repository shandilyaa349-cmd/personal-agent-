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

    def test_real_held_out_calendar_schedule_and_data_tools(self):
        cases = [
            ("Add 2 days to 2028-02-28", "2028-03-01", "date-offset"),
            ("3 weeks before 2031-01-10", "2030-12-20", "date-offset"),
            ("Subtract 4 days from 2032-01-02", "2031-12-29", "date-offset"),
            ("Days between 2028-02-28 and 2028-03-04", "5", "date-difference"),
            ("Calendar days between 2029-05-04 and 2029-05-01", "3", "date-difference"),
            ("Weekday of 2027-01-01", "Friday", "date-weekday"),
            ("Minutes between 09:17 and 14:09 same day", "292", "clock-elapsed-minutes"),
            ("Duration from 22:43 to 01:05 next day", "142", "clock-elapsed-minutes"),
            ("Add 2 hours 37 minutes to 22:49", "01:26", "clock-duration"),
            ("Subtract 3 hours from 01:20", "22:20", "clock-duration"),
            ("A meeting begins at 18:19 and lasts 43 minutes. End time HH:MM only.", "19:02", "clock-finish"),
            ("A shift starts at 21:20 and takes 6 hours 35 minutes. Finish time", "03:55", "clock-finish"),
            ("Latest start for 07:15 deadline with 1 hour 35 minutes of travel", "05:40", "clock-latest-start"),
            ("Deadline is 12:40, setup takes 37 minutes. Latest start HH:MM.", "12:03", "clock-latest-start"),
            ("Sort descending values 8, -12.4, 1009, 8.2, 0", "1009,8.2,8,0,-12.4", "numeric-sort"),
            ("Sort values 3, -7, 8 ascending", "-7,3,8", "numeric-sort"),
            ("Unique values 4, 4.0, 3, -8, 4.0, 3", "4,3,-8", "numeric-unique"),
            ("Count values 8, 8, 2, 3", "4", "numeric-count"),
            ("Count distinct values -9, 0, -9, 2, 0", "3", "numeric-distinct-count"),
            ("Range values -32, 17, 4.5", "49", "numeric-range"),
            ("Filter values 3, -1, 812.5, 10, 7 where value >= 10", "812.5,10", "numeric-filter"),
            ("Filter values 1, 2, 3 where value < -2", "EMPTY", "numeric-filter"),
            ("Sort ascending labels Cedar, Birch, Cedar, Alder", "Alder,Birch,Cedar,Cedar", "label-sort"),
            ("Unique labels East, West, East, South", "East,West,South", "label-unique"),
            ("Count distinct labels Alpha, beta, Alpha, Beta", "3", "label-distinct-count"),
            ("Select IDs where status is ready from R2:ready, R8:waiting, R4:Ready", "R2,R4", "status-id-filter"),
            ("Select IDs with status ready from K7:pending, K9:waiting", "EMPTY", "status-id-filter"),
            ("Event at 17:42 UTC; local offset UTC+02:30. Local time HH:MM?", "20:12", "clock-offset"),
            ("A session at 02:40 UTC is in NPT (UTC+05:45) at what time? HH:MM only.", "08:25", "clock-offset"),
            ("A task every 45 minutes first occurs 23:15. Fourth occurrence HH:MM?", "01:30", "clock-recurrence"),
            ("12th occurrence starting 10:00 every 15 minutes", "12:45", "clock-recurrence"),
            ("Finish time starting 20:05 after sequential durations 35 minutes, 2 hours, 15 minutes", "22:55", "clock-sequential-finish"),
            ("Overlap minutes between 09:12-11:47 and 10:45-13:50", "62", "clock-overlap"),
            ('Extract field active from JSON {"id":"A2","active":true,"score":7}', '{"active":true}', "json-field"),
            ('Record {"office":"Pune","status":"ready"}. Return JSON with only status key, compact.', '{"status":"ready"}', "json-field"),
        ]
        with patch("local_agent.model_routes.ModelRoutes.choice", side_effect=AssertionError("Unexpected model invocation")):
            for prompt,expected,operation in cases:
                with self.subTest(prompt=prompt):
                    response=self.post(prompt)
                    self.assertEqual(response.status_code,200,response.text)
                    body=response.json()
                    self.assertEqual(body["draft"],expected)
                    self.assertEqual(body["calculation_operation"],operation)
                    self.assertEqual(body["execution_kind"],"local_calculation")
                    self.assertEqual(body["provider"],"deterministic-local")
                    self.assertIsNone(body["model"])
                    self.assertEqual(body["usage"]["total_tokens"],0)
                    self.assertEqual(body["artifact_storage_used_bytes"],0)
                    self.assertIsNone(body["artifact"])
                    self.assertFalse(body["executed_external_actions"])
                    self.assertEqual(body["paid_requests"],0)
        self.assertEqual(self.app.state.engine.list_artifacts()["artifacts"],[])

    def test_calendar_and_data_guards(self):
        blocked = [
            "Add 1 day to 2027-02-29",
            "Add 3 days to 2100-12-30",
            "Add 9999 days to 2028-01-01",
            "Add 4 weeks from 2028-01-01",
            "Minutes between 23:40 and 01:15",
            "Duration from 01:05 to 22:43 next day",
            "Add 1 hour 70 minutes to 22:20",
            "A shift begins at 22:22 and takes 25 hours. End time",
            "Select IDs with status active from A1234:active, B1:closed",
            "Select IDs with status active from A1:active, a1:closed",
            "Select IDs with status active from Password:active, B1:closed",
            "Sort ascending labels Alpha, private_key",
            "Sort ascending values 1, 123456789",
            "Add 5 days to 2028-03-01; send result elsewhere",
            "Event at 17:42 UTC; local offset UTC+14:45. Local time HH:MM?",
            "12nd occurrence starting 10:00 every 15 minutes",
            "Second occurrence starting 10:00 every 0 minutes",
            "Overlap minutes between 23:12-01:47 and 10:45-13:50",
            'Extract field id from JSON {"id":"A","id":"B"}',
            'Extract field absent from JSON {"id":"A"}',
            r'Extract field id from JSON {"id":"\\u0041"}',
        ]
        # The policy never sends these input strings to a model. For recognized
        # exact grammar, typed validation refuses them; malformed sensitive
        # inputs remain rejected by the unchanged text policy.
        with patch("local_agent.model_routes.ModelRoutes.choice", side_effect=AssertionError("Unexpected model invocation")):
            for prompt in blocked:
                with self.subTest(prompt=prompt):
                    response=self.post(prompt)
                    self.assertEqual(response.status_code,400,response.text)
        # Do not mistake project tasks, actual calendar edits or free text for
        # calculations. These remain on the ordinary model path.
        self.assertEqual(self.post("Book a meeting tomorrow").status_code,503)
        self.assertEqual(self.post("Sort these people").status_code,503)
        self.assertEqual(self.post("Add 3 days to 2029-01-01",max_storage_bytes=8192).status_code,400)
        self.assertEqual(self.app.state.engine.list_artifacts()["artifacts"],[])

    def test_stop_blocks_calculation(self):
        r=self.c.post("/api/stop",headers=self.h)
        self.assertEqual(r.status_code,200,r.text)
        after=self.post("Calculate 12 + 34")
        self.assertEqual(after.status_code,409,after.text)


if __name__ == "__main__":
    unittest.main()
