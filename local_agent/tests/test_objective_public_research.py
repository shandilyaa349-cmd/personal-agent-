import json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import parse_commands
class ObjectivePublicTests(unittest.TestCase):
 def test_owner_exact_source_plan_report_and_no_model_upgrade(self):
    with tempfile.TemporaryDirectory() as d:
        app=create_app(Path(d).resolve());c=TestClient(app);h={"Authorization":"Bearer "+app.state.engine.token}
        pid=c.post("/api/projects",headers=h,json={"title":"Research fixture"}).json()["id"]
        p={"title":"Reviewed public research","prompt":"Research https://example.org/about | Company information and then make a report","project_id":pid}
        with self.assertRaises(ValueError):parse_commands(["research https://example.org/about"],pid)
        with patch("local_agent.research._research_single",return_value={"url":"https://example.org/about","status":"fetched","title":"Example fixture","excerpt":"Company information from public source.","raw_body_sha256":"a"*64}) as read:
            v=c.post("/api/objectives",headers=h,json=p);self.assertEqual(v.status_code,200,v.text);j=v.json()
            self.assertEqual(j["steps"][0]["args"]["url"],"https://example.org/about");read.assert_not_called()
            self.assertEqual(c.post("/api/objectives/"+j["id"]+"/approve",headers=h,json={"plan_hash":"0"*64}).status_code,400)
            r=c.post("/api/objectives/"+j["id"]+"/approve",headers=h,json={"plan_hash":j["plan_hash"]});self.assertEqual(r.status_code,200,r.text)
            app.state.engine # app state is actual; find store installed through scheduler closure via context
            # Scheduler lifecycle drives real typed work on local server; manually wait using TestClient lifespan.
            with TestClient(app) as active:
                deadline=time.monotonic()+18
                while time.monotonic()<deadline:
                    state=active.get("/api/objectives/"+j["id"],headers=h).json()
                    if state["state"] in ("completed","failed"):break
                    time.sleep(.15)
            self.assertEqual(state["state"],"completed",state)
            self.assertEqual(read.call_count,1)
            self.assertEqual(state["steps"][0]["result"]["raw_body_sha256"],"a"*64)
            aid=state["steps"][1]["result"]["artifact_id"]
            file=c.get("/api/artifacts/"+aid+"/download",headers=h)
            self.assertEqual(file.status_code,200)
            from local_agent.document_extract import extract
            text,_,_=extract("docx",file.content)
            self.assertIn("https://example.org/about",text);self.assertIn("Company information",text)
