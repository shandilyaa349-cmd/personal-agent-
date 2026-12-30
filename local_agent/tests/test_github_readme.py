import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.github_readonly import GitHubRepositoryReader, GitHubReadError


def record(raw=b"# Demo project\n## Tests\nRun tests\n## Setup\nInstall\n"):
    sha=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
    return {"path":"README.md","name":"README.md","type":"file","encoding":"base64","size":len(raw),"sha":sha,
            "content":base64.b64encode(raw).decode(),"git_url":"https://api.github.com/repos/example/demo/git/blobs/"+sha,
            "html_url":"https://github.com/example/demo/blob/main/README.md"}


class ReadmePolicy(unittest.TestCase):
    def test_exact_public_scope_no_credential_and_stop(self):
        with tempfile.TemporaryDirectory() as folder:
            app=create_app(Path(folder))
            calls=[]
            def respond(req):
                calls.append(str(req.url))
                self.assertEqual(req.method,"GET")
                self.assertNotIn("authorization",req.headers)
                self.assertEqual(str(req.url),"https://api.github.com/repos/example/demo/readme")
                return httpx.Response(200,json=record())
            app.state.connector_access.reader=GitHubRepositoryReader(None,_transport=httpx.MockTransport(respond))
            c=TestClient(app);c.headers["Authorization"]="Bearer "+app.state.engine.token
            q={"grant_id":"public","owner":"example","repo":"demo","operation":"readme"}
            p=c.post("/api/connectors/github/preview",json=q).json()
            self.assertEqual(calls,[])
            self.assertTrue(p["destination"].endswith("/readme"))
            self.assertEqual(c.post("/api/connectors/github/read",json={**q,"operation":"metadata","approval_token":p["approval_token"]}).status_code,403)
            self.assertEqual(c.post("/api/connectors/github/preview",json={**q,"grant_id":"a"*32}).status_code,403)
            p=c.post("/api/connectors/github/preview",json=q).json()
            r=c.post("/api/connectors/github/read",json={**q,"approval_token":p["approval_token"]})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()["headings"],["Demo project","Tests","Setup"])
            self.assertEqual(r.json()["git_blob_sha"],record()["sha"])
            self.assertTrue(r.json()["documentation_signals"]["mentions_test"])
            self.assertEqual(len(calls),1)
            self.assertEqual(c.post("/api/connectors/github/read",json={**q,"approval_token":p["approval_token"]}).status_code,403)
            p=c.post("/api/connectors/github/preview",json=q).json()
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(c.post("/api/connectors/github/read",json={**q,"approval_token":p["approval_token"]}).status_code,403)

    def test_document_heading_redaction_does_not_follow_embedded_links(self):
        raw=b"# Public documentation\n## ghp_abcdefghijklmnopqrstuvwxyz\n## https://outside.example/image\n"
        calls=[]
        def reply(req):
            calls.append(str(req.url))
            return httpx.Response(200,json=record(raw))
        result=GitHubRepositoryReader(None,_transport=httpx.MockTransport(reply)).read_public_readme("example","demo")
        self.assertEqual(result["headings"],["Public documentation"])
        self.assertEqual(len(calls),1)

    def test_wrong_repo_mismatch_encoding_size_redirect(self):
        for invalid in ({**record(),"git_url":"https://api.github.com/repos/other/demo/git/blobs/"+record()["sha"]},
                        {**record(),"sha":"0"*40},{**record(),"path":"other/file.txt"},
                        {**record(),"content":"bad!"},{**record(),"size":32769}):
            with self.subTest(invalid=list(invalid)):
                reader=GitHubRepositoryReader(None,_transport=httpx.MockTransport(lambda req:httpx.Response(200,json=invalid)))
                with self.assertRaises(GitHubReadError):reader.read_public_readme("example","demo")
        reader=GitHubRepositoryReader(None,_transport=httpx.MockTransport(lambda req:httpx.Response(302,headers={"location":"https://elsewhere.example"})))
        with self.assertRaises(GitHubReadError):reader.read_public_readme("example","demo")
