"""Live private HTTP and fixed stdio child acceptance for reviewed MCP manifests."""
import hashlib
import json
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.mcp_manifest import Draft, ManifestStdioClient, MCPError, manifest


BASE = "/api/mcp-connectors"
DRAFT = {"connector_id": "qa-records", "server_profile": "local_records_v1",
         "records": [{"id": "alpha", "text": "Actual approved fixture data."}, {"id": "beta", "text": "Second scoped record."}],
         "allowed_tools": ["record_list", "record_metadata", "record_read"]}


def approved(response):
    response.raise_for_status()
    return {"approval_id": response.json()["approval_id"], "confirm": True}


def install(client, draft=DRAFT):
    ticket = approved(client.post(BASE + "/review", json=draft))
    response = client.post(BASE + "/install", json={"draft": draft, **ticket})
    response.raise_for_status()
    return response.json()


def health_enable(client, cid):
    path = BASE + "/" + cid
    ticket = approved(client.post(path + "/health/preview"))
    health = client.post(path + "/health", json=ticket)
    health.raise_for_status()
    enable_ticket = approved(client.post(path + "/enable/preview"))
    enabled = client.post(path + "/enable", json=enable_ticket)
    enabled.raise_for_status()
    return health.json(), enabled.json()


class LiveManifestTests(unittest.TestCase):
    def test_actual_http_to_configured_stdio_read_only_connector(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = create_app(Path(tmp))
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("127.0.0.1", 0))
            self.addCleanup(sock.close)
            server = uvicorn.Server(uvicorn.Config(app, log_level="critical", lifespan="off"))
            thread = threading.Thread(target=lambda: server.run(sockets=[sock]), daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and thread.is_alive() and time.monotonic() < deadline:
                    time.sleep(.05)
                self.assertTrue(server.started)
                with httpx.Client(base_url="http://127.0.0.1:" + str(sock.getsockname()[1]), trust_env=False, timeout=20) as client:
                    self.assertEqual(client.get(BASE).status_code, 401)
                    client.headers["Authorization"] = "Bearer " + app.state.engine.token
                    new = install(client)
                    self.assertFalse(new["enabled"])
                    self.assertEqual(new["health"]["state"], "requires_test")
                    self.assertNotIn(DRAFT["records"][0]["text"], json.dumps(new))
                    path = BASE + "/" + new["id"]
                    cmd = {"name": "record_read", "arguments": {"id": "beta"}}
                    self.assertEqual(client.post(path + "/call/preview", json=cmd).status_code, 403)
                    self.assertEqual(client.post(path + "/enable/preview").status_code, 409)
                    health, enabled = health_enable(client, new["id"])
                    self.assertEqual(health["health"]["last_receipt"]["schema_count"], 3)
                    self.assertEqual(len(health["health"]["last_receipt"]["tool_tests"]), 3)
                    self.assertFalse(health["health"]["currently_connected"])
                    self.assertFalse(health["health"]["last_receipt"]["network_used"])
                    self.assertTrue(enabled["enabled"])
                    self.assertEqual(client.post(path + "/call/preview", json={"name":"record_read","arguments":{"id":"outside"}}).status_code, 400)
                    ticket = approved(client.post(path + "/call/preview", json=cmd))
                    self.assertEqual(client.post(path + "/call", json={**cmd,"arguments":{"id":"alpha"},**ticket}).status_code,403)
                    response = client.post(path + "/call", json={**cmd, **ticket})
                    response.raise_for_status()
                    result = response.json()
                    actual = result["structuredContent"]
                    self.assertEqual(actual["text"], DRAFT["records"][1]["text"])
                    self.assertEqual(actual["sha256"], hashlib.sha256(actual["text"].encode()).hexdigest())
                    self.assertFalse(result["receipt"]["write_performed"])
                    self.assertFalse(result["receipt"]["network_used"])
                    self.assertEqual(client.post(path + "/call", json={**cmd,**ticket}).status_code,403)
                    meta = {"name":"record_metadata","arguments":{"id":"alpha"}}
                    meta_result = client.post(path + "/call", json={**meta,**approved(client.post(path + "/call/preview",json=meta))}).json()
                    self.assertNotIn("text", meta_result["structuredContent"])
                    self.assertEqual(meta_result["structuredContent"]["sha256"],hashlib.sha256(DRAFT["records"][0]["text"].encode()).hexdigest())
                    pending=approved(client.post(path+"/call/preview",json=cmd))
                    client.post("/api/stop",json={}).raise_for_status()
                    client.post("/api/resume",json={}).raise_for_status()
                    self.assertEqual(client.post(path+"/call",json={**cmd,**pending}).status_code,403)
                    pending=approved(client.post(path+"/call/preview",json=cmd))
                    client.post(path+"/disable",json={"confirm":True}).raise_for_status()
                    self.assertEqual(client.post(path+"/call",json={**cmd,**pending}).status_code,403)
                    self.assertEqual(client.post(path+"/enable/preview").status_code,409)
                    listing=client.get(BASE).json()["connectors"][0]
                    self.assertFalse(listing["enabled"])
                    self.assertEqual(listing["call_count"],2)
                    self.assertNotIn(DRAFT["records"][0]["text"],json.dumps(listing))
                    persisted=TestClient(create_app(Path(tmp))).get(BASE,headers=dict(client.headers)).json()["connectors"][0]
                    self.assertEqual(persisted["last_call_receipt"],listing["last_call_receipt"])
                    self.assertFalse(persisted["enabled"])
            finally:
                server.should_exit=True
                thread.join(timeout=10)
                self.assertFalse(thread.is_alive())


class ManifestBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app=create_app(Path(self.tmp.name))
        self.c=TestClient(self.app,headers={"Authorization":"Bearer "+self.app.state.engine.token})

    def test_disabled_profile_schema_and_replay(self):
        for bad in ({**DRAFT,"command":"cmd.exe"},
                    {**DRAFT,"server_profile":"arbitrary"},
                    {**DRAFT,"records":[{"id":"../path","text":"text"}]},
                    {**DRAFT,"records":[{"id":"alpha","text":"password secret"}]},
                    {**DRAFT,"allowed_tools":["record_read","record_read"]},
                    {**DRAFT,"allowed_tools":["terminal"]}):
            self.assertIn(self.c.post(BASE+"/review",json=bad).status_code,(400,422))
        ticket=approved(self.c.post(BASE+"/review",json=DRAFT))
        changed={**DRAFT,"connector_id":"other-connector"}
        self.assertEqual(self.c.post(BASE+"/install",json={"draft":changed,**ticket}).status_code,403)
        self.assertEqual(self.c.post(BASE+"/install",json={"draft":DRAFT,**ticket}).status_code,200)
        self.assertEqual(self.c.post(BASE+"/install",json={"draft":DRAFT,**ticket}).status_code,403)
        with self.app.state.engine.tx() as db:
            value=db.execute("SELECT manifest FROM mcp_manifests").fetchone()[0]
            self.assertNotIn(DRAFT["records"][0]["text"].encode(),bytes(value) if not isinstance(value,str) else value.encode())

    def test_tool_allowlist_child_stop_and_source_pin(self):
        draft=Draft(**{**DRAFT,"allowed_tools":["record_metadata"]})
        reviewed=manifest(draft)
        cancelled=False
        with ManifestStdioClient(reviewed,lambda:cancelled) as child:
            self.assertEqual([v["name"] for v in child.discover()],["record_metadata"])
            with self.assertRaises(MCPError):
                child.call("record_read",{"id":"alpha"})
            self.assertEqual(child.call("record_metadata",{"id":"alpha"})["id"],"alpha")
            cancelled=True
            with self.assertRaises(MCPError):
                child.call("record_metadata",{"id":"alpha"})
        self.assertIsNotNone(child.process.poll())
        with patch("local_agent.mcp_manifest.SERVER_SHA256","0"*64):
            with self.assertRaisesRegex(MCPError,"integrity"):
                with ManifestStdioClient(reviewed,lambda:False):
                    pass

    def test_wrong_child_output_rejected(self):
        reviewed=manifest(Draft(**DRAFT))
        child=ManifestStdioClient(reviewed,lambda:False)
        wrong={"id":"alpha","text":"fake","utf8_bytes":4,"sha256":"0"*64}
        packet={"content":[{"type":"text","text":json.dumps(wrong)}],"structuredContent":wrong,"isError":False}
        with patch.object(child,"discover"),patch.object(child,"request",return_value=packet):
            with self.assertRaisesRegex(MCPError,"output verification"):
                child.call("record_read",{"id":"alpha"})

    def test_restore_disables_manifest_and_requires_retest(self):
        from local_agent.backup import _disable
        new=install(self.c)
        health_enable(self.c,new["id"])
        db=sqlite3.connect(":memory:")
        source=sqlite3.connect(Path(self.tmp.name)/"agent.sqlite")
        try:
            source.backup(db)
            _disable(db)
            self.assertEqual(db.execute("SELECT enabled,tested_revision FROM mcp_manifests").fetchone(),(0,None))
        finally:
            source.close()
            db.close()
