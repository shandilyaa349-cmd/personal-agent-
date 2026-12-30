"""Actual candidate dashboard with owner-authorized P-256 test client.
This is real TLS loopback, not a physical Android device or Keystore proof.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time

import httpx
import uvicorn
from cryptography.hazmat.primitives.asymmetric import ec
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent.tests.test_phone_bridge import spki, sign, pinned_context
from local_agent.phone_store import encode

with tempfile.TemporaryDirectory(prefix="personal-agent-v07-workbench-") as root:
    app=create_app(Path(root),enable_phone_bridge=True)
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    port=sock.getsockname()[1];url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(150):
            if server.started:break
            time.sleep(.1)
        assert server.started and app.state.phone_bridge.active()
        headers={"Authorization":"Bearer "+app.state.engine.token}
        with httpx.Client(base_url=url,headers=headers,trust_env=False,timeout=10) as owner:
            created=owner.post("/api/task",json={"text":"workspace create: qa-note.md\nOriginal synthetic release note"});created.raise_for_status()
            approved=owner.post("/api/tasks/"+created.json()["id"]+"/approve");approved.raise_for_status()
            assert approved.json()["status"]=="completed"
            session=owner.post("/api/sessions",json={"title":"Synthetic private phone session"}).json()["id"]
            owner.post("/api/sessions/"+session+"/messages",json={"text":"Synthetic session snapshot"}).raise_for_status()
            foreign=owner.post("/api/sessions",json={"title":"Synthetic unrelated session"}).json()["id"]
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1280,"height":900})
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
            page.goto(url)
            page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Files",exact=True).click()
            page.get_by_role("heading",name="Registered file revisions").wait_for()
            page.get_by_label("Registered file",exact=True).select_option("qa-note.md")
            page.get_by_role("heading",name="Current revision 1").wait_for()
            page.get_by_label("New revision text").fill("Updated synthetic release note")
            page.get_by_role("button",name="Preview immutable revision").click()
            page.get_by_role("heading",name="Approve exact new version").wait_for()
            page.get_by_role("button",name="Approve create revision").click()
            page.get_by_role("heading",name="Current revision 2").wait_for()
            assert (Path(root)/"workspace"/"qa-note.md").read_text()=="Original synthetic release note"
            page.get_by_label("Restore an older revision (optional)").select_option("1")
            page.get_by_role("button",name="Preview immutable revision").click()
            page.get_by_role("button",name="Approve create revision").click()
            page.get_by_role("heading",name="Current revision 3").wait_for()
            expect(page.get_by_label("New revision text")).to_have_value("Original synthetic release note")
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_role("heading",name="Project workspace").wait_for()
            page.get_by_label("Project title").fill("Synthetic release project")
            page.get_by_role("button",name="Create project").click()
            page.get_by_role("heading",name="Synthetic release project",exact=True).wait_for()
            page.get_by_label("Manual project memory").fill("Synthetic scoped memory")
            page.get_by_role("button",name="Save project memory").click()
            expect(page.get_by_text("Synthetic scoped memory",exact=True)).to_be_visible()
            page.get_by_label("Link an existing conversation").select_option(session)
            page.get_by_role("button",name="Link explicit session").click()
            expect(page.get_by_label("Copy from linked session").locator("option").last).to_have_attribute("value",session)
            page.get_by_label("Copy from linked session").select_option(session)
            page.get_by_label("Exact source message").locator("option").nth(1).wait_for(state="attached")
            options=page.get_by_label("Exact source message").locator("option")
            assert options.count()>=2
            option=options.nth(1).get_attribute("value")
            page.get_by_label("Exact source message").select_option(option)
            page.get_by_role("button",name="Save exact linked message").click()
            expect(page.get_by_text("Synthetic session snapshot",exact=True)).to_be_visible()
            page.get_by_label("Template title").fill("Synthetic reusable note")
            page.get_by_label("Exact local step 1").fill("note: Synthetic project workflow")
            page.get_by_role("button",name="Save reviewed template").click()
            page.get_by_role("heading",name="Synthetic reusable note",exact=True).wait_for()
            page.get_by_role("button",name="Queue exact version for approval").click()
            expect(page.get_by_text("Exact workflow snapshot queued for normal explicit approval. No auto execution.",exact=True)).to_be_visible()
            page.get_by_role("button",name="Open normal task approvals").click()
            page.get_by_role("button",name="Review & approve",exact=True).first.click()
            page.get_by_role("button",name="Confirm approval").click()
            expect(page.get_by_text("All workflow steps completed",exact=False).first).to_be_visible(timeout=20000)
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_label("Select project").locator("option").last.wait_for(state="attached")
            page.get_by_label("Select project").select_option(label="Synthetic release project")
            expect(page.get_by_text("completed",exact=True).first).to_be_visible(timeout=10000)

            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_role("heading",name="Private Android phone pairing").wait_for()
            expect(page.get_by_text("TLS loopback active",exact=True)).to_be_visible()
            key=ec.generate_private_key(ec.SECP256R1());raw=spki(key);fp=hashlib.sha256(raw).hexdigest()
            page.get_by_label("Android public key (base64url SPKI)").fill(encode(raw))
            page.get_by_label("Independently checked Android key fingerprint (SHA-256)").fill(fp)
            page.get_by_label("I verified this exact fingerprint on the phone, separately from the pasted key").check()
            page.get_by_label("Exact resource ID (32 hex)").fill(session)
            page.get_by_role("button",name="Add exact scope").click()
            page.get_by_role("button",name="Authorize exact phone offer").click()
            page.get_by_role("heading",name="Local pairing QR — one-time offer").wait_for()
            expect(page.get_by_alt_text("Locally generated private phone pairing QR")).to_be_visible()
            img=page.get_by_alt_text("Locally generated private phone pairing QR").get_attribute("src")
            assert img.startswith("data:image/png;base64,") and base64.b64decode(img.split(",",1)[1]).startswith(b"\x89PNG")
            offer=json.loads(page.get_by_role("heading",name="Local pairing QR — one-time offer").locator("..").locator("pre").inner_text())
            assert app.state.engine.token not in json.dumps(offer)
            assert offer["certificate_sha256"]==app.state.phone_bridge.pin
            c=pinned_context(app.state.phone_bridge,offer["certificate_sha256"])
            with httpx.Client(base_url=offer["endpoint"],verify=c,trust_env=False,timeout=5) as phone:
                r=phone.post("/api/phone/pair",json={"offer_id":offer["offer_id"],"signature":sign(key,offer)});r.raise_for_status();did=r.json()["device_id"]
                r=phone.post("/api/phone/challenge",json={"device_id":did,"operation":"session.read:"+session});r.raise_for_status();challenge=r.json()
                r=phone.post("/api/phone/execute",json={"device_id":did,"challenge_id":challenge["challenge_id"],"signature":sign(key,challenge)});r.raise_for_status()
                assert r.json()["result"]["id"]==session and "Synthetic session snapshot" in r.text
                assert phone.post("/api/phone/challenge",json={"device_id":did,"operation":"session.read:"+foreign}).status_code==403
                page.get_by_role("button",name="Refresh phone bridge").click()
                page.get_by_role("button",name="Revoke phone",exact=True).wait_for()
                page.get_by_role("button",name="Revoke phone",exact=True).click()
                page.get_by_role("button",name="Confirm phone revocation").click()
                expect(page.get_by_text("Phone permission revoked. Existing credentials cannot authorize further reads or submissions.",exact=True)).to_be_visible()
                assert phone.post("/api/phone/challenge",json={"device_id":did,"operation":"status.read"}).status_code==401
            print("Actual project workflow, immutable workspace revisions and browser QR to pinned TLS synthetic-device session read + revocation PASS",flush=True)

            if sys.platform=="win32" and os.getenv("PERSONAL_AGENT_NATIVE_COMPUTER_LIVE")=="1":
                page.get_by_role("button",name="Lab",exact=True).click()
                page.get_by_role("button",name="Open native computer fixture").click()
                expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_be_visible(timeout=15000)
                page.get_by_role("button",name="Plan exact observed action").click()
                page.get_by_role("button",name="Approve and verify native action").click()
                expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible(timeout=15000)
                page.get_by_label("Scoped native action").select_option("type")
                page.get_by_label("Approved non-sensitive text").fill("Synthetic release fixture text")
                page.get_by_role("button",name="Plan exact observed action").click()
                page.get_by_role("button",name="Approve and verify native action").click()
                expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible(timeout=15000)
                page.get_by_label("Scoped native action").select_option("scroll")
                page.get_by_role("button",name="Plan exact observed action").click()
                page.get_by_role("button",name="Approve and verify native action").click()
                expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible(timeout=15000)
                page.get_by_role("button",name="Take exclusive native control").click()
                expect(page.get_by_text("Exclusive human lease active: agent screenshot and input disabled.",exact=True)).to_be_visible()
                expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_have_count(0)
                page.get_by_role("button",name="Confirm reset and return control").click()
                expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_be_visible()
                page.get_by_role("button",name="Close owned computer fixture").click()
                expect(page.get_by_text("Owned native fixture closed.",exact=True)).to_be_visible()
                print("Actual integrated Windows native screenshot click/type/scroll, takeover/return/close PASS",flush=True)
            else:print("SKIP actual native Windows UI: interactive Windows opt-in unavailable.",flush=True)
            browser.close()
    finally:
        server.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
