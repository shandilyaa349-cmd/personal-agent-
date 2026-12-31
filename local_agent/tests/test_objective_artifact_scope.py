"""Actual approved objective artifact-verification scope regression."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore


class ObjectiveArtifactScopeTests(unittest.TestCase):
    def test_global_and_project_artifact_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder).resolve())
            client=TestClient(app)
            headers={"Authorization":"Bearer "+app.state.engine.token}
            def post(path,body):
                response=client.post(path,headers=headers,json=body)
                response.raise_for_status()
                return response.json()
            def get(path):
                response=client.get(path,headers=headers)
                response.raise_for_status()
                return response.json()
            def run(aid,pid=None,session=None):
                body={"steps":[{"id":"verify","role":"verification","args":{"artifact_id":aid},"depends_on":[]}]}
                if pid:body["project_id"]=pid
                if session:body["delivery_session"]=session
                obj=post("/api/objectives",body)
                path="/api/objectives/"+obj["id"]
                post(path+"/approve",{"plan_hash":obj["plan_hash"]})
                store=ObjectiveStore(app.state.engine,app)
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    store.tick()
                    outcome=get(path)
                    if outcome["state"] in ("completed","failed","cancelled"):
                        return outcome
                    time.sleep(.18)
                self.fail("Objective did not settle")
            a=post("/api/projects",{"title":"Alpha"})["id"]
            b=post("/api/projects",{"title":"Beta"})["id"]
            owned=post("/api/task",{"text":"document: Alpha evidence\nSynthetic alpha only"})["id"]
            free=post("/api/task",{"text":"document: Unassigned evidence\nSynthetic global only"})["id"]
            selector={"kind":"artifact","artifact_id":owned}
            target="/api/projects/"+a+"/documents"
            review=post(target+"/preview",selector)
            post(target+"/index",{**selector,"expected_digest":review["source"]["digest"],"approval_id":review["approval_id"],"confirm":True})
            sid=post("/api/sessions",{"title":"Global receipt destination"})["id"]
            # Owner's direct authenticated download remains available by design.
            self.assertEqual(client.get("/api/artifacts/"+owned+"/download",headers=headers).status_code,200)
            original=app.state.engine.artifact_download
            with patch.object(app.state.engine,"artifact_download",wraps=original) as access:
                denied=run(owned,session=sid)
                self.assertEqual(denied["state"],"failed",denied)
                access.assert_not_called()
                receipt=get("/api/sessions/"+sid)["messages"][0]["text"]
                self.assertNotIn(owned,receipt)
                cross=run(owned,b)
                self.assertEqual(cross["state"],"failed",cross)
                access.assert_not_called()
                approved=run(owned,a)
                self.assertEqual(approved["state"],"completed",approved)
                self.assertEqual(approved["steps"][0]["result"]["artifact_id"],owned)
                access.assert_called_once_with(owned)
                access.reset_mock()
                unassigned=run(free)
                self.assertEqual(unassigned["state"],"completed",unassigned)
                access.assert_called_once_with(free)
            from local_agent.sessions import SessionStore
            late=post("/api/sessions",{"title":"Pending global receipt"})["id"]
            SessionStore(app.state.engine).begin(late,"Synthetic pending chat")
            completed=run(free,session=late)
            self.assertEqual(completed["state"],"completed")
            self.assertEqual(completed["conversation_delivery"]["state"],"pending")
            free_selector={"kind":"artifact","artifact_id":free}
            review=post(target+"/preview",free_selector)
            post(target+"/index",{**free_selector,"expected_digest":review["source"]["digest"],"approval_id":review["approval_id"],"confirm":True})
            SessionStore(app.state.engine).cancel(late)
            ObjectiveStore(app.state.engine,app).tick()
            delivered=get("/api/objectives/"+completed["id"])
            self.assertEqual(delivered["conversation_delivery"]["state"],"delivered")
            reply=get("/api/sessions/"+late)["messages"][-1]["text"]
            self.assertIn("Background objective completed",reply)
            self.assertNotIn(free,reply)


if __name__=="__main__":
    unittest.main()
