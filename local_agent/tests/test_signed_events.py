"""Real loopback signed event acceptance; no external sender or service."""
import hashlib
import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from fastapi import Header, HTTPException

from local_agent.app import create_app
from local_agent.signed_events import install_signed_events, sign_event, SignedEvents


@contextmanager
def server_for(root):
    app = create_app(root)
    # In a detached development tree install the new router explicitly; once
    # integrated use create_app's actual owner guard and installed routes.
    if not any(getattr(route, "path", "") == "/api/signed-events/grants" for route in app.routes):
        def auth(authorization: str | None = Header(None)):
            if authorization != "Bearer " + app.state.engine.token:
                raise HTTPException(401, "Owner token required")
        install_signed_events(app, app.state.engine, auth)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=8) as client:
        try:
            end = time.monotonic() + 10
            while time.monotonic() < end:
                try:
                    if client.get("/api/health").is_success: break
                except httpx.TransportError: pass
                time.sleep(.05)
            else: raise AssertionError("Disposable local server unavailable")
            yield client, {"Authorization": "Bearer " + app.state.engine.token}, app
        finally:
            server.should_exit = True
            thread.join(8)
            if thread.is_alive(): raise AssertionError("Local server failed to stop")


def grant(client, auth):
    review = client.post("/api/signed-events/preview", headers=auth, json={
        "title": "Local report ready", "event": "file_ready",
        "suggestion": "Review the locally generated report.", "ttl_seconds": 300})
    assert review.status_code == 200, review.text
    rid = review.json()["review_id"]
    denied = client.post(f"/api/signed-events/reviews/{rid}/approve", headers=auth, json={"confirm": False})
    assert denied.status_code == 400
    accepted = client.post(f"/api/signed-events/reviews/{rid}/approve", headers=auth, json={"confirm": True})
    assert accepted.status_code == 200, accepted.text
    assert client.post(f"/api/signed-events/reviews/{rid}/approve", headers=auth, json={"confirm": True}).status_code == 409
    return accepted.json()


def body(event="file_ready", stamp=None, nonce=None, **extra):
    return json.dumps({"event": event, "timestamp": int(time.time()) if stamp is None else stamp,
                       "nonce": nonce or secrets.token_hex(16), **extra}, separators=(",", ":")).encode()


def headers(g, raw):
    return {"Content-Type": "application/json",
            "X-Personal-Agent-Signature": sign_event(g["signing_key_once"], g["grant_id"], raw)}


