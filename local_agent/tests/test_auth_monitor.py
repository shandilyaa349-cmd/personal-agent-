"""Actual disposable loopback HTTP checks; all keys and tokens are synthetic."""
import base64
import socket
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import httpx
import uvicorn
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.auth_monitor import FAILURE_LIMIT, WINDOW_SECONDS


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


@contextmanager
def loopback(app):
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
    config = uvicorn.Config(app, host='127.0.0.1', port=port, access_log=False, proxy_headers=False, log_level='error')
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.05)
        if not server.started:
            raise AssertionError('Disposable loopback server failed to start')
        with httpx.Client(base_url=f'http://127.0.0.1:{port}', trust_env=False, timeout=8) as client:
            yield client
    finally:
        server.should_exit = True
        thread.join(8)
        sock.close()
        if thread.is_alive():
            raise AssertionError('Disposable loopback server did not close')


class OwnerSecurityTests(unittest.TestCase):
    def test_real_http_rejected_auth_rate_boundary_and_persistent_alerts(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = create_app(root)
            good = {'Authorization': 'Bearer ' + app.state.engine.token}
            bad = {'Authorization': 'Bearer synthetic-rejected-marker'}
            marker_origin = 'https://synthetic-secret-origin.invalid'
            monitor = app.state.owner_auth_monitor
            # Freeze at the exact beginning of the monitored window, not after app startup.
            # Slow integrated initialization can legitimately reduce Retry-After by a second.
            test_clock = [monitor.window_start]
            monitor.clock = lambda: test_clock[0]
            with loopback(app) as client:
                # Existing origin rejection semantics preserved. Origin and token
                # values must not be stored in the encrypted alert history.
                r = client.get('/api/security/status', headers={**good, 'Origin': marker_origin})
                self.assertEqual(r.status_code, 403)
                self.assertEqual(client.get('/api/security/status').status_code, 401)
                for _ in range(FAILURE_LIMIT - 2):
                    self.assertEqual(client.get('/api/dashboard', headers=bad).status_code, 401)
                r = client.get('/api/security/status', headers=bad)
                self.assertEqual(r.status_code, 429)
                self.assertEqual(int(r.headers['retry-after']), WINDOW_SECONDS)
                for _ in range(6):
                    self.assertEqual(client.get('/api/dashboard', headers=bad).status_code, 429)
                # Guard cannot become an attacker-controlled lock-out of owner.
                r = client.get('/api/security/status', headers=good)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers['cache-control'], 'no-store')
                report = r.json()
                self.assertEqual(report['owner_auth']['throttled_current_window'], 7)
                self.assertTrue(report['owner_auth']['separate_browser_sessions'])
                self.assertEqual(report['owner_auth']['browser_sessions'], [])
                self.assertEqual(len(report['recent_alerts']), 2)
                self.assertEqual(report['loopback_devices'], [])
                self.assertFalse(report['private_phone']['inventory_available'])
                self.assertFalse(app.state.engine.token in r.text)
                self.assertFalse(marker_origin in r.text)
                self.assertFalse('synthetic-rejected-marker' in r.text)
                dashboard = client.get('/api/dashboard', headers=good).json()
                self.assertEqual(len([e for e in dashboard['events'] if e['kind'].startswith('security_auth_')]), 2)
                signed = client.get('/api/audit/snapshot', headers=good).json()
                self.assertIn('security_auth_throttled', [e['kind'] for e in signed['snapshot']['events']])
                self.assertTrue(client.post('/api/audit/verify', headers=good, json=signed).json()['valid'])
                # Next window accepts rejected requests for the original bounded
                # failure allowance again. This uses a controlled monotonic clock
                # advance, not a claim of elapsed wall-clock sleep.
                test_clock[0] += WINDOW_SECONDS + 1
                self.assertEqual(client.get('/api/dashboard', headers=bad).status_code, 401)
                self.assertEqual(client.get('/api/security/status', headers=good).json()['owner_auth']['throttled_current_window'], 0)
            # Durable static alerts remain visible after a new server instance.
            fresh = create_app(root)
            with loopback(fresh) as client:
                data = client.get('/api/security/status', headers={'Authorization': 'Bearer ' + fresh.state.engine.token}).json()
                self.assertEqual(len(data['recent_alerts']), 3)
                self.assertEqual(data['owner_auth']['failed_attempts_current_window'], 0)
            self.assertFalse(b'synthetic-rejected-marker' in (root / 'agent.sqlite').read_bytes())
            self.assertFalse(marker_origin.encode() in (root / 'agent.sqlite').read_bytes())

    def test_real_http_device_grant_inventory_and_revocation(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            h = {'Authorization': 'Bearer ' + app.state.engine.token}
            key = Ed25519PrivateKey.generate()
            public = b64(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
            with loopback(app) as client:
                offer = client.post('/api/pairing/offers', headers=h, json={'label': 'Synthetic grant label', 'public_key': public, 'scopes': ['status.read']})
                self.assertEqual(offer.status_code, 200)
                body = offer.json()
                msg = body['message']
                sig = b64(key.sign(base64.urlsafe_b64decode(msg + '=' * (-len(msg) % 4))))
                paired = client.post('/api/device/pair', json={'offer_id': body['offer_id'], 'signature': sig})
                self.assertEqual(paired.status_code, 200)
                did = paired.json()['device_id']
                result = client.get('/api/security/status', headers=h)
                row = result.json()['loopback_devices'][0]
                self.assertEqual(row['device_id'], did)
                self.assertEqual(row['scopes'], ['status.read'])
                self.assertFalse(row['revoked'])
                self.assertFalse(public in result.text)
                self.assertFalse('Synthetic grant label' in result.text)
                self.assertEqual(client.delete('/api/pairing/devices/' + did, headers=h).status_code, 200)
                self.assertTrue(client.get('/api/security/status', headers=h).json()['loopback_devices'][0]['revoked'])
                self.assertEqual(client.post('/api/device/challenge', json={'device_id': did, 'operation': 'status.read'}).status_code, 401)

    def test_real_http_owner_browser_sessions_issue_revoke_expire_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = create_app(root)
            master = {"Authorization": "Bearer " + app.state.engine.token}
            monitor = app.state.owner_auth_monitor
            test_clock = [monitor.clock()]
            monitor.clock = lambda: test_clock[0]
            with loopback(app) as client:
                payload = {"confirm": True, "ttl_seconds": 60}
                self.assertEqual(client.post("/api/security/sessions", headers=master, json={**payload, "confirm": False}).status_code, 400)
                issued = client.post("/api/security/sessions", headers=master, json=payload)
                self.assertEqual(issued.status_code, 200)
                self.assertEqual(issued.headers["cache-control"], "no-store")
                a = issued.json()
                b = client.post("/api/security/sessions", headers=master, json=payload).json()
                head_a = {"Authorization": "Bearer " + a["session_credential"]}
                head_b = {"Authorization": "Bearer " + b["session_credential"]}
                self.assertEqual(client.get("/api/dashboard", headers=head_a).status_code, 200)
                self.assertEqual(client.get("/api/dashboard", headers=head_b).status_code, 200)
                inventory = client.get("/api/security/status", headers=master)
                self.assertEqual({x["session_id"] for x in inventory.json()["owner_auth"]["browser_sessions"]}, {a["session_id"], b["session_id"]})
                self.assertFalse(a["session_credential"] in inventory.text)
                self.assertFalse(b["session_credential"] in inventory.text)
                self.assertFalse(a["session_credential"] in repr(monitor.sessions))
                self.assertEqual(client.post("/api/security/sessions", headers=head_a, json=payload).status_code, 403)
                self.assertEqual(client.delete("/api/security/sessions/" + b["session_id"], headers=head_a).status_code, 403)
                self.assertEqual(client.delete("/api/security/sessions/" + a["session_id"], headers=head_a).status_code, 200)
                self.assertEqual(client.get("/api/dashboard", headers=head_a).status_code, 401)
                self.assertEqual(client.get("/api/dashboard", headers=head_b).status_code, 200)
                test_clock[0] += 61
                self.assertEqual(client.get("/api/dashboard", headers=head_b).status_code, 401)
                self.assertEqual(client.get("/api/security/status", headers=master).json()["owner_auth"]["browser_sessions"], [])
                c = client.post("/api/security/sessions", headers=master, json=payload).json()
                self.assertEqual(client.get("/api/dashboard", headers={"Authorization": "Bearer " + c["session_credential"]}).status_code, 200)
                self.assertFalse(c["session_credential"].encode() in (root / "agent.sqlite").read_bytes())
                # Master can revoke a distinct session; revocation is exact.
                d = client.post("/api/security/sessions", headers=master, json=payload).json()
                self.assertEqual(client.delete("/api/security/sessions/" + d["session_id"], headers=master).status_code, 200)
                self.assertEqual(client.get("/api/dashboard", headers={"Authorization": "Bearer " + d["session_credential"]}).status_code, 401)
                self.assertEqual(client.get("/api/dashboard", headers={"Authorization": "Bearer " + c["session_credential"]}).status_code, 200)
                report = client.get("/api/security/status", headers=master).json()
                count = report["owner_auth"]["session_limit"]
                for _ in range(count - 1):
                    self.assertEqual(client.post("/api/security/sessions", headers=master, json=payload).status_code, 200)
                self.assertEqual(client.post("/api/security/sessions", headers=master, json=payload).status_code, 429)
                report = client.get("/api/security/status", headers=master).json()
                self.assertEqual(len(report["owner_auth"]["browser_sessions"]), count)
                self.assertIn("security_owner_session_created", [e["kind"] for e in report["recent_alerts"]])
                self.assertIn("security_owner_session_revoked", [e["kind"] for e in report["recent_alerts"]])
            fresh = create_app(root)
            with loopback(fresh) as client:
                self.assertEqual(client.get("/api/dashboard", headers={"Authorization": "Bearer " + c["session_credential"]}).status_code, 401)
                self.assertEqual(client.get("/api/dashboard", headers={"Authorization": "Bearer " + fresh.state.engine.token}).status_code, 200)

    def test_concurrent_rejections_share_one_boundary_and_bounded_events(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            def reject(_):
                return TestClient(app).get('/api/dashboard', headers={'Authorization': 'Bearer invalid'}).status_code
            with ThreadPoolExecutor(max_workers=4) as executor:
                statuses = list(executor.map(reject, range(FAILURE_LIMIT + 10)))
            self.assertEqual(statuses.count(401), FAILURE_LIMIT)
            self.assertEqual(statuses.count(429), 10)
            status = app.state.owner_auth_monitor.status()
            self.assertEqual(len(status['recent_alerts']), 2)
            self.assertEqual(status['owner_auth']['failed_attempts_current_window'], FAILURE_LIMIT + 10)


if __name__ == '__main__':
    unittest.main()
