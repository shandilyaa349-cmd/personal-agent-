"""Registered document retrieval and fact reconciliation; real local files/restart."""
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import document_extract, local_embedding


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.app=create_app(self.root)
        self.client=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.a=self.post("/api/projects",{"title":"Project alpha"}).json()["id"]
        self.b=self.post("/api/projects",{"title":"Project beta"}).json()["id"]

    def post(self,path,body):return self.client.post(path,headers=self.h,json=body)
    def get(self,path):return self.client.get(path,headers=self.h)
    def base(self,pid=None):return "/api/projects/"+(pid or self.a)
    def task(self,text):
        result=self.post("/api/task",{"text":text})
        self.assertEqual(result.status_code,200,result.text)
        row=result.json()
        if row["status"]=="awaiting_approval":
            done=self.post("/api/tasks/"+row["id"]+"/approve",{})
            self.assertEqual(done.status_code,200,done.text)
            self.assertEqual(done.json()["status"],"completed",done.text)
        return row["id"]
    def workspace(self,path,text):
        self.task("workspace create: "+path+"\n"+text)
        return {"kind":"workspace","path":path}
    def preview(self,selector,pid=None):
        result=self.post(self.base(pid)+"/documents/preview",selector)
        self.assertEqual(result.status_code,200,result.text)
        self.assertFalse(result.json()["executed"])
        return result.json()
    def index_req(self,selector,review):
        return {**selector,"expected_digest":review["source"]["digest"],"approval_id":review["approval_id"],"confirm":True}
    def index(self,selector,pid=None):
        p=self.preview(selector,pid)
        result=self.post(self.base(pid)+"/documents/index",self.index_req(selector,p))
        self.assertEqual(result.status_code,200,result.text)
        return result.json()["document"]
    def search(self,query,pid=None,**kwargs):
        result=self.post(self.base(pid)+"/retrieve",{"query":query,**kwargs})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()
    def fact(self,key,value,pid=None,**kwargs):
        return self.post(self.base(pid)+"/facts",{"key":key,"value":value,"confirm":True,**kwargs})

    def test_actual_text_csv_scoped_citations_restart_and_no_cross_scope(self):
        text="Synthetic orchard checklist\nBanana supplier selection only."
        file=self.workspace("alpha/orchard.txt",text)
        other=self.workspace("beta/catalog.csv","Product,Region\nMango,North")
        a=self.index(file)
        self.index(other,self.b)
        self.assertEqual(self.post(self.base(self.b)+"/documents/preview",file).status_code,403)
        self.assertEqual(self.search("Mango")["matches"],[])
        self.assertEqual(self.search("orchard",self.b)["matches"],[])
        result=self.search("orchard")
        self.assertEqual(result["method"],"lexical_bm25")
        self.assertTrue(result["untrusted_content"])
        match=result["matches"][0];cite=match["citation"]
        actual=(self.root/"workspace/alpha/orchard.txt").read_bytes()
        self.assertEqual(cite["digest"],hashlib.sha256(actual).hexdigest())
        self.assertEqual(cite["document_id"],a["id"])
        self.assertEqual(cite["revision"],1)
        self.assertEqual(actual.decode()[cite["start_offset"]:cite["end_offset"]],match["text"])
        self.assertNotIn(b"Synthetic orchard checklist",(self.root/"agent.sqlite").read_bytes())
        self.task("remember: unrelated global marker")
        self.assertEqual(self.search("unrelated")["matches"],[])
        self.client=TestClient(create_app(self.root))
        self.assertEqual(self.search("orchard")["matches"][0]["citation"],cite)
        self.assertEqual(self.client.get(self.base()+"/documents").status_code,401)
        self.assertEqual(self.client.delete(self.base(self.b)+"/documents/"+a["id"]+"?confirm=true",headers=self.h).status_code,404)

    def test_registered_revision_staleness_tamper_and_exact_review(self):
        original=self.workspace("alpha/checklist.md","Original banana contract")
        a=self.index(original)
        rev=self.get("/api/workspace/revisions/history?path=alpha/checklist.md").json()
        draft=self.post("/api/workspace/revisions/preview",{"path":"alpha/checklist.md","expected_head_digest":rev["head"]["digest"],
                    "text":"Corrected mango contract"}).json()
        done=self.post("/api/workspace/revisions/approve",{"path":"alpha/checklist.md","expected_head_digest":draft["expected_head_digest"],
                          "approval_id":draft["approval_id"],"confirm":True})
        self.assertEqual(done.status_code,200,done.text)
        new={"kind":"workspace","path":done.json()["path"]}
        stale=self.search("banana")
        self.assertEqual(stale["matches"],[])
        self.assertEqual(stale["stale_documents"],1)
        old=self.search("banana",include_superseded=True)["matches"][0]
        self.assertEqual(old["citation"]["document_id"],a["id"])
        self.assertEqual(old["citation"]["head_revision"],2)
        current=self.index(new)
        self.assertEqual(current["revision"],2)
        self.assertEqual(self.search("mango")["matches"][0]["citation"]["revision"],2)
        self.assertEqual(self.post(self.base(self.b)+"/documents/preview",new).status_code,403)
        (self.root/"workspace"/new["path"]).write_text("Synthetic tampered")
        result=self.search("mango")
        self.assertEqual(result["matches"],[])
        self.assertGreaterEqual(result["unavailable_documents"],1)
        self.assertEqual(self.post(self.base()+"/documents/preview",new).status_code,409)
        # Unregistered actual disk file must not be readable even by name.
        (self.root/"workspace/unregistered.txt").write_text("Hidden marker")
        self.assertEqual(self.post(self.base()+"/documents/preview",{"kind":"workspace","path":"unregistered.txt"}).status_code,404)
        self.assertEqual(self.post(self.base()+"/documents/preview",{"kind":"workspace","path":"../memory.key"}).status_code,400)

    def test_actual_generated_docx_pdf_citations_and_safe_parser(self):
        d=self.task("document: Trade heading\nSynthetic cavendish buyer")
        p=self.task("pdf: Export heading\nSynthetic plantain (sample) and crate")
        docs=[self.index({"kind":"artifact","artifact_id":id}) for id in (d,p)]
        doc=self.search("cavendish")["matches"][0]
        pdf=self.search("plantain")["matches"][0]
        self.assertEqual(doc["citation"]["document_id"],docs[0]["id"])
        self.assertEqual(pdf["citation"]["document_id"],docs[1]["id"])
        self.assertEqual(doc["citation"]["offset_basis"],"generated_docx_paragraph_text_v1")
        self.assertEqual(pdf["citation"]["offset_basis"],"generated_pdf_literal_page_text_v1")
        self.assertEqual(pdf["citation"]["page"],1)
        self.assertIn("plantain (sample)",pdf["text"])
        actual=(self.root/"artifacts"/(p+".pdf")).read_bytes()
        self.assertEqual(pdf["citation"]["digest"],hashlib.sha256(actual).hexdigest())
        extracted,_,_=document_extract.extract("pdf",actual)
        self.assertEqual(extracted[pdf["citation"]["start_offset"]:pdf["citation"]["end_offset"]],pdf["text"])
        with self.assertRaises(ValueError):document_extract.extract("pdf",b"%PDF-1.4\nnot our generated file\n%%EOF\n")
        # Original artifact preserved after removing index.
        self.assertTrue(self.client.delete(self.base()+"/documents/"+docs[1]["id"]+"?confirm=true",headers=self.h).json()["source_preserved"])
        self.assertEqual((self.root/"artifacts"/(p+".pdf")).read_bytes(),actual)

    def test_multipage_generated_pdf_and_csv_inert_extraction(self):
        from local_agent.office_formats import pdf
        data=pdf("Synthetic page test","\n".join("Synthetic repeated line "+str(i) for i in range(65)))
        text,basis,ranges=document_extract.extract("pdf",data)
        self.assertEqual(basis,"generated_pdf_literal_page_text_v1")
        self.assertEqual([r[0] for r in ranges],[1,2])
        self.assertIn("Page 1 / 2",text)
        self.assertIn("Page 2 / 2",text)
        for chunk in document_extract.chunks(text,ranges):
            self.assertEqual(text[chunk["start_offset"]:chunk["end_offset"]],chunk["text"])
        formula="Item,Count\nBanana,=SUM(A1:A2)"
        self.index(self.workspace("alpha/formula.csv",formula))
        result=self.search("SUM")["matches"][0]
        self.assertIn("=SUM(A1:A2)",result["text"])
        self.assertEqual(result["citation"]["offset_basis"],"utf8_decoded_codepoint_v1")

    def test_approval_exact_project_path_replay_stop(self):
        a=self.workspace("alpha/a.txt","Alpha words")
        b=self.workspace("alpha/b.txt","Beta words")
        preview=self.preview(a)
        payload=self.index_req(a,preview)
        self.assertEqual(self.post(self.base(self.b)+"/documents/index",payload).status_code,403)
        self.assertEqual(self.post(self.base()+"/documents/index",{**payload,**b}).status_code,409)
        self.assertEqual(self.post(self.base()+"/documents/index",{**payload,"confirm":False}).status_code,409)
        self.assertEqual(self.post(self.base()+"/documents/index",payload).status_code,200)
        self.assertEqual(self.post(self.base()+"/documents/index",payload).status_code,403)
        pending=self.index_req(b,self.preview(b))
        self.post("/api/stop",{});self.post("/api/resume",{})
        self.assertEqual(self.post(self.base()+"/documents/index",pending).status_code,403)
        self.assertEqual(len(self.get(self.base()+"/documents").json()["documents"]),1)

    def test_fact_conflict_explicit_revision_correction_and_project_scope(self):
        initial=self.fact("Trade destination","Dubai").json()
        conflict=self.fact("Trade destination","Abu Dhabi").json()
        self.assertEqual(conflict["status"],"conflict_unresolved")
        self.assertEqual(conflict["active"]["value"],"Dubai")
        self.assertEqual(conflict["conflicts"][0]["value"],"Abu Dhabi")
        self.assertEqual(self.fact("Trade destination","Muscat",mode="correct",expected_revision=1,reason="Owner correction").status_code,409)
        corrected=self.fact("Trade destination","Muscat",mode="correct",expected_revision=2,reason="Owner correction").json()
        self.assertEqual(corrected["status"],"recorded")
        self.assertEqual(corrected["active"]["value"],"Muscat")
        self.assertEqual(len(corrected["history"]),3)
        self.assertFalse(corrected["verified_truth"])
        self.assertTrue(self.fact("Trade destination","Muscat").json()["duplicate"])
        self.assertEqual(self.get(self.base(self.b)+"/facts").json()["facts"],[])
        self.assertNotIn(b"Muscat",(self.root/"agent.sqlite").read_bytes())
        self.client=TestClient(create_app(self.root))
        self.assertEqual(self.get(self.base()+"/facts").json()["facts"][0]["revision"],3)
        self.assertEqual(self.client.delete(self.base(self.b)+"/facts/"+initial["fact_id"]+"?confirm=true",headers=self.h).status_code,404)

    def test_fact_exact_document_and_linked_user_citation(self):
        source=self.index(self.workspace("alpha/fact.txt","Buyer city is Dubai."))
        hit=self.search("Dubai")["matches"][0]["citation"]
        body={"source":"document","document_id":source["id"],"start_offset":hit["start_offset"],"end_offset":hit["end_offset"]}
        self.assertEqual(self.fact("City","Muscat",**body).status_code,400)
        self.assertEqual(self.fact("City","Dubai",self.b,**body).status_code,404)
        fact=self.fact("City","Dubai",**body).json()
        self.assertEqual(fact["active"]["source"]["quote"],"Buyer city is Dubai.")
        sid=self.post("/api/sessions",{"title":"Approved source"}).json()["id"]
        self.post(self.base()+"/sessions",{"session_id":sid})
        with patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"","PERSONAL_AGENT_OLLAMA_MODEL":""}):
            msg=self.post("/api/sessions/"+sid+"/messages",{"text":"Corrected city is Muscat"}).json()["user"]["id"]
        session={"source":"session","session_id":sid,"message_id":msg}
        self.assertEqual(self.fact("City","Muscat",self.b,**session).status_code,404)
        changed=self.fact("City","Muscat",mode="correct",expected_revision=1,reason="Explicit correction",**session).json()
        self.assertEqual(changed["active"]["source"]["quote"],"Muscat")
        self.assertEqual(changed["active"]["value"],"Muscat")
        self.client.delete(self.base()+"/documents/"+source["id"]+"?confirm=true",headers=self.h)
        self.assertEqual(self.get(self.base()+"/facts").json()["facts"][0]["history"][0]["source_state"],"source_unavailable")

    def test_semantic_unconfigured_no_fake_fallback_and_mock_boundary(self):
        self.index(self.workspace("alpha/search.txt","Synthetic mango orchard"))
        with patch.dict(os.environ,{"PERSONAL_AGENT_EMBED_MODEL":""}):
            r=self.post(self.base()+"/retrieve",{"query":"fruit","method":"semantic"})
            self.assertEqual(r.status_code,503)
            self.assertEqual(self.search("mango")["method"],"lexical_bm25")
        # Mock only the optional local embedding protocol, not semantic quality.
        name="nomic-embed-text:latest"; digest="a"*64
        calls=[]
        def handler(request):
            self.assertEqual(request.url.host,"127.0.0.1")
            self.assertEqual(request.url.port,11434)
            calls.append(request.url.path)
            if request.url.path=="/api/tags":
                return httpx.Response(200,json={"models":[{"name":name,"digest":digest}]})
            self.assertEqual(request.url.path,"/api/embed")
            import json
            payload=json.loads(request.content)
            self.assertFalse(payload["truncate"])
            return httpx.Response(200,json={"model":name,"embeddings":[[1.0,0.0] for _ in payload["input"]]})
        with patch.dict(os.environ,{"PERSONAL_AGENT_EMBED_MODEL":name}):
            scores,meta=local_embedding.similarity("synthetic query",["synthetic text"],lambda:None,
                                                  transport=httpx.MockTransport(handler))
        self.assertEqual(scores,[1.0])
        self.assertEqual(meta["digest"],digest)
        self.assertEqual(calls,["/api/tags","/api/embed","/api/tags"])
        with patch.dict(os.environ,{"PERSONAL_AGENT_EMBED_MODEL":"https://bad.example"}):
            with self.assertRaises(RuntimeError):local_embedding.configured_model()


if __name__=="__main__":unittest.main()
