import contextlib
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from local_agent import backup as b, maintenance as m
from local_agent.app import create_app
from local_agent.credential_vault import WindowsDPAPI
from local_agent.engine import Engine
from local_agent.sessions import SessionStore


PHRASE = "synthetic-daily-passphrase"
DAY = dt.datetime(2026, 12, 31, 12, tzinfo=dt.timezone.utc).timestamp()


class DailyBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.parent=Path(self.tmp.name).resolve()
        self.root=self.parent/"source"
        self.root_id=m.initialize_disposable(self.root)["root_id"]
        self.app=create_app(self.root)
        self.engine=self.app.state.engine
        self.backups=self.parent/"daily"
        self.backups.mkdir()

    def daily(self,day=DAY):
        return b.run_daily_backup(self.root,self.backups,passphrase=PHRASE,clock=lambda:day)

    def sample(self):
        self.engine.submit("remember: Synthetic exhibit preference",None)
        self.engine.submit("note: Synthetic daily note",None)
        task=self.engine.submit("document: Sample evidence\nSynthetic document body",None)
        workspace=self.engine.submit("workspace create: inventory.md\nSynthetic inventory",None)
        self.engine.approve(workspace["id"])
        sid=SessionStore(self.engine).create("Synthetic chat")["id"]
        c=TestClient(self.app)
        headers={"Authorization":"Bearer "+self.engine.token}
        req={"prompt":"note: Must not run after backup restore"}
        pending=c.post("/api/objectives",headers=headers,json=req)
        self.assertEqual(pending.status_code,200,pending.text)
        objective=pending.json()
        approved=c.post("/api/objectives/"+objective["id"]+"/approve",headers=headers,json={"plan_hash":objective["plan_hash"]})
        self.assertEqual(approved.status_code,200,approved.text)
        return task["id"],sid,objective["id"]

    def test_actual_daily_idempotent_restore_restart_integrity_and_pending_cancel(self):
        artifact,sid,rid=self.sample()
        old_token=self.engine.token
        first=self.daily()
        path=Path(first["backup"])
        raw=path.read_bytes()
        self.assertEqual(first["state"],"created")
        self.assertEqual(first["scheduled_day"],"2026-12-31")
        self.assertEqual(first["sha256"],hashlib.sha256(raw).hexdigest())
        self.assertFalse(first["reset_eligible"])
        self.assertFalse((self.root/".maintenance"/"backup.json").exists())
        self.assertNotIn(old_token.encode(),raw)
        self.assertNotIn(b"Synthetic exhibit preference",raw)
        self.assertNotIn(self.engine.key_material,raw)
        with self.assertRaises(m.MaintenanceError):m.preview_reset(self.root)
        # A new instance and changed source still return the first snapshot of
        # that UTC day, not a duplicate or silently overwritten newer file.
        self.engine=Engine(self.root)
        self.engine.submit("remember: After daily snapshot",None)
        second=self.daily(DAY+3600)
        self.assertEqual(second["state"],"already_verified")
        self.assertEqual(second["sha256"],first["sha256"])
        self.assertEqual(path.read_bytes(),raw)
        self.assertEqual(len(list(self.backups.glob("*.paos"))),1)
        tomorrow=self.daily(DAY+86400)
        self.assertEqual(tomorrow["scheduled_day"],"2027-01-01")
        self.assertEqual(tomorrow["state"],"created")
        self.assertNotEqual(tomorrow["sha256"],first["sha256"])
        self.assertEqual(len(list(self.backups.glob("*.paos"))),2)
        target=self.parent/"restore-first"
        restored=b.restore_backup(path,first["sha256"],target,passphrase=PHRASE)
        self.assertTrue(restored["stopped"])
        self.assertNotEqual(restored["root_id"],first["root_id"])
        # Reopen the actual restored service, check its own persisted DB and
        # real artifacts instead of treating the archive alone as acceptance.
        reopened=create_app(target)
        fresh=reopened.state.engine
        self.assertNotEqual(fresh.token,old_token)
        self.assertTrue(fresh.stopped())
        self.assertEqual([x["text"] for x in fresh.dashboard()["memory"]],["Synthetic exhibit preference"])
        self.assertEqual((target/"workspace"/"inventory.md").read_text(encoding="utf-8"),"Synthetic inventory")
        self.assertEqual(SessionStore(fresh).get(sid)["title"],"Synthetic chat")
        with contextlib.closing(sqlite3.connect(fresh.db)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(),[("ok",)])
        with TestClient(reopened) as client:
            h={"Authorization":"Bearer "+fresh.token}
            objective=client.get("/api/objectives/"+rid,headers=h).json()
            self.assertEqual(objective["state"],"cancelled")
            downloaded=client.get("/api/artifacts/"+artifact+"/download",headers=h)
            self.assertEqual(downloaded.status_code,200,downloaded.text[:150])
            from local_agent.document_extract import docx
            self.assertIn("Synthetic document body",docx(downloaded.content)[0])
            self.assertEqual(len(list((target/"notes").glob("*.txt"))),1)
        # The second day is independently restorable and contains the changed source.
        later=self.parent/"restore-next"
        b.restore_backup(Path(tomorrow["backup"]),tomorrow["sha256"],later,passphrase=PHRASE)
        self.assertEqual({x["text"] for x in Engine(later).dashboard()["memory"]},{"Synthetic exhibit preference","After daily snapshot"})
        with self.assertRaises(m.MaintenanceError):
            b.restore_backup(path,first["sha256"],target,passphrase=PHRASE)

    def test_auth_day_root_tamper_and_wrong_passphrase_no_overwrite(self):
        first=self.daily()
        path=Path(first["backup"]);raw=path.read_bytes()
        with self.assertRaises(m.MaintenanceError):
            b.run_daily_backup(self.root,self.backups,passphrase="incorrect-passphrase",clock=lambda:DAY)
        self.assertEqual(path.read_bytes(),raw)
        # A verified envelope must still be the file on disk at receipt time.
        verify=b._verify_daily
        def changed_after_verify(*args,**kwargs):
            count=verify(*args,**kwargs)
            path.write_bytes(raw+b"x")
            return count
        with patch.object(b,"_verify_daily",side_effect=changed_after_verify):
            with self.assertRaises(m.MaintenanceError):self.daily()
        self.assertEqual(path.read_bytes(),raw+b"x")
        path.write_bytes(raw)
        # Renaming or copying an authentic previous-day backup never satisfies
        # a new day; the day itself is authenticated in the envelope.
        wrong_day=self.backups/("paos-"+self.root_id+"-2027-01-01.paos")
        wrong_day.write_bytes(raw)
        with self.assertRaises(m.MaintenanceError):self.daily(DAY+86400)
        self.assertEqual(wrong_day.read_bytes(),raw)
        altered=json.loads(raw)
        altered["header"]["schedule_day"]="2027-01-01"
        tampered=b._dump(altered)
        target=self.parent/"tampered"
        wrong_day.write_bytes(tampered)
        with self.assertRaises(m.MaintenanceError):
            b.restore_backup(wrong_day,hashlib.sha256(tampered).hexdigest(),target,passphrase=PHRASE)
        self.assertFalse(target.exists())
        another=self.parent/"other-source"
        other_id=m.initialize_disposable(another)["root_id"]
        Engine(another)
        wrong_root=self.backups/("paos-"+other_id+"-2026-12-31.paos")
        wrong_root.write_bytes(raw)
        with self.assertRaises(m.MaintenanceError):
            b.run_daily_backup(another,self.backups,passphrase=PHRASE,clock=lambda:DAY)
        self.assertEqual(wrong_root.read_bytes(),raw)

    def test_busy_retention_and_manual_reset_receipt_unchanged(self):
        with m.runtime_guard(self.root):
            with self.assertRaises(m.MaintenanceError):self.daily()
        self.assertEqual(list(self.backups.iterdir()),[])
        with self.assertRaises(m.MaintenanceError):
            b.run_daily_backup(self.root,self.root/"notes",passphrase=PHRASE,clock=lambda:DAY)
        manual=b.create_backup(self.root,self.parent/"manual.paos",passphrase=PHRASE)
        reset_record=self.root/".maintenance"/"backup.json"
        before=reset_record.read_bytes()
        self.assertEqual(b._receipt(self.root,self.root/".maintenance",{"id":self.root_id},fresh=False)["sha256"],manual["sha256"])
        self.assertEqual(b.MAX_DAILY_BACKUPS,14)
        with patch.object(b,"MAX_DAILY_BACKUPS",2):
            first=self.daily();second=self.daily(DAY+86400)
            saved={x:Path(x).read_bytes() for x in (first["backup"],second["backup"])}
            with self.assertRaises(m.MaintenanceError):self.daily(DAY+2*86400)
            self.assertEqual(self.daily(DAY+86400)["state"],"already_verified")
            self.assertEqual(len(list(self.backups.glob("*.paos"))),2)
            self.assertEqual({x:Path(x).read_bytes() for x in saved},saved)
        self.assertEqual(reset_record.read_bytes(),before)

    @unittest.skipUnless(WindowsDPAPI().available,"Windows current-user DPAPI unavailable")
    def test_actual_noninteractive_dpapi_daily_cli_and_restore(self):
        self.engine.submit("remember: Synthetic DPAPI daily preference",None)
        args=["--data-dir",str(self.root),"daily",str(self.backups),"--mode","dpapi"]
        with contextlib.redirect_stdout(io.StringIO()) as first_out:
            self.assertEqual(b.main(args),0)
        first=json.loads(first_out.getvalue())
        with contextlib.redirect_stdout(io.StringIO()) as repeat_out:
            self.assertEqual(b.main(args),0)
        repeat=json.loads(repeat_out.getvalue())
        self.assertEqual(repeat["state"],"already_verified")
        self.assertEqual(first["sha256"],repeat["sha256"])
        self.assertEqual(json.loads(Path(first["backup"]).read_bytes())["header"]["mode"],"dpapi-current-user")
        target=self.parent/"dpapi-restore"
        b.restore_backup(Path(first["backup"]),first["sha256"],target)
        fresh=Engine(target)
        self.assertTrue(fresh.stopped())
        self.assertEqual(fresh.dashboard()["memory"][0]["text"],"Synthetic DPAPI daily preference")
