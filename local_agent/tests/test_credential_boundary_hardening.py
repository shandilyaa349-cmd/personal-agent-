"""Native filesystem and actual loopback HTTP adversarial tests; synthetic credentials only."""
import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.engine import Engine, private_file
from local_agent import llama


class PrivateFileHardening(unittest.TestCase):
    def test_linked_model_key_refused_without_modifying_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            source = root / "synthetic"
            value = b"SyntheticPrivateAzABc_defGhiJkLmNopQrs"
            source.write_bytes(value)
            link = root / "model.key"
            os.link(source, link)
            with patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_API_KEY_FILE": str(link)}):
                with self.assertRaisesRegex(ValueError, "Missing or invalid"):
                    llama.configured_key()
            self.assertEqual(source.read_bytes(), value)
            self.assertEqual(link.read_bytes(), value)
            self.assertEqual(source.stat().st_nlink, 2)

    def test_linked_engine_access_token_refused_without_touching_target(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            outside = root / "synthetic"
            value = b"AnotherSyntheticValueAabbccddeeffqQ"
            outside.write_bytes(value)
            data = root / "data"
            data.mkdir()
            link = data / "access.token"
            os.link(outside, link)
            before = outside.stat().st_mode
            with self.assertRaisesRegex(ValueError, "Unsafe local credential file"):
                Engine(data)
            self.assertEqual(outside.read_bytes(), value)
            self.assertEqual(outside.stat().st_mode, before)
            self.assertEqual(outside.stat().st_nlink, 2)

    def test_regular_engine_keys_create_reopen_and_bound(self):
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder).resolve() / "data"
            one = Engine(data)
            two = Engine(data)
            self.assertEqual(one.token, two.token)
            self.assertEqual(one.key_material, two.key_material)
            path = data / "synthetic-too-large"
            path.write_bytes(b"a"*1025)
            with self.assertRaisesRegex(ValueError, "Unsafe local credential file"):
                private_file(path, b"unused")

    def test_symlink_model_key_denied_when_supported(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            source = root / "synthetic"
            value = b"SyntheticPrivateAzABc_defGhiJkLmNopQrs"
            source.write_bytes(value)
            link = root / "model.key"
            try:
                link.symlink_to(source)
            except OSError:
                self.skipTest("Host does not permit creation of symlink fixture")
            with patch.dict(os.environ, {"PERSONAL_AGENT_LLAMA_API_KEY_FILE": str(link)}):
                with self.assertRaisesRegex(ValueError, "Missing or invalid"):
                    llama.configured_key()
            self.assertEqual(source.read_bytes(), value)


class AdversarialLoopbackModelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.key = "SyntheticPrivateAzABc_defGhiJkLmNopQrs"
        self.keyfile = self.root / "fixture.key"
        self.keyfile.write_text(self.key)
        self.cases = [
            self.key,
            base64.b64encode(self.key.encode()).decode(),
            base64.urlsafe_b64encode(self.key.encode()).decode().rstrip("="),
            self.key.encode().hex().upper(),
            "".join("%%%02X" % b for b in self.key.encode()),
        ]
        self.packet = {"choices": [{"message": {"content": "Normal reply"}}]}
        self.stream = [{"choices": [{"delta": {"content": "Normal reply"}}]}]
        self.captured = []
        outer = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.captured.append((self.client_address[0],
                                       self.headers.get("Authorization") == "Bearer " + outer.key,
                                       body))
                if body["stream"]:
                    data = ("".join("data: " + json.dumps(item) + "\n\n" for item in outer.stream)
                            + "data: [DONE]\n\n").encode()
                else:
                    data = json.dumps(outer.packet).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(thread.join, 0)
        env = patch.dict(os.environ, {
            "PERSONAL_AGENT_LLAMA_MODEL": "fixture-local",
            "PERSONAL_AGENT_LLAMA_API_KEY_FILE": str(self.keyfile),
            "PERSONAL_AGENT_STREAM_LLAMA_PORT": str(self.server.server_port),
            "PERSONAL_AGENT_OLLAMA_MODEL": "",
        })
        env.start()
        self.addCleanup(env.stop)
        memory = patch("local_agent.resource_report.system_memory", return_value={
            "available_bytes": 3072*1024**2, "source": "fixture only for RAM admission"})
        memory.start()
        self.addCleanup(memory.stop)
        self.app = create_app(self.root / "data")
        self.client = TestClient(self.app)
        self.headers = {"Authorization": "Bearer " + self.app.state.engine.token}

    def test_real_http_encoded_model_key_response_is_rejected(self):
        for value in self.cases:
            self.packet = {"choices": [{"message": {"content": "Leak " + value}}]}
            response = self.client.post("/api/ai/draft", headers=self.headers,
                                        json={"text": "Harmless request"})
            self.assertEqual(response.status_code, 502, response.text)
            self.assertNotIn(value, response.text)
        for peer, authorized, payload in self.captured:
            self.assertEqual(peer, "127.0.0.1")
            self.assertTrue(authorized)
            for value in self.cases:
                self.assertNotIn(value, json.dumps(payload))
            self.assertNotIn("tools", payload)
        self.assertEqual(self.client.get("/api/dashboard", headers=self.headers).json()["tasks"], [])

    def test_real_http_encoded_input_is_never_dispatched(self):
        for value in self.cases[:3]:
            response = self.client.post("/api/ai/draft", headers=self.headers,
                                        json={"text": "Echo " + value})
            self.assertIn(response.status_code, (400, 502), response.text)
            self.assertNotIn(value, response.text)
        self.assertEqual(self.captured, [])

    def test_real_http_split_echo_is_not_released_or_persisted(self):
        for value in self.cases:
            sid = self.client.post("/api/sessions", headers=self.headers,
                                   json={"title": "Safe fixture"}).json()["id"]
            # Hold harmless output, split a reversible encoding into many frames.
            self.stream = [{"choices": [{"delta": {"content": part}}]}
                           for part in ["Harmless. "] + [value[i:i+5] for i in range(0, len(value), 5)]]
            response = self.client.post("/api/sessions/"+sid+"/stream", headers=self.headers,
                                        json={"text": "Harmless request"})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn('"model_status": "model_unavailable"', response.text)
            self.assertIn('"assistant": null', response.text)
            self.assertIn('Harmless.', response.text)
            self.assertNotIn(value[:16], response.text)
            self.assertNotIn(value, response.text)
            history = self.client.get("/api/sessions/"+sid, headers=self.headers)
            self.assertEqual(history.status_code, 200, history.text)
            self.assertNotIn(value[:16], history.text)
            self.assertNotIn(value, history.text)

    def test_real_http_tool_in_secondary_choice_rejected_and_normal_recovers(self):
        self.packet = {"choices": [{"message": {"content": "Safe looking reply"}},
                                  {"message": {"tool_calls": [{"name": "external"}]}}]}
        response = self.client.post("/api/ai/draft", headers=self.headers,
                                    json={"text": "Harmless request"})
        self.assertEqual(response.status_code, 502, response.text)
        self.packet = {"choices": [{"message": {"content": "Plain recovered reply"}}]}
        response = self.client.post("/api/ai/draft", headers=self.headers,
                                    json={"text": "Harmless request"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["draft"], "Plain recovered reply")
        self.assertEqual(self.client.get("/api/dashboard", headers=self.headers).json()["tasks"], [])


if __name__ == "__main__":
    unittest.main()
