"""Dedicated real Chrome acceptance: no personal data, no real model or external websites."""
import asyncio,os,socket,sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app

async def synthetic_model(*args):
    yield "Synthetic local response part one. "
    await asyncio.sleep(2)
    yield "Part two completed."

with tempfile.TemporaryDirectory(prefix="workbench-v11-") as temp, patch.dict(os.environ,{"PERSONAL_AGENT_OLLAMA_MODEL":"synthetic-fixture","PERSONAL_AGENT_LLAMA_MODEL":""}), patch("local_agent.app.model_stream",synthetic_model), patch("local_agent.resource_report.system_memory",return_value={"available_bytes":5*1024**3,"source":"synthetic CI admission fixture"}):
    app=create_app(Path(temp));token=app.state.engine.token
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        auth={"Authorization":"Bearer "+token}
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1",args=["--disable-background-networking","--no-first-run"])
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
            def connect():
                page.goto(url)
                page.get_by_label("Local access token").fill(token)
                page.get_by_role("button",name="Connect securely").click()
                page.get_by_role("heading",name="What should I do?").wait_for()
            connect()
            page.get_by_role("button",name="Inbox",exact=True).click()
            def create(title):
                page.get_by_label("New session title").fill(title)
                page.get_by_role("button",name="New session").click()
                expect(page.get_by_label("Session title",exact=True)).to_have_value(title)
            create("Synthetic conversation A")
            create("Synthetic conversation B")
            page.locator(".session-list").get_by_role("button",name="Synthetic conversation A",exact=False).click()
            expect(page.get_by_label("Session title",exact=True)).to_have_value("Synthetic conversation A")
            page.get_by_role("button",name="Overview",exact=True).click()
            page.get_by_role("button",name="Inbox",exact=True).click()
            expect(page.get_by_label("Session title",exact=True)).to_have_value("Synthetic conversation A")
            page.get_by_label("Message",exact=True).fill("Synthetic owner test message")
            page.get_by_label("Labels (comma separated)").fill("Review")
            page.get_by_role("button",name="Save inbox details").click()
            page.get_by_text("Inbox metadata saved.").wait_for()
            expect(page.get_by_label("Message",exact=True)).to_have_value("Synthetic owner test message")
            # Metadata save status can render before its reload/finally clears busy.
            # Wait for the actual send control, then exercise the keyboard shortcut.
            expect(page.get_by_role("button",name="Send message",exact=True)).to_be_enabled()
            page.get_by_label("Message",exact=True).press("Control+Enter")
            rail=page.get_by_label("Assistant activity and artifact workspace")
            expect(rail.get_by_label("Live chat activity")).to_contain_text("Generating")
            expect(page.get_by_label("Live local draft")).to_contain_text("Synthetic local response part one")
            expect(rail.locator(".assistant-presence")).to_contain_text("Chat generating")
            expect(page.get_by_role("button",name="Stop agent",exact=True)).to_be_in_viewport()
            if os.getenv("WORKBENCH_SCREENSHOT_DIR"):
                page.screenshot(path=str(Path(os.environ["WORKBENCH_SCREENSHOT_DIR"])/"v11-live-chat.png"))
            page.get_by_text("Reply saved. No task executed.").wait_for()
            expect(rail.get_by_label("Live chat activity")).to_have_count(0)
            expect(page.locator(".chat-message.assistant")).to_contain_text("Part two completed.")
            page.get_by_role("button",name="Overview",exact=True).click()
            page.get_by_role("button",name="Inbox",exact=True).click()
            expect(page.locator(".chat-message.assistant")).to_contain_text("Part two completed.")
            result=page.request.post(url+"/api/task",headers=auth,data={"text":"Note: Synthetic recorded task output"})
            assert result.ok,result.text()
            task=result.json()
            if task["status"]=="awaiting_approval":
                result=page.request.post(url+"/api/tasks/"+task["id"]+"/approve",headers=auth,data={});assert result.ok
            rail.get_by_role("button",name="Results",exact=True).click()
            rail.get_by_text("Note: Synthetic recorded task output",exact=False).wait_for(timeout=15000)
            rail.locator("summary").filter(has_text="Synthetic recorded task output").click()
            assert rail.locator("details[open] pre.result").count()>0
            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_label("Reduced background polling").check()
            page.get_by_text("Refresh this tab every 12 seconds",exact=False).wait_for()
            page.reload();connect()
            page.get_by_role("button",name="Settings",exact=True).click()
            expect(page.get_by_label("Reduced background polling")).to_be_checked()
            page.get_by_role("button",name="Overview",exact=True).click()
            if os.getenv("WORKBENCH_SCREENSHOT_DIR"):
                page.screenshot(path=str(Path(os.environ["WORKBENCH_SCREENSHOT_DIR"])/"v11-overview.png"))
            page.set_viewport_size({"width":390,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.get_by_role("button",name="Workspace details").click()
            expect(page.get_by_role("button",name="Emergency stop",exact=True)).to_be_in_viewport(timeout=5000)
            if os.getenv("WORKBENCH_SCREENSHOT_DIR"):
                page.screenshot(path=str(Path(os.environ["WORKBENCH_SCREENSHOT_DIR"])/"v11-mobile.png"))
            browser.close()
        print("PASS actual Chrome: local persistent conversation navigation, keyboard send, actual synthetic live stream and saved history, recorded results, reduced polling preference and mobile size")
    finally:
        server.should_exit=True;worker.join(15);sock.close();assert not worker.is_alive()
