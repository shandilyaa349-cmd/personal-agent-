from pathlib import Path
import tempfile,unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup,maintenance
class BatchTests(unittest.TestCase):
 def setUp(self):
    self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
    self.root=Path(self.temp.name).resolve()/"disposable";maintenance.initialize_disposable(self.root)
    self.app=create_app(self.root);self.c=TestClient(self.app);self.h={"Authorization":"Bearer "+self.app.state.engine.token}
    self.base="/api/projects/"+self.post("/api/projects",{"title":"Batch fixture"}).json()["id"]+"/research-reports"
    self.prompt="Question: Find company status and registered activity\n"+"\n".join(f"Firm {chr(65+i)} | https://example.org/company/{chr(65+i)}" for i in range(20))
 def post(self,path,body):return self.c.post(path,json=body,headers=self.h)
 def test_exact_twenty_rows_source_mapping_partial_failures_backup(self):
    seen=[]
    def fetch(url,deadline,should_stop):
        seen.append(url)
        if url.endswith("/T"):raise RuntimeError("Fixture denied")
        label="Firm "+url[-1]
        return {"url":url,"title":label+" - official fixture","excerpt":"Company status fixture; registered activity. "+label,"fetched_at_utc":"2026-12-30T00:00:00Z","status":"fetched"}
    with patch("local_agent.research._research_single",side_effect=fetch):
        p=self.post(self.base+"/batch/preview",{"prompt":self.prompt});self.assertEqual(p.status_code,200,p.text)
        self.assertFalse(p.json()["network_used"]);self.assertEqual(seen,[])
        a=p.json()["approval_id"]
        self.assertEqual(self.post(self.base+"/batch/run",{"prompt":self.prompt.replace("Firm B","Different Firm"),"approval_id":a,"confirm":True}).status_code,403)
        self.assertEqual(seen,[])
        run=self.post(self.base+"/batch/run",{"prompt":self.prompt,"approval_id":a,"confirm":True})
        # Exact mismatched attempts may invalidate a review; get a fresh review if needed.
        if run.status_code!=200:
            a=self.post(self.base+"/batch/preview",{"prompt":self.prompt}).json()["approval_id"]
            run=self.post(self.base+"/batch/run",{"prompt":self.prompt,"approval_id":a,"confirm":True})
        self.assertEqual(run.status_code,200,run.text);j=run.json()
    self.assertEqual(len(seen),20);self.assertEqual(j["fetched_count"],19);self.assertEqual(j["requested_count"],20)
    self.assertEqual(j["status"],"partial");self.assertFalse(j["outreach_sent"])
    self.assertEqual(j["sources"][-1]["status"],"failed")
    self.assertNotIn("excerpt",j["sources"][-1])
    self.assertEqual(j["sources"][0]["company_label"],"Firm A")
    self.assertTrue(j["sources"][0]["label_in_page_title"])
    path=self.base+"/"+j["id"]
    view=self.c.get(path+"/preview/xlsx",headers=self.h);self.assertEqual(view.status_code,200,view.text)
    self.assertTrue(view.json()["content_verified"]);self.assertEqual(len(view.json()["rows"]),20)
    self.assertEqual(view.json()["rows"][0][0],"Firm A")
    self.assertEqual(view.json()["rows"][-1][0],"Firm T")
    self.assertEqual(view.json()["formula_cells"],0)
    xls=self.c.get(path+"/download/xlsx",headers=self.h);self.assertEqual(xls.status_code,200)
    alt="/api/projects/"+self.post("/api/projects",{"title":"other"}).json()["id"]+"/research-reports/"+j["id"]
    self.assertEqual(self.c.get(alt+"/download/xlsx",headers=self.h).status_code,404)
    target=self.root.parent/"batch.paos";receipt=backup.create_backup(self.root,target,passphrase="synthetic safe batch password")
    dest=self.root.parent/"restored";backup.restore_backup(target,receipt["sha256"],dest,passphrase="synthetic safe batch password")
    restored=create_app(dest);c=TestClient(restored);h={"Authorization":"Bearer "+restored.state.engine.token}
    self.assertEqual(c.get(path+"/download/xlsx",headers=h).content,xls.content)
 def test_invalid_and_stop(self):
    bad=self.prompt+"\nFirm U | https://example.org/company/U"
    self.assertEqual(self.post(self.base+"/batch/preview",{"prompt":bad}).status_code,400)
    self.assertEqual(self.post(self.base+"/batch/preview",{"prompt":self.prompt.replace("https://example.org/company/A","http://127.0.0.1/")}).status_code,400)
    p=self.post(self.base+"/batch/preview",{"prompt":self.prompt}).json()
    self.post("/api/stop",{});self.post("/api/resume",{})
    with patch("local_agent.research._research_single") as f:
      self.assertNotEqual(self.post(self.base+"/batch/run",{"prompt":self.prompt,"approval_id":p["approval_id"],"confirm":True}).status_code,200)
      f.assert_not_called()
