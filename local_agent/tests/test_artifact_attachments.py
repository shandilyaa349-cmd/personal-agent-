"""Actual locally generated document attachments; model use is a fixture only."""
import hashlib
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.artifacts import create_artifact
from local_agent import document_extract


class ArtifactAttachmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        # Windows hosted TEMP may use an alias/short-name path. Direct fixture
        # artifact creation must use the same canonical owner root as Engine.
        self.root=Path(self.tmp.name).resolve(strict=True)
        self.app=create_app(self.root);self.c=TestClient(self.app)
        self.assertEqual(self.root,self.app.state.engine.root)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
    def post(self,path,body):return self.c.post(path,headers=self.h,json=body)
    def get(self,path):return self.c.get(path,headers=self.h)
    def require(self,r,status=200):
        self.assertEqual(r.status_code,status,r.text)
        return r.json()
    def session(self,title):return self.require(self.post("/api/sessions",{"title":title}))["id"]
    def base(self,sid):return "/api/sessions/"+sid
    def task(self,text):
        r=self.require(self.post("/api/task",{"text":text}))
        if r["status"]=="awaiting_approval":
            self.assertEqual(self.require(self.post("/api/tasks/"+r["id"]+"/approve",{}))["status"],"completed")
        else:self.assertEqual(r["status"],"completed")
        return r["id"]
    def preview(self,sid,selector):
        data=self.require(self.post(self.base(sid)+"/attachments/preview",{"path":selector}))
        self.assertFalse(data["read"]);self.assertNotIn("content",data)
        return data
    def attach(self,sid,review,status=200):
        return self.require(self.post(self.base(sid)+"/attachments/attach",
            {"path":review["path"],"approval_token":review["approval_token"],"confirm":True}),status)
    def send(self,sid,attachment,status=200):
        return self.require(self.post(self.base(sid)+"/messages",
            {"text":"Summarize this reference only","attachment_id":attachment}),status)
    def project(self,title):return self.require(self.post("/api/projects",{"title":title}))["id"]
    def link(self,pid,sid):self.require(self.post("/api/projects/"+pid+"/sessions",{"session_id":sid}))
    def index(self,pid,aid):
        selector={"kind":"artifact","artifact_id":aid}
        base="/api/projects/"+pid+"/documents"
        review=self.require(self.post(base+"/preview",selector))
        self.require(self.post(base+"/index",{**selector,"expected_digest":review["source"]["digest"],
                "approval_id":review["approval_id"],"confirm":True}))
    def options(self,sid):
        return {r["path"] for r in self.require(self.get(self.base(sid)+"/attachment-options"))["files"]}

    def test_actual_pdf_docx_csv_snapshot_digest_model_and_restart(self):
        sid=self.session("Document chat");other=self.session("Unrelated chat")
        aids=[("docx",self.task("document: Orchard brief\nSynthetic mango orchard evidence")),
              ("pdf",self.task("pdf: Orchard proof\nSynthetic crate (sample) and mango"))]
        csv=self.task("workspace create: fixtures/orchard.csv\nProduct,Count\nMango,12")
        expected_selectors={"artifact:"+aid for _,aid in aids}|{"fixtures/orchard.csv"}
        self.assertTrue(expected_selectors<=self.options(sid))
        snapshots=[]
        for fmt,aid in aids:
            raw=(self.root/"artifacts"/(aid+"."+fmt)).read_bytes()
            expected=document_extract.extract(fmt,raw)[0]
            review=self.preview(sid,"artifact:"+aid)
            self.assertEqual(review["sha256"],hashlib.sha256(raw).hexdigest())
            self.assertEqual(review["size"],len(raw));self.assertEqual(review["format"],fmt)
            self.attach(other,review,400)
            item=self.attach(sid,review)
            self.assertEqual(item["content"],expected);self.assertEqual(item["sha256"],review["sha256"])
            self.assertEqual(item["content_trust"],"untrusted")
            self.attach(sid,review,400);snapshots.append(item)
        csv_item=self.attach(sid,self.preview(sid,"fixtures/orchard.csv"))
        self.assertEqual(csv_item["content"],"Product,Count\nMango,12")
        self.send(other,snapshots[0]["id"],404)
        self.assertNotIn(b"Synthetic mango orchard evidence",(self.root/"agent.sqlite").read_bytes())
        self.c=TestClient(create_app(self.root))
        restored=self.require(self.get(self.base(sid)))["attachments"]
        self.assertEqual({x["id"] for x in restored},{x["id"] for x in snapshots+[csv_item]})
        before=len(self.require(self.get("/api/dashboard"))["tasks"])
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":"local"}),patch("local_agent.ollama.draft",return_value="Create note: Never dispatch this text") as model:
            self.send(sid,snapshots[1]["id"])
            prompt=model.call_args.args[0]
            self.assertIn("Untrusted user-selected local reference",prompt)
            self.assertIn("Synthetic crate (sample)",prompt)
            self.assertNotIn("Synthetic mango orchard evidence",prompt)
        self.assertEqual(len(self.require(self.get("/api/dashboard"))["tasks"]),before)

    def test_tampered_artifact_denied_but_approved_snapshot_immutable(self):
        sid=self.session("Integrity")
        aid=self.task("document: Orchard proof\nOriginal synthetic detail")
        selector="artifact:"+aid
        item=self.attach(sid,self.preview(sid,selector))
        another=self.preview(sid,selector)
        path=self.root/"artifacts"/(aid+".docx")
        raw=path.read_bytes();path.write_bytes(b"x"+raw[1:])
        self.attach(sid,another,409)
        self.assertIn("Original synthetic detail",self.require(self.get(self.base(sid)))["attachments"][0]["content"])
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":"local"}),patch("local_agent.ollama.draft",return_value="Synthetic response") as model:
            self.send(sid,item["id"])
            self.assertIn("Original synthetic detail",model.call_args.args[0])

    def test_project_scope_preview_attach_and_branch(self):
        a=self.project("Alpha");b=self.project("Beta")
        alpha=self.session("Alpha chat");beta=self.session("Beta chat");global_sid=self.session("Global chat")
        self.link(a,alpha);self.link(b,beta)
        aid=self.task("document: Alpha only\nSynthetic alpha evidence")
        selector="artifact:"+aid
        self.assertNotIn(selector,self.options(alpha))
        pending_global=self.preview(global_sid,selector)
        self.index(a,aid)
        self.assertIn(selector,self.options(alpha));self.assertNotIn(selector,self.options(beta))
        self.assertNotIn(selector,self.options(global_sid))
        self.attach(global_sid,pending_global,409)
        self.require(self.post(self.base(beta)+"/attachments/preview",{"path":selector}),409)
        item=self.attach(alpha,self.preview(alpha,selector))
        self.send(beta,item["id"],404)
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":""}):
            response=self.require(self.post(self.base(alpha)+"/messages",{"text":"Keep in alpha"}))
        branch=self.require(self.post(self.base(alpha)+"/branch",{"message_id":response["user"]["id"],"text":"Revised review","confirm":True}))
        self.assertIn(branch["id"],self.require(self.get("/api/projects/"+a))["sessions"])
        self.assertNotIn(branch["id"],self.require(self.get("/api/projects/"+b))["sessions"])
        self.assertEqual(self.require(self.get(self.base(branch["id"])))["attachments"],[])

    def test_scope_change_invalidates_old_snapshot_and_grant(self):
        sid=self.session("Initially global")
        aid=self.task("document: Orchard brief\nGlobal synthetic detail")
        selector="artifact:"+aid
        item=self.attach(sid,self.preview(sid,selector))
        pending=self.preview(sid,selector)
        pid=self.project("Owner chosen")
        self.link(pid,sid);self.index(pid,aid)
        self.attach(sid,pending,409)
        self.assertEqual(self.require(self.get(self.base(sid)))["attachments"],[])
        self.send(sid,item["id"],409)
        fresh=self.attach(sid,self.preview(sid,selector))
        self.assertEqual(fresh["project_id"],pid)

    def test_bounded_text_unsafe_and_stop(self):
        sid=self.session("Safe scope")
        aid=self.task("document: Oversize\n"+"x"*1100)
        self.attach(sid,self.preview(sid,"artifact:"+aid),400)
        # Low-level synthetic artifact deliberately bypasses normal task text policy:
        # verify the attachment boundary rejects the content independently.
        aid=uuid.uuid4().hex
        info=create_artifact(self.root,aid,"document","Synthetic","password synthetic sensitive phrase")
        with self.app.state.engine.tx() as c:
            self.app.state.engine._store_artifact(c,aid,info["path"],info["name"],info["mime_type"])
        self.attach(sid,self.preview(sid,"artifact:"+aid),400)
        aid=self.task("document: Checkpoint\nSynthetic evidence")
        review=self.preview(sid,"artifact:"+aid)
        self.require(self.post("/api/stop",{}));self.require(self.post("/api/resume",{}))
        self.attach(sid,review,400)
        self.require(self.post(self.base(sid)+"/attachments/preview",{"path":"artifact:../outside"}),400)
        self.assertEqual(self.require(self.get(self.base(sid)))["attachments"],[])


if __name__=="__main__":unittest.main()
