import tempfile
import os
import json
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup, maintenance


class SkillsPagesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve()
        self.root=self.parent/"workspace"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        self.auth={"Authorization":"Bearer "+self.app.state.engine.token}

    def post(self,path,body):
        return self.client.post(path,headers=self.auth,json=body)

    def get(self,path):
        return self.client.get(path,headers=self.auth)

    def manifest(self,version,title="Synthetic skill"):
        return {"schema_version":1,"skill_id":"synthetic-notes","version":version,
                "title":title,"description":"Reviewed local note and reminder","steps":["note"]}

    def import_version(self,manifest):
        review=self.post("/api/custom-skills/review",manifest)
        self.assertEqual(review.status_code,200,review.text)
        return self.post("/api/custom-skills/import",
                         {"manifest":manifest,"approval_id":review.json()["approval_id"],"confirm":True})

    def state_review(self,version,enabled):
        return self.post("/api/custom-skills/synthetic-notes/"+version+"/state/review",{"enabled":enabled}).json()

    def state_apply(self,version,enabled,review):
        return self.post("/api/custom-skills/synthetic-notes/"+version+"/state/apply",
                         {"enabled":enabled,"approval_id":review["approval_id"],"confirm":True})

    def test_skill_upgrade_disable_dry_run_approval_and_restart(self):
        one=self.import_version(self.manifest("1.0.0")).json()
        two=self.import_version(self.manifest("1.1.0","Updated synthetic skill")).json()
        self.assertNotEqual(one["digest"],two["digest"])
        self.assertEqual(self.import_version(self.manifest("1.0.1")).status_code,409)
        self.assertEqual(self.import_version(self.manifest("1.1.0","Tampered version")).status_code,409)
        path="/api/custom-skills/synthetic-notes/1.0.0"
        values={"title":"Fixture agenda","body":"Synthetic review note"}
        test=self.post(path+"/test",values).json()
        self.assertTrue(test["tested"])
        self.assertFalse(test["executed"])
        self.assertEqual(test["test_count"],1)
        self.assertEqual(self.get("/api/dashboard").json()["tasks"],[])
        pending=self.state_review("1.0.0",False)
        self.assertEqual(self.state_apply("1.1.0",False,pending).status_code,403)
        self.assertEqual(self.state_apply("1.0.0",False,pending).status_code,200)
        self.assertEqual(self.state_apply("1.0.0",False,pending).status_code,403)
        self.assertEqual(self.post(path+"/preview",values).status_code,409)
        self.assertEqual(self.post(path+"/test",values).status_code,409)
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        skills={s["version"]:s for s in self.get("/api/custom-skills").json()["skills"]}
        self.assertFalse(skills["1.0.0"]["enabled"])
        self.assertEqual(skills["1.0.0"]["test_count"],1)
        self.assertEqual(skills["1.0.0"]["digest"],one["digest"])
        self.assertTrue(skills["1.1.0"]["enabled"])
        enable=self.state_review("1.0.0",True)
        self.assertEqual(self.state_apply("1.0.0",True,enable).status_code,200)
        preview=self.post(path+"/preview",values).json()
        self.assertFalse(preview["executed"])
        workflow=self.post("/api/workflows",{"steps":[{"text":x["text"]} for x in preview["steps"]],"idempotency_key":"synthetic-skill-run"})
        self.assertEqual(workflow.status_code,200,workflow.text)
        row=workflow.json()
        self.assertEqual(row["status"],"awaiting_approval")
        self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
        approved=self.post("/api/tasks/"+row["id"]+"/approve",{})
        self.assertEqual(approved.status_code,200)
        for _ in range(4): self.app.state.engine.tick()
        notes=list((self.root/"notes").glob("*.txt"))
        self.assertEqual(len(notes),1)
        self.assertIn("Synthetic review note",notes[0].read_text())
        self.post("/api/tasks/"+row["id"]+"/approve",{})
        self.app.state.engine.tick()
        self.assertEqual(len(list((self.root/"notes").glob("*.txt"))),1)

    def test_skill_state_aba_and_stop_invalidation(self):
        self.import_version(self.manifest("1.0.0"))
        stale=self.state_review("1.0.0",False)
        other=self.state_review("1.0.0",False)
        self.assertEqual(self.state_apply("1.0.0",False,other).status_code,200)
        self.assertEqual(self.state_apply("1.0.0",True,self.state_review("1.0.0",True)).status_code,200)
        self.assertEqual(self.state_apply("1.0.0",False,stale).status_code,403)
        pending=self.state_review("1.0.0",False)
        self.post("/api/stop",{})
        self.post("/api/resume",{})
        self.assertEqual(self.state_apply("1.0.0",False,pending).status_code,403)
        self.assertTrue(self.get("/api/custom-skills").json()["skills"][0]["enabled"])

    def _doc(self,artifact=None):
        blocks=[{"type":"heading","level":2,"text":"Synthetic heading"},
                {"type":"paragraph","text":"Literal <script>fixture</script> text"},
                {"type":"checklist","items":[{"text":"Review notes","done":False}]},
                {"type":"table","columns":["Item","Status"],"rows":[["A","Open"],["B",""]]}]
        if artifact:
            blocks.append({"type":"attachment","artifact_id":artifact,"label":"Local artifact"})
        return {"title":"Synthetic local page","blocks":blocks}

    def test_page_revision_attachment_comment_and_fresh_restart(self):
        response=self.post("/api/task",{"text":"document: Fixture report\nSynthetic body"})
        aid=response.json()["id"]
        initial=self._doc(aid)
        created=self.post("/api/local-pages",initial)
        self.assertEqual(created.status_code,200,created.text)
        page=created.json()
        pid=page["id"];path="/api/local-pages/"+pid
        self.assertEqual(page["current_revision"],1)
        self.assertEqual(self.client.get(path).status_code,401)
        update=self._doc(aid);update["blocks"][2]["items"][0]["done"]=True
        changed=self.client.put(path,headers=self.auth,json={"expected_revision":1,"document":update})
        self.assertEqual(changed.status_code,200,changed.text)
        self.assertEqual(changed.json()["current_revision"],2)
        self.assertEqual(self.client.put(path,headers=self.auth,json={"expected_revision":1,"document":initial}).status_code,409)
        self.assertFalse(self.get(path+"/revisions/1").json()["document"]["blocks"][2]["items"][0]["done"])
        self.assertEqual(self.post(path+"/comments",{"revision":2,"body":"Synthetic local comment"}).status_code,200)
        self.assertEqual(self.post(path+"/restore",{"expected_revision":2,"source_revision":1,"confirm":False}).status_code,409)
        restored=self.post(path+"/restore",{"expected_revision":2,"source_revision":1,"confirm":True}).json()
        self.assertEqual(restored["current_revision"],3)
        self.assertEqual(restored["restored_from"],1)
        self.assertFalse(restored["document"]["blocks"][2]["items"][0]["done"])
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        durable=self.get(path).json()
        self.assertEqual([h["revision"] for h in durable["history"]],[3,2,1])
        self.assertEqual(durable["comments"][0]["revision"],2)
        self.assertEqual(durable["comments"][0]["body"],"Synthetic local comment")
        self.assertEqual(durable["document"]["blocks"][-1]["artifact_id"],aid)

    def test_page_rejects_untyped_content_external_refs_and_stop(self):
        for invalid in (
            {"title":"Fixture","blocks":[{"type":"html","code":"<script>bad</script>"}]},
            {"title":"Fixture","blocks":[{"type":"attachment","artifact_id":"0"*32,"label":"Missing artifact"}]},
            {"title":"Fixture","blocks":[{"type":"table","columns":["A","B"],"rows":[["wrong"]]}]},
            {"title":"Fixture","blocks":[{"type":"paragraph","text":"password: example"}]},
        ):
            self.assertEqual(self.post("/api/local-pages",invalid).status_code,400)
        self.assertEqual(self.get("/api/local-pages").json()["pages"],[])
        row=self.post("/api/local-pages",self._doc()).json()
        self.post("/api/stop",{})
        self.assertEqual(self.client.put("/api/local-pages/"+row["id"],headers=self.auth,json={"expected_revision":1,"document":self._doc()}).status_code,409)
        self.assertEqual(self.post("/api/local-pages/"+row["id"]+"/comments",{"revision":1,"body":"No mutation"}).status_code,409)
        self.assertEqual(self.get("/api/local-pages/"+row["id"]).json()["current_revision"],1)

    def test_encrypted_backup_restores_versions_and_skill_status(self):
        self.import_version(self.manifest("1.0.0"))
        self.post("/api/custom-skills/synthetic-notes/1.0.0/test",{"title":"Fixture","body":"Review"})
        self.state_apply("1.0.0",False,self.state_review("1.0.0",False))
        pid=self.post("/api/local-pages",self._doc()).json()["id"]
        backup_path=self.parent/"backup.paos"
        receipt=backup.create_backup(self.root,backup_path,passphrase="synthetic-test-passphrase")
        target=self.parent/"restored"
        backup.restore_backup(backup_path,receipt["sha256"],target,passphrase="synthetic-test-passphrase")
        fresh=create_app(target);client=TestClient(fresh)
        auth={"Authorization":"Bearer "+fresh.state.engine.token}
        status=client.get("/api/custom-skills",headers=auth).json()["skills"][0]
        self.assertEqual(status["test_count"],1)
        self.assertFalse(status["enabled"])
        page=client.get("/api/local-pages/"+pid,headers=auth).json()
        self.assertEqual(page["document"]["title"],"Synthetic local page")
        self.assertTrue(fresh.state.engine.stopped())


    def test_selective_reset_fact_lineages_exact_scope(self):
        # Actual integrated fact API and linked source message, not a shadow schema.
        project=self.post("/api/projects",{"title":"Synthetic fact project","description":"Exact lineage reset"}).json()["id"]
        base="/api/projects/"+project
        initial=self.post(base+"/facts",{"key":"City","value":"Dubai","confirm":True})
        self.assertEqual(initial.status_code,200,initial.text)
        manual=self.post(base+"/facts",{"key":"Fruit","value":"Mango","confirm":True})
        self.assertEqual(manual.status_code,200,manual.text)
        manual_id=manual.json()["fact_id"]
        sid=self.post("/api/sessions",{"title":"Synthetic linked fact source"}).json()["id"]
        self.assertEqual(self.post(base+"/sessions",{"session_id":sid}).status_code,200)
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":""}):
            message=self.post("/api/sessions/"+sid+"/messages",{"text":"Corrected city is Muscat"}).json()["user"]["id"]
        corrected=self.post(base+"/facts",{"key":"City","value":"Muscat","mode":"correct","expected_revision":1,"source":"session","session_id":sid,"message_id":message,"reason":"Explicit correction","confirm":True})
        self.assertEqual(corrected.status_code,200,corrected.text)
        path=self.parent/"facts-backup.paos"
        backup.create_backup(self.root,path,passphrase="synthetic-test-passphrase")
        review=backup.preview_selective(self.root,"conversations")
        result=backup.confirm_selective(self.root,review["root_id"],"conversations",review["challenge"])
        self.assertEqual(result["scope"],"conversations")
        with self.app.state.engine.tx() as c:
            self.assertEqual([r[0] for r in c.execute("SELECT fact_id FROM project_fact_versions")],[manual_id])
        backup.create_backup(self.root,self.parent/"remaining-facts.paos",passphrase="synthetic-test-passphrase")
        review=backup.preview_selective(self.root,"memory")
        backup.confirm_selective(self.root,review["root_id"],"memory",review["challenge"])
        with self.app.state.engine.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM project_fact_versions").fetchone()[0],0)

    def test_native_loopback_http_restart_persists_skill_and_page(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        base=f"http://127.0.0.1:{port}"
        token=self.app.state.engine.token
        def http(path,body=None,method=None,authenticated=True):
            headers={"Authorization":"Bearer "+token} if authenticated else {}
            if body is not None: headers["Content-Type"]="application/json"
            req=urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,
                                       headers=headers,method=method)
            with opener.open(req,timeout=5) as response:
                return response.status,json.loads(response.read())
        def kill(proc):
            if proc.poll() is None:
                proc.terminate();proc.wait(timeout=8)
        def launch():
            code="import sys,os;sys.path.insert(0,os.getcwd());from local_agent.__main__ import main;sys.argv=['local_agent','--data-dir',sys.argv[1],'--port',sys.argv[2]];main()"
            env={k:v for k,v in os.environ.items() if not k.startswith("PERSONAL_AGENT_")}
            proc=subprocess.Popen([sys.executable,"-c",code,str(self.root),str(port)],
                                  cwd=Path(__file__).resolve().parents[2],env=env,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.addCleanup(lambda:kill(proc))
            for _ in range(80):
                if proc.poll() is not None:self.fail("Owned local process exited")
                try:
                    if http("/api/health",authenticated=False)[0]==200:return proc
                except OSError:pass
                time.sleep(.2)
            self.fail("Owned local process startup did not complete")
        first=launch()
        manifest=self.manifest("1.0.0")
        status,review=http("/api/custom-skills/review",manifest)
        self.assertEqual(status,200)
        status,result=http("/api/custom-skills/import",{"manifest":manifest,"approval_id":review["approval_id"],"confirm":True})
        self.assertEqual(status,200)
        status,result=http("/api/custom-skills/synthetic-notes/1.0.0/test",{"title":"Fixture","body":"Synthetic content"})
        self.assertEqual(result["test_count"],1)
        self.assertFalse(result["executed"])
        original=self._doc()
        status,page=http("/api/local-pages",original)
        self.assertEqual(status,200)
        path="/api/local-pages/"+page["id"]
        changed=self._doc();changed["blocks"][2]["items"][0]["done"]=True
        status,edited=http(path,{"expected_revision":1,"document":changed},"PUT")
        self.assertEqual(edited["current_revision"],2)
        status,comment=http(path+"/comments",{"revision":2,"body":"Synthetic persisted comment"})
        self.assertEqual(status,200)
        kill(first)
        second=launch()
        status,skills=http("/api/custom-skills")
        self.assertEqual(skills["skills"][0]["test_count"],1)
        status,current=http(path)
        self.assertEqual(current["current_revision"],2)
        self.assertTrue(current["document"]["blocks"][2]["items"][0]["done"])
        self.assertEqual(current["comments"][0]["body"],"Synthetic persisted comment")
        self.assertEqual(len(current["history"]),2)
        kill(second)
