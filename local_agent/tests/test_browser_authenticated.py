"""Actual isolated Chromium and real loopback HTTP login; no real user accounts."""
import http.client
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.browser_authenticated import Portal, serve
from local_agent.browser_session import _chrome_path


class AuthBrowserPolicyTests(unittest.TestCase):
    def test_lab_challenge_expiry_attempt_cap_and_replay(self):
        portal = Portal(lambda: False)
        token = portal.begin_challenge()
        portal.challenge["until"] = time.monotonic() - 1
        self.assertIsNone(portal.verify_challenge(token, "000000"))
        with self.assertRaises(RuntimeError):
            portal.owner_code()
        token = portal.begin_challenge()
        code = portal.owner_code()["lab_code"]
        for _ in range(3):
            self.assertIsNone(portal.verify_challenge(token, "000000"))
        self.assertIsNone(portal.verify_challenge(token, code))
        token = portal.begin_challenge()
        code = portal.owner_code()["lab_code"]
        self.assertIsNotNone(portal.verify_challenge(token, code))
        self.assertIsNone(portal.verify_challenge(token, code))
        self.assertEqual(portal.snapshot()["successful_mfa"], 1)
        self.assertEqual(portal.snapshot()["failed_mfa"], 3)

    def test_proxy_rejects_other_destinations_and_methods(self):
        portal = Portal(lambda: False)
        with serve(portal.handler()) as site, serve(portal.proxy_handler(site.server_port)) as proxy:
            for method, path in [("CONNECT", "example.invalid:443"),
                                 ("GET", "http://127.0.0.1:1/login"),
                                 ("GET", f"http://127.0.0.1:{site.server_port}/unapproved"),
                                 ("PUT", f"http://127.0.0.1:{site.server_port}/signin")]:
                connection = http.client.HTTPConnection("127.0.0.1", proxy.server_port, timeout=2)
                try:
                    connection.request(method, path)
                    self.assertEqual(connection.getresponse().status, 403)
                finally:
                    connection.close()
            self.assertEqual(portal.snapshot()["blocked_network"], 4)


@unittest.skipUnless(_chrome_path() and importlib.util.find_spec("playwright"),
                     "Optional native Chromium unavailable")
