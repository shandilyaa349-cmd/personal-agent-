"""Actual owner dashboard, local specialist queue, reviewed MCP and browser lease.
All content is synthetic; Chromium and MCP are real local executions.
"""
from pathlib import Path
import os, socket, sys, tempfile, threading, time
import uvicorn
import httpx
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_agent.app import create_app

with tempfile.TemporaryDirectory(prefix="personal-agent-master-workbench-") as work:
    app=create_app(Path(work))
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    port=sock.getsockname()[1];url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False,proxy_headers=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1280,"height":900})
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(url+"/") else route.abort())
            page.goto(url)
            page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_role("heading",name="Local resources").wait_for()
            expect(page.get_by_text("Visible logical CPUs",exact=True)).to_be_visible()
            expect(page.get_by_text("Mounted workspace volume",exact=True)).to_be_visible()
            page.get_by_role("button",name="Refresh resource sample").click()
            page.get_by_role("button",name="Discover local MCP tools").click()
            expect(page.get_by_text("Actual bundled local MCP stdio discovery completed.",exact=True)).to_be_visible(timeout=15000)
            page.get_by_role("button",name="Preview exact MCP call").click()
            page.get_by_role("heading",name="Exact tool approval").wait_for()
            page.get_by_role("button",name="Approve local MCP call").click()
            page.get_by_role("heading",name="Actual MCP fixture result").wait_for(timeout=15000)
            # Configurable reviewed MCP manifest: actual owner UI and separate stdio child.
            manifest_panel=page.get_by_role("region",name="Reviewed local MCP manifests")
            manifest_panel.get_by_label("Connector ID",exact=True).fill("qa-browser-records")
            manifest_panel.get_by_label("Exact non-sensitive record data (JSON array)",exact=True).fill('[{"id":"entry","text":"Browser MCP reviewed record"}]')
            manifest_panel.get_by_role("button",name="Review exact MCP manifest",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve disabled MCP connector installation",exact=True).click()
            manifest_panel.get_by_role("button",name="Review live MCP discovery and tool tests",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP health",exact=True).click()
            expect(manifest_panel.get_by_role("button",name="Review MCP enable",exact=True)).to_be_enabled(timeout=15000)
            manifest_panel.get_by_role("button",name="Review MCP enable",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP enable",exact=True).click()
            manifest_panel.get_by_label("Reviewed tool",exact=True).select_option("record_read")
            manifest_panel.get_by_role("button",name="Review exact configured MCP read",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP call",exact=True).click()
            expect(manifest_panel.get_by_role("heading",name="Verified configured MCP read result",exact=True)).to_be_visible(timeout=15000)
            expect(manifest_panel.get_by_text("Browser MCP reviewed record",exact=False).last).to_be_visible()
            manifest_panel.get_by_role("button",name="Disable MCP connector",exact=True).click()
            expect(manifest_panel.get_by_role("button",name="qa-browser-records: Disabled",exact=True)).to_be_visible()
            # The strict generator creates a separate reviewed manifest and all exact record vectors.
            manifest_panel.get_by_label("Generate connector from exact local specification",exact=True).fill("connector: qa-browser-generated\nauth: none\ntools: list, metadata, read\nrecord alpha: Browser generated alpha\nrecord mango: Browser generated mango")
            manifest_panel.get_by_role("button",name="Generate and review MCP connector",exact=True).click()
            expect(manifest_panel.get_by_text('"fixture_count": 5',exact=False)).to_be_visible(timeout=15000)
            manifest_panel.get_by_role("button",name="Approve disabled MCP connector installation",exact=True).click()
            expect(manifest_panel.get_by_text("Generated contract: 5 exact test vectors",exact=False)).to_be_visible(timeout=15000)
            manifest_panel.get_by_role("button",name="Review live MCP discovery and tool tests",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP health",exact=True).click()
            expect(manifest_panel.get_by_role("button",name="Review MCP enable",exact=True)).to_be_enabled(timeout=15000)
            manifest_panel.get_by_role("button",name="Review MCP enable",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP enable",exact=True).click()
            manifest_panel.get_by_label("Reviewed tool",exact=True).select_option("record_read")
            manifest_panel.get_by_label("Exact record scope",exact=True).select_option("mango")
            manifest_panel.get_by_role("button",name="Review exact configured MCP read",exact=True).click()
            manifest_panel.get_by_role("button",name="Approve configured MCP call",exact=True).click()
            expect(manifest_panel.get_by_role("heading",name="Verified configured MCP read result",exact=True)).to_be_visible(timeout=15000)
            expect(manifest_panel.get_by_text("Browser generated mango",exact=False).last).to_be_visible()
            page.get_by_role("button",name="Review skill manifest").click()
            page.get_by_role("heading",name="Review this exact version").wait_for()
            page.get_by_role("button",name="Approve reviewed skill import").click()
            expect(page.get_by_text("Reviewed declarative skill version installed; no workflow executed.",exact=True)).to_be_visible()
            page.get_by_label("Installed version").select_option("review-notes@1.0.0")
            page.get_by_label("Run title").fill("Synthetic title")
            page.get_by_label("Run content").fill("Synthetic content")
            page.get_by_role("button",name="Preview reviewed skill workflow").click()
            page.get_by_role("heading",name="Exact steps — not executed").wait_for()
            page.get_by_role("button",name="Tasks",exact=False).first.click()
            page.get_by_role("heading",name="Local specialist workers").wait_for()
            page.get_by_label("Checklist items (one per line)").fill("Synthetic first\nSynthetic second")
            page.get_by_role("button",name="Schedule local specialist job").click()
            expect(page.get_by_text("Local job saved. Its run history reports actual completion.",exact=True)).to_be_visible()
            expect(page.get_by_text("completed",exact=True).first).to_be_visible(timeout=15000)
            expect(page.get_by_text('"item": "Synthetic first"',exact=False)).to_be_visible(timeout=15000)
            page.get_by_label("Checklist items (one per line)").fill("Future fixture")
            page.get_by_label("Delay in seconds (0–86400)").fill("120")
            page.get_by_role("button",name="Schedule local specialist job").click()
            page.get_by_role("button",name="Cancel specialist job").first.click()
            page.get_by_role("button",name="Confirm specialist cancellation").click()
            expect(page.get_by_text("Future occurrences disabled. Any running lease was invalidated.",exact=True)).to_be_visible()
            page.get_by_role("button",name="Lab",exact=True).click()
            page.get_by_role("heading",name="Live controlled browser").wait_for()
            page.get_by_role("button",name="Open live fixture").click()
            expect(page.get_by_alt_text("Actual controlled browser viewport")).to_be_visible(timeout=30000)
            page.get_by_label("Fixture sample text").fill("Synthetic real browser")
            page.get_by_role("button",name="Approved fixture fill").click()
            expect(page.get_by_text("Field value: Synthetic real browser",exact=True)).to_be_visible(timeout=15000)
            page.get_by_role("button",name="Take exclusive browser control").click()
            expect(page.get_by_text("Owner lease active; automation actions are denied.",exact=True)).to_be_visible()
            page.get_by_role("button",name="Owner click",exact=True).click()
            expect(page.get_by_text("Fixture detail",exact=False).first).to_be_visible()
            page.get_by_role("button",name="Reset owned fixture").click()
            page.get_by_role("button",name="Test blocked redirect").click()
            expect(page.get_by_text("Forbidden redirect was blocked by the controlled browser network boundary.",exact=True)).to_be_visible(timeout=15000)
            page.get_by_role("button",name="Return browser lease").click()
            expect(page.get_by_text("Owner lease returned. New fixture actions need explicit owner request.",exact=True)).to_be_visible()
            page.get_by_role("button",name="Close fixture").click()
            # Revocation is immediate; the notice requires the real worker to exit.
            expect(page.get_by_text("Controlled fixture closed.",exact=True)).to_be_visible(timeout=20000)
            expect(page.get_by_role("button",name="Open live fixture")).to_be_enabled()
            assert page.evaluate("()=>localStorage.length+sessionStorage.length")==0
            if os.getenv("MASTER_BROWSER_SCREENSHOT"):
                page.screenshot(path=os.environ["MASTER_BROWSER_SCREENSHOT"],full_page=True)
            browser.close()
        print("PASS actual integrated dashboard: resource snapshot, MCP stdio discovery/approval/read, reviewed skill install/preview, completed specialist and future cancellation, controlled Chromium screenshot/fill/lease/redirect/return/close.")
    finally:
        server.should_exit=True;thread.join(15);sock.close()
