from pathlib import Path
import tempfile
import unittest
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from local_agent.connector_access import ConnectorAccess
from local_agent.credential_vault import CredentialVault
from local_agent.google_metadata import GoogleMetadataReader, OPERATIONS
from local_agent.tests.test_credential_vault import SyntheticSecureProvider

class Engine:
    def __init__(self, root):
        self.root=root
        self.stop=False
    def stopped(self):
        return self.stop

class GoogleConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine=Engine(Path(tmp.name).resolve())
        self.vault=CredentialVault(self.engine.root,_provider=SyntheticSecureProvider())
        self.account="fixture@example.test"
        self.ids={}
        for provider,(scope,_,_,_) in OPERATIONS.items():
            a=self.vault.request_approval(provider,self.account,[scope])["approval"]
            self.ids[provider]=self.vault.approve(a,provider,self.account,[scope],"synthetic-oauth-token")["grant_id"]
        self.calls=[]
        self.now=0
        self.failure=None
        def respond(req):
            self.calls.append(req)
            self.assertEqual(req.method,"GET")
            self.assertEqual(req.headers["authorization"],"Bearer synthetic-oauth-token")
            if self.failure=="redirect":
                return httpx.Response(302,headers={"location":"https://example.test"})
            if self.failure=="stop":
                self.engine.stop=True
            if self.failure=="remote_revoke":
                self.vault.revoke(self.ids["gmail"])
            if self.failure=="oversized":
                return httpx.Response(200,json={"x":"x"*20000})
            if self.failure=="unauthorized":
                return httpx.Response(401,json={"error":"synthetic-oauth-token"})
            account="other@example.test" if self.failure=="wrong" else self.account
            for provider,(_,endpoint,fields,_) in OPERATIONS.items():
                if str(req.url).startswith(endpoint+"?"):
                    self.assertEqual(req.url.params["fields"],fields)
                    data={"gmail":{"emailAddress":account},"calendar":{"id":account,"primary":True},"drive":{"user":{"emailAddress":account}}}[provider]
                    return httpx.Response(200,json={**data,"private":"not returned"})
            self.fail("Unexpected URL")
        reader=GoogleMetadataReader(self.vault,_transport=httpx.MockTransport(respond))
        self.access=ConnectorAccess(self.engine,vault=self.vault,google_reader=reader,clock=lambda:self.now)
        app=FastAPI()
        app.include_router(self.access.router)
        self.client=TestClient(app)

    def request(self,provider="gmail"):
        return {"provider":provider,"grant_id":self.ids[provider],"account":self.account}

    def preview(self,provider="gmail"):
        r=self.client.post("/api/connectors/google/preview",json=self.request(provider))
        self.assertEqual(r.status_code,200,r.text)
        return r.json()["approval_token"]

    def read(self,token,provider="gmail",**overrides):
        return self.client.post("/api/connectors/google/read",json={**self.request(provider),"approval_token":token,**overrides})

    def test_all_fixed_providers(self):
        for provider in OPERATIONS:
            token=self.preview(provider)
            r=self.read(token,provider)
            self.assertEqual(r.status_code,200,r.text)
            self.assertTrue(r.json()["account_matched"])
            self.assertNotIn(self.account,r.text)
            self.assertNotIn("synthetic-oauth-token",r.text)
            self.assertNotIn("not returned",r.text)
            self.assertEqual(self.read(token,provider).status_code,403)
        self.assertEqual(len(self.calls),3)

    def test_scope_expiry_and_no_url_or_credential(self):
        token=self.preview()
        self.assertEqual(self.read(token,"drive").status_code,403)
        token=self.preview()
        self.assertEqual(self.read(token,account="other@example.test").status_code,403)
        self.assertEqual(self.client.post("/api/connectors/google/preview",json={**self.request(),"account":"other@example.test"}).status_code,403)
        self.assertEqual(self.client.post("/api/connectors/google/preview",json={**self.request(),"url":"http://localhost"}).status_code,422)
        self.assertEqual(self.client.post("/api/connectors/google/preview",json={**self.request(),"credential":"not allowed"}).status_code,422)
        token=self.preview()
        self.now=91
        self.assertEqual(self.read(token).status_code,403)
        self.assertEqual(self.calls,[])

    def test_response_failure(self):
        for failure in ("redirect","wrong","oversized","unauthorized"):
            self.failure=failure
            r=self.read(self.preview())
            self.assertEqual(r.status_code,502,r.text)
            self.assertNotIn("synthetic-oauth-token",r.text)
        self.assertEqual(len(self.calls),4)

    def test_stop_and_revocation(self):
        token=self.preview()
        self.access.invalidate()
        self.assertEqual(self.read(token).status_code,403)
        token=self.preview()
        self.failure="stop"
        self.assertEqual(self.read(token).status_code,409)
        self.engine.stop=False
        token=self.preview()
        self.failure="remote_revoke"
        self.assertEqual(self.read(token).status_code,403)
        self.assertEqual(self.client.post("/api/connectors/google/preview",json=self.request()).status_code,403)

    def test_capability_discovery_is_local(self):
        r=self.client.get("/api/connectors/google/capabilities")
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.json()["providers"]),3)
        self.assertFalse(r.json()["network_used"])
        self.assertFalse(r.json()["write_operations"])
        self.assertEqual(self.calls,[])

    def test_actual_app_owner_auth(self):
        from local_agent.app import create_app
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp))
            c=TestClient(app)
            result=c.get("/api/connectors/google/capabilities")
            self.assertIn(result.status_code,(401,403))
