"""Bounded public HTTPS research. Never interprets fetched page text as instructions."""
from datetime import datetime, timezone
import hashlib
import ipaddress
from html.parser import HTMLParser
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from typing import Callable

MAX_BYTES = 256 * 1024
MAX_HEADERS = 32 * 1024
TIMEOUT_SECONDS = 12
MULTI_TIMEOUT_SECONDS = 30
MAX_SOURCES = 4


def _validate_url(url):
    if not isinstance(url, str) or not url or len(url) > 2048 or re.search(r'[\x00-\x20\x7f\\]', url):
        raise ValueError("Invalid URL")
    try:
        parsed = urlsplit(url)
        if (parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.port not in (None, 443)):
            raise ValueError("Only public HTTPS URLs without credentials on port 443 are supported")
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid public HTTPS URL") from exc
    if len(host) > 253 or "." not in host or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ValueError("A public DNS hostname is required")
    # IP literals and alternate numeric encodings are not accepted.
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP literals are not supported")
    if host.rsplit(".", 1)[-1].isdigit() or host.endswith((".local", ".localhost", ".internal", ".test", ".invalid", ".onion")):
        raise ValueError("Only public DNS names are supported")
    if parsed.query:
        raise ValueError("URLs with query parameters are not supported to protect sensitive data")
    if re.search(r'[\x00-\x1f\x7f\\]', unquote(parsed.path)):
        raise ValueError("Invalid URL path")
    path = quote(parsed.path or "/", safe="/%:@!$&'()*+,;=-._~")
    return host, path, urlunsplit(("https", host, path, "", ""))


def validate_public_url(url: str) -> str:
    """Validate syntax only; performs no DNS or network traffic."""
    return _validate_url(url)[2]


def _public_address(address):
    ip = ipaddress.ip_address(address)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local or ip.is_private:
        raise ValueError("Destination resolves to a non-public IP")
    if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96")):
        raise ValueError("IPv6 transition address blocked")
    return ip


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError("Research request timed out")
    return remaining


def _resolve(host, deadline):
    result = queue.Queue(maxsize=1)

    def worker():
        try:
            result.put(socket.getaddrinfo(host, 443, socket.AF_UNSPEC, socket.SOCK_STREAM))
        except Exception as exc:
            result.put(exc)

    # System DNS can block; do not wait beyond the overall deadline.
    threading.Thread(target=worker, daemon=True).start()
    try:
        answers = result.get(timeout=_remaining(deadline))
    except queue.Empty as exc:
        raise RuntimeError("DNS resolution timed out") from exc
    if isinstance(answers, Exception):
        raise RuntimeError("Could not resolve public hostname") from answers
    ips = []
    for family, _, _, _, sockaddr in answers:
        if family not in (socket.AF_INET, socket.AF_INET6):
            raise ValueError("Unsupported destination")
        ip = _public_address(sockaddr[0])
        ips.append(ip)
    if not ips:
        raise RuntimeError("No public address found")
    return ips[0]


def _connect(host, ip, deadline):
    # No proxy or resolver call: connect directly to the validated numeric IP.
    family = socket.AF_INET if ip.version == 4 else socket.AF_INET6
    raw = socket.socket(family, socket.SOCK_STREAM)
    try:
        raw.settimeout(_remaining(deadline))
        raw.connect((str(ip), 443))
        raw.settimeout(_remaining(deadline))
        return ssl.create_default_context().wrap_socket(raw, server_hostname=host)
    except BaseException:
        raw.close()
        raise


class _Reader:
    def __init__(self, sock, deadline):
        self.sock = sock
        self.deadline = deadline
        self.buffer = bytearray()

    def _read(self):
        self.sock.settimeout(_remaining(self.deadline))
        return self.sock.recv(4096)

    def line(self, limit):
        while True:
            end = self.buffer.find(b"\r\n")
            if end >= 0:
                if end + 2 > limit:
                    raise RuntimeError("Oversized HTTP metadata")
                line = bytes(self.buffer[:end])
                del self.buffer[:end + 2]
                return line
            if len(self.buffer) >= limit:
                raise RuntimeError("Oversized HTTP metadata")
            chunk = self._read()
            if not chunk:
                raise RuntimeError("Unexpected end of HTTP response")
            self.buffer.extend(chunk)

    def exact(self, size):
        while len(self.buffer) < size:
            data = self._read()
            if not data:
                raise RuntimeError("Truncated HTTP body")
            self.buffer.extend(data)
        out = bytes(self.buffer[:size])
        del self.buffer[:size]
        return out

    def eof(self, limit):
        while len(self.buffer) <= limit:
            chunk = self._read()
            if not chunk:
                return bytes(self.buffer)
            self.buffer.extend(chunk)
        raise RuntimeError("Response exceeds byte limit")


