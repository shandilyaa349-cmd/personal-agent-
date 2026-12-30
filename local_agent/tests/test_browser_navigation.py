import socket
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent import research, browser_navigation as nav
from local_agent.tests.test_research import FakeSocket, response


class ScopedNavigationTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name))
        self.client = TestClient(self.app)
        self.client.headers["Authorization"] = "Bearer " + self.app.state.engine.token
        self.preview = "/api/browser-lab/navigation/preview"
        self.read = "/api/browser-lab/navigation/read"
        self.url = "https://example.com/path"

    def token(self):
        r = self.client.post(self.preview, json={"url": self.url})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["network_used"])
        return r.json()["approval_token"]

    def read_token(self, token, url=None):
        return self.client.post(self.read, json={"url": url or self.url, "approval_token": token})

    def test_no_network_before_approval_and_exact_scope(self):
        with patch.object(research.socket, "getaddrinfo") as dns:
            token = self.token()
            self.assertEqual(self.read_token(token, self.url + "2").status_code, 403)
            self.assertEqual(self.read_token("invalid").status_code, 403)
            self.assertEqual(TestClient(self.app).post(self.preview, json={"url": self.url}).status_code, 401)
            dns.assert_not_called()
            folder = TemporaryDirectory()
            self.addCleanup(folder.cleanup)
            other = create_app(Path(folder.name))
            c = TestClient(other)
            c.headers["Authorization"] = "Bearer " + other.state.engine.token
            self.assertEqual(c.post(self.read, json={"url": self.url, "approval_token": token}).status_code, 403)
            dns.assert_not_called()

    def test_ambiguous_and_nonpublic_syntax_denied(self):
        bad = ["http://example.com", "file:///tmp/test", "ws://example.com",
               "https://localhost", "https://127.0.0.1", "https://[::1]",
               "https://private.internal/path", "https://example.com:443/path",
               "https://user:secret@example.com/path", self.url + "?x=1",
               self.url + "#h", self.url + "/../b", self.url + "/./b",
               self.url + "//b", self.url + "/%2e%2e", "https://example.com\\x"]
        with patch.object(research.socket, "getaddrinfo") as dns:
            for url in bad:
                with self.subTest(url=url):
                    self.assertEqual(self.client.post(self.preview, json={"url": url}).status_code, 422)
            dns.assert_not_called()

    def test_mixed_public_private_dns_aborts_before_connect(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
                   (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        token = self.token()
        with patch.object(research.socket, "getaddrinfo", return_value=answers), patch.object(research, "_connect") as conn:
            self.assertEqual(self.read_token(token).status_code, 502)
            conn.assert_not_called()
        self.assertEqual(self.read_token(token).status_code, 403)

    def test_inert_single_document_and_redirect_download_rejection(self):
        body = b'<title>Fixture</title><p>Visible</p><script>open("/popup");new WebSocket("wss://remote.net")</script><iframe src="https://remote.net"></iframe><img src="/img"><a href="/next">link</a><meta http-equiv="refresh" content="0;url=/next">'
        dns_answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        for wire, status in [(response(body), 200),
                             (b"HTTP/1.1 302 Found\r\nLocation: https://remote.net/\r\n\r\n", 502),
                             (response(body, b"Content-Disposition: attachment\r\n"), 502)]:
            with self.subTest(status=status), patch.object(research.socket, "getaddrinfo", return_value=dns_answers) as dns:
                token = self.token()
                sock = FakeSocket(wire)
                with patch.object(research, "_connect", return_value=sock) as conn:
                    result = self.read_token(token)
                self.assertEqual(result.status_code, status, result.text)
                self.assertEqual(conn.call_count, 1)
                self.assertEqual(dns.call_count, 1)
                self.assertIn(b"GET /path HTTP/1.1", sock.request)
                self.assertNotIn(b"Cookie:", sock.request)
                self.assertNotIn(b"Authorization:", sock.request)
                if status == 200:
                    data = result.json()
                    self.assertEqual(data["excerpt"], "Visible link")
                    self.assertFalse(data["interactive"])
                    self.assertFalse(data["subresources_loaded"])
                    self.assertTrue(data["untrusted_content"])

    def test_expired_token_and_stop(self):
        token = self.token()
        with nav._LOCK:
            url, _, app = nav._PENDING[token]
            nav._PENDING[token] = (url, -1, app)
        with patch.object(research.socket, "getaddrinfo") as dns:
            self.assertEqual(self.read_token(token).status_code, 403)
            valid_token = self.token()
            self.assertEqual(self.client.post("/api/stop").status_code, 200)
            self.assertEqual(self.client.post(self.preview, json={"url": self.url}).status_code, 423)
            self.assertEqual(self.read_token(valid_token).status_code, 423)
            self.assertEqual(self.client.post("/api/resume").status_code, 200)
            self.assertEqual(self.read_token(valid_token).status_code, 403)
            dns.assert_not_called()


if __name__ == "__main__":
    unittest.main()
