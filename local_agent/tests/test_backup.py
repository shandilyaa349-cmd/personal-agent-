import base64
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from local_agent import backup as b, maintenance as m
from local_agent.credential_vault import CredentialVault
from local_agent.device_pairing import DeviceStore
from local_agent.engine import Engine
from local_agent.sessions import SessionStore
from local_agent.autonomous import AutonomousRuns

PHRASE="synthetic-passphrase-only"


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name).resolve()
        self.root=self.parent/"disposable"
        self.root_id=m.initialize_disposable(self.root)["root_id"]
        self.engine=Engine(self.root)
        self.backup=self.parent/"backup.paos"

    def _sample(self):
        self.engine.submit("remember: Synthetic preference",None)
        self.engine.submit("note: Synthetic note",None)
        self.engine.submit("document: Fixture\nSynthetic document body",None)
        job=self.engine.submit("workspace create: demo.md\nSynthetic checklist",None)
        self.engine.approve(job["id"])
        self.sessions=SessionStore(self.engine)
        self.sid=self.sessions.create("Synthetic chat")["id"]
        DeviceStore(self.engine,self.sessions)
        with self.engine.tx() as c:
            c.execute("INSERT INTO paired_devices(id,label,public_key,scopes,created_at,revoked) VALUES (?,?,?,?,?,0)",
                      ("f"*32,self.engine.enc("Synthetic device"),b"synthetic-device-public-key",json.dumps(["session.read:"+self.sid]),0))
        (self.root/"mail_inbox").mkdir()
        (self.root/"mail_inbox"/"fixture.eml").write_text("Synthetic private email")
        vault=CredentialVault(self.root)
        if vault.available():
            token=vault.request_approval("github","example/demo",["github.read"])["approval"]
            vault.approve(token,"github","example/demo",["github.read"],"synthetic-private-connector-token")

    def create(self,destination=None,phrase=PHRASE):
        return b.create_backup(self.root,destination or self.backup,passphrase=phrase)

    def test_passphrase_backup_restore_excludes_auth_and_stops(self):
        self._sample()
        old_token=self.engine.token
        restore=self.parent/"restore"
        receipt=self.create()
        raw=self.backup.read_bytes()
        self.assertTrue(receipt["verified"])
        self.assertNotIn(old_token.encode(),raw)
        self.assertNotIn(b"Synthetic preference",raw)
        self.assertNotIn(self.engine.key_material,raw)
        payload=json.loads(b._open(raw,PHRASE))
        database=base64.b64decode(payload["database"])
        self.assertNotIn(b"synthetic-device-public-key",database)
        self.assertNotIn(old_token.encode(),database)
        self.assertNotIn(b"synthetic-private-connector-token",raw)
        self.assertEqual(base64.b64decode(payload["memory_key"]),self.engine.key_material)
        self.assertNotIn("mail_inbox",payload["files"])
        with self.assertRaises(m.MaintenanceError):
            b.restore_backup(self.backup,receipt["sha256"],restore,passphrase="incorrect-passphrase")
        self.assertFalse(restore.exists())
        with self.assertRaises(m.MaintenanceError):
            b.restore_backup(self.backup,"0"*64,restore,passphrase=PHRASE)
        self.assertFalse(restore.exists())
        result=b.restore_backup(self.backup,receipt["sha256"],restore,passphrase=PHRASE)
        self.assertTrue(result["stopped"])
        with m.runtime_guard(restore):
            fresh=Engine(restore)
            self.assertNotEqual(fresh.token,old_token)
            self.assertTrue(fresh.stopped())
            self.assertEqual(fresh.dashboard()["memory"][0]["text"],"Synthetic preference")
            self.assertEqual((restore/"workspace"/"demo.md").read_text(),"Synthetic checklist")
            self.assertEqual(SessionStore(fresh).get(self.sid)["title"],"Synthetic chat")
            DeviceStore(fresh,SessionStore(fresh))
            with fresh.tx() as c:
                self.assertEqual(c.execute("SELECT count(*) FROM paired_devices").fetchone()[0],0)
            self.assertFalse((restore/"credential_vault").exists())
            self.assertFalse((restore/"mail_inbox").exists())
        with self.assertRaises(m.MaintenanceError):
            b.restore_backup(self.backup,receipt["sha256"],restore,passphrase=PHRASE)

    def test_autonomous_restore_cancels_pending_exact_plans(self):
        runs=AutonomousRuns(self.engine)
        steps=[{"id":"a","tool":"create_note","args":{"text":"Never execute after restore"},"depends_on":[]}]
        awaiting=runs.create("Needs approval",steps)
        approved=runs.create("Already approved",steps)
        runs.approve(approved["id"],approved["plan_hash"])
        receipt=self.create()
        result=self.parent/"autonomous-restore"
        b.restore_backup(self.backup,receipt["sha256"],result,passphrase=PHRASE)
        fresh=Engine(result);self.assertTrue(fresh.stopped())
        restored=AutonomousRuns(fresh)
        for rid in (awaiting["id"],approved["id"]):
            row=restored.get(rid)
            self.assertEqual(row["state"],"cancelled")
            self.assertEqual(row["steps"][0]["state"],"cancelled")
        self.assertEqual(list((result/"notes").glob("*.txt")),[])
        with fresh.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM autonomous_steps WHERE lease_token IS NOT NULL OR lease_until IS NOT NULL").fetchone()[0],0)

    def test_registered_coding_backup_restore_exact_git(self):
        from fastapi.testclient import TestClient
        from local_agent.app import create_app
        from local_agent.coding_workbench import _git_executable
        try:_git_executable()
        except OSError:self.skipTest("Trusted local Git unavailable")
        app=create_app(self.root);h={"Authorization":"Bearer "+app.state.engine.token}
        c=TestClient(app)
        payload={"action":"scaffold","spec":{"operation":"multiply","left":3,"right":7}}
        preview=c.post("/api/coding-workbench/preview",json=payload,headers=h)
        self.assertEqual(preview.status_code,200,preview.text)
        approved=c.post("/api/coding-workbench/approve",json={"approval_token":preview.json()["approval_token"]},headers=h)
        self.assertEqual(approved.status_code,200,approved.text)
        before=approved.json()
        ident=c.get("/api/coding-workbench/workspaces",headers=h).json()["workspaces"][0]["id"]
        before=c.get("/api/coding-workbench/workspaces/"+ident,headers=h).json()
        receipt=self.create();destination=self.parent/"coding-restore"
        b.restore_backup(self.backup,receipt["sha256"],destination,passphrase=PHRASE)
        restored=create_app(destination);rh={"Authorization":"Bearer "+restored.state.engine.token};rc=TestClient(restored)
        self.assertTrue(restored.state.engine.stopped())
        rc.post("/api/resume",headers=rh).raise_for_status()
        actual=rc.get("/api/coding-workbench/workspaces/"+ident,headers=rh)
        self.assertEqual(actual.status_code,200,actual.text)
        self.assertEqual(actual.json()["commit_sha"],before["commit_sha"])
        self.assertEqual(actual.json()["files"],before["files"])
        self.assertNotEqual(restored.state.engine.token,app.state.engine.token)

    def test_full_reset_requires_fresh_intact_backup(self):
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(self.root)
        self.create()
        preview=m.preview_reset(self.root)
        self.engine.submit("remember: Changed after backup",None)
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.root_id,preview["challenge"])
        newer=self.parent/"newer.paos"
        receipt=self.create(newer)
        preview=m.preview_reset(self.root)
        raw=newer.read_bytes();newer.write_bytes(raw+b"x")
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.root_id,preview["challenge"])
        newer.write_bytes(raw)
        done=m.confirm_reset(self.root,self.root_id,preview["challenge"])
        self.assertEqual(done["backup_sha256"],receipt["sha256"])
        self.assertTrue(Engine(self.root).stopped())
        with self.assertRaises(m.MaintenanceError):
            m.confirm_reset(self.root,self.root_id,preview["challenge"])

    def test_selective_memory_then_conversations_keeps_unrelated_data(self):
        self._sample()
        self.create()
        preview=b.preview_selective(self.root,"memory")
        for root_id,scope in (("0"*32,"memory"),(self.root_id,"conversations")):
            with self.assertRaises(m.MaintenanceError):
                b.confirm_selective(self.root,root_id,scope,preview["challenge"])
        result=b.confirm_selective(self.root,self.root_id,"memory",preview["challenge"])
        self.assertTrue(result["history_retained"])
        self.assertEqual(self.engine.dashboard()["memory"],[])
        self.assertTrue(self.engine.stopped())
        self.assertEqual(self.sessions.get(self.sid)["title"],"Synthetic chat")
        self.assertTrue((self.root/"workspace"/"demo.md").is_file())
        with self.assertRaises(m.MaintenanceError):
            b.confirm_selective(self.root,self.root_id,"memory",preview["challenge"])
        self.engine.set_stop(False)
        self.engine.submit("remember: New synthetic preference",None)
        self.create(self.parent/"selective.paos")
        preview=b.preview_selective(self.root,"conversations")
        b.confirm_selective(self.root,self.root_id,"conversations",preview["challenge"])
        self.assertEqual(self.engine.dashboard()["memory"][0]["text"],"New synthetic preference")
        self.assertTrue((self.root/"workspace"/"demo.md").is_file())
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM chat_sessions").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT revoked FROM paired_devices WHERE id=?",("f"*32,)).fetchone()[0],1)

    def test_exact_owner_token_copy_refuses_backup(self):
        (self.root/"notes"/("a"*32+".txt")).write_text(self.engine.token)
        with self.assertRaises(m.MaintenanceError):
            self.create()
        self.assertFalse(self.backup.exists())

    def test_busy_and_unmanaged_fail_closed(self):
        with m.runtime_guard(self.root):
            with self.assertRaises(m.MaintenanceError):
                self.create()
        ordinary=self.parent/"ordinary";ordinary.mkdir()
        with self.assertRaises(m.MaintenanceError):
            b.create_backup(ordinary,self.backup,passphrase=PHRASE)
        with m.runtime_guard(ordinary):
            Engine(ordinary)
        receipt=b.create_backup(ordinary,self.backup,passphrase=PHRASE)
        self.assertTrue(receipt["verified"])
        with self.assertRaises(m.MaintenanceError):
            m.preview_reset(ordinary)
        with self.assertRaises(m.MaintenanceError):
            b.preview_selective(ordinary,"memory")

    def test_interrupted_restore_blocks_runtime_until_explicit_discard(self):
        self._sample()
        receipt=self.create()
        target=self.parent/"interrupted"
        original=b._new_file
        count=[0]
        def crash(path,data):
            count[0]+=1
            if count[0]==2:
                raise OSError("Synthetic failure")
            return original(path,data)
        with patch.object(b,"_new_file",side_effect=crash):
            with self.assertRaises(OSError):
                b.restore_backup(self.backup,receipt["sha256"],target,passphrase=PHRASE)
        state=m.recovery_status(target)
        self.assertEqual(state["journal"]["state"],"in_progress")
        with self.assertRaises(m.MaintenanceError):
            with m.runtime_guard(target):pass
        m.recover_reset(target,state["root_id"],state["journal"]["id"])
        self.assertTrue(Engine(target).stopped())
        self.assertTrue(self.backup.exists())

    def test_integrated_project_revision_lineage_and_phone_exclusion(self):
        self._sample()
        # Generated revision path is registered by the integrated revision
        # service, not passed through user-command safe_text.
        from local_agent.workspace_files import create_file
        rel="revisions/abcdefghijklmnop/v0002-abcdefghijkl.md"
        info=create_file(self.root/"workspace",rel,"Second synthetic revision")
        with self.engine.tx() as c:
            c.execute("INSERT INTO workspace_files VALUES (?,?,?,?,?)",(rel,"synthetic-revision-task",info["size"],info["digest"],"fixture"))
            c.execute("CREATE TABLE projects(id TEXT PRIMARY KEY,title BLOB NOT NULL,description BLOB NOT NULL,created_at TEXT NOT NULL)")
            c.execute("INSERT INTO projects VALUES ('fixture-project',?,?,?)",(self.engine.enc("Project fixture"),self.engine.enc("Project description"),"fixture"))
            c.execute("CREATE TABLE project_sessions(project_id TEXT NOT NULL,session_id TEXT PRIMARY KEY,linked_at TEXT NOT NULL)")
            c.execute("INSERT INTO project_sessions VALUES ('fixture-project',?,'fixture')",(self.sid,))
            c.execute("CREATE TABLE project_memories(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,text BLOB NOT NULL,source TEXT NOT NULL,session_id TEXT,message_id TEXT,created_at TEXT NOT NULL,UNIQUE(project_id,message_id))")
            c.execute("INSERT INTO project_memories VALUES ('fixture-memory','fixture-project',?,'session',?,'fixture-message','fixture')",(self.engine.enc("Project memory"),self.sid))
            c.execute("CREATE TABLE project_templates(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,title BLOB NOT NULL,steps BLOB NOT NULL,revision INTEGER NOT NULL,enabled INTEGER NOT NULL,updated_at TEXT NOT NULL)")
            c.execute("CREATE TABLE project_template_runs(task_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,template_id TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL)")
            c.execute("CREATE TABLE workspace_revisions(root_path TEXT,revision INTEGER,file_path TEXT,created_at TEXT,restored_from INTEGER)")
            c.execute("INSERT INTO workspace_revisions VALUES ('demo.md',1,'demo.md','fixture',NULL)")
            c.execute("INSERT INTO workspace_revisions VALUES ('demo.md',2,'revisions/abcdefghijklmnop/v0002-abcdefghijkl.md','fixture',NULL)")
            c.execute("CREATE TABLE phone_devices(id TEXT PRIMARY KEY,label BLOB NOT NULL,public_key BLOB NOT NULL,scopes TEXT NOT NULL,certificate_sha256 TEXT NOT NULL,created_at INTEGER NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)")
            c.execute("INSERT INTO phone_devices VALUES ('fixture-phone',?,?,?,'synthetic-cert-pin',0,0)",(self.engine.enc("Phone fixture"),b"synthetic-phone-auth-material",json.dumps(["session.read:"+self.sid])))
            c.execute("CREATE TABLE phone_offers(id TEXT PRIMARY KEY,proof TEXT)")
            c.execute("INSERT INTO phone_offers VALUES ('fixture','synthetic-offer-secret')")
            c.execute("CREATE TABLE phone_challenges(id TEXT PRIMARY KEY,proof TEXT)")
            c.execute("INSERT INTO phone_challenges VALUES ('fixture','synthetic-challenge-secret')")
            c.execute("CREATE TRIGGER phone_stop AFTER UPDATE ON settings WHEN NEW.key='stopped' AND NEW.value=1 BEGIN DELETE FROM phone_offers; DELETE FROM phone_challenges; END")
        receipt=self.create()
        raw=self.backup.read_bytes()
        database=base64.b64decode(json.loads(b._open(raw,PHRASE))["database"])
        for secret in (b"synthetic-phone-auth-material",b"synthetic-cert-pin",b"synthetic-offer-secret",b"synthetic-challenge-secret"):
            self.assertNotIn(secret,database)
        restored=self.parent/"project-restore"
        b.restore_backup(self.backup,receipt["sha256"],restored,passphrase=PHRASE)
        fresh=Engine(restored)
        with fresh.tx() as c:
            self.assertEqual(fresh.dec(c.execute("SELECT title FROM projects").fetchone()[0]),"Project fixture")
            self.assertEqual(fresh.dec(c.execute("SELECT text FROM project_memories").fetchone()[0]),"Project memory")
            self.assertEqual(c.execute("SELECT count(*) FROM workspace_revisions").fetchone()[0],2)
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='phone_devices'").fetchone())
        self.assertEqual((restored/"workspace/revisions/abcdefghijklmnop/v0002-abcdefghijkl.md").read_text(),"Second synthetic revision")
        request=b.preview_selective(self.root,"conversations")
        b.confirm_selective(self.root,self.root_id,"conversations",request["challenge"])
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM project_sessions").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT session_id FROM project_memories").fetchone()[0],None)
            self.assertEqual(c.execute("SELECT revoked FROM phone_devices").fetchone()[0],1)
        self.create(self.parent/"after-selective.paos")
        req=b.preview_selective(self.root,"memory")
        b.confirm_selective(self.root,self.root_id,"memory",req["challenge"])
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM project_memories").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT count(*) FROM projects").fetchone()[0],1)

    @unittest.skipUnless(os.name=="nt","Actual Windows DPAPI")
    def test_native_dpapi_backup_restore(self):
        self.engine.submit("remember: DPAPI fixture",None)
        receipt=self.create(phrase=None)
        target=self.parent/"dpapi-restored"
        b.restore_backup(self.backup,receipt["sha256"],target)
        fresh=Engine(target)
        self.assertTrue(fresh.stopped())
        self.assertNotEqual(fresh.token,self.engine.token)
        self.assertEqual(fresh.dashboard()["memory"][0]["text"],"DPAPI fixture")
