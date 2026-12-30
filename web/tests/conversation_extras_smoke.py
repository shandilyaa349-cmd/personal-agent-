"""Real Chromium + local FastAPI, restart and synthetic local model SSE."""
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
from playwright.sync_api import sync_playwright,expect

root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
prompts=[]
async def synthetic_model(*args):
    prompts.append(args[-1])
    yield "Synthetic local reply"

with tempfile.TemporaryDirectory(prefix="personal-agent-conversation-test-") as data:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    def start():
        server=uvicorn.Server(uvicorn.Config(create_app(Path(data)),host="127.0.0.1",port=port,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(60):
            try:
                if urllib.request.urlopen(url+"/api/health",timeout=.5).status==200:return server,thread
            except OSError:time.sleep(.3)
        raise RuntimeError("Isolated backend did not start")
    def stop(server,thread):
        server.should_exit=True;thread.join(10);assert not thread.is_alive()
    with patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":"synthetic-fixture","PERSONAL_AGENT_LLAMA_MODEL":""}),patch("local_agent.app.model_stream",synthetic_model):
        server,thread=start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--no-sandbox"])
                page=browser.new_page(viewport={"width":1440,"height":1000})
                token=(Path(data)/"access.token").read_text()
                def connect():
                    page.goto(url)
                    page.get_by_label("Local access token").fill(token)
                    page.get_by_role("button",name="Connect securely").click()
                    page.get_by_role("heading",name="What should I do?").wait_for()
                connect()
                headers={"Authorization":"Bearer "+token}
                created=page.request.post(url+"/api/task",headers=headers,data={"text":"workspace create: notes/reference.txt\nSynthetic registered attachment"})
                assert created.ok,created.text()
                approved=page.request.post(url+"/api/tasks/"+created.json()["id"]+"/approve",headers=headers,data={})
                assert approved.ok and approved.json()["status"]=="completed",approved.text()
                page.get_by_role("button",name="Inbox",exact=True).click()
                page.get_by_label("New session title").fill("Source conversation")
                page.get_by_role("button",name="New session").click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value("Source conversation")
                def send(text):
                    page.get_by_label("Message",exact=True).fill(text)
                    page.get_by_role("button",name="Send message",exact=True).click()
                    page.locator(".chat-message.user").filter(has_text=text).get_by_role("button",name="Edit in new branch").wait_for(timeout=20000)
                send("Source context")
                send("Original user prompt")
                page.locator(".chat-message.user").filter(has_text="Original user prompt").get_by_role("button",name="Edit in new branch").click()
                page.get_by_label("Branch title").fill("Edited private branch")
                page.get_by_label("Edited branch prompt").fill("Revised synthetic prompt")
                page.get_by_role("button",name="Confirm private branch").click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value("Edited private branch")
                expect(page.get_by_label("Message",exact=True)).to_have_value("Revised synthetic prompt")
                page.get_by_label("Pin session").check()
                page.get_by_label("Inbox status",exact=True).select_option("follow_up")
                page.get_by_label("Labels (comma separated)").fill("Review, Finance")
                page.get_by_role("button",name="Save inbox details").click()
                page.get_by_text("Inbox metadata saved.").wait_for()
                page.get_by_role("button",name="Load registered files").click()
                page.get_by_label("Registered file").select_option("notes/reference.txt")
                page.get_by_role("button",name="Preview exact attachment").click()
                page.get_by_role("button",name="Confirm attachment read").click()
                page.get_by_text("notes/reference.txt · verified snapshot",exact=True).wait_for()
                expect(page.get_by_label("Use snapshot for next message")).not_to_have_value("")
                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_label("Reply style").select_option("concise")
                page.get_by_label("Reply tone").select_option("professional")
                page.get_by_label("Set preferred working hours").check()
                page.get_by_label("Working start").fill("09:30")
                page.get_by_role("button",name="Save reply and working preferences").click()
                page.get_by_text("Preferences saved locally.").wait_for()
                stop(server,thread);server,thread=start()
                connect()
                page.get_by_role("button",name="Inbox",exact=True).click()
                page.locator("main").get_by_role("button",name="Pinned · Edited private branch",exact=False).click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value("Edited private branch")
                expect(page.get_by_label("Message",exact=True)).to_have_value("Revised synthetic prompt")
                expect(page.get_by_label("Pin session")).to_be_checked()
                expect(page.get_by_label("Inbox status",exact=True)).to_have_value("follow_up")
                expect(page.get_by_label("Labels (comma separated)")).to_have_value("Review, Finance")
                select=page.get_by_label("Use snapshot for next message")
                expect(select).to_have_value("")
                select.select_option(label="notes/reference.txt")
                send("Revised synthetic prompt")
                assert "Synthetic registered attachment" in prompts[-1] and "Reply style: concise" in prompts[-1] and "Tone: professional" in prompts[-1]
                assert "Source context" in prompts[-1] and "Original user prompt" not in prompts[-1]
                page.locator("main").get_by_role("button",name="Source conversation",exact=False).click()
                page.get_by_text("Original user prompt",exact=True).wait_for()
                expect(page.get_by_text("Revised synthetic prompt",exact=True)).to_have_count(0)
                page.get_by_role("button",name="Settings",exact=True).click()
                expect(page.get_by_label("Reply tone")).to_have_value("professional")
                expect(page.get_by_label("Working start")).to_have_value("09:30")
                page.get_by_role("button",name="Inbox",exact=True).click()
                page.get_by_label("Pinned only").check()
                page.locator("main").get_by_role("button",name="Pinned · Edited private branch",exact=False).wait_for()
                expect(page.locator("main").get_by_role("button",name="Source conversation",exact=False)).to_have_count(0)
                page.locator("main").get_by_role("button",name="Pinned · Edited private branch",exact=False).click()
                page.get_by_text("Revised synthetic prompt",exact=True).wait_for()
                if os.getenv("SCREENSHOT_PATH"):page.screenshot(path=os.environ["SCREENSHOT_PATH"])
                page.set_viewport_size({"width":390,"height":844})
                assert page.locator("body").evaluate("(e)=>e.scrollWidth")<=390
                browser.close()
            print("PASS actual Chromium + local SSE synthetic model + backend restart: non-destructive edited branch draft, inbox pin/labels/status/filter, exact registered attachment snapshot and explicit context, persisted enumerated preferences, responsive layout")
        finally:
            if thread.is_alive():stop(server,thread)
