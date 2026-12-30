"""Actual local Chromium / FastAPI private-memory controls, synthetic data only."""
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app

with tempfile.TemporaryDirectory(prefix="personal-agent-memory-browser-") as data:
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
        else:raise RuntimeError("Isolated backend did not start")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":390,"height":844})
            page.goto(url)
            token=(Path(data)/"access.token").read_text()
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_label("Task instruction").fill("Remember: Synthetic memory for control test")
            page.get_by_role("button",name="Run task").click()
            page.get_by_role("heading",name="Remember: Synthetic memory for control test").wait_for()
            page.get_by_role("button",name="Memory",exact=True).click()
            page.get_by_role("heading",name="Synthetic memory for control test").wait_for()
            page.get_by_role("button",name="Inspect",exact=True).click()
            dialog=page.get_by_role("dialog")
            dialog.get_by_text("Explicit Remember task",exact=True).wait_for()
            dialog.get_by_text("Source task ID",exact=True).wait_for()
            page.get_by_role("button",name="Close",exact=True).click()
            page.get_by_role("button",name="Edit",exact=True).click()
            page.get_by_label("Replacement text").fill("Updated synthetic memory")
            page.get_by_role("button",name="Review edit").click()
            dialog.get_by_text("Updated synthetic memory",exact=True).wait_for()
            page.get_by_role("button",name="Confirm edit").click()
            page.get_by_role("heading",name="Updated synthetic memory").wait_for()
            page.get_by_text("Revision 2",exact=False).wait_for()
            page.get_by_role("button",name="Disable",exact=True).click()
            page.get_by_role("button",name="Confirm disable").click()
            page.get_by_role("button",name="Enable",exact=True).wait_for()
            # Real active search API must exclude the disabled record (no mocked data).
            result=page.request.get(url+"/api/memory/search?q=Updated",headers={"Authorization":"Bearer "+token})
            assert result.ok and result.json()["memory"]==[]
            page.get_by_label("Include disabled memories").uncheck()
            page.get_by_role("heading",name="No matching memories").wait_for()
            page.get_by_label("Include disabled memories").check()
            page.get_by_role("heading",name="Updated synthetic memory").wait_for()
            page.get_by_role("button",name="Enable",exact=True).click()
            page.get_by_role("button",name="Confirm enable").click()
            page.get_by_role("button",name="Disable",exact=True).wait_for()
            result=page.request.get(url+"/api/memory/search?q=Updated",headers={"Authorization":"Bearer "+token})
            assert result.ok and len(result.json()["memory"])==1
            page.get_by_role("heading",name="Saved-memory personalization: Off").wait_for()
            expect(page.get_by_role("button",name="Enable automatic memory")).to_be_disabled()
            page.get_by_label("Allow relevant saved facts in local chat prompts").check()
            page.get_by_role("button",name="Enable automatic memory").click()
            page.get_by_role("heading",name="Saved-memory personalization: On").wait_for()
            policy=page.request.get(url+"/api/memory/personalization",headers={"Authorization":"Bearer "+token})
            assert policy.ok and policy.json()["enabled"] is True
            page.get_by_role("button",name="Disable automatic memory").click()
            page.get_by_role("heading",name="Saved-memory personalization: Off").wait_for()
            policy=page.request.get(url+"/api/memory/personalization",headers={"Authorization":"Bearer "+token})
            assert policy.ok and policy.json()["enabled"] is False
            assert len(page.request.get(url+"/api/memory/search?q=Updated",headers={"Authorization":"Bearer "+token}).json()["memory"])==1
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=390
            page.set_viewport_size({"width":1440,"height":1000});page.evaluate("window.scrollTo(0,0)")
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=1440
            if os.getenv("SCREENSHOT_PATH"):page.screenshot(path=os.environ["SCREENSHOT_PATH"])
            page.get_by_role("button",name="Delete",exact=True).click()
            page.get_by_role("button",name="Confirm delete").click()
            page.get_by_role("heading",name="No matching memories").wait_for()
            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_role("heading",name="Execution profile: Balanced").wait_for()
            expect(page.get_by_role("button",name="Enable Full Power")).to_be_disabled()
            page.get_by_label("I choose the higher bounded local workload.").check()
            page.get_by_role("button",name="Enable Full Power").click()
            page.get_by_role("heading",name="Execution profile: Full Power").wait_for()
            profile=page.request.get(url+"/api/resources/profile",headers={"Authorization":"Bearer "+token})
            assert profile.ok and profile.json()["profile"]=="full_power"
            page.get_by_role("button",name="Switch to Balanced").click()
            page.get_by_role("heading",name="Execution profile: Balanced").wait_for()
            browser.close()
        print("PASS actual Chromium: explicit memory provenance, inspect/edit confirmation, disable excludes retrieval, filter/re-enable, global personalization opt-in/off, Full Power owner confirmation, delete and responsive layout")
    finally:
        server.should_exit=True;thread.join(10)
