"""Actual owner UI -> exact reviewed interactive offline app -> SHA download -> real browser clicks."""
import os,socket,sys,tempfile,threading,time,hashlib
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix="pa-v11-interactive-ui-") as temp:
 data=Path(temp);app=create_app(data/"private")
 sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
 url=f"http://127.0.0.1:{sock.getsockname()[1]}"
 server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
 th=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);th.start()
 try:
  for _ in range(150):
   if server.started:break
   time.sleep(.1)
  assert server.started
  with sync_playwright() as pw:
   headed=os.getenv("PERSONAL_AGENT_HEADED")=="1"
   browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=not headed,slow_mo=350 if headed else 0)
   page=browser.new_page(viewport={"width":1440,"height":900},accept_downloads=True)
   page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
   page.goto(url);page.get_by_label("Local access token").fill(app.state.engine.token);page.get_by_role("button",name="Connect securely").click()
   page.get_by_role("heading",name="What should I do?").wait_for()
   page.get_by_role("button",name="Workbench",exact=True).click()
   section=page.locator("section.panel").filter(has=page.get_by_role("heading",name="One-prompt generated calculator"))
   section.get_by_label("Generate interactive offline browser calculator",exact=False).check()
   section.get_by_role("button",name="Preview exact workflow").click()
   expect(section.get_by_role("heading",name="Exact approved HTML artifact",exact=False)).to_be_visible()
   section.get_by_role("button",name="Approve exact workflow and local commit").click()
   expect(section.get_by_role("heading",name="Verified actual output: 5")).to_be_visible(timeout=100000)
   expect(section.get_by_text("actual Chromium-tested typed inputs and clicks",exact=False)).to_be_visible()
   with page.expect_download(timeout=30000) as pending:
    section.get_by_role("button",name="Download SHA-verified HTML output").click()
   downloaded=pending.value;assert downloaded.suggested_filename=="verified-interactive-calculator.html"
   output=data/downloaded.suggested_filename;downloaded.save_as(output)
   artifact=browser.new_page(viewport={"width":1150,"height":700})
   external=[]
   artifact.on("request",lambda r:external.append(r.url) if r.url.startswith(("http:","https:")) else None)
   artifact.route("http**/*",lambda r:r.abort())
   artifact.goto(output.as_uri());artifact.get_by_role("heading",name="Generated offline calculator").wait_for()
   artifact.get_by_role("button",name="Calculate",exact=True).click();expect(artifact.locator("#result")).to_have_text("5")
   artifact.get_by_label("Left operand").fill("7");artifact.get_by_label("Right operand").fill("6")
   artifact.get_by_label("Operation").select_option("multiply")
   artifact.get_by_role("button",name="Calculate",exact=True).click();expect(artifact.locator("#result")).to_have_text("42")
   assert not external,external
   if os.getenv("INTERACTIVE_SCREENSHOT"):artifact.screenshot(path=os.environ["INTERACTIVE_SCREENSHOT"])
   browser.close()
  print("PASS actual Chrome approved interactive app, digest-verified UI download, direct offline browser click/type and result 42, no external requests")
 finally:
  server.should_exit=True;th.join(20);sock.close();assert not th.is_alive()
