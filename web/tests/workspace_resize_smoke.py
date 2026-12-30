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
            left=page.get_by_role("separator",name="Resize navigation panel")
            right=page.get_by_role("separator",name="Resize evidence panel")
            expect(left).to_have_attribute("aria-valuenow","248")
            left.focus();page.keyboard.press("Shift+ArrowRight")
            expect(left).to_have_attribute("aria-valuenow","280")
            r=right.bounding_box();assert r
            page.mouse.move(r["x"]+r["width"]/2,100);page.mouse.down();page.mouse.move(r["x"]-48,100,steps=6);page.mouse.up()
            resized=int(right.get_attribute("aria-valuenow"));assert resized>336
            assert page.locator(".workspace-inspector").bounding_box()["width"]==resized
            assert page.locator(".sidebar").bounding_box()["width"]==280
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
            docs2=page.request.post(url+"/api/task",headers=headers,data={"text":"Document: Another real artifact\nSecond independent witness body."})
            assert docs2.ok,docs2.text()
            task2=docs2.json()
            if task2["status"]=="awaiting_approval":
                approved2=page.request.post(url+"/api/tasks/"+task2["id"]+"/approve",headers=headers,data={});assert approved2.ok,approved2.text()
            rows2=page.request.get(url+"/api/artifacts",headers=headers).json()["artifacts"]
            other=next(a for a in rows2 if a["id"]!=rows[0]["id"])
            page.locator("article.record").filter(has_text=other["name"]).get_by_role("button",name="Inspect",exact=True).click(timeout=15000)
            expect(rail.get_by_role("tab")).to_have_count(2)
            rail.get_by_text("Second independent witness body.",exact=False).wait_for()
            rail.get_by_role("tab",name=other["name"],exact=True).focus()
            page.keyboard.press("ArrowLeft")
            rail.get_by_text("Synthetic visible body witness.",exact=False).wait_for()
            rail.get_by_role("button",name="Close file "+rows[0]["name"],exact=True).click()
            expect(rail.get_by_role("tab")).to_have_count(1)
            rail.get_by_text("Second independent witness body.",exact=False).wait_for()
            # Project rail has no global output, no global workspace editing route.
            page.get_by_role("button",name="Projects",exact=True).click()
            expect(rail.get_by_role("tab")).to_have_count(0)
            rail.get_by_role("button",name="Artifacts",exact=True).click()
            assert rail.get_by_label("Registered artifact or workspace text").locator("option").count()==1
            expect(rail.get_by_role("button",name="Edit & history",exact=True)).to_have_count(0)
            page.get_by_role("button",name="Files",exact=True).click()
            page.locator("article.record").filter(has_text=other["name"]).get_by_role("button",name="Inspect",exact=True).click()
            rail.get_by_text("Second independent witness body.",exact=False).wait_for()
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
            expect(right).to_have_attribute("aria-valuenow",str(resized))
            page.get_by_role("button",name="Expand sidebar").click()
            expect(left).to_have_attribute("aria-valuenow","280")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.set_viewport_size({"width":390,"height":844})
            expect(left).not_to_be_visible();expect(right).not_to_be_visible()
            page.get_by_role("button",name="Toggle mobile navigation").click()
            page.get_by_role("button",name="Inbox",exact=True).click()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.get_by_role("button",name="Stop agent",exact=True).is_visible()
            browser.close()
        print("PASS: Chromium workspace navigation, resize pointer and keyboard, persistent sizing, multiple real artifact tabs and scope isolation, mobile viewport")
    finally:
        server.should_exit=True;thread.join(10)
