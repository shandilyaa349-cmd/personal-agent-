from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import tempfile
import unittest
from local_agent import maintenance as m,backup as b
from local_agent.engine import Engine
from local_agent.sessions import SessionStore
from local_agent.device_pairing import DeviceStore
from local_agent.goal_insights import GoalInsights
from local_agent.portable_review import PortableReview,RetentionReview
PHRASE="synthetic-portability-passphrase"
class ActualPortableRetention(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name).resolve();self.root=self.parent/"disposable"
        m.initialize_disposable(self.root);self.engine=Engine(self.root)
        self.age=(datetime.now(timezone.utc)-timedelta(days=45)).isoformat(timespec="seconds")
        self.recent=datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.backup=self.parent/"backup.paos"
    def export(self):
        review=PortableReview();plan=review.preview_export(self.root,self.backup,"passphrase")
        self.assertFalse(plan["executed"]);self.assertFalse(self.backup.exists())
        receipt=review.confirm_export(plan["challenge"],True,passphrase=PHRASE)
        self.assertTrue(receipt["verified"]);return receipt
    def add_memories(self):
        with self.engine.tx() as c:
            c.execute("INSERT INTO memory(id,text,created_at,enabled,revision,updated_at) VALUES(?,?,?,?,?,?)",("a"*32,self.engine.enc("Old disabled fixture"),self.age,0,2,self.age))
            c.execute("INSERT INTO memory(id,text,created_at,enabled,revision,updated_at) VALUES(?,?,?,?,?,?)",("b"*32,self.engine.enc("Old enabled fixture"),self.age,1,1,self.age))
            c.execute("INSERT INTO memory(id,text,created_at,enabled,revision,updated_at) VALUES(?,?,?,?,?,?)",("c"*32,self.engine.enc("Recent disabled fixture"),self.age,0,3,self.recent))
    def test_actual_reviewed_export_import_exclusions(self):
        self.engine.submit("remember: Synthetic reviewed preference",None)
        job=self.engine.submit("workspace create: demo.md\nSynthetic exact workspace text",None);self.engine.approve(job["id"])
        sessions=SessionStore(self.engine);sid=sessions.create("Synthetic reviewed chat")["id"]
        DeviceStore(self.engine,sessions)
        with self.engine.tx() as c:
            c.execute("INSERT INTO paired_devices(id,label,public_key,scopes,created_at,revoked) VALUES(?,?,?,?,?,0)",
                      ("f"*32,self.engine.enc("Synthetic device"),b"synthetic-device-key",json.dumps(["session.read:"+sid]),0))
        (self.root/"mail_inbox").mkdir();(self.root/"mail_inbox"/"fixture.eml").write_text("Synthetic private mail")
        receipt=self.export();raw=self.backup.read_bytes();self.assertNotIn(self.engine.token.encode(),raw)
        self.assertNotIn(b"Synthetic reviewed preference",raw)
        destination=self.parent/"fresh-import";review=PortableReview()
        p=review.preview_import(self.backup,receipt["sha256"],destination,"passphrase",passphrase=PHRASE)
        self.assertFalse(p["executed"]);self.assertFalse(destination.exists());self.assertGreaterEqual(p["registered_files"],1)
        r=review.confirm_import(p["challenge"],True,passphrase=PHRASE)
        self.assertTrue(r["verified"]);self.assertTrue(r["stopped"])
        fresh=Engine(destination);self.assertNotEqual(fresh.token,self.engine.token);self.assertTrue(fresh.stopped())
        self.assertEqual(fresh.dashboard()["memory"][0]["text"],"Synthetic reviewed preference")
        self.assertEqual((destination/"workspace"/"demo.md").read_text(),"Synthetic exact workspace text")
        self.assertEqual(SessionStore(fresh).get(sid)["title"],"Synthetic reviewed chat")
        self.assertFalse((destination/"mail_inbox").exists());self.assertFalse((destination/"credential_vault").exists())
        with fresh.tx() as c:self.assertNotIn("paired_devices",m._table_names(c))
        with self.assertRaises(b.BackupError):review.confirm_import(p["challenge"],True,passphrase=PHRASE)
    def test_export_stale_and_import_digest_destination_denied(self):
        self.add_memories()
        review=PortableReview();p=review.preview_export(self.root,self.backup,"passphrase")
        with self.engine.tx() as c:c.execute("UPDATE memory SET revision=revision+1 WHERE id=?",("a"*32,))
        with self.assertRaises(b.BackupError):review.confirm_export(p["challenge"],True,passphrase=PHRASE)
        self.assertFalse(self.backup.exists())
        receipt=self.export();target=self.parent/"import";review=PortableReview()
        with self.assertRaises(b.BackupError):review.preview_import(self.backup,"0"*64,target,"passphrase",passphrase=PHRASE)
        self.assertFalse(target.exists())
        p=review.preview_import(self.backup,receipt["sha256"],target,"passphrase",passphrase=PHRASE)
        target.mkdir();(target/"keep.txt").write_bytes(b"preserve")
        with self.assertRaises(b.BackupError):review.confirm_import(p["challenge"],True,passphrase=PHRASE)
        self.assertEqual((target/"keep.txt").read_bytes(),b"preserve")
    def test_actual_disabled_memory_preview_apply_restore(self):
        self.add_memories();receipt=self.export();review=RetentionReview()
        with self.assertRaises(b.BackupError):review.preview(self.root,"disabled_memory",30,False)
        p=review.preview(self.root,"disabled_memory",30,True)
        self.assertFalse(p["executed"]);self.assertEqual(p["eligible_count"],1)
        self.assertEqual(p["records"][0]["id"],"a"*32);self.assertEqual(p["records"][0]["revision"],2)
        self.assertNotIn("Old disabled fixture",json.dumps(p))
        with self.engine.tx() as c:self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],3)
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],False)
        r=review.apply(p["challenge"],True);self.assertEqual(r["deleted"],1);self.assertTrue(r["stopped"])
        with self.engine.tx() as c:self.assertEqual({row[0] for row in c.execute("SELECT id FROM memory")},{"b"*32,"c"*32})
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True)
        destination=self.parent/"retained-backup";port=PortableReview()
        q=port.preview_import(self.backup,receipt["sha256"],destination,"passphrase",passphrase=PHRASE)
        port.confirm_import(q["challenge"],True,passphrase=PHRASE)
        fresh=Engine(destination)
        with fresh.tx() as c:self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],3)
    def test_actual_notification_scope_and_ordinary_root_readonly(self):
        self.add_memories();GoalInsights(self.engine)
        with self.engine.tx() as c:
            for ident,stamp,dismissed in (("d"*32,self.age,1),("e"*32,self.age,0),("f"*32,self.recent,1),("1"*32,self.age,1)):
                c.execute("INSERT INTO local_suggestions VALUES(?,?,?,?,?,?,?)",(ident,"watch","source",ident,self.engine.enc("Synthetic notice"),stamp,dismissed))
            c.execute("INSERT INTO notification_state(suggestion_id,browser_status) VALUES(?,?)",("d"*32,"shown"))
            c.execute("INSERT INTO notification_state(suggestion_id,browser_status) VALUES(?,?)",("1"*32,"claimed"))
        self.export();review=RetentionReview()
        p=review.preview(self.root,"dismissed_notifications",30,True)
        self.assertEqual([r["id"] for r in p["records"]],["d"*32])
        result=review.apply(p["challenge"],True);self.assertEqual(result["deleted"],1)
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],3)
            self.assertEqual({r[0] for r in c.execute("SELECT id FROM local_suggestions")},{"e"*32,"f"*32,"1"*32})
            self.assertEqual({r[0] for r in c.execute("SELECT suggestion_id FROM notification_state")},{"1"*32})
        ordinary=self.parent/"ordinary";ordinary.mkdir()
        with m.runtime_guard(ordinary):
            engine=Engine(ordinary)
            with engine.tx() as c:c.execute("INSERT INTO memory(id,text,created_at,enabled,revision,updated_at) VALUES(?,?,?,?,?,?)",("2"*32,engine.enc("Synthetic ordinary"),self.age,0,1,self.age))
            with self.assertRaises(m.MaintenanceError):RetentionReview().preview(ordinary,"disabled_memory",30,True)
        p=RetentionReview().preview(ordinary,"disabled_memory",30,True)
        self.assertEqual(p["eligible_count"],1);self.assertFalse(p["apply_available"]);self.assertIsNone(p["challenge"])
        with engine.tx() as c:self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],1)
    def test_retention_stale_backup_revision_and_expiry(self):
        self.add_memories();self.export();review=RetentionReview();p=review.preview(self.root,"disabled_memory",30,True)
        with self.engine.tx() as c:c.execute("UPDATE memory SET revision=revision+1 WHERE id=?",("a"*32,))
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True)
        with self.engine.tx() as c:self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],3)
        self.backup=self.parent/"fresh.paos";self.export();clock=[datetime.now(timezone.utc).timestamp()]
        review=RetentionReview(lambda:clock[0]);p=review.preview(self.root,"disabled_memory",30,True)
        clock[0]+=301
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True)
        with self.engine.tx() as c:self.assertEqual(c.execute("SELECT count(*) FROM memory").fetchone()[0],3)
