"""Actual local SQLite and loopback HTTP audit acceptance with disposable data."""
from pathlib import Path
import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
import httpx
import uvicorn
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup,maintenance
from local_agent.engine import Engine

class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve();self.root=self.parent/"private"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root);self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
    def get(self):return self.c.get("/api/audit/journal",headers=self.h).json()
    def post(self,path,body):return self.c.post(path,headers=self.h,json=body)
    def checkpoint(self):
        v=self.get();self.assertTrue(v["valid"],v);return v["checkpoint"]
    def test_real_loopback_authenticated_http_metadata_and_event_receipt(self):
        with socket.socket() as s:s.bind(("127.0.0.1",0));port=s.getsockname()[1]
        server=uvicorn.Server(uvicorn.Config(self.app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        try:
            base=f"http://127.0.0.1:{port}"
            with httpx.Client(base_url=base,trust_env=False,timeout=5) as client:
                for _ in range(50):
                    try:
                        if client.get("/api/health").status_code==200:break
                    except httpx.HTTPError:time.sleep(.1)
                else:self.fail("Loopback server unavailable")
                self.assertEqual(client.get("/api/audit/journal").status_code,401)
                r=client.post("/api/task",headers=self.h,json={"text":"workspace create: test.txt\nSynthetic audit content"})
                self.assertEqual(r.status_code,200);tid=r.json()["id"]
                self.assertEqual(client.post(f"/api/tasks/{tid}/approve",headers=self.h,json={}).status_code,200)
                self.assertEqual(client.post("/api/tasks/"+"a"*32+"/approve",headers=self.h,json={}).status_code,404)
                report=client.get("/api/audit/journal",headers=self.h).json()
                self.assertTrue(report["valid"],report)
                rows=report["recent"]
                self.assertTrue(any(r["kind"]=="event" and r["operation"]=="task_completed" for r in rows))
                self.assertTrue(any(r["kind"]=="owner_http" and r["operation"]=="POST /api/tasks/{task_id}/approve" and r["status"]==404 for r in rows))
                data=json.dumps(report)
                for private in ("Synthetic audit content","test.txt",tid,self.app.state.engine.token):
                    self.assertNotIn(private,data)
                self.assertTrue(client.post("/api/audit/journal/verify",headers=self.h,json=report["checkpoint"]).json()["extends_checkpoint"])
        finally:
            server.should_exit=True;thread.join(15)
            self.assertFalse(thread.is_alive())
    def test_restart_exact_checkpoint_and_database_tamper_does_not_block_stop(self):
        self.post("/api/task",{"text":"note: Synthetic first"})
        prior=self.checkpoint()
        self.c=TestClient(create_app(self.root))
        self.assertTrue(self.post("/api/audit/journal/verify",prior).json()["valid"])
        self.post("/api/task",{"text":"note: Synthetic second"})
        self.assertTrue(self.post("/api/audit/journal/verify",prior).json()["valid"])
        with self.app.state.engine.tx() as db:db.execute("DELETE FROM events WHERE id=(SELECT id FROM events LIMIT 1)")
        self.assertFalse(self.get()["valid"])
        self.assertFalse(self.post("/api/audit/journal/verify",prior).json()["valid"])
        self.assertEqual(self.post("/api/stop",{}).status_code,200)
        self.assertFalse(self.get()["valid"])
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.root,self.parent/"bad.paos",passphrase="synthetic-passphrase-only")
        self.assertFalse((self.parent/"bad.paos").exists())
    def test_detached_checkpoint_detects_rollback_and_backup_roundtrip(self):
        self.post("/api/task",{"text":"note: Synthetic earlier"})
        first=self.checkpoint()
        old=self.parent/"old.paos"
        receipt=backup.create_backup(self.root,old,passphrase="synthetic-passphrase-only")
        self.post("/api/task",{"text":"note: Synthetic later"})
        later=self.checkpoint()
        restored=self.parent/"restore"
        backup.restore_backup(old,receipt["sha256"],restored,passphrase="synthetic-passphrase-only")
        app=create_app(restored);client=TestClient(app);h={"Authorization":"Bearer "+app.state.engine.token}
        self.assertTrue(client.get("/api/audit/journal",headers=h).json()["valid"])
        self.assertTrue(client.post("/api/audit/journal/verify",headers=h,json=first).json()["valid"])
        self.assertFalse(client.post("/api/audit/journal/verify",headers=h,json=later).json()["valid"])
        forged={**first,"head_tag":"f"*64}
        self.assertFalse(client.post("/api/audit/journal/verify",headers=h,json=forged).json()["valid"])
    def test_legacy_migration_and_chain_record_tamper(self):
        self.post("/api/task",{"text":"note: Synthetic baseline"})
        with self.app.state.engine.tx() as db:
            db.execute("DROP TABLE audit_journal")
            db.execute("DROP TABLE audit_journal_head")
            expected=db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        self.c=TestClient(create_app(self.root))
        report=self.get();self.assertTrue(report["valid"]);self.assertEqual(report["legacy_events"],expected)
        self.post("/api/task",{"text":"note: After migration"})
        self.assertTrue(self.get()["valid"])
        with self.app.state.engine.tx() as db:
            db.execute("UPDATE audit_journal SET status=201 WHERE seq=(SELECT MAX(seq) FROM audit_journal)")
        self.assertFalse(self.get()["valid"])

if __name__=="__main__":unittest.main()
