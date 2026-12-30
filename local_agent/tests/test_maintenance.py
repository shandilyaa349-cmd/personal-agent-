from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error

from local_agent.engine import Engine
from local_agent.sessions import SessionStore
from local_agent.device_pairing import DeviceStore
from local_agent import maintenance as m
from local_agent import backup as bk
from local_agent.credential_vault import CredentialVault, VaultError


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve()
        self.root=self.parent/"disposable"
        self.identity=m.initialize_disposable(self.root)["root_id"]
        self.engine=Engine(self.root)

    def _backup(self):
        import uuid
        return bk.create_backup(self.root,self.parent/("backup-"+uuid.uuid4().hex+".paos"),passphrase="synthetic-passphrase-only")

    def _workspace(self):
        task=self.engine.submit("workspace create: report.md\nSynthetic fixture notes",None)
        result=self.engine.approve(task["id"])
        self.assertEqual(result["status"],"completed")

    def _grant(self):
        vault=CredentialVault(self.root)
        if vault.available():
            token=vault.request_approval("github","example/demo",["github.read"])["approval"]
            grant=vault.approve(token,"github","example/demo",["github.read"],"synthetic-local-token")
            return grant["grant_id"]
        # Linux has no production DPAPI provider; synthetic vault file fixture
        # checks scoped deletion without claiming a live connector grant.
        folder=self.root/"credential_vault";folder.mkdir()
        (folder/"grants.json").write_text("synthetic fixture")
        return None

    def test_export_verified_registered_text_excludes_credentials(self):
        self._workspace()
        self._grant()
        (self.root/"mail_inbox").mkdir()
        (self.root/"mail_inbox"/"fixture.eml").write_text("synthetic private email")
        (self.root/"workspace"/"unregistered.md").write_text("not registered")
        dest=self.parent/"export.json"
        evidence=m.export_workspace(self.root,dest)
        value=json.loads(dest.read_text())
        self.assertEqual(evidence["files"],1)
        self.assertEqual([f["path"] for f in value["files"]],["report.md"])
        self.assertNotIn(self.engine.token,dest.read_text())
        self.assertNotIn("synthetic-local-token",dest.read_text())
        self.assertNotIn("synthetic private email",dest.read_text())
        self.assertNotIn("not registered",dest.read_text())
        with self.assertRaises(m.MaintenanceError):
            m.export_workspace(self.root,dest)

    def test_exact_reset_replay_and_fresh_stopped_runtime(self):
        self._workspace()
        grant=self._grant()
        old_vault=CredentialVault(self.root)
        pending=(old_vault.request_approval("github","example/demo",["github.read"])["approval"] if old_vault.available() else None)
        self.engine.submit("remember: Synthetic preference",None)
        reminder=self.engine.submit("remind me in 10 minutes: Synthetic reminder",None)
        old=self.engine.token
        sessions=SessionStore(self.engine); DeviceStore(self.engine,sessions)
        with self.engine.tx() as c:
            c.execute("INSERT INTO paired_devices(id,label,public_key,scopes,created_at,revoked) VALUES (?,?,?,?,?,0)",
                      ("f"*32,b"synthetic",b"synthetic",json.dumps(["status.read"]),0))
        self._backup()
        preview=m.preview_reset(self.root)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,"0"*32,preview["challenge"])
        self.assertFalse(self.engine.stopped())
        receipt=m.confirm_reset(self.root,self.identity,preview["challenge"])
        self.assertEqual(receipt["state"],"complete")
        self.assertTrue(receipt["local_grants_removed"])
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,preview["challenge"])
        # Actual fresh official runtime guard and persistent engine key/token.
        with m.runtime_guard(self.root):
            fresh=Engine(self.root)
            self.assertTrue(fresh.stopped())
            self.assertNotEqual(fresh.token,old)
            self.assertEqual(fresh.dashboard()["memory"],[])
            with fresh.tx() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM tasks WHERE id=?",(reminder["id"],)).fetchone()[0],0)
            DeviceStore(fresh,SessionStore(fresh))
            with fresh.tx() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM paired_devices").fetchone()[0],0)
            if grant is not None:
                self.assertEqual(CredentialVault(self.root).metadata()["grants"],[])
                with self.assertRaises(VaultError):
                    old_vault.approve(pending,"github","example/demo",["github.read"],"synthetic-token")
        with m.runtime_guard(self.root):
            self.assertTrue(Engine(self.root).stopped())

    def test_hardlink_reset_and_tampered_export_refused(self):
        self._workspace()
        (self.root/"workspace"/"report.md").write_text("tampered data")
        target=self.parent/"tampered-export.json"
        with self.assertRaises(RuntimeError):
            m.export_workspace(self.root,target)
        self.assertFalse(target.exists())
        outside=self.parent/"outside.txt"
        outside.write_text("must remain")
        os.link(outside,self.root/"notes"/"linked.txt")
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(self.root)
        self.assertEqual(outside.read_text(),"must remain")

    def test_active_runtime_and_unknown_directory_refused(self):
        with m.runtime_guard(self.root):
            with self.assertRaises(m.MaintenanceError):
                m.preview_reset(self.root)
            with self.assertRaises(m.MaintenanceError):
                m.export_workspace(self.root,self.parent/"busy.json")
        outside=self.root/"unrecognized.txt"
        outside.write_text("keep")
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(self.root)
        self.assertEqual(outside.read_text(),"keep")

    def test_reset_expiry_and_ordinary_root_refused(self):
        self._backup()
        challenge=m.preview_reset(self.root,clock=lambda:100)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,challenge["challenge"],clock=lambda:500)
        ordinary=self.parent/"ordinary"
        with m.runtime_guard(ordinary):
            Engine(ordinary)
        with self.assertRaises(m.MaintenanceError):
            m.initialize_disposable(ordinary)
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(ordinary)

    def test_interrupted_reset_blocks_runtime_and_exact_recovery(self):
        self._workspace()
        self._backup()
        preview=m.preview_reset(self.root)
        original=m._remove
        count=[0]
        def crash(path):
            count[0]+=1
            if count[0]==2:
                raise OSError("Synthetic interruption")
            return original(path)
        with patch.object(m,"_remove",side_effect=crash):
            with self.assertRaises(OSError):
                m.confirm_reset(self.root,self.identity,preview["challenge"])
        status=m.recovery_status(self.root)
        self.assertFalse(status["busy"])
        journal=status["journal"]
        self.assertEqual(journal["state"],"in_progress")
        with self.assertRaises(m.MaintenanceError):
            with m.runtime_guard(self.root): pass
        with self.assertRaises(m.MaintenanceError):
            m.recover_reset(self.root,self.identity,"0"*32)
        result=m.recover_reset(self.root,self.identity,journal["id"])
        self.assertEqual(result["state"],"complete")
        with self.assertRaises(m.MaintenanceError):
            m.recover_reset(self.root,self.identity,journal["id"])
        with m.runtime_guard(self.root):
            self.assertTrue(Engine(self.root).stopped())

    def test_recorded_in_flight_work_refuses_and_preserves_data(self):
        task=self.engine.submit("research: https://example.org",None)
        with self.engine.tx() as c:
            c.execute("UPDATE tasks SET status='running' WHERE id=?",(task["id"],))
        self._backup()
        preview=m.preview_reset(self.root)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,preview["challenge"])
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT status FROM tasks WHERE id=?",(task["id"],)).fetchone()[0],"running")
        self.assertTrue((self.root/"access.token").exists())
        self.assertFalse(self.engine.stopped())


    def test_specialist_persisted_running_lease_refused(self):
        with self.engine.tx() as c:
            c.execute("CREATE TABLE specialist_jobs(id TEXT PRIMARY KEY, enabled INTEGER, next_due REAL)")
            c.execute("INSERT INTO specialist_jobs VALUES ('synthetic-job',1,100)")
            c.execute("CREATE TABLE specialist_runs(id TEXT PRIMARY KEY,job_id TEXT NOT NULL,occurrence INTEGER NOT NULL,state TEXT NOT NULL,scheduled_at REAL NOT NULL,lease_until REAL,lease_token TEXT,result BLOB,finished_at REAL,UNIQUE(job_id,occurrence))")
            c.execute("INSERT INTO specialist_runs VALUES ('synthetic','synthetic-job',1,'running',100,200,'fixture',NULL,NULL)")
        self._backup()
        preview=m.preview_reset(self.root)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,preview["challenge"])
        self.assertTrue((self.root/"access.token").exists())
        self.assertFalse(self.engine.stopped())
        with self.engine.tx() as c:
            c.execute("UPDATE specialist_runs SET state='completed',lease_until=NULL,lease_token=NULL")
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,preview["challenge"])
        self._backup()
        preview=m.preview_reset(self.root)
        result=m.confirm_reset(self.root,self.identity,preview["challenge"])
        self.assertEqual(result["state"],"complete")
        with Engine(self.root).tx() as c:
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='specialist_jobs'").fetchone())

    def test_actual_server_termination_reset_and_restart(self):
        # Own loopback process only, no external communication.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            port=sock.getsockname()[1]
        base=f"http://127.0.0.1:{port}"
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        def request(path, token=None):
            req=urllib.request.Request(base+path, headers={"Authorization":"Bearer "+token} if token else {})
            try:
                with opener.open(req,timeout=2) as response:
                    return response.status,json.loads(response.read())
            except urllib.error.HTTPError as error:
                return error.code,None
        def start():
            code="import sys,os;sys.path.insert(0,os.getcwd());from local_agent.__main__ import main;sys.argv=['local_agent','--data-dir',sys.argv[1],'--port',sys.argv[2]];main()"
            env={k:v for k,v in os.environ.items() if not k.startswith("PERSONAL_AGENT_")}
            proc=subprocess.Popen([sys.executable,"-c",code,str(self.root),str(port)],
                                  cwd=Path(__file__).resolve().parents[2],env=env,
                                  stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            self.addCleanup(lambda: kill(proc))
            for _ in range(70):
                if proc.poll() is not None:
                    self.fail("Owned local server exited before readiness")
                try:
                    status, health=request("/api/health")
                    if status==200: return proc,health
                except OSError:
                    pass
                time.sleep(.2)
            self.fail("Owned local server did not start")
        def kill(proc):
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=8)
        first,health=start()
        self.assertFalse(health["stopped"])
        old=self.engine.token
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(self.root)
        # Termination deliberately tests OS crash-release of lock.
        kill(first)
        self._backup()
        challenge=m.preview_reset(self.root)
        m.confirm_reset(self.root,self.identity,challenge["challenge"])
        second,health=start()
        self.assertTrue(health["stopped"])
        new=(self.root/"access.token").read_text()
        self.assertNotEqual(old,new)
        self.assertEqual(request("/api/dashboard",old)[0],401)
        self.assertEqual(request("/api/dashboard",new)[0],200)
        kill(second)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.identity,challenge["challenge"])