class SignedEventTests(unittest.TestCase):
    def test_real_loopback_exact_grant_and_notification_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with server_for(root) as (c, auth, app):
                self.assertEqual(c.get("/api/signed-events/grants").status_code, 401)
                g = grant(c, auth)
                key = g["signing_key_once"]
                endpoint = g["endpoint"]
                raw = body()
                self.assertEqual(c.post(endpoint, content=raw, headers={"Content-Type": "application/json"}).status_code, 401)
                bad = headers(g, raw); bad["X-Personal-Agent-Signature"] = "f" * 64
                self.assertEqual(c.post(endpoint, content=raw, headers=bad).status_code, 401)
                inverse_event = body(event="job_ready")
                self.assertEqual(c.post(endpoint, content=inverse_event, headers=headers(g, inverse_event)).status_code, 403)
                expired = body(stamp=int(time.time()) - 120)
                self.assertEqual(c.post(endpoint, content=expired, headers=headers(g, expired)).status_code, 403)
                injected = body(command="execute anything")
                self.assertEqual(c.post(endpoint, content=injected, headers=headers(g, injected)).status_code, 422)
                blocked = headers(g, raw); blocked["Origin"] = "https://example.invalid"
                self.assertEqual(c.post(endpoint, content=raw, headers=blocked).status_code, 403)
                oversized = b"x" * 1000
                self.assertEqual(c.post(endpoint, content=oversized, headers={"Content-Type": "application/json"}).status_code, 413)
                delivered = c.post(endpoint, content=raw, headers=headers(g, raw))
                self.assertEqual(delivered.status_code, 200, delivered.text)
                result = delivered.json()
                self.assertTrue(result["accepted"])
                self.assertEqual(result["effect"], "local_notification_only")
                duplicate = c.post(endpoint, content=raw, headers=headers(g, raw))
                self.assertEqual(duplicate.status_code, 409)
                fresh = body()
                self.assertEqual(c.post(endpoint, content=fresh, headers=headers(g, fresh)).status_code, 429)
                suggestions = c.get("/api/local-suggestions", headers=auth).json()["suggestions"]
                self.assertEqual(len(suggestions), 1)
                self.assertEqual(suggestions[0]["text"], "Review the locally generated report.")
                self.assertEqual(suggestions[0]["event_id"], result["receipt_id"])
                with app.state.engine.tx() as tx:
                    evt = tx.execute("SELECT * FROM events WHERE id=?", (result["receipt_id"],)).fetchone()
                    self.assertEqual(evt["kind"], "signed_local_event")
                    self.assertEqual(app.state.engine.dec(evt["message"]), "Signed local notification: Local report ready")
                    self.assertEqual(tx.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
                self.assertNotIn(key, c.get("/api/signed-events/grants", headers=auth).text)
                self.assertNotIn(key.encode(), (root / "agent.sqlite").read_bytes())
            with server_for(root) as (c, auth, app):
                self.assertEqual(c.get("/api/signed-events/grants", headers=auth).json()["grants"], [])
                self.assertEqual(c.post(endpoint, content=raw, headers=headers(g, raw)).status_code, 401)
                suggestions = c.get("/api/local-suggestions", headers=auth).json()["suggestions"]
                self.assertEqual(len(suggestions), 1)
                self.assertEqual(suggestions[0]["text"], "Review the locally generated report.")

    def test_stop_resume_and_explicit_revocation(self):
        with tempfile.TemporaryDirectory() as tmp, server_for(Path(tmp)) as (c, auth, app):
            g = grant(c, auth)
            raw = body()
            self.assertEqual(c.post("/api/stop", headers=auth).status_code, 200)
            self.assertEqual(c.post(g["endpoint"], content=raw, headers=headers(g, raw)).status_code, 423)
            self.assertEqual(c.post("/api/resume", headers=auth).status_code, 200)
            self.assertEqual(c.post(g["endpoint"], content=raw, headers=headers(g, raw)).status_code, 401)
            g2 = grant(c, auth)
            revoke = f"/api/signed-events/grants/{g2['grant_id']}"
            self.assertEqual(c.delete(revoke, headers=auth).status_code, 409)
            self.assertEqual(c.delete(revoke+"?confirm=true", headers=auth).status_code, 200)
            self.assertEqual(c.post(g2["endpoint"], content=raw, headers=headers(g2, raw)).status_code, 401)
            self.assertEqual(c.get("/api/local-suggestions", headers=auth).json()["suggestions"], [])

    def test_concurrent_same_nonce_one_receipt(self):
        with tempfile.TemporaryDirectory() as tmp, server_for(Path(tmp)) as (c, auth, app):
            g = grant(c, auth)
            raw = body()
            def send(_):
                return c.post(g["endpoint"], content=raw, headers=headers(g, raw)).status_code
            with ThreadPoolExecutor(max_workers=4) as pool:
                codes = list(pool.map(send, range(6)))
            self.assertEqual(codes.count(200), 1)
            self.assertEqual(codes.count(409), 5)
            self.assertEqual(len(c.get("/api/local-suggestions", headers=auth).json()["suggestions"]), 1)

    def test_review_and_grant_expiration(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp))
            service = SignedEvents(app.state.engine)
            with patch("local_agent.signed_events.time.monotonic", return_value=100):
                r = service.preview("Review local task", "job_ready", "Check the task result.", 60)
            with patch("local_agent.signed_events.time.monotonic", return_value=191):
                with self.assertRaises(RuntimeError):
                    service.approve(r["review_id"], True)
                r2 = service.preview("Review local task", "job_ready", "Check the task result.", 60)
                g = service.approve(r2["review_id"], True)
            with patch("local_agent.signed_events.time.monotonic", return_value=252):
                self.assertEqual(service.inventory()["grants"], [])


if __name__ == "__main__":
    unittest.main()
