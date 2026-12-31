"""Real local ASGI and loopback HTTP fixture acceptance; never starts an AI model."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.model_daily_usage import DEFAULT_ALLOWANCE


class ProviderFixture:
    def __init__(self):
        self._lock=threading.Lock()
        self.requests=[]
        self.fail_next=False
        self.omit_usage=False
        outer=self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass

            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with outer._lock:
                    outer.requests.append((self.path,data["max_tokens"],bool(data["stream"])))
                    fail=outer.fail_next
                    outer.fail_next=False
                    omit=outer.omit_usage
                assert self.path=="/v1/chat/completions"
                assert self.headers.get("Authorization")=="Bearer "+"x"*40
                if fail:
                    body=b"{}"
                    self.send_response(500)
                    kind="application/json"
                elif data["stream"]:
                    usage={"choices":[],"usage":{"prompt_tokens":8,"completion_tokens":4,"total_tokens":12}}
                    lines=[{"choices":[{"delta":{"content":"A short local fixture answer."}}]}]
                    if not omit:lines.append(usage)
                    body=("".join("data: "+json.dumps(packet)+"\n\n" for packet in lines)+"data: [DONE]\n\n").encode()
                    self.send_response(200)
                    kind="text/event-stream"
                else:
                    packet={"choices":[{"message":{"content":json.dumps(["note: Fixture plan"]) if data.get("response_format") else "A short local fixture answer."}}]}
                    if not omit:packet["usage"]={"prompt_tokens":8,"completion_tokens":4,"total_tokens":12}
                    body=json.dumps(packet).encode()
                    self.send_response(200)
                    kind="application/json"
                self.send_header("Content-Type",kind)
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


class DailyModelUsageTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.provider=ProviderFixture()
        self.addCleanup(self.provider.close)
        key=self.root/"fixture.key"
        key.write_text("x"*40)
        env=patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"test-local","PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),
                                   "PERSONAL_AGENT_STREAM_LLAMA_PORT":str(self.provider.server.server_port),
                                   "PERSONAL_AGENT_OLLAMA_MODEL":""})
        env.start()
        self.addCleanup(env.stop)
        mem=patch("local_agent.resource_report.system_memory",return_value={"available_bytes":3*1024**3,"source":"fixture"})
        mem.start()
        self.addCleanup(mem.stop)
        self.app=create_app(self.root/"data")
        self.client=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.path="/api/resources/model-usage"
        self.base={"text":"Summarize a synthetic orchard.","max_output_tokens":16,"max_seconds":4,"max_context_chars":500,
                   "max_storage_bytes":0,"paid_ceiling_minor_units":0,"confirm":True}

    def summary(self,client=None):
        r=(client or self.client).get(self.path,headers=self.h)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def cap(self,amount):
        r=self.client.put(self.path,headers=self.h,json={"requested_output_allowance":amount,"confirm":True})
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def draft(self,client=None,**overrides):
        return (client or self.client).post("/api/resources/bounded-draft",headers=self.h,json={**self.base,**overrides})

    def test_daily_reservation_failure_and_unknown_are_not_refunded(self):
        self.assertEqual(self.summary()["requested_output_allowance"],DEFAULT_ALLOWANCE)
        self.cap(48)
        first=self.draft()
        self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()["usage"]["output_tokens"],4)
        self.provider.fail_next=True
        second=self.draft()
        self.assertEqual(second.status_code,409,second.text)
        self.provider.omit_usage=True
        third=self.draft()
        self.assertEqual(third.status_code,200,third.text)
        self.assertIsNone(third.json()["usage"]["output_tokens"])
        fourth=self.draft()
        self.assertEqual(fourth.status_code,503,fourth.text)
        self.assertEqual(self.provider.requests,[("/v1/chat/completions",16,False)]*3)
        report=self.summary()
        self.assertEqual(report["requested_output_reserved"],48)
        self.assertEqual(report["requested_output_remaining"],0)
        self.assertEqual(report["paid_ceiling_minor_units"],0)
        self.assertFalse(report["external_telemetry"])
        self.assertFalse(report["contains_prompt_or_response"])
        d=report["roles"]["draft"]
        for name,value in (("completed",2),("failed",1),("reservations",3),("reported_output_tokens",4),
                           ("reported_prompt_tokens",8),("reported_total_tokens",12),("budget_deferred",1),
                           ("settled_without_reported_output",2),("unsettled_reservations",0)):
            self.assertEqual(d[name],value,(name,d))
        # Display-only exact arithmetic remains usable and does not consume model allowance.
        exact=self.draft(text="Calculate 15 + 29")
        self.assertEqual(exact.status_code,200,exact.text)
        self.assertEqual(exact.json()["execution_kind"],"local_calculation")
        self.assertEqual(self.summary()["requested_output_reserved"],48)
        self.assertEqual(len(self.provider.requests),3)
        with self.app.state.engine.tx() as c:
            rows=c.execute("SELECT key,value FROM settings WHERE key LIKE 'model_daily_v1_%'").fetchall()
            self.assertTrue(rows)
            self.assertTrue(all(type(row[1]) is int for row in rows))
            self.assertNotIn(self.base["text"],str([tuple(row) for row in rows]))
            self.assertNotIn("test-local",str([tuple(row) for row in rows]))

    def test_confirmation_auth_and_restart_keep_allowance(self):
        self.assertEqual(self.client.get(self.path).status_code,401)
        self.assertEqual(self.client.put(self.path,json={"requested_output_allowance":16,"confirm":True}).status_code,401)
        self.assertEqual(self.client.put(self.path,headers=self.h,json={"requested_output_allowance":16,"confirm":False}).status_code,400)
        self.assertEqual(self.client.put(self.path,headers=self.h,json={"requested_output_allowance":"16","confirm":True}).status_code,400)
        self.cap(16)
        self.assertEqual(self.draft().status_code,200)
        other=TestClient(create_app(self.root/"data"))
        self.assertEqual(self.summary(other)["requested_output_remaining"],0)
        self.assertEqual(self.draft(other).status_code,503)
        self.assertEqual(len(self.provider.requests),1)
        budget=other.get("/api/resources/model-budget",headers=self.h).json()
        self.assertEqual(budget["daily_usage"]["requested_output_reserved"],16)
        self.assertEqual(self.client.post("/api/stop",headers=self.h).status_code,200)
        self.assertEqual(self.client.put(self.path,headers=self.h,json={"requested_output_allowance":32,"confirm":True}).status_code,409)

    def test_two_independent_app_connections_cannot_oversubscribe(self):
        self.cap(16)
        other=TestClient(create_app(self.root/"data"))
        barrier=threading.Barrier(2)
        def invoke(client):
            barrier.wait(timeout=5)
            return self.draft(client).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(invoke,(self.client,other)))
        self.assertEqual(sorted(results),[200,503],results)
        self.assertEqual(len(self.provider.requests),1)
        report=self.summary()
        self.assertEqual(report["requested_output_reserved"],16)
        self.assertEqual(report["roles"]["draft"]["budget_deferred"],1)
        self.assertEqual(report["roles"]["draft"]["completed"],1)

    def test_stream_uses_same_allowance_and_reports_provider_receipt(self):
        self.cap(16)
        r=self.client.put("/api/resources/model-budget",headers=self.h,
                          json={"max_output_tokens":16,"max_seconds":8,"max_context_chars":500,"confirm":True})
        self.assertEqual(r.status_code,200,r.text)
        sid=self.client.post("/api/sessions",headers=self.h,json={"title":"Local fixture"}).json()["id"]
        uri="/api/sessions/"+sid+"/stream"
        streamed=self.client.post(uri,headers=self.h,json={"text":"Brief fixture reply"})
        self.assertEqual(streamed.status_code,200,streamed.text)
        self.assertIn('"completed"',streamed.text)
        self.assertEqual(self.provider.requests,[("/v1/chat/completions",16,True)])
        denied=self.client.post(uri,headers=self.h,json={"text":"Another brief fixture reply"})
        self.assertEqual(denied.status_code,200,denied.text)
        self.assertIn("resource_deferred",denied.text)
        self.assertEqual(len(self.provider.requests),1)
        row=self.summary()["roles"]["stream"]
        self.assertEqual(row["completed"],1)
        self.assertEqual(row["reported_output_tokens"],4)
        self.assertEqual(row["budget_deferred"],1)

    def test_planning_and_reviewed_specialists_share_daily_cap(self):
        self.cap(32)
        r=self.client.put("/api/resources/model-budget",headers=self.h,
                          json={"max_output_tokens":16,"max_seconds":8,"max_context_chars":1200,"confirm":True})
        self.assertEqual(r.status_code,200,r.text)
        plan=self.client.post("/api/plan",headers=self.h,json={"text":"Please formulate my next step"})
        self.assertEqual(plan.status_code,200,plan.text)
        self.assertFalse(plan.json()["executed"])
        self.assertEqual(self.summary()["roles"]["planning"]["reserved_output_tokens"],16)
        with TestClient(self.app) as active:
            def objective(role):
                body={"title":"Synthetic reviewed stage","steps":[{"id":"check","role":role,
                       "args":{"question":"Compare three fixture choices"},"depends_on":[]}]}
                created=active.post("/api/objectives",headers=self.h,json=body)
                self.assertEqual(created.status_code,200,created.text)
                row=created.json()
                r=active.post("/api/objectives/"+row["id"]+"/approve",headers=self.h,json={"plan_hash":row["plan_hash"]})
                self.assertEqual(r.status_code,200,r.text)
                return row["id"]
            rid=objective("model_analyst")
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                row=active.get("/api/objectives/"+rid,headers=self.h).json()
                if row["state"]=="completed":break
                time.sleep(.1)
            self.assertEqual(row["state"],"completed",row)
            stats=self.summary(active)
            self.assertEqual(stats["roles"]["model_analyst"]["reported_output_tokens"],4)
            self.assertEqual(stats["requested_output_remaining"],0)
            second=objective("model_critic")
            deadline=time.monotonic()+8
            while time.monotonic()<deadline:
                row=active.get("/api/objectives/"+second,headers=self.h).json()
                if row["steps"][0]["state"]=="retry":break
                time.sleep(.1)
            self.assertEqual(row["steps"][0]["state"],"retry",row)
            self.assertEqual(row["steps"][0]["attempts"],0)
            with self.app.state.engine.tx() as c:
                next_try=c.execute("SELECT next_try FROM objective_steps WHERE run_id=?",(second,)).fetchone()[0]
            self.assertGreater(next_try-time.time(),30)
            self.assertEqual(self.summary(active)["roles"]["model_critic"]["budget_deferred"],1)
            self.assertEqual(active.post("/api/objectives/"+second+"/cancel",headers=self.h).status_code,200)
        self.assertEqual(self.provider.requests,[("/v1/chat/completions",16,False),("/v1/chat/completions",16,True)])

    def test_utc_rollover_and_backward_clock_guard(self):
        ledger=self.app.state.model_daily_usage
        clock=[datetime(2027,1,2,23,59,tzinfo=timezone.utc)]
        ledger.utc_clock=lambda:clock[0]
        self.cap(16)
        self.assertEqual(self.draft().status_code,200)
        clock[0]=datetime(2027,1,2,10,0,tzinfo=timezone.utc)
        self.assertEqual(self.draft().status_code,503)
        clock[0]=datetime(2027,1,1,23,59,tzinfo=timezone.utc)
        self.assertTrue(self.summary()["utc_clock_rollback_guard"])
        self.assertEqual(self.draft().status_code,503)
        clock[0]=datetime(2027,1,3,0,0,tzinfo=timezone.utc)
        self.assertEqual(self.summary()["requested_output_remaining"],16)
        self.assertEqual(self.draft().status_code,200)
        self.assertEqual(self.summary()["utc_day"],"2027-01-03")
        self.assertEqual(self.summary()["roles"]["draft"]["completed"],1)
        self.assertEqual(len(self.provider.requests),2)

if __name__=="__main__":
    unittest.main()
