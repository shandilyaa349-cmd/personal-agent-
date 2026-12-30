import tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.social_public import read_public_account
class SocialPublicTests(unittest.TestCase):
 def test_exact_public_account_and_no_redirect(self):
    def response(req):
        self.assertEqual(req.method,"GET");self.assertEqual(req.url.host,"mastodon.social")
        self.assertEqual(req.url.params["acct"],"Mastodon");self.assertNotIn("authorization",req.headers)
        return httpx.Response(200,json={"acct":"Mastodon","url":"https://mastodon.social/@Mastodon","locked":False,"bot":False,"note":"untrusted html"})
    got=read_public_account("Mastodon",lambda:False,httpx.MockTransport(response))
    self.assertTrue(got["network_used"]);self.assertFalse(got["authenticated"]);self.assertNotIn("note",got)
    with self.assertRaises(RuntimeError):read_public_account("Mastodon",lambda:False,httpx.MockTransport(lambda _:httpx.Response(302,headers={"Location":"http://127.0.0.1/"})))
 def test_owner_exact_preview_and_stop(self):
    with tempfile.TemporaryDirectory() as d:
        app=create_app(Path(d).resolve());c=TestClient(app);h={"Authorization":"Bearer "+app.state.engine.token}
        path="/api/connectors/mastodon/"
        self.assertEqual(c.post(path+"preview",json={"account":"Mastodon"}).status_code,401)
        with patch("local_agent.social_public.read_public_account",return_value={"status":"fixture","write_performed":False}) as read:
            p=c.post(path+"preview",json={"account":"Mastodon"},headers=h).json()
            self.assertFalse(p["network_used"]);read.assert_not_called()
            req={"account":"Mastodon","approval_token":p["approval_token"]}
            self.assertEqual(c.post(path+"read",json={**req,"account":"Other"},headers=h).status_code,403)
            self.assertEqual(c.post(path+"read",json=req,headers=h).status_code,200)
            self.assertEqual(c.post(path+"read",json=req,headers=h).status_code,403)
            p=c.post(path+"preview",json={"account":"Mastodon"},headers=h).json()
            c.post("/api/stop",headers=h);c.post("/api/resume",headers=h)
            self.assertEqual(c.post(path+"read",json={"account":"Mastodon","approval_token":p["approval_token"]},headers=h).status_code,403)
