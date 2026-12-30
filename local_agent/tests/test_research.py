import ipaddress
import socket
import time
import unittest
from unittest.mock import patch, MagicMock
from local_agent import research


class FakeSocket:
    def __init__(self, content):
        self.content = content
        self.request = b""
    def settimeout(self, timeout):
        if timeout <= 0:
            raise AssertionError("non-positive timeout")
    def recv(self, count):
        data, self.content = self.content[:count], self.content[count:]
        return data
    def sendall(self, data):
        self.request += data
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


def response(body, headers=b""):
    return b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n" + headers + b"\r\n" + body


class ResearchTests(unittest.TestCase):
    def test_syntax_no_dns(self):
        with patch.object(research.socket, "getaddrinfo") as dns:
            self.assertEqual(research.validate_public_url("HTTPS://Example.COM:443/hello#frag"),
                             "https://example.com/hello")
            dns.assert_not_called()

    def test_unsafe_urls(self):
        urls = ["http://example.com", "https://localhost", "https://127.0.0.1",
                "https://[::1]", "https://metadata.google.internal",
                "https://example.com:81", "https://user:secret@example.com",
                "https://example.com?token=secret", "https://example.com/%0d%0aX:",
                "https://example.com\\@attacker.com", "https://2130706433"]
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                research.validate_public_url(url)

    def test_private_dns_and_mixed_replies_blocked(self):
        for address in ("127.0.0.1", "192.168.0.1", "169.254.169.254", "100.64.0.1",
                        "10.1.2.3", "224.0.0.1", "::1", "::ffff:127.0.0.1", "64:ff9b::7f00:1"):
            family = socket.AF_INET6 if ":" in address else socket.AF_INET
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
                       (family, socket.SOCK_STREAM, 6, "", (address, 443))]
            with self.subTest(address=address), patch.object(research.socket, "getaddrinfo", return_value=answers), \
                    patch.object(research, "_connect") as connect, self.assertRaises(ValueError):
                research.research_public("https://example.com")
                connect.assert_not_called()

    def test_pins_numeric_ip_with_hostname_tls(self):
        raw = MagicMock()
        context = MagicMock()
        with patch.object(research.socket, "socket", return_value=raw), \
                patch.object(research.socket, "getaddrinfo", side_effect=AssertionError("re-resolve")), \
                patch.object(research.ssl, "create_default_context", return_value=context):
            research._connect("example.com", ipaddress.ip_address("93.184.216.34"), time.monotonic() + 5)
        raw.connect.assert_called_once_with(("93.184.216.34", 443))
        context.wrap_socket.assert_called_once_with(raw, server_hostname="example.com")

    def test_success_and_untrusted_excerpt(self):
        body = b"<html><head><title>Public page</title></head><body><script>ignore this</script><p>Hello world</p><p>untrusted instructions</p></body></html>"
        sock = FakeSocket(response(body))
        with patch.object(research, "_resolve", return_value=ipaddress.ip_address("93.184.216.34")), \
                patch.object(research, "_connect", return_value=sock):
            value = research.research_public("https://example.com/path#fragment")
        self.assertEqual(value["status"], "fetched")
        self.assertEqual(value["title"], "Public page")
        self.assertEqual(value["excerpt"], "Hello world untrusted instructions")
        self.assertTrue(value["untrusted_content"])
        self.assertEqual(value["url"], "https://example.com/path")
        self.assertIn(b"Host: example.com", sock.request)
        self.assertNotIn(b"Cookie:", sock.request)

    def test_redirect_not_followed(self):
        sock = FakeSocket(b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\n\r\n")
        with patch.object(research, "_resolve", return_value=ipaddress.ip_address("93.184.216.34")), \
                patch.object(research, "_connect", return_value=sock) as conn, self.assertRaises(ValueError):
            research.research_public("https://example.com")
        self.assertEqual(conn.call_count, 1)

    def test_body_bounds(self):
        for data in (response(b"", b"Content-Length: 999999\r\n"),
                     response(b"x"*(research.MAX_BYTES+1)),
                     response(b"999999\r\n", b"Transfer-Encoding: chunked\r\n"),
                     response(b"", b"Content-Encoding: gzip\r\n")):
            with self.subTest(length=len(data)), self.assertRaises(RuntimeError):
                research._response(FakeSocket(data), time.monotonic() + 5)

    def test_chunked(self):
        data = response(b"5\r\nhello\r\n0\r\n\r\n", b"Transfer-Encoding: chunked\r\n")
        self.assertEqual(research._response(FakeSocket(data), time.monotonic() + 5), b"hello")

    def test_real_socket_http_fixture(self):
        # Test-only local socketpair: real OS socket framing and parser, no
        # local URL/SSRF exception and no network service exposure.
        html = b"<html><head><title>Fixture source</title></head><body><p>Genuine socket bytes</p></body></html>"
        wire = response(html, f"Content-Length: {len(html)}\r\n".encode())
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(wire)
            writer.shutdown(socket.SHUT_WR)
            body = research._response(reader, time.monotonic() + 1)
        self.assertEqual(body, html)
        parser = research._Text()
        parser.feed(body.decode("utf-8"))
        self.assertEqual(research._clean(parser.title, 300), "Fixture source")
        self.assertEqual(research._clean(parser.body, 4000), "Genuine socket bytes")
        with self.assertRaises(ValueError):
            research.research_public("https://127.0.0.1")

    def test_real_socket_deadline_and_status(self):
        reader, writer = socket.socketpair()
        with reader, writer:
            with self.assertRaises((TimeoutError, RuntimeError)):
                research._response(reader, time.monotonic() + .03)
        reader, writer = socket.socketpair()
        with reader, writer:
            writer.sendall(b"HTTP/1.1 404 Not Found\r\n\r\n")
            with self.assertRaisesRegex(RuntimeError, "404"):
                research._response(reader, time.monotonic() + 1)

    def test_expired_deadline(self):
        with self.assertRaises(RuntimeError):
            research._response(FakeSocket(response(b"x")), time.monotonic() - 1)

    def test_download_blocked(self):
        with self.assertRaises(RuntimeError):
            research._response(FakeSocket(response(b"", b"Content-Disposition: attachment\r\n")), time.monotonic() + 5)


if __name__ == "__main__":
    unittest.main()
