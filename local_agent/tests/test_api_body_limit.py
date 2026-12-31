"""Real owner API request-buffer bounds on disposable local HTTP only."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from local_agent.app import create_app
from local_agent.security_headers import PrivateAPIHeaders, MAX_API_BODY_BYTES

try:
    from .test_auth_monitor import loopback
except ImportError:
    from test_auth_monitor import loopback


class APIBodyLimitTests(unittest.TestCase):
    def test_real_http_declared_and_chunked_oversize_and_valid_owner(self):
        with TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            owner = {"Authorization": "Bearer " + app.state.engine.token}
            content_type = {"Content-Type": "application/json"}
            # One-byte-per-character JSON text; the malformed oversized input
            # is synthetic and never reaches the model dispatch.
            marker = b"synthetic-request-marker"
            oversized = b'{"text":"' + marker + b"x" * MAX_API_BODY_BYTES + b'"}'

            with loopback(app) as client:
                for headers in (content_type, {**content_type, **owner}):
                    response = client.post("/api/chat", headers=headers, content=oversized)
                    self.assertEqual(response.status_code, 413, response.text)
                    self.assertEqual(response.json(), {"detail": "API request body exceeds limit"})
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    self.assertNotIn(marker.decode(), response.text)

                    def chunks():
                        for offset in range(0, len(oversized), 32 * 1024):
                            yield oversized[offset:offset+32 * 1024]

                    response = client.post("/api/chat", headers=headers, content=chunks())
                    self.assertEqual(response.request.headers.get("transfer-encoding"), "chunked")
                    self.assertEqual(response.status_code, 413, response.text)
                    self.assertEqual(response.json(), {"detail": "API request body exceeds limit"})
                    self.assertEqual(response.headers["cache-control"], "no-store")

                # The ordinary owner auth boundary and request validation stay
                # intact; a large but legal envelope does not cause a false cap.
                payload = b'{"confirm":true,"ttl_seconds":60}'
                r = client.post("/api/security/sessions", headers=content_type, content=payload)
                self.assertEqual(r.status_code, 401, r.text)
                r = client.post("/api/security/sessions", headers={**content_type, **owner},
                                content=b'{"confirm":"synthetic-request-marker"}')
                self.assertEqual(r.status_code, 400, r.text)
                self.assertNotIn(marker.decode(), r.text)

                # A JSON object followed by legal JSON whitespace at exactly
                # the API body ceiling. Existing file-upload envelopes are
                # substantially smaller than this positive acceptance check.
                exact = payload + b" " * (MAX_API_BODY_BYTES - len(payload))
                r = client.post("/api/security/sessions", headers={**content_type, **owner}, content=exact)
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.headers["cache-control"], "no-store")
                issued = r.json()
                self.assertEqual(issued["expires_seconds"], 60)
                # The real issued owner credential remains usable and
                # explicitly revocable after both oversized requests.
                session = {"Authorization": "Bearer " + issued["session_credential"]}
                self.assertEqual(client.get("/api/dashboard", headers=session).status_code, 200)
                self.assertEqual(client.delete("/api/security/sessions/" + issued["session_id"],
                                               headers=owner).status_code, 200)

            self.assertNotIn(marker, (Path(folder) / "agent.sqlite").read_bytes())

    def test_declared_length_rejected_before_reading_any_frame(self):
        async def attempt(raw_headers, expected):
            received, invoked, sent = [], [], []

            async def app(scope, receive, send):
                invoked.append(True)

            async def receive():
                received.append(True)
                return {"type": "http.request", "body": b"ignored", "more_body": False}

            async def send(message):
                sent.append(message)

            scope = {"type": "http", "path": "/api/chat", "headers": raw_headers,
                     "http_version": "1.1", "method": "POST"}
            await PrivateAPIHeaders(app)(scope, receive, send)
            self.assertEqual(received, [])
            self.assertEqual(invoked, [])
            self.assertEqual(sent[0]["status"], expected)
            self.assertIn((b"cache-control", b"no-store"), sent[0]["headers"])
            self.assertIn("detail", json.loads(sent[1]["body"]))

        for headers, expected in (
            ([(b"content-length", str(MAX_API_BODY_BYTES + 1).encode())], 413),
            ([(b"content-length", b"9" * 200)], 413),
            ([(b"content-length", b"10"), (b"content-length", b"10")], 400),
            ([(b"content-length", b"bad")], 400),
        ):
            asyncio.run(attempt(headers, expected))


if __name__ == "__main__":
    unittest.main()
