"""Actual private loopback HTTP + separate stdio MCP child; no external account."""
import hashlib
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

import httpx
import uvicorn
from local_agent.app import create_app


class LiveConnectorMCPTests(unittest.TestCase):
    def test_private_real_http_discovery_approval_and_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp))
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            self.addCleanup(sock.close)
            url = "http://127.0.0.1:" + str(sock.getsockname()[1])
            server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off"))
            thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(server.started, "Private loopback server failed to start")
                with httpx.Client(base_url=url, trust_env=False, timeout=20) as client:
                    self.assertEqual(client.get("/api/connectors/health").status_code, 401)
                    self.assertEqual(client.get("/api/mcp/health").status_code, 401)
                    client.headers["Authorization"] = "Bearer " + app.state.engine.token
                    local = client.get("/api/connectors/health")
                    self.assertEqual(local.status_code, 200)
                    self.assertFalse(local.json()["network_used"])
                    self.assertTrue(all(not p["account_verified"] for p in local.json()["providers"]))
                    health = client.get("/api/mcp/health")
                    self.assertEqual(health.status_code, 200, health.text)
                    self.assertEqual(health.json()["tool_count"], 3)
                    self.assertFalse(health.json()["external_server_checked"])
                    response = client.get("/api/mcp/discover")
                    self.assertEqual(response.status_code, 200, response.text)
                    tool = next(t for t in response.json()["tools"] if t["name"] == "text_sha256")
                    self.assertIn("outputSchema", tool)
                    text = "Live local connector integrity check"
                    command = {"name": "text_sha256", "arguments": {"text": text}}
                    preview = client.post("/api/mcp/preview", json=command)
                    self.assertEqual(preview.status_code, 200, preview.text)
                    ticket = {"approval_id": preview.json()["approval_id"], "confirm": True}
                    self.assertEqual(client.post("/api/mcp/call", json={**command, "arguments": {"text": "changed"}, **ticket}).status_code, 403)
                    actual = client.post("/api/mcp/call", json={**command, **ticket})
                    self.assertEqual(actual.status_code, 200, actual.text)
                    self.assertEqual(actual.json()["result"]["structuredContent"]["sha256"], hashlib.sha256(text.encode()).hexdigest())
                    self.assertFalse(actual.json()["synthetic"])
                    self.assertEqual(client.post("/api/mcp/call", json={**command, **ticket}).status_code, 403)
                    pending = client.post("/api/mcp/preview", json=command).json()
                    client.post("/api/stop", json={}).raise_for_status()
                    self.assertEqual(client.get("/api/mcp/health").status_code, 409)
                    client.post("/api/resume", json={}).raise_for_status()
                    self.assertEqual(client.post("/api/mcp/call", json={**command, "approval_id":pending["approval_id"], "confirm":True}).status_code, 403)
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                self.assertFalse(thread.is_alive(), "Private acceptance server did not shut down")
