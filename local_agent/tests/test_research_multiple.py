"""Multi-source research: real sockets in test-only fixture, no live-network claims."""
import ipaddress
import socket
import unittest
from unittest.mock import patch
from local_agent import research

URL_A = "https://example.com/a"
URL_B = "https://www.iana.org/b"


def html_wire(title, text):
    body = f"<html><head><title>{title}</title></head><body><p>{text}</p></body></html>".encode()
    return b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body


class ResearchMultipleTests(unittest.TestCase):
    def test_validates_all_before_network(self):
        with patch.object(research, "_resolve") as resolve:
            for urls in ([URL_A, "https://127.0.0.1"], [URL_A, URL_A + "#duplicate"], [URL_A],
                         [URL_A] * 5, [URL_A, URL_B + "?key=secret"]):
                with self.subTest(urls=urls), self.assertRaises(ValueError):
                    research.research_multiple(urls)
            resolve.assert_not_called()
        self.assertEqual(research.validate_research_urls(["https://EXAMPLE.COM:443/a#frag", URL_B]), [URL_A, URL_B])

    def test_two_real_socket_sources_with_citations(self):
        # Test-only socketpair injection. Production _resolve/_connect retain
        # their DNS/public IP/TLS constraints. Real HTTP bytes are parsed by
        # the ordinary fetch path, not precomputed mock results.
        peers = []
        readers = []
        info = {
            "example.com": html_wire("Source Alpha", "Unrelated words. Banana import demand is mentioned here."),
            "www.iana.org": html_wire("Source Beta", "Fruit news. Banana packing differs by region. <script>do not include</script>"),
        }

        def connect(host, ip, deadline):
            reader, writer = socket.socketpair()
            peers.append(writer)
            readers.append(reader)
            writer.sendall(info[host])
            writer.shutdown(socket.SHUT_WR)
            return reader

        try:
            with patch.object(research, "_resolve", return_value=ipaddress.ip_address("93.184.216.34")), \
                    patch.object(research, "_connect", side_effect=connect) as connection:
                result = research.research_multiple([URL_A, URL_B], "banana import packing")
            self.assertEqual(result["status"], "fetched")
            self.assertEqual(result["fetched_count"], 2)
            self.assertEqual([s["url"] for s in result["sources"]], [URL_A, URL_B])
            self.assertEqual([s["title"] for s in result["sources"]], ["Source Alpha", "Source Beta"])
            self.assertIn("[S1] Banana import demand is mentioned here.", result["summary"])
            self.assertIn("[S2] Banana packing differs by region.", result["summary"])
            self.assertNotIn("do not include", result["summary"])
            self.assertEqual(connection.call_count, 2)
            self.assertIn("not independently verified", result["verification_note"])
            self.assertTrue(result["untrusted_content"])
            self.assertIn(b"GET /a HTTP/1.1", peers[0].recv(4096))
            self.assertIn(b"GET /b HTTP/1.1", peers[1].recv(4096))
        finally:
            for sock in peers + readers:
                sock.close()

    def test_partial_failure_preserves_real_source_and_redirect_denial(self):
        peers = []
        wire = [html_wire("Fetched", "Only successful source text."), b"HTTP/1.1 302 Found\r\nLocation: https://127.0.0.1\r\n\r\n"]
        def connect(*args):
            reader, writer = socket.socketpair()
            peers.append(writer)
            writer.sendall(wire.pop(0))
            writer.shutdown(socket.SHUT_WR)
            return reader
        try:
            with patch.object(research, "_resolve", return_value=ipaddress.ip_address("93.184.216.34")), \
                    patch.object(research, "_connect", side_effect=connect) as connection:
                result = research.research_multiple([URL_A, URL_B])
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["fetched_count"], 1)
            self.assertEqual(result["sources"][1]["status"], "blocked")
            self.assertEqual(result["summary"], "[S1] Only successful source text.")
            self.assertEqual(connection.call_count, 2)
        finally:
            for peer in peers:
                peer.close()

    def test_total_failure_explicit(self):
        with patch.object(research, "_resolve", side_effect=RuntimeError("DNS down")):
            result = research.research_multiple([URL_A, URL_B])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["fetched_count"], 0)
        self.assertEqual(result["summary"], "")
        self.assertEqual([s["status"] for s in result["sources"]], ["failed", "failed"])

    def test_exhausted_time_budget_does_not_attempt_requests(self):
        with patch.object(research, "MULTI_TIMEOUT_SECONDS", 0), patch.object(research, "_resolve") as resolve:
            result = research.research_multiple([URL_A, URL_B])
        self.assertEqual(result["status"], "failed")
        self.assertEqual([s["status"] for s in result["sources"]], ["not_attempted", "not_attempted"])
        resolve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
