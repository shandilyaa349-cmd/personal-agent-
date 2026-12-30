from pathlib import Path
import tempfile
import unittest
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.resource_report import collect_resources, measure_workspace, process_usage
import time


class ResourceTests(unittest.TestCase):
    def test_real_runtime_and_aggregate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "fixture.txt").write_bytes(b"abcde")
            data = collect_resources(root)
            self.assertEqual(data["workspace"]["bytes_counted"], 5)
            self.assertEqual(data["workspace"]["regular_files_counted"], 1)
            self.assertTrue(data["workspace"]["complete"])
            self.assertTrue(data["sampled_at_utc"].endswith("+00:00"))
            self.assertNotIn("fixture", str(data))
            self.assertIsNone(data["enforced_quota"])
            for name in ("total_bytes","used_bytes","free_bytes"):
                self.assertGreaterEqual(data["workspace_volume"][name],0)

    def test_bounded_scan_does_not_follow_link(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as outside:
            root = Path(tmp)
            (Path(outside)/"secret.txt").write_bytes(b"X"*30000)
            (root/"one").write_bytes(b"123")
            try:
                (root/"linked").symlink_to(outside,target_is_directory=True)
            except (OSError,NotImplementedError):
                self.skipTest("Symbolic link privilege unavailable")
            result=measure_workspace(root)
            self.assertEqual(result["bytes_counted"],3)
            self.assertFalse(result["complete"])
            self.assertEqual(result["skipped_or_unsafe_entries"],1)

    def test_entry_limit_reports_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for i in range(5):(root/f"f{i}").write_bytes(b"x")
            result=measure_workspace(root,limit=2)
            self.assertEqual(result["entries_inspected"],2)
            self.assertFalse(result["complete"])
            self.assertLessEqual(result["bytes_counted"],2)

    def test_real_process_and_managed_model_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            first=process_usage()
            time.sleep(.08)
            second=process_usage()
            self.assertGreaterEqual(second["uptime_seconds"],first["uptime_seconds"])
            self.assertGreater(second["uptime_seconds"],.1)
            self.assertNotEqual(second["uptime_source"],"unavailable")
            self.assertGreaterEqual(second["cpu_seconds"],first["cpu_seconds"])
            self.assertGreaterEqual(second["cpu_percent_interval_one_core"],0)
            self.assertGreater(second["peak_rss_bytes"],0)
            cache=root/"models";cache.mkdir()
            (cache/"qwen2.5-0.5b-instruct-q4_k_m.gguf").write_bytes(b"synthetic")
            report=collect_resources(root)
            self.assertEqual(report["model_cache"]["known_model_bytes"],9)
            self.assertNotIn(str(root),str(report))
    def test_owner_only_actual_app(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp))
            client=TestClient(app)
            self.assertEqual(client.get("/api/resources").status_code,401)
            result=client.get("/api/resources",headers={"Authorization":"Bearer "+app.state.engine.token})
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.headers["cache-control"],"no-store")
            self.assertEqual(result.json()["runtime"]["os"],__import__("platform").system())
            self.assertNotIn(app.state.engine.token,result.text)
            self.assertIn(result.json()["policy"]["worker_limit"],(1,2))
            self.assertEqual(result.json()["workers"]["specialist_limit"],result.json()["policy"]["worker_limit"])
            self.assertEqual(result.json()["workers"]["specialist_running"],0)
