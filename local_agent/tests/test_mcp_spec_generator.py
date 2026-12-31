"""Actual local HTTP/stdio acceptance of generated connector manifests and all test vectors."""
import hashlib
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import httpx
import uvicorn
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.mcp_manifest import Draft, digest, expected_result, manifest

BASE = "/api/mcp-connectors"
SPEC = "\n".join(("connector: generated-catalog", "auth: none", "tools: list, metadata, read",
                  "record zebra: Zed local payload", "record apple: Apple local payload", "record mango: Mango local payload"))


def approved(response):
    response.raise_for_status()
    return {"approval_id": response.json()["approval_id"], "confirm": True}


class GeneratedConnectorAcceptance(unittest.TestCase):
    def test_actual_generated_http_to_child_all_vectors_and_persistent_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"data"
            app=create_app(root)
            sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
            sock.bind(("127.0.0.1",0))
            server=uvicorn.Server(uvicorn.Config(app,log_level="critical",lifespan="off"))
            thread=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True)
            thread.start()
            try:
                end=time.monotonic()+10
                while not server.started and thread.is_alive() and time.monotonic()<end:time.sleep(.05)
                self.assertTrue(server.started)
                with httpx.Client(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}",trust_env=False,timeout=20) as client:
                    self.assertEqual(client.post(BASE+"/generate/review",json={"spec":SPEC}).status_code,401)
                    client.headers["Authorization"]="Bearer "+app.state.engine.token
                    response=client.post(BASE+"/generate/review",json={"spec":SPEC});response.raise_for_status();preview=response.json()
                    self.assertFalse(preview["installed"]);self.assertFalse(preview["executed"])
                    self.assertEqual(client.get(BASE).json()["connectors"],[])
                    m=preview["manifest"];self.assertEqual(m["schema_version"],2)
                    self.assertEqual(m["auth"],{"type":"none","credential_storage":"none"})
                    self.assertEqual(m["transport"],"stdio");self.assertFalse(m["dynamic_code"]);self.assertFalse(m["network_used"])
                    self.assertEqual(preview["digest"],digest(m)); self.assertEqual(len(m["tools"]),3)
                    self.assertEqual(m["generation"]["fixture_count"],7)
                    self.assertEqual(len(m["generation"]["test_vectors"]),7)
                    draft=preview["draft"]
                    self.assertEqual(manifest(Draft(**draft)),m)
                    permit={"approval_id":preview["approval_id"],"confirm":True}
                    tampered={**draft,"generation_profile":None}
                    self.assertEqual(client.post(BASE+"/install",json={"draft":tampered,**permit}).status_code,403)
                    installed=client.post(BASE+"/install",json={"draft":draft,**permit});installed.raise_for_status();row=installed.json()
                    self.assertFalse(row["enabled"]);self.assertEqual(row["generation"],m["generation"])
                    self.assertEqual(client.post(BASE+"/install",json={"draft":draft,**permit}).status_code,403)
                    path=BASE+"/generated-catalog"
                    self.assertEqual(client.post(path+"/enable/preview").status_code,409)
                    test_review=client.post(path+"/health/preview");test_review.raise_for_status()
                    self.assertEqual(test_review.json()["generated_test_vectors"],m["generation"]["test_vectors"])
                    tested=client.post(path+"/health",json=approved(test_review));tested.raise_for_status()
                    receipt=tested.json()["health"]["last_receipt"]
                    self.assertEqual(receipt["status"],"live_local_discovery_ping_and_tool_tests_passed")
                    self.assertEqual(receipt["schema_count"],3);self.assertEqual(len(receipt["tool_tests"]),7)
                    expected=[]
                    for vector in m["generation"]["test_vectors"]:
                        independent=digest(expected_result(m["config"],vector["tool"],vector["arguments"]))
                        self.assertEqual(independent,vector["expected_output_sha256"])
                        expected.append({"tool":vector["tool"],"input_sha256":digest(vector["arguments"]),"output_sha256":independent})
                    self.assertEqual(receipt["tool_tests"],expected)
                    self.assertFalse(tested.json()["enabled"]);self.assertFalse(receipt["network_used"])
                    enabled=client.post(path+"/enable",json=approved(client.post(path+"/enable/preview")));enabled.raise_for_status();self.assertTrue(enabled.json()["enabled"])
                    outside={"name":"record_read","arguments":{"id":"outside"}}
                    self.assertEqual(client.post(path+"/call/preview",json=outside).status_code,400)
                    args={"name":"record_read","arguments":{"id":"mango"}}
                    call=client.post(path+"/call",json={**args,**approved(client.post(path+"/call/preview",json=args))});call.raise_for_status()
                    result=call.json()["structuredContent"]
                    self.assertEqual(result["text"],"Mango local payload")
                    self.assertEqual(result["sha256"],hashlib.sha256(b"Mango local payload").hexdigest())
                    self.assertFalse(call.json()["receipt"]["write_performed"])
                    self.assertFalse(call.json()["receipt"]["network_used"])
                    # The test and approved operation are durable; listing never exposes record bodies.
                    self.assertNotIn("Mango local payload",json.dumps(client.get(BASE).json()))
            finally:
                server.should_exit=True;thread.join(timeout=10);sock.close()
                self.assertFalse(thread.is_alive())
            reopened=create_app(root)
            client=TestClient(reopened,headers={"Authorization":"Bearer "+reopened.state.engine.token})
            restored=client.get(BASE).json()["connectors"][0]
            self.assertTrue(restored["enabled"]);self.assertEqual(restored["generation"],m["generation"])
            self.assertEqual(restored["health"]["last_receipt"],receipt);self.assertEqual(restored["call_count"],1)
            with reopened.state.engine.tx() as db:
                encrypted=db.execute("SELECT manifest FROM mcp_manifests").fetchone()[0]
                self.assertNotIn("Mango local payload",str(encrypted))
            pending=approved(client.post(path+"/call/preview",json=args))
            client.post("/api/stop",json={}).raise_for_status();client.post("/api/resume",json={}).raise_for_status()
            self.assertEqual(client.post(path+"/call",json={**args,**pending}).status_code,403)

    def test_strict_generation_rejects_arbitrary_transport_auth_and_directives(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp)/"data")
            client=TestClient(app,headers={"Authorization":"Bearer "+app.state.engine.token})
            candidates=(SPEC.replace("auth: none","auth: api_key"),SPEC.replace("auth: none","auth: https://example.invalid"),
                        SPEC.replace("tools: list, metadata, read","tools: list, shell"),SPEC+"\ncommand: cmd.exe",
                        SPEC+"\nurl: https://example.invalid",SPEC+"\nrecord mango: duplicated",SPEC.replace("record mango:","record ../mango:"),
                        SPEC.replace("Mango local payload","password secret"),SPEC.replace("metadata, read","read, read"))
            for candidate in candidates:
                with self.subTest(candidate=candidate):
                    self.assertIn(client.post(BASE+"/generate/review",json={"spec":candidate}).status_code,(400,422))
            self.assertEqual(client.get(BASE).json()["connectors"],[])

    def test_legacy_draft_digest_not_changed_by_optional_generation(self):
        draft=Draft(connector_id="legacy-local",server_profile="local_records_v1",records=[{"id":"note","text":"Local note"}],allowed_tools=["record_read"])
        legacy=manifest(draft)
        self.assertEqual(legacy["schema_version"],1);self.assertNotIn("generation",legacy)
        self.assertEqual(digest(legacy),digest(manifest(Draft(**draft.model_dump()))))
