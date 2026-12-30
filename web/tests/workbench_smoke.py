"""Real browser smoke test for v0.4 session, profile, skill and lab controls."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[2]
port=8766
url=f"http://127.0.0.1:{port}"
with tempfile.TemporaryDirectory(prefix="personal-agent-v04-browser-") as data:
    env=os.environ.copy()
    for key in ("PERSONAL_AGENT_LLAMA_MODEL","PERSONAL_AGENT_OLLAMA_MODEL"):
        env.pop(key,None)
    if env.get("CHROMIUM_PATH"):
        env["ANSU_CHROMIUM_PATH"]=env["CHROMIUM_PATH"]
    process=subprocess.Popen([sys.executable,"-m","local_agent","--data-dir",data,"--port",str(port)],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(80):
            try:
                if urllib.request.urlopen(url+"/api/health",timeout=.4).status==200:
                    break
            except OSError: time.sleep(.3)
        else: raise RuntimeError("Local service did not start")
        assert process.poll() is None
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH","/usr/bin/chromium"),headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":390,"height":844})
            page.goto(url)
            page.get_by_label("Local access token").fill((Path(data)/"access.token").read_text())
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Inbox",exact=True).click()
            page.get_by_label("New session title").fill("Synthetic research conversation")
            page.get_by_role("button",name="New session").click()
            expect(page.get_by_label("Session title",exact=True)).to_have_value("Synthetic research conversation")
            page.get_by_label("Session title",exact=True).fill("Renamed synthetic session")
            page.get_by_role("button",name="Rename",exact=True).click()
            expect(page.get_by_role("button",name="Rename",exact=True)).to_be_disabled()
            page.get_by_label("Message",exact=True).fill("Note: Synthetic session idea")
            page.get_by_role("button",name="Send message",exact=True).click()
            page.get_by_text("Note: Synthetic session idea",exact=True).wait_for()
            page.get_by_text("model_unavailable",exact=True).wait_for()
            page.get_by_role("button",name="Prepare as task").click()
            expect(page.get_by_label("Task instruction")).to_have_value("Note: Synthetic session idea")
            page.get_by_role("button",name="Inbox",exact=True).click()
            page.get_by_label("Find conversations").fill("Renamed synthetic")
            page.locator("main").get_by_role("button",name="Renamed synthetic session",exact=False).click()
            page.get_by_text("Note: Synthetic session idea",exact=True).wait_for()
            page.get_by_role("button",name="Archive",exact=True).click()
            page.get_by_role("button",name="Unarchive",exact=True).wait_for()
            page.get_by_label("Include archived").check()
            page.get_by_role("button",name="Unarchive",exact=True).click()
            page.get_by_role("button",name="Archive",exact=True).wait_for()
            page.get_by_role("button",name="Delete session",exact=True).click()
            page.get_by_role("button",name="Confirm session delete").click()
            page.get_by_role("heading",name="Select or create a session").wait_for()
            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_label("Name",exact=True).fill("Synthetic user")
            page.get_by_label("Preferred language").select_option("English")
            page.get_by_label("Time zone (IANA)").fill("UTC")
            page.get_by_role("button",name="Save profile").click()
            page.get_by_text("Profile saved locally.").wait_for()
            page.get_by_role("heading",name="Connector registry").wait_for()
            page.get_by_text("Gmail",exact=True).wait_for()
            page.get_by_label("Choose skill").select_option("meeting_brief")
            page.get_by_label("Skill title").fill("Synthetic agenda")
            page.get_by_label("Skill content").fill("Review local testing")
            page.get_by_role("button",name="Preview skill steps").click()
            page.get_by_role("heading",name="Exact preview · Not executed").wait_for()
            page.get_by_role("button",name="Review in workflow planner").click()
            expect(page.get_by_label("Step 1",exact=True)).to_have_value("document: Synthetic agenda\nReview local testing")
            page.get_by_role("button",name="Create workflow for approval").click()
            page.get_by_role("button",name="Review & approve",exact=True).click()
            page.get_by_role("dialog").get_by_text("document: Synthetic agenda",exact=False).wait_for()
            page.get_by_role("button",name="Confirm approval").click()
            page.get_by_text("All workflow steps completed",exact=False).wait_for(timeout=20000)
            page.get_by_role("button",name="Lab",exact=True).click()
            page.get_by_role("heading",name="Browser fixture lab").wait_for()
            fixture=page.get_by_role("button",name="Fill synthetic form")
            page.wait_for_timeout(500)
            if fixture.is_enabled():
                expect(page.get_by_role("button",name="Review synthetic submission")).to_be_disabled()
                fixture.click()
                expect(page.get_by_role("button",name="Review synthetic submission")).to_be_enabled(timeout=20000)
                page.get_by_role("button",name="Review synthetic submission").click()
                page.get_by_role("button",name="Confirm synthetic submission").click()
                page.locator("article.record dd").get_by_text("Yes",exact=True).wait_for(timeout=20000)
                print("PASS actual local browser fixture preview + approved submit receipt")
            else:
                print("BLOCKED optional fixture browser executable")
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=390
            page.get_by_role("button",name="Settings",exact=True).click()
            expect(page.get_by_label("Name",exact=True)).to_have_value("Synthetic user")
            page.get_by_role("button",name="Inbox",exact=True).click()
            page.get_by_label("New session title").fill("Screenshot session")
            page.get_by_role("button",name="New session").click()
            page.get_by_label("Message",exact=True).wait_for()
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=390
            page.set_viewport_size({"width":1440,"height":1000})
            page.evaluate("window.scrollTo(0,0)")
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=1440
            if os.getenv("SCREENSHOT_PATH"):
                page.screenshot(path=os.environ["SCREENSHOT_PATH"])
            browser.close()
        print("PASS v04 real browser: session create/rename/message (model unavailable)/prepare/search/archive/unarchive/delete, profile persistence, connector registry, exact skill preview/approval/completion, responsive inbox")
    finally:
        process.terminate();process.wait(timeout=10)
