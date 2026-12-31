"""Local synthetic OAuth acceptance, including a real loopback HTTP callback."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from local_agent.credential_vault import CredentialVault
from local_agent.engine import Engine
from local_agent.google_metadata import GoogleMetadataError, OPERATIONS
from local_agent.google_oauth import (
    AUTH_ENDPOINT, TOKEN_ENDPOINT, DesktopClient, Flow, Loopback, OAuthError, StopGuard, provision,
)
from local_agent.google_resource import RESOURCE
from local_agent.tests.test_credential_vault import SyntheticSecureProvider

ACCOUNT = "fixture@example.test"
TOKEN = "synthetic-access-token"
CODE = "fixture-authorization-code"
CLIENT = {"installed": {
    "client_id": "123456789-desktop.apps.googleusercontent.com", "client_secret": "synthetic-client-secret",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": TOKEN_ENDPOINT, "redirect_uris": ["http://localhost"],
}}

class OAuthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.client = DesktopClient(CLIENT)

    def flow(self, provider="gmail"):
        f = Flow(self.client, provider, ACCOUNT)
        f.bind(32789)
        self.assertTrue(f.accept(f.host, "/?" + urlencode({"state": f.state, "code": CODE})))
        return f

    def test_exact_scope_and_pkce(self):
        for provider in OPERATIONS:
            f = Flow(self.client, provider, ACCOUNT)
            f.bind(32789)
            url = urlsplit(f.authorize_url())
            self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", AUTH_ENDPOINT)
            params = parse_qs(url.query)
            self.assertEqual(set(params["scope"][0].split()), set(RESOURCE[provider][2]))
            self.assertEqual(params["redirect_uri"], ["http://127.0.0.1:32789/"])
            self.assertEqual(params["access_type"], ["online"])
            self.assertEqual(params["include_granted_scopes"], ["false"])
            self.assertEqual(params["code_challenge_method"], ["S256"])
            self.assertEqual(params["code_challenge"][0], base64.urlsafe_b64encode(
                hashlib.sha256(f.verifier.encode()).digest()).decode().rstrip("="))
            self.assertNotIn(self.client.client_secret, f.authorize_url())
            self.assertNotIn(f.verifier, f.authorize_url())

    def test_expiry_denial_and_malformed_callback(self):
        now = [100.0]
        f = Flow(self.client, "gmail", ACCOUNT, _clock=lambda: now[0])
        f.bind(32789)
        for host, query in [
            ("evil.invalid", {"state": f.state, "code": CODE}),
            (f.host, {"state": "wrong-state", "code": CODE}),
            (f.host, {"state": f.state, "code": CODE, "access_token": TOKEN}),
        ]:
            self.assertFalse(f.accept(host, "/?" + urlencode(query)))
        self.assertFalse(f.accept(f.host, "/?state=" + f.state + "&state=" + f.state + "&code=" + CODE))
        self.assertFalse(f.accept(f.host, "/other?" + urlencode({"state": f.state, "code": CODE})))
        now[0] = f.deadline
        self.assertFalse(f.accept(f.host, "/?" + urlencode({"state": f.state, "code": CODE})))
        self.assertRaises(OAuthError, f.authorize_url)
        f = Flow(self.client, "gmail", ACCOUNT)
        f.bind(32789)
        self.assertTrue(f.accept(f.host, "/?" + urlencode({"state": f.state, "error": "access_denied"})))
        self.assertFalse(f.accept(f.host, "/?" + urlencode({"state": f.state, "code": CODE})))
        self.assertRaises(OAuthError, f.exchange, should_abort=lambda: False)

    def test_real_loopback_callback_and_replay(self):
        f = Flow(self.client, "drive", ACCOUNT)
        errors = []
        with Loopback(f) as loop:
            port = loop.server.server_port
            self.assertEqual(loop.server.server_address[0], "127.0.0.1")
            def client_thread():
                try:
                    for params, expected in [({"state": "wrong", "code": CODE}, 400), ({"state": f.state, "code": CODE}, 200)]:
                        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                        conn.request("GET", "/?" + urlencode(params))
                        response = conn.getresponse()
                        self.assertEqual(response.status, expected)
                        self.assertEqual(response.getheader("Cache-Control"), "no-store")
                        body = response.read().decode()
                        self.assertNotIn(CODE, body)
                        self.assertNotIn(f.state, body)
                        conn.close()
                except BaseException as exc:
                    errors.append(exc)
            thread = threading.Thread(target=client_thread)
            thread.start()
            loop.wait(lambda: bool(errors))
            thread.join(6)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertEqual(f.code, CODE)
            self.assertFalse(f.accept(f.host, "/?" + urlencode({"state": f.state, "code": CODE})))
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=.5)
        with self.assertRaises(OSError):
            conn.connect()
        conn.close()

    def test_exact_exchange_response_and_no_replay(self):
        for provider in OPERATIONS:
            f = self.flow(provider)
            verifier = f.verifier
            calls = []
            def response(req):
                calls.append(req)
                self.assertEqual(req.method, "POST")
                self.assertEqual(str(req.url), TOKEN_ENDPOINT)
                fields = parse_qs(req.content.decode())
                self.assertEqual(fields["code"], [CODE])
                self.assertEqual(fields["code_verifier"], [verifier])
                self.assertEqual(fields["redirect_uri"], [f.redirect])
                self.assertEqual(fields["grant_type"], ["authorization_code"])
                self.assertEqual(fields["client_secret"], [self.client.client_secret])
                return httpx.Response(200, json={"access_token": TOKEN, "scope": " ".join(f.scopes),
                                                   "token_type": "Bearer", "expires_in": 3600})
            transport = httpx.MockTransport(response)
            self.assertEqual(f.exchange(should_abort=lambda: False, _transport=transport), (TOKEN, 3600))
            self.assertIsNone(f.code)
            self.assertEqual(f.verifier, "")
            self.assertRaises(OAuthError, f.exchange, should_abort=lambda: False, _transport=transport)
            self.assertEqual(len(calls), 1)

    def test_reject_broader_partial_refresh_redirect_and_stop(self):
        for mode in ("extra", "partial", "refresh", "redirect", "expired", "oversized", "cancel"):
            f = self.flow("calendar")
            aborted = [False]
            calls = []
            def response(req):
                calls.append(req)
                data = {"access_token": TOKEN, "scope": " ".join(f.scopes), "token_type": "Bearer", "expires_in": 3600}
                if mode == "extra":
                    data["scope"] += " https://www.googleapis.com/auth/gmail.modify"
                elif mode == "partial":
                    data["scope"] = f.scopes[0]
                elif mode == "refresh":
                    data["refresh_token"] = "synthetic-refresh"
                elif mode == "redirect":
                    return httpx.Response(302, headers={"Location":"https://example.invalid"})
                elif mode == "expired":
                    data["expires_in"] = 0
                elif mode == "oversized":
                    data["unused"] = "x" * 20000
                elif mode == "cancel":
                    aborted[0] = True
                return httpx.Response(200, json=data)
            with self.assertRaises(OAuthError):
                f.exchange(should_abort=lambda: aborted[0], _transport=httpx.MockTransport(response))
            self.assertEqual(len(calls), 1)

    def test_exact_identity_and_storage_approval(self):
        for provider in OPERATIONS:
            f = self.flow(provider)
            vault = CredentialVault(self.root, _provider=SyntheticSecureProvider())
            observed = [ACCOUNT]
            calls = []
            def respond(req):
                calls.append(req)
                self.assertEqual(req.method, "GET")
                self.assertEqual(str(req.url).split("?")[0], OPERATIONS[provider][1])
                self.assertEqual(req.headers["authorization"], "Bearer " + TOKEN)
                return httpx.Response(200, json={
                    "gmail":{"emailAddress":observed[0]}, "calendar":{"id":observed[0], "primary":True},
                    "drive":{"user":{"emailAddress":observed[0]}},
                }[provider])
            tx = httpx.MockTransport(respond)
            observed[0] = "wrong@example.test"
            with self.assertRaises(GoogleMetadataError):
                provision(f, vault, TOKEN, should_abort=lambda: False, confirm_store=lambda: True, _transport=tx)
            self.assertEqual(len(vault.metadata()["grants"]), 0)
            observed[0] = ACCOUNT
            with self.assertRaises(OAuthError):
                provision(f, vault, TOKEN, should_abort=lambda: False, confirm_store=lambda: False, _transport=tx)
            self.assertEqual(len(vault.metadata()["grants"]), 0)
            grant = provision(f, vault, TOKEN, should_abort=lambda: False, confirm_store=lambda: True, _transport=tx)
            self.assertEqual(vault._read_for_adapter(grant["grant_id"], provider, ACCOUNT, OPERATIONS[provider][0]), TOKEN)
            self.assertNotIn(TOKEN, json.dumps(grant))
            self.assertNotIn(TOKEN, (self.root / "credential_vault" / "grants.json").read_text())
            self.assertTrue(vault.revoke(grant["grant_id"]))
            self.assertEqual(len(vault.metadata()["grants"]), 0)
            self.assertEqual(len(calls), 3)

    def test_configuration_validation_and_stop_resume(self):
        path = self.root / "desktop.json"
        path.write_text(json.dumps(CLIENT))
        self.assertEqual(DesktopClient.from_file(path).client_id, self.client.client_id)
        for bad in ({"web": CLIENT["installed"]}, {"installed": {**CLIENT["installed"], "token_uri":"https://example.invalid/token"}},
                    {"installed": {**CLIENT["installed"], "redirect_uris":["https://example.invalid/"]}}):
            with self.assertRaises(OAuthError):
                DesktopClient(bad)
        eng = Engine(self.root)
        guard = StopGuard(self.root)
        self.assertFalse(guard())
        eng.set_stop(True)
        self.assertTrue(guard())
        eng.set_stop(False)
        self.assertTrue(guard())
        self.assertFalse(StopGuard(self.root)())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI only")
    def test_actual_windows_vault_provision_synthetic_identity(self):
        f = self.flow("gmail")
        vault = CredentialVault(self.root)
        tx = httpx.MockTransport(lambda req: httpx.Response(200, json={"emailAddress": ACCOUNT}))
        grant = provision(f, vault, TOKEN, should_abort=lambda: False, confirm_store=lambda: True, _transport=tx)
        reopened = CredentialVault(self.root)
        self.assertEqual(reopened._read_for_adapter(grant["grant_id"], "gmail", ACCOUNT, "gmail.read"), TOKEN)
        self.assertNotIn(TOKEN, (self.root / "credential_vault" / "grants.json").read_text())
        self.assertTrue(reopened.revoke(grant["grant_id"]))


if __name__ == "__main__":
    unittest.main()
