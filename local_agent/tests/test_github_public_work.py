import tempfile,unittest
from pathlib import Path
import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.github_readonly import GitHubRepositoryReader,GitHubReadError
class PublicWorkTests(unittest.TestCase):
    def test_exact_operation_scope_and_no_auth_header(self):
        with tempfile.TemporaryDirectory() as d:
            app=create_app(Path(d))
            calls=[]
            def respond(req):
                calls.append(str(req.url))
                self.assertEqual(req.method,"GET")
                self.assertNotIn("authorization",req.headers)
                self.assertEqual(req.url.host,"api.github.com")
                return httpx.Response(200,json=[{"number":1,"title":"A synthetic issue","state":"open","updated_at":"2026-01-01T00:00:00Z","html_url":"https://github.com/example/demo/issues/1","body":"Not disclosed"}])
            app.state.connector_access.reader=GitHubRepositoryReader(app.state.connector_access.vault,_transport=httpx.MockTransport(respond))
            c=TestClient(app);h={"Authorization":"Bearer "+app.state.engine.token}
            b={"grant_id":"public","owner":"example","repo":"demo","operation":"issues"}
            preview=c.post("/api/connectors/github/preview",json=b,headers=h)
            self.assertEqual(preview.status_code,200);self.assertEqual(calls,[])
            token=preview.json()["approval_token"]
            self.assertEqual(c.post("/api/connectors/github/read",json={**b,"operation":"pulls","approval_token":token},headers=h).status_code,403)
            token=c.post("/api/connectors/github/preview",json=b,headers=h).json()["approval_token"]
            result=c.post("/api/connectors/github/read",json={**b,"approval_token":token},headers=h)
            self.assertEqual(result.status_code,200);self.assertEqual(len(calls),1)
            self.assertEqual(result.json()["items"][0]["number"],1);self.assertNotIn("Not disclosed",result.text)
            self.assertEqual(c.post("/api/connectors/github/read",json={**b,"approval_token":token},headers=h).status_code,403)
            self.assertEqual(c.post("/api/connectors/github/preview",json={**b,"grant_id":"a"*32},headers=h).status_code,403)
    def test_provider_wrong_repo_and_no_redirect(self):
        def wrong(req):
            return httpx.Response(200,json=[{"number":1,"title":"Wrong","state":"open","html_url":"https://github.com/other/repo/pull/1"}])
        with self.assertRaises(GitHubReadError):GitHubRepositoryReader(None,_transport=httpx.MockTransport(wrong)).read_public_work("example","demo","pulls")
        def redirect(req):return httpx.Response(302,headers={"location":"https://untrusted.example/"})
        with self.assertRaises(GitHubReadError):GitHubRepositoryReader(None,_transport=httpx.MockTransport(redirect)).read_public_work("example","demo","issues")
