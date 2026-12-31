"""Owner-driven desktop OAuth. No browser cookies, refresh tokens, or cloud broker."""
from __future__ import annotations

import argparse
from contextlib import closing
import base64
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

import httpx

from .credential_vault import CredentialVault, VaultError, _safe_entry
from .google_metadata import OPERATIONS, GoogleMetadataReader, GoogleMetadataError, account_identifier
from .google_resource import RESOURCE

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
FLOW_SECONDS = 180
MAX_JSON = 16384


class OAuthError(RuntimeError):
    """Safe, fixed error messages. Never include credentials, URLs, or response data."""


class DesktopClient:
    def __init__(self, config):
        if not isinstance(config, dict) or set(config) != {"installed"}:
            raise OAuthError("Use a Google Desktop application client JSON file")
        data = config["installed"]
        if not isinstance(data, dict):
            raise OAuthError("Invalid desktop application configuration")
        client_id, client_secret = data.get("client_id"), data.get("client_secret")
        if not isinstance(client_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,180}\.apps\.googleusercontent\.com", client_id):
            raise OAuthError("Invalid Google desktop client ID")
        if not isinstance(client_secret, str) or not re.fullmatch(r"[A-Za-z0-9._~-]{8,256}", client_secret):
            raise OAuthError("Invalid Google desktop client configuration")
        if data.get("auth_uri") not in (AUTH_ENDPOINT, "https://accounts.google.com/o/oauth2/auth") or data.get("token_uri") != TOKEN_ENDPOINT:
            raise OAuthError("Client configuration does not identify fixed Google endpoints")
        uris = data.get("redirect_uris", [])
        if not isinstance(uris, list) or not any(uri in ("http://localhost", "http://127.0.0.1") for uri in uris):
            raise OAuthError("Desktop loopback redirect must be configured")
        self.client_id, self.client_secret = client_id, client_secret

    @classmethod
    def from_file(cls, path):
        path = Path(path).absolute()
        try:
            if path.resolve() != path or _safe_entry(path).st_size > MAX_JSON:
                raise OAuthError("Unsafe desktop client file")
            with path.open("rb") as source:
                raw = source.read(MAX_JSON + 1)
            if len(raw) > MAX_JSON:
                raise OAuthError("Desktop client file exceeds limit")
            return cls(json.loads(raw))
        except (ValueError, UnicodeError, OSError, VaultError):
            raise OAuthError("Desktop client configuration unavailable or invalid") from None


