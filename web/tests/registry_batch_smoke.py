"""Real browser UI with either named synthetic search transport or opted-in public registry."""
import os,socket,sys,tempfile,threading,time,contextlib
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
live=os.getenv("PERSONAL_AGENT_LIVE_REGISTRY_UI")=="1"
host="find-and-update.company-information.service.gov.uk"
def registry(scope,stopped):
    return {"url":scope["url"],"status":"fetched","title":"Synthetic registry fixture","excerpt":"Synthetic company names","raw_body_sha256":"a"*64,"fetched_at_utc":"2026-12-30T00:00:00Z","links":[{"href":"/company/12345678","label":"Synthetic Alpha"},{"href":"/company/87654321","label":"Synthetic Beta"}]}
def source(url,deadline,*,should_stop):
    name="Synthetic Alpha" if url.endswith("12345678") else "Synthetic Beta"
    return {"url":url,"status":"fetched","title":name,"excerpt":name+" business registry fixture.","fetched_at_utc":"2026-12-30T00:00:00Z","raw_body_sha256":"b"*64,"raw_body_bytes":42}
with tempfile.TemporaryDirectory(prefix="registry-ui-") as temp,contextlib.ExitStack() as stack:
    if not live:
        stack.enter_context(patch("local_agent.project_source_discovery._registry_fetch",side_effect=registry))
        stack.enter_context(patch("local_agent.research._research_single",side_effect=source))
    app=create_app(Path(temp).resolve());token=app.state.engine.token
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32);url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    srv=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=srv.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(100):
            if srv.started:break
            time.sleep(.1)
        assert srv.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1")
            page=browser.new_page(viewport={"width":1440,"height":900},accept_downloads=True)
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
            page.goto(url);page.get_by_label("Local access token").fill(token);page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_label("Project title").fill("Registry source test");page.get_by_role("button",name="Create project").click()
            page.get_by_role("heading",name="Company source evidence").wait_for(timeout=15000)
            panel=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Company source evidence"))
            panel.get_by_label("Search official UK company registry").check()
            panel.get_by_label("Public company search words").fill("HSBC HOLDINGS" if live else "Synthetic finance")
            panel.get_by_role("button",name="Review official registry search").click()
            panel.get_by_role("heading",name="Approve exact seed").wait_for()
            panel.get_by_role("button",name="Approve seed read").click()
            panel.get_by_text("candidate links",exact=False).wait_for(timeout=25000)
            labels=panel.locator("label").filter(has_text="(unfetched)")
            assert labels.count()>=2
            labels.nth(0).locator("input").check();labels.nth(1).locator("input").check()
            panel.get_by_role("button",name="Use selected links in a new report review").click()
            expect(panel.get_by_label("Multi-company Excel batch",exact=False)).to_be_checked()
            panel.get_by_role("button",name="Review exact sources").click()
            panel.get_by_role("heading",name="Explicit source approval").wait_for()
            panel.get_by_role("button",name="Approve exact reads and generate").click()
            panel.get_by_text("2/2 fetched",exact=False).last.wait_for(timeout=40000)
            panel.get_by_role("button",name="Verify and preview").click()
            panel.get_by_role("heading",name="Verified content read-back").wait_for()
            assert panel.locator("table tbody tr").count()==2
            if os.getenv("REGISTRY_SCREENSHOT"):page.screenshot(path=os.environ["REGISTRY_SCREENSHOT"],full_page=True)
            with page.expect_download() as d:panel.get_by_role("button",name="Download XLSX",exact=True).click()
            dl=d.value;assert Path(dl.path()).stat().st_size>500
            browser.close()
        print("PASS actual registry search UI, separate approved batch and workbook readback: "+("LIVE public Companies House" if live else "explicitly synthetic transport"))
    finally:
        srv.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
