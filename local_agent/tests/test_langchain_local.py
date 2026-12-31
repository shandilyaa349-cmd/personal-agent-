import hashlib
import importlib.metadata
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.document_extract import docx
from local_agent import langchain_local as adapter
from local_agent import requirements_review as requirements


def _installed():
    try:
        return (importlib.metadata.version("langchain-core") == adapter.VERSION and
                importlib.metadata.version("langsmith") == adapter.TRACE_VERSION)
    except importlib.metadata.PackageNotFoundError:
        return False


class LangChainReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.app = create_app(self.root)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        self.disabled = {adapter.ENABLE_ENV: "0", **{key: "" for key in adapter._HOSTED_CONFIG}, **{key: "0" for key in adapter._TRACE_FLAGS}}
        self.enabled = {**self.disabled, adapter.ENABLE_ENV: "1"}
        self.prompt = (
            "workflow: review requirements with langchain: all | exhibit frame=met | inventory seal=unknown; "
            "if stage_1 requirements unknown: note: Check missing inventory seal; report: Local requirements evidence"
        )

    def wait(self, c, row):
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            state=c.get("/api/objectives/"+row["id"],headers=self.h).json()
            if state["state"] in {"completed","failed","cancelled"}:
                return state
            time.sleep(.1)
        self.fail("Objective did not settle")

    def test_disabled_by_default_and_hosted_config_rejected_before_invocation(self):
        c=TestClient(self.app)
        self.assertEqual(c.get("/api/objectives/langchain-status").status_code,401)
        with patch.dict(os.environ,self.disabled):
            status=c.get("/api/objectives/langchain-status",headers=self.h).json()
            self.assertFalse(status["available"])
            self.assertFalse(status["remote_tracing_permitted"])
            self.assertEqual(c.post("/api/objectives/plan",headers=self.h,json={"prompt":self.prompt}).status_code,400)
            native=c.post("/api/objectives/plan",headers=self.h,json={"prompt":self.prompt.replace(" with langchain","")})
            self.assertEqual(native.status_code,200,native.text)
            self.assertNotIn("backend",native.json()["steps"][0]["args"])

        with patch.dict(os.environ,{**self.enabled,"LANGSMITH_TRACING":"true"}):
            status=c.get("/api/objectives/langchain-status",headers=self.h).json()
            self.assertFalse(status["available"])
            self.assertIn("Hosted",status["reason"])
            self.assertEqual(c.post("/api/objectives/plan",headers=self.h,json={"prompt":self.prompt}).status_code,400)
        with patch.dict(os.environ,{**self.enabled,"LANGCHAIN_API_KEY":"synthetic"}):
            self.assertFalse(c.get("/api/objectives/langchain-status",headers=self.h).json()["available"])
        with patch.dict(os.environ,self.enabled), patch("local_agent.langchain_local.importlib.metadata.version",side_effect=importlib.metadata.PackageNotFoundError):
            self.assertFalse(c.get("/api/objectives/langchain-status",headers=self.h).json()["available"])
            self.assertEqual(c.post("/api/objectives/plan",headers=self.h,json={"prompt":self.prompt}).status_code,400)
        with patch.dict(os.environ,self.enabled), patch("local_agent.langchain_local.importlib.metadata.version",return_value="0.0.0"):
            self.assertFalse(c.get("/api/objectives/langchain-status",headers=self.h).json()["available"])
        self.assertEqual(c.get("/api/objectives",headers=self.h).json()["objectives"],[])

    @unittest.skipUnless(_installed(), "Optional pinned LangChain and LangSmith not installed")
    def test_actual_structured_tool_approved_workflow_no_network_and_report(self):
        from langchain_core.tools import StructuredTool
        original=StructuredTool.invoke
        calls=[]
        def actual_invoke(tool,*args,**kwargs):
            calls.append(tool.name)
            return original(tool,*args,**kwargs)

        # Establish the real ASGI event loop first. On Windows its private
        # socketpair uses loopback during construction; the socket denial below
        # covers the entire approved tool workflow, not ASGI initialization.
        with patch.dict(os.environ,self.enabled), TestClient(self.app) as c:
            with patch.object(StructuredTool,"invoke",actual_invoke), patch.object(socket.socket,"connect",side_effect=AssertionError("Unexpected socket connect")) as network, patch.object(socket.socket,"connect_ex",side_effect=AssertionError("Unexpected socket connect_ex")) as network_ex, patch("socket.getaddrinfo",side_effect=AssertionError("Unexpected DNS")) as dns:
                self.assertTrue(c.get("/api/objectives/langchain-status",headers=self.h).json()["available"])
                preview=c.post("/api/objectives/plan",headers=self.h,json={"prompt":self.prompt})
                self.assertEqual(preview.status_code,200,preview.text)
                self.assertFalse(preview.json()["executed"])
                self.assertEqual(preview.json()["steps"][0]["args"]["backend"],"langchain")
                row=c.post("/api/objectives",headers=self.h,json={"prompt":self.prompt}).json()
                native=c.post("/api/objectives",headers=self.h,json={"prompt":self.prompt.replace(" with langchain","")}).json()
                self.assertNotEqual(row["plan_hash"],native["plan_hash"])
                self.assertEqual(row["state"],"awaiting_approval")
                self.assertEqual(c.post("/api/objectives/"+row["id"]+"/approve",headers=self.h,json={"plan_hash":native["plan_hash"]}).status_code,400)
                self.assertEqual(calls,[])
                self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
                self.assertEqual(c.post("/api/objectives/"+row["id"]+"/approve",headers=self.h,json={"plan_hash":row["plan_hash"]}).status_code,200)
                out=self.wait(c,row)
                self.assertEqual(out["state"],"completed",out)
                decision,note,report=out["steps"]
                receipt=decision["result"]
                self.assertEqual(calls,[adapter.TOOL_NAME])
                self.assertEqual(receipt["adapter"],adapter.provenance())
                self.assertEqual(receipt["decision"],"unknown")
                self.assertFalse(receipt["authorization_granted"])
                self.assertFalse(receipt["claims_verified"])
                self.assertEqual(requirements.observe(receipt,"requirements_unknown"),(True,{"observed_decision":"unknown"}))
                self.assertEqual(note["result"]["condition_receipt"]["observed_decision"],"unknown")
                notes=list((self.root/"notes").glob("*.txt"))
                self.assertEqual(len(notes),1)
                self.assertEqual(notes[0].read_text(encoding="utf-8"),"Check missing inventory seal")
                downloaded=c.get("/api/artifacts/"+report["result"]["artifact_id"]+"/download",headers=self.h)
                self.assertEqual(downloaded.status_code,200)
                self.assertEqual(hashlib.sha256(downloaded.content).hexdigest(),report["result"]["sha256"])
                self.assertIn("Local LangChain Core tool: "+adapter.TOOL_NAME,docx(downloaded.content)[0])
                with self.assertRaises(ValueError):
                    requirements.observe({**receipt,"adapter":{**receipt["adapter"],"network_used":True}},"requirements_unknown")
            network.assert_not_called();network_ex.assert_not_called();dns.assert_not_called()

    @unittest.skipUnless(_installed(), "Optional pinned LangChain and LangSmith not installed")
    def test_disable_after_exact_approval_fails_closed_without_native_fallback(self):
        with patch.dict(os.environ,self.enabled):
            c=TestClient(self.app)
            row=c.post("/api/objectives",headers=self.h,json={"prompt":self.prompt}).json()
            self.assertEqual(row["state"],"awaiting_approval")
            self.assertEqual(c.post("/api/objectives/"+row["id"]+"/approve",headers=self.h,json={"plan_hash":row["plan_hash"]}).status_code,200)
        with patch.dict(os.environ,self.disabled):
            with TestClient(self.app) as c:
                state=self.wait(c,row)
            self.assertEqual(state["state"],"failed",state)
            self.assertEqual(state["steps"][0]["state"],"failed")
            self.assertEqual(state["steps"][1]["state"],"cancelled")
            self.assertEqual(list((self.root/"notes").glob("*.txt")),[])
            self.assertEqual(list((self.root/"artifacts").glob("*")),[])
