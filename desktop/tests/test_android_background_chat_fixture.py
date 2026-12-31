"""Actual TLS host-boundary regression for disposable emulator reverse transport."""
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from desktop.android_background_chat_fixture import configure_fixture_reverse, verified_host_port, PHONE_PORT
from local_agent.app import create_app
from local_agent.tests.test_phone_bridge import pinned_context


class AndroidBackgroundFixturePortTest(unittest.TestCase):
    def test_ephemeral_host_socket_keeps_exact_android_host_header(self):
        with tempfile.TemporaryDirectory() as td:
            app=create_app(Path(td),enable_phone_bridge=True)
            bridge=app.state.phone_bridge
            self.assertEqual(bridge.port,PHONE_PORT)
            configure_fixture_reverse(bridge)
            self.assertEqual(bridge.port,0)
            with TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",20000)):
                port=verified_host_port(bridge)
                self.assertNotEqual(port,PHONE_PORT)
                with self.assertRaises(RuntimeError):
                    configure_fixture_reverse(bridge)
                tls=pinned_context(bridge,bridge.pin)
                with httpx.Client(base_url=f"https://127.0.0.1:{port}",verify=tls,trust_env=False,timeout=5) as mobile:
                    path="/api/phone/challenge"
                    body={"device_id":"0"*32,"operation":"status.read"}
                    # Exact Android Host reaches the authorization handler, which
                    # refuses the unregistered key/device. No proof bypass.
                    fixed=mobile.post(path,json=body,headers={"Host":f"127.0.0.1:{PHONE_PORT}"})
                    self.assertEqual(fixed.status_code,401)
                    self.assertEqual(mobile.post(path,json=body).status_code,403)
                    self.assertEqual(mobile.post(path,json=body,headers={"Host":"evil.test"}).status_code,403)
                    self.assertEqual(mobile.post(path,json=body,headers={
                        "Host":f"127.0.0.1:{PHONE_PORT}","Authorization":"Bearer rejected"
                    }).status_code,403)
            self.assertFalse(bridge.active())
