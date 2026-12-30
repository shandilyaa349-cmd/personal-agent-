"""Real local report artifacts with explicitly synthetic source fixtures; no fake live evidence."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app


class ProjectReportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.app=create_app(self.root);self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.a=self.post("/api/projects",{"title":"Alpha project"}).json()["id"]
        self.b=self.post("/api/projects",{"title":"Beta project"}).json()["id"]
        self.body={"prompt":"Company: Synthetic Orchard\nResearch banana source evidence.\nhttps://example.org/about\nhttps://example.org/contact"}
    def post(self,path,body):return self.c.post(path,headers=self.h,json=body)
    def get(self,path):return self.c.get(path,headers=self.h)
    def base(self,pid=None):return "/api/projects/"+(pid or self.a)+"/research-reports"
    def preview(self,body=None,pid=None):
        r=self.post(self.base(pid)+"/preview",body or self.body)
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(r.json()["network_used"])
        return r.json()
    def run_report(self,body=None,pid=None):
        body=body or self.body;p=self.preview(body,pid)
        r=self.post(self.base(pid)+"/run",{**body,"approval_id":p["approval_id"],"confirm":True})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()
    def fixture(self,url,deadline,should_stop):
        # This is synthetic fixture data, not a claimed live business contact.
        if url.endswith("contact"):raise RuntimeError("synthetic unavailable source")
        return {"url":url,"title":"Synthetic source fixture","excerpt":
                "Synthetic banana company research. Published sales@example.org. Phone: +1 415 555 0100. Other unlabelled 123456.",
                "fetched_at_utc":"2026-12-30T12:00:00+00:00","status":"fetched","untrusted_content":True}

    def test_actual_xlsx_pdf_readback_scope_restart_no_fake_contacts(self):
        with patch("local_agent.research._research_single",side_effect=self.fixture) as fetch:
            result=self.run_report()
        self.assertEqual(fetch.call_count,2)
        self.assertEqual(result["status"],"partial",result)
        self.assertEqual(result["fetched_count"],1)
        first,second=result["sources"]
        self.assertEqual(first["email"]["value"],"sales@example.org")
        self.assertEqual(first["phone"]["value"],"+1 415 555 0100")
        self.assertEqual(second["status"],"failed")
        self.assertNotIn("email",second)
        self.assertEqual(first["excerpt_sha256"],hashlib.sha256(first["excerpt"].encode()).hexdigest())
        quote=first["evidence"];self.assertEqual(first["excerpt"][quote["start_offset"]:quote["end_offset"]],quote["text"])
        self.assertFalse(result["outreach_sent"])
        rid=result["id"];path=self.base()+"/"+rid
        xlsx=self.get(path+"/preview/xlsx")
        pdf=self.get(path+"/preview/pdf")
        self.assertEqual(xlsx.status_code,200,xlsx.text)
        self.assertEqual(pdf.status_code,200,pdf.text)
        self.assertTrue(xlsx.json()["content_verified"])
        self.assertEqual(xlsx.json()["formula_cells"],0)
        self.assertTrue(pdf.json()["content_verified"])
        self.assertIn("sales@example.org",pdf.json()["text"])
        self.assertEqual(xlsx.json()["rows"][0][2],"https://example.org/about")
        self.assertEqual(xlsx.json()["rows"][1][3],"failed")
        self.assertEqual(xlsx.json()["rows"][1][9],"")
        for kind,magic in (("xlsx",b"PK"),("pdf",b"%PDF")):
            actual=self.get(path+"/download/"+kind)
            self.assertEqual(actual.status_code,200,actual.text[:200])
            self.assertTrue(actual.content.startswith(magic))
            self.assertEqual(hashlib.sha256(actual.content).hexdigest(),result["artifacts"][kind]["sha256"])
            self.assertEqual(self.get(self.base(self.b)+"/"+rid+"/download/"+kind).status_code,404)
        self.assertEqual(self.get(self.base(self.b)+"/"+rid).status_code,404)
        self.assertEqual(self.get(self.base(self.b)).json()["reports"],[])
        self.assertEqual(self.post("/api/projects/"+self.b+"/documents/preview",
                                  {"kind":"artifact","artifact_id":result["artifacts"]["pdf"]["id"]}).status_code,403)
        self.assertEqual(self.post("/api/projects/"+self.a+"/documents/preview",
                                  {"kind":"artifact","artifact_id":result["artifacts"]["pdf"]["id"]}).status_code,200)
        self.assertNotIn(b"sales@example.org",(self.root/"agent.sqlite").read_bytes())
        self.c=TestClient(create_app(self.root))
        self.assertEqual(self.get(path).json()["id"],rid)
        self.assertTrue(self.get(path+"/preview/pdf").json()["content_verified"])
        artifact=self.root/"artifacts"/result["artifacts"]["xlsx"]["name"]
        artifact.write_bytes(b"tampered")
        self.assertEqual(self.get(path+"/preview/xlsx").status_code,409)
        self.assertEqual(self.get(path+"/download/xlsx").status_code,409)

    def test_exact_scope_approval_replay_and_invalid_source_no_network(self):
        with patch("local_agent.research._research_single",side_effect=self.fixture) as fetch:
            review=self.preview()
            self.assertEqual(fetch.call_count,0)
            payload={**self.body,"approval_id":review["approval_id"],"confirm":True}
            self.assertEqual(self.post(self.base(self.b)+"/run",payload).status_code,403)
            self.assertEqual(self.post(self.base()+"/run",{**payload,"confirm":False}).status_code,409)
            changed={**payload,"prompt":"Company: Synthetic Orchard\nNew question.\nhttps://example.org/about\nhttps://example.org/contact"}
            self.assertEqual(self.post(self.base()+"/run",changed).status_code,403)
            self.assertEqual(self.post(self.base()+"/preview",{"company":"Example","prompt":"Read http://example.org"}).status_code,400)
            self.assertEqual(self.post(self.base()+"/preview",{"company":"Example","prompt":"Read https://127.0.0.1/test"}).status_code,400)
            self.assertEqual(self.post(self.base()+"/preview",{"company":"Example","prompt":"Read https://example.org/path?secret=x"}).status_code,400)
            self.assertEqual(fetch.call_count,0)
            self.assertEqual(self.post(self.base()+"/run",payload).status_code,200)
            self.assertEqual(self.post(self.base()+"/run",payload).status_code,403)
            self.assertEqual(fetch.call_count,2)

    def test_stop_discards_inflight_blocks_following_source_and_artifacts(self):
        engine=self.app.state.engine
        def stop_fixture(url,deadline,should_stop):
            engine.set_stop(True);engine.set_stop(False)
            return self.fixture(url,deadline,should_stop)
        with patch("local_agent.research._research_single",side_effect=stop_fixture) as fetch:
            result=self.run_report()
        self.assertEqual(fetch.call_count,1)
        self.assertEqual(result["status"],"cancelled")
        self.assertTrue(result["network_used"])
        self.assertEqual(result["sources"],[])
        self.assertEqual(result["artifacts"],{"xlsx":None,"pdf":None})
        self.assertEqual(list((self.root/"artifacts").glob("*")),[])

    def test_all_failed_sources_report_no_evidence_and_unicode_nonfabrication(self):
        with patch("local_agent.research._research_single",side_effect=RuntimeError("synthetic failure")):
            failed=self.run_report()
        self.assertEqual(failed["status"],"failed")
        self.assertEqual(failed["fetched_count"],0)
        self.assertTrue(all(s["status"]=="failed" and "evidence" not in s for s in failed["sources"]))
        self.assertTrue(self.get(self.base()+"/"+failed["id"]+"/preview/xlsx").json()["content_verified"])
        def unicode_source(url,deadline,should_stop):
            return {"url":url,"title":"Unicode fixture","excerpt":"Banana 日本の会社 is source fixture.","fetched_at_utc":"2026-12-30T12:00:00+00:00","status":"fetched"}
        with patch("local_agent.research._research_single",side_effect=unicode_source):
            report=self.run_report({"company":"Synthetic","prompt":"Banana research","urls":["https://example.org/about"]})
        self.assertEqual(report["status"],"fetched")
        pdf=self.get(self.base()+"/"+report["id"]+"/preview/pdf").json()
        excel=self.get(self.base()+"/"+report["id"]+"/preview/xlsx").json()
        self.assertTrue(pdf["content_verified"])
        self.assertTrue(pdf["omissions"])
        self.assertIn("日本の会社",excel["rows"][0][6])
        self.assertNotIn("日本の会社",pdf["text"])

    def test_malformed_source_evidence_refused_and_auth(self):
        self.assertEqual(self.c.get(self.base()).status_code,401)
        self.assertEqual(self.c.post(self.base()+"/preview",json=self.body).status_code,401)
        # Server transport fixture returns mismatched URL: never treat it as fetched.
        def wrong(url,deadline,should_stop):
            return {"url":"https://example.net/other","title":"Mismatch","excerpt":"sales@example.net","fetched_at_utc":"2026-12-30T12:00:00Z","status":"fetched"}
        with patch("local_agent.research._research_single",side_effect=wrong):
            result=self.run_report()
        self.assertEqual(result["fetched_count"],0)
        self.assertEqual(result["status"],"failed")


if __name__=="__main__":unittest.main()