class Flow:
    def __init__(self, client, provider, account, *, _clock=time.monotonic):
        if provider not in OPERATIONS:
            raise OAuthError("Unsupported Google connector")
        account_identifier(account)
        self.client, self.provider, self.account = client, provider, account
        self.scopes = tuple(RESOURCE[provider][2])
        self.verifier = secrets.token_urlsafe(64)
        self.state = secrets.token_urlsafe(32)
        self._clock = _clock
        self.deadline = _clock() + FLOW_SECONDS
        self.bound = False
        self.finished = False
        self.exchanged = False
        self.code = None
        self.denied = False

    def bind(self, port):
        if self.bound or not 1024 <= port <= 65535 or self._clock() >= self.deadline:
            raise OAuthError("Invalid OAuth callback listener")
        self.redirect = f"http://127.0.0.1:{port}/"
        self.host = f"127.0.0.1:{port}"
        self.bound = True

    def authorize_url(self):
        if not self.bound or self.finished or self._clock() >= self.deadline:
            raise OAuthError("OAuth authorization expired or invalid")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")
        return AUTH_ENDPOINT + "?" + urlencode({
            "client_id": self.client.client_id,
            "redirect_uri": self.redirect,
            "response_type": "code",
            "scope": " ".join(self.scopes),
            "state": self.state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "include_granted_scopes": "false",
            "login_hint": self.account,
            "prompt": "consent",
        })

    def accept(self, host, raw_path):
        if not self.bound or self.finished or self._clock() >= self.deadline or host != self.host or len(raw_path) > 8192:
            return False
        try:
            target = urlsplit(raw_path)
            if target.scheme or target.netloc or target.path != "/" or target.fragment:
                return False
            q = parse_qs(target.query, keep_blank_values=True, strict_parsing=True, max_num_fields=16)
            if any(len(values) != 1 for values in q.values()):
                return False
            if not set(q) <= {"state", "code", "error", "error_description", "error_uri", "authuser", "prompt", "scope", "hd"}:
                return False
            state = q.get("state", [""])[0]
            if not state.isascii() or not hmac.compare_digest(state, self.state):
                return False
            if "error" in q:
                if "code" in q:
                    return False
                self.finished = self.denied = True
                return True
            code = q.get("code", [""])[0]
            if not re.fullmatch(r"[A-Za-z0-9._~+/-]{4,4096}", code):
                return False
            self.code = code
            self.finished = True
            return True
        except (ValueError, UnicodeError):
            return False

    def exchange(self, *, should_abort, _transport=None):
        if not self.finished or self.denied or not self.code or self.exchanged or should_abort() or self._clock() >= self.deadline:
            raise OAuthError("OAuth response unavailable, cancelled or already consumed")
        self.exchanged = True
        code, self.code = self.code, None
        verifier, self.verifier = self.verifier, ""
        try:
            with httpx.Client(timeout=httpx.Timeout(8, connect=4), follow_redirects=False, trust_env=False, transport=_transport) as client:
                with client.stream("POST", TOKEN_ENDPOINT, data={
                    "client_id": self.client.client_id, "client_secret": self.client.client_secret, "code": code,
                    "code_verifier": verifier, "redirect_uri": self.redirect, "grant_type": "authorization_code",
                }, headers={"Accept": "application/json", "Accept-Encoding": "identity"}) as response:
                    if response.status_code != 200 or response.headers.get("Content-Encoding", "identity").lower() != "identity" or response.headers.get("Content-Type", "").split(";", 1)[0].lower() != "application/json":
                        raise OAuthError("Google token exchange was denied or unavailable")
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if should_abort() or self._clock() >= self.deadline or len(raw) + len(chunk) > MAX_JSON:
                            raise OAuthError("OAuth exchange cancelled, expired or oversized")
                        raw.extend(chunk)
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise OAuthError("Invalid Google OAuth response")
            token, scopes, expires = data.get("access_token"), data.get("scope"), data.get("expires_in")
            if (not isinstance(token, str) or len(token) > 4096 or not re.fullmatch(r"[A-Za-z0-9._~+/-]{1,4096}=*", token)
                or not isinstance(scopes, str) or set(scopes.split()) != set(self.scopes) or len(scopes.split()) != len(self.scopes)
                or type(expires) is not int or not 0 < expires <= 86400 or str(data.get("token_type", "")).lower() != "bearer"
                or "refresh_token" in data or "id_token" in data):
                raise OAuthError("OAuth response scope or token did not match the exact online grant")
            if should_abort() or self._clock() >= self.deadline:
                raise OAuthError("OAuth exchange cancelled or expired")
            return token, expires
        except (httpx.HTTPError, ValueError, TypeError, UnicodeError):
            raise OAuthError("Google token exchange was unavailable or invalid") from None


class _LoopbackServer(HTTPServer):
    allow_reuse_address = False
    def get_request(self):
        conn, addr = super().get_request()
        conn.settimeout(2)
        return conn, addr

    def handle_error(self, request, client_address):
        # Never print callback values or browser addresses.
        pass


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _respond(self, ok):
        body = (b"Authorization response received. Return to Personal Agent OS." if ok
                else b"Invalid or expired authorization response. Return to the app.")
        self.send_response(200 if ok else 400)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def send_error(self, *_args, **_kwargs):
        self._respond(False)

    def do_GET(self):
        values = self.headers.get_all("Host") or []
        ok = len(values) == 1 and self.server.flow.accept(values[0], self.path)
        self._respond(ok)

    def do_POST(self):
        self._respond(False)


class Loopback:
    def __init__(self, flow):
        self.flow = flow
        self.server = None

    def __enter__(self):
        self.server = _LoopbackServer(("127.0.0.1", 0), _Handler)
        self.server.timeout = .25
        self.server.flow = self.flow
        try:
            self.flow.bind(self.server.server_port)
        except BaseException:
            self.server.server_close()
            raise
        return self

    def wait(self, should_abort):
        while not self.flow.finished:
            if should_abort() or self.flow._clock() >= self.flow.deadline:
                raise OAuthError("OAuth callback cancelled or expired")
            self.server.handle_request()
        if should_abort() or self.flow.denied or self.flow._clock() >= self.flow.deadline:
            raise OAuthError("OAuth authorization denied, cancelled or expired")

    def __exit__(self, *_):
        self.server.server_close()


