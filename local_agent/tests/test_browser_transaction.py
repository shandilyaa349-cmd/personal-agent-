import importlib.util
import json
import os
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import browser_transaction as tx

PREFIX="/api/browser-lab/transaction"

def client_for(root):
    app=create_app(root);client=TestClient(app)
    client.headers["Authorization"]="Bearer "+app.state.engine.token
    return app,client

@unittest.skipUnless(tx._chrome_path() and importlib.util.find_spec("playwright"),"Optional Chromium unavailable")
class TransactionFixtureActual(unittest.TestCase):
    def test_exact_approval_actual_persistent_cookie_quote_and_cleanup(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=client_for(Path(folder))
            self.assertEqual(TestClient(app).post(PREFIX+"/preview",json={"quantity":2}).status_code,401)
            for bad in ({"quantity":0},{"quantity":6},{"quantity":"2"},{"quantity":2,"url":"https://example.com"},
                        {"quantity":2,"payment":"external"},{"quantity":2,"credential":"synthetic"}):
                self.assertEqual(c.post(PREFIX+"/preview",json=bad).status_code,400)
            def token(q=3):
                p=c.post(PREFIX+"/preview",json={"quantity":q})
                self.assertEqual(p.status_code,200,p.text)
                self.assertFalse(p.json()["executed"])
                self.assertFalse(c.get(PREFIX+"/status").json()["active"])
                return p.json()
            p=token()
            self.assertEqual(c.post(PREFIX+"/approve",json={"quantity":2,"approval_token":p["approval_token"]}).status_code,403)
            p=token()
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(c.post(PREFIX+"/approve",json={"quantity":3,"approval_token":p["approval_token"]}).status_code,403)
            p=token()
            r=c.post(PREFIX+"/approve",json={"quantity":3,"approval_token":p["approval_token"]})
            self.assertEqual(r.status_code,200,r.text)
            result=r.json()
            self.assertEqual(result["quote"],p["quote"])
            self.assertEqual(result["quote"]["total_cents"],3750)
            for key in ("profile_restarted","cookie_persisted","authenticated_review","profile_removed","rendered"):
                self.assertIs(result[key],True)
            for key in ("purchase_submitted","payment_made","real_credentials_used","real_account_connected","arbitrary_browser_takeover"):
                self.assertIs(result[key],False)
            self.assertEqual(result["browser_contexts_closed"],2)
            self.assertEqual(result["receipts"],{"login_post":1,"authenticated_review":1,"blocked_mutation":1,"blocked_external":1})
            self.assertFalse(c.get(PREFIX+"/status").json()["cleanup_unconfirmed"])
            self.assertEqual(c.post(PREFIX+"/approve",json={"quantity":3,"approval_token":p["approval_token"]}).status_code,403)
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            if os.getenv("PERSONAL_AGENT_TRANSACTION_QA_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"v11-transaction-fixture"
                out.mkdir(parents=True,exist_ok=True)
                (out/"actual.json").write_bytes((json.dumps({"preview_status":200,"approve_status":200,"result":result},indent=2)+"\n").encode())

    def test_actual_stop_during_owned_profile_and_restart_allowed_after_cleanup(self):
        with tempfile.TemporaryDirectory() as folder:
            app,c=client_for(Path(folder))
            p=c.post(PREFIX+"/preview",json={"quantity":1}).json()
            def execute():
                return c.post(PREFIX+"/approve",json={"quantity":1,"approval_token":p["approval_token"]})
            with ThreadPoolExecutor(max_workers=1) as executor:
                future=executor.submit(execute)
                deadline=time.monotonic()+15
                run=None
                while time.monotonic()<deadline and not future.done():
                    with tx._LOCK:run=tx._ACTIVE.get(app)
                    if run and run.launched.wait(.03):break
                self.assertIsNotNone(run)
                self.assertTrue(run.launched.is_set(),"Actual persistent Chromium profile did not launch")
                stop=c.post("/api/stop")
                if stop.status_code==503:
                    self.assertEqual(c.post("/api/resume").status_code,409)
                    self.assertTrue(run.done.wait(30))
                    stop=c.post("/api/stop")
                self.assertEqual(stop.status_code,200,stop.text)
                result=future.result(timeout=30)
                self.assertEqual(result.status_code,423,result.text)
                self.assertTrue(run.done.is_set())
                self.assertTrue(run.cleanup_verified)
                self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(c.post(PREFIX+"/approve",json={"quantity":1,"approval_token":p["approval_token"]}).status_code,403)
                self.assertEqual(c.post(PREFIX+"/preview",json={"quantity":1}).status_code,200)
                if os.getenv("PERSONAL_AGENT_TRANSACTION_QA_EVIDENCE")=="1":
                    out=Path(__file__).resolve().parents[2]/"qa-evidence"/"v11-transaction-fixture"
                    out.mkdir(parents=True,exist_ok=True)
                    (out/"stop.json").write_bytes(b'{"actual_browser_launched":true,"stop_status":200,"interrupted_review_status":423,"profile_cleanup_verified":true,"resume_status":200,"old_approval_replay_status":403,"fresh_preview_status":200}\n')
            tx.invalidate_transaction_sessions(app)
