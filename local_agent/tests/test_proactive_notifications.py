"""Actual loopback scheduler/notifications, plus retention and delivery boundaries."""
from contextlib import contextmanager
from pathlib import Path
import datetime as dt
import socket
import tempfile
import threading
import time
import unittest

import httpx
import uvicorn

from local_agent.app import create_app
from local_agent.engine import UTC,now
from local_agent.goal_insights import GoalInsights
from local_agent import backup, maintenance


@contextmanager
def running(root):
    app=create_app(root)
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));port=s.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,access_log=False,log_level="warning"))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    with httpx.Client(base_url=f"http://127.0.0.1:{port}",trust_env=False,timeout=10) as client:
        try:
            end=time.monotonic()+10
            while time.monotonic()<end:
                try:
                    if client.get("/api/health").is_success:break
                except httpx.TransportError:pass
                time.sleep(.05)
            else:raise AssertionError("Test server did not start")
            yield client,{"Authorization":"Bearer "+app.state.engine.token},app
        finally:
            server.should_exit=True;thread.join(8)
            if thread.is_alive():raise AssertionError("Test service still alive")


def post(c,h,path,body=None,status=200):
    r=c.post(path,headers=h,json=body)
    assert r.status_code==status,r.text
    return r.json()


def get(c,h,path):
    r=c.get(path,headers=h);assert r.is_success,r.text
    return r.json()


def policy(c,h,enabled=True,retention=7):
    return post(c,h,"/api/notifications/policy",{"enabled":enabled,"horizon_hours":24,"retention_days":retention,"confirm":True})


def goal(c,h,deadline,title="Synthetic upcoming milestone",approve=True,daily="23:58"):
    gid=post(c,h,"/api/goals",{"title":"Synthetic reviewed local goal","steps":[{"text":"note: Synthetic recurring report"}],"daily_at_utc":daily})["id"]
    mid=post(c,h,f"/api/goal-insights/{gid}/milestones",{"title":title,"target_completed":2,"deadline_utc":deadline,"next_action":"Review the synthetic report."})["id"]
    if approve:post(c,h,"/api/tasks/"+gid+"/approve")
    return gid,mid


def wait_for(fn,timeout=15):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        result=fn()
        if result: return result
        time.sleep(.1)
    raise AssertionError("Expected durable scheduler evidence did not arrive")


