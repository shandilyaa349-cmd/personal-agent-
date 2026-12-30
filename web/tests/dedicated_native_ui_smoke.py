
"""Actual UI-to-dedicated native app acceptance, opt-in native Windows only."""
import os,socket,sys,tempfile,threading,time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app
if sys.platform!="win32" or os.getenv("PERSONAL_AGENT_NATIVE_COMPUTER_LIVE")!="1":
 print("SKIP: actual interactive Windows required");raise SystemExit(0)
with tempfile.TemporaryDirectory(prefix="personal-agent-v08-dedicated-ui-") as temp:
 data=Path(temp);app=create_app(data)
 sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
 url=f"http://127.0.0.1:{sock.getsockname()[1]}"
 srv=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
 th=threading.Thread(target=srv.run,kwargs={"sockets":[sock]},daemon=True);th.start()
 try:
  for _ in range(150):
   if srv.started:break
   time.sleep(.1)
  assert srv.started
  with sync_playwright() as pw:
   browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
   page=browser.new_page(viewport={"width":1280,"height":900})
   page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
   page.goto(url)
   page.get_by_label("Local access token").fill(app.state.engine.token)
   page.get_by_role("button",name="Connect securely").click()
   page.get_by_role("heading",name="What should I do?").wait_for()
   page.get_by_role("button",name="Lab",exact=True).click()
   page.get_by_role("button",name="Review dedicated Scratch Note launch").click()
   page.get_by_role("heading",name="Approve dedicated Scratch Note application").wait_for()
   expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_have_count(0)
   page.get_by_role("button",name="Approve Scratch Note launch").click()
   expect(page.get_by_text("Dedicated Scratch Note application · pinned owned process only",exact=True)).to_be_visible(timeout=20000)
   expect(page.get_by_alt_text("Actual owned Windows fixture client area")).to_be_visible()
   page.get_by_label("Scoped native action").select_option("navigate")
   page.get_by_label("Exact navigation destination").select_option("top")
   page.get_by_role("button",name="Plan exact observed action").click()
   page.get_by_role("button",name="Approve and verify native action").click()
   expect(page.get_by_text("Action did not produce a verified change.",exact=False)).to_be_visible()
   page.get_by_label("Exact navigation destination").select_option("bottom")
   page.get_by_role("button",name="Plan exact observed action").click()
   page.get_by_role("button",name="Approve and verify native action").click()
   expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible()
   page.get_by_label("Scoped native action").select_option("type")
   page.get_by_label("Approved non-sensitive text").fill("Synthetic dedicated UI note")
   page.get_by_role("button",name="Plan exact observed action").click()
   page.get_by_role("button",name="Approve and verify native action").click()
   expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible()
   page.get_by_label("Scoped native action").select_option("export")
   page.get_by_role("button",name="Plan exact observed action").click()
   page.get_by_role("button",name="Approve and verify native action").click()
   expect(page.get_by_text("Actual owned-control readback verified.",exact=True)).to_be_visible()
   assert (data/"workspace"/"scratch-note.txt").read_text()=="Synthetic dedicated UI note"
   page.get_by_role("button",name="Close owned computer fixture").click()
   expect(page.get_by_text("Owned native fixture closed.",exact=True)).to_be_visible()
   browser.close()
   print("PASS actual dedicated UI: explicit launch, no-change recovery, navigation, type, registered exact export, close.")
 finally:
  srv.should_exit=True;th.join(20);sock.close();assert not th.is_alive()
