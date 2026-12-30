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


def obj(kind,raw):
    return hashlib.sha1(kind.encode()+b" "+str(len(raw)).encode()+b"\0"+raw).hexdigest()


def tree(rows):
    raw=b"".join(r["mode"].lstrip("0").encode()+b" "+r["path"].encode()+b"\0"+bytes.fromhex(r["sha"])
                 for r in sorted(rows,key=lambda r:r["path"]+("/" if r["type"]=="tree" else "")))
    return {"sha":obj("tree",raw),"truncated":False,"tree":rows}


class PublicAudit(unittest.TestCase):
    def fixture(self,mutate=None):
        p=b'{"scripts":{"test":"DO NOT EXECUTE"},"dependencies":{}}'
        blob=obj("blob",p)
        sub=tree([{"path":"package.json","mode":"100644","type":"blob","sha":blob,"size":len(p)},
                  {"path":"requirements.txt","mode":"120000","type":"blob","sha":"0"*40,"size":1}])
        root=tree([{"path":"web","mode":"040000","type":"tree","sha":sub["sha"]},
                   {"path":"other","mode":"040000","type":"tree","sha":"1"*40}])
        base="https://api.github.com/repos/example/demo"
        results={base:{"full_name":"example/demo","private":False,"archived":False,"default_branch":"main"},
                 base+"/branches/main":{"name":"main","commit":{"sha":"2"*40,"commit":{"tree":{"sha":root["sha"]}}}},
                 base+"/git/trees/"+root["sha"]:root,
                 base+"/git/trees/"+sub["sha"]:sub,
                 base+"/git/blobs/"+blob:{"sha":blob,"size":len(p),"encoding":"base64","content":base64.b64encode(p).decode()}}
        if mutate:mutate(results)
        calls=[]
        def response(req):
            calls.append(str(req.url))
            self.assertEqual(req.method,"GET")
            self.assertNotIn("authorization",req.headers)
            self.assertIn(str(req.url),results)
            return httpx.Response(200,json=results[str(req.url)])
        return GitHubRepositoryReader(None,_transport=httpx.MockTransport(response)),calls

    def test_exact_tree_and_manifest_integrity_scope(self):
        reader,calls=self.fixture()
        r=reader.read_public_audit("example","demo")
        self.assertEqual(r["root_entry_count"],2)
        self.assertEqual(r["manifests"][0]["path"],"web/package.json")
        self.assertTrue(r["manifests"][0]["signals"]["test_script_declared"])
        self.assertEqual(len(calls),5)
        self.assertNotIn("DO NOT EXECUTE",json.dumps(r))
        self.assertEqual(len(r["verified_subtrees"]),1)

    def test_tree_and_blob_tamper_fail_closed(self):
        def tree_tamper(records):
            next(v for v in records.values() if "tree" in v)["tree"][0]["sha"]="f"*40
        def blob_tamper(records):
            next(v for v in records.values() if "content" in v)["content"]="eA=="
        for mutate in (tree_tamper,blob_tamper):
            reader,_=self.fixture(mutate)
            with self.assertRaises(GitHubReadError):
                reader.read_public_audit("example","demo")

    def test_approval_scope_one_use_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Path(tmp)); c=TestClient(app)
            reader,calls=self.fixture();app.state.connector_access.reader=reader
            q={"grant_id":"public","owner":"example","repo":"demo","operation":"audit"}
            pre="/api/connectors/github/preview";read="/api/connectors/github/read"
            self.assertEqual(c.post(pre,json=q).status_code,401)
            c.headers["Authorization"]="Bearer "+app.state.engine.token
            self.assertEqual(c.post(pre,json={**q,"grant_id":"a"*32}).status_code,403)
            def token():return c.post(pre,json=q).json()["approval_token"]
            p=token()
            self.assertEqual(calls,[])
            self.assertEqual(c.post(read,json={**q,"operation":"readme","approval_token":p}).status_code,403)
            p=token()
            self.assertEqual(c.post(read,json={**q,"approval_token":p}).status_code,200)
            self.assertEqual(len(calls),5)
            self.assertEqual(c.post(read,json={**q,"approval_token":p}).status_code,403)
            p=token();c.post("/api/stop");c.post("/api/resume")
            self.assertEqual(c.post(read,json={**q,"approval_token":p}).status_code,403)
