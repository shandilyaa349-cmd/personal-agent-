"""Actual browser shutdown receipt under global STOP; no artificial success."""
import os,socket,sys,tempfile,threading,time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix="personal-agent-stop-close-") as folder:
    app=create_app(Path(folder));sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    svc=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    th=threading.Thread(target=svc.run,kwargs={"sockets":[sock]},daemon=True);th.start()
    try:
        for _ in range(150):
            if svc.started:break
            time.sleep(.1)
        assert svc.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
            page.goto(url);page.get_by_label("Local access token").fill(app.state.engine.token);page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Lab",exact=True).click()
            section=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Live controlled browser"))
            section.get_by_role("button",name="Open live fixture").click()
            expect(section.get_by_alt_text("Actual controlled browser viewport")).to_be_visible(timeout=30000)
            page.get_by_role("button",name="Stop agent",exact=True).first.click()
            expect(section.get_by_text("Shutdown pending",exact=True)).to_be_visible(timeout=15000)
            expect(section.get_by_alt_text("Actual controlled browser viewport")).to_have_count(0)
            section.get_by_role("button",name="Retry close").click()
            expect(section.get_by_text("Controlled fixture closed.",exact=True)).to_be_visible(timeout=20000)
            expect(section.get_by_text("Shutdown pending",exact=True)).to_have_count(0)
            from local_agent.browser_session import _LOCK,_LIVE
            with _LOCK: owned=_LIVE.get(app)
            assert owned is not None and not owned.thread.is_alive()
            browser.close()
        print("PASS actual STOP revokes browser actions, preserves pending shutdown, exact retry verifies worker termination.")
    finally:
        svc.should_exit=True;th.join(15);sock.close();assert not th.is_alive()