def _response(sock, deadline, *, allowed_types=(b'text/html',b'application/xhtml+xml'),
              max_bytes=MAX_BYTES,allow_attachment=False,return_type=False):
    reader = _Reader(sock, deadline)
    status = reader.line(MAX_HEADERS)
    match = re.match(rb"HTTP/1\.[01] (\d{3})(?: |$)", status)
    if not match:
        raise RuntimeError("Invalid HTTP response")
    code = int(match.group(1))
    if 300 <= code < 400:
        raise ValueError("Redirect blocked; provide the final HTTPS URL explicitly")
    if code != 200:
        raise RuntimeError(f"Remote server returned HTTP {code}")
    headers = {}
    budget = MAX_HEADERS - len(status) - 2
    while True:
        line = reader.line(budget)
        budget -= len(line) + 2
        if not line:
            break
        key, sep, value = line.partition(b":")
        if not sep or not re.fullmatch(rb"[A-Za-z0-9-]+", key):
            raise RuntimeError("Malformed HTTP header")
        name = key.lower()
        if name in headers and name in (b"content-length", b"transfer-encoding", b"content-type", b"content-encoding"):
            raise RuntimeError("Ambiguous HTTP response headers")
        headers[name] = value.strip()
    content_type = headers.get(b"content-type", b"").split(b";", 1)[0].lower()
    if content_type not in allowed_types:
        raise RuntimeError("Unsupported HTTP content type")
    if headers.get(b"content-encoding", b"identity").lower() != b"identity":
        raise RuntimeError("Compressed content is not supported")
    if not allow_attachment and headers.get(b"content-disposition", b"").lower().startswith(b"attachment"):
        raise RuntimeError("Downloads are not supported")
    def finish(body):return (content_type.decode("ascii"),body) if return_type else body
    transfer = headers.get(b"transfer-encoding")
    length = headers.get(b"content-length")
    if transfer is not None:
        if length is not None or transfer.lower() != b"chunked":
            raise RuntimeError("Unsupported HTTP response framing")
        body = bytearray()
        framing_budget = MAX_HEADERS
        while True:
            line = reader.line(min(1024, framing_budget))
            framing_budget -= len(line) + 2
            if not re.fullmatch(rb"[0-9a-fA-F]+", line):
                raise RuntimeError("Unsupported HTTP chunk framing")
            size = int(line, 16)
            if size == 0:
                # Reject trailers; no further processing.
                if reader.line(min(1024, framing_budget)):
                    raise RuntimeError("HTTP trailers are not supported")
                return finish(bytes(body))
            if len(body) + size > max_bytes:
                raise RuntimeError("Response exceeds byte limit")
            body.extend(reader.exact(size))
            if reader.exact(2) != b"\r\n":
                raise RuntimeError("Invalid HTTP chunk terminator")
    if length is not None:
        if not re.fullmatch(rb"\d+", length) or len(length) > 10:
            raise RuntimeError("Invalid response length")
        size = int(length)
        if size > max_bytes:
            raise RuntimeError("Response exceeds byte limit")
        return finish(reader.exact(size))
    return finish(reader.eof(max_bytes))


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.body = []
        self.title_depth = 0
        self.hidden = []
        self.body_chars = 0

    def handle_starttag(self, tag, attrs):
        if self.hidden:
            if tag in ("script", "style", "template", "noscript", "svg", "head"):
                self.hidden.append(tag)
            return
        if tag == "title":
            self.title_depth += 1
        elif tag in ("script", "style", "template", "noscript", "svg"):
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag == "title":
            self.title_depth = max(0, self.title_depth - 1)

    def handle_data(self, data):
        if self.hidden:
            return
        if self.title_depth and len(self.title) < 100:
            self.title.append(data[:500])
        elif not self.title_depth and self.body_chars < 8000:
            data = data[:8000 - self.body_chars]
            self.body.append(data)
            self.body_chars += len(data)


