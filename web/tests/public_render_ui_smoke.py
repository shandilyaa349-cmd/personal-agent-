"""Actual Chrome UI; public source is live only under explicit opt-in."""
import os,socket,sys,tempfile,threading,time,contextlib
from pathlib import Path
from unittest.mock import patch
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
from local_agent import browser_public_render
live=os.getenv("PERSONAL_AGENT_LIVE_PUBLIC_UI")=="1"
first="https://www.iana.org/domains/reserved" if live else "https://example.com/path"
second="https://www.iana.org/domains" if live else "https://example.com/next"
fixture=b'<html><head><title>Verified public source fixture</title></head><body><h1>Verified public source fixture</h1><p>Independent visible evidence for approved browsing and local rendering document.</p><a href="/next">Next document</a></body></html>'
with tempfile.TemporaryDirectory(prefix="public-render-ui-") as temp,contextlib.ExitStack() as stack:
 if not live:stack.enter_context(patch.object(browser_public_render,"fetch_public_document",side_effect=lambda url,*a,**k:(url,fixture)))
 app=create_app(Path(temp).resolve());token=app.state.engine.token
 sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32);url=f"http://127.0.0.1:{sock.getsockname()[1]}"
 srv=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
 thread=threading.Thread(target=srv.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
 try:
    for _ in range(120):
        if srv.started:break
        time.sleep(.1)
    assert srv.started
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=os.getenv("PERSONAL_AGENT_HEADED")!="1")
        page=browser.new_page(viewport={"width":1440,"height":900})
        page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") or r.request.url.startswith("data:") else r.abort())
        page.goto(url);page.get_by_label("Local access token").fill(token);page.get_by_role("button",name="Connect securely").click()
        page.get_by_role("heading",name="What should I do?").wait_for()
        page.get_by_role("button",name="Lab",exact=True).click()
        panel=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Rendered public HTTPS document"))
        panel.get_by_label("Exact public HTTPS URL").fill(first)
        panel.get_by_role("button",name="Preview read-only render scope").click()
        panel.get_by_role("heading",name="Approve exactly this destination").wait_for()
        panel.get_by_role("button",name="Approve exact public document render").click()
        snap=panel.get_by_alt_text("Verified isolated rendered snapshot of public document");expect(snap).to_be_visible(timeout=35000)
        assert snap.evaluate("(e)=>e.naturalWidth>0 && e.naturalHeight>0")
        panel.locator("button[title='"+second+"']").first.click()
        expect(panel.get_by_label("Exact public HTTPS URL")).to_have_value(second)
        panel.get_by_role("button",name="Preview read-only render scope").click()
        panel.get_by_role("heading",name="Approve exactly this destination").wait_for()
        panel.get_by_role("button",name="Approve exact public document render").click()
        expect(snap).to_be_visible(timeout=35000)
        assert snap.evaluate("(e)=>e.naturalWidth>0 && e.naturalHeight>0")
        expect(panel.get_by_text("Browser closed: true.",exact=False)).to_be_visible()
        if os.getenv("PUBLIC_RENDER_SCREENSHOT"):page.screenshot(path=os.environ["PUBLIC_RENDER_SCREENSHOT"],full_page=True)
        browser.close()
    print("PASS real Chrome approved public snapshot, screenshot and fresh-approved navigation ("+("LIVE public source" if live else "synthetic source fixture")+")")
 finally:
    srv.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
