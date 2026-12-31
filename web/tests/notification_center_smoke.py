"""Native visible browser notification-center acceptance; temporary local data."""
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from local_agent.app import create_app

with tempfile.TemporaryDirectory(prefix="personal-agent-local-notifications-") as data:
    app=create_app(Path(data))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    try:
        for _ in range(80):
            try:
                if urllib.request.urlopen(url+"/api/health",timeout=.5).status==200:break
            except OSError:time.sleep(.25)
        else:raise RuntimeError("Local acceptance server unavailable")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1",args=["--no-sandbox","--disable-background-networking"])
            context=browser.new_context(viewport={"width":1440,"height":960})
            context.grant_permissions(["notifications"],origin=url)
            page=context.new_page()
            page.goto(url);token=app.state.engine.token;h={"Authorization":"Bearer "+token}
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            def post(path,body):
                r=page.request.post(url+path,headers=h,data=body)
                assert r.ok,r.status
                return r.json()
            def get(path):
                r=page.request.get(url+path,headers=h);assert r.ok,r.status;return r.json()
            def watch(title,suggestion):
                w=post("/api/event-watches",{"title":title,"event_kind":"task_completed","suggestion":suggestion,"throttle_seconds":60})
                post(f"/api/event-watches/{w['id']}/approve",{"approval_hash":w["approval_hash"]})
            watch("Local UI fixture","Review the actual generated note.")
            post("/api/task",{"text":"note: Synthetic notification center evidence"})
            page.get_by_role("button",name="Open notifications, 1 unread").wait_for(timeout=22000)
            page.get_by_role("button",name="Open notifications, 1 unread").click()
            panel=page.get_by_label("Local notification center")
            panel.get_by_text("Review the actual generated note.",exact=True).wait_for()
            panel.get_by_role("button",name="Mark notification read").click()
            expect(panel.get_by_text("0 unread",exact=True)).to_be_visible()
            panel.get_by_label("Notification filter").select_option("read")
            panel.get_by_text("Review the actual generated note.",exact=True).wait_for()
            panel.get_by_role("button",name="Dismiss notification").click()
            panel.get_by_label("Notification filter").select_option("dismissed")
            panel.get_by_text("Review the actual generated note.",exact=True).wait_for()
            panel.get_by_text("Proactive milestone deadline policy",exact=True).wait_for()
            panel.get_by_label("Opt in to relevant local deadline suggestions").check()
            panel.get_by_role("button",name="Review notification policy").click()
            panel.get_by_role("button",name="Confirm notification policy").click()
            panel.get_by_text("Local notification policy saved.",exact=True).wait_for()
            assert get("/api/notifications/policy")["enabled"]
            # Browser is an isolated local test profile with permission granted.
            # Exercise optional local delivery only if explicitly requested; OS display
            # is never inferred from a successful claim or browser permission.
            if os.getenv("PERSONAL_AGENT_BROWSER_NOTIFICATION_TEST")=="1":
                panel.get_by_role("button",name="Enable open-tab browser notifications").click()
                panel.get_by_role("button",name="Disable open-tab browser notifications").wait_for()
                time.sleep(1.1)
                watch("Second local UI fixture","Another reviewed local result.")
                post("/api/task",{"text":"note: Second synthetic notification"})
                end=time.monotonic()+30
                status="none"
                while time.monotonic()<end:
                    rows=get("/api/notifications")["notifications"]
                    for row in rows:
                        if row["text"]=="Another reviewed local result.":status=row["browser_status"]
                    if status in ("browser_reported_shown","unconfirmed"):break
                    time.sleep(.4)
                assert status in ("browser_reported_shown","unconfirmed"),status
                print("Actual browser delivery result:",status,flush=True)
                panel.get_by_role("button",name="Disable open-tab browser notifications").click()
            if os.getenv("SCREENSHOT_PATH"):panel.scroll_into_view_if_needed();page.screenshot(path=os.environ["SCREENSHOT_PATH"])
            print("PASS actual in-app unread badge, receipt, read/dismiss, durable policy controls",flush=True)
            browser.close()
    finally:
        server.should_exit=True;thread.join(15)
