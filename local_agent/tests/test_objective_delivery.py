import tempfile
import time
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.objectives import ObjectiveStore


class ObjectiveConversationDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.app=create_app(self.root)
        self.header={"Authorization":"Bearer "+self.app.state.engine.token}
        self.c=TestClient(self.app)
    def post(self,path,body=None):
        return self.c.post(path,json=body,headers=self.header)
    def get(self,path):
        return self.c.get(path,headers=self.header).json()
    def create(self,sid):
        r=self.post("/api/objectives",{"title":"Background local report","prompt":"workflow: checklist: Review|Verify; report: Completion evidence","delivery_session":sid})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()
    def session(self,name):
        return self.post("/api/sessions",{"title":name}).json()["id"]
    def approve(self,row):
        r=self.post("/api/objectives/"+row["id"]+"/approve",{"plan_hash":row["plan_hash"]})
        self.assertEqual(r.status_code,200,r.text)
    def test_background_delivery_after_disconnect_and_reopen(self):
        sid=self.session("Reviewed destination");other=self.session("Unrelated destination")
        row=self.create(sid)
        self.assertEqual(row["conversation_delivery"]["state"],"pending")
        self.assertEqual(self.get("/api/sessions/"+sid)["messages"],[])
        self.approve(row)
        # Start worker without any active client requests. It completes real local
        # checklist + report stages and posts one summary; no model launched.
        with TestClient(self.app):
            end=time.monotonic()+12
            while time.monotonic()<end:
                time.sleep(.3)
                with self.app.state.engine.tx() as c:
                    state=c.execute("SELECT delivery_state FROM objective_runs WHERE id=?",(row["id"],)).fetchone()[0]
                if state=="delivered":break
            self.assertEqual(state,"delivered")
        reopened=create_app(self.root)
        self.c=TestClient(reopened)
        receipt=self.get("/api/objectives/"+row["id"])
        msgs=self.get("/api/sessions/"+sid)["messages"]
        self.assertEqual(receipt["state"],"completed")
        self.assertEqual(len(msgs),1)
        self.assertEqual(msgs[0]["id"],receipt["conversation_delivery"]["message_id"])
        self.assertIn("Completed 2 of 2",msgs[0]["text"])
        self.assertIn("Review",msgs[0]["text"]);self.assertIn("Verify",msgs[0]["text"])
        artifact=receipt["steps"][-1]["result"]["artifact_id"]
        self.assertIn(artifact,msgs[0]["text"])
        data=self.c.get("/api/artifacts/"+artifact+"/download",headers=self.header)
        self.assertEqual(data.status_code,200)
        from local_agent.document_extract import docx
        self.assertIn("Checklist item (not executed): Review",docx(data.content)[0])
        self.assertEqual(self.get("/api/sessions/"+other)["messages"],[])
        store=ObjectiveStore(reopened.state.engine,reopened)
        store.tick();store.tick()
        self.assertEqual(len(self.get("/api/sessions/"+sid)["messages"]),1)
    def test_scope_and_cancel(self):
        sid=self.session("Original");other=self.session("Different")
        row=self.create(sid)
        second=self.create(other)
        self.assertNotEqual(row["plan_hash"],second["plan_hash"])
        self.assertEqual(self.post("/api/objectives/"+row["id"]+"/approve",{"plan_hash":second["plan_hash"]}).status_code,400)
        p=self.post("/api/projects",{"title":"Private project"}).json()["id"]
        # Link via existing project store; mismatch invalidates exact destination.
        from local_agent.project_store import ProjectStore
        ProjectStore(self.app.state.engine).link_session(p,sid)
        self.assertEqual(self.post("/api/objectives/"+row["id"]+"/approve",{"plan_hash":row["plan_hash"]}).status_code,400)
        self.assertEqual(self.post("/api/objectives",{"prompt":"note: Safe note","delivery_session":sid}).status_code,400)
        self.approve(second)
        self.post("/api/stop");self.post("/api/resume")
        fresh=ObjectiveStore(self.app.state.engine,self.app)
        fresh.tick()
        self.assertEqual(self.get("/api/objectives/"+second["id"])["state"],"cancelled")
        self.assertEqual(self.get("/api/sessions/"+other)["messages"],[])
    def test_archived_destination_and_failure_terminal(self):
        sid=self.session("Archive before completion")
        row=self.create(sid);self.approve(row)
        self.post("/api/sessions/"+sid+"/archive",{"archived":True})
        store=ObjectiveStore(self.app.state.engine,self.app)
        store.tick();store.tick()
        self.assertEqual(self.get("/api/objectives/"+row["id"])["conversation_delivery"]["state"],"destination_unavailable")
        self.assertEqual(self.get("/api/sessions/"+sid)["messages"],[])
        faildest=self.session("Failure delivery")
        fail=self.post("/api/objectives",{"title":"Invalid static syntax","delivery_session":faildest,"steps":[{"id":"test","role":"testing","args":{"source":"def invalid("}}]}).json()
        self.approve(fail);store.tick()
        result=self.get("/api/objectives/"+fail["id"])
        self.assertEqual(result["state"],"failed")
        msgs=self.get("/api/sessions/"+faildest)["messages"]
        self.assertEqual(len(msgs),1)
        self.assertIn("Background objective failed",msgs[0]["text"])
        self.assertIn("failed 1",msgs[0]["text"])

    def test_pending_conversation_recovery_and_stop(self):
        from local_agent.sessions import SessionStore
        sid=self.session("Active conversation")
        sessions=SessionStore(self.app.state.engine)
        sessions.begin(sid,"Synthetic ongoing conversation")
        row=self.create(sid);self.approve(row)
        store=ObjectiveStore(self.app.state.engine,self.app)
        store.tick();store.tick()
        self.assertEqual(self.get("/api/objectives/"+row["id"])["state"],"completed")
        self.assertEqual(self.get("/api/objectives/"+row["id"])["conversation_delivery"]["state"],"pending")
        self.assertEqual(len(self.get("/api/sessions/"+sid)["messages"]),1)
        # Reopening the actual database interrupts the old in-flight chat but
        # keeps approved objective terminal receipts available for one delivery.
        reopened=create_app(self.root);self.app=reopened;self.c=TestClient(reopened)
        store=ObjectiveStore(reopened.state.engine,reopened);store.tick();store.tick()
        self.assertEqual(self.get("/api/objectives/"+row["id"])["conversation_delivery"]["state"],"delivered")
        self.assertEqual(len(self.get("/api/sessions/"+sid)["messages"]),2)

        another=self.session("Stop active conversation")
        SessionStore(reopened.state.engine).begin(another,"Synthetic second conversation")
        row=self.create(another);self.approve(row)
        store.tick();store.tick()
        self.assertEqual(self.get("/api/objectives/"+row["id"])["conversation_delivery"]["state"],"pending")
        self.post("/api/stop");self.post("/api/resume")
        store.tick()
        self.assertEqual(self.get("/api/objectives/"+row["id"])["conversation_delivery"]["state"],"revoked")
        self.assertEqual(len(self.get("/api/sessions/"+another)["messages"]),1)
