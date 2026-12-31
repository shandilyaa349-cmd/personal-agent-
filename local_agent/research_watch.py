"""Durable, owner-approved exact public HTTPS research monitoring.

Only the reviewed canonical URL is fetched. Remote data is inert and encrypted at
rest. A claimed check is never automatically replayed after restart.
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import hmac
import json
import re
import time
import uuid

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from .engine import UTC, safe_text
from .research import MAX_BYTES, research_public, validate_public_url

MIN_INTERVAL = 300
MAX_INTERVAL = 86400
MAX_RUNS = 31
MAX_WATCHES = 10
APPROVAL_TTL = 600
_HASH = re.compile(r"[a-f0-9]{64}\Z")


def _stamp(value: float) -> str:
    return dt.datetime.fromtimestamp(value, UTC).isoformat(timespec="seconds")


def _text_hash(title: str, excerpt: str) -> str:
    return hashlib.sha256(json.dumps([title, excerpt], ensure_ascii=False).encode()).hexdigest()


def _snapshot(result: dict, approved_url: str) -> dict:
    """Validate receipt shape; no URL from source content can change authority."""
    if (result.get("url") != approved_url or result.get("status") != "fetched"
            or result.get("untrusted_content") is not True
            or not isinstance(result.get("raw_body_sha256"), str)
            or not _HASH.fullmatch(result["raw_body_sha256"])
            or type(result.get("raw_body_bytes")) is not int
            or not 0 <= result["raw_body_bytes"] <= MAX_BYTES):
        raise ValueError("Invalid exact-source receipt")
    title, excerpt, fetched = (result.get(k) for k in ("title", "excerpt", "fetched_at_utc"))
    if (not isinstance(title, str) or len(title) > 300 or not isinstance(excerpt, str)
            or len(excerpt) > 4000 or not isinstance(fetched, str) or len(fetched) > 50):
        raise ValueError("Invalid source excerpt")
    when = dt.datetime.fromisoformat(fetched.replace("Z", "+00:00"))
    if when.utcoffset() != dt.timedelta(0):
        raise ValueError("Source receipt requires UTC timestamp")
    return {"url": approved_url, "title": title, "excerpt": excerpt, "fetched_at_utc": fetched,
            "raw_body_sha256": result["raw_body_sha256"], "raw_body_bytes": result["raw_body_bytes"],
            "excerpt_sha256": _text_hash(title, excerpt), "untrusted_content": True}


def _compare(previous: dict | None, current: dict) -> dict:
    if previous is None:
        return {"change": "baseline", "diff": []}
    if previous["raw_body_sha256"] == current["raw_body_sha256"]:
        return {"change": "unchanged", "diff": []}
    if previous["excerpt_sha256"] == current["excerpt_sha256"]:
        return {"change": "body_changed_only", "diff": []}
    # Comparing bounded words avoids scanning the entire HTML as code. Diffs
    # contain at most twelve truncated display-only fragments from either side.
    a = (previous["title"] + "\n" + previous["excerpt"]).split()
    b = (current["title"] + "\n" + current["excerpt"]).split()
    items = []
    for tag, i, j, k, l in difflib.SequenceMatcher(None, a, b, autojunk=True).get_opcodes():
        if tag != "equal":
            items.append({"kind": tag, "before": " ".join(a[i:j])[:500], "after": " ".join(b[k:l])[:500]})
    return {"change": "excerpt_changed", "diff": items[:12], "diff_truncated": len(items) > 12}


class ResearchWatches:
    def __init__(self, engine, *, clock=time.time, fetch=None):
        self.engine, self.clock = engine, clock
        self.fetch = research_public if fetch is None else fetch
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS public_research_watches(
              id TEXT PRIMARY KEY,title BLOB NOT NULL,url BLOB NOT NULL,
              interval_seconds INTEGER NOT NULL,max_runs INTEGER NOT NULL,
              runs_claimed INTEGER NOT NULL,approval_hash TEXT NOT NULL,review_until REAL NOT NULL,
              approved_until REAL,next_due REAL,state TEXT NOT NULL,claim_id TEXT,
              created_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS public_research_checks(
              id TEXT PRIMARY KEY,watch_id TEXT NOT NULL,sequence INTEGER NOT NULL,
              state TEXT NOT NULL,started_at TEXT NOT NULL,finished_at TEXT,result BLOB,
              UNIQUE(watch_id,sequence))''')
            # A process restart never retries an uncertain external request.
            c.execute("UPDATE public_research_checks SET state='interrupted',finished_at=? WHERE state='running'",
                      (_stamp(self.clock()),))
            c.execute("UPDATE public_research_watches SET state='paused',claim_id=NULL WHERE claim_id IS NOT NULL AND state='active'")
            c.execute("UPDATE public_research_watches SET claim_id=NULL WHERE claim_id IS NOT NULL")

    def _find(self, c, wid):
        row = c.execute("SELECT * FROM public_research_watches WHERE id=?", (wid,)).fetchone()
        if row is None:
            raise KeyError(wid)
        return row

    def _scope_hash(self, wid, title, url, interval, max_runs, until):
        payload = json.dumps([wid, title, url, interval, max_runs, until], ensure_ascii=False).encode()
        return hmac.new(self.engine.key_material, payload, hashlib.sha256).hexdigest()

    def _valid_scope(self, row):
        try:
            title, url = self.engine.dec(row["title"]), self.engine.dec(row["url"])
            digest = self._scope_hash(row["id"], title, url, row["interval_seconds"], row["max_runs"], row["review_until"])
            return (validate_public_url(url) == url and MIN_INTERVAL <= row["interval_seconds"] <= MAX_INTERVAL
                    and 2 <= row["max_runs"] <= MAX_RUNS and hmac.compare_digest(digest,row["approval_hash"]))
        except Exception:
            return False

    def _expire(self, c, timestamp):
        c.execute("UPDATE public_research_watches SET state='expired',next_due=NULL WHERE state='awaiting_approval' AND review_until<=?", (timestamp,))
        c.execute("UPDATE public_research_watches SET state='expired',next_due=NULL WHERE state IN ('active','paused') AND approved_until<=?", (timestamp,))

    def _watch(self, row):
        out = {k: row[k] for k in ("id", "state", "interval_seconds", "max_runs", "runs_claimed", "created_at")}
        out.update(title=self.engine.dec(row["title"]), url=self.engine.dec(row["url"]),
                   approval_hash=row["approval_hash"] if row["state"] == "awaiting_approval" else None,
                   review_until_utc=_stamp(row["review_until"]),
                   approved_until_utc=_stamp(row["approved_until"]) if row["approved_until"] is not None else None,
                   next_due_utc=_stamp(row["next_due"]) if row["next_due"] is not None else None,
                   in_flight=row["claim_id"] is not None,
                   scope="Read-only HTTPS GET of this exact URL; no redirects, cookies, credentials or further links. One reviewed schedule, bounded attempts; source excerpts are untrusted data.")
        return out

    def create(self, title, url, interval=86400, max_runs=7):
        title = safe_text(title)
        canonical = validate_public_url(url)
        if (len(title) > 120 or type(interval) is not int or not MIN_INTERVAL <= interval <= MAX_INTERVAL
                or type(max_runs) is not int or not 2 <= max_runs <= MAX_RUNS):
            raise ValueError("Research watch requires 2–31 checks at 300–86400-second intervals")
        timestamp = self.clock()
        with self.engine.tx() as c:
            if self.engine._stopped(c):
                raise RuntimeError("Emergency stop active")
            self._expire(c, timestamp)
            if c.execute("SELECT COUNT(*) FROM public_research_watches").fetchone()[0] >= MAX_WATCHES:
                raise RuntimeError("Research watch limit reached; delete a disabled or completed watch first")
            wid = uuid.uuid4().hex
            until = timestamp + APPROVAL_TTL
            digest = self._scope_hash(wid, title, canonical, interval, max_runs, until)
            c.execute('INSERT INTO public_research_watches VALUES(?,?,?,?,?,0,?,?,NULL,NULL,\'awaiting_approval\',NULL,?)',
                      (wid, self.engine.enc(title), self.engine.enc(canonical), interval, max_runs, digest, until, _stamp(timestamp)))
            return self._watch(self._find(c, wid))

    def approve(self, wid, digest):
        timestamp = self.clock()
        with self.engine.tx() as c:
            if self.engine._stopped(c):
                raise RuntimeError("Emergency stop active")
            self._expire(c, timestamp)
            row = self._find(c, wid)
            if row["state"] != "awaiting_approval" or row["review_until"] <= timestamp:
                raise RuntimeError("Only unexpired pending research watch can be approved")
            if not isinstance(digest, str) or not hmac.compare_digest(row["approval_hash"], digest) or not self._valid_scope(row):
                raise ValueError("Approval does not match exact research schedule")
            # The grant bounds both count and lifetime; no indefinite retry.
            until = timestamp + min(MAX_RUNS * MAX_INTERVAL, row["interval_seconds"] * row["max_runs"])
            c.execute("UPDATE public_research_watches SET state='active',approved_until=?,next_due=? WHERE id=?",
                      (until, timestamp, wid))
            self.engine._event(c, "research_watch_approved", "Exact public source research schedule approved: " + self.engine.dec(row["title"]))
            return self._watch(self._find(c, wid))

    def list(self):
        with self.engine.tx() as c:
            self._expire(c, self.clock())
            return {"watches": [self._watch(r) for r in c.execute("SELECT * FROM public_research_watches ORDER BY rowid DESC")]}

    def get(self, wid):
        with self.engine.tx() as c:
            self._expire(c, self.clock())
            watch = self._watch(self._find(c, wid))
            checks = []
            for row in c.execute("SELECT * FROM public_research_checks WHERE watch_id=? ORDER BY sequence DESC", (wid,)):
                entry = dict(row)
                entry["result"] = json.loads(self.engine.dec(entry["result"])) if entry["result"] else None
                checks.append(entry)
            return {**watch, "checks": checks}

    def set_state(self, wid, action):
        timestamp = self.clock()
        with self.engine.tx() as c:
            self._expire(c, timestamp)
            row = self._find(c, wid)
            if action == "disable" and row["state"] not in ("completed", "disabled", "expired"):
                state, due = "disabled", None
            elif action == "pause" and row["state"] == "active":
                state, due = "paused", row["next_due"]
            elif action == "resume" and row["state"] == "paused":
                if (self.engine._stopped(c) or row["claim_id"] is not None
                        or row["approved_until"] <= timestamp or row["runs_claimed"] >= row["max_runs"]):
                    raise RuntimeError("Research watch cannot resume; review history and remaining authority")
                state, due = "active", max(timestamp, row["next_due"] or timestamp)
            else:
                raise RuntimeError("Research watch transition not allowed")
            c.execute("UPDATE public_research_watches SET state=?,next_due=? WHERE id=?", (state, due, wid))
            return self._watch(self._find(c, wid))

    def delete(self, wid, confirm):
        if not confirm:
            raise ValueError("Explicit history deletion confirmation required")
        with self.engine.tx() as c:
            row = self._find(c, wid)
            if row["claim_id"] or row["state"] not in ("disabled", "completed", "expired"):
                raise RuntimeError("Disable research watch and wait for in-flight request to finish first")
            c.execute("DELETE FROM public_research_checks WHERE watch_id=?", (wid,))
            c.execute("DELETE FROM public_research_watches WHERE id=?", (wid,))
            return {"deleted": True}

    def stop(self):
        # Global STOP revokes all monitoring grants; a fresh schedule is required.
        # Keep the claim until the bounded request returns, preventing false cleanup.
        with self.engine.tx() as c:
            c.execute("UPDATE public_research_watches SET state='disabled',next_due=NULL WHERE state IN ('active','paused','awaiting_approval')")

    def _cancelled(self, wid, claim):
        with self.engine.tx() as c:
            row = self._find(c, wid)
            return (self.engine._stopped(c) or row["state"] != "active" or row["claim_id"] != claim
                    or row["approved_until"] <= self.clock() or not self._valid_scope(row))

    def tick(self):
        """Claim at most one due check. Bound concurrent/restart behavior in DB."""
        timestamp = self.clock()
        with self.engine.tx() as c:
            self._expire(c, timestamp)
            if self.engine._stopped(c):
                return
            if c.execute("SELECT 1 FROM public_research_watches WHERE claim_id IS NOT NULL LIMIT 1").fetchone():
                return
            row = c.execute("SELECT * FROM public_research_watches WHERE state='active' AND next_due<=? AND approved_until>? AND runs_claimed<max_runs ORDER BY next_due,rowid LIMIT 1", (timestamp, timestamp)).fetchone()
            if row is None:
                return
            if not self._valid_scope(row):
                c.execute("UPDATE public_research_watches SET state='disabled',next_due=NULL WHERE id=?",(row["id"],))
                self.engine._event(c,"research_watch_rejected","Research schedule integrity check failed; grant revoked")
                return
            wid, claim = row["id"], uuid.uuid4().hex
            url = self.engine.dec(row["url"])
            sequence = row["runs_claimed"] + 1
            c.execute("UPDATE public_research_watches SET runs_claimed=?,claim_id=?,next_due=? WHERE id=?", (sequence, claim, timestamp + row["interval_seconds"], wid))
            c.execute("INSERT INTO public_research_checks VALUES(?,?,?,'running',?,NULL,NULL)", (claim, wid, sequence, _stamp(timestamp)))
        try:
            snapshot = _snapshot(self.fetch(url, should_stop=lambda: self._cancelled(wid, claim)), url)
            failure = None
        except Exception as exc:
            snapshot = None
            failure = {"error": "Bounded HTTPS request or receipt validation failed", "error_type": type(exc).__name__}
        timestamp = self.clock()
        with self.engine.tx() as c:
            row = self._find(c, wid)
            if row["claim_id"] != claim:
                return  # The previous process's receipt has been invalidated.
            cancelled = self.engine._stopped(c) or row["state"] != "active" or row["approved_until"] <= timestamp or not self._valid_scope(row)
            if cancelled:
                status, result = "cancelled", None
            elif snapshot is None:
                status, result = "failed", failure
            else:
                prior = c.execute("SELECT result,id FROM public_research_checks WHERE watch_id=? AND state='completed' ORDER BY sequence DESC LIMIT 1", (wid,)).fetchone()
                previous = json.loads(self.engine.dec(prior["result"]))["current"] if prior else None
                status = "completed"
                result = {**_compare(previous, snapshot), "current": snapshot,
                          "previous": ({"check_id": prior["id"], **previous} if previous else None),
                          "notice": "Only extracted title and first bounded visible-text excerpt are compared; raw digest detects other bytes changing. No inference of intent or instructions."}
                if result["change"] in ("excerpt_changed", "body_changed_only"):
                    self.engine._event(c, "public_research_change", "Public source content changed: " + self.engine.dec(row["title"]))
            c.execute("UPDATE public_research_checks SET state=?,finished_at=?,result=? WHERE id=?", (status, _stamp(timestamp), self.engine.enc(json.dumps(result, ensure_ascii=False)) if result is not None else None, claim))
            state = row["state"]
            if state == "active" and (self.engine._stopped(c) or row["approved_until"] <= timestamp or not self._valid_scope(row)):
                state = "disabled" if self.engine._stopped(c) or not self._valid_scope(row) else "expired"
            elif state in ("active", "paused") and sequence >= row["max_runs"]:
                state = "completed"
            c.execute("UPDATE public_research_watches SET claim_id=NULL,state=?,next_due=CASE WHEN ? IN ('active','paused') THEN next_due ELSE NULL END WHERE id=?", (state, state, wid))


class ResearchWatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=2048)
    interval_seconds: int = Field(default=86400, ge=MIN_INTERVAL, le=MAX_INTERVAL, strict=True)
    max_runs: int = Field(default=7, ge=2, le=MAX_RUNS, strict=True)


class ResearchWatchReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


def install_research_watches(app, watches, auth, call):
    guard = [Depends(auth)]

    @app.get("/api/research-watches", dependencies=guard)
    def list_watches():
        return call(watches.list)

    @app.post("/api/research-watches", dependencies=guard)
    def create_watch(req: ResearchWatchInput):
        return call(watches.create, req.title, req.url, req.interval_seconds, req.max_runs)

    @app.get("/api/research-watches/{wid}", dependencies=guard)
    def get_watch(wid: str):
        return call(watches.get, wid)

    @app.post("/api/research-watches/{wid}/approve", dependencies=guard)
    def approve_watch(wid: str, req: ResearchWatchReview):
        return call(watches.approve, wid, req.approval_hash)

    @app.post("/api/research-watches/{wid}/pause", dependencies=guard)
    def pause_watch(wid: str):
        return call(watches.set_state, wid, "pause")

    @app.post("/api/research-watches/{wid}/resume", dependencies=guard)
    def resume_watch(wid: str):
        return call(watches.set_state, wid, "resume")

    @app.post("/api/research-watches/{wid}/disable", dependencies=guard)
    def disable_watch(wid: str):
        return call(watches.set_state, wid, "disable")

    @app.delete("/api/research-watches/{wid}", dependencies=guard)
    def delete_watch(wid: str, confirm: bool = False):
        return call(watches.delete, wid, confirm)
