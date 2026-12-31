import base64
import hashlib
import os
import sys
import unittest
from threading import Event
import time
from unittest.mock import Mock
from fastapi import HTTPException
from local_agent.computer_fixture import Session, Execute, _digest
from local_agent.native_computer import NativeComputerWindow
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from local_agent.app import create_app


class ComputerFixturePolicy(unittest.TestCase):
    def test_dedicated_manual_race_typed_reply_retains_child_and_revokes_once(self):
        from queue import Queue
        from local_agent.native_computer import ManualTakeover
        from local_agent.scratch_application import ScratchApplication
        child=ScratchApplication.__new__(ScratchApplication)
        child.proc=Mock(pid=900)
        child.proc.poll.return_value=None
        child._replies=Queue()
        child._pin=None
        child._manual=False
        child._on_takeover=Mock()
        proof={"process_id":900,"ui_thread_id":901,"windows_session_id":1,
               "window_handle":"0x100","control_handle":"0x101","active_input_desktop":True,"native_visible":True}
        envelope={"proof":proof,"manual_takeover":True}
        for _ in range(2):
            child._replies.put(envelope)
            with self.assertRaises(ManualTakeover):child._receive()
            self.assertTrue(child._manual)
            self.assertIsNone(child.proc.poll())
        child._on_takeover.assert_called_once_with()
        child.proc.terminate.assert_not_called()

    def test_state_fingerprint_mismatch_consumes_approval_without_acting(self):
        session=Session.__new__(Session)
        session.stop,session.done=Event(),Event()
        session.stopped=lambda:False
        session.until=time.monotonic()+30
        session.lease=None
        native=Mock()
        native.state.return_value={"checked":True}
        session.plan=("exact","click","checkbox",None,_digest({"checked":False}),"before",time.monotonic()+30)
        with self.assertRaises(HTTPException) as failure:
            session._dispatch(native,"execute",Execute(approval_token="exact"))
        self.assertEqual(failure.exception.status_code,409)
        native.act.assert_not_called()
        self.assertIsNone(session.plan)


    def test_unconfirmed_cleanup_and_superseded_approval_fail_closed(self):
        from local_agent.computer_fixture import Manager
        from unittest.mock import Mock
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder));c=TestClient(app);c.headers["Authorization"]="Bearer "+app.state.engine.token
            base="/api/computer-fixture"
            old=c.post(base+"/launch/preview",json={"application_id":"owned_scratch_note"}).json()["approval_token"]
            c.post(base+"/workflow/preview",json={"prompt":"Create reviewed scratch note: Local fixture"})
            self.assertEqual(c.post(base+"/launch/approve",json={"application_id":"owned_scratch_note","approval_token":old}).status_code,403)
            manager=Manager(app.state.engine);session=Session.__new__(Session);session.id="synthetic-unconfirmed"
            session.done=Event();session.done.set();session.stop=Event();session.thread=Mock();session.thread.is_alive.return_value=False;session.shutdown_verified=False;manager.current=session
            self.assertEqual(manager.lifecycle()["state"],"cleanup_unconfirmed")
            closed=manager.close(session.id);self.assertFalse(closed["closed"]);self.assertFalse(closed["closing"])
            with self.assertRaises(RuntimeError):manager.stop()

    def test_requires_auth_and_declared_scope(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            c=TestClient(app)
            self.assertEqual(c.post("/api/computer-fixture/start",json={}).status_code,401)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            self.assertEqual(c.post("/api/computer-fixture/start",json={"hwnd":1}).status_code,400)
            self.assertEqual(c.post("/api/computer-fixture/start",json={"app":"notepad.exe"}).status_code,400)
            self.assertEqual(c.post("/api/computer-fixture/no/observe",json={}).status_code,404)


@unittest.skipUnless(sys.platform=="win32" and os.getenv("PERSONAL_AGENT_NATIVE_COMPUTER_LIVE")=="1",
                     "Opt-in interactive Windows native fixture test")
class ActualNativeComputer(unittest.TestCase):
    def test_owned_window_external_close_status_restart_and_replay(self):
        # Send WM_CLOSE to the exact HWND proved by this test's owned fixture;
        # no desktop enumeration or unrelated window access.
        import ctypes
        from ctypes import wintypes as W
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder));base="/api/computer-fixture"
            with TestClient(app) as c:
                self.assertEqual(c.get(base+"/status").status_code,401)
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                self.assertEqual(c.get(base+"/status").json()["state"],"none")
                started=c.post(base+"/start",json={});self.assertEqual(started.status_code,200,started.text[:200]);obs=started.json();ident=obs["session_id"];path=base+"/"+ident
                status=c.get(base+"/status").json();self.assertEqual(status["state"],"active");self.assertNotIn("text",status)
                plan=c.post(path+"/plan",json={"observation_nonce":obs["observation_nonce"],"action":"click","target":"checkbox"}).json()
                self.assertEqual(obs["proof"]["process_id"],os.getpid())
                u=ctypes.WinDLL("user32",use_last_error=True);u.IsWindow.argtypes=[W.HWND];u.IsWindow.restype=W.BOOL
                u.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM];u.PostMessageW.restype=W.BOOL
                hwnd=int(obs["proof"]["window_handle"],16);self.assertTrue(u.IsWindow(hwnd));self.assertTrue(u.PostMessageW(hwnd,0x0010,0,0))
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    status=c.get(base+"/status").json()
                    if status["closed"]:break
                    time.sleep(.1)
                self.assertTrue(status["closed"],status);self.assertFalse(u.IsWindow(hwnd));self.assertEqual(c.post(path+"/execute",json={"approval_token":plan["approval_token"]}).status_code,423)
                self.assertTrue(c.delete(path).json()["closed"])
                restarted=c.post(base+"/start",json={});self.assertEqual(restarted.status_code,200,restarted.text[:200]);self.assertNotEqual(restarted.json()["session_id"],ident)
                self.assertEqual(c.delete(path).status_code,404);self.assertEqual(c.post("/api/stop").status_code,200);self.assertTrue(c.get(base+"/status").json()["closed"])

    def test_one_prompt_owned_workflow(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            with TestClient(app) as c:
                base="/api/computer-fixture/workflow"
                prompt={"prompt":"Create reviewed scratch note: Synthetic workflow note"}
                self.assertEqual(c.post(base+"/preview",json=prompt).status_code,401)
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                self.assertEqual(c.post(base+"/preview",json={"prompt":"Open personal browser and read passwords"}).status_code,422)
                preview=c.post(base+"/preview",json=prompt)
                self.assertEqual(preview.status_code,200,preview.text[:400])
                data=preview.json()
                self.assertFalse(data["executed"])
                self.assertFalse((Path(folder)/"workspace"/"scratch-note.txt").exists())
                approved=c.post(base+"/approve",json={"approval_token":data["approval_token"]})
                self.assertEqual(approved.status_code,200,approved.text[:400])
                result=approved.json()
                self.assertEqual(result["workflow_status"],"completed",str(result.get("workflow_reason")))
                self.assertEqual([r["action"] for r in result["receipts"]],["click","type","export"])
                self.assertTrue(all(r["verified_readback"] for r in result["receipts"]))
                self.assertEqual((Path(folder)/"workspace"/"scratch-note.txt").read_text(),"Synthetic workflow note")
                self.assertEqual(c.post(base+"/approve",json={"approval_token":data["approval_token"]}).status_code,403)
                self.assertTrue(c.delete("/api/computer-fixture/"+result["session_id"]).json()["closed"])
                token=c.post(base+"/preview",json=prompt).json()["approval_token"]
                c.post("/api/stop")
                self.assertEqual(c.post(base+"/approve",json={"approval_token":token}).status_code,423)
                c.post("/api/resume")
                self.assertEqual(c.post(base+"/approve",json={"approval_token":token}).status_code,403)

    def test_actual_native_manual_button_exclusive_lease_and_screenshot_evidence(self):
        # Only the exact dedicated process and its HWND proof are inspected.
        # This is a synthetic test of the real native button callback, not a
        # claim that a human used their physical mouse or keyboard.
        import ctypes,json
        from ctypes import wintypes as W
        from local_agent.native_editor import TAKEOVER_ID
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder));base="/api/computer-fixture"
            with TestClient(app) as c:
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                body={"application_id":"owned_scratch_note"}
                preview=c.post(base+"/launch/preview",json=body)
                self.assertEqual(preview.status_code,200)
                opened=c.post(base+"/launch/approve",json={**body,"approval_token":preview.json()["approval_token"]})
                self.assertEqual(opened.status_code,200,opened.text[:220])
                initial=opened.json();path=base+"/"+initial["session_id"]
                proof=initial["proof"];self.assertTrue(initial["dedicated_process"]);self.assertNotEqual(proof["process_id"],os.getpid())
                u=ctypes.WinDLL("user32",use_last_error=True)
                def bind(name,result,*args):
                    fn=getattr(u,name);fn.restype=result;fn.argtypes=args;return fn
                hwnd=int(proof["window_handle"],16);edit=int(proof["control_handle"],16)
                child=bind("GetDlgItem",W.HWND,W.HWND,ctypes.c_int)(hwnd,TAKEOVER_ID)
                thread=bind("GetWindowThreadProcessId",W.DWORD,W.HWND,ctypes.POINTER(W.DWORD))
                is_child=bind("IsChild",W.BOOL,W.HWND,W.HWND)
                post=bind("PostMessageW",W.BOOL,W.HWND,W.UINT,W.WPARAM,W.LPARAM)
                style=bind("GetWindowLongW",ctypes.c_long,W.HWND,ctypes.c_int)
                for handle in (hwnd,edit,child):
                    pid=W.DWORD()
                    self.assertEqual(thread(handle,ctypes.byref(pid)),proof["ui_thread_id"])
                    self.assertEqual(pid.value,proof["process_id"])
                self.assertTrue(is_child(hwnd,edit) and is_child(hwnd,child))
                evidence_dir=os.getenv("PERSONAL_AGENT_NATIVE_EVIDENCE_DIR")
                records=[]
                def record(name,obs):
                    png=base64.b64decode(obs["screenshot_png_base64"],validate=True)
                    self.assertEqual(hashlib.sha256(png).hexdigest(),obs["screenshot_sha256"])
                    self.assertEqual({v["accessibility"]["provider"] for v in obs["control_tree"]},{"windows_msaa"})
                    records.append({"label":name,"screenshot_sha256":obs["screenshot_sha256"],"tree":obs["control_tree"],"proof":obs["proof"],"receipt":obs.get("receipt")})
                    if evidence_dir:
                        (Path(evidence_dir)/(name+".png")).write_bytes(png)
                record("initial",initial)
                def act(obs,action,target,**fields):
                    p=c.post(path+"/plan",json={"observation_nonce":obs["observation_nonce"],"action":action,"target":target,**fields})
                    self.assertEqual(p.status_code,200,p.text[:200])
                    d=c.post(path+"/execute",json={"approval_token":p.json()["approval_token"]})
                    self.assertEqual(d.status_code,200,d.text[:200])
                    return d.json()
                clicked=act(initial,"click","checkbox")
                self.assertTrue(clicked["checked"])
                self.assertTrue(clicked["control_tree"][1]["accessibility"]["state_bits"]&0x10)
                self.assertEqual(clicked["receipt"]["input_transport"],"win32_owned_BM_CLICK")
                record("clicked",clicked)
                sample="Synthetic Windows keyboard नमस्ते"
                typed=act(clicked,"type","editor",text=sample)
                self.assertEqual(typed["text"].splitlines()[0],sample)
                self.assertEqual(typed["receipt"]["input_transport"],"win32_owned_WM_CHAR")
                self.assertTrue(typed["control_tree"][0]["accessibility"]["state_bits"]&0x40)
                record("typed",typed)
                scrolled=act(typed,"scroll","editor",lines=3)
                self.assertGreater(scrolled["first_visible_line"],typed["first_visible_line"])
                record("scrolled",scrolled)
                pending=c.post(path+"/plan",json={"observation_nonce":scrolled["observation_nonce"],"action":"click","target":"checkbox"}).json()
                # BM_CLICK is queued to the verified owned takeover button.
                self.assertTrue(post(child,0x00F5,0,0))
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    denied=c.post(path+"/observe",json={})
                    if denied.status_code==423:break
                    time.sleep(.08)
                else:self.fail("Owned native manual button did not revoke agent observation")
                self.assertFalse(style(edit,-16)&0x800)
                self.assertNotIn("screenshot_png_base64",denied.text)
                self.assertEqual(c.post(path+"/execute",json={"approval_token":pending["approval_token"]}).status_code,423)
                # The fixture is writable exclusively in its manual lease;
                # put a synthetic text marker only in its exact own edit.
                current=bind("IsWindow",W.BOOL,W.HWND)
                self.assertTrue(current(edit),"Exact owned edit closed while manual lease active")
                # A bounded synchronous native control message proves the exact
                # disposable editor can change during lease without global input.
                result=ctypes.c_size_t()
                send=bind("SendMessageTimeoutW",W.LPARAM,W.HWND,W.UINT,W.WPARAM,W.LPARAM,W.UINT,W.UINT,ctypes.POINTER(ctypes.c_size_t))
                marker=ctypes.create_unicode_buffer("Synthetic manual fixture marker")
                ctypes.set_last_error(0)
                self.assertTrue(send(edit,0x000c,0,ctypes.addressof(marker),2,1500,ctypes.byref(result)),f"Manual edit native message failed: {ctypes.get_last_error()}")
                self.assertTrue(result.value)
                owner=c.post(path+"/takeover",json={})
                self.assertEqual(owner.status_code,200)
                lease=owner.json()
                self.assertFalse(lease["agent_observation_enabled"])
                self.assertFalse(lease["agent_input_enabled"])
                self.assertNotIn("screenshot_png_base64",lease)
                self.assertNotIn("text",lease)
                returned=c.post(path+"/return",json={"lease_token":lease["lease_token"],"confirm_reset":True})
                self.assertEqual(returned.status_code,200,returned.text[:210])
                observed=returned.json();self.assertTrue(observed["text"].startswith("Owned fixture sample"))
                self.assertFalse(observed["checked"])
                self.assertTrue(style(edit,-16)&0x800)
                self.assertEqual(c.post(path+"/execute",json={"approval_token":pending["approval_token"]}).status_code,403)
                record("returned",observed)
                self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertTrue(c.get(base+"/status").json()["closed"])
                self.assertFalse(bind("IsWindow",W.BOOL,W.HWND)(hwnd))
                if evidence_dir:
                    (Path(evidence_dir)/"native-control-receipts.json").write_text(json.dumps({"status":"PASS","actual_os_provider":"windows_msaa","native_manual_button":True,"synthetic_manual_input":True,"human_physical_input":False,"scope":"exact owned dedicated fixture; no global keyboard/pointer or foreign HWND","records":records,"stop_destroyed_window":True},ensure_ascii=False,indent=2),encoding="utf8")

    def test_actual_wrong_owned_control_rejected(self):
        window=NativeComputerWindow("qa",lambda:None,lambda:None)
        original=window.checkbox
        try:
            window.checkbox=window.edit  # wrong class and child ID, still app-owned
            with self.assertRaises(OSError):
                window.act("click",None)
        finally:
            window.checkbox=original
            window.close()

    def test_observe_plan_execute_verify_takeover_stop(self):
        with TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            with TestClient(app) as c:
                c.headers["Authorization"]="Bearer "+app.state.engine.token
                start=c.post("/api/computer-fixture/start",json={})
                self.assertEqual(start.status_code,200,start.text[:200])
                initial=start.json()
                path="/api/computer-fixture/"+initial["session_id"]
                def assert_observation(obs):
                    png=base64.b64decode(obs["screenshot_png_base64"])
                    self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
                    self.assertEqual(hashlib.sha256(png).hexdigest(),obs["screenshot_sha256"])
                    self.assertTrue(obs["proof"]["native_visible"])
                    self.assertTrue(obs["proof"]["active_input_desktop"])
                    self.assertEqual(obs["proof"]["process_id"],os.getpid())
                    self.assertEqual({v["id"] for v in obs["control_tree"]},{"editor","checkbox"})
                    self.assertEqual({v["accessibility"]["role_id"] for v in obs["control_tree"]},{42,44})
                    self.assertFalse(obs["general_desktop_control"])
                assert_observation(initial)
                def plan(obs,action,target,**value):
                    r=c.post(path+"/plan",json={"observation_nonce":obs["observation_nonce"],
                                               "action":action,"target":target,**value})
                    self.assertEqual(r.status_code,200,r.text[:200])
                    self.assertFalse(r.json()["executed"])
                    return r.json()
                def execute(p):
                    r=c.post(path+"/execute",json={"approval_token":p["approval_token"]})
                    self.assertEqual(r.status_code,200,r.text[:200])
                    v=r.json()
                    assert_observation(v)
                    self.assertTrue(v["receipt"]["verified_readback"])
                    self.assertEqual(v["receipt"]["before_sha256"],p["before_sha256"])
                    return v
                pending=plan(initial,"click","checkbox")
                newer=c.post(path+"/observe",json={}).json()
                self.assertEqual(c.post(path+"/execute",json={"approval_token":pending["approval_token"]}).status_code,403)
                self.assertEqual(c.post(path+"/plan",json={"observation_nonce":initial["observation_nonce"],"action":"click","target":"checkbox"}).status_code,409)
                newer=c.post(path+"/observe",json={}).json()
                self.assertEqual(c.post(path+"/plan",json={"observation_nonce":newer["observation_nonce"],"action":"click","target":"editor"}).status_code,422)
                self.assertEqual(c.post(path+"/plan",json={"observation_nonce":newer["observation_nonce"],"action":"click","target":"checkbox","x":12}).status_code,400)
                p=plan(newer,"click","checkbox")
                clicked=execute(p)
                self.assertTrue(clicked["checked"])
                self.assertEqual(clicked["receipt"]["before_sha256"],newer["screenshot_sha256"])
                self.assertNotEqual(clicked["screenshot_sha256"],newer["screenshot_sha256"])
                self.assertEqual(c.post(path+"/execute",json={"approval_token":p["approval_token"]}).status_code,403)
                self.assertEqual(c.post(path+"/plan",json={"observation_nonce":clicked["observation_nonce"],"action":"type","target":"editor","text":"password: test-secret"}).status_code,422)
                typed=execute(plan(clicked,"type","editor",text="Approved fixture text"))
                self.assertTrue(typed["text"].startswith("Approved fixture text"))
                self.assertNotEqual(typed["screenshot_sha256"],clicked["screenshot_sha256"])
                scrolled=execute(plan(typed,"scroll","editor",lines=3))
                self.assertGreater(scrolled["first_visible_line"],typed["first_visible_line"])
                self.assertNotEqual(scrolled["screenshot_sha256"],typed["screenshot_sha256"])
                self.assertEqual(len(scrolled["receipts"]),3)
                pending=plan(scrolled,"click","checkbox")
                owner=c.post(path+"/takeover",json={}).json()
                self.assertTrue(owner["manual_takeover"])
                self.assertNotIn("screenshot_png_base64",owner)
                self.assertFalse(owner["agent_input_enabled"])
                self.assertEqual(c.post(path+"/observe",json={}).status_code,423)
                self.assertEqual(c.post(path+"/execute",json={"approval_token":pending["approval_token"]}).status_code,423)
                self.assertEqual(c.post(path+"/return",json={"lease_token":owner["lease_token"],"confirm_reset":False}).status_code,403)
                returned=c.post(path+"/return",json={"lease_token":owner["lease_token"],"confirm_reset":True})
                self.assertEqual(returned.status_code,200,returned.text[:200])
                observed=returned.json()
                assert_observation(observed)
                self.assertTrue(observed["text"].startswith("Owned fixture sample"))
                self.assertFalse(observed["checked"])
                self.assertEqual(c.post(path+"/execute",json={"approval_token":pending["approval_token"]}).status_code,403)
                final_plan=plan(observed,"click","checkbox")
                self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(c.post(path+"/execute",json={"approval_token":final_plan["approval_token"]}).status_code,423)
