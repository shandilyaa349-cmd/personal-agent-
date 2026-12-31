"""Disposable real browser permission review/revocation; no live grants modified."""
import base64, os, sys, tempfile, socket, threading, time
from contextlib import contextmanager
import httpx
import uvicorn
from pathlib import Path

from playwright.sync_api import sync_playwright, expect
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

source=Path(__file__).resolve().parents[2]
root=Path(os.environ.get("PERSONAL_AGENT_PACKAGE_ROOT",str(source))).resolve(strict=True)
sys.path.insert(0,str(root))
from local_agent.app import create_app
@contextmanager
def loopback(app):
    sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
    base=f"http://127.0.0.1:{sock.getsockname()[1]}"
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=sock.getsockname()[1],log_level="warning",proxy_headers=False,access_log=False))
    thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
    try:
        for _ in range(100):
            if server.started:break
            time.sleep(.1)
        assert server.started
        with httpx.Client(base_url=base,trust_env=False,timeout=10) as client:yield client
    finally:
        server.should_exit=True;thread.join(15);sock.close();assert not thread.is_alive()


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


with tempfile.TemporaryDirectory(prefix="permission-ui-") as temporary:
    app=create_app(Path(temporary))
    h={"Authorization":"Bearer "+app.state.engine.token}
    with loopback(app) as client:
        key=Ed25519PrivateKey.generate()
        public=b64(key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw))
        offer=client.post("/api/pairing/offers",headers=h,json={"label":"Synthetic QA device","public_key":public,"scopes":["status.read"]})
        offer.raise_for_status();o=offer.json();msg=o["message"]
        paired=client.post("/api/device/pair",json={"offer_id":o["offer_id"],"signature":b64(key.sign(base64.urlsafe_b64decode(msg+"="*(-len(msg)%4))))})
        paired.raise_for_status();device=paired.json()["device_id"]
        skill={"schema_version":1,"skill_id":"qa-local-skill","version":"1.0.0","title":"Synthetic skill","description":"Local note","steps":["note"]}
        review=client.post("/api/custom-skills/review",headers=h,json=skill).json()
        client.post("/api/custom-skills/import",headers=h,json={"manifest":skill,"approval_id":review["approval_id"],"confirm":True}).raise_for_status()
        mcp={"connector_id":"qa-permission-mcp","server_profile":"local_records_v1",
             "records":[{"id":"alpha","text":"Synthetic local record"}],"allowed_tools":["record_read"]}
        mcp_base="/api/mcp-connectors"
        proof=client.post(mcp_base+"/review",headers=h,json=mcp)
        proof.raise_for_status()
        client.post(mcp_base+"/install",headers=h,json={"draft":mcp,"approval_id":proof.json()["approval_id"],"confirm":True}).raise_for_status()
        mcp_path=mcp_base+"/qa-permission-mcp"
        for operation in ("health","enable"):
            proof=client.post(mcp_path+"/"+operation+"/preview",headers=h)
            proof.raise_for_status()
            client.post(mcp_path+"/"+operation,headers=h,json={"approval_id":proof.json()["approval_id"],"confirm":True}).raise_for_status()
        base=str(client.base_url).rstrip("/")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["CHROMIUM_PATH"],headless=True,args=["--disable-background-networking","--no-first-run"])
            page=browser.new_page(viewport={"width":1440,"height":900})
            external=[]
            def route(r):
                if r.request.url.startswith(base+"/") or r.request.url.startswith("blob:"):r.continue_()
                else:external.append(r.request.url);r.abort()
            page.route("**/*",route)
            page.goto(base);page.get_by_label("Local access token").fill(app.state.engine.token)
            page.get_by_role("button",name="Connect securely").click()
            page.get_by_role("button",name="Settings",exact=True).click()
            panel=page.get_by_label("Permission controls",exact=True)
            for heading in ("Loopback device: "+device,"Skill: qa-local-skill @ 1.0.0","Reviewed MCP connector: qa-permission-mcp"):
                row=panel.locator("article").filter(has=page.get_by_role("heading",name=heading,exact=True))
                row.get_by_role("button",name="Review permission revocation",exact=True).click()
                expect(panel.get_by_role("heading",name="Review exact revocation")).to_be_visible()
                if heading.startswith("Reviewed MCP"):
                    expect(panel.get_by_text("Reviewed record IDs",exact=True)).to_be_visible()
                    expect(panel.get_by_text("Payload SHA-256",exact=True)).to_be_visible()
                # Cancel is non-mutating, then confirm against the exact target.
                panel.get_by_role("button",name="Cancel",exact=True).click()
                expect(row.get_by_role("button",name="Review permission revocation")).to_be_visible()
                row.get_by_role("button",name="Review permission revocation",exact=True).click()
                panel.get_by_role("button",name="Confirm exact permission revocation").click()
                expect(row.get_by_text("Revoked or disabled",exact=False)).to_be_visible()
                expect(panel.get_by_role("status")).to_contain_text("Confirmed by local service")
            assert client.post("/api/device/challenge",json={"device_id":device,"operation":"status.read"}).status_code==401
            assert not client.get("/api/custom-skills",headers=h).json()["skills"][0]["enabled"]
            assert not client.get(mcp_base,headers=h).json()["connectors"][0]["enabled"]
            assert client.post(mcp_path+"/call/preview",headers=h,json={"name":"record_read","arguments":{"id":"alpha"}}).status_code==403
            assert client.get("/api/audit/journal",headers=h).json()["valid"]
            if os.getenv("ARTIFACT_SCREENSHOT_DIR"):
                panel.scroll_into_view_if_needed();page.screenshot(path=str(Path(os.environ["ARTIFACT_SCREENSHOT_DIR"])/"permission-revocation.png"))
            assert not external,external
            browser.close()
print("PASS: actual browser exact device, skill and MCP review, cancel, revoke, backend denial and valid audit journal.")