class _EphemeralVault:
    """Supplies only the exact token and identity to the identity reader, never persistent."""
    def __init__(self, flow, token):
        self.flow, self.token = flow, token

    def _read_for_adapter(self, grant_id, provider, account, scope):
        if grant_id != "ephemeral" or provider != self.flow.provider or account != self.flow.account or scope != OPERATIONS[provider][0]:
            raise OAuthError("Exact OAuth identity grant mismatch")
        return self.token


def provision(flow, vault, token, *, should_abort, confirm_store, _transport=None):
    """Verify the exact identity BEFORE saving one approved metadata-only grant."""
    if should_abort():
        raise OAuthError("OAuth authorization cancelled")
    ephemeral = _EphemeralVault(flow, token)
    GoogleMetadataReader(ephemeral, _transport=_transport).read(flow.provider, "ephemeral", flow.account, should_abort=should_abort)
    if should_abort() or not confirm_store():
        raise OAuthError("Local token storage cancelled")
    if should_abort():
        raise OAuthError("OAuth authorization cancelled")
    scope = OPERATIONS[flow.provider][0]
    approval = vault.request_approval(flow.provider, flow.account, [scope])
    if should_abort():
        raise OAuthError("OAuth authorization cancelled")
    grant = vault.approve(approval["approval"], flow.provider, flow.account, [scope], token)
    if should_abort():
        vault.revoke(grant["grant_id"])
        raise OAuthError("OAuth authorization cancelled")
    return grant


class StopGuard:
    """Observe app STOP, even if a STOP and resume happen between callback polls."""
    def __init__(self, root):
        self.db = Path(root).absolute() / "agent.sqlite"
        self.baseline = self._snapshot()
        if self.baseline is None or self.baseline[1]:
            raise OAuthError("Initialize the app and resume before OAuth authorization")

    def _snapshot(self):
        try:
            st = _safe_entry(self.db)
            with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True, timeout=.25)) as connection:
                stopped = connection.execute("SELECT value FROM settings WHERE key='stopped'").fetchone()
                event = connection.execute("SELECT id FROM events WHERE kind='stop' ORDER BY rowid DESC LIMIT 1").fetchone()
                if stopped is None or stopped[0] not in (0, 1):
                    return None
                return ((st.st_dev, st.st_ino), bool(stopped[0]), event[0] if event else None)
        except (OSError, VaultError, sqlite3.Error, ValueError):
            return None

    def __call__(self):
        return self._snapshot() != self.baseline


def main(argv=None):
    parser = argparse.ArgumentParser(description="Owner-approved read-only Google desktop OAuth")
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--client-config", required=True, type=Path, help="Local Google Desktop OAuth client JSON path")
    parser.add_argument("--provider", required=True, choices=sorted(OPERATIONS))
    args = parser.parse_args(argv)
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise OAuthError("Interactive terminal required")
        root = args.data_dir.absolute()
        guard = StopGuard(root)
        vault = CredentialVault(root)
        if not vault.available():
            raise OAuthError("Secure local credential storage unavailable")
        client = DesktopClient.from_file(args.client_config)
        account = input("Exact Google account email: ").strip()
        flow = Flow(client, args.provider, account)
        print("Only these Google read-only scopes will be requested:")
        for scope in flow.scopes:
            print(" ", scope)
        print("Account identity metadata will be checked once, after consent.")
        if input("Type AUTHORIZE to open the official Google consent page: ") != "AUTHORIZE" or guard():
            raise OAuthError("OAuth authorization cancelled")
        with Loopback(flow) as loop:
            if not webbrowser.open(flow.authorize_url(), new=2):
                raise OAuthError("Unable to open system browser")
            print("Complete consent in your browser, then return here. Do not paste codes or passwords.")
            loop.wait(guard)
        token, expires = flow.exchange(should_abort=guard)
        grant = provision(flow, vault, token, should_abort=guard,
                          confirm_store=lambda: input("Exact identity matched. Type STORE to save the expiring read-only grant: ") == "STORE")
        print(json.dumps({"grant": grant, "provider_access_token_lifetime_seconds": expires, "refresh_enabled": False}))
        return 0
    except (OAuthError, GoogleMetadataError, VaultError, EOFError, KeyboardInterrupt, OSError):
        print("Google OAuth unavailable, cancelled, denied, or invalid. No credential printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
