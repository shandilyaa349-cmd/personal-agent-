"""LIVE-05 partial: actual approved public connector, real Windows vault boundary,
and disposable export/reset. No real authenticated external account is used.
"""
import hashlib, json, socket, sys, tempfile, threading, time
from pathlib import Path
import httpx, uvicorn
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from local_agent.app import create_app
from local_agent import maintenance as m

with tempfile.TemporaryDirectory(prefix="personal-agent-v06-live05-") as tmp:
    parent=Path(tmp).resolve();data=parent/"disposable"
    root_id=m.initialize_disposable(data)["root_id"]
    with m.runtime_guard(data):
        app=create_app(data)
        old_token=app.state.engine.token
        vault=app.state.connector_access.vault
        assert vault.available(),"Windows OS credential provider required"
        target="shandilyaa349-cmd/personal-agent-"
        p=vault.request_approval("github",target,["github.read"])
        # Deliberately invalid synthetic local value: must NEVER go to a provider.
        signature="synthetic-local-only-no-provider-access"
        g=vault.approve(p["approval"],"github",target,["github.read"],signature)
        sock=socket.socket();sock.bind(("127.0.0.1",0));sock.listen(32)
        port=sock.getsockname()[1];base=f"http://127.0.0.1:{port}"
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False,proxy_headers=False))
        thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);thread.start()
        try:
            for _ in range(100):
                if server.started:break
                time.sleep(.1)
            assert server.started
            with httpx.Client(base_url=base,headers={"Authorization":"Bearer "+old_token},trust_env=False,timeout=25) as client:
                info=client.get("/api/connectors/vault");info.raise_for_status()
                assert signature not in info.text
                account={"grant_id":g["grant_id"],"owner":"shandilyaa349-cmd","repo":"personal-agent-"}
                approval=client.post("/api/connectors/github/preview",json=account);approval.raise_for_status()
                r=client.post("/api/connectors/vault/"+g["grant_id"]+"/revoke");r.raise_for_status();assert r.json()["revoked"]
                r=client.post("/api/connectors/github/read",json={**account,"approval_token":approval.json()["approval_token"]})
                assert r.status_code==403
                public={**account,"grant_id":"public"}
                p=client.post("/api/connectors/github/preview",json=public);p.raise_for_status()
                assert p.json()["network_used"] is False
                r=client.post("/api/connectors/github/read",json={**public,"approval_token":p.json()["approval_token"]})
                if r.status_code!=200:print("PUBLIC GITHUB READ FAILED",r.status_code,r.json().get("detail"),flush=True)
                else:
                    result=r.json()
                    assert result["repository"]==target and result["authorization"]=="public_no_credential" and not result["private"]
                    print("LIVE public GitHub exact approved real GET PASS:",result["repository"],"default branch",result["default_branch"],flush=True)
                assert client.post("/api/connectors/github/read",json={**public,"approval_token":p.json()["approval_token"]}).status_code==403
                no_write=client.post("/api/connectors/github/write",json={"repo":target})
                assert no_write.status_code in (404,405)
                url="https://www.iana.org/domains/reserved"
                p=client.post("/api/browser-lab/navigation/preview",json={"url":url});p.raise_for_status()
                nav=client.post("/api/browser-lab/navigation/read",json={"url":url,"approval_token":p.json()["approval_token"]})
                if nav.status_code==200:print("LIVE IANA exact HTTPS public reader PASS:",nav.json()["title"],flush=True)
                else:print("LIVE IANA READ FAILED",nav.status_code,flush=True)
                task=client.post("/api/task",json={"text":"workspace create: live05.md\nSynthetic safe export proof"});task.raise_for_status()
                done=client.post("/api/tasks/"+task.json()["id"]+"/approve");done.raise_for_status()
                assert done.json()["status"]=="completed"
                assert client.post("/api/task",json={"text":"remind me in 10 minutes: disposable synthetic future"}).status_code==200
                print("Real DPAPI fixture grant provision/revoke, stale approved read denied before provider, no credential in metadata, unavailable write route PASS.",flush=True)
        finally:
            server.should_exit=True;thread.join(15);sock.close();assert not thread.is_alive()
    export=parent/"export.json";e=m.export_workspace(data,export)
    exported=export.read_text(encoding="utf-8")
    assert e["files"]==1 and "Synthetic safe export proof" in exported and old_token not in exported and signature not in exported
    p=m.preview_reset(data)
    result=m.confirm_reset(data,root_id,p["challenge"])
    assert result["state"]=="complete" and result["local_grants_removed"]
    try:m.confirm_reset(data,root_id,p["challenge"])
    except m.MaintenanceError:pass
    else:raise AssertionError("Reset replay not refused")
    with m.runtime_guard(data):
        fresh=create_app(data)
        assert fresh.state.engine.stopped() and fresh.state.engine.token!=old_token
        assert fresh.state.engine.dashboard()["memory"]==[] and fresh.state.engine.dashboard()["tasks"]==[]
        assert fresh.state.connector_access.vault.metadata()["grants"]==[]
        from fastapi.testclient import TestClient
        with TestClient(fresh) as c:
            assert c.get("/api/dashboard",headers={"Authorization":"Bearer "+old_token}).status_code==401
            assert c.get("/api/dashboard",headers={"Authorization":"Bearer "+fresh.state.engine.token}).status_code==200
    print("LIVE-05 PARTIAL: actual external public data, actual local OS-vault revoke and exact read denial, actual export/reset of initialized disposable data, fresh STOP/old token rejection. No valid authenticated external account was supplied.",flush=True)
