"""Real Chromium journey against immutable owned fixtures only."""
import base64
import hashlib
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import browser_session as bs
from local_agent.browser_fixture_policy import ApprovalGate,DOWNLOAD_BYTES,DOWNLOAD_SHA,DOWNLOAD_NAME,exact_form_body

class ApprovalPolicyTests(unittest.TestCase):
    def test_bound_approval_token_and_replay(self):
        gate=ApprovalGate();preview=gate.preview("form","tab-a","Synthetic value")
        token=preview["approval_token"]
        self.assertFalse(preview["executed"])
        for action,tab,field in [("form","tab-b","Synthetic value"),("form","tab-a","Changed"),("download","tab-a",None)]:
            with self.assertRaises(ValueError):gate.consume(token,action,tab,field)
        self.assertEqual(gate.consume(token,"form","tab-a","Synthetic value").field,"Synthetic value")
        with self.assertRaises(ValueError):gate.consume(token,"form","tab-a","Synthetic value")
    def test_expiry_invalidation_and_exact_body(self):
        gate=ApprovalGate()
        with patch("local_agent.browser_fixture_policy.time.monotonic",return_value=10):
            preview=gate.preview("download","tab-a")
        with patch("local_agent.browser_fixture_policy.time.monotonic",return_value=101):
            with self.assertRaises(ValueError):gate.consume(preview["approval_token"],"download","tab-a")
        self.assertTrue(exact_form_body("text=Synthetic+value","Synthetic value"))
        self.assertFalse(exact_form_body("text=Synthetic+value&other=x","Synthetic value"))
        self.assertFalse(exact_form_body("text=Changed","Synthetic value"))

@unittest.skipUnless(bs._chrome_path() and importlib.util.find_spec("playwright"),"Optional browser runtime unavailable")
class NativeJourneyTests(unittest.TestCase):
    def test_actual_tabs_approval_form_download_and_stop(self):
        with tempfile.TemporaryDirectory() as data:
            app=create_app(Path(data));client=TestClient(app);prefix="/api/browser-lab/session"
            self.assertEqual(client.post(prefix+"/start",json={}).status_code,401)
            client.headers["Authorization"]="Bearer "+app.state.engine.token
            started=client.post(prefix+"/start",json={});self.assertEqual(started.status_code,200,started.text[:200])
            initial=started.json();path=prefix+"/"+initial["session_id"]
            def action(kind,**extra):
                response=client.post(path+"/action",json={"action":kind,**extra})
                self.assertEqual(response.status_code,200,response.text[:300]);return response.json()
            try:
                first=initial["active_tab_id"];self.assertEqual(len(initial["tabs"]),1)
                action("fill",text="Synthetic form value")
                self.assertEqual(action("select_choice",text="beta")["choice_value"],"beta")
                self.assertEqual(client.post(path+"/action",json={"action":"select_choice","text":"outside"}).status_code,422)
                before=action("inspect")["scroll_y"];scrolled=action("scroll_down")["scroll_y"];self.assertGreater(scrolled,before)
                self.assertLess(action("scroll_up")["scroll_y"],scrolled)
                two=action("new_tab");second=two["active_tab_id"];self.assertNotEqual(first,second);self.assertEqual(len(two["tabs"]),2)
                self.assertEqual(action("click_demo")["heading"],"Fixture detail")
                self.assertEqual(action("back")["heading"],"Owned synthetic browser")
                first_view=action("switch_tab",tab_id=first)
                self.assertEqual(first_view["field_value"],"Synthetic form value")
                self.assertEqual(first_view["choice_value"],"beta")
                preview=action("preview_form")["approval"];self.assertFalse(preview["executed"])
                self.assertEqual(preview["synthetic_value"],"Synthetic form value")
                action("switch_tab",tab_id=second)
                response=client.post(path+"/action",json={"action":"approve_form","approval_token":preview["approval_token"]})
                self.assertEqual(response.status_code,403)
                action("switch_tab",tab_id=first)
                preview=action("preview_form")["approval"]
                receipt=action("approve_form",approval_token=preview["approval_token"])
                self.assertEqual(receipt["heading"],"Fixture receipt")
                self.assertEqual(len(receipt["form_receipt"]),32)
                self.assertEqual(client.post(path+"/action",json={"action":"approve_form","approval_token":preview["approval_token"]}).status_code,409)
                action("reset")
                dl=action("preview_download")["approval"];self.assertEqual(dl["filename"],DOWNLOAD_NAME)
                file=action("approve_download",approval_token=dl["approval_token"])["verified_download"]
                self.assertEqual(file["filename"],DOWNLOAD_NAME)
                self.assertEqual(file["sha256"],DOWNLOAD_SHA)
                self.assertEqual(base64.b64decode(file["content_base64"]),DOWNLOAD_BYTES)
                self.assertEqual(hashlib.sha256(base64.b64decode(file["content_base64"])).hexdigest(),DOWNLOAD_SHA)
                self.assertEqual(client.post(path+"/action",json={"action":"approve_download","approval_token":dl["approval_token"]}).status_code,403)
                # Owner lease changes invalidate outstanding approvals; automation cannot use owner approvals.
                old=action("preview_download")["approval"]
                owner=client.post(path+"/takeover",json={}).json();lease=owner["lease_token"]
                self.assertEqual(client.post(path+"/action",json={"action":"scroll_down"}).status_code,423)
                owner_select=client.post(path+"/owner-action",json={"action":"select_choice","text":"alpha","lease_token":lease})
                self.assertEqual(owner_select.status_code,200);self.assertEqual(owner_select.json()["choice_value"],"alpha")
                self.assertEqual(client.post(path+"/owner-action",json={"action":"approve_download","approval_token":old["approval_token"],"lease_token":lease}).status_code,403)
                owned=client.post(path+"/owner-action",json={"action":"preview_download","lease_token":lease}).json()["approval"]
                self.assertEqual(client.post(path+"/action",json={"action":"approve_download","approval_token":owned["approval_token"]}).status_code,423)
                client.post(path+"/return",json={"lease_token":lease})
                self.assertEqual(client.post(path+"/action",json={"action":"approve_download","approval_token":owned["approval_token"]}).status_code,403)
                third=action("new_tab")["active_tab_id"]
                self.assertEqual(client.post(path+"/action",json={"action":"new_tab"}).status_code,409)
                action("close_tab",tab_id=third);action("switch_tab",tab_id=first)
                self.assertEqual(action("close_tab",tab_id=second)["tabs"][0]["id"],first)
                self.assertEqual(client.post(path+"/action",json={"action":"close_tab","tab_id":first}).status_code,409)
                self.assertTrue(action("try_forbidden_redirect")["redirect_blocked"])
                preview=action("preview_download")["approval"]
                stop=client.post("/api/stop")
                if stop.status_code==503:
                    self.assertEqual(client.post("/api/resume").status_code,409)
                    with bs._LOCK:session=bs._LIVE.get(app)
                    session.thread.join(timeout=30)
                    self.assertTrue(session.lifecycle()["closed"])
                    stop=client.post("/api/stop")
                self.assertEqual(stop.status_code,200,stop.text)
                self.assertEqual(client.post("/api/resume").status_code,200)
                self.assertEqual(client.post(path+"/action",json={"action":"approve_download","approval_token":preview["approval_token"]}).status_code,423)
            finally:
                with bs._LOCK:session=bs._LIVE.get(app)
                if session:
                    session.stop.set();session.thread.join(timeout=30)
                    self.assertTrue(session.lifecycle()["closed"],session.lifecycle())
                bs.invalidate_sessions(app)

if __name__=="__main__":unittest.main()
