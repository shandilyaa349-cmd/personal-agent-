"""Device protocol tests use synthetic keys only; no live phone or external services."""
import base64
import json
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.device_pairing import PAIR_TTL, REQUEST_TTL, MAX_DEVICE_CHALLENGES


def enc(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def dec(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def public(key):
    return enc(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))


def signature(key, offer):
    return enc(key.sign(dec(offer["message"])))


class PairingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.now = 1000
        self.app = create_app(self.root)
        self.app.state.device_store.clock = lambda: self.now
        self.c = TestClient(self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 2222))
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        self.key = Ed25519PrivateKey.generate()

    def owner(self, method, url, **kwargs):
        return self.c.request(method, url, headers=self.h, **kwargs)

    def offer(self, key=None, scopes=None):
        r = self.owner("POST", "/api/pairing/offers", json={
            "label": "Synthetic mobile", "public_key": public(key or self.key),
            "scopes": scopes or ["status.read"],
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.headers["cache-control"], "no-store")
        return r.json()

    def complete(self, offer, key=None):
        return self.c.post("/api/device/pair", json={
            "offer_id": offer["offer_id"], "signature": signature(key or self.key, offer)
        })

    def enrolled(self, key=None, scopes=None):
        r = self.complete(self.offer(key, scopes), key)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["device_id"]

    def challenge(self, device, operation="status.read"):
        return self.c.post("/api/device/challenge", json={"device_id": device, "operation": operation})

    def execute(self, device, challenge, key=None):
        return self.c.post("/api/device/execute", json={
            "device_id": device, "challenge_id": challenge["challenge_id"],
            "signature": signature(key or self.key, challenge),
        })

    def test_requires_owner_and_same_loopback_origin(self):
        body = {"label": "test", "public_key": public(self.key), "scopes": ["status.read"]}
        self.assertEqual(self.c.post("/api/pairing/offers", json=body).status_code, 401)
        # Even possession of an owner bearer token cannot authorize a non-loopback peer.
        remote = TestClient(self.app, base_url="http://127.0.0.1", client=("10.0.0.2", 3333))
        self.assertEqual(remote.post("/api/pairing/offers", json=body, headers=self.h).status_code, 403)
        for extra in ({"Origin": "https://evil.example"}, {"X-Forwarded-For": "127.0.0.1"},
                      {"Forwarded": "for=127.0.0.1"}, {"Host": "evil.example"}):
            r = self.c.post("/api/pairing/offers", json=body, headers={**self.h, **extra})
            self.assertIn(r.status_code, (400, 403))
        self.assertEqual(self.c.get("/api/pairing/devices", headers=self.h).json(), {"devices": []})

    def test_key_bound_enrollment_and_request_replay_denied(self):
        offer = self.offer()
        self.assertEqual(self.complete(offer, Ed25519PrivateKey.generate()).status_code, 401)
        tampered = json.loads(dec(offer["message"]))
        tampered["scopes"] = ["terminal.run"]
        forged = {**offer, "message": enc(json.dumps(tampered).encode())}
        self.assertEqual(self.complete(forged).status_code, 401)
        self.assertNotIn(b"Synthetic mobile", (self.root / "agent.sqlite").read_bytes())
        paired = self.complete(offer)
        self.assertEqual(paired.status_code, 200)
        self.assertEqual(paired.json()["fingerprint"], offer["fingerprint"])
        self.assertNotIn("token", paired.json())
        self.assertNotIn(self.app.state.engine.token, paired.text)
        self.assertEqual(self.complete(offer).status_code, 401)
        did = paired.json()["device_id"]
        proof = self.challenge(did).json()
        self.assertEqual(self.execute(did, proof, Ed25519PrivateKey.generate()).status_code, 401)
        tampered = json.loads(dec(proof["message"]))
        tampered["operation"] = "terminal.run"
        forged = {**proof, "message": enc(json.dumps(tampered).encode())}
        self.assertEqual(self.execute(did, forged).status_code, 401)
        r = self.execute(did, proof)
        self.assertEqual(r.json()["result"]["transport"], "loopback-only")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(self.execute(did, proof).status_code, 401)
        self.assertEqual(self.c.get("/api/dashboard", headers={"Authorization": "Bearer " + did}).status_code, 401)

    def test_expired_cancelled_and_revoked_proofs(self):
        offer = self.offer()
        self.now += PAIR_TTL
        self.assertEqual(self.complete(offer).status_code, 401)
        offer = self.offer()
        self.owner("DELETE", "/api/pairing/offers/" + offer["offer_id"])
        self.assertEqual(self.complete(offer).status_code, 401)
        did = self.enrolled()
        proof = self.challenge(did).json()
        self.now += REQUEST_TTL
        self.assertEqual(self.execute(did, proof).status_code, 401)
        proof = self.challenge(did).json()
        self.assertEqual(self.owner("DELETE", "/api/pairing/devices/" + did).status_code, 200)
        self.assertEqual(self.execute(did, proof).status_code, 401)
        self.assertEqual(self.challenge(did).status_code, 401)
        self.assertTrue(self.owner("GET", "/api/pairing/devices").json()["devices"][0]["revoked"])

    def test_scope_and_session_boundary(self):
        a = self.owner("POST", "/api/sessions", json={"title": "Synthetic A"}).json()["id"]
        b = self.owner("POST", "/api/sessions", json={"title": "Synthetic B"}).json()["id"]
        did = self.enrolled(scopes=["session.read:" + a])
        self.assertEqual(self.challenge(did, "status.read").status_code, 403)
        self.assertEqual(self.challenge(did, "session.read:" + b).status_code, 403)
        for operation in ("terminal.run", "files.read", "session.write:" + a, "session.read:*"):
            self.assertEqual(self.challenge(did, operation).status_code, 403)
        proof = self.challenge(did, "session.read:" + a).json()
        result = self.execute(did, proof).json()["result"]
        self.assertEqual(result["id"], a)
        self.assertNotIn("Synthetic B", json.dumps(result))
        # Device proof cannot mutate even the granted session.
        self.assertEqual(self.c.post("/api/sessions/" + a + "/messages", json={"text": "Unauthorized"}).status_code, 401)
        self.assertEqual(self.owner("POST", "/api/pairing/offers", json={
            "label": "Other", "public_key": public(Ed25519PrivateKey.generate()), "scopes": ["session.read:*"]
        }).status_code, 400)

    def test_cross_device_challenge_and_stop(self):
        other = Ed25519PrivateKey.generate()
        a, b = self.enrolled(), self.enrolled(other)
        proof = self.challenge(a).json()
        self.assertEqual(self.execute(b, proof, other).status_code, 401)
        old_b = self.challenge(b).json()
        pending_key = Ed25519PrivateKey.generate()
        pending = self.offer(pending_key)
        self.owner("POST", "/api/stop", json={})
        self.assertEqual(self.execute(a, proof).status_code, 409)
        self.assertEqual(self.challenge(a).status_code, 409)
        # Owner always retains ability to revoke while stopped.
        self.assertEqual(self.owner("DELETE", "/api/pairing/devices/" + a).status_code, 200)
        self.owner("POST", "/api/resume", json={})
        self.assertEqual(self.execute(a, proof).status_code, 401)
        self.assertEqual(self.execute(b, old_b, other).status_code, 401)
        self.assertEqual(self.complete(pending, pending_key).status_code, 401)

    def test_restart_persists_grants_but_invalidates_pending(self):
        did = self.enrolled()
        proof = self.challenge(did).json()
        other = Ed25519PrivateKey.generate()
        offer = self.offer(other)
        self.app = create_app(self.root)
        self.app.state.device_store.clock = lambda: self.now
        self.c = TestClient(self.app, base_url="http://127.0.0.1", client=("127.0.0.1", 2222))
        self.assertEqual(self.execute(did, proof).status_code, 401)
        self.assertEqual(self.complete(offer, other).status_code, 401)
        self.assertEqual(self.execute(did, self.challenge(did).json()).status_code, 200)
        self.assertEqual(self.owner("GET", "/api/pairing/devices").json()["devices"][0]["device_id"], did)

    def test_atomic_one_use_and_bounded_outstanding_challenges(self):
        did = self.enrolled()
        proofs = [self.challenge(did).json() for _ in range(MAX_DEVICE_CHALLENGES)]
        self.assertEqual(self.challenge(did).status_code, 429)
        with ThreadPoolExecutor(max_workers=2) as executor:
            statuses = list(executor.map(lambda _: self.execute(did, proofs[0]).status_code, range(2)))
        self.assertEqual(sorted(statuses), [200, 401])
        self.assertEqual(self.challenge(did).status_code, 200)

    def test_real_loopback_http_transport(self):
        # Actual TCP HTTP against a new process-local Uvicorn app, not TestClient.
        # Only the OS-assigned loopback port is listening; no real account or app state.
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = uvicorn.Config(self.app, host="127.0.0.1", port=port,
                                access_log=False, proxy_headers=False, log_level="error")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=2) as client:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(.05)
                self.assertTrue(server.started)
                key = Ed25519PrivateKey.generate()
                offer = client.post("/api/pairing/offers", headers=self.h, json={
                    "label": "Actual local HTTP", "public_key": public(key), "scopes": ["status.read"]
                })
                self.assertEqual(offer.status_code, 200, offer.text)
                body = offer.json()
                did = client.post("/api/device/pair", json={
                    "offer_id": body["offer_id"], "signature": signature(key, body)
                }).json()["device_id"]
                proof = client.post("/api/device/challenge", json={
                    "device_id": did, "operation": "status.read"
                }).json()
                result = client.post("/api/device/execute", json={
                    "device_id": did, "challenge_id": proof["challenge_id"], "signature": signature(key, proof)
                })
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["result"]["transport"], "loopback-only")
                self.assertEqual(client.get("/api/pairing/devices", headers={"X-Forwarded-For": "127.0.0.1", **self.h}).status_code, 403)
        finally:
            server.should_exit = True
            thread.join(5)
            sock.close()
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
