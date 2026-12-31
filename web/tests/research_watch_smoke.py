"""Actual browser -> local scheduler -> bounded synthetic source comparison."""
import datetime as dt
import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from playwright.sync_api import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent.research_watch import ResearchWatches

offset=[0]; calls=[]; original=ResearchWatches.__init__
URL="https://example.org/synthetic-inventory"

def fixture(url,*,should_stop):
    assert url==URL and not should_stop()
    calls.append(url)
    excerpt="Inventory twelve pallets" if len(calls)==1 else "Inventory thirteen pallets"
    return {"url":url,"title":"Synthetic inventory fixture","excerpt":excerpt,"fetched_at_utc":dt.datetime.now(dt.timezone.utc).isoformat(),"status":"fetched","raw_body_sha256":hashlib.sha256(excerpt.encode()).hexdigest(),"raw_body_bytes":len(excerpt.encode()),"untrusted_content":True}

def construct(self,engine):
    original(self,engine,clock=lambda:time.time()+offset[0],fetch=fixture)

with tempfile.TemporaryDirectory(prefix="research-watch-ui-") as temp, patch.object(ResearchWatches,"__init__",construct):
    app=create_app(Path(temp).resolve());token=app.state.engine.token
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32);url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    srv=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=srv.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(120):
            if srv.started:break
            time.sleep(.1)
        assert srv.started
        with httpx.Client(base_url=url,headers={"Authorization":"Bearer "+token}) as client,sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1")
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") or r.request.url.startswith("data:") else r.abort())
            page.goto(url);page.get_by_label("Local access token").fill(token);page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Scheduled",exact=True).click()
            panel=page.get_by_role("region",name="Public source change monitor")
            panel.get_by_label("Research watch title").fill("Synthetic source monitor")
            panel.get_by_label("Exact source URL").fill(URL)
            panel.get_by_label("Interval seconds").fill("300")
            panel.get_by_label("Maximum checks").fill("2")
            panel.get_by_role("button",name="Review research schedule").click()
            panel.get_by_role("button",name="Approve exact research schedule").wait_for()
            assert calls==[]
            watch=client.get("/api/research-watches").json()["watches"][0];path="/api/research-watches/"+watch["id"]
            panel.get_by_role("button",name="Approve exact research schedule").click()
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                status=client.get(path).json()
                if status["checks"] and status["checks"][0]["state"]=="completed":break
                time.sleep(.2)
            assert status["checks"][0]["result"]["change"]=="baseline"
            panel.get_by_role("button",name="Inspect research evidence").click()
            expect(panel.get_by_text("Comparison: baseline",exact=True)).to_be_visible()
            offset[0]+=301
            deadline=time.monotonic()+10
            while time.monotonic()<deadline:
                status=client.get(path).json()
                if status["state"]=="completed":break
                time.sleep(.2)
            assert calls==[URL,URL]
            assert status["checks"][0]["result"]["previous"]["check_id"]==status["checks"][1]["id"]
            panel.get_by_role("button",name="Refresh research watches").click()
            expect(panel.get_by_text("Comparison: excerpt changed",exact=True)).to_be_visible()
            expect(panel.locator("del")).to_have_text("twelve")
            expect(panel.locator("ins")).to_have_text("thirteen")
            if os.getenv("RESEARCH_WATCH_SCREENSHOT"):panel.screenshot(path=os.environ["RESEARCH_WATCH_SCREENSHOT"])
            browser.close()
        print("PASS actual browser approval, scheduler and cited previous/current diff; source responses and clock are synthetic")
    finally:
        srv.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
