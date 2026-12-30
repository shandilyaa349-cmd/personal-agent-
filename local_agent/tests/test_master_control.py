import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app


class MasterStopTests(unittest.TestCase):
    def test_failed_cleanup_stays_stopped_until_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp))
            client=TestClient(app)
            auth={"Authorization":"Bearer "+app.state.engine.token}
            with patch.object(app.state.connector_access,"invalidate",side_effect=RuntimeError("synthetic cleanup error")):
                response=client.post("/api/stop",headers=auth)
                self.assertEqual(response.status_code,503)
                self.assertTrue(client.get("/api/health").json()["stopped"])
                self.assertEqual(client.post("/api/resume",headers=auth).status_code,409)
                self.assertNotIn("synthetic cleanup error",response.text)
            self.assertEqual(client.post("/api/stop",headers=auth).status_code,200)
            self.assertEqual(client.post("/api/resume",headers=auth).status_code,200)
            self.assertFalse(client.get("/api/health").json()["stopped"])

    def test_resume_waits_for_pending_stop_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp))
            client=TestClient(app)
            auth={"Authorization":"Bearer "+app.state.engine.token}
            entered=threading.Event();release=threading.Event();results=[]
            def cleanup():
                entered.set()
                if not release.wait(5):raise RuntimeError("fixture timeout")
            def stop():results.append(("stop",client.post("/api/stop",headers=auth).status_code))
            def resume():results.append(("resume",client.post("/api/resume",headers=auth).status_code))
            with patch.object(app.state.connector_access,"invalidate",side_effect=cleanup):
                t=threading.Thread(target=stop);t.start()
                self.assertTrue(entered.wait(5))
                r=threading.Thread(target=resume);r.start()
                try:
                    time.sleep(.15)
                    self.assertTrue(r.is_alive())
                    self.assertTrue(client.get("/api/health").json()["stopped"])
                finally:release.set(); t.join(6);r.join(6)
                self.assertFalse(t.is_alive());self.assertFalse(r.is_alive())
            self.assertCountEqual(results,[("stop",200),("resume",200)])