class ActualNotificationTests(unittest.TestCase):
    def test_active_deadline_real_scheduler_restart_dismiss_and_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            with running(root) as (c,h,app):
                self.assertEqual(c.get("/api/notifications").status_code,401)
                self.assertFalse(get(c,h,"/api/notifications/policy")["enabled"])
                due=(dt.datetime.now(UTC)+dt.timedelta(seconds=9)).isoformat(timespec="seconds")
                gid,mid=goal(c,h,due)
                goal(c,h,due,"Unapproved private milestone",approve=False)
                self.assertEqual(get(c,h,"/api/notifications")["counts"]["unread"],0)
                self.assertEqual(post(c,h,"/api/notifications/policy",{"enabled":True,"horizon_hours":24,"retention_days":7,"confirm":False},400)["detail"],"Explicit notification policy confirmation required")
                policy(c,h)
                def notices():return [x for x in get(c,h,"/api/notifications")["notifications"] if x["source_kind"]=="proactive_deadline"]
                first=wait_for(lambda: (n if len(n:=notices())==1 else None))
                self.assertIn("Deadline approaching",first[0]["text"])
                self.assertIn("Review the synthetic report.",first[0]["text"])
                self.assertNotIn("Unapproved",first[0]["text"])
                sid=first[0]["id"]
                # Browser handoff via API is tested separately from actual OS display.
                claim=post(c,h,f"/api/notifications/{sid}/browser-claim",{"confirm":True})
                self.assertEqual(claim["body"],"A new local notification is available.")
                self.assertNotIn("Synthetic",str(claim))
                post(c,h,f"/api/notifications/{sid}/browser-claim",{"confirm":True},409)
                with app.state.engine.tx() as tx:
                    stored=tx.execute("SELECT browser_claim FROM notification_state WHERE suggestion_id=?",(sid,)).fetchone()[0]
                    self.assertNotEqual(stored,claim["claim_id"])
                    self.assertEqual(len(stored),64)
                post(c,h,f"/api/notifications/{sid}/browser-ack",{"claim_id":"0"*32,"shown":True},409)
                self.assertEqual(post(c,h,f"/api/notifications/{sid}/browser-ack",{"claim_id":claim["claim_id"],"shown":False})["status"],"unconfirmed")
                post(c,h,f"/api/notifications/{sid}/read")
                self.assertEqual(get(c,h,"/api/notifications")["counts"]["unread"],0)
                self.assertEqual(get(c,h,"/api/notifications?view=read")["notifications"][0]["id"],sid)
                # Let the genuine local clock cross the deadline. No monkeypatch.
                second=wait_for(lambda: n if len(n:=notices())==2 else None,timeout=14)
                self.assertTrue(any("Deadline passed" in x["text"] for x in second))
                self.assertEqual(len(second),2)
                self.assertEqual(get(c,h,"/api/notifications")["counts"]["unread"],1)
                self.assertEqual(post(c,h,"/api/notifications/read-all",{"confirm":True})["read_count"],1)
                self.assertEqual(get(c,h,"/api/notifications")["counts"]["unread"],0)
                post(c,h,f"/api/local-suggestions/{sid}/dismiss")
                self.assertEqual(get(c,h,"/api/notifications?view=dismissed")["notifications"][0]["id"],sid)
                with app.state.engine.tx() as tx:
                    self.assertEqual(tx.execute("SELECT COUNT(*) FROM events WHERE kind='proactive_deadline'").fetchone()[0],2)
                    self.assertEqual(tx.execute("SELECT COUNT(*) FROM tasks").fetchone()[0],4)
            with running(root) as (c,h,app):
                time.sleep(1.2)
                result=get(c,h,"/api/notifications")
                self.assertEqual(result["counts"],{"total":2,"unread":0,"read":1,"dismissed":1})
                self.assertEqual(len([x for x in result["notifications"] if x["source_kind"]=="proactive_deadline"]),2)
                post(c,h,"/api/stop");post(c,h,"/api/resume")
                self.assertFalse(get(c,h,"/api/notifications/policy")["enabled"])
                self.assertEqual(post(c,h,f"/api/notifications/{sid}/browser-claim",{"confirm":True},409)["detail"],"Notification is not eligible for a new browser delivery")

    def test_hourly_bound_and_dismissed_retention_no_repeat(self):
        with tempfile.TemporaryDirectory() as temp, running(Path(temp)) as (c,h,app):
            due=(dt.datetime.now(UTC)-dt.timedelta(minutes=1)).isoformat(timespec="seconds")
            gid,_=goal(c,h,due,title="Outstanding local milestone")
            # Add multiple distinct owner-authored milestones to same active goal.
            for i in range(5):
                post(c,h,f"/api/goal-insights/{gid}/milestones",{"title":f"Related milestone {i}","target_completed":2,"deadline_utc":due})
            policy(c,h)
            three=wait_for(lambda: n if len(n:=get(c,h,"/api/notifications")["notifications"])==3 else None)
            self.assertEqual(len(three),3)
            time.sleep(1.2)
            self.assertEqual(get(c,h,"/api/notifications")["counts"]["total"],3)
            first=three[0]["id"];second=three[1]["id"]
            post(c,h,f"/api/local-suggestions/{first}/dismiss")
            # Fixture only: advance persisted notification age, never system clock.
            old=(dt.datetime.now(UTC)-dt.timedelta(days=8)).isoformat(timespec="seconds")
            with app.state.engine.tx() as tx:
                tx.execute("UPDATE local_suggestions SET created_at=? WHERE id IN (?,?)",(old,first,second))
            wait_for(lambda:get(c,h,"/api/notifications")["counts"]["total"]==2)
            left=get(c,h,"/api/notifications")["notifications"]
            self.assertTrue(any(x["id"]==second for x in left))
            self.assertFalse(any(x["id"]==first for x in left))
            with app.state.engine.tx() as tx:
                self.assertEqual(tx.execute("SELECT COUNT(*) FROM proactive_deadline_state").fetchone()[0],3)
                self.assertEqual(tx.execute("SELECT COUNT(*) FROM events WHERE kind='proactive_deadline'").fetchone()[0],3)

    def test_cancelled_goal_never_notifies_and_restore_disables(self):
        with tempfile.TemporaryDirectory() as temp:
            parent=Path(temp).resolve();root=parent/"source"
            maintenance.initialize_disposable(root)
            with running(root) as (c,h,app):
                due=(dt.datetime.now(UTC)+dt.timedelta(hours=1)).isoformat(timespec="seconds")
                gid,_=goal(c,h,due)
                # Disable recurring goal before approving proactive policy.
                cancelled=c.delete(f"/api/goals/{gid}",headers=h)
                self.assertEqual(cancelled.status_code,200,cancelled.text)
                policy(c,h)
                time.sleep(1.4)
                self.assertEqual(get(c,h,"/api/notifications")["counts"]["total"],0)
                # Real local notification via existing approved watch.
                w=post(c,h,"/api/event-watches",{"title":"Synthetic completion watch","event_kind":"task_completed","suggestion":"Review the completed local note","throttle_seconds":60})
                post(c,h,f"/api/event-watches/{w['id']}/approve",{"approval_hash":w["approval_hash"]})
                post(c,h,"/api/task",{"text":"note: Local durable notification"})
                notice=wait_for(lambda: next(iter(get(c,h,"/api/notifications?view=unread")["notifications"]),None))
                sid=notice["id"]
                claim=post(c,h,f"/api/notifications/{sid}/browser-claim",{"confirm":True})
                post(c,h,f"/api/notifications/{sid}/read")
            # Restore using existing supported encrypted backup API.
            dst=parent/"restored";archive=parent/"snapshot.paos"
            from local_agent.backup import create_backup, restore_backup
            receipt=create_backup(root,archive,passphrase="synthetic-backup-notification")
            restore_backup(archive,receipt["sha256"],dst,passphrase="synthetic-backup-notification")
            with running(dst) as (c,h,_):
                self.assertFalse(get(c,h,"/api/notifications/policy")["enabled"])
                item=get(c,h,"/api/notifications")["notifications"][0]
                self.assertTrue(item["read"])
                self.assertEqual(item["browser_status"],"unconfirmed")
                post(c,h,f"/api/notifications/{sid}/browser-ack",{"claim_id":claim["claim_id"],"shown":True},409)


if __name__=="__main__":unittest.main()