class AuthBrowserAcceptance(unittest.TestCase):
    def test_manual_synthetic_login_profile_restart_scope_and_stop(self):
        from playwright.sync_api import Error
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = create_app(root)
            client = TestClient(app)
            service = app.state.auth_browser
            service._qa_headless = True
            actual = []
            def manual(page, origin):
                # This drives actual browser controls directly, not an app credential API.
                page.locator("#account").fill("lab-owner")
                page.locator("#secret").fill("wrong-synthetic")
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Sign in to disposable lab").click()
                self.assertEqual(page.locator("h1").inner_text(), "Synthetic credential rejected")
                page.goto(origin + "/login")
                page.locator("#account").fill("lab-owner")
                page.locator("#secret").fill("local-demo-only")
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Sign in to disposable lab").click()
                self.assertEqual(page.locator("h1").inner_text(), "Separate synthetic lab verification")
                scope_id = service.current.id
                lab = client.post(base + "/mfa-code", json={"scope_id": scope_id, "confirm": True})
                self.assertEqual(lab.status_code, 200, lab.text[:100])
                code = lab.json()["lab_code"]
                self.assertTrue(lab.json()["synthetic_only"])
                self.assertEqual(page.goto(origin + "/account").status, 401)
                page.goto(origin + "/mfa")
                page.locator("#code").fill("000000")
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Verify synthetic lab code").click()
                self.assertEqual(page.locator("h1").inner_text(), "Synthetic lab challenge rejected")
                page.goto(origin + "/mfa")
                page.locator("#code").fill(code)
                with page.expect_navigation(wait_until="domcontentloaded"):
                    page.get_by_role("button", name="Verify synthetic lab code").click()
                self.assertEqual(page.locator("#verified").inner_text(), "Synthetic account session verified")
                for url in (origin + "/forbidden", "http://127.0.0.1:1/login", "https://forbidden.personal-agent.invalid/"):
                    with self.assertRaises(Error):
                        page.goto(url, wait_until="domcontentloaded")
                    actual.append(url)
            service._qa_driver = manual
            base = "/api/browser-lab/authenticated"
            self.assertEqual(client.post(base + "/preview", json={"confirm": True}).status_code, 401)
            client.headers["Authorization"] = "Bearer " + app.state.engine.token
            try:
                self.assertEqual(client.post(base + "/preview", json={"confirm": False}).status_code, 400)
                preview = client.post(base + "/preview", json={"confirm": True})
                self.assertEqual(preview.status_code, 200, preview.text[:200])
                token = preview.json()["token"]
                self.assertEqual(client.post(base + "/start", json={"confirm": False, "token": token}).status_code, 400)
                start = client.post(base + "/start", json={"confirm": True, "token": token})
                self.assertEqual(start.status_code, 200, (start.text[:200], service.status()))
                self.assertEqual(len(actual), 3)
                scope = start.json()["scope_id"]
                self.assertEqual(start.json()["state"], "owner_takeover")
                self.assertEqual(start.json()["receipts"]["successful_logins"], 1)
                self.assertEqual(start.json()["receipts"]["failed_logins"], 1)
                self.assertEqual(start.json()["receipts"]["primary_logins"], 1)
                self.assertEqual(start.json()["receipts"]["failed_mfa"], 1)
                self.assertEqual(start.json()["receipts"]["successful_mfa"], 1)
                self.assertEqual(client.post(base + "/mfa-code", json={"scope_id": scope, "confirm": True}).status_code, 409)
                self.assertEqual(client.post(base + "/start", json={"confirm": True, "token": token}).status_code, 400)
                self.assertEqual(client.post(base + "/return", json={"scope_id": "0"*32, "confirm": True}).status_code, 400)
                req = {"scope_id": scope, "confirm": True}
                self.assertEqual(client.post(base + "/pause", json=req).status_code, 400)
                returned = client.post(base + "/return", json=req)
                self.assertEqual(returned.status_code, 200, returned.text[:200])
                self.assertEqual(returned.json()["state"], "authenticated")
                pause = client.post(base + "/pause", json=req)
                self.assertEqual(pause.status_code, 200, pause.text[:200])
                self.assertEqual(pause.json()["state"], "paused")
                self.assertTrue(list(root.glob("auth-browser-*")))
                restart = client.post(base + "/restart", json=req)
                self.assertEqual(restart.status_code, 200, restart.text[:200])
                evidence = restart.json()
                self.assertTrue(evidence["browser_restart_verified"])
                self.assertEqual(evidence["receipts"]["successful_logins"], 1)
                self.assertEqual(evidence["receipts"]["authenticated_reads"], 2)
                self.assertGreaterEqual(evidence["receipts"]["blocked_network"], 3)
                quote = client.post(base + "/quote", json={**req, "quantity": 3})
                self.assertEqual(quote.status_code, 200, quote.text[:200])
                q = quote.json()
                self.assertEqual(q["quote"]["total_cents"], 3750)
                self.assertEqual(client.post(base + "/mock-commit", json={**req, "quote_digest": "0"*64}).status_code, 400)
                exact = {**req, "quote_digest": q["quote_digest"]}
                self.assertEqual(client.post(base + "/mock-commit", json={**exact, "confirm": False}).status_code, 400)
                committed = client.post(base + "/mock-commit", json=exact)
                self.assertEqual(committed.status_code, 200, committed.text[:300])
                result = committed.json()
                self.assertFalse(result["payment_made"])
                self.assertFalse(result["external_order"])
                self.assertEqual(result["receipt"]["digest"], q["quote_digest"])
                self.assertEqual(result["receipts"]["mock_reservations"], 1)
                self.assertEqual(result["receipts"]["mock_receipt_reads"], 1)
                self.assertEqual(client.post(base + "/mock-commit", json=exact).status_code, 400)
                print("Exact mock transaction receipt:", result["receipt"], result["receipts"])
                print("Native local authenticated browser evidence:", evidence)
                stop = client.post("/api/stop")
                self.assertEqual(stop.status_code, 200, stop.text[:200])
                self.assertTrue(client.get(base + "/status").json()["closed"])
                self.assertIsNone(service.current.portal.challenge)
                self.assertIsNone(service.current.portal.cookie_hash)
                self.assertFalse(list(root.glob("auth-browser-*")))
                self.assertEqual(client.post("/api/resume").status_code, 200)
                self.assertEqual(client.post(base + "/restart", json=req).status_code, 409)
                self.assertNotIn(b"local-demo-only", (root/"agent.sqlite").read_bytes())
            finally:
                service.stop()
