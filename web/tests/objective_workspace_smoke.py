"""Actual integrated owner UI, durable objective, coding child and PDF preview."""
import hashlib, os, socket, sys, tempfile, threading, time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix="personal-agent-v10-objective-ui-") as temp:
    root=Path(temp);app=create_app(root)
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
    try:
        for _ in range(150):
            if server.started:break
            time.sleep(.1)
        assert server.started
        auth={"Authorization":"Bearer "+app.state.engine.token}
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1440,"height":900})
            page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(url+"/") else r.abort())
            first=page.request.post(url+"/api/projects",headers=auth,data={"title":"Synthetic project A"}).json()["id"]
            second=page.request.post(url+"/api/projects",headers=auth,data={"title":"Synthetic project B"}).json()["id"]
            def connect():
                page.goto(url)
                page.get_by_label("Local access token").fill(app.state.engine.token)
                page.get_by_role("button",name="Connect securely").click()
                page.get_by_role("heading",name="What should I do?").wait_for()
            connect()
            page.get_by_label("Project scope").select_option(first)
            page.get_by_label("Objective title (optional)").fill("Synthetic durable objective")
            page.get_by_label("What should the agent do?").fill("workflow: note: Synthetic durable note; checklist: Review|Verify; report: Synthetic evidence report")
            page.get_by_label("Notify me in the local suggestions feed",exact=False).check()
            page.get_by_role("button",name="Preview objective plan").click()
            page.get_by_role("button",name="Review and approve exact plan").wait_for()
            records=page.request.get(url+"/api/objectives",headers=auth).json()["objectives"]
            assert len(records)==1 and records[0]["project_id"]==first and records[0]["state"]=="awaiting_approval"
            rid=records[0]["id"];assert not list((root/"notes").glob("*.txt"))
            page.get_by_role("button",name="Review and approve exact plan").click()
            page.get_by_role("button",name="Confirm exact objective").click()
            page.get_by_role("button",name="Inbox",exact=True).click()
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                obj=page.request.get(url+"/api/objectives/"+rid,headers=auth).json()
                if obj["state"] in ("completed","failed","cancelled"):break
                page.wait_for_timeout(300)
            assert obj["state"]=="completed",obj
            assert obj["progress"]["completed"]==3
            suggestions=page.request.get(url+"/api/local-suggestions",headers=auth).json()["suggestions"]
            assert len([s for s in suggestions if s["source_id"]==rid and s["source_kind"]=="objective" and s["event_id"]=="terminal:completed"])==1
            assert any(f.read_text()=="Synthetic durable note" for f in (root/"notes").glob("*.txt"))
            assert obj["project_id"]==first
            generated=obj["steps"][-1]["result"]["artifact_id"]
            denied=page.request.post(url+"/api/projects/"+second+"/documents/preview",headers=auth,data={"kind":"artifact","artifact_id":generated})
            assert denied.status==403
            # Close the prior browser document; volatile token must be entered again.
            connect()
            page.get_by_role("button",name="Autonomous",exact=True).click()
            page.get_by_role("button",name="Synthetic durable objective: completed").click()
            expect(page.get_by_label("Selected objective evidence")).to_contain_text("Completed stages: 3 / 3")
            # Real UI typed input expansion and separate exact output review.
            page.get_by_label("Objective title (optional)").fill("Typed bound smoke")
            page.get_by_text("Typed checklist-to-note example",exact=True).click()
            page.get_by_label("First checklist item").fill("Check exact item")
            page.get_by_label("Second checklist item").fill("Verify exact item")
            page.get_by_label("Bound note prefix").fill("Approved bound note:")
            page.get_by_role("button",name="Preview typed input workflow").click()
            page.get_by_role("button",name="Review and approve exact plan").click()
            page.get_by_role("button",name="Confirm exact objective").click()
            expect(page.get_by_role("button",name="Review exact bound output")).to_be_visible(timeout=30000)
            assert not any("Approved bound note:" in f.read_text(encoding="utf-8") for f in (root/"notes").glob("*.txt"))
            page.get_by_role("button",name="Review exact bound output").click()
            expect(page.get_by_role("heading",name="Resolved exact local note (not executed)")).to_be_visible()
            page.get_by_role("button",name="Confirm exact bound output").click()
            expect(page.get_by_label("Selected objective evidence")).to_contain_text("Completed stages: 3 / 3",timeout=30000)
            bound=next(x for x in page.request.get(url+"/api/objectives",headers=auth).json()["objectives"] if x["title"]=="Typed bound smoke")
            actual=next(f.read_text(encoding="utf-8") for f in (root/"notes").glob("*.txt") if "Approved bound note:" in f.read_text(encoding="utf-8"))
            assert actual=="Approved bound note:\n1. Check exact item\n2. Verify exact item"
            assert hashlib.sha256(actual.encode()).hexdigest()==bound["steps"][2]["result"]["sha256"]
            assert bound["steps"][1]["result"]["binding_receipt"]["review_hash"]
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_label("Select project").select_option(first)
            rail=page.get_by_label("Assistant activity and artifact workspace")
            rail.get_by_role("button",name="Artifacts",exact=True).click()
            rail.get_by_label("Registered artifact or workspace text").select_option("artifact:"+generated)
            expect(rail.get_by_text("Verified file text preview",exact=False)).to_be_visible(timeout=15000)
            page.get_by_label("Select project").select_option(second)
            rail.get_by_role("button",name="Artifacts",exact=True).click()
            expect(rail.locator('option[value="artifact:'+generated+'"]')).to_have_count(0)
            expect(rail.get_by_text("Verified file text preview",exact=False)).to_have_count(0)
            # Real disposable child process and static generated HTML artifact.
            page.get_by_role("button",name="Workbench",exact=True).click()
            section=page.locator("section.panel").filter(has=page.get_by_role("heading",name="One-prompt generated calculator"))
            section.get_by_role("button",name="Preview exact workflow").click()
            section.get_by_role("button",name="Approve exact workflow and local commit").click()
            expect(section.get_by_role("heading",name="Verified actual output: 5")).to_be_visible(timeout=30000)
            section.get_by_label("Supported prompt").fill("fix calculator that multiplies 4 and 7; expected 28")
            section.get_by_role("button",name="Preview exact workflow").click()
            section.get_by_role("button",name="Approve exact workflow and local commit").click()
            expect(section.get_by_role("heading",name="Verified actual output: 28")).to_be_visible(timeout=30000)
            expect(section.get_by_text("Initial actual test: failed, result 5, requested 28.",exact=True)).to_be_visible()
            with page.expect_download() as pending:
                section.get_by_role("button",name="Download SHA-verified HTML output").click()
            html=pending.value.path().read_text(encoding="utf-8")
            assert "28" in html
            preview=browser.new_page();preview.route("**/*",lambda r:r.abort())
            preview.set_content(html)
            expect(preview.locator("body")).to_contain_text("28")
            preview.close()
            # Real generated PDF + registry-backed verified extraction in workspace.
            created=page.request.post(url+"/api/task",headers=auth,data={"text":"pdf: Synthetic PDF\nVerified local PDF content."}).json()
            assert created.get("status")=="awaiting_approval",created
            approved=page.request.post(url+"/api/tasks/"+created["id"]+"/approve",headers=auth).json()
            assert approved.get("status")=="completed",approved
            rows=page.request.get(url+"/api/artifacts",headers=auth).json()["artifacts"]
            pdf=next(a for a in rows if a["mime_type"]=="application/pdf")
            page.get_by_role("button",name="Files",exact=True).click()
            page.get_by_role("button",name="Artifacts",exact=True).click()
            page.get_by_label("Registered artifact or workspace text").select_option("artifact:"+pdf["id"])
            expect(page.get_by_text("Verified local PDF content.",exact=False).first).to_be_visible(timeout=15000)
            if os.getenv("DOT_WORKSPACE_SCREENSHOT"):page.screenshot(path=os.environ["DOT_WORKSPACE_SCREENSHOT"],full_page=True)
            browser.close()
        print("PASS actual integrated objective approval, durable conversation rejoin, project scope, real child test/fix, rendered static HTML and verified PDF workspace preview.")
    finally:
        server.should_exit=True;worker.join(15);sock.close();assert not worker.is_alive()
