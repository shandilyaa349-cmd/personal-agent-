"""Local notification inbox and opt-in deadline suggestions.

Only existing owner-authored, active goal milestones are evaluated. There is
no web/account fetch, model inference, automatic execution or remote push.
Browser delivery is an explicit open-tab opt-in and never includes content.
"""
from __future__ import annotations

import datetime as dt
import secrets
import hashlib
from typing import Literal
import time
import uuid

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .engine import now, UTC

POLICY_DEFAULTS = {"proactive_deadlines":0,"proactive_deadline_horizon_hours":24,"notification_retention_days":30}
NOTICE_KIND = "proactive_deadline"
MAX_HOURLY = 3
BROWSER_CLAIM_TTL = 60


def _value(c,key):
    row=c.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
    return int(row[0]) if row else POLICY_DEFAULTS[key]


def _setting(c,key,value):
    c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",(key,int(value)))


class LocalNotifications:
    def __init__(self, engine):
        self.engine=engine
        with engine.tx() as c:
            for k,v in POLICY_DEFAULTS.items():c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)",(k,v))
            c.execute("""CREATE TABLE IF NOT EXISTS notification_state(
                suggestion_id TEXT PRIMARY KEY,read_at TEXT,browser_claim TEXT,
                browser_claim_until REAL,browser_status TEXT NOT NULL DEFAULT 'none',browser_shown_at TEXT)""")
            c.execute("""CREATE TABLE IF NOT EXISTS proactive_deadline_state(
                milestone_id TEXT PRIMARY KEY,stage INTEGER NOT NULL CHECK(stage IN(1,2)))""")

    def policy(self):
        with self.engine.tx() as c:return self._policy(c)

    def _policy(self,c):
        return {"enabled":bool(_value(c,"proactive_deadlines")),
                "horizon_hours":_value(c,"proactive_deadline_horizon_hours"),
                "retention_days":_value(c,"notification_retention_days"),
                "hourly_limit":MAX_HOURLY,
                "scope":"active_owner_goal_milestones_only",
                "delivery":"local_in_app_only"}

    def set_policy(self,enabled,horizon,retention,confirm):
        if confirm is not True:raise ValueError("Explicit notification policy confirmation required")
        if not 1<=horizon<=168 or retention not in (7,30,90):raise ValueError("Invalid notification policy")
        with self.engine.tx() as c:
            if self.engine._stopped(c) and enabled:raise RuntimeError("Emergency STOP active")
            _setting(c,"proactive_deadlines",enabled)
            _setting(c,"proactive_deadline_horizon_hours",horizon)
            _setting(c,"notification_retention_days",retention)
            self.engine._event(c,"notification_policy","Local deadline suggestions enabled after owner review" if enabled else "Local deadline suggestions disabled")
            return self._policy(c)

    def stop(self):
        with self.engine.tx() as c:
            _setting(c,"proactive_deadlines",0)
            # A claim represents a browser handoff, not confirmed presentation.
            # STOP revokes all outstanding claims and prevents them from repeating.
            c.execute("UPDATE notification_state SET browser_status='unconfirmed',browser_claim=NULL,browser_claim_until=NULL WHERE browser_status='claimed'")

    def _expire_claims(self,c,stamp):
        c.execute("""UPDATE notification_state SET browser_status='unconfirmed',browser_claim=NULL,browser_claim_until=NULL
            WHERE browser_status='claimed' AND browser_claim_until<=?""",(stamp,))

    def tick(self):
        with self.engine.tx() as c:
            if self.engine._stopped(c):return
            self._expire_claims(c,time.time())
            # Only dismissed old notifications may be removed by retention.
            cutoff=(dt.datetime.now(UTC)-dt.timedelta(days=_value(c,"notification_retention_days"))).isoformat(timespec="seconds")
            c.execute("DELETE FROM local_suggestions WHERE dismissed=1 AND created_at<?",(cutoff,))
            c.execute("DELETE FROM notification_state WHERE suggestion_id NOT IN(SELECT id FROM local_suggestions)")
            c.execute("DELETE FROM proactive_deadline_state WHERE milestone_id NOT IN(SELECT id FROM goal_milestones)")
            if not _value(c,"proactive_deadlines"):return
            stamp=dt.datetime.now(UTC)
            recent=(stamp-dt.timedelta(hours=1)).isoformat(timespec="seconds")
            remaining=MAX_HOURLY-c.execute("SELECT COUNT(*) FROM events WHERE kind=? AND created_at>=?",(NOTICE_KIND,recent)).fetchone()[0]
            if remaining<=0:return
            end=stamp+dt.timedelta(hours=_value(c,"proactive_deadline_horizon_hours"))
            # Existing owner-authored milestones, approved active one-time goal or
            # still-enabled recurring goal, and unmet target only.
            rows=c.execute("""SELECT m.*,COALESCE(p.stage,0) notice_stage FROM goal_milestones m
                JOIN goals g ON g.id=m.goal_id JOIN tasks t ON t.id=g.id
                LEFT JOIN proactive_deadline_state p ON p.milestone_id=m.id
                WHERE m.achieved_at IS NULL AND m.deadline_utc IS NOT NULL AND m.deadline_utc<=?
                AND COALESCE(p.stage,0)<2
                AND ((g.enabled=1 AND g.daily_at_utc IS NOT NULL AND t.status IN ('approved','running','completed'))
                  OR (g.daily_at_utc IS NULL AND t.status IN ('approved','running')))
                ORDER BY m.deadline_utc,m.id LIMIT 50""",(end.isoformat(timespec="seconds"),)).fetchall()
            for row in rows:
                if remaining<=0:break
                # Independent current completion proof, even if milestone metrics
                # have not yet caught up to a just-completed run.
                completed=c.execute("""SELECT COUNT(*) FROM goal_runs r JOIN tasks t ON t.id=r.run_id
                    WHERE r.goal_id=? AND t.status='completed'""",(row["goal_id"],)).fetchone()[0]
                if completed>=row["target_completed"]:continue
                try:deadline=dt.datetime.fromisoformat(row["deadline_utc"])
                except ValueError:continue
                if deadline.tzinfo is None:continue
                stage=2 if deadline<=stamp else 1
                if stage<=row["notice_stage"] or deadline>end:continue
                if c.execute("SELECT COUNT(*) FROM local_suggestions").fetchone()[0]>=500:break
                title=self.engine.dec(row["title"])
                next_action=self.engine.dec(row["next_action"])
                message=("Deadline passed: " if stage==2 else "Deadline approaching: ")+title
                message+=". Due "+deadline.astimezone(UTC).isoformat(timespec="seconds")+"."
                if next_action:message+=" Suggested next action: "+next_action
                else:message+=" Suggested next action: review the outstanding milestone."
                receipt=uuid.uuid4().hex
                c.execute("INSERT INTO events VALUES(?,?,?,?)",(receipt,NOTICE_KIND,
                    self.engine.enc("An approved local milestone deadline became relevant."),now()))
                c.execute("INSERT INTO local_suggestions VALUES(?,?,?,?,?,?,0)",(uuid.uuid4().hex,NOTICE_KIND,row["id"],receipt,self.engine.enc(message),now()))
                c.execute("INSERT OR REPLACE INTO proactive_deadline_state VALUES(?,?)",(row["id"],stage))
                remaining-=1

    def list(self,view,limit):
        predicates={"unread":"s.dismissed=0 AND n.read_at IS NULL","read":"s.dismissed=0 AND n.read_at IS NOT NULL",
                    "dismissed":"s.dismissed=1","all":"1=1"}
        with self.engine.tx() as c:
            self._expire_claims(c,time.time())
            summary=c.execute("""SELECT count(*) total,
                COALESCE(SUM(CASE WHEN s.dismissed=0 AND n.read_at IS NULL THEN 1 ELSE 0 END),0) unread,
                COALESCE(SUM(CASE WHEN s.dismissed=0 AND n.read_at IS NOT NULL THEN 1 ELSE 0 END),0) read,
                COALESCE(SUM(s.dismissed),0) dismissed
                FROM local_suggestions s LEFT JOIN notification_state n ON n.suggestion_id=s.id""").fetchone()
            rows=c.execute("""SELECT s.*,n.read_at,n.browser_status,n.browser_shown_at FROM local_suggestions s
                LEFT JOIN notification_state n ON n.suggestion_id=s.id WHERE """+predicates[view]+" ORDER BY s.rowid DESC LIMIT ?",(limit,))
            items=[]
            for r in rows:
                items.append({"id":r["id"],"source_kind":r["source_kind"],"text":self.engine.dec(r["text"]),
                              "created_at":r["created_at"],"read":bool(r["read_at"]),"dismissed":bool(r["dismissed"]),
                              "browser_status":r["browser_status"] or "none","browser_shown_at":r["browser_shown_at"]})
            return {"notifications":items,"counts":dict(summary),"retention_days":_value(c,"notification_retention_days")}

    def mark_read(self,sid):
        with self.engine.tx() as c:
            if not c.execute("SELECT 1 FROM local_suggestions WHERE id=?",(sid,)).fetchone():raise KeyError(sid)
            c.execute("""INSERT INTO notification_state(suggestion_id,read_at) VALUES(?,?)
                ON CONFLICT(suggestion_id) DO UPDATE SET read_at=COALESCE(notification_state.read_at,excluded.read_at)""",(sid,now()))
            return {"read":True}

    def mark_all_read(self,confirm):
        if confirm is not True:raise ValueError("Confirm marking all active notifications as read")
        with self.engine.tx() as c:
            ids=[r[0] for r in c.execute("""SELECT s.id FROM local_suggestions s LEFT JOIN notification_state n
                ON n.suggestion_id=s.id WHERE s.dismissed=0 AND n.read_at IS NULL""")]
            for sid in ids:
                c.execute("""INSERT INTO notification_state(suggestion_id,read_at) VALUES(?,?)
                    ON CONFLICT(suggestion_id) DO UPDATE SET read_at=COALESCE(notification_state.read_at,excluded.read_at)""",(sid,now()))
            return {"read_count":len(ids)}

    def browser_claim(self,sid,confirm):
        if confirm is not True:raise ValueError("Explicit browser delivery permission required")
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency STOP active")
            self._expire_claims(c,time.time())
            row=c.execute("""SELECT s.dismissed,n.read_at,COALESCE(n.browser_status,'none') state
                FROM local_suggestions s LEFT JOIN notification_state n ON n.suggestion_id=s.id WHERE s.id=?""",(sid,)).fetchone()
            if not row:raise KeyError(sid)
            if row["dismissed"] or row["read_at"] or row["state"]!="none":raise RuntimeError("Notification is not eligible for a new browser delivery")
            claim=secrets.token_hex(16)
            c.execute("""INSERT INTO notification_state(suggestion_id,browser_claim,browser_claim_until,browser_status)
                VALUES(?,?,?,'claimed') ON CONFLICT(suggestion_id) DO UPDATE SET browser_claim=excluded.browser_claim,
                browser_claim_until=excluded.browser_claim_until,browser_status='claimed'""",(sid,hashlib.sha256(claim.encode("ascii")).hexdigest(),time.time()+BROWSER_CLAIM_TTL))
            # No personal notification content leaves the inbox.
            return {"claim_id":claim,"notification_id":sid,"expires_in":BROWSER_CLAIM_TTL,
                    "title":"Personal Agent","body":"A new local notification is available.","channel":"open_browser_tab_only"}

    def browser_ack(self,sid,claim,shown):
        with self.engine.tx() as c:
            self._expire_claims(c,time.time())
            row=c.execute("SELECT browser_claim,browser_status FROM notification_state WHERE suggestion_id=?",(sid,)).fetchone()
            if not row or row["browser_status"]!="claimed" or not secrets.compare_digest(row["browser_claim"] or "",hashlib.sha256(claim.encode("ascii")).hexdigest()):
                raise RuntimeError("Browser delivery claim expired, revoked or consumed")
            # The browser reports its own onshow event, not proof of OS awareness.
            c.execute("""UPDATE notification_state SET browser_status=?,browser_shown_at=?,browser_claim=NULL,browser_claim_until=NULL WHERE suggestion_id=?""",
                      ("browser_reported_shown" if shown else "unconfirmed",now() if shown else None,sid))
            return {"status":"browser_reported_shown" if shown else "unconfirmed"}


class PolicyInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    enabled:bool=Field(strict=True)
    horizon_hours:int=Field(ge=1,le=168,strict=True)
    retention_days:Literal[7,30,90]
    confirm:bool=Field(strict=True)


class ConfirmInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    confirm:bool=Field(strict=True)


class AckInput(BaseModel):
    model_config=ConfigDict(extra="forbid")
    claim_id:str=Field(pattern="^[0-9a-f]{32}$")
    shown:bool=Field(strict=True)


def install_notifications(app,store,auth,call):
    guard=[Depends(auth)]
    @app.get("/api/notifications/policy",dependencies=guard)
    def policy():return call(store.policy)
    @app.post("/api/notifications/policy",dependencies=guard)
    def set_policy(req:PolicyInput):return call(store.set_policy,req.enabled,req.horizon_hours,req.retention_days,req.confirm)
    @app.get("/api/notifications",dependencies=guard)
    def notification_list(view:Literal["all","unread","read","dismissed"]="all",limit:int=100):
        if not 1<=limit<=100:raise HTTPException(400,"Notification list limit")
        return call(store.list,view,limit)
    @app.post("/api/notifications/read-all",dependencies=guard)
    def mark_all(req:ConfirmInput):return call(store.mark_all_read,req.confirm)
    @app.post("/api/notifications/{sid}/read",dependencies=guard)
    def mark_read(sid:str):return call(store.mark_read,sid)
    @app.post("/api/notifications/{sid}/browser-claim",dependencies=guard)
    def claim(sid:str,req:ConfirmInput):return call(store.browser_claim,sid,req.confirm)
    @app.post("/api/notifications/{sid}/browser-ack",dependencies=guard)
    def ack(sid:str,req:AckInput):return call(store.browser_ack,sid,req.claim_id,req.shown)
