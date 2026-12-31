"""Real Chromium + actual FastAPI SSE with a deterministic synthetic model adapter.

This validates browser transport, cancellation, session switching and PWA cache
boundaries. It is explicitly not a live Qwen/Ollama inference test.
"""
import asyncio
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from local_agent.app import create_app

async def synthetic_model(*_):
    yield "Synthetic first delta"
    await asyncio.sleep(4)
    yield " + completed"

with tempfile.TemporaryDirectory(prefix="personal-agent-stream-browser-") as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    with patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":"synthetic-fixture","PERSONAL_AGENT_LLAMA_MODEL":""}),patch("local_agent.app.model_stream",synthetic_model):
        app=create_app(Path(data))
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        try:
            for _ in range(60):
                try:
                    if urllib.request.urlopen(url+"/api/health",timeout=.5).status==200:break
                except OSError:time.sleep(.3)
            else:raise RuntimeError("Isolated backend did not start")
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--no-sandbox"])
                page=browser.new_page(viewport={"width":1280,"height":800})
                page.goto(url)
                page.get_by_label("Local access token").fill((Path(data)/"access.token").read_text())
                page.get_by_role("button",name="Connect securely").click()
                page.get_by_role("heading",name="What should I do?").wait_for()
                page.get_by_role("button",name="Inbox",exact=True).click()
                def create(title):
                    page.get_by_label("New session title",exact=True).fill(title)
                    page.get_by_role("button",name="New session").click()
                    expect(page.get_by_label("Session title",exact=True)).to_have_value(title)
                def send(text):
                    page.get_by_label("Message",exact=True).fill(text)
                    page.get_by_role("button",name="Send message",exact=True).click()
                    expect(page.locator(".streaming-message")).to_contain_text("Synthetic first delta",timeout=15000)
                def wait_end():
                    expect(page.locator(".streaming-message")).to_have_count(0,timeout=20000)
                create("Streaming session A")
                send("Synthetic success")
                page.locator(".chat-message.assistant").get_by_text("Synthetic first delta + completed",exact=True).wait_for()
                wait_end()
                expect(page.locator(".chat-message.assistant")).to_have_count(1)
                send("Cancel synthetic response")
                page.get_by_role("button",name="Cancel response",exact=True).click()
                wait_end()
                expect(page.locator(".chat-message.assistant")).to_have_count(1)
                expect(page.locator(".chat-message.user").last).to_contain_text("Cancel synthetic response")
                create("Streaming session B")
                send("Switch while streaming")
                page.locator("main").get_by_role("button",name="Streaming session A",exact=False).click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value("Streaming session A")
                expect(page.get_by_text("Switch while streaming",exact=True)).to_have_count(0)
                page.locator("main").get_by_role("button",name="Streaming session B",exact=False).click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value("Streaming session B")
                expect(page.locator(".chat-message.assistant")).to_have_count(0)
                send("Emergency stop response")
                page.get_by_role("button",name="Stop agent",exact=False).click()
                wait_end()
                expect(page.locator(".chat-message.assistant")).to_have_count(0)
                expect(page.get_by_role("button",name="Resume",exact=True)).to_be_enabled()
                page.get_by_role("button",name="Resume",exact=True).click()
                expect(page.get_by_role("button",name="Stop agent",exact=False)).to_be_enabled()
                # Phone-sized UI: local task proofs and a separate explicitly queued chat follow-up.
                create("Mobile follow-up acceptance")
                auth={"Authorization":"Bearer "+(Path(data)/"access.token").read_text().strip()}
                note=page.request.post(url+"/api/task",headers=auth,data={"text":"Note: Verified mobile progress receipt"})
                assert note.ok,note.text()
                task=note.json()
                if task["status"]=="awaiting_approval":
                    note=page.request.post(url+"/api/tasks/"+task["id"]+"/approve",headers=auth,data={})
                    assert note.ok,note.text()
                page.set_viewport_size({"width":390,"height":844})
                expect(page.get_by_role("button",name="Conversations",exact=True)).to_be_visible()
                expect(page.locator(".session-pane")).to_be_hidden()
                expect(page.get_by_label("Workspace task progress")).to_contain_text("Verified mobile progress receipt",timeout=12000)
                expect(page.get_by_label("Workspace task progress")).to_contain_text("1 recorded result",timeout=12000)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                send("First mobile synthetic chat")
                page.get_by_label("Next message draft",exact=True).fill("Queued mobile synthetic followup")
                page.get_by_role("button",name="Send after verified reply",exact=True).click()
                expect(page.get_by_text("Follow-up waiting locally (not sent)",exact=True)).to_be_visible()
                if os.getenv("MOBILE_PROGRESS_SCREENSHOT_DIR"):
                    page.screenshot(path=str(Path(os.environ["MOBILE_PROGRESS_SCREENSHOT_DIR"])/"mobile-chat-progress.png"))
                expect(page.locator(".chat-message.assistant:not(.streaming-message)")).to_have_count(2,timeout=30000)
                wait_end()
                expect(page.locator(".chat-message.user").get_by_text("Queued mobile synthetic followup",exact=True)).to_have_count(1)
                send("Cancel mobile synthetic chat")
                page.get_by_label("Next message draft",exact=True).fill("Retained unsent draft")
                page.get_by_role("button",name="Send after verified reply",exact=True).click()
                page.get_by_role("button",name="Cancel response",exact=True).click()
                wait_end()
                expect(page.get_by_label("Message",exact=True)).to_have_value("Retained unsent draft")
                expect(page.locator(".chat-message.user").get_by_text("Retained unsent draft",exact=True)).to_have_count(0)
                page.set_viewport_size({"width":1280,"height":800})
                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_role("heading",name="Install on this device").wait_for()
                manifest=page.evaluate("async()=>await (await fetch('/manifest.webmanifest')).json()")
                assert manifest["display"]=="standalone"
                page.evaluate("async()=>await navigator.serviceWorker.ready")
                keys=page.evaluate("async()=>{const names=await caches.keys();return Promise.all(names.map(async n=>[n,(await (await caches.open(n)).keys()).map(r=>new URL(r.url).pathname)]))}")
                assert keys==[["personal-agent-public-offline-v1",["/offline.html"]]],keys
                assert page.evaluate("()=>localStorage.length+sessionStorage.length")==0
                browser.close()
            print("PASS actual Chromium + local FastAPI SSE: incremental synthetic model delta, verified terminal history, cancel, session switch isolation, emergency STOP, phone draft and receipt queue, manifest + public-only service-worker cache")
        finally:
            server.should_exit=True;thread.join(10)
