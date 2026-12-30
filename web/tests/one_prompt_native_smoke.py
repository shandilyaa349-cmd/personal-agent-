"""Actual owner-approved one-prompt native scratch workflow; Windows opt-in."""
import os, socket, sys, tempfile, threading, time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright, expect
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from local_agent.app import create_app
if sys.platform!="win32" or os.getenv("PERSONAL_AGENT_NATIVE_COMPUTER_LIVE")!="1":
    print("SKIP: interactive Windows native fixture not authorized/configured")
    raise SystemExit(0)
with tempfile.TemporaryDirectory(prefix="personal-agent-v10-workflow-") as temp:
    data=Path(temp); app=create_app(data)
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    srv=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=srv.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(150):
            if srv.started:break
            time.sleep(.1)
        assert srv.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
            page.goto(url)
            page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Lab",exact=True).click()
            page.get_by_label("Owned computer objective").fill("Create reviewed scratch note: Synthetic UI objective")
            page.get_by_role("button",name="Preview owned computer workflow").click()
            page.get_by_role("heading",name="Review exact computer workflow").wait_for()
            assert not (data/"workspace"/"scratch-note.txt").exists()
            page.get_by_role("button",name="Approve complete owned workflow").click()
            expect(page.get_by_text("Owned computer workflow completed with verified click, type and exact file export.",exact=True)).to_be_visible(timeout=30000)
            expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_be_visible()
            assert (data/"workspace"/"scratch-note.txt").read_text()=="Synthetic UI objective"
            if os.getenv("NATIVE_WORKFLOW_SCREENSHOT"):
                page.screenshot(path=os.environ["NATIVE_WORKFLOW_SCREENSHOT"],full_page=True)
            page.get_by_role("button",name="Close owned computer fixture").click()
            expect(page.get_by_text("Owned native fixture closed.",exact=True)).to_be_visible(timeout=15000)
            browser.close()
        print("PASS actual UI -> review -> owned native launch -> click/keyboard/export -> exact readback -> close.")
    finally:
        srv.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
