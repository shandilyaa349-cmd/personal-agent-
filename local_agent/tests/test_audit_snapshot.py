
import tempfile,unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
class AuditSnapshotTests(unittest.TestCase):
    def test_actual_event_snapshot_tamper_restart_and_scope(self):
        with tempfile.TemporaryDirectory() as d,tempfile.TemporaryDirectory() as other:
            root=Path(d);app=create_app(root);h={"Authorization":"Bearer "+app.state.engine.token};c=TestClient(app)
            c.post("/api/task",json={"text":"note: Synthetic private event body"},headers=h).raise_for_status()
            self.assertEqual(c.get("/api/audit/snapshot").status_code,401)
            resp=c.get("/api/audit/snapshot",headers=h);resp.raise_for_status();record=resp.json()
            self.assertNotIn("Synthetic private event body",resp.text);self.assertNotIn(app.state.engine.token,resp.text)
            self.assertGreater(record["snapshot"]["event_count"],0)
            self.assertTrue(c.post("/api/audit/verify",json=record,headers=h).json()["valid"])
            fresh=TestClient(create_app(root));self.assertTrue(fresh.post("/api/audit/verify",json=record,headers=h).json()["valid"])
            other_app=create_app(Path(other));self.assertFalse(TestClient(other_app).post("/api/audit/verify",json=record,headers={"Authorization":"Bearer "+other_app.state.engine.token}).json()["valid"])
            record["snapshot"]["events"][0]["kind"]="tampered"
            self.assertFalse(c.post("/api/audit/verify",json=record,headers=h).json()["valid"])
