"""Real Chromium local workspace smoke, synthetic data, never live account data."""
import os,socket,sys,tempfile,threading,time,urllib.request
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix="workspace-shell-test-") as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(create_app(Path(data)),host="127.0.0.1",port=port,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    try:
        for _ in range(60):
            try:
                if urllib.request.urlopen(url+"/api/health",timeout=.5).status==200:break
            except OSError:time.sleep(.3)
        else:raise RuntimeError("Service unavailable")
        token=(Path(data)/"access.token").read_text()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1440,"height":1000})
            def connect():
                page.get_by_label("Local access token").fill(token)
                page.get_by_role("button",name="Connect securely").click()
                page.get_by_role("heading",name="What should I do?").wait_for()
            page.goto(url);connect()
            page.get_by_role("button",name="New Chat",exact=True).click()
            expect(page.get_by_label("Session title",exact=True)).not_to_have_value("")
            title=page.get_by_label("Session title",exact=True).input_value()
            recent=page.get_by_role("button",name="Open conversation "+title,exact=True)
            recent.wait_for()
            page.get_by_role("button",name="Overview",exact=True).click()
            recent.click()
            expect(page.get_by_label("Session title",exact=True)).to_have_value(title)
            page.keyboard.press("Control+k")
            modal=page.get_by_role("dialog")
            modal.get_by_label("Search conversations, tasks and files").fill(title)
            modal.get_by_role("button",name=title,exact=True).click()
            expect(page.get_by_label("Session title",exact=True)).to_have_value(title)
            headers={"Authorization":"Bearer "+token}
            docs=page.request.post(url+"/api/task",headers=headers,data={"text":"Document: Synthetic rail evidence\nSynthetic visible body witness."})
            assert docs.ok,docs.text()
            task=docs.json()
            if task["status"]=="awaiting_approval":
                approved=page.request.post(url+"/api/tasks/"+task["id"]+"/approve",headers=headers,data={});assert approved.ok,approved.text()
            page.get_by_role("button",name="Files",exact=True).click()
            rows=page.request.get(url+"/api/artifacts",headers=headers).json()["artifacts"]
            assert len(rows)==1, rows
            page.locator("article.record").filter(has_text=rows[0]["name"]).get_by_role("button",name="Inspect",exact=True).click(timeout=15000)
            rail=page.get_by_role("region",name="Assistant activity and artifact workspace")
            rail.get_by_text("Verified file text preview",exact=False).wait_for()
            rail.get_by_text("Synthetic visible body witness.",exact=False).wait_for()
            for label in ("Spaces","Plugins","Scheduled","Profile","Activity"):
                page.get_by_role("button",name=label,exact=True).click()
                page.get_by_role("heading",name=label,exact=True).wait_for()
            page.get_by_role("button",name="Overview",exact=True).click()
            page.get_by_role("button",name="Switch to light theme").click()
            page.get_by_role("button",name="Collapse sidebar").click()
            expect(page.locator(".workspace-shell")).to_have_attribute("data-theme","light")
            assert page.locator(".workspace-shell.nav-collapsed").count()==1
            page.reload();expect(page.locator(".workspace-shell")).to_have_attribute("data-theme","light")
            assert page.locator(".workspace-shell.nav-collapsed").count()==1
            assert page.get_by_label("Local access token").input_value()==""
            connect()
            page.get_by_role("button",name="Expand sidebar").click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.set_viewport_size({"width":390,"height":844})
            page.get_by_role("button",name="Toggle mobile navigation").click()
            page.get_by_role("button",name="Inbox",exact=True).click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.get_by_role("button",name="Stop agent",exact=True).is_visible()
            # A malformed authenticated dashboard must never crash/unlock the
            # workspace, and a fresh actual STOP cannot be masked by stale data.
            def malformed_dashboard(route):
                route.fulfill(status=200,content_type="application/json",body='{"stopped":false,"tasks":{"bad":true},"memory":[],"events":[]}')
            page.route(url+"/api/dashboard",malformed_dashboard)
            try:
                assert page.request.post(url+"/api/stop",headers=headers).ok
                expect(page.get_by_role("button",name="Resume",exact=True)).to_be_visible(timeout=15000)
                expect(page.get_by_text("Local API returned an invalid dashboard response",exact=True)).to_be_visible(timeout=15000)
                page.reload()
                page.get_by_label("Local access token").fill(token)
                page.get_by_role("button",name="Connect securely").click()
                expect(page.get_by_text("Local API returned an invalid dashboard response",exact=True)).to_be_visible()
                expect(page.get_by_label("Local access token")).to_be_visible()
            finally:
                page.unroute(url+"/api/dashboard",malformed_dashboard)
            assert page.request.post(url+"/api/resume",headers=headers).ok
            connect()
            browser.close()
        print("PASS: Chromium workspace navigation, session, search, real artifact preview, preference persistence, mobile viewport")
    finally:
        server.should_exit=True;thread.join(10)
