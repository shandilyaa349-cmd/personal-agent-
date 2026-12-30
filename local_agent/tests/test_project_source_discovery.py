"""Actual local artifact/approval tests with explicitly synthetic discovery transport fixtures."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import research,research_report_formats as formats
from local_agent.project_source_discovery import candidates


class SourceDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.client=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.a=self.post("/api/projects",{"title":"Project alpha"}).json()["id"]
        self.b=self.post("/api/projects",{"title":"Project beta"}).json()["id"]
        self.seed={"url":"https://example.org/about","question":"Find contact and product links"}
    def post(self,path,body):return self.client.post(path,headers=self.h,json=body)
    def get(self,path):return self.client.get(path,headers=self.h)
    def base(self,pid=None):return "/api/projects/"+(pid or self.a)
    def preview(self,kind,body,pid=None):
        result=self.post(self.base(pid)+"/"+kind+"/preview",body)
        self.assertEqual(result.status_code,200,result.text)
        self.assertFalse(result.json()["network_used"])
        return result.json()
    def fixture(self,url,deadline,should_stop,collect_links=False):
        # Transport fixture only; these are not live public company contacts.
        html=b"<html>Synthetic public source fixture</html>"
        base={"url":url,"title":"Synthetic source","excerpt":"Synthetic banana company 日本 contact details.",
              "fetched_at_utc":"2026-12-30T12:00:00+00:00","status":"fetched",
              "raw_body_sha256":hashlib.sha256(html).hexdigest(),"raw_body_bytes":len(html)}
        if collect_links:
            base["links"]=[
                {"href":"/contact","label":"Contact"},
                {"href":"/products","label":"Products"},
                {"href":"https://example.org/contact","label":"Duplicate"},
                {"href":"https://other.example.net/contact","label":"Other host"},
                {"href":"javascript:alert(1)","label":"Script"},
                {"href":"//example.org/ambiguous","label":"Protocol-relative"},
                {"href":"/contact?token=secret","label":"Query"},
                {"href":"/contact#people","label":"Fragment"},
                {"href":"../admin","label":"Dot path"},
                {"href":"/%2e%2e/private","label":"Encoded path"},
                {"href":"mailto:info@example.org","label":"Email link"},
                {"href":"/about","label":"Seed"}]
            base["links_truncated"]=False
        return base
    def discover(self,seed=None,pid=None):
        body=seed or self.seed;preview=self.preview("source-discoveries",body,pid)
        result=self.post(self.base(pid)+"/source-discoveries/run",{**body,"approval_id":preview["approval_id"],"confirm":True})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def test_seed_find_candidates_no_auto_follow_and_separate_report_approval(self):
        with patch("local_agent.research._research_single",side_effect=self.fixture) as network:
            found=self.discover()
            self.assertEqual(network.call_count,1)
            self.assertTrue(network.call_args.kwargs["collect_links"])
            self.assertEqual(found["status"],"fetched")
            self.assertFalse(found["followed_links"])
            self.assertEqual({x["url"] for x in found["candidates"]},{"https://example.org/contact","https://example.org/products"})
            self.assertTrue(all(x["status"]=="unfetched" and x["needs_new_approval"] for x in found["candidates"]))
            self.assertEqual(self.get(self.base(self.b)+"/source-discoveries/"+found["id"]).status_code,404)
            report={"company":"Synthetic company","prompt":"Research banana source",
                    "urls":["https://example.org/contact"],"formats":["xlsx","pdf","docx"],"discovery_id":found["id"]}
            self.assertEqual(self.post(self.base(self.b)+"/research-reports/preview",report).status_code,404)
            self.assertEqual(self.post(self.base()+"/research-reports/preview",{**report,"urls":["https://example.org/not-discovered"]}).status_code,403)
            preview=self.preview("research-reports",report)
            self.assertEqual(network.call_count,1)
            self.assertEqual(preview["scope"]["formats"],["xlsx","pdf","docx"])
            changed={**report,"formats":["xlsx"],"approval_id":preview["approval_id"],"confirm":True}
            self.assertEqual(self.post(self.base()+"/research-reports/run",changed).status_code,403)
            outcome=self.post(self.base()+"/research-reports/run",{**report,"approval_id":preview["approval_id"],"confirm":True})
            self.assertEqual(outcome.status_code,200,outcome.text)
            self.assertEqual(network.call_count,2)
            self.assertEqual(network.call_args.args[0],"https://example.org/contact")
            self.assertFalse(network.call_args.kwargs.get("collect_links",False))
        result=outcome.json()
        self.assertEqual(result["status"],"fetched",result)
        self.assertEqual(result["scope"]["discovery_id"],found["id"])
        self.assertEqual(result["scope"]["report_version"],2)
        self.assertEqual(len(result["sources"][0]["raw_body_sha256"]),64)
        path=self.base()+"/research-reports/"+result["id"]
        for kind in ("xlsx","pdf","docx"):
            verified=self.get(path+"/preview/"+kind)
            self.assertEqual(verified.status_code,200,verified.text)
            self.assertTrue(verified.json()["content_verified"])
            downloaded=self.get(path+"/download/"+kind)
            self.assertEqual(downloaded.status_code,200)
            self.assertEqual(hashlib.sha256(downloaded.content).hexdigest(),result["artifacts"][kind]["sha256"])
        doc=self.get(path+"/preview/docx").json()
        self.assertIn("日本",doc["text"])
        self.assertIn("Raw body SHA256",doc["text"])
        self.assertEqual(self.get(self.base(self.b)+"/research-reports/"+result["id"]+"/download/docx").status_code,404)
        self.assertEqual(self.post(self.base(self.b)+"/documents/preview",
                         {"kind":"artifact","artifact_id":result["artifacts"]["docx"]["id"]}).status_code,403)
        self.client=TestClient(create_app(self.root))
        self.assertEqual(self.get(self.base()+"/source-discoveries/"+found["id"]).json()["id"],found["id"])
        self.assertTrue(self.get(path+"/preview/docx").json()["content_verified"])

    def test_exact_seed_approval_scope_replay_and_stop(self):
        with patch("local_agent.research._research_single",side_effect=self.fixture) as network:
            p=self.preview("source-discoveries",self.seed)
            body={**self.seed,"approval_id":p["approval_id"],"confirm":True}
            self.assertEqual(self.post(self.base(self.b)+"/source-discoveries/run",body).status_code,403)
            self.assertEqual(self.post(self.base()+"/source-discoveries/run",{**body,"url":"https://example.org/changed"}).status_code,403)
            self.assertEqual(self.post(self.base()+"/source-discoveries/run",{**body,"confirm":False}).status_code,409)
            self.assertEqual(self.post(self.base()+"/source-discoveries/preview",{"url":"https://127.0.0.1"}).status_code,400)
            self.assertEqual(network.call_count,0)
            self.assertEqual(self.post(self.base()+"/source-discoveries/run",body).status_code,200)
            self.assertEqual(self.post(self.base()+"/source-discoveries/run",body).status_code,403)
            self.assertEqual(network.call_count,1)
        def stop_source(url,deadline,should_stop,collect_links=False):
            self.app.state.engine.set_stop(True);self.app.state.engine.set_stop(False)
            return self.fixture(url,deadline,should_stop,collect_links)
        with patch("local_agent.research._research_single",side_effect=stop_source):
            stopped=self.discover()
        self.assertEqual(stopped["status"],"cancelled")
        self.assertEqual(stopped["candidates"],[])
        self.assertNotIn("seed",stopped)
        report={"company":"Synthetic","prompt":"Research","urls":[self.seed["url"]],"discovery_id":stopped["id"]}
        self.assertEqual(self.post(self.base()+"/research-reports/preview",report).status_code,409)

    def test_actual_anchor_parser_inert_base_script_and_legacy_report_version(self):
        parser=research._Links()
        parser.feed('<html><head><base href="https://other.example.net/"><a href="/hidden">Head</a></head>'
                    '<body><script>var a="<a href=/script>bad</a>";</script><a href="/contact">Contact <b>us</b></a>'
                    '<a href="/about#team">Team</a><a href="https://other.example.net/contact">Offsite</a></body></html>')
        parser.close()
        selected,_=candidates({"url":"https://example.org/about","host":"example.org","question":"contact"},parser.items)
        self.assertEqual([r["url"] for r in selected],["https://example.org/contact"])
        self.assertEqual(selected[0]["label"],"Contact us")
        # Original artifact renderer retains v1 exact headers and body.
        scope={"company":"Synthetic","question":"Research","sources":["https://example.org/about"],"formats":["xlsx","pdf"]}
        sources=[{"id":"S1","url":scope["sources"][0],"status":"failed","note":"Not fetched"}]
        legacy=formats.render(scope,sources)
        self.assertEqual(legacy["rows"][0][8],"Excerpt SHA256")
        self.assertNotIn("Raw body SHA256",legacy["pdf_body"])
        self.assertTrue(formats.generate(legacy)["pdf"][1]["content_verified"])
        self.assertTrue(formats.generate(legacy)["xlsx"][1]["content_verified"])


if __name__=="__main__":unittest.main()
