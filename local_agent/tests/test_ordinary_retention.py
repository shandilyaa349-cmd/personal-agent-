"""Acceptance only in isolated, ordinary registered test roots (never owner data)."""
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from local_agent import maintenance as m,backup as b,audit_journal as audit
from local_agent.engine import Engine
from local_agent.goal_insights import GoalInsights
from local_agent.portable_review import RetentionReview

PHRASE="synthetic-ordinary-root-backup"

class OrdinaryRetention(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name).resolve();self.root=self.parent/"ordinary"
        with m.runtime_guard(self.root):self.e=Engine(self.root)
        self.ident=m._marker(self.root)[2]["id"]
        self.assertFalse(m._marker(self.root)[2]["disposable"])
        self.age=(datetime.now(timezone.utc)-timedelta(days=50)).isoformat(timespec="seconds")
        self.recent=datetime.now(timezone.utc).isoformat(timespec="seconds")
        with self.e.tx() as c:
            for ident,enabled,stamp in (("a"*32,0,self.age),("b"*32,1,self.age),("c"*32,0,self.recent)):
                c.execute("INSERT INTO memory(id,text,created_at,enabled,revision,updated_at) VALUES(?,?,?,?,?,?)",(ident,self.e.enc("Synthetic retention fixture "+ident[:1]),self.age,enabled,1,stamp))
        job=self.e.submit("workspace create: ordinary.md\nSynthetic registered document",None);self.e.approve(job["id"])
        (self.root/"mail_inbox").mkdir();(self.root/"mail_inbox"/"fixture.eml").write_text("Synthetic private mail fixture")
        (self.root/"credential_vault").mkdir();(self.root/"credential_vault"/"sentinel.bin").write_bytes(b"synthetic unrelated vault fixture")
        self.backup=self.parent/"backup.paos"
    def backup_now(self):
        return b.create_backup(self.root,self.backup,passphrase=PHRASE)
    def prepare(self,review):
        return review.preview(self.root,"disabled_memory",30,True,ordinary_root_id=self.ident,backup_passphrase=PHRASE)
    def ids(self):
        with self.e.tx() as c:return {row[0] for row in c.execute("SELECT id FROM memory")}
    def test_actual_ordinary_root_reviewed_delete_receipt_and_recovery(self):
        self.e.set_stop(True);backup=self.backup_now();review=RetentionReview()
        preview_only=review.preview(self.root,"disabled_memory",30,True)
        self.assertFalse(preview_only["apply_available"]);self.assertIsNone(preview_only["challenge"])
        p=self.prepare(review);self.assertTrue(p["ordinary_root_authorized"]);self.assertTrue(p["backup_recovery_verified"])
        self.assertEqual([r["id"] for r in p["records"]],["a"*32]);self.assertNotIn("Synthetic retention fixture",json.dumps(p))
        old={name:(self.root/name).read_bytes() for name in ("access.token","memory.key","mail_inbox/fixture.eml","credential_vault/sentinel.bin","workspace/ordinary.md")}
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],False,backup_passphrase=PHRASE)
        result=review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        self.assertEqual(result["deleted"],1);self.assertTrue(result["verified"]);self.assertTrue(result["backup_recovery_verified"])
        self.assertEqual(self.ids(),{"b"*32,"c"*32})
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        for name,data in old.items():self.assertEqual((self.root/name).read_bytes(),data)
        # Actual restart and receipt readback under the official runtime guard.
        with m.runtime_guard(self.root):
            fresh=Engine(self.root);self.assertTrue(fresh.stopped())
            event=next(x for x in fresh.dashboard()["events"] if x["id"]==result["receipt_id"])
            self.assertEqual(event["kind"],"retention_completed");self.assertEqual(json.loads(event["message"]),result)
            with fresh.tx() as c:
                audit.validate(c,fresh.key_material)
                self.assertEqual(c.execute("SELECT count(*) FROM events WHERE kind='retention_completed'").fetchone()[0],1)
                self.assertNotIn(b"Synthetic retention fixture",c.execute("SELECT message FROM events WHERE id=?",(result["receipt_id"],)).fetchone()[0])
        restored=self.parent/"restored-before-delete"
        r=b.restore_backup(self.backup,backup["sha256"],restored,passphrase=PHRASE);self.assertTrue(r["stopped"])
        e2=Engine(restored)
        with e2.tx() as c:self.assertEqual({row[0] for row in c.execute("SELECT id FROM memory")},{"a"*32,"b"*32,"c"*32})
        self.assertFalse((restored/"mail_inbox").exists());self.assertFalse((restored/"credential_vault").exists());self.assertNotEqual(e2.token,self.e.token)
    def test_requires_exact_root_stop_busy_fresh_authenticated_backup(self):
        review=RetentionReview()
        with self.assertRaises(b.BackupError):review.preview(self.root,"disabled_memory",30,True,ordinary_root_id="0"*32,backup_passphrase=PHRASE)
        with self.assertRaises(b.BackupError):self.prepare(review)
        self.e.set_stop(True)
        with self.assertRaises((b.BackupError,m.MaintenanceError)):self.prepare(review)
        self.backup_now()
        with m.runtime_guard(self.root):
            with self.assertRaises(m.MaintenanceError):self.prepare(review)
        with self.assertRaises(b.BackupError):review.preview(self.root,"disabled_memory",30,True,ordinary_root_id=self.ident,backup_passphrase="wrong synthetic passphrase")
        p=self.prepare(review)
        with self.e.tx() as c:c.execute("UPDATE memory SET revision=revision+1 WHERE id=?",("a"*32,))
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
    def test_exact_receipt_failure_rolls_back_and_wrong_phrase_consumes(self):
        self.e.set_stop(True);self.backup_now();review=RetentionReview();p=self.prepare(review)
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True,backup_passphrase="wrong synthetic passphrase")
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        p=self.prepare(review)
        # Failure after deletion/event insertion must still roll back the whole transaction.
        original=audit._append
        def interrupt(*args,**kw):
            original(*args,**kw)
            raise OSError("Synthetic receipt interruption")
        with patch.object(audit,"_append",side_effect=interrupt):
            with self.assertRaises(OSError):review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
        with self.e.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM events WHERE kind='retention_completed'").fetchone()[0],0)
            audit.validate(c,self.e.key_material)
        p=self.prepare(review);self.assertEqual(review.apply(p["challenge"],True,backup_passphrase=PHRASE)["deleted"],1)
    def test_dismissed_notification_scope_preserves_claimed_recent_and_memory(self):
        GoalInsights(self.e)
        with self.e.tx() as c:
            for ident,stamp,dismissed in (("d"*32,self.age,1),("e"*32,self.age,0),("f"*32,self.recent,1),("1"*32,self.age,1)):
                c.execute("INSERT INTO local_suggestions VALUES(?,?,?,?,?,?,?)",(ident,"watch","source",ident,self.e.enc("Synthetic notice"),stamp,dismissed))
            c.execute("INSERT INTO notification_state(suggestion_id,browser_status) VALUES(?,?)",("d"*32,"shown"))
            c.execute("INSERT INTO notification_state(suggestion_id,browser_status) VALUES(?,?)",("1"*32,"claimed"))
        self.e.set_stop(True);self.backup_now();r=RetentionReview()
        p=r.preview(self.root,"dismissed_notifications",30,True,ordinary_root_id=self.ident,backup_passphrase=PHRASE)
        self.assertEqual([x["id"] for x in p["records"]],["d"*32])
        self.assertEqual(r.apply(p["challenge"],True,backup_passphrase=PHRASE)["deleted"],1)
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
        with self.e.tx() as c:
            self.assertEqual({x[0] for x in c.execute("SELECT id FROM local_suggestions")},{"e"*32,"f"*32,"1"*32})
            self.assertEqual({x[0] for x in c.execute("SELECT suggestion_id FROM notification_state")},{"1"*32})
    def test_rejected_preview_disarms_old_exact_challenge(self):
        self.e.set_stop(True);self.backup_now();review=RetentionReview();p=self.prepare(review)
        with self.assertRaises(b.BackupError):review.preview(self.root,"disabled_memory",30,True,ordinary_root_id="0"*32,backup_passphrase=PHRASE)
        with self.assertRaises(b.BackupError):review.apply(p["challenge"],True,backup_passphrase=PHRASE)
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
    def test_live_trigger_and_mobile_pending_guard_fail_closed(self):
        self.e.set_stop(True)
        with self.e.tx() as c:c.execute("CREATE TRIGGER unsafe_scope AFTER DELETE ON memory BEGIN DELETE FROM events; END")
        with self.assertRaises(b.BackupError):self.prepare(RetentionReview())
        with self.e.tx() as c:
            c.execute("DROP TRIGGER unsafe_scope")
            c.execute("CREATE TABLE phone_chat_jobs(state TEXT NOT NULL)")
            c.execute("INSERT INTO phone_chat_jobs VALUES ('queued')")
        with self.assertRaises(b.BackupError):self.prepare(RetentionReview())
        with self.e.tx() as c:c.execute("UPDATE phone_chat_jobs SET state='running'")
        with self.assertRaises(b.BackupError):self.prepare(RetentionReview())
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
        with self.e.tx() as c:c.execute("DROP TABLE phone_chat_jobs")
        self.backup_now();r=RetentionReview();p=self.prepare(r)
        data=self.backup.read_bytes();self.backup.write_bytes(data[:-1]+bytes([data[-1]^1]))
        with self.assertRaises(b.BackupError):r.apply(p["challenge"],True,backup_passphrase=PHRASE)
        self.assertEqual(self.ids(),{"a"*32,"b"*32,"c"*32})
