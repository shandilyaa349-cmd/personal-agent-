from pathlib import Path
import tempfile
import unittest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from local_agent.connector_access import ConnectorAccess
from local_agent.credential_vault import CredentialVault
from local_agent.github_readonly import GitHubRepositoryReader
from local_agent.tests.test_credential_vault import SyntheticSecureProvider
from local_agent.security_headers import PrivateAPIHeaders
import httpx


class Engine:
    is_stopped = False
    def __init__(self, root): self.root = root
    def stopped(self): return self.is_stopped


class ConnectorAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.engine = Engine(Path(self.tmp.name).resolve())
        self.now = 0
        self.vault = CredentialVault(self.engine.root, _provider=SyntheticSecureProvider())
        a = self.vault.request_approval("github", "example/demo", ["github.read"])["approval"]
        self.id = self.vault.approve(a, "github", "example/demo", ["github.read"], "synthetic-token")["grant_id"]
        self.calls = []
        def respond(req):
            self.calls.append(str(req.url))
            self.assertEqual(req.method, "GET")
            self.assertEqual(req.headers["authorization"], "Bearer synthetic-token")
            return httpx.Response(200, json={"full_name": "example/demo", "default_branch": "main",
                                            "private": False, "archived": False})
        reader = GitHubRepositoryReader(self.vault, _transport=httpx.MockTransport(respond))
        self.access = ConnectorAccess(self.engine, vault=self.vault, reader=reader, clock=lambda: self.now)
        app = FastAPI()
        app.add_middleware(PrivateAPIHeaders)
        app.include_router(self.access.router)
        self.client = TestClient(app)
        self.req = {"owner":"example", "repo":"demo", "grant_id":self.id}

    def preview(self, req=None):
        p = self.client.post("/api/connectors/github/preview", json=req or self.req)
        self.assertEqual(p.status_code, 200)
        self.assertEqual(self.calls, [])
        self.assertEqual(p.headers["cache-control"], "no-store")
        return p.json()["approval_token"]

    def read(self, token, req=None):
        return self.client.post("/api/connectors/github/read", json={**(req or self.req), "approval_token":token})

    def test_exact_owner_approval_and_replay(self):
        token = self.preview()
        r = self.read(token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "fetched")
        self.assertNotIn("synthetic-token", r.text)
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.read(token).status_code,403)
        self.assertEqual(len(self.calls),1)

    def test_wrong_repository_and_expiration(self):
        token = self.preview()
        self.assertEqual(self.read(token, {**self.req, "repo":"other"}).status_code,403)
        token = self.preview({**self.req, "repo":"other"})
        self.assertEqual(self.read(token, {**self.req, "repo":"other"}).status_code,403)
        token = self.preview()
        self.now = 91
        self.assertEqual(self.read(token).status_code,403)
        self.assertEqual(self.calls, [])

    def test_stop_and_revocation(self):
        token = self.preview()
        self.engine.is_stopped = True
        self.access.invalidate()
        self.assertEqual(self.read(token).status_code,409)
        self.engine.is_stopped = False
        self.assertEqual(self.read(token).status_code,403)
        token = self.preview()
        self.assertEqual(self.client.post("/api/connectors/vault/"+self.id+"/revoke").status_code,200)
        self.assertEqual(self.read(token).status_code,403)
        self.assertEqual(self.client.post("/api/connectors/github/preview",json=self.req).status_code,403)
        self.assertEqual(self.calls,[])

    def test_health_never_claims_remote_account(self):
        response=self.client.get("/api/connectors/health")
        self.assertEqual(response.status_code,200)
        result=response.json()
        github=next(p for p in result["providers"] if p["id"]=="github")
        self.assertEqual(github["local_grants"],1)
        self.assertFalse(github["account_verified"])
        self.assertEqual(github["remote_health"],"not_checked")
        self.assertFalse(result["network_used"])
        self.assertNotIn("synthetic-token", response.text)
        self.assertNotIn(self.id, response.text)
        self.assertEqual(self.calls,[])

    def test_no_credentials_in_metadata_or_http_schema(self):
        r = self.client.get("/api/connectors/vault")
        self.assertEqual(r.status_code,200)
        self.assertNotIn("synthetic-token",r.text)
        self.assertEqual(r.headers["cache-control"],"no-store")
        self.assertEqual(self.client.post("/api/connectors/github/preview",json={**self.req,"credential":"not-allowed"}).status_code,422)
        self.assertEqual(self.calls,[])

class ActualAppConnectorBoundaryTests(unittest.TestCase):
    def test_auth_and_no_cache_through_actual_app(self):
        from local_agent.app import create_app
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp))
            client=TestClient(app)
            auth={"Authorization":"Bearer "+app.state.engine.token}
            path="/api/connectors/vault"
            noauth=client.get(path)
            self.assertEqual(noauth.status_code,401)
            self.assertEqual(noauth.headers["cache-control"],"no-store")
            bad=client.get(path,headers={**auth,"Origin":"https://untrusted.example"})
            self.assertEqual(bad.status_code,403)
            ok=client.get(path,headers=auth)
            self.assertEqual(ok.status_code,200)
            self.assertEqual(ok.json()["grants"],[])
            self.assertEqual(ok.headers["cache-control"],"no-store")
            req={"grant_id":"0"*32,"owner":"example","repo":"demo"}
            self.assertEqual(client.post("/api/connectors/github/preview",json=req).status_code,401)
            self.assertEqual(client.post("/api/connectors/github/preview",json=req,headers=auth).status_code,403)
            self.assertEqual(client.post("/api/connectors/vault/"+"0"*32+"/revoke").status_code,401)
