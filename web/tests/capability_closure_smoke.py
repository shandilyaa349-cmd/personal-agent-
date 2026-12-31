
"""Actual integrated v0.9 dashboard -> owner-approved local capabilities."""
import os,socket,sys,tempfile,threading,time
from pathlib import Path
import httpx,uvicorn
from playwright.sync_api import sync_playwright,expect
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
with tempfile.TemporaryDirectory(prefix="personal-agent-v09-workbench-ui-") as temp:
 root=Path(temp);app=create_app(root)
 sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
 base=f"http://127.0.0.1:{sock.getsockname()[1]}"
 server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
 thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
 try:
  for _ in range(150):
   if server.started:break
   time.sleep(.1)
  assert server.started
  with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+app.state.engine.token},trust_env=False,timeout=10) as c:
   goal=c.post("/api/goals",json={"title":"Synthetic milestone goal","steps":[{"text":"note: Milestone synthetic result"}]});goal.raise_for_status();gid=goal.json()["id"]
   project=c.post("/api/projects",json={"title":"Synthetic retrieval project","description":"Scoped synthetic project"});project.raise_for_status();pid=project.json()["id"]
   file=c.post("/api/task",json={"text":"workspace create: qa-fruit.txt\nMango orchards require careful irrigation and sunlight."});file.raise_for_status()
   c.post("/api/tasks/"+file.json()["id"]+"/approve").raise_for_status()
   artifact=c.post("/api/task",json={"text":"document: Synthetic local attachment\nReviewed content"});artifact.raise_for_status()
   if artifact.json()["status"]=="awaiting_approval":c.post("/api/tasks/"+artifact.json()["id"]+"/approve").raise_for_status()
   assert c.get("/api/artifacts").json()["artifacts"]
   with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
    page=browser.new_page(viewport={"width":1360,"height":900})
    page.route("**/*",lambda r:r.continue_() if r.request.url.startswith(base+"/") else r.abort())
    page.goto(base);page.get_by_label("Local access token").fill(app.state.engine.token);page.get_by_role("button",name="Connect securely").click()
    page.get_by_role("heading",name="What should I do?").wait_for()
    page.get_by_role("button",name="Workbench",exact=True).click()
    page.get_by_role("heading",name="Local goal insights and proactive suggestions").wait_for()
    page.get_by_role("button",name="Generate signed audit snapshot").click()
    page.get_by_role("button",name="Verify local audit signature").click()
    expect(page.get_by_text("Audit export signature valid",exact=True)).to_be_visible()
    page.get_by_label("New connector identifier").fill("synthetic-reviewed-public")
    page.get_by_label("Connector repository owner").fill("example")
    page.get_by_label("Connector repository name").fill("demo")
    page.get_by_role("button",name="Preview declarative connector manifest").click()
    page.get_by_role("button",name="Approve connector installation").click()
    page.get_by_role("heading",name="synthetic-reviewed-public").wait_for()
    page.get_by_role("button",name="Preview metadata connector test").click()
    page.get_by_role("heading",name="Approve exact public connector test").wait_for()
    # Do not use external network in this browser CI; real live provider test
    # has its separate verified local evidence. Disable invalidates pending test.
    page.get_by_role("button",name="Disable connector").click()
    expect(page.get_by_role("button",name="Preview metadata connector test")).to_have_count(0)
    page.get_by_label("Existing goal").select_option(gid)
    page.get_by_label("Milestone title").fill("Complete first run")
    page.get_by_label("Optional next action").fill("Read milestone result")
    page.get_by_role("button",name="Add measurable milestone").click()
    page.get_by_role("heading",name="Complete first run").wait_for()
    page.get_by_label("Watch title",exact=True).fill("Synthetic note completion watch")
    page.get_by_label("Event kind").select_option("task_completed")
    page.get_by_label("Exact local suggestion").fill("Review completed synthetic task")
    page.get_by_role("button",name="Create watch for approval").click()
    page.get_by_role("button",name="Approve exact watch").wait_for()
    page.get_by_role("button",name="Approve exact watch").click()
    expect(page.get_by_role("button",name="Pause watch")).to_be_visible()
    c.post("/api/tasks/"+gid+"/approve").raise_for_status()
    deadline=time.monotonic()+15
    while time.monotonic()<deadline:
     g=c.get("/api/goal-insights/"+gid).json()
     if g["milestones"][0]["status"]=="achieved":break
     time.sleep(.15)
    assert g["completed_runs"]==1 and g["milestones"][0]["progress_percent"]==100
    page.get_by_role("button",name="Refresh local insights").click()
    expect(page.get_by_text("1/1 completed · 100% · achieved",exact=True)).to_be_visible()
    c.post("/api/task",json={"text":"note: Another completion"}).raise_for_status()
    for _ in range(50):
     if any(s["source_kind"]=="watch" for s in c.get("/api/local-suggestions").json()["suggestions"]):break
     time.sleep(.1)
    page.get_by_role("button",name="Refresh local insights").click()
    expect(page.get_by_text("Review completed synthetic task",exact=True).last).to_be_visible()
    page.get_by_role("button",name="Pause watch").click()
    expect(page.get_by_role("button",name="Resume watch explicitly")).to_be_visible()
    # Actual scope-bound generated project and trusted Git/child execution.
    page.get_by_role("heading",name="Reviewed local coding workbench").wait_for()
    page.get_by_role("button",name="Preview exact coding operation").click()
    page.get_by_role("button",name="Approve exact coding action").click()
    page.get_by_role("heading",name="Actual coding receipt").wait_for(timeout=20000)
    records=c.get("/api/coding-workbench/workspaces").json()["workspaces"];assert len(records)==1
    wid=records[0]["id"];record=c.get("/api/coding-workbench/workspaces/"+wid).json();assert record["last_receipt"]["initial_test"]["actual"]==5
    page.get_by_label("Registered coding workspace").select_option(wid)
    page.get_by_label("Scoped operation").select_option("edit")
    page.get_by_label("Arithmetic operation").select_option("multiply")
    page.get_by_label("Left integer").fill("4")
    page.get_by_label("Right integer").fill("7")
    page.get_by_role("button",name="Preview exact coding operation").click()
    page.get_by_role("button",name="Approve exact coding action").click()
    expect(page.get_by_role("heading",name="Actual coding receipt")).to_be_visible()
    for _ in range(50):
     if c.get("/api/coding-workbench/workspaces/"+wid).json()["spec"]["operation"]=="multiply":break
     time.sleep(.1)
    assert c.get("/api/coding-workbench/workspaces/"+wid).json()["spec"]["operation"]=="multiply"
    page.get_by_label("Scoped operation").select_option("test")
    page.get_by_role("button",name="Preview exact coding operation").click()
    page.get_by_role("button",name="Approve exact coding action").click()
    for _ in range(50):
     record=c.get("/api/coding-workbench/workspaces/"+wid).json()
     if record["last_receipt"]["action"]=="test":break
     time.sleep(.1)
    assert record["last_receipt"]["actual"]==28 and record["last_receipt"]["test"]=="passed"
    # Actual project-scoped document indexing and citation, no external inputs.
    page.get_by_label("Existing project").select_option(pid)
    page.get_by_label("Exact registered source").select_option("qa-fruit.txt")
    page.get_by_role("button",name="Preview exact document index").click()
    page.get_by_role("button",name="Approve exact document index").click()
    for _ in range(70):
     docs=c.get("/api/projects/"+pid+"/documents").json()["documents"]
     if docs:break
     time.sleep(.1)
    assert len(docs)==1
    page.get_by_label("Project retrieval query").fill("Mango irrigation")
    page.get_by_role("button",name="Retrieve cited passages").click()
    expect(page.get_by_text("Mango orchards require careful irrigation",exact=False)).to_be_visible()
    found=c.post("/api/projects/"+pid+"/retrieve",json={"query":"Mango irrigation","method":"lexical","limit":3,"include_superseded":False}).json()
    assert found["matches"] and found["matches"][0]["citation"]["digest"]==docs[0]["digest"]
    page.get_by_label("Fact key").fill("Primary crop")
    page.get_by_label("Fact value").fill("Mango")
    page.get_by_role("button",name="Confirm exact project fact").click()
    expect(page.get_by_text("Primary crop",exact=False)).to_be_visible()
    # Local typed page editor, immutable revision and comment through actual UI.
    page.get_by_role("button",name="Files",exact=True).click()
    page.get_by_label("Page title").fill("Synthetic local page")
    page.get_by_label("Paragraph text").fill("Initial approved paragraph")
    page.get_by_role("button",name="Save page revision").click()
    page.get_by_role("heading",name="Page history").wait_for()
    page.get_by_role("button",name="Add checklist").click()
    page.get_by_label("Checklist item 1").fill("Verify receipt")
    page.get_by_role("button",name="Add heading").click()
    page.get_by_label("Heading text").fill("Synthetic heading")
    page.get_by_role("button",name="Add tracker table").click()
    page.get_by_label("Row 1, Item").fill("Synthetic item")
    page.get_by_label("Row 1, Status").fill("Checked")
    page.get_by_role("button",name="Add registered attachment").click()
    page.get_by_label("Attachment label").fill("Synthetic attachment reference")
    page.get_by_role("button",name="Save page revision").click()
    page.get_by_role("button",name="View revision 2").wait_for()
    page.get_by_label("Comment for revision 2").fill("Synthetic page comment")
    page.get_by_role("button",name="Save local comment").click()
    expect(page.get_by_text("Revision 2: Synthetic page comment",exact=True)).to_be_visible()
    pages=c.get("/api/local-pages").json()["pages"];assert len(pages)==1
    stored=c.get("/api/local-pages/"+pages[0]["id"]).json()
    assert stored["current_revision"]==2 and stored["comments"][0]["body"]=="Synthetic page comment"
    assert {b["type"] for b in stored["document"]["blocks"]}=={"paragraph","checklist","heading","table","attachment"}
    page.get_by_role("button",name="View revision 1").click()
    page.get_by_role("button",name="Prepare restore as new revision").click()
    page.get_by_role("button",name="Confirm revision restore").click()
    page.get_by_role("button",name="View revision 3").wait_for()
    stored=c.get("/api/local-pages/"+pages[0]["id"]).json();assert stored["current_revision"]==3
    # Reviewed immutable skill lifecycle with actual local test count; no execution from dry run.
    page.get_by_role("button",name="Settings",exact=True).click()
    page.get_by_label("Skill ID").fill("synthetic-v09-notes")
    page.get_by_role("button",name="Review skill manifest").click()
    page.get_by_role("button",name="Approve reviewed skill import").click()
    page.get_by_label("Installed version").select_option("synthetic-v09-notes@1.0.0")
    page.get_by_label("Run title").fill("Synthetic dry run")
    page.get_by_label("Run content").fill("Exact reviewed content")
    before=len(list((root/"notes").glob("*.txt")))
    page.get_by_role("button",name="Test exact skill (dry run)").click()
    expect(page.get_by_text("1 successful dry-run tests",exact=False)).to_be_visible()
    assert len(list((root/"notes").glob("*.txt")))==before
    page.get_by_role("button",name="Review disable").click()
    page.get_by_role("button",name="Confirm skill state change").click()
    expect(page.get_by_text("Disabled",exact=True).first).to_be_visible()
    page.get_by_role("button",name="Review enable").click()
    page.get_by_role("button",name="Confirm skill state change").click()
    expect(page.get_by_text("Enabled",exact=True).first).to_be_visible()
    page.get_by_role("button",name="Prepare new version").click()
    expect(page.get_by_label("Version",exact=True)).to_have_value("1.0.1")
    page.get_by_role("button",name="Review skill manifest").click()
    page.get_by_role("button",name="Approve reviewed skill import").click()
    expect(page.get_by_label("Installed version").locator("option").filter(has_text="1.0.1")).to_have_count(1)
    skills=c.get("/api/custom-skills").json()["skills"]
    assert {x["version"] for x in skills if x["skill_id"]=="synthetic-v09-notes"}=={"1.0.0","1.0.1"}
    browser.close()
    print("PASS actual dashboard goal milestone + watch, local coding child/Git, scoped citation/fact, typed local page/version/comment/restore and skill test/disable/enable.",flush=True)
 finally:
  server.should_exit=True;thread.join(20);sock.close();assert not thread.is_alive()
