from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import unittest
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient

from local_agent import browser_lab as lab


def _client(*, stopped=False):
    app = FastAPI()
    app.state.engine = SimpleNamespace(stopped=stopped)
    app.include_router(lab.router)
    return TestClient(app)


def _submit(origin, token=None):
    return urlopen(Request(origin + "/receipt", data=urlencode({"text": "fixture"}).encode(),
                           headers={"X-Fixture-Auth": token} if token else {}), timeout=2)


class BrowserLabTests(unittest.TestCase):
    def test_windows_installed_browser_fallback_without_env(self):
        chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with patch.object(lab, "os", SimpleNamespace(name="nt", environ={}, access=lambda *a: True, X_OK=1)), patch.object(lab.shutil, "which", return_value=None), patch.object(lab, "Path", side_effect=lambda p: SimpleNamespace(is_file=lambda: p == chrome)):
            assert lab._browser_path() == chrome

    def test_explicit_missing_browser_does_not_fallback(self):
        with patch.object(lab, "os", SimpleNamespace(name="nt", environ={"PERSONAL_AGENT_CHROMIUM_PATH": "missing.exe"}, access=lambda *a: True, X_OK=1)), patch.object(lab, "Path", return_value=SimpleNamespace(is_file=lambda: False)):
            assert lab._browser_path() is None

    def test_fixture_server_requires_approval_and_honors_stop(self):
        with lab._fixture("fixture", False) as (origin, receipts, token):
            with self.assertRaises(HTTPError) as denied:
                _submit(origin, token)
            assert denied.exception.code == 403 and receipts == []
        with lab._fixture("fixture", True, lambda: True) as (origin, receipts, token):
            with self.assertRaises(HTTPError) as denied:
                _submit(origin, token)
            assert denied.exception.code == 403 and receipts == []


    def test_fixture_server_rejects_unauthenticated_access(self):
        with lab._fixture("fixture", True) as (origin, receipts, token):
            for req in (origin + "/", Request(origin + "/receipt", data=b"text=fixture")):
                with self.assertRaises(HTTPError) as denied:
                    urlopen(req, timeout=2)
                self.assertEqual(denied.exception.code, 403)
            assert not receipts

    def test_fixture_server_returns_one_real_synthetic_receipt(self):
        with lab._fixture("fixture", True) as (origin, receipts, token):
            with _submit(origin, token) as response:
                assert response.status == 200
                assert len(receipts) == 1 and receipts[0].encode() in response.read()
            with self.assertRaises(HTTPError) as denied:
                _submit(origin, token)
            assert denied.exception.code == 403 and len(receipts) == 1


    def test_browser_api_denies_wrong_approval_url_and_stop(self):
        self.addCleanup(patch.stopall)
        patch.object(lab, "_available", return_value=True).start()
        client = _client()
        path = "/api/browser-lab/run"
        assert client.post(path, json={"text": "fixture", "approval": "yes"}).status_code == 403
        assert client.post(path, json={"text": "password: example-secret"}).status_code == 422
        token = lab._issue("fixture", client.app)
        assert _client().post(path, json={"text": "fixture", "approval": token}).status_code == 403
        assert lab._consume(token, "fixture", client.app)
        assert client.post(path, json={"text": "fixture", "url": "http://example.test"}).status_code == 422
        assert _client(stopped=True).post(path, json={"text": "fixture"}).status_code == 423


    def test_denied_approval_does_not_import_optional_browser(self):
        client = _client()
        path = "/api/browser-lab/run"
        with patch.object(lab, "_available", return_value=True), patch.dict(
                "sys.modules", {"playwright": None, "playwright.sync_api": None}):
            assert client.post(path, json={"text": "fixture", "approval": "invalid"}).status_code == 403
            assert client.post(path, json={"text": "fixture"}).status_code == 503
            token = lab._issue("fixture", client.app)
            assert client.post(path, json={"text": "changed", "approval": token}).status_code == 403
            assert client.post(path, json={"text": "fixture", "approval": token}).status_code == 503
            assert client.post(path, json={"text": "fixture", "approval": token}).status_code == 403

    def test_status_fails_closed_when_browser_unavailable(self):
        self.addCleanup(patch.stopall)
        patch.object(lab, "_browser_path", return_value=None).start()
        client = _client()
        status = client.get("/api/browser-lab/status").json()
        assert status == {"available": False, "scope": "synthetic_local_fixture", "takeover": "blocked"}
        assert client.post("/api/browser-lab/run", json={"text": "fixture"}).status_code == 503


    @unittest.skipUnless(lab._available(), "Optional Chromium executable unavailable")
    def test_actual_render_fill_and_approved_submit(self):
        from local_agent.app import create_app
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        app = create_app(Path(directory.name))
        client = TestClient(app)
        path = "/api/browser-lab/run"
        assert client.post(path, json={"text": "fixture"}).status_code == 401
        client.headers["Authorization"] = "Bearer " + app.state.engine.token
        preview_response = client.post(path, json={"text": "synthetic & rendered"})
        self.assertEqual(preview_response.status_code, 200, preview_response.text[:250])
        preview = preview_response.json()
        token = preview.pop("approval_token")
        assert token
        assert preview == {"rendered": True, "title": "Synthetic browser fixture", "filled": True,
                           "submitted": False, "receipt": None}
        assert client.post(path, json={"text": "changed", "approval": token}).status_code == 403
        submitted_response = client.post(path, json={"text": "synthetic & rendered", "approval": token})
        self.assertEqual(submitted_response.status_code, 200, submitted_response.text[:250])
        submitted = submitted_response.json()
        assert client.post(path, json={"text": "synthetic & rendered", "approval": token}).status_code == 403
        assert submitted["rendered"] and submitted["filled"] and submitted["submitted"]
        assert len(submitted["receipt"]) == 32
        assert client.post("/api/stop").is_success
        assert client.post(path, json={"text": "fixture"}).status_code == 423


    def test_approval_challenge_is_exact_one_time_and_expiring(self):
        now = [100.0]
        self.addCleanup(patch.stopall)
        patch.object(lab.time, "monotonic", side_effect=lambda: now[0]).start()
        scope = object()
        token = lab._issue("exact", scope)
        assert not lab._consume(token, "changed", scope)
        assert not lab._consume(token, "exact", object())
        assert lab._consume(token, "exact", scope)
        assert not lab._consume(token, "exact", scope)
        expired = lab._issue("exact", scope)
        now[0] += 121
        assert not lab._consume(expired, "exact", scope)
