import base64
import importlib.util
import http.client
from urllib.parse import urlsplit
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent import browser_session as bs


@unittest.skipUnless(bs._chrome_path() and importlib.util.find_spec("playwright"),
                     "Optional browser runtime unavailable")
class RenderedSessionTests(unittest.TestCase):
    def test_actual_fixture_render_owner_lease_redirect_and_stop(self):
        with TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            client = TestClient(app)
            prefix = "/api/browser-lab/session"
            try:
                self.assertEqual(client.post(prefix + "/start", json={}).status_code, 401)
                client.headers["Authorization"] = "Bearer " + app.state.engine.token
                started = client.post(prefix + "/start", json={})
                self.assertEqual(started.status_code, 200, started.text[:400])
                initial = started.json()
                self.assertEqual(initial["heading"], "Owned synthetic browser")
                self.assertTrue(base64.b64decode(initial["screenshot_png_base64"]).startswith(b"\x89PNG\r\n\x1a\n"))
                self.assertFalse(initial["arbitrary_browser_takeover"])
                path = prefix + "/" + initial["session_id"]
                filled = client.post(path + "/action", json={"action":"fill","text":"Synthetic demo"})
                self.assertEqual(filled.status_code, 200, filled.text[:300])
                self.assertEqual(filled.json()["field_value"], "Synthetic demo")
                self.assertNotEqual(filled.json()["screenshot_png_base64"], initial["screenshot_png_base64"])
                self.assertEqual(client.post(path + "/action", json={"action":"fill","text":"password: example-secret"}).status_code,422)
                owner = client.post(path + "/takeover", json={})
                self.assertEqual(owner.status_code, 200, owner.text[:300])
                lease = owner.json()["lease_token"]
                self.assertTrue(owner.json()["owner_leased"])
                self.assertEqual(client.post(path + "/takeover",json={}).status_code,409)
                self.assertEqual(client.post(path + "/action", json={"action":"inspect"}).status_code,423)
                self.assertEqual(client.post(path + "/owner-action", json={"action":"click_demo","lease_token":"wrong"}).status_code,403)
                detail = client.post(path + "/owner-action",json={"action":"click_demo","lease_token":lease})
                self.assertEqual(detail.status_code,200,detail.text[:300])
                self.assertEqual(detail.json()["heading"],"Fixture detail")
                reset = client.post(path + "/owner-action",json={"action":"reset","lease_token":lease})
                self.assertEqual(reset.status_code,200)
                denied = client.post(path + "/owner-action",json={"action":"try_forbidden_redirect","lease_token":lease})
                self.assertEqual(denied.status_code,200,denied.text[:300])
                self.assertTrue(denied.json()["redirect_blocked"])
                self.assertEqual(denied.json()["heading"],"Owned synthetic browser")
                returned = client.post(path + "/return",json={"lease_token":lease})
                self.assertEqual(returned.status_code,200)
                self.assertFalse(returned.json()["owner_leased"])
                self.assertEqual(client.post(path + "/owner-action",json={"action":"inspect","lease_token":lease}).status_code,403)
                self.assertEqual(client.post(path + "/action",json={"action":"inspect"}).status_code,200)
                lease2 = client.post(path + "/takeover",json={}).json()["lease_token"]
                stop=client.post("/api/stop")
                if stop.status_code==503:
                    self.assertTrue(stop.json()["stopped"])
                    self.assertEqual(client.post("/api/resume").status_code,409)
                    import time
                    deadline=time.monotonic()+30
                    while client.get(prefix+"/status").json()["closing"] and time.monotonic()<deadline:time.sleep(.2)
                    stop=client.post("/api/stop")
                self.assertEqual(stop.status_code,200,stop.text)
                self.assertTrue(client.get(prefix+"/status").json()["closed"])
                self.assertEqual(client.post(path + "/owner-action",json={"action":"inspect","lease_token":lease2}).status_code,423)
                self.assertEqual(client.post("/api/resume").status_code,200)
                self.assertEqual(client.post(path + "/action",json={"action":"inspect"}).status_code,423)
            finally:
                bs.invalidate_sessions(app)
                with bs._LOCK:
                    session = bs._LIVE.get(app)
                if session:
                    session.thread.join(timeout=10)
                    self.assertFalse(session.thread.is_alive())

    def test_actual_expired_session_status_and_restart(self):
        import time
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder)); client=TestClient(app); prefix="/api/browser-lab/session"
            self.assertEqual(client.get(prefix+"/status").status_code,401)
            client.headers["Authorization"]="Bearer "+app.state.engine.token
            self.assertEqual(client.get(prefix+"/status").json()["state"],"none")
            started=client.post(prefix+"/start",json={});self.assertEqual(started.status_code,200,started.text[:200])
            ident=started.json()["session_id"];path=prefix+"/"+ident
            try:
                status=client.get(prefix+"/status").json();self.assertEqual(status["session_id"],ident);self.assertEqual(status["state"],"active")
                self.assertNotIn("screenshot_png_base64",status)
                with bs._LOCK:session=bs._LIVE[app];session.until=time.monotonic()-1
                self.assertEqual(client.post(path+"/action",json={"action":"inspect"}).status_code,423)
                deadline=time.monotonic()+30
                while time.monotonic()<deadline:
                    status=client.get(prefix+"/status").json()
                    if status["closed"]:break
                    time.sleep(.1)
                self.assertEqual(status["state"],"closed",status);self.assertFalse(session.thread.is_alive())
                self.assertTrue(client.delete(path).json()["closed"])
                restarted=client.post(prefix+"/start",json={});self.assertEqual(restarted.status_code,200,restarted.text[:200])
                self.assertNotEqual(restarted.json()["session_id"],ident)
                self.assertEqual(client.delete(path).status_code,404)
                stop=client.post("/api/stop")
                if stop.status_code==503:
                    self.assertEqual(client.post("/api/resume").status_code,409)
                    deadline=time.monotonic()+30
                    while client.get(prefix+"/status").json()["closing"] and time.monotonic()<deadline:time.sleep(.2)
                    stop=client.post("/api/stop")
                self.assertEqual(stop.status_code,200,stop.text)
                self.assertTrue(client.get(prefix+"/status").json()["closed"])
            finally:bs.invalidate_sessions(app)

    def test_actual_slow_cold_start_waits_for_real_snapshot_and_closes(self):
        # The hosted runner once needed nearly ten seconds just to print the
        # Chrome version. Inject a 16 s startup delay before real Chromium,
        # exceeding the former 15 s readiness budget without changing its
        # navigation/approval/cleanup assertions.
        import time
        from playwright.sync_api import BrowserType
        launch=BrowserType.launch
        observed=[]
        def delayed_launch(browser_type,*args,**kwargs):
            observed.append(kwargs["timeout"])
            time.sleep(16)
            return launch(browser_type,*args,**kwargs)
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder));client=TestClient(app)
            client.headers["Authorization"]="Bearer "+app.state.engine.token
            prefix="/api/browser-lab/session"
            try:
                begun=time.monotonic()
                with patch.object(BrowserType,"launch",delayed_launch):
                    result=client.post(prefix+"/start",json={})
                self.assertEqual(result.status_code,200,result.text[:250])
                self.assertGreaterEqual(time.monotonic()-begun,16)
                self.assertEqual(observed,[bs._LAUNCH_TIMEOUT_MS])
                info=result.json()
                self.assertTrue(base64.b64decode(info["screenshot_png_base64"]).startswith(b"\x89PNG\r\n\x1a\n"))
                path=prefix+"/"+info["session_id"]
                status=client.delete(path).json()
                deadline=time.monotonic()+30
                while status["closing"] and time.monotonic()<deadline:
                    status=client.delete(path).json()
                self.assertTrue(status["closed"],status)
                self.assertEqual(client.post(path+"/action",json={"action":"inspect"}).status_code,423)
            finally:bs.invalidate_sessions(app)

    def test_explicit_close_lifecycle(self):
        with TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            client = TestClient(app)
            client.headers["Authorization"] = "Bearer " + app.state.engine.token
            r = client.post("/api/browser-lab/session/start", json={})
            self.assertEqual(r.status_code,200,r.text[:100])
            path = "/api/browser-lab/session/" + r.json()["session_id"]
            try:
                result = client.delete(path)
                self.assertEqual(result.status_code,200)
                self.assertNotEqual(result.json()["closing"], result.json()["closed"])
                self.assertEqual(client.post(path + "/action",json={"action":"inspect"}).status_code,423)
                self.assertEqual(client.delete(path + "wrong").status_code,404)
                import time
                deadline = time.monotonic() + 20
                while result.json()["closing"] and time.monotonic() < deadline:
                    result = client.delete(path)
                    self.assertEqual(result.status_code,200)
                self.assertTrue(result.json()["closed"])
                self.assertFalse(result.json()["closing"])
                self.assertTrue(client.delete(path).json()["closed"])
            finally:
                bs.invalidate_sessions(app)
                with bs._LOCK:
                    session = bs._LIVE.get(app)
                if session:
                    session.thread.join(timeout=15)
                    self.assertFalse(session.thread.is_alive())


