"""Real dashboard Chromium + backend Chromium owned fixture journey."""
import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect

root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
from local_agent.browser_fixture_policy import DOWNLOAD_SHA,DOWNLOAD_NAME

with tempfile.TemporaryDirectory(prefix="personal-agent-browser-journey-") as data:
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
        else:raise RuntimeError("Local service not available")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--no-sandbox"])
            page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
            page.goto(url)
            page.get_by_label("Local access token").fill((Path(data)/"access.token").read_text())
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Lab",exact=True).click()
            page.get_by_role("button",name="Open live fixture").click()
            page.get_by_alt_text("Actual controlled browser viewport").wait_for(timeout=30000)
            page.get_by_label("Fixture sample text").fill("Synthetic dashboard form")
            page.get_by_role("button",name="Approved fixture fill").click()
            page.get_by_text("Field value: Synthetic dashboard form",exact=True).wait_for()
            page.get_by_role("button",name="New owned tab").click()
            page.get_by_role("button",name="Tab 2: Owned synthetic browser").wait_for()
            page.get_by_role("button",name="Approved fixture click").click()
            page.get_by_role("heading",name="Fixture detail",exact=True).wait_for()
            page.get_by_role("button",name="Back to fixture home").click()
            page.get_by_role("button",name="Tab 2: Owned synthetic browser").wait_for()
            page.get_by_role("button",name="Tab 1: Owned synthetic browser").click()
            page.get_by_text("Field value: Synthetic dashboard form",exact=True).wait_for()
            page.get_by_role("button",name="Preview live synthetic form").click()
            page.get_by_role("heading",name="Exact fixture action approval").wait_for()
            page.get_by_role("button",name="Confirm live synthetic submission").click()
            page.get_by_role("heading",name="Fixture receipt").wait_for()
            page.get_by_text("Synthetic form receipt verified.",exact=False).wait_for()
            page.get_by_role("button",name="Reset owned fixture").click()
            expect(page.get_by_role("button",name="Preview fixture download")).to_be_enabled(timeout=10000)
            page.get_by_role("button",name="Preview fixture download").click()
            page.get_by_role("button",name="Confirm synthetic download").click()
            page.get_by_role("heading",name="Verified synthetic download").wait_for()
            with page.expect_download() as download:
                page.get_by_role("button",name="Save verified synthetic report").click()
            file=download.value
            assert file.suggested_filename==DOWNLOAD_NAME
            assert hashlib.sha256(file.path().read_bytes()).hexdigest()==DOWNLOAD_SHA
            page.get_by_role("button",name="Test blocked redirect").click()
            page.get_by_text("Forbidden redirect was blocked",exact=False).wait_for()
            page.get_by_role("button",name="Tab 2: Owned synthetic browser").click()
            page.get_by_role("button",name="Close active tab").click()
            expect(page.get_by_role("button",name="Tab 2: Owned synthetic browser")).to_have_count(0)
            page.get_by_role("heading",name="Live controlled browser").scroll_into_view_if_needed()
            if os.getenv("SCREENSHOT_PATH"):page.screenshot(path=os.environ["SCREENSHOT_PATH"])
            page.set_viewport_size({"width":390,"height":844})
            assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=390
            page.get_by_role("button",name="Close fixture",exact=True).click()
            page.get_by_role("button",name="Open live fixture").wait_for()
            browser.close()
        print("PASS real dashboard + owned Chromium: tab create/switch/close, history, exact synthetic form receipt, verified actual download and user-save bytes, blocked redirect, responsive view")
    finally:
        server.should_exit=True;thread.join(10)
