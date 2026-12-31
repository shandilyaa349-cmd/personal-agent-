"""Real local Chromium + FastAPI acceptance; synthetic project and SKILL.md only.

Run against the integrated built web/out with CHROMIUM_PATH configured.
"""
import hashlib
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from local_agent.app import create_app


with tempfile.TemporaryDirectory(prefix="project-board-skill-ui-") as temp:
    base=Path(temp)
    source=create_app(base/"source")
    source_token={"Authorization":"Bearer "+source.state.engine.token}
    manifest={"schema_version":1,"skill_id":"portable-ui-skill","version":"1.0.0",
              "title":"Portable UI sample","description":"Generate one local note","steps":["note"]}
    with TestClient(source) as client:
        review=client.post("/api/custom-skills/review",headers=source_token,json=manifest)
        assert review.is_success,review.text
        result=client.post("/api/custom-skills/import",headers=source_token,
                           json={"manifest":manifest,"approval_id":review.json()["approval_id"],"confirm":True})
        assert result.is_success,result.text
        portable=client.get("/api/custom-skills/portable-ui-skill/1.0.0/markdown",headers=source_token)
        assert portable.is_success,portable.text
        data=portable.json()["markdown"].encode("utf-8")
    file=base/"SKILL.md";file.write_bytes(data)
    app=create_app(base/"target")
    token=app.state.engine.token;auth={"Authorization":"Bearer "+token}
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],
             log_level="warning",access_log=False,proxy_headers=False))
    worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],
                        headless=not bool(os.getenv("PROJECT_UI_HEADED_TEST")),args=["--disable-background-networking","--no-first-run"])
            page=browser.new_page(viewport={"width":1440,"height":1000},accept_downloads=True)
            external=[]
            def routing(r):
                if r.request.url.startswith(url+"/") or r.request.url.startswith("blob:"):r.continue_()
                else:external.append(r.request.url);r.abort()
            page.route("**/*",routing)
            def post(path,payload):
                r=page.request.post(url+path,headers=auth,data=payload);assert r.ok,r.text();return r.json()
            def get(path):
                r=page.request.get(url+path,headers=auth);assert r.ok,r.text();return r.json()
            a=post("/api/projects",{"title":"Browser Alpha"})["id"]
            b=post("/api/projects",{"title":"Browser Beta"})["id"]
            pin=post("/api/local-pages",{"title":"Board browser page",
                  "blocks":[{"type":"paragraph","text":"Scoped page marker"},
                            {"type":"checklist","items":[{"text":"Actual issue","done":False}]}]})
            goal=post("/api/goals",{"title":"Board browser goal","steps":[{"text":"note: Goal browser actual output"}]})
            post("/api/goal-insights/"+goal["id"]+"/milestones",{"title":"Goal browser milestone","target_completed":1})
            template=post("/api/projects/"+a+"/templates",{"title":"Browser template history",
                         "steps":[{"text":"note: First browser revision"}]})
            post("/api/projects/"+a+"/templates/"+template["id"]+"/revise",{"expected_revision":1,
                         "title":"Browser updated template","steps":[{"text":"note: Second browser revision"}]})
            page.goto(url)
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Settings",exact=True).click()
            skills=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Reviewed custom skills"))
            skills.get_by_label("Choose SKILL.md").set_input_files(str(file))
            expect(skills.get_by_label("Exact Markdown")).to_have_value(data.decode())
            skills.get_by_role("button",name="Review portable SKILL.md").click()
            skills.get_by_role("heading",name="Review exact portable skill").wait_for()
            expect(skills.get_by_text("Required local tools: local.note",exact=True)).to_be_visible()
            skills.get_by_role("button",name="Approve SKILL.md import").click()
            installed=skills.locator("article.record").filter(has_text="Portable UI sample / 1.0.0")
            expect(installed.get_by_text("Disabled",exact=True)).to_be_visible()
            assert get("/api/custom-skills")["skills"][0]["enabled"] is False
            with page.expect_download() as downloaded:
                installed.get_by_role("button",name="Export SKILL.md").click()
            saved=base/"exported-SKILL.md";downloaded.value.save_as(saved)
            assert saved.read_bytes()==data
            assert hashlib.sha256(saved.read_bytes()).hexdigest()==portable.json()["markdown_sha256"]
            installed.get_by_role("button",name="Review enable").click()
            skills.get_by_role("button",name="Confirm skill state change").click()
            expect(installed.get_by_text("Enabled",exact=True)).to_be_visible()
            skills.get_by_label("Installed version").select_option("portable-ui-skill@1.0.0")
            skills.get_by_label("Run title").fill("Browser reviewed note")
            skills.get_by_label("Run content").fill("Portable UI exact preview")
            skills.get_by_role("button",name="Test exact skill (dry run)").click()
            expect(skills.get_by_role("heading",name="Exact steps — not executed")).to_be_visible()
            assert get("/api/custom-skills")["skills"][0]["test_count"]==1
            assert len(list((base/"target"/"notes").glob("*.txt")))==0
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_label("Select project",exact=True).select_option(a)
            board=page.locator("section.record").filter(has=page.get_by_role("heading",name="Project board",exact=True))
            board.get_by_label("Choose owner local page").select_option(pin["id"])
            board.get_by_role("button",name="Review exact page revision").click()
            board.get_by_role("button",name="Confirm project link").click()
            expect(board.get_by_text("Board browser page",exact=True)).to_be_visible()
            board.get_by_label("Choose owner local goal").select_option(goal["id"])
            board.get_by_role("button",name="Review goal link").click()
            board.get_by_role("button",name="Confirm project link").click()
            expect(board.get_by_text("Goal browser milestone",exact=True)).to_be_visible()
            state=get("/api/projects/"+a+"/board")
            assert state["pages"][0]["digest"]==pin["digest"]
            assert state["goals"][0]["id"]==goal["id"]
            assert get("/api/projects/"+b+"/board")["pages"]==[]
            page.get_by_role("button",name="Inspect version history").click()
            expect(page.get_by_role("heading",name="Immutable workflow history")).to_be_visible()
            expect(page.get_by_text("note: First browser revision",exact=True)).to_be_visible()
            if os.getenv("PROJECT_UI_SCREENSHOT"):page.screenshot(path=os.environ["PROJECT_UI_SCREENSHOT"])
            page.get_by_label("Select project",exact=True).select_option(b)
            expect(board.get_by_text("Board browser page",exact=True)).to_have_count(0)
            expect(page.get_by_text("note: First browser revision",exact=True)).to_have_count(0)
            assert not external,external
            browser.close()
        print("PASS actual Chromium: portable SKILL.md file import disabled, independent exact export bytes, enable/dry run, scoped page and goal links, immutable workflow history and switched project isolation.")
    finally:
        server.should_exit=True;worker.join(10)
