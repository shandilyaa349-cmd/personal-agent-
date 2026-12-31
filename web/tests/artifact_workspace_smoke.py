"""Actual local backend and Chrome: only synthetic generated documents."""
import csv,io,os,socket,sys,tempfile,threading,time
from pathlib import Path
import uvicorn
from playwright.sync_api import sync_playwright,expect
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from local_agent.app import create_app

with tempfile.TemporaryDirectory(prefix="artifact-workspace-test-") as temp:
    app=create_app(Path(temp));token=app.state.engine.token
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    url=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        auth={"Authorization":"Bearer "+token}
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=not bool(os.getenv("ARTIFACT_HEADED_TEST")),args=["--disable-background-networking","--no-first-run"])
            page=browser.new_page(viewport={"width":1440,"height":900})
            external=[]
            def route(r):
                if r.request.url.startswith(url+"/") or r.request.url.startswith("blob:"):r.continue_()
                else:external.append(r.request.url);r.abort()
            page.route("**/*",route)
            def run(text):
                resp=page.request.post(url+"/api/task",headers=auth,data={"text":text});assert resp.ok,resp.text()
                task=resp.json()
                if task["status"]=="awaiting_approval":
                    resp=page.request.post(url+"/api/tasks/"+task["id"]+"/approve",headers=auth,data={});assert resp.ok,resp.text()
                    task=resp.json()
                assert task["status"]=="completed",task
            run("pdf: Synthetic two-page artifact\n"+"\n".join(f"Row {i+1}: synthetic proof" for i in range(54)))
            csv_source='Item,Quantity,Notes\n"Item, one",2,"Hello\nworld"'
            run("workspace create: test/inventory.csv\n"+csv_source)
            page.goto(url)
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Files",exact=True).click()
            pdf=next(x for x in page.request.get(url+"/api/artifacts",headers=auth).json()["artifacts"] if x["mime_type"]=="application/pdf")
            page.locator("article.record").filter(has_text=pdf["name"]).get_by_role("button",name="Inspect",exact=True).click()
            rail=page.get_by_label("Assistant activity and artifact workspace")
            rail.get_by_text("Open browser PDF preview",exact=True).click()
            rail.get_by_text("Page 1 of 2 rendered",exact=True).wait_for(timeout=30000)
            canvas=rail.get_by_role("img",name="Rendered PDF page")
            expect(canvas).to_be_visible()
            def ink():
                return canvas.evaluate("""c=>{const a=c.getContext('2d').getImageData(0,0,c.width,c.height).data;let n=0;for(let i=0;i<a.length;i+=4)if(a[i]<180&&a[i+1]<180&&a[i+2]<180&&a[i+3]>0)n++;return n}""")
            assert ink()>300
            rail.get_by_role("button",name="Next page",exact=True).click()
            rail.get_by_text("Page 2 of 2 rendered",exact=True).wait_for(timeout=30000)
            assert ink()>300
            fit_width=canvas.bounding_box()["width"]
            rail.get_by_label("PDF zoom").select_option("150")
            rail.get_by_text("Page 2 of 2 rendered",exact=True).wait_for(timeout=30000)
            assert canvas.evaluate("c=>c.width")>612
            assert canvas.bounding_box()["width"]>fit_width*1.5
            assert rail.locator("iframe").count()==0
            if os.getenv("ARTIFACT_SCREENSHOT_DIR"):page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"pdf-canvas.png"))
            editor=page.locator("section.panel").filter(has=page.get_by_role("heading",name="Registered file revisions",exact=True))
            editor.get_by_label("Registered file",exact=True).select_option("test/inventory.csv")
            expect(editor.get_by_label("Cell A2")).to_have_value("Item, one")
            expect(editor.get_by_label("Cell C2")).to_have_value("Hello\nworld")
            editor.get_by_label("Cell B2").fill("9")
            editor.get_by_role("button",name="Add CSV row").click()
            editor.get_by_label("Cell A3").fill('Quoted "name"')
            editor.get_by_label("Cell B3").fill("4")
            editor.get_by_label("Cell C3").fill("Literal, text")
            editor.get_by_role("button",name="Preview immutable revision").click()
            exact=editor.get_by_role("heading",name="Approve exact new version")
            expect(exact).to_be_visible()
            expect(editor.get_by_label("Exact revision diff")).to_contain_text("9")
            assert editor.locator(".diff-add").count()>0
            expect(editor.get_by_label("Exact revision diff")).to_contain_text("No newline at end of file")
            assert any(line.startswith("+") and '"Item, one",9,"Hello' in line for line in editor.get_by_label("Exact revision diff").inner_text().splitlines())
            before=page.request.get(url+"/api/workspace/revisions/history",headers=auth,params={"path":"test/inventory.csv"}).json()
            assert before["head_text"]==csv_source and before["head"]["revision"]==1
            if os.getenv("ARTIFACT_SCREENSHOT_DIR"):
                editor.scroll_into_view_if_needed();page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"csv-grid-diff.png"))
            editor.get_by_role("button",name="Approve create revision").click()
            editor.get_by_text("Verified new immutable revision",exact=False).wait_for()
            after=page.request.get(url+"/api/workspace/revisions/history",headers=auth,params={"path":"test/inventory.csv"}).json()
            assert after["head"]["revision"]==2 and len(after["versions"])==2
            assert list(csv.reader(io.StringIO(after["head_text"])))==[["Item","Quantity","Notes"],["Item, one","9","Hello\nworld"],['Quoted "name"',"4","Literal, text"]]
            editor.get_by_label("Restore an older revision (optional)").select_option("1")
            editor.get_by_role("button",name="Preview immutable revision").click()
            editor.get_by_role("button",name="Approve create revision").click()
            editor.get_by_text("Verified new immutable revision",exact=False).wait_for()
            restored=page.request.get(url+"/api/workspace/revisions/history",headers=auth,params={"path":"test/inventory.csv"}).json()
            assert restored["head"]["revision"]==3 and restored["head_text"]==csv_source and len(restored["versions"])==3
            assert not external,external
            browser.close()
        print("PASS: actual two-page PDF canvas pixels, page change and zoom; scoped CSV edit, exact approval diff, original unchanged before approval, immutable version and restore; no external requests")
    finally:
        server.should_exit=True;worker.join(15);sock.close();assert not worker.is_alive()
