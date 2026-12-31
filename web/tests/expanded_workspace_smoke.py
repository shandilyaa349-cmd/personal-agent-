"""Actual visible local workspace acceptance; disposable data, no external accounts."""
from pathlib import Path
import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
import uvicorn
from playwright.sync_api import sync_playwright,expect

root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
from local_agent.custom_skills import _markdown

out=Path(os.environ.get("PERSONAL_AGENT_ACCEPTANCE_DIR",str(root/"qa-evidence")))
with tempfile.TemporaryDirectory(prefix="personal-agent-full-workspace-") as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    app=create_app(Path(data))
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    try:
        for _ in range(80):
            try:
                if urllib.request.urlopen(url+"/api/health",timeout=.5).status==200:break
            except OSError:time.sleep(.25)
        else:raise RuntimeError("Backend unavailable")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1",args=["--no-sandbox","--disable-background-networking"])
            page=browser.new_page(viewport={"width":1440,"height":960},accept_downloads=True)
            page.goto(url);token=app.state.engine.token;h={"Authorization":"Bearer "+token}
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            def nav(name):page.get_by_role("button",name=name,exact=True).click()
            def post(path,body):
                r=page.request.post(url+path,headers=h,data=body)
                assert r.ok,r.status
                return r.json()
            def get(path):
                r=page.request.get(url+path,headers=h);assert r.ok,r.status;return r.json()
            nav("Profile")
            page.get_by_role("heading",name="Appearance & offline voice").wait_for()
            page.get_by_label("Assistant character").select_option("leaf")
            page.get_by_role("button",name="Detect installed speech voices").click()
            page.get_by_text("Installed local capabilities detected.",exact=True).wait_for(timeout=30000)
            inventory=get("/api/speech/inventory");assert inventory["voices"] and inventory["recognizers"]
            voice=inventory["voices"][0]["name"]
            page.get_by_label("Offline voice",exact=True).select_option(voice)
            page.get_by_role("button",name="Save appearance and voice").click()
            page.get_by_text("Appearance and voice saved.",exact=True).wait_for(timeout=30000)
            expect(page.locator(".assistant-presence")).to_have_attribute("data-avatar","leaf")
            assert get("/api/profile/appearance")=={"avatar":"leaf","voice":voice}
            page.get_by_label("Text to speak (optional)").fill("This is a local voice test.")
            page.get_by_role("button",name="Generate offline speech").click()
            audio=page.locator("audio");audio.wait_for(timeout=30000)
            audio.evaluate("a => {a.muted=true; return a.play()}")
            page.wait_for_function("document.querySelector('audio').currentTime>0.2",timeout=10000)
            audio.evaluate("a=>a.pause()")
            page.screenshot(path=str(out/"v14-actual-speech-avatar.png"))
            page.get_by_role("button",name="Cancel and discard audio").click()
            expect(page.locator("audio")).to_have_count(0)
            print("PASS actual original avatar, encrypted voice preference, native synthesized WAV browser decode/play and discard (muted synthetic playback)",flush=True)
            nav("Settings")
            monitor=page.get_by_label("Local security monitor")
            monitor.get_by_text("Master local bearer + optional ephemeral sessions",exact=True).wait_for()
            created=post("/api/security/sessions",{"confirm":True,"ttl_seconds":300})
            sid=created["session_id"];cred=created["session_credential"]
            assert page.request.get(url+"/api/security/status",headers={"Authorization":"Bearer "+cred}).ok
            monitor.get_by_role("button",name="Refresh security").click()
            monitor.get_by_text("Session "+sid[:8],exact=True).wait_for()
            monitor.get_by_role("button",name="Review revocation").click()
            monitor.get_by_role("button",name="Confirm session revocation").click()
            monitor.get_by_text("No ephemeral sessions currently issued.",exact=True).wait_for()
            assert page.request.get(url+"/api/security/status",headers={"Authorization":"Bearer "+cred}).status==401
            monitor.get_by_role("button",name="Refresh security").click()
            monitor.get_by_text("Unaffected by invalid-attempt throttling",exact=True).wait_for()
            monitor.scroll_into_view_if_needed();page.screenshot(path=str(out/"v14-actual-security.png"))
            print("PASS actual loopback session issued, visible inventory and owner revocation; revoked credential rejected",flush=True)
            owned=Path(data)/"owner-fixture-folder";owned.mkdir()
            nav("Files")
            page.get_by_role("heading",name="Owner-scoped local folder").wait_for()
            scope=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Owner-scoped local folder"))
            scope.get_by_label("Exact absolute local directory").fill(str(owned))
            scope.get_by_label("write",exact=True).check()
            scope.get_by_role("button",name="Grant this folder and these rights").click()
            scope.get_by_label("Operation",exact=True).select_option("write")
            scope.get_by_label("Exact relative path",exact=False).fill("orchard.txt")
            scope.get_by_label("UTF-8 text to create",exact=False).fill("Synthetic scoped orchard fixture")
            scope.get_by_role("button",name="Review exact folder operation").click()
            scope.get_by_role("heading",name="Separate approval required").wait_for()
            assert not (owned/"orchard.txt").exists()
            scope.get_by_role("button",name="Approve exact operation").click()
            scope.get_by_role("heading",name="Actual operation receipt").wait_for()
            assert (owned/"orchard.txt").read_text()=="Synthetic scoped orchard fixture"
            scope.get_by_label("Operation",exact=True).select_option("read")
            scope.get_by_role("button",name="Review exact folder operation").click()
            scope.get_by_role("button",name="Approve exact operation").click()
            with page.expect_download() as file:scope.get_by_role("button",name="Download exact read bytes").click()
            assert file.value.path().read_bytes()==(owned/"orchard.txt").read_bytes()
            scope.scroll_into_view_if_needed();page.screenshot(path=str(out/"v14-actual-scoped-folder.png"))
            scope.get_by_role("button",name="Revoke folder access").click()
            scope.get_by_label("Exact absolute local directory").wait_for()
            print("PASS actual separate folder grant + reviewed write, filesystem readback, exact read download and revoke",flush=True)
            fixture=post("/api/local-pages",{"title":"Synthetic project review page","blocks":[{"type":"paragraph","text":"Orchard review notes"},{"type":"checklist","items":[{"text":"Review orchard evidence","done":False}]}]})
            nav("Projects")
            page.get_by_label("Project title").fill("Synthetic orchard workspace")
            page.get_by_role("button",name="Create project").click()
            page.get_by_role("heading",name="Project board").wait_for()
            page.get_by_label("Choose owner local page").select_option(fixture["id"])
            page.get_by_role("button",name="Review exact page revision").click()
            page.get_by_role("button",name="Confirm project link").click()
            page.get_by_text("Exact project association saved. Nothing executed.",exact=True).wait_for()
            page.get_by_text("Pinned revision 1",exact=False).wait_for()
            imported=b"Orchard verified marker: mango cultivation and irrigation."
            page.get_by_label("Select a file").set_input_files({"name":"orchard-note.txt","mimeType":"text/plain","buffer":imported})
            page.get_by_role("button",name="Review selected file").click()
            page.get_by_role("heading",name="Review exact import").wait_for()
            digest=hashlib.sha256(imported).hexdigest()
            page.get_by_text(digest,exact=True).first.wait_for()
            page.get_by_role("button",name="Approve import").click()
            page.get_by_role("heading",name="orchard-note.txt").wait_for()
            page.get_by_role("button",name="Review search index").click()
            page.get_by_role("button",name="Approve imported index").click()
            page.get_by_label("Search project text (lexical)").fill("irrigation")
            page.get_by_role("button",name="Search indexed content").click()
            page.get_by_text("Orchard verified marker: mango cultivation and irrigation.",exact=False).wait_for()
            page.get_by_role("button",name="Refresh board").click()
            page.get_by_text("1 document indexes",exact=False).wait_for()
            page.get_by_role("heading",name="Project board").scroll_into_view_if_needed()
            page.screenshot(path=str(out/"v14-actual-project-board.png"))
            print("PASS exact page link, owner-selected upload SHA, separately approved search index, citation and board counts",flush=True)
            nav("Plugins")
            man={"schema_version":1,"skill_id":"workspace-fixture","version":"1.0.0","title":"Workspace fixture skill","description":"Create reviewed local notes","steps":["note"]}
            markdown=_markdown(man)
            page.get_by_label("Exact Markdown").fill(markdown)
            page.get_by_role("button",name="Review portable SKILL.md").click()
            page.get_by_role("heading",name="Review exact portable skill").wait_for()
            page.get_by_role("button",name="Approve SKILL.md import").click()
            page.get_by_text("Exact SKILL.md imported disabled.",exact=False).wait_for()
            with page.expect_download() as dl:page.get_by_role("button",name="Export SKILL.md",exact=True).click()
            assert dl.value.path().read_bytes()==markdown.encode()
            page.get_by_text("Workspace fixture skill / 1.0.0",exact=True).wait_for()
            page.get_by_role("heading",name="Portable SKILL.md").scroll_into_view_if_needed()
            page.screenshot(path=str(out/"v14-actual-portable-skill.png"))
            print("PASS exact portable SKILL.md owner import disabled and byte-identical download",flush=True)
            browser.close()
    finally:
        server.should_exit=True;thread.join(15)