class SessionPolicyTests(unittest.TestCase):
    def test_unconfirmed_worker_has_no_closed_receipt_and_blocks_resume(self):
        # Fault-injection only: a terminated worker lacking disconnect evidence.
        from unittest.mock import Mock
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder));client=TestClient(app);client.headers["Authorization"]="Bearer "+app.state.engine.token
            worker=bs._Session(app);worker.thread=Mock();worker.thread.is_alive.return_value=False
            with bs._LOCK:bs._LIVE[app]=worker
            try:
                base="/api/browser-lab/session";status=client.get(base+"/status").json()
                self.assertEqual(status["state"],"cleanup_unconfirmed");self.assertFalse(status["closed"])
                self.assertFalse(client.delete(base+"/"+worker.id).json()["closed"])
                stop=client.post("/api/stop");self.assertEqual(stop.status_code,503);self.assertTrue(stop.json()["stopped"])
                self.assertEqual(client.post("/api/resume").status_code,409)
            finally:
                with bs._LOCK:bs._LIVE.pop(app,None)

    def test_proxy_denies_any_forwarding(self):
        with bs._deny_proxy() as (url, rejected):
            local = urlsplit(url)
            for method, target in (("GET", bs._FORBIDDEN), ("CONNECT", "forbidden.personal-agent.invalid:443")):
                conn = http.client.HTTPConnection(local.hostname, local.port, timeout=2)
                try:
                    conn.request(method, target)
                    self.assertEqual(conn.getresponse().status, 403)
                finally:
                    conn.close()
            self.assertEqual(len(rejected), 2)


    def test_missing_browser_and_extra_field_rejected(self):
        with TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            client = TestClient(app)
            client.headers["Authorization"] = "Bearer " + app.state.engine.token
            with patch.object(bs, "_chrome_path", return_value=None):
                self.assertEqual(client.post("/api/browser-lab/session/start",json={}).status_code,503)
                # Existing application validation returns generic 400.
                self.assertEqual(client.post("/api/browser-lab/session/start",json={"url":"https://example.com"}).status_code,400)