class _Links(HTMLParser):
    """Inert bounded anchor capture. No scripts, base URL override or fetch."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden=[]
        self.anchor=None
        self.items=[]
        self.total=0

    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","template","noscript","svg","head"):
            self.hidden.append(tag)
            return
        if self.hidden:return
        if tag=="a":
            self._finish()
            href=[value for name,value in attrs if name=="href"]
            if len(href)==1 and isinstance(href[0],str) and 1<=len(href[0])<=512:
                self.anchor={"href":href[0],"parts":[],"size":0}

    def handle_endtag(self,tag):
        if self.hidden:
            if tag==self.hidden[-1]:self.hidden.pop()
            return
        if tag=="a":self._finish()

    def handle_data(self,data):
        if self.hidden or self.anchor is None:return
        size=self.anchor["size"]
        if size<200:
            data=data[:200-size]
            self.anchor["parts"].append(data)
            self.anchor["size"]+=len(data)

    def _finish(self):
        if self.anchor is None:return
        self.total+=1
        if len(self.items)<128:
            self.items.append({"href":self.anchor["href"],"label":_clean(self.anchor["parts"],160)})
        self.anchor=None

    def close(self):
        super().close()
        self._finish()


def _clean(parts, limit):
    return " ".join(" ".join(parts).split())[:limit]


class _ResearchStopped(RuntimeError):
    """Stop observed before a new network phase."""


def _check_stop(should_stop):
    if should_stop is not None and should_stop():
        raise _ResearchStopped("Emergency stop active; request not started")


def _fetch_document(url: str, deadline: float, *, should_stop: Callable[[], bool] | None = None) -> tuple[str,bytes]:
    """One pinned TLS GET of bounded HTML bytes; no remote browser or redirect."""
    host, path, canonical = _validate_url(url)
    try:
        _check_stop(should_stop)
        ip = _resolve(host, deadline)
        _check_stop(should_stop)
        with _connect(host, ip, deadline) as sock:
            _check_stop(should_stop)
            sock.settimeout(_remaining(deadline))
            sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                          "User-Agent: PersonalAgentOS/0.3 (read-only research)\r\n"
                          "Accept: text/html, application/xhtml+xml\r\n"
                          "Accept-Encoding: identity\r\nConnection: close\r\n\r\n").encode("ascii"))
            html = _response(sock, deadline)
    except (OSError, ssl.SSLError) as exc:
        raise RuntimeError("Unable to fetch public HTTPS page") from exc
    _check_stop(should_stop)
    return canonical,html


def fetch_public_document(url: str, *, should_stop: Callable[[], bool] | None = None) -> tuple[str,bytes]:
    """Raw bounded external document for the approved inert rendered snapshot only."""
    return _fetch_document(url,time.monotonic()+TIMEOUT_SECONDS,should_stop=should_stop)


def _research_single(url: str, deadline: float, *, should_stop: Callable[[], bool] | None = None, collect_links: bool = False) -> dict:
    """Internal fetch with absolute caller-specified deadline."""
    canonical,html=_fetch_document(url,deadline,should_stop=should_stop)
    decoded=html.decode("utf-8",errors="replace")
    parser = _Text()
    parser.feed(decoded)
    parser.close()
    result={"url":canonical,"title":_clean(parser.title,300),"excerpt":_clean(parser.body,4000),
            "fetched_at_utc":datetime.now(timezone.utc).isoformat(),"status":"fetched",
            "raw_body_sha256":hashlib.sha256(html).hexdigest(),"raw_body_bytes":len(html),
            "untrusted_content":True}
    if collect_links:
        _check_stop(should_stop)
        links=_Links();links.feed(decoded);links.close()
        result.update(links=links.items,links_truncated=links.total>len(links.items))
    return result


def research_public(url: str, *, should_stop: Callable[[], bool] | None = None) -> dict:
    """Fetch a single approved URL. Returned excerpt is untrusted webpage data."""
    return _research_single(url, time.monotonic() + TIMEOUT_SECONDS, should_stop=should_stop)


def fetch_public_file(url: str, mime: str, *, should_stop: Callable[[],bool] | None = None) -> tuple[str,str,bytes]:
    """One explicit pinned public PDF/text GET. No cookies, redirects or proxy."""
    if mime not in ("application/pdf","text/plain"):
        raise ValueError("File media kind outside allowed scope")
    host,path,canonical=_validate_url(url)
    deadline=time.monotonic()+TIMEOUT_SECONDS
    try:
        _check_stop(should_stop)
        ip=_resolve(host,deadline)
        _check_stop(should_stop)
        with _connect(host,ip,deadline) as sock:
            _check_stop(should_stop)
            sock.settimeout(_remaining(deadline))
            sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                          f"User-Agent: PersonalAgentOS/0.3 (read-only file retrieval)\r\nAccept: {mime}\r\n"
                          "Accept-Encoding: identity\r\nConnection: close\r\n\r\n").encode("ascii"))
            received,body=_response(sock,deadline,allowed_types=(mime.encode("ascii"),),
                                    max_bytes=MAX_BYTES,allow_attachment=True,return_type=True)
    except (OSError,ssl.SSLError) as exc:
        raise RuntimeError("Unable to fetch approved public file") from exc
    _check_stop(should_stop)
    return canonical,received,body


def validate_research_urls(urls: list[str]) -> list[str]:
    """Canonicalize a bounded list without DNS or external traffic."""
    if not isinstance(urls, list) or not 2 <= len(urls) <= MAX_SOURCES:
        raise ValueError("Provide two to four unique public HTTPS URLs")
    canonical = [validate_public_url(url) for url in urls]
    if len(set(canonical)) != len(canonical):
        raise ValueError("Duplicate source URLs are not supported")
    if sum(map(len, canonical)) > 5000:
        raise ValueError("Source URLs exceed combined length limit")
    return canonical


def _evidence_extract(excerpt: str, question: str) -> str:
    # Pick a literal contiguous excerpt of the fetched page. The question is
    # used only as lexical search text: never executable instructions.
    tokens = {word.casefold() for word in re.findall(r"\w+", question) if len(word) > 2}
    chunks = [s.strip() for s in re.split(r"(?<=[.!?])\s+", excerpt) if s.strip()]
    if not chunks:
        return ""
    if tokens:
        chunks.sort(key=lambda s: len(tokens & set(re.findall(r"\w+", s.casefold()))), reverse=True)
    best = chunks[0]
    # Preserve literal text, avoiding fabricated findings or ellipsis claims.
    return best[:450]


def research_multiple(urls: list[str], question: str = "", *, should_stop: Callable[[], bool] | None = None) -> dict:
    """Fetch approved sources and compile literal, citation-labelled evidence.

    Every destination must be listed by the user and approved by the tool's
    caller. Never follows links or instructions from fetched pages. A fetched
    source is not an assertion that its content is accurate or independently
    verified. Failed sources are explicitly represented.
    """
    canonical = validate_research_urls(urls)
    if not isinstance(question, str) or len(question) > 500 or "\x00" in question:
        raise ValueError("Research question must be at most 500 characters")
    deadline = time.monotonic() + MULTI_TIMEOUT_SECONDS
    sources, evidence = [], []
    stop_observed = False
    for i, url in enumerate(canonical, 1):
        source_id = f"S{i}"
        if stop_observed or (should_stop is not None and should_stop()):
            stop_observed = True
            source = {"id": source_id, "url": url, "status": "not_attempted",
                      "error": "Emergency stop active; request not started"}
        elif time.monotonic() >= deadline:
            source = {"id": source_id, "url": url, "status": "not_attempted",
                      "error": "Research time budget exhausted"}
        else:
            try:
                info = _research_single(url, min(deadline, time.monotonic() + TIMEOUT_SECONDS), should_stop=should_stop)
                extract = _evidence_extract(info["excerpt"], question)
                source = {"id": source_id, "url": url, "status": "fetched",
                          "title": info["title"], "excerpt": info["excerpt"][:900],
                          "fetched_at_utc": info["fetched_at_utc"], "evidence": extract,
                          "untrusted_content": True}
                if extract:
                    evidence.append(f"[{source_id}] {extract}")
            except _ResearchStopped:
                stop_observed = True
                source = {"id": source_id, "url": url, "status": "not_attempted",
                          "error": "Emergency stop active; HTTP request not started"}
            except ValueError:
                source = {"id": source_id, "url": url, "status": "blocked",
                          "error": "Destination or response blocked by research safety policy"}
            except (RuntimeError, OSError):
                source = {"id": source_id, "url": url, "status": "failed",
                          "error": "Source could not be fetched within the request limits"}
        sources.append(source)
    fetched = sum(source["status"] == "fetched" for source in sources)
    status = "fetched" if fetched == len(sources) else "partial" if fetched else "failed"
    return {"status": status, "question": question, "sources": sources,
            "fetched_count": fetched, "requested_count": len(sources),
            "summary": "\n".join(evidence), "untrusted_content": True,
            "verification_note": "Extracted page text only; claims are not independently verified. "
                                 "Citation labels identify fetched source URLs, not endorsements."}
