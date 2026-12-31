"""Real MCP stdio integration plus reviewed skill authorization regression."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.mcp_local import StdioClient, MCPError, VERSION, SCOPE
from local_agent.mcp_local_server import TOOLS


class LocalMCPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = create_app(self.root)
        self.client = TestClient(self.app)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        self.tool = {"name": "workspace_fixture_read", "arguments": {"fixture_id": "sample-note"}}

    def post(self, path, body):
        return self.client.post(path, headers=self.h, json=body)

    def mcp_preview(self, body=None):
        r = self.post("/api/mcp/preview", body or self.tool)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_actual_stdio_discover_and_approved_call(self):
        discovered = self.client.get("/api/mcp/discover", headers=self.h)
        self.assertEqual(discovered.status_code, 200, discovered.text)
        self.assertEqual(discovered.json()["protocol_version"], VERSION)
        self.assertEqual(discovered.json()["tools"], TOOLS)
        self.assertEqual(discovered.json()["transport"], "bundled_stdio")
        review = self.mcp_preview()
        self.assertFalse(review["executed"])
        body = {**self.tool, "approval_id": review["approval_id"], "confirm": True}
        result = self.post("/api/mcp/call", body)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["scope"], SCOPE)
        data = json.loads(result.json()["result"]["content"][0]["text"])
        self.assertEqual(data["fixture_id"], "sample-note")
        self.assertTrue(data["synthetic"])
        self.assertIn("No user data", data["text"])
        self.assertEqual(self.post("/api/mcp/call", body).status_code, 403)

    def test_real_text_integrity_and_discovery_health(self):
        health = self.client.get("/api/mcp/health", headers=self.h)
        self.assertEqual(health.status_code, 200, health.text)
        self.assertEqual(health.json()["status"], "live_local_discovery_passed")
        self.assertFalse(health.json()["external_server_checked"])
        self.assertEqual(self.client.get("/api/mcp/health").status_code, 401)
        text = "QA checksum: \u0928\u092e\u0938\u094d\u0924\u0947"
        command = {"name": "text_sha256", "arguments": {"text": text}}
        preview = self.mcp_preview(command)
        self.assertEqual(preview["scope"], "local-stdio:text-integrity.compute")
        approval = {"approval_id": preview["approval_id"], "confirm": True}
        self.assertEqual(self.post("/api/mcp/call", {**self.tool, **approval}).status_code, 403)
        result = self.post("/api/mcp/call", {**command, **approval})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertFalse(result.json()["synthetic"])
        expected = {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(), "utf8_bytes": len(text.encode("utf-8")), "synthetic": False}
        self.assertEqual(result.json()["result"]["structuredContent"], expected)
        self.assertEqual(self.post("/api/mcp/call", {**command, **approval}).status_code, 403)
        self.assertEqual(self.post("/api/mcp/preview", {"name": "text_sha256", "arguments": {"text": "x"*513}}).status_code, 400)
        self.post("/api/stop", {})
        self.assertEqual(self.client.get("/api/mcp/health", headers=self.h).status_code, 409)

    def test_rejects_schema_valid_but_false_digest(self):
        # Fault-injection unit check, not a live acceptance claim.
        wrong = {"sha256": "0"*64, "utf8_bytes": 4, "synthetic": False}
        reply = {"content": [{"type": "text", "text": json.dumps(wrong)}], "structuredContent": wrong, "isError": False}
        transport = StdioClient(lambda: False)
        with patch.object(transport, "discover"), patch.object(transport, "request", return_value=reply):
            with self.assertRaisesRegex(MCPError, "independent verification"):
                transport.call("text_sha256", {"text": "test"})

    def test_exact_approval_auth_scope_and_schema(self):
        self.assertEqual(self.client.get("/api/mcp/discover").status_code, 401)
        self.assertEqual(self.client.post("/api/mcp/preview", json=self.tool).status_code, 401)
        preview = self.mcp_preview()
        approved = {"approval_id": preview["approval_id"], "confirm": True}
        changed = {"name": self.tool["name"], "arguments": {"fixture_id": "sample-checklist"}}
        self.assertEqual(self.post("/api/mcp/call", {**changed, **approved}).status_code, 403)
        self.assertEqual(self.post("/api/mcp/call", {**self.tool, **approved, "confirm": False}).status_code, 409)
        self.assertEqual(self.post("/api/mcp/call", {**self.tool, **approved, "confirm": "true"}).status_code, 400)
        for body in [
            {"name": "terminal.run", "arguments": {}},
            {"name": "workspace_fixture_read", "arguments": {"fixture_id": "../secret"}},
            {**self.tool, "url": "https://example.com"},
            {"name": "workspace_fixture_read", "arguments": {"path": "C:/Users/private"}},
            {"name": "workspace_fixture_list", "arguments": {"path": "anything"}},
        ]:
            self.assertEqual(self.post("/api/mcp/preview", body).status_code, 400)
        result = self.post("/api/mcp/call", {**self.tool, **approved})
        self.assertEqual(result.status_code, 200, result.text)

    def test_stop_restart_and_expiry_invalidates_approval(self):
        first = self.mcp_preview()
        self.post("/api/stop", {})
        self.assertEqual(self.client.get("/api/mcp/discover", headers=self.h).status_code, 409)
        self.post("/api/resume", {})
        self.assertEqual(self.post("/api/mcp/call", {**self.tool, "approval_id": first["approval_id"], "confirm": True}).status_code, 403)
        next_offer = self.mcp_preview()
        self.client = TestClient(create_app(self.root))
        self.assertEqual(self.post("/api/mcp/call", {**self.tool, "approval_id": next_offer["approval_id"], "confirm": True}).status_code, 403)
        with patch("local_agent.mcp_local.time.monotonic", return_value=100):
            expired = self.mcp_preview()
        with patch("local_agent.mcp_local.time.monotonic", return_value=221):
            self.assertEqual(self.post("/api/mcp/call", {**self.tool, "approval_id": expired["approval_id"], "confirm": True}).status_code, 403)

    def test_stdio_separate_server_protocol_denies_pre_init_and_invalid_tool(self):
        # Direct real server process verifies the server's independent boundary.
        script = Path(__file__).resolve().parents[1] / "mcp_local_server.py"
        packets = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {
                "protocolVersion": VERSION, "clientInfo": {"name": "test", "version": "1"}, "capabilities": {}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "terminal.run", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
        ]
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        proc = subprocess.run([sys.executable, "-I", "-S", str(script)], input="\n".join(map(json.dumps, packets)).encode()+b"\n",
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=12, check=True)
        self.assertEqual(proc.stderr, b"")
        replies = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2, 3, 4])
        self.assertEqual(replies[0]["error"]["code"], -32600)
        self.assertEqual(replies[2]["error"]["code"], -32602)
        self.assertEqual(replies[3]["result"]["tools"], TOOLS)

    def test_cancelled_stdio_child_is_reaped(self):
        cancelled = False
        with StdioClient(lambda: cancelled) as transport:
            transport.discover()
            cancelled = True
            with self.assertRaises(MCPError):
                transport.call("workspace_fixture_list", {})
        self.assertIsNotNone(transport.process.poll())

    def test_real_fixed_child_no_ambient_secrets_stop_and_schema_change(self):
        review = self.app.state.local_review
        epoch = review.epoch()
        with (patch.dict(os.environ, {"GITHUB_TOKEN": "synthetic-secret", "PERSONAL_AGENT_DATA_DIR": "synthetic-private"}),
              patch("local_agent.mcp_local.subprocess.Popen", wraps=subprocess.Popen) as launch):
            with StdioClient(lambda: not review.valid(epoch)) as transport:
                result = transport.call("workspace_fixture_list", {})
                self.assertTrue(json.loads(result["content"][0]["text"])["synthetic"])
                # STOP after actual discovery invalidates this live child even after resume.
                self.post("/api/stop", {})
                self.post("/api/resume", {})
                with self.assertRaises(MCPError):
                    transport.discover()
            self.assertIsNotNone(transport.process.poll())
            argv = launch.call_args.args[0]
            self.assertEqual(argv, [sys.executable, "-I", "-S", str(Path(__file__).resolve().parents[1] / "mcp_local_server.py")])
            self.assertFalse(launch.call_args.kwargs["shell"])
            self.assertTrue(set(launch.call_args.kwargs["env"]) <= {"SYSTEMROOT", "WINDIR"})
            self.assertNotIn("GITHUB_TOKEN", launch.call_args.kwargs["env"])
        with patch("local_agent.mcp_local.TOOLS", []):
            with StdioClient(lambda: False) as transport:
                with self.assertRaises(MCPError):
                    transport.discover()

    def manifest(self, version="1.0.0"):
        return {"schema_version": 1, "skill_id": "meeting-notes", "version": version,
                "title": "Synthetic meeting", "description": "Local only", "steps": ["note", "document", "email_draft"]}

    def skill_review(self, manifest):
        r = self.post("/api/custom-skills/review", manifest)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_reviewed_skill_immutable_version_preview_and_restart(self):
        m = self.manifest()
        review = self.skill_review(m)
        self.assertFalse(review["installed"])
        body = {"manifest": m, "approval_id": review["approval_id"], "confirm": True}
        imported = self.post("/api/custom-skills/import", body)
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertFalse(imported.json()["executed"])
        self.assertEqual(self.post("/api/custom-skills/import", body).status_code, 403)
        new_review = self.skill_review(m)
        self.assertEqual(self.post("/api/custom-skills/import", {**body, "approval_id": new_review["approval_id"]}).status_code, 409)
        self.client = TestClient(create_app(self.root))
        self.assertEqual(self.client.get("/api/custom-skills", headers=self.h).json()["skills"][0]["version"], "1.0.0")
        p = self.post("/api/custom-skills/meeting-notes/1.0.0/preview", {"title": "Agenda", "body": "Review notes"})
        self.assertEqual(p.status_code, 200, p.text)
        self.assertFalse(p.json()["executed"])
        self.assertEqual([x["kind"] for x in p.json()["steps"]], ["note", "document", "email_draft"])
        self.assertEqual(self.client.get("/api/dashboard", headers=self.h).json()["tasks"], [])

    def test_skill_rejects_code_wrong_approval_and_extra_steps(self):
        m = self.manifest()
        self.assertEqual(self.client.post("/api/custom-skills/review", json=m).status_code, 401)
        for invalid in [{**m, "steps": ["terminal"]}, {**m, "script": "print(1)"}, {**m, "version": "../1"}]:
            self.assertEqual(self.post("/api/custom-skills/review", invalid).status_code, 400)
        review = self.skill_review(m)
        body = {"manifest": {**m, "version": "1.0.1"}, "approval_id": review["approval_id"], "confirm": True}
        self.assertEqual(self.post("/api/custom-skills/import", body).status_code, 403)
        self.assertEqual(self.post("/api/custom-skills/import", {**body, "manifest": m, "confirm": False}).status_code, 409)
        mcp = self.mcp_preview()
        self.assertEqual(self.post("/api/custom-skills/import", {**body, "manifest": m, "approval_id": mcp["approval_id"]}).status_code, 403)
        self.post("/api/stop", {})
        self.post("/api/resume", {})
        self.assertEqual(self.post("/api/custom-skills/import", {**body, "manifest": m}).status_code, 403)
        self.assertEqual(self.client.get("/api/custom-skills", headers=self.h).json()["skills"], [])


if __name__ == "__main__":
    unittest.main()
