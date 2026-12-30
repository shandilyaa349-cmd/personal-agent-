import tempfile
from pathlib import Path
import unittest
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from local_agent.connector_access import ConnectorAccess
from local_agent.google_resource import GoogleResourceReader,RESOURCE,resource_target
from local_agent.google_metadata import OPERATIONS
from local_agent.credential_vault import CredentialVault
from local_agent.tests.test_credential_vault import SyntheticSecureProvider
from local_agent.tests.test_google_metadata import Engine

class GoogleResourceTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.engine=Engine(Path(tmp.name).resolve())
        self.vault=CredentialVault(self.engine.root,_provider=SyntheticSecureProvider())
        self.account="fixture@example.test"
        self.ids={}
        self.resource="sample_id-1"
        self.calls=[]
        self.mode=""
        self.now=0
        for p,(scope,*_) in OPERATIONS.items():
            a=self.vault.request_approval(p,self.account,[scope])["approval"]
            self.ids[p]=self.vault.approve(a,p,self.account,[scope],"synthetic-oauth-token")["grant_id"]
        def respond(req):
            self.calls.append(req)
            self.assertEqual(req.method,"GET")
            self.assertEqual(req.headers["authorization"],"Bearer synthetic-oauth-token")
            for p,(_,endpoint,fields,_) in OPERATIONS.items():
                if str(req.url).startswith(endpoint+"?"):
                    self.assertEqual(req.url.params["fields"],fields)
                    who="different@example.test" if self.mode=="wrong_account" else self.account
                    return httpx.Response(200,json={"gmail":{"emailAddress":who},"calendar":{"id":who,"primary":True},"drive":{"user":{"emailAddress":who}}}[p])
                target,params,_=resource_target(p,self.resource)
                if str(req.url).startswith(target+"?"):
                    self.assertEqual(dict(req.url.params),params)
                    if self.mode=="redirect":
                        return httpx.Response(302,headers={"Location":"https://other.invalid"})
                    if self.mode=="stop":
                        self.engine.stop=True
                    if self.mode=="revoke":
                        self.vault.revoke(self.ids[p])
                    if self.mode=="oversized":
                        return httpx.Response(200,json={"x":"x"*20000})
                    if self.mode=="denied":
                        return httpx.Response(403,json={"error":"synthetic-oauth-token"})
                    rid="another-id" if self.mode=="wrong_id" else self.resource
                    record={"gmail":{"threadId":"thread","labelIds":["INBOX"]},"calendar":{"status":"confirmed","start":{"date":"2026-12-31"},"end":{"date":"2027-01-01"}},"drive":{"name":"fixture.txt","mimeType":"text/plain","trashed":False}}[p]
                    if self.mode=="echo":
                        record["threadId"]="synthetic-oauth-token"
                    return httpx.Response(200,json={"id":rid,**record,"body":"NEVER_RETURN","attendees":["NEVER_RETURN"],"accessToken":"synthetic-oauth-token"})
            self.fail("unexpected outbound URL")
        reader=GoogleResourceReader(self.vault,_transport=httpx.MockTransport(respond))
        self.access=ConnectorAccess(self.engine,vault=self.vault,google_resource_reader=reader,clock=lambda:self.now)
        app=FastAPI()
        app.include_router(self.access.router)
        self.client=TestClient(app)

    def payload(self,p="gmail",**kw):
        return {"provider":p,"grant_id":self.ids[p],"account":self.account,"resource_id":self.resource,**kw}

    def approve(self,p="gmail"):
        response=self.client.post("/api/connectors/google/resources/preview",json=self.payload(p))
        self.assertEqual(response.status_code,200,response.text)
        return response.json()["approval_token"]

    def read(self,token,p="gmail",**kw):
        return self.client.post("/api/connectors/google/resources/read",json=self.payload(p,approval_token=token,**kw))

    def test_exact_three_providers(self):
        for p in RESOURCE:
            token=self.approve(p)
            r=self.read(token,p)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["metadata"]["id"],self.resource)
            self.assertNotIn("NEVER_RETURN",r.text)
            self.assertNotIn("synthetic-oauth-token",r.text)
            self.assertTrue(r.json()["untrusted_content"])
            self.assertEqual(self.read(token,p).status_code,403)
        self.assertEqual(len(self.calls),6)

    def test_no_request_when_wrong_scope_or_expired(self):
        token=self.approve()
        self.assertEqual(self.read(token,resource_id="other_id").status_code,403)
        token=self.approve()
        self.assertEqual(self.read(token,"drive").status_code,403)
        token=self.approve()
        self.now=91
        self.assertEqual(self.read(token).status_code,403)
        for bad in ("../other","abc?key=secret","%2f","root","primary","appDataFolder"):
            self.assertEqual(self.client.post("/api/connectors/google/resources/preview",json=self.payload(resource_id=bad)).status_code,400)
        self.assertEqual(self.client.post("/api/connectors/google/resources/preview",json=self.payload(url="https://evil.invalid")).status_code,422)
        self.assertEqual(self.calls,[])

    def test_remote_account_mismatch_does_not_fetch_resource(self):
        self.mode="wrong_account"
        self.assertEqual(self.read(self.approve()).status_code,502)
        self.assertEqual(len(self.calls),1)

    def test_response_validation_and_no_redirect(self):
        for mode in ("wrong_id","redirect","oversized","denied","echo"):
            self.mode=mode
            r=self.read(self.approve())
            self.assertEqual(r.status_code,502,r.text)
            self.assertNotIn("synthetic-oauth-token",r.text)
        self.assertEqual(len(self.calls),10)

    def test_stop_and_revoke_during_read(self):
        self.mode="stop"
        self.assertEqual(self.read(self.approve()).status_code,409)
        self.engine.stop=False
        self.mode="revoke"
        self.assertEqual(self.read(self.approve()).status_code,403)

    def test_health_is_local_and_grants_not_verified(self):
        r=self.client.get("/api/connectors/google/resources/health")
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.json()["providers"]),3)
        self.assertTrue(all(x["remote_health"]=="not_checked" for x in r.json()["providers"]))
        self.assertEqual(self.calls,[])
        self.assertNotIn(self.account,r.text)
        self.assertNotIn("synthetic-oauth-token",r.text)

    def test_preview_token_cannot_be_reused_for_account_endpoint(self):
        token=self.approve()
        p=self.payload()
        p.pop("resource_id")
        self.assertEqual(self.client.post("/api/connectors/google/read",json={**p,"approval_token":token}).status_code,403)
        self.assertEqual(self.calls,[])
