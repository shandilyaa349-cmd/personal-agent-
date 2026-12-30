import base64
import hashlib
import importlib.util
import json
import os
import socket
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import research,browser_public_render as render

PREFIX="/api/browser-lab/public-render"
URL="https://example.com/path"
FIXTURE=b"""<!doctype html><html><head><title>Verified Public Fixture</title></head><body>
<h1>Public fixture source evidence</h1><p>Alpha beta gamma delta epsilon theta information from documented public source.</p>
<script>document.title='Injected';fetch('https://example.net/evil')</script><img src="https://example.net/remote.png">
<iframe src="https://example.net/private"></iframe><form method="post" action="https://example.net/submit"><button>Unapproved form</button></form>
<a href="/next">Next document</a><a href="https://example.net/path">Another public document</a>
<a href="//evil.example/path">Blocked</a><a href="/../private">Blocked</a><a href="/query?token=secret">Blocked</a></body></html>"""

def app_client(root):
    app=create_app(root);c=TestClient(app)
    c.headers["Authorization"]="Bearer "+app.state.engine.token
    return app,c

class Boundary(unittest.TestCase):
    def test_candidate_links_reject_ambiguity(self):
        rows=[{"href":x,"label":"link"} for x in ("/next","/a//b","../secret","//other.net/","https://other.net/a//b",
                "https://other.net/path","https://127.0.0.1/","/abc?token=x","/x#y","/a%2fb","javascript:alert(1)")]
        self.assertEqual([r["url"] for r in render._candidate_links(URL,rows)],["https://example.com/next","https://other.net/path"])

    def test_comparison_refuses_unmatched_title_or_words(self):
        for title,text in (("Wrong title","alpha beta"),("Correct title","zebra horse")):
            with self.assertRaises(RuntimeError):render._independent_comparison("Correct title","alpha beta",title,text)

