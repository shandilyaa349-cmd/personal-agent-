"""Actual local Chromium, owner API, synthetic GitHub transport and device keys.

No external account, phone/remote transport, or real credential is used.
"""
import base64
import hashlib
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import httpx
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent.credential_vault import CredentialVault
from local_agent.github_readonly import GitHubRepositoryReader
from local_agent.tests.test_credential_vault import SyntheticSecureProvider

def enc(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")

def dec(raw):
    return base64.urlsafe_b64decode(raw+"="*((-len(raw))%4))

with tempfile.TemporaryDirectory(prefix="personal-agent-secure-controls-") as data:
    app=create_app(Path(data))
    access=app.state.connector_access
    vault=CredentialVault(Path(data).resolve(),_provider=SyntheticSecureProvider())
    challenge=vault.request_approval("github","example/demo",["github.read"])
    grant=vault.approve(challenge["approval"],"github","example/demo",["github.read"],"synthetic-local-fixture-key")
    calls=[]
    def provider(req):
        assert req.method=="GET" and str(req.url)=="https://api.github.com/repos/example/demo"
        authorization=req.headers.get("authorization")
        assert authorization in (None,"Bearer synthetic-local-fixture-key")
        calls.append((str(req.url), authorization is not None))
        return httpx.Response(200,json={"full_name":"example/demo","private":False,"archived":False,"default_branch":"main"})
    access.vault=vault
    access.reader=GitHubRepositoryReader(vault,_transport=httpx.MockTransport(provider))
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    port=sock.getsockname()[1]
    url=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False,proxy_headers=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True)
            page=browser.new_page(viewport={"width":1280,"height":900})
            page.route("**/*",lambda route: route.continue_() if route.request.url.startswith(url+"/") else route.abort())
            page.goto(url)
            page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("heading",name="What should I do?").wait_for()
            page.get_by_role("button",name="Settings",exact=True).click()
            page.get_by_role("heading",name="Credential vault").wait_for()
            page.get_by_label("Exact GitHub read grant").select_option(grant["grant_id"])
            page.get_by_label("Repository owner").fill("example")
            page.get_by_label("Repository name").fill("demo")
            page.get_by_role("button",name="Preview exact metadata read").click()
            page.get_by_role("heading",name="Approve one read-only request").wait_for()
            assert calls==[]
            page.get_by_role("button",name="Approve GitHub metadata read").click()
            expect(page.get_by_role("heading",name="example/demo",exact=True)).to_be_visible()
            assert calls==[("https://api.github.com/repos/example/demo",True)]
            assert "synthetic-local-fixture-key" not in page.content()
            page.get_by_role("button",name="Revoke grant",exact=True).click()
            page.get_by_role("button",name="Confirm revocation").click()
            expect(page.get_by_text("No local credential grants provisioned.")).to_be_visible()
            page.get_by_label("Exact GitHub read grant").select_option("public")
            page.get_by_role("button",name="Preview exact metadata read").click()
            page.get_by_role("heading",name="Approve one read-only request").wait_for()
            assert len(calls)==1
            page.get_by_role("button",name="Approve GitHub metadata read").click()
            expect(page.get_by_role("heading",name="example/demo",exact=True)).to_be_visible()
            assert calls[-1]==("https://api.github.com/repos/example/demo",False)
            expect(page.get_by_text("No credential was sent.",exact=False)).to_be_visible()

            key=Ed25519PrivateKey.generate()
            raw=key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
            page.get_by_label("Device label").fill("Synthetic test device")
            page.get_by_label("Device public key (base64url)").fill(enc(raw))
            page.get_by_label("Fingerprint independently checked on device (SHA-256 hex)").fill("0"*64)
            page.get_by_role("button",name="Verify fingerprint and create local offer").click()
            expect(page.get_by_text("Fingerprint does not match the device public key. No offer created.",exact=True)).to_be_visible()
            page.get_by_label("Fingerprint independently checked on device (SHA-256 hex)").fill(hashlib.sha256(raw).hexdigest())
            page.get_by_role("button",name="Verify fingerprint and create local offer").click()
            page.get_by_role("heading",name="One-time local offer").wait_for()
            offer=json.loads(page.get_by_role("heading",name="One-time local offer").locator("..").locator("pre").inner_text())
            assert offer["scopes"]==["status.read"]
            proof=enc(key.sign(dec(offer["message"])))
            with httpx.Client(base_url=url,trust_env=False) as device:
                pair=device.post("/api/device/pair",json={"offer_id":offer["offer_id"],"signature":proof})
                pair.raise_for_status()
                did=pair.json()["device_id"]
                nonce=device.post("/api/device/challenge",json={"device_id":did,"operation":"status.read"})
                nonce.raise_for_status()
                n=nonce.json()
                r=device.post("/api/device/execute",json={"device_id":did,"challenge_id":n["challenge_id"],"signature":enc(key.sign(dec(n["message"])))})
                r.raise_for_status()
                assert r.json()["result"]["transport"]=="loopback-only"
                page.get_by_role("button",name="Refresh local grants and devices").click()
                expect(page.get_by_text("Synthetic test device",exact=True)).to_be_visible()
                page.get_by_role("button",name="Revoke device access").click()
                page.get_by_role("button",name="Confirm revocation").click()
                expect(page.get_by_text("status.read · Revoked",exact=True)).to_be_visible()
                assert device.post("/api/device/challenge",json={"device_id":did,"operation":"status.read"}).status_code==401
            assert page.evaluate("()=>localStorage.length+sessionStorage.length")==0
            browser.close()
        print("PASS actual Chromium owner controls: vault preview/approved synthetic read/no secret/revoke, fingerprint reject/offer, local Ed25519 proof and revoke; no external provider or phone used")
    finally:
        server.should_exit=True;thread.join(15);sock.close()
