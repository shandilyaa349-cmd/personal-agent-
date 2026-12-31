import hashlib,json,os,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.phone_store import encode
from local_agent.tests.test_phone_bridge import spki,sign,pinned_context

class MobileBackgroundTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);key=root/"fixture-key";key.write_text("x"*40)
        self.entered=threading.Event();self.release=threading.Event();self.calls=[]
        def draft(prompt,model):
            self.calls.append(prompt);self.entered.set();self.release.wait(10)
            return "Synthetic background response from test adapter."
        for patcher in (
            patch.dict(os.environ,{"PERSONAL_AGENT_LLAMA_MODEL":"synthetic-local-fixture","PERSONAL_AGENT_LLAMA_API_KEY_FILE":str(key),"PERSONAL_AGENT_OLLAMA_MODEL":""}),
            patch("local_agent.resource_report.system_memory",return_value={"available_bytes":2*1024**3,"source":"synthetic admission fixture"}),
            patch("local_agent.llama.draft",side_effect=draft)):
            patcher.start();self.addCleanup(patcher.stop)
        self.app=create_app(root/"data",enable_phone_bridge=True)
        self.bridge=self.app.state.phone_bridge;self.bridge.port=0
        self.owner=TestClient(self.app,base_url="http://127.0.0.1",client=("127.0.0.1",20000));self.owner.__enter__()
        self.addCleanup(self.owner.__exit__,None,None,None);self.addCleanup(self.release.set)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.ctx=pinned_context(self.bridge,self.bridge.pin)
        self.mobile=self.connection();self.addCleanup(self.mobile.close)
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.sid=self.owner.post("/api/sessions",headers=self.h,json={"title":"Phone background test"}).json()["id"]
        self.other=self.owner.post("/api/sessions",headers=self.h,json={"title":"Private other session"}).json()["id"]
        self.scope="chat.submit:"+self.sid;self.progress="chat_progress.read:"+self.sid;self.read="session.read:"+self.sid
    def connection(self):
        return httpx.Client(base_url=f"https://127.0.0.1:{self.bridge.port}",verify=self.ctx,trust_env=False,timeout=5)
    def pair(self,scopes):
        raw=spki(self.key)
        offer=self.owner.post("/api/phone-owner/offers",headers=self.h,json={"label":"Synthetic phone","public_key":encode(raw),"fingerprint":hashlib.sha256(raw).hexdigest(),"scopes":scopes,"confirm":True})
        self.assertEqual(offer.status_code,200,offer.text)
        packet=offer.json()
        pair=self.mobile.post("/api/phone/pair",json={"offer_id":packet["offer_id"],"signature":sign(self.key,packet)})
        self.assertEqual(pair.status_code,200,pair.text);return pair.json()["device_id"]
    def challenge(self,did,rid,text,scope=None):
        return self.mobile.post("/api/phone/chat/challenge",json={"device_id":did,"scope":scope or self.scope,"request_id":rid,"text":text})
    def send(self,did,rid,text):
        challenge=self.challenge(did,rid,text)
        self.assertEqual(challenge.status_code,200,challenge.text);packet=challenge.json()
        body={"device_id":did,"challenge_id":packet["challenge_id"],"signature":sign(self.key,packet),"text":text}
        return self.mobile.post("/api/phone/chat/execute",json=body),body
    def snapshot(self,client,did,operation):
        ch=client.post("/api/phone/challenge",json={"device_id":did,"operation":operation})
        self.assertEqual(ch.status_code,200,ch.text)
        packet=ch.json();r=client.post("/api/phone/execute",json={"device_id":did,"challenge_id":packet["challenge_id"],"signature":sign(self.key,packet)})
        self.assertEqual(r.status_code,200,r.text);return r.json()["result"]
    def wait_state(self,client,did,state):
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            jobs=self.snapshot(client,did,self.progress)["jobs"]
            if jobs and jobs[-1]["state"]==state:return jobs[-1]
            time.sleep(.2)
        self.fail("Background state not observed: "+state)
    def test_actual_tls_background_disconnect_reopen_and_exact_receipt(self):
        did=self.pair([self.scope,self.progress,self.read])
        rid="a"*32;text="Write a short fruit shipment note"
        with patch.object(self.app.state.engine,"_chat_memory_context",side_effect=AssertionError("Phone must not use global memory")):
            response,proof=self.send(did,rid,text)
        self.assertEqual(response.status_code,200,response.text);receipt=response.json()
        self.assertEqual(receipt["state"],"queued")
        self.assertTrue(self.entered.wait(5))
        self.assertEqual(self.snapshot(self.mobile,did,self.progress)["jobs"][0]["state"],"running")
        self.assertEqual(self.mobile.post("/api/phone/chat/execute",json=proof).status_code,401)
        dup,_=self.send(did,rid,text);self.assertEqual(dup.status_code,200);self.assertEqual(dup.json()["message_id"],receipt["message_id"])
        changed,_=self.send(did,rid,"Changed text");self.assertEqual(changed.status_code,409)
        self.assertEqual(self.challenge(did,"b"*32,text,"chat.submit:"+self.other).status_code,403)
        self.mobile.close() # simulated mobile screen/socket disappearing: laptop process stays alive
        self.release.set()
        with self.connection() as reopened:
            done=self.wait_state(reopened,did,"completed")
            self.assertEqual(done["message_id"],receipt["message_id"])
            data=self.snapshot(reopened,did,self.read)
            self.assertEqual(len(data["messages"]),2)
            self.assertEqual(data["messages"][0]["text"],text)
            self.assertEqual(data["messages"][1]["text"],"Synthetic background response from test adapter.")
            self.assertEqual(set(data),{"id","title","archived","created_at","updated_at","messages","message_limit"})
        self.assertEqual(len(self.calls),1)
        with self.app.state.engine.tx() as c:
            job=c.execute("SELECT * FROM phone_chat_jobs").fetchone();self.assertIsNone(job["prompt"])
            self.assertNotIn(text.encode(),self.app.state.engine.db.read_bytes())
    def test_tamper_and_revocation_withhold_late_reply(self):
        did=self.pair([self.scope,self.progress,self.read])
        text="Write a short note";rid="c"*32
        ch=self.challenge(did,rid,text).json()
        proof={"device_id":did,"challenge_id":ch["challenge_id"],"signature":sign(self.key,ch),"text":"Different note"}
        self.assertEqual(self.mobile.post("/api/phone/chat/execute",json=proof).status_code,403)
        response,_=self.send(did,rid,text);self.assertEqual(response.status_code,200)
        self.assertTrue(self.entered.wait(5))
        self.assertEqual(self.owner.delete("/api/phone-owner/devices/"+did,headers=self.h).status_code,200)
        self.release.set()
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            data=self.owner.get("/api/sessions/"+self.sid,headers=self.h).json()
            if data["messages"][0]["status"]=="interrupted":break
            time.sleep(.2)
        self.assertEqual(len(data["messages"]),1);self.assertEqual(data["messages"][0]["status"],"interrupted")
        self.assertEqual(self.mobile.post("/api/phone/challenge",json={"device_id":did,"operation":self.progress}).status_code,401)

    def test_stop_then_resume_does_not_reanimate_background_turn(self):
        did=self.pair([self.scope,self.progress,self.read])
        response,_=self.send(did,"e"*32,"Draft a brief project note")
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(self.entered.wait(5))
        self.assertEqual(self.owner.post("/api/stop",headers=self.h).status_code,200)
        self.assertEqual(self.owner.post("/api/resume",headers=self.h).status_code,200)
        self.release.set()
        done=self.wait_state(self.mobile,did,"interrupted")
        self.assertEqual(done["message_id"],response.json()["message_id"])
        data=self.snapshot(self.mobile,did,self.read)
        self.assertEqual(len(data["messages"]),1)
        self.assertEqual(data["messages"][0]["status"],"interrupted")

    def test_exact_grant_required_and_sensitive_text_refused(self):
        raw=spki(self.key)
        incomplete=self.owner.post("/api/phone-owner/offers",headers=self.h,json={"label":"Synthetic phone","public_key":encode(raw),"fingerprint":hashlib.sha256(raw).hexdigest(),"scopes":[self.scope,self.read],"confirm":True})
        self.assertEqual(incomplete.status_code,400)
        did=self.pair([self.scope,self.progress,self.read])
        self.assertEqual(self.challenge(did,"f"*32,"Ask for password").status_code,400)
        self.assertEqual(self.challenge(did,"f"*32,"first\nline").status_code,400)
        self.assertFalse(self.entered.is_set())
if __name__=="__main__":unittest.main()