@unittest.skipUnless(render._chrome_path() and importlib.util.find_spec("playwright"),"Optional real Chromium unavailable")
class ActualChromium(unittest.TestCase):
    def _plan(self,c,url=URL):
        p=c.post(PREFIX+"/preview",json={"url":url})
        self.assertEqual(p.status_code,200,p.text)
        self.assertFalse(p.json()["network_used"])
        return p.json()
    def _run(self,c,p):
        return c.post(PREFIX+"/render",json={"url":p["url"],"approval_token":p["approval_token"]})

    def test_policy_no_network_before_approval_mixed_dns_and_replay(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=app_client(Path(folder))
            with patch.object(research.socket,"getaddrinfo") as dns:
                p=self._plan(c)
                self.assertEqual(TestClient(app).post(PREFIX+"/preview",json={"url":URL}).status_code,401)
                self.assertEqual(c.post(PREFIX+"/render",json={"url":URL+"2","approval_token":p["approval_token"]}).status_code,403)
                q=self._plan(c)
                self.assertEqual(c.post("/api/stop").status_code,200)
                self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(self._run(c,q).status_code,403)
                dns.assert_not_called()
            p=self._plan(c)
            addresses=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.216.34",443)),(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))]
            with patch.object(research.socket,"getaddrinfo",return_value=addresses),patch.object(research,"_connect") as conn:
                self.assertEqual(self._run(c,p).status_code,502)
                conn.assert_not_called()
            self.assertEqual(self._run(c,p).status_code,403)

    def test_actual_render_mocked_source_no_active_content_and_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=app_client(Path(folder));p=self._plan(c)
            with patch.object(render,"fetch_public_document",return_value=(URL,FIXTURE)) as fetched:
                result=self._run(c,p)
            self.assertEqual(result.status_code,200,result.text[:300])
            fetched.assert_called_once()
            value=result.json()
            self.assertEqual(value["title"],"Verified Public Fixture")
            self.assertEqual(value["source_body_sha256"],hashlib.sha256(FIXTURE).hexdigest())
            self.assertEqual(value["browser_received_body_sha256"],value["source_body_sha256"])
            self.assertEqual(value["browser_external_requests_forwarded"],0)
            self.assertFalse(value["scripts_enabled"])
            self.assertFalse(value["form_submission_available"])
            self.assertTrue(value["browser_closed"])
            self.assertEqual([x["url"] for x in value["link_candidates"]],["https://example.com/next","https://example.net/path"])
            self.assertTrue(all(x["requires_new_approval"] for x in value["link_candidates"]))
            self.assertEqual(hashlib.sha256(base64.b64decode(value["screenshot_png_base64"])).hexdigest(),value["screenshot_sha256"])
            self.assertEqual(c.post(PREFIX+"/render",json={"url":"https://example.com/next","approval_token":p["approval_token"]}).status_code,403)

    def test_actual_stop_after_browser_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=app_client(Path(folder));p=self._plan(c)
            with patch.object(render,"fetch_public_document",return_value=(URL,FIXTURE)):
                with ThreadPoolExecutor(max_workers=1) as executor:
                    future=executor.submit(self._run,c,p)
                    deadline=time.monotonic()+15;run=None
                    while time.monotonic()<deadline and not future.done():
                        with render._LOCK:run=render._ACTIVE.get(app)
                        if run and run.launched.wait(.03):break
                    self.assertIsNotNone(run);self.assertTrue(run.launched.is_set())
                    stop=c.post("/api/stop")
                    if stop.status_code==503:
                        self.assertEqual(c.post("/api/resume").status_code,409)
                        self.assertTrue(run.done.wait(20));stop=c.post("/api/stop")
                    self.assertEqual(stop.status_code,200,stop.text)
                    self.assertEqual(future.result(timeout=20).status_code,423)
                    self.assertTrue(run.cleanup_verified)
                    self.assertEqual(c.post("/api/resume").status_code,200)
                    self.assertEqual(self._run(c,p).status_code,403)
            if os.getenv("PERSONAL_AGENT_PUBLIC_RENDER_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"public-render"
                out.mkdir(parents=True,exist_ok=True)
                (out/"stop.json").write_bytes(b'{"source":"mocked HTML fixture","actual_chromium_launched":true,"stop_status":200,"cancelled_render_status":423,"cleanup_verified":true,"resume_status":200,"stale_approval_status":403}\n')

    @unittest.skipUnless(os.getenv("PERSONAL_AGENT_PUBLIC_RENDER_LIVE")=="1","Explicit public network acceptance not enabled")
    def test_actual_iana_public_fetch_render_and_new_approved_follow(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=app_client(Path(folder))
            first_url="https://www.iana.org/domains/reserved"
            next_url="https://www.iana.org/domains"
            p=self._plan(c,first_url);first=self._run(c,p)
            self.assertEqual(first.status_code,200,first.text[:300])
            a=first.json()
            self.assertEqual(a["title"],"IANA-managed Reserved Domains")
            self.assertIn(next_url,[x["url"] for x in a["link_candidates"]])
            self.assertEqual(c.post(PREFIX+"/render",json={"url":next_url,"approval_token":p["approval_token"]}).status_code,403)
            q=self._plan(c,next_url);second=self._run(c,q)
            self.assertEqual(second.status_code,200,second.text[:300])
            b=second.json()
            for value in (a,b):
                self.assertEqual(value["browser_received_body_sha256"],value["source_body_sha256"])
                self.assertTrue(value["verification"]["title_matches_source"])
                self.assertTrue(value["browser_closed"])
                self.assertEqual(value["external_fetches"],1)
                self.assertEqual(value["browser_external_requests_forwarded"],0)
                self.assertFalse(value["interactive"])
            self.assertNotEqual(a["source_body_sha256"],b["source_body_sha256"])
            self.assertEqual(b["url"],next_url)
            if os.getenv("PERSONAL_AGENT_PUBLIC_RENDER_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"public-render";out.mkdir(parents=True,exist_ok=True)
                for name,value in (("iana-reserved",a),("iana-domains",b)):
                    png=base64.b64decode(value["screenshot_png_base64"])
                    (out/(name+".png")).write_bytes(png)
                    (out/(name+".json")).write_bytes((json.dumps({k:v for k,v in value.items() if k not in ("screenshot_png_base64","visible_text")},indent=2)+"\n").encode())
