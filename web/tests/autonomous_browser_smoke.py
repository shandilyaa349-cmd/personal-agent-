
"""Real isolated candidate Chromium acceptance: owner-reviewed typed DAG -> actual receipts."""
import json,os,socket,sys,tempfile,threading,time
from pathlib import Path
import httpx,uvicorn
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2]; sys.path.insert(0,str(ROOT))
from local_agent.app import create_app

with tempfile.TemporaryDirectory(prefix="personal-agent-v08-browser-") as temp:
    root=Path(temp)
    app=create_app(root)
    sock=socket.socket(); sock.bind(("127.0.0.1",0));sock.listen(32)
    port=sock.getsockname()[1];base=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(150):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1280,"height":900})
            page.route("**/*",lambda route:route.continue_() if route.request.url.startswith(base+"/") else route.abort())
            page.goto(base)
            page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Autonomous",exact=True).click()
            page.get_by_role("heading",name="Autonomous task runner").wait_for()
            page.get_by_label("Run title").fill("Synthetic v08 browser DAG")
            page.get_by_label("Exact input 1").fill("Synthetic reviewed note from actual browser")
            page.get_by_role("button",name="Add dependent step").click()
            page.get_by_label("Tool 2").select_option("checklist_builder")
            page.get_by_label("Exact input 2").fill("Verify source\nRecord result")
            page.get_by_role("button",name="Preview manual plan").click()
            page.get_by_role("heading",name="Exact proposed plan").wait_for()
            page.get_by_role("button",name="Queue reviewed plan").click()
            page.get_by_role("heading",name="Synthetic v08 browser DAG").wait_for()
            expect(page.get_by_text("Plan queued for explicit approval.",exact=False)).to_be_visible()
            # Confirm actual persisted pre-approval state, not just UI wording.
            with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+app.state.engine.token},trust_env=False) as owner:
                response=owner.get("/api/autonomous/runs");response.raise_for_status()
                run=response.json()["runs"][0];assert run["status"]=="awaiting_approval"
                assert all(s["attempts"]==0 for s in run["steps"])
                path="/api/autonomous/runs/"+run["id"]
                page.get_by_role("button",name="Review exact approval").click()
                page.get_by_role("button",name="Confirm exact autonomous approval").click()
                expect(page.get_by_text("completed",exact=True).first).to_be_visible(timeout=20000)
                result=owner.get(path);result.raise_for_status();completed=result.json()
                assert completed["status"]=="completed" and all(s["state"]=="completed" for s in completed["steps"])
                assert all(s["attempts"]==1 for s in completed["steps"])
                notes=[x for x in (root/"notes").glob("*.txt") if "Synthetic reviewed note from actual browser" in x.read_text()]
                assert len(notes)==1
                page.get_by_role("button",name="Settings",exact=True).click()
                page.get_by_role("heading",name="Local resources").wait_for()
                expect(page.get_by_text("Backend current / peak RAM",exact=True)).to_be_visible()
                expect(page.get_by_text("Active specialist workers",exact=True)).to_be_visible()
                resource=owner.get("/api/resources");resource.raise_for_status()
                assert resource.json()["process"]["peak_rss_bytes"]>0
            browser.close()
            print("PASS: actual owner dashboard typed DAG approval, real dependent execution, exact one note, resource telemetry.",flush=True)
    finally:
        server.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
