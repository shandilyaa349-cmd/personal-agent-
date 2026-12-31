"""Real browser import/review/index/download against a disposable local app.

Set CHROMIUM_PATH and build web/out. Optional PERSONAL_AGENT_PACKAGE_ROOT selects
the exact extracted candidate; run this script with that package's Python and
a separately available browser QA dependency path. On an authorized Windows
device, PERSONAL_AGENT_NATIVE_OCR_TEST=1 also checks the real en-US OCR upload.
"""
import hashlib,io,os,socket,sys,tempfile,threading,time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright,expect

source=Path(__file__).resolve().parents[2]
root=Path(os.environ.get("PERSONAL_AGENT_PACKAGE_ROOT",str(source))).resolve(strict=True)
sys.path.insert(0,str(root))
from local_agent.app import create_app
from local_agent.office_formats import pdf

with tempfile.TemporaryDirectory(prefix="project-import-browser-") as tmp:
    data_root=Path(tmp)/"app"
    app=create_app(data_root);token=app.state.engine.token
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    base=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        auth={"Authorization":"Bearer "+token}
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=not bool(os.getenv("PERSONAL_AGENT_HEADED")),args=["--disable-background-networking","--no-first-run"])
            page=browser.new_page(viewport={"width":1440,"height":900},accept_downloads=True)
            external=[]
            def route(r):
                if r.request.url.startswith(base+"/") or r.request.url.startswith("blob:"):r.continue_()
                else:external.append(r.request.url);r.abort()
            page.route("**/*",route)
            def project(title):
                response=page.request.post(base+"/api/projects",headers=auth,data={"title":title})
                assert response.ok,response.text();return response.json()["id"]
            a=project("Synthetic import alpha");b=project("Synthetic import beta")
            def records(pid):
                return page.request.get(base+"/api/projects/"+pid+"/imports",headers=auth).json()["imports"]
            page.goto(base)
            page.get_by_label("Local access token").fill(token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Projects",exact=True).click()
            page.get_by_label("Select project",exact=True).select_option(a)
            panel=page.get_by_label("Import project documents",exact=True)
            expect(panel).to_be_visible()
            def upload(name,body,mime,word,expected,page_number):
                old=len(records(a));digest=hashlib.sha256(body).hexdigest()
                panel.get_by_label("Select a file",exact=True).set_input_files({"name":name,"mimeType":mime,"buffer":body})
                panel.get_by_role("button",name="Review selected file",exact=True).click()
                review=panel.get_by_role("heading",name="Review exact import")
                expect(review).to_be_visible()
                expect(panel.get_by_text(digest,exact=True)).to_be_visible()
                assert len(records(a))==old
                panel.get_by_role("button",name="Approve import",exact=True).click()
                panel.get_by_text("Exact selected bytes registered locally.",exact=False).wait_for(timeout=30000)
                saved=[r for r in records(a) if r["name"]==name]
                assert len(saved)==1 and saved[0]["digest"]==digest
                record=panel.locator(".goal-box").filter(has=page.get_by_role("heading",name=name,exact=True))
                record.get_by_role("button",name="Review search index",exact=True).click()
                expect(panel.get_by_role("heading",name="Review project index",exact=True)).to_be_visible()
                panel.get_by_role("button",name="Approve imported index",exact=True).click()
                panel.get_by_text("Project text index created.",exact=False).wait_for(timeout=30000)
                panel.get_by_label("Search project text (lexical)",exact=True).fill(word)
                panel.get_by_role("button",name="Search indexed content",exact=True).click()
                # Machine-derived excerpt and exact source readback, no simulated progress.
                expect(panel.locator("pre").filter(has_text=expected)).to_be_visible(timeout=30000)
                hits=page.request.post(base+"/api/projects/"+a+"/retrieve",headers=auth,data={"query":word}).json()["matches"]
                hit=next(h for h in hits if h["citation"]["digest"]==digest)
                assert hit["citation"]["page"]==page_number and expected in hit["text"]
                with page.expect_download() as event:record.get_by_role("button",name="Download exact original",exact=True).click()
                download=event.value;target=Path(tmp)/("download-"+name);download.save_as(target)
                assert target.read_bytes()==body and download.suggested_filename==name
                return saved[0]["import_id"]
            text=b"Synthetic apricot orchard browser acceptance."
            first=upload("SyntheticNotes.txt",text,"text/plain","apricot","Synthetic apricot orchard browser acceptance.",None)
            from pypdf import PdfReader,PdfWriter
            original=pdf("Synthetic document","\n".join("Ordinary compressed line "+str(i) for i in range(65))+"\nUnique guavainspector")
            writer=PdfWriter()
            for p in PdfReader(io.BytesIO(original)).pages:writer.add_page(p).compress_content_streams()
            buf=io.BytesIO();writer.write(buf)
            upload("CompressedEvidence.pdf",buf.getvalue(),"application/pdf","guavainspector","Unique guavainspector",2)
            native=os.name=="nt" and os.getenv("PERSONAL_AGENT_NATIVE_OCR_TEST")=="1"
            if native:
                img=(source/"local_agent"/"tests"/"fixtures"/"synthetic-ocr.png").read_bytes()
                upload("SyntheticOCR.png",img,"image/png","MANGO","MANGO ORCHARD SYNTHETIC 123",1)
            if os.getenv("ARTIFACT_SCREENSHOT_DIR"):
                panel.scroll_into_view_if_needed();page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"project-import-evidence.png"))
            page.get_by_label("Select project",exact=True).select_option(b)
            expect(page.get_by_text("No imported files in this project.",exact=True)).to_be_visible()
            assert not records(b)
            assert page.request.get(base+"/api/projects/"+b+"/imports/"+first+"/download",headers=auth).status==404
            assert not external,external
            browser.close()
        print("PASS: exact browser file selection -> project-scoped review/registration -> separate index review -> cited text + compressed PDF"+(" + actual local Windows OCR" if native else "")+" -> exact downloaded bytes; second project isolated; no external requests.")
    finally:
        server.should_exit=True;thread.join(15);sock.close();assert not thread.is_alive()
