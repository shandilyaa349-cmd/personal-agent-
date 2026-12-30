import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent import desktop_editor as editor


class FakeWindow:
    writes=[]
    takeover=False
    def __init__(self,editor_id,on_takeover,on_close):
        self.closed=False
        self.on_takeover=on_takeover
    def proof(self):
        return {"platform":"win32","process_id":1,"ui_thread_id":1,"windows_session_id":1,
                "window_handle":"synthetic","control_handle":"synthetic","native_visible":True,
                "active_input_desktop":True,"target":"app_owned_edit_control"}
    def write_verified(self,text):
        self.writes.append(text)
        return self.proof()
    def pump(self):
        if self.takeover:
            self.takeover=False
            self.on_takeover()
    def take_over(self):
        pass
    def close(self):
        self.closed=True


class EditorRoutes(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        FakeWindow.writes=[]
        FakeWindow.takeover=False
        self.mock=patch.object(editor,"NativeOwnedWindow",FakeWindow)
        self.mock.start();self.addCleanup(self.mock.stop)
        # Do not fake sys.platform globally (other app platform checks need reality).
        self.platform=patch.object(editor,"sys",type("Platform",(),{"platform":"win32"})())
        self.platform.start();self.addCleanup(self.platform.stop)
        self.app=create_app(Path(self.temp.name))
        self.client=TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(lambda:self.client.__exit__(None,None,None))
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}

    def preview(self,text="Synthetic editor sample"):
        r=self.client.post("/api/desktop-editor/preview",headers=self.h,json={"text":text})
        self.assertEqual(r.status_code,200,r.text)
        p=r.json()
        self.assertEqual(p["state"],"preview")
        self.assertFalse(p["executed"])
        return p

    def approve(self,p,**changes):
        q={"editor_id":p["editor_id"],"text":p["text"],"approval_token":p["approval_token"]}
        return self.client.post("/api/desktop-editor/approve",headers=self.h,json={**q,**changes})

    def status(self):
        return self.client.get("/api/desktop-editor/status",headers=self.h).json()["active"]

    def test_required_auth_and_no_unknown_fields(self):
        self.assertEqual(self.client.post("/api/desktop-editor/preview",json={"text":"Fixture"}).status_code,401)
        self.assertEqual(self.client.post("/api/desktop-editor/preview",headers=self.h,json={"text":"Fixture","hwnd":123}).status_code,400)
        for value in ["password 1234","leading ","two\nlines",""]:
            self.assertIn(self.client.post("/api/desktop-editor/preview",headers=self.h,json={"text":value}).status_code,(400,422))
        self.assertEqual(FakeWindow.writes,[])

    def test_exact_scope_and_one_use(self):
        p=self.preview()
        self.assertEqual(FakeWindow.writes,[])
        self.assertEqual(self.approve(p,text="wrong").status_code,403)
        self.assertEqual(self.approve(p,approval_token="invalid").status_code,403)
        self.assertEqual(self.approve(p,approval_token="bad\u2603").status_code,403)
        self.assertEqual(self.approve(p,editor_id="0"*32).status_code,404)
        self.assertEqual(FakeWindow.writes,[])
        r=self.approve(p)
        self.assertEqual(r.status_code,200,r.text)
        self.assertTrue(r.json()["receipt"]["exact_readback"])
        self.assertEqual(FakeWindow.writes,[p["text"]])
        self.assertIn(self.approve(p).status_code,(403,423))
        self.assertEqual(FakeWindow.writes,[p["text"]])

    def test_stop_closes_and_revokes_approval_after_resume(self):
        p=self.preview()
        self.assertEqual(self.client.post("/api/stop",headers=self.h).status_code,200)
        self.assertFalse(self.status()["window_open"])
        self.assertEqual(self.approve(p).status_code,423)
        self.assertEqual(self.client.post("/api/resume",headers=self.h).status_code,200)
        self.assertIn(self.approve(p).status_code,(403,423))
        self.assertEqual(FakeWindow.writes,[])

    def test_native_manual_takeover_revokes_input(self):
        p=self.preview()
        FakeWindow.takeover=True
        until=time.monotonic()+3
        while time.monotonic()<until and self.status()["state"]!="taken_over":
            time.sleep(.05)
        self.assertEqual(self.status()["state"],"taken_over")
        self.assertFalse(self.status()["agent_input_enabled"])
        self.assertEqual(self.approve(p).status_code,403)
        self.assertEqual(FakeWindow.writes,[])

    def test_expiry_and_close(self):
        with patch.object(editor,"PREVIEW_TTL",.2):
            p=self.preview()
            time.sleep(.5)
            self.assertIn(self.approve(p).status_code,(403,423))
            self.assertEqual(FakeWindow.writes,[])
        p=self.preview()
        r=self.client.post("/api/desktop-editor/close",headers=self.h,json={"editor_id":p["editor_id"]})
        self.assertEqual(r.status_code,200)
        self.assertFalse(r.json()["window_open"])
        self.assertIn(self.approve(p).status_code,(403,423))

    def test_concurrent_window_denied(self):
        self.preview()
        self.assertEqual(self.client.post("/api/desktop-editor/preview",headers=self.h,json={"text":"Second fixture"}).status_code,409)


if __name__=="__main__":
    unittest.main()
