import datetime as dt
import hashlib
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.backup import create_backup, restore_backup
from local_agent.engine import Engine
from local_agent.goal_insights import GoalInsights
from local_agent.maintenance import initialize_disposable
from local_agent.research_watch import ResearchWatches


URL = "https://www.iana.org/domains/reserved"


def synthetic_receipt(url, excerpt, raw=None):
    raw = excerpt.encode() if raw is None else raw
    return {"url": url, "title": "Synthetic public source", "excerpt": excerpt,
            "fetched_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "status": "fetched",
            "raw_body_sha256": hashlib.sha256(raw).hexdigest(), "raw_body_bytes": len(raw),
            "untrusted_content": True}


class ResearchWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve() / "private"
        initialize_disposable(self.root)
        self.engine = Engine(self.root)
        self.timestamp = time.time()
        self.calls = []
        self.results = ["Fruit inventory was twelve pallets", "Fruit inventory was thirteen pallets"]

    def fetch(self, url, *, should_stop):
        self.assertFalse(should_stop())
        self.calls.append(url)
        return synthetic_receipt(url, self.results[min(len(self.calls) - 1, len(self.results) - 1)])

    def watch(self, **kwargs):
        return ResearchWatches(self.engine, clock=lambda: self.timestamp, **kwargs)

    def test_exact_approval_durable_schedule_changed_citations_and_encrypted_backup(self):
        store = self.watch(fetch=self.fetch)
        pending = store.create("Source inventory watch", URL, 300, 3)
        wid = pending["id"]
        store.tick()
        self.assertEqual(self.calls, [])
        with self.assertRaises(ValueError): store.approve(wid, "x" * 64)
        store.approve(wid, pending["approval_hash"])
        with self.assertRaises(RuntimeError): store.approve(wid, pending["approval_hash"])
        store.tick(); store.tick()
        self.assertEqual(self.calls, [URL])
        first = store.get(wid)["checks"][0]
        self.assertEqual(first["result"]["change"], "baseline")
        self.timestamp += 299
        store = self.watch(fetch=self.fetch)  # Reopen the actual persistent database.
        store.tick(); self.assertEqual(len(self.calls), 1)
        self.timestamp += 1
        store.tick()
        result = store.get(wid)["checks"][0]["result"]
        self.assertEqual(result["change"], "excerpt_changed")
        self.assertEqual(result["previous"]["check_id"], first["id"])
        self.assertEqual(result["previous"]["url"], URL)
        self.assertEqual(result["current"]["url"], URL)
        self.assertNotEqual(result["current"]["raw_body_sha256"], result["previous"]["raw_body_sha256"])
        self.assertEqual(result["diff"], [{"kind": "replace", "before": "twelve", "after": "thirteen"}])
        self.assertEqual(self.calls, [URL, URL])
        self.assertNotIn(b"Fruit inventory was thirteen pallets", self.engine.db.read_bytes())
        with self.engine.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM events WHERE kind='public_research_change'").fetchone()[0], 1)
        # A real encrypted backup must retain history while revoking future grants.
        archive = Path(self.tmp.name).resolve() / "watch.paos"
        result = create_backup(self.root, archive, passphrase="synthetic-watch-passphrase")
        restored = Path(self.tmp.name).resolve() / "restored"
        restore_backup(archive, result["sha256"], restored, passphrase="synthetic-watch-passphrase")
        new_engine = Engine(restored)
        restored_store = ResearchWatches(new_engine, clock=lambda: self.timestamp, fetch=self.fetch)
        self.assertEqual(restored_store.get(wid)["state"], "disabled")
        self.assertEqual(len(restored_store.get(wid)["checks"]), 2)
        new_engine.set_stop(False)
        self.timestamp += 300
        restored_store.tick(); self.assertEqual(self.calls, [URL, URL])
        store.tick()
        self.assertEqual(store.get(wid)["state"], "completed")
        self.assertEqual(store.get(wid)["checks"][0]["result"]["change"], "unchanged")
        store.tick(); self.assertEqual(len(self.calls), 3)
        self.assertEqual(store.delete(wid, True), {"deleted": True})

    def test_invalid_targets_and_approval_expiry(self):
        store = self.watch(fetch=self.fetch)
        for bad in ("http://www.iana.org", "https://127.0.0.1", "https://example.org/?token=bad", "https://example.org:444"):
            with self.subTest(url=bad), self.assertRaises(ValueError): store.create("Source", bad, 300, 2)
        pending = store.create("Source", URL, 300, 2)
        self.timestamp += 601
        with self.assertRaises(RuntimeError): store.approve(pending["id"], pending["approval_hash"])
        store.tick(); self.assertEqual(self.calls, [])
        self.assertEqual(store.get(pending["id"])["state"], "expired")

    def test_approved_target_integrity_is_rechecked_before_outbound(self):
        store = self.watch(fetch=self.fetch)
        pending = store.create("Source", URL, 300, 2)
        store.approve(pending["id"], pending["approval_hash"])
        with self.engine.tx() as c:
            c.execute("UPDATE public_research_watches SET url=? WHERE id=?",(self.engine.enc("https://example.org/"),pending["id"]))
        store.tick()
        self.assertEqual(self.calls, [])
        watch=store.get(pending["id"])
        self.assertEqual(watch["state"],"disabled")
        self.assertEqual(watch["checks"],[])

    def test_failed_receipt_then_recovery_and_byte_only_changes(self):
        def fetch(url, *, should_stop):
            self.calls.append(url)
            if len(self.calls) == 1: raise RuntimeError("synthetic untrusted failure text")
            return synthetic_receipt(url, "Same visible text", str(len(self.calls)).encode())
        store = self.watch(fetch=fetch)
        watch = store.create("Source recovery", URL, 300, 3); wid = watch["id"]
        store.approve(wid, watch["approval_hash"])
        store.tick(); self.timestamp += 300; store.tick(); self.timestamp += 300; store.tick()
        checks = store.get(wid)["checks"]
        self.assertEqual([c["state"] for c in checks], ["completed", "completed", "failed"])
        self.assertEqual(checks[1]["result"]["change"], "baseline")
        self.assertEqual(checks[0]["result"]["change"], "body_changed_only")
        self.assertEqual(checks[0]["result"]["diff"], [])
        self.assertNotIn("synthetic untrusted failure text", str(checks[2]["result"]))

    def test_change_event_emits_only_reviewed_local_suggestion(self):
        insights=GoalInsights(self.engine)
        store=insights.research_watches
        store.clock=lambda: self.timestamp
        store.fetch=self.fetch
        local=insights.create_watch("Notice changes","public_research_change","Review cited source changes",60)
        insights.approve(local["id"],local["approval_hash"])
        watch=store.create("Public monitor", URL, 300, 2)
        store.approve(watch["id"],watch["approval_hash"])
        insights.tick(); insights.tick()
        self.assertEqual(insights.suggestions()["suggestions"],[])
        self.timestamp+=300
        insights.tick(); insights.tick(); insights.tick()
        result=insights.suggestions()["suggestions"]
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]["text"],"Review cited source changes")

    def test_stop_in_flight_does_not_publish_or_resume(self):
        entered, release = threading.Event(), threading.Event()
        def fetch(url, *, should_stop):
            self.calls.append(url); entered.set()
            if not release.wait(5): raise RuntimeError("test timeout")
            self.assertTrue(should_stop())
            return synthetic_receipt(url, "Must not publish")
        store = self.watch(fetch=fetch)
        watch = store.create("Stop receipt", URL, 300, 3); wid = watch["id"]
        store.approve(wid, watch["approval_hash"])
        thread = threading.Thread(target=store.tick)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.engine.set_stop(True); store.stop()
            self.assertTrue(store.get(wid)["in_flight"])
        finally:
            release.set(); thread.join(5)
        current = store.get(wid)
        self.assertEqual(current["state"], "disabled")
        self.assertFalse(current["in_flight"])
        self.assertEqual(current["checks"][0]["state"], "cancelled")
        self.assertIsNone(current["checks"][0]["result"])
        self.engine.set_stop(False); self.timestamp += 300; store.tick()
        self.assertEqual(self.calls, [URL])
        with self.assertRaises(RuntimeError): store.set_state(wid, "resume")

    def test_interrupted_claim_not_replayed_after_restart(self):
        def abort(url, *, should_stop):
            self.calls.append(url); raise KeyboardInterrupt()
        store = self.watch(fetch=abort)
        watch = store.create("Interrupted source", URL, 300, 3); wid = watch["id"]
        store.approve(wid, watch["approval_hash"])
        with self.assertRaises(KeyboardInterrupt): store.tick()
        self.assertTrue(store.get(wid)["in_flight"])
        store = self.watch(fetch=self.fetch)
        self.assertEqual(store.get(wid)["state"], "paused")
        self.assertEqual(store.get(wid)["checks"][0]["state"], "interrupted")
        self.timestamp += 300; store.tick(); self.assertEqual(self.calls, [URL])
        store.set_state(wid, "resume"); store.tick()
        self.assertEqual(self.calls, [URL, URL])
        self.assertEqual([r["sequence"] for r in store.get(wid)["checks"]], [2, 1])

    def test_actual_http_api_scheduler_route_and_stop_with_fixture(self):
        # The live app worker executes the initial approved check without a UI action.
        with patch("local_agent.research_watch.research_public", self.fetch):
            app = create_app(self.root)
            with TestClient(app) as client:
                auth = {"Authorization": "Bearer " + app.state.engine.token}
                self.assertEqual(client.get("/api/research-watches").status_code, 401)
                body = {"title": "HTTP check", "url": URL, "interval_seconds": 300, "max_runs": 2}
                response = client.post("/api/research-watches", headers=auth, json=body)
                self.assertEqual(response.status_code, 200)
                watch = response.json(); path = "/api/research-watches/" + watch["id"]
                self.assertEqual(self.calls, [])
                response = client.post(path+"/approve", headers=auth, json={"approval_hash": watch["approval_hash"]})
                self.assertEqual(response.status_code, 200)
                until = time.monotonic() + 8
                while time.monotonic() < until:
                    state = client.get(path, headers=auth).json()
                    if state["checks"] and state["checks"][0]["state"] == "completed": break
                    time.sleep(.15)
                self.assertEqual(state["checks"][0]["result"]["current"]["url"], URL)
                self.assertEqual(len(self.calls), 1)
                self.assertEqual(client.post("/api/stop", headers=auth, json={}).status_code, 200)
                self.assertEqual(client.post("/api/resume", headers=auth, json={}).status_code, 200)
                self.assertEqual(client.get(path, headers=auth).json()["state"], "disabled")


if __name__ == "__main__": unittest.main()
