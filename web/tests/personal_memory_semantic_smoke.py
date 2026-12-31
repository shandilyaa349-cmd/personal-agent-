"""Actual browser owner-approved personal memory and optional native semantic lane."""
import hashlib,os,shutil,socket,sys,tempfile,threading,time
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright,expect

source=Path(__file__).resolve().parents[2]
root=Path(os.environ.get("PERSONAL_AGENT_PACKAGE_ROOT",str(source))).resolve(strict=True)
sys.path.insert(0,str(root))
from local_agent.app import create_app
from local_agent import minilm_embedding as mini

with tempfile.TemporaryDirectory(prefix="personal-memory-semantic-browser-") as tmp:
    parent=Path(tmp);app=create_app(parent/"app");token=app.state.engine.token
    native=os.name=="nt" and bool(os.getenv("PERSONAL_AGENT_NATIVE_MINILM_DIR"))
    if native:
        cache=parent/"PersonalAgentOS-semantic-model";cache.mkdir();assets=Path(os.environ["PERSONAL_AGENT_NATIVE_MINILM_DIR"])
        for name in (mini.MODEL_NAME,mini.RUNTIME_NAME):shutil.copyfile(assets/name,cache/name)
        os.environ["PERSONAL_AGENT_EMBED_MODEL"]=""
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
            page=browser.new_page(viewport={"width":1440,"height":900})
            external=[]
            def route(r):
                if r.request.url.startswith(base+"/") or r.request.url.startswith("blob:"):r.continue_()
                else:external.append(r.request.url);r.abort()
            page.route("**/*",route)
            def post(path,body):
                r=page.request.post(base+path,headers=auth,data=body);assert r.ok,r.text();return r.json()
            page.goto(base);page.get_by_label("Local access token").fill(token);page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Memory",exact=True).click()
            panel=page.get_by_label("Personal fact reconciliation",exact=True)
            def assertion(value):
                panel.get_by_label("Record type").select_option("preference")
                panel.get_by_label("Named subject").fill("Favorite fruit")
                panel.get_by_label("Current value").fill(value)
                panel.get_by_role("button",name="Review personal fact",exact=True).click()
                expect(panel.get_by_role("heading",name="Confirm exact assertion")).to_be_visible()
                panel.get_by_role("button",name="Approve personal fact",exact=True).click()
            assertion("Apricot")
            expect(panel.get_by_text("Current: Apricot",exact=True)).to_be_visible()
            assertion("Plum")
            expect(panel.get_by_text("Unresolved assertion: Plum (revision 2)",exact=True)).to_be_visible()
            panel.get_by_role("button",name="Correct latest fact",exact=True).click()
            panel.get_by_label("Current value").fill("Plum");panel.get_by_label("Correction reason").fill("Owner updated preference")
            panel.get_by_role("button",name="Review personal fact",exact=True).click();panel.get_by_role("button",name="Approve personal fact",exact=True).click()
            expect(panel.get_by_text("Current: Plum",exact=True)).to_be_visible()
            facts=page.request.get(base+"/api/personal-facts",headers=auth).json()["facts"]
            assert facts[0]["revision"]==3 and not facts[0]["conflicts"]
            assert len(facts[0]["history"])==3 and facts[0]["active"]["source_state"]=="owner_assertion"
            page.get_by_label("Allow relevant saved facts in local chat prompts").check()
            page.get_by_role("button",name="Enable automatic memory",exact=True).click()
            expect(page.get_by_role("heading",name="Saved-memory personalization: On",exact=True)).to_be_visible()
            context=app.state.engine.personalized_chat_prompt("What is my favorite fruit?",2000)
            assert "Favorite fruit: Plum" in context and "Apricot" not in context
            if os.getenv("ARTIFACT_SCREENSHOT_DIR"):
                panel.scroll_into_view_if_needed();page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"personal-fact-correction.png"))
            if native:
                pid=post("/api/projects",{"title":"Synthetic semantic project"})["id"]
                match="The dealership sells inexpensive used automobiles."
                for name,text in (("vehicle.txt",match),("fruit.txt","Tropical mango orchards are irrigated.")):
                    task=post("/api/task",{"text":"workspace create: "+name+"\n"+text})
                    if task["status"]=="awaiting_approval":post("/api/tasks/"+task["id"]+"/approve",{})
                    selector={"kind":"workspace","path":name}
                    p=post("/api/projects/"+pid+"/documents/preview",selector)
                    post("/api/projects/"+pid+"/documents/index",{**selector,"expected_digest":p["source"]["digest"],"approval_id":p["approval_id"],"confirm":True})
                page.get_by_role("button",name="Workbench",exact=True).click()
                page.get_by_role("button",name="Refresh projects",exact=True).click()
                page.get_by_label("Existing project",exact=True).select_option(pid)
                page.get_by_label("Project retrieval query",exact=True).fill("affordable vehicle")
                page.get_by_label("Retrieval method",exact=True).select_option("semantic")
                page.get_by_role("button",name="Retrieve cited passages",exact=True).click()
                expect(page.get_by_text(match,exact=False)).to_be_visible(timeout=50000)
                expect(page.get_by_text("local_minilm_embeddings",exact=False)).to_be_visible()
                expect(page.get_by_text(hashlib.sha256(match.encode()).hexdigest(),exact=False).first).to_be_visible()
                if os.getenv("ARTIFACT_SCREENSHOT_DIR"):
                    page.get_by_label("Project retrieval query").scroll_into_view_if_needed()
                    page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"actual-semantic-retrieval.png"))
            assert not external,external
            browser.close()
        print("PASS: actual browser owner assertion -> visible conflict -> exact correction -> opt-in corrected context"+("; real MiniLM paraphrase/citation UI" if native else "; native semantic UI not requested")+"; no external browser requests.")
    finally:
        server.should_exit=True;thread.join(15);sock.close();assert not thread.is_alive()
