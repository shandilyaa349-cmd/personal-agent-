"""Real Windows/local TLS tests with synthetic data and separate P-256 device key."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import ssl
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from local_agent.app import create_app
from local_agent.phone_bridge import PORT, ENDPOINT, PhoneBridge
from local_agent.phone_store import encode, decode, PAIR_TTL, REQUEST_TTL


def spki(key):
    return key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)


def sign(key, packet):
    return encode(key.sign(decode(packet["message"],1,4096),ec.ECDSA(hashes.SHA256())))


def pinned_context(bridge,pin):
    # Only the exact self-signed public cert is trusted, no system CA store or
    # disabled hostname validation. Check the DER pin on a real TLS handshake
    # before sending application traffic.
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version=ssl.TLSVersion.TLSv1_2
    ctx.load_verify_locations(cadata=bridge.cert_pem.decode("ascii"))
    with socket.create_connection(("127.0.0.1",bridge.port),timeout=3) as wire:
        with ctx.wrap_socket(wire,server_hostname="127.0.0.1") as tls:
            if hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()!=pin:
                raise ssl.SSLCertVerificationError("Pinned certificate mismatch")
    return ctx


class PhoneBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.app=create_app(self.root,enable_phone_bridge=True)
        self.bridge=self.app.state.phone_bridge
        self.bridge.port=0  # isolated OS-assigned test port; production fixed 18787
        self.owner=TestClient(self.app,base_url="http://127.0.0.1",client=("127.0.0.1",20000))
        self.owner.__enter__()
        self.addCleanup(self.owner.__exit__,None,None,None)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.ctx=pinned_context(self.bridge,self.bridge.pin)
        self.mobile=httpx.Client(base_url=f"https://127.0.0.1:{self.bridge.port}",verify=self.ctx,
                                trust_env=False,timeout=4)
        self.addCleanup(self.mobile.close)
        self.key=ec.generate_private_key(ec.SECP256R1())
        self.now=2000000000
        self.bridge.store.clock=lambda:self.now

    def post(self,path,body):
        return self.owner.post(path,headers=self.h,json=body)

    def offer(self,scopes=None,key=None):
        raw=spki(key or self.key)
        body={"label":"Synthetic phone","public_key":encode(raw),"fingerprint":hashlib.sha256(raw).hexdigest(),
              "scopes":scopes or ["status.read"],"confirm":True}
        result=self.post("/api/phone-owner/offers",body)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.headers["cache-control"],"no-store")
        return result.json()

    def pair(self,off,key=None):
        return self.mobile.post("/api/phone/pair",json={"offer_id":off["offer_id"],"signature":sign(key or self.key,off)})

    def enrolled(self,scopes=None,key=None):
        r=self.pair(self.offer(scopes,key),key)
        self.assertEqual(r.status_code,200,r.text)
        self.assertNotIn(self.app.state.engine.token,r.text)
        return r.json()["device_id"]

    def challenge(self,did,operation="status.read"):
        return self.mobile.post("/api/phone/challenge",json={"device_id":did,"operation":operation})

    def execute(self,did,packet,key=None):
        return self.mobile.post("/api/phone/execute",json={"device_id":did,"challenge_id":packet["challenge_id"],
                              "signature":sign(key or self.key,packet)})

    def memory_offer(self,text,key=None,extra_scopes=None):
        raw=spki(key or self.key)
        scope="memory.submit:"+hashlib.sha256(text.encode("utf-8")).hexdigest()
        body={"label":"Synthetic remote task phone","public_key":encode(raw),
              "fingerprint":hashlib.sha256(raw).hexdigest(),"scopes":[scope,*(extra_scopes or [])],
              "confirm":True,"memory_text":text}
        response=self.post("/api/phone-owner/offers",body)
        self.assertEqual(response.status_code,200,response.text)
        paired=self.pair(response.json(),key)
        self.assertEqual(paired.status_code,200,paired.text)
        self.assertNotIn(text,paired.text)
        return scope,paired.json()["device_id"],body

    def task_challenge(self,did,scope,text):
        return self.mobile.post("/api/phone/task/challenge",json={"device_id":did,"scope":scope,"text":text})

    def task_execute(self,did,packet,text,key=None):
        return self.mobile.post("/api/phone/task/execute",json={"device_id":did,"challenge_id":packet["challenge_id"],
            "signature":sign(key or self.key,packet),"text":text})

    def task_status_challenge(self,did,scope):
        return self.mobile.post("/api/phone/task/status/challenge",json={"device_id":did,"scope":scope})

    def task_status(self,did,packet,key=None):
        return self.mobile.post("/api/phone/task/status/execute",json={"device_id":did,"challenge_id":packet["challenge_id"],
            "signature":sign(key or self.key,packet)})

    def test_actual_remote_encrypted_memory_exact_grant_and_status_receipt(self):
        text="Synthetic phone approved local memory"
        scope,did,body=self.memory_offer(text,extra_scopes=["status.read"])
        other=ec.generate_private_key(ec.SECP256R1())
        other_scope,other_id,_=self.memory_offer(text,other)
        self.assertEqual(other_scope,scope)
        self.assertEqual(self.challenge(did,scope).status_code,403)
        self.assertEqual(self.mobile.post("/api/phone/sync/challenge",json={"device_id":did,"reads":[{"operation":scope,"cursor":None}]}).status_code,403)
        before=self.task_status(did,self.task_status_challenge(did,scope).json())
        self.assertEqual(before.json(),{"scope":scope,"submitted":False})
        self.assertEqual(self.task_challenge(did,scope,text+" changed").status_code,403)
        packet=self.task_challenge(did,scope,text).json()
        claims=json.loads(decode(packet["message"],1,4096))
        self.assertEqual(claims["kind"],"task-submit")
        self.assertEqual(claims["scope"],scope)
        self.assertEqual(claims["certificate_sha256"],self.bridge.pin)
        self.assertEqual(self.task_status(did,packet).status_code,401)
        self.assertEqual(self.task_execute(did,packet,text+" changed").status_code,403)
        self.assertEqual(self.task_execute(did,packet,text,other).status_code,401)
        self.assertEqual(self.task_execute(other_id,packet,text,other).status_code,401)
        result=self.task_execute(did,packet,text)
        self.assertEqual(result.status_code,200,result.text)
        receipt=result.json()
        self.assertTrue(receipt["verified_encrypted_readback"])
        self.assertEqual(receipt["status"],"completed")
        self.assertEqual(receipt["content_sha256"],scope.split(":")[1])
        self.assertNotIn(text,result.text)
        self.assertNotIn(self.app.state.engine.token,result.text)
        self.assertEqual(self.task_execute(did,packet,text).status_code,401)
        self.assertEqual(self.task_challenge(did,scope,text).status_code,409)
        status_packet=self.task_status_challenge(did,scope).json()
        self.assertEqual(self.task_execute(did,status_packet,text).status_code,401)
        readback=self.task_status(did,status_packet)
        self.assertEqual(readback.json(),receipt)
        self.assertEqual(self.task_status(did,status_packet).status_code,401)
        self.assertEqual(self.task_status(other_id,self.task_status_challenge(other_id,scope).json(),other).json(),
                         {"scope":scope,"submitted":False})
        engine=self.app.state.engine
        with engine.tx() as c:
            memory=c.execute("SELECT * FROM memory WHERE id=?",(receipt["task_id"],)).fetchone()
            self.assertIsNotNone(memory)
            self.assertNotEqual(memory["text"],text.encode())
            self.assertEqual(engine.dec(memory["text"]),text)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM phone_submissions").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM tasks WHERE id=? AND status='completed'",(receipt["task_id"],)).fetchone()[0],1)
        self.assertEqual(self.challenge(did,"job.read:"+receipt["task_id"]).status_code,403)

    def test_remote_owner_confirmation_and_expiry_stop_revocation(self):
        text="Synthetic task never executed"
        scope="memory.submit:"+hashlib.sha256(text.encode()).hexdigest()
        raw=spki(self.key)
        body={"label":"Synthetic","public_key":encode(raw),"fingerprint":hashlib.sha256(raw).hexdigest(),
              "scopes":[scope],"confirm":True}
        self.assertEqual(self.post("/api/phone-owner/offers",body).status_code,400)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"memory_text":text+" changed"}).status_code,400)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"memory_text":"password 1234"}).status_code,400)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"memory_text":text,"confirm":False}).status_code,409)
        scope,did,_=self.memory_offer(text)
        challenge=self.task_challenge(did,scope,text).json()
        self.now+=REQUEST_TTL
        self.assertEqual(self.task_execute(did,challenge,text).status_code,401)
        challenge=self.task_challenge(did,scope,text).json()
        status=self.task_status_challenge(did,scope).json()
        self.post("/api/stop",{})
        self.assertEqual(self.task_execute(did,challenge,text).status_code,409)
        self.assertEqual(self.task_status(did,status).status_code,409)
        self.post("/api/resume",{})
        self.assertEqual(self.task_execute(did,challenge,text).status_code,401)
        self.assertEqual(self.task_status(did,status).status_code,401)
        challenge=self.task_challenge(did,scope,text).json()
        status=self.task_status_challenge(did,scope).json()
        self.assertEqual(self.owner.delete("/api/phone-owner/devices/"+did,headers=self.h).status_code,200)
        self.assertEqual(self.task_execute(did,challenge,text).status_code,401)
        self.assertEqual(self.task_status(did,status).status_code,401)
        with self.app.state.engine.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM phone_submissions").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM memory").fetchone()[0],0)

    def test_remote_concurrent_different_nonces_only_one_actual_task(self):
        text="Synthetic concurrent remote memory"
        scope,did,_=self.memory_offer(text)
        packets=[self.task_challenge(did,scope,text).json() for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda packet:self.task_execute(did,packet,text).status_code,packets))
        self.assertEqual(sorted(results),[200,409])
        self.assertEqual(self.task_execute(did,packets[0],text).status_code,401)
        self.assertEqual(self.task_execute(did,packets[1],text).status_code,401)
        with self.app.state.engine.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM phone_submissions").fetchone()[0],1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM memory").fetchone()[0],1)

    def test_remote_failed_readback_rolls_back_partial_write_and_spends_grant(self):
        from unittest.mock import patch
        text="Synthetic failed encrypted readback"
        scope,did,_=self.memory_offer(text)
        packet=self.task_challenge(did,scope,text).json()
        engine=self.app.state.engine
        def wrong(c,task_id):
            c.execute("INSERT INTO memory(id,text,created_at,updated_at) VALUES(?,?,?,?)",
                      (task_id,engine.enc("Different fixture"),"test","test"))
            c.execute("UPDATE tasks SET status='completed' WHERE id=?",(task_id,))
        with patch.object(engine,"_execute",side_effect=wrong):
            response=self.task_execute(did,packet,text)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["status"],"failed")
        self.assertFalse(response.json()["verified_encrypted_readback"])
        self.assertEqual(self.task_challenge(did,scope,text).status_code,409)
        with engine.tx() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM memory").fetchone()[0],0)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM phone_submissions").fetchone()[0],1)

    def test_actual_tls_pin_and_proof_then_replay(self):
        self.assertEqual(PORT,18787)
        self.assertEqual(ENDPOINT,"https://127.0.0.1:18787")
        self.assertTrue(self.bridge.active())
        self.assertEqual(self.bridge.socket.getsockname()[0],"127.0.0.1")
        self.assertEqual(list(self.root.glob("phone-tls-*")),[])
        status=self.owner.get("/api/phone-owner/status",headers=self.h).json()
        self.assertTrue(status["active"])
        self.assertEqual(status["certificate_sha256"],self.bridge.pin)
        with self.assertRaises(ssl.SSLCertVerificationError):
            pinned_context(self.bridge,"0"*64)
        off=self.offer()
        claims=json.loads(decode(off["message"],1,4096))
        self.assertEqual(off["certificate_sha256"],claims["certificate_sha256"])
        self.assertEqual(off["endpoint"],claims["endpoint"])
        self.assertEqual(claims["fingerprint"],hashlib.sha256(spki(self.key)).hexdigest())
        self.assertEqual(self.pair(off,ec.generate_private_key(ec.SECP256R1())).status_code,401)
        modified={**claims,"scopes":["session.read:"+"a"*32]}
        self.assertEqual(self.pair({**off,"message":encode(json.dumps(modified).encode())}).status_code,401)
        pair=self.pair(off)
        self.assertEqual(pair.status_code,200,pair.text)
        self.assertEqual(self.pair(off).status_code,401)
        did=pair.json()["device_id"]
        proof=self.challenge(did).json()
        payload=json.loads(decode(proof["message"],1,4096))
        self.assertEqual(payload["certificate_sha256"],self.bridge.pin)
        self.assertEqual(payload["operation"],"status.read")
        result=self.execute(did,proof)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.headers["cache-control"],"no-store")
        self.assertEqual(result.json()["result"],{"status":"ok","transport":"private-loopback-tls"})
        self.assertEqual(self.execute(did,proof).status_code,401)

    def test_exact_scopes_metadata_and_no_owner_routes(self):
        a=self.post("/api/sessions",{"title":"Synthetic allowed"}).json()["id"]
        b=self.post("/api/sessions",{"title":"Synthetic forbidden"}).json()["id"]
        engine=self.app.state.engine
        job=engine.submit("note: synthetic metadata only",None)["id"]
        with engine.tx() as c:
            event=c.execute("SELECT id FROM events ORDER BY rowid DESC LIMIT 1").fetchone()["id"]
        did=self.enrolled(["session.read:"+a,"job.read:"+job,"notification.read:"+event])
        for op in ("session.read:"+b,"job.read:"+"a"*32,"notification.read:"+"b"*32,"terminal.run","job.read","status.read"):
            self.assertEqual(self.challenge(did,op).status_code,403)
        for op,keys in (("job.read:"+job,{"id","kind","status","created_at","due_at"}),
                        ("notification.read:"+event,{"id","kind","created_at"})):
            response=self.execute(did,self.challenge(did,op).json()).json()["result"]
            self.assertEqual(set(response),keys)
        session=self.execute(did,self.challenge(did,"session.read:"+a).json()).json()["result"]
        self.assertEqual(session["id"],a)
        self.assertNotIn("Synthetic forbidden",json.dumps(session))
        self.assertEqual(self.mobile.get("/api/dashboard").status_code,404)
        self.assertEqual(self.mobile.get("/api/phone-owner/devices").status_code,404)
        self.assertEqual(self.mobile.post("/api/sessions",json={"title":"Not allowed"}).status_code,404)
        self.assertEqual(self.mobile.post("/api/phone/challenge",headers=self.h,json={"device_id":did,"operation":"status.read"}).status_code,403)
        self.assertEqual(self.mobile.post("/api/phone/challenge",headers={"Origin":"https://evil.test"},json={"device_id":did,"operation":"status.read"}).status_code,403)
        self.assertEqual(self.mobile.post("/api/phone/challenge",headers={"X-Forwarded-For":"127.0.0.1"},json={"device_id":did,"operation":"status.read"}).status_code,403)
        self.assertEqual(self.mobile.post("/api/phone/challenge",headers={"Host":"evil.test"},json={"device_id":did,"operation":"status.read"}).status_code,403)
        self.assertEqual(self.mobile.post("/api/phone/challenge",json={"device_id":did,"operation":"a"*5000}).status_code,413)
        with httpx.Client(base_url=f"http://127.0.0.1:{self.bridge.port}",trust_env=False,timeout=2) as clear:
            with self.assertRaises(httpx.HTTPError):
                clear.post("/api/phone/challenge",json={"device_id":did,"operation":"status.read"})

    def test_owner_auth_confirm_expiry_stop_revocation(self):
        raw=spki(self.key)
        body={"label":"Synthetic","public_key":encode(raw),"fingerprint":hashlib.sha256(raw).hexdigest(),
              "scopes":["status.read"],"confirm":True}
        self.assertEqual(self.owner.post("/api/phone-owner/offers",json=body).status_code,401)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"confirm":False}).status_code,409)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"fingerprint":"0"*64}).status_code,400)
        self.assertEqual(self.post("/api/phone-owner/offers",{**body,"scopes":["job.read:*"]}).status_code,400)
        offer=self.offer()
        self.now+=PAIR_TTL
        self.assertEqual(self.pair(offer).status_code,401)
        did=self.enrolled()
        proof=self.challenge(did).json()
        self.now+=REQUEST_TTL
        self.assertEqual(self.execute(did,proof).status_code,401)
        proof=self.challenge(did).json()
        self.post("/api/stop",{})
        self.assertEqual(self.execute(did,proof).status_code,409)
        self.post("/api/resume",{})
        self.assertEqual(self.execute(did,proof).status_code,401)
        proof=self.challenge(did).json()
        self.assertEqual(self.owner.delete("/api/phone-owner/devices/"+did,headers=self.h).status_code,200)
        self.assertEqual(self.execute(did,proof).status_code,401)
        self.assertEqual(self.challenge(did).status_code,401)
        self.assertTrue(self.owner.get("/api/phone-owner/devices",headers=self.h).json()["devices"][0]["revoked"])

    def test_cross_device_wrong_signature_atomic_replay_and_listener_stop(self):
        other=ec.generate_private_key(ec.SECP256R1())
        a=self.enrolled()
        b=self.enrolled(key=other)
        proof=self.challenge(a).json()
        self.assertEqual(self.execute(a,proof,other).status_code,401)
        self.assertEqual(self.execute(b,proof,other).status_code,401)
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses=list(pool.map(lambda _:self.execute(a,proof).status_code,range(2)))
        self.assertEqual(sorted(statuses),[200,401])
        self.bridge.stop()
        self.assertFalse(self.bridge.active())
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1",self.bridge.port),timeout=1)

    def sync_challenge(self,did,reads):
        return self.mobile.post("/api/phone/sync/challenge",json={"device_id":did,"reads":reads})

    def sync_execute(self,did,packet,key=None):
        return self.mobile.post("/api/phone/sync/execute",json={
            "device_id":did,"challenge_id":packet["challenge_id"],"signature":sign(key or self.key,packet)})

    def sync(self,did,reads,key=None):
        c=self.sync_challenge(did,reads)
        self.assertEqual(c.status_code,200,c.text)
        r=self.sync_execute(did,c.json(),key)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()["results"]

    def test_sync_actual_tls_delta_snapshots_and_unchanged(self):
        a=self.post("/api/sessions",{"title":"Synthetic allowed"}).json()["id"]
        job=self.post("/api/task",{"text":"remind me in 60 minutes: Synthetic task"}).json()["id"]
        with self.app.state.engine.tx() as c:
            event=c.execute("SELECT id FROM events ORDER BY rowid DESC LIMIT 1").fetchone()["id"]
        permitted=["notification.read:"+event,"session.read:"+a,"job.read:"+job,"status.read"]
        did=self.enrolled(permitted)
        reads=[{"operation":op,"cursor":None} for op in reversed(permitted)]
        first=self.sync(did,reads)
        self.assertEqual([r["operation"] for r in first],sorted(permitted))
        self.assertTrue(all(r["changed"] and r["result"] is not None for r in first))
        self.assertTrue(all(len(r["cursor"])==64 for r in first))
        cursors=[{"operation":r["operation"],"cursor":r["cursor"]} for r in first]
        second=self.sync(did,cursors)
        self.assertTrue(all(not r["changed"] and r["result"] is None for r in second))
        self.assertEqual([r["cursor"] for r in second],[r["cursor"] for r in first])
        self.assertEqual(self.post("/api/sessions/"+a+"/rename",{"title":"Synthetic changed"}).status_code,200)
        self.assertEqual(self.post("/api/tasks/"+job+"/cancel",{}).status_code,200)
        third=self.sync(did,cursors)
        changed={r["operation"]:r for r in third if r["changed"]}
        self.assertEqual(set(changed),{"session.read:"+a,"job.read:"+job})
        self.assertEqual(changed["session.read:"+a]["result"]["title"],"Synthetic changed")
        self.assertEqual(changed["job.read:"+job]["result"]["status"],"cancelled")
        self.assertEqual(set(changed["job.read:"+job]["result"]),{"id","kind","status","created_at","due_at"})
        self.assertNotIn("Synthetic task",json.dumps(changed["job.read:"+job]))
        # Activity notification scope is one exact metadata snapshot; task status
        # change does not implicitly grant the new event or its message.
        self.assertFalse(next(r for r in third if r["operation"].startswith("notification.read"))["changed"])
        current=[{"operation":r["operation"],"cursor":r["cursor"]} for r in third]
        self.assertEqual(self.owner.delete("/api/sessions/"+a+"?confirm=true",headers=self.h).status_code,200)
        deleted=self.sync(did,current)
        item=next(r for r in deleted if r["operation"]=="session.read:"+a)
        self.assertTrue(item["changed"])
        self.assertEqual(item["result"],{"status":"resource_unavailable"})

    def test_objective_artifact_scoped_sync_actual_host_work_and_metadata_only(self):
        body={"title":"Private objective title","steps":[{"id":"private_stage","role":"document",
            "args":{"kind":"note","text":"Private objective arguments"},"depends_on":[]}]}
        obj=self.post("/api/objectives",body).json()
        rid=obj["id"]
        artifact=self.post("/api/task",{"text":"document: Private artifact title\nPrivate artifact body"}).json()["id"]
        other_obj=self.post("/api/objectives",{"prompt":"note: Separate private objective"}).json()["id"]
        other_artifact=self.post("/api/task",{"text":"document: Other private title\nOther private body"}).json()["id"]
        o,a="objective.read:"+rid,"artifact.read:"+artifact
        did=self.enrolled([o,a])
        for denied in ["objective.read:"+other_obj,"artifact.read:"+other_artifact,"objective.read:*","artifact.download:"+artifact]:
            self.assertEqual(self.challenge(did,denied).status_code,403)
        single=self.execute(did,self.challenge(did,o).json())
        self.assertEqual(single.status_code,200,single.text)
        self.assertEqual(single.json()["result"]["status"],"awaiting_approval")
        first=self.sync(did,[{"operation":o,"cursor":None},{"operation":a,"cursor":None}])
        by={r["operation"]:r for r in first}
        self.assertEqual(set(by[o]["result"]),{"id","status","progress","updated_at"})
        self.assertEqual(by[o]["result"]["progress"],{"total":1,"completed":0,"failed":0})
        self.assertEqual(set(by[a]["result"]),{"id","status","mime_type","size","created_at"})
        self.assertEqual(by[a]["result"]["status"],"registered")
        self.assertGreater(by[a]["result"]["size"],0)
        for private in ("Private objective","private_stage","Private artifact",other_obj,other_artifact,"plan_hash","digest","path"):
            self.assertNotIn(private,json.dumps(first))
        self.assertEqual(self.post("/api/objectives/"+rid+"/approve",{"plan_hash":obj["plan_hash"]}).status_code,200)
        for _ in range(80):
            progress=self.owner.get("/api/objectives/"+rid,headers=self.h).json()
            if progress["status"]=="completed":
                break
            time.sleep(.1)
        self.assertEqual(progress["status"],"completed")
        cursors=[{"operation":r["operation"],"cursor":r["cursor"]} for r in first]
        changed={r["operation"]:r for r in self.sync(did,cursors)}
        self.assertTrue(changed[o]["changed"])
        self.assertEqual(changed[o]["result"]["progress"],{"total":1,"completed":1,"failed":0})
        self.assertFalse(changed[a]["changed"])
        self.assertIsNone(changed[a]["result"])
        proof=self.sync_challenge(did,cursors).json()
        self.assertEqual(self.sync_execute(did,proof).status_code,200)
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        proof=self.sync_challenge(did,cursors).json()
        self.assertEqual(self.owner.delete("/api/phone-owner/devices/"+did,headers=self.h).status_code,200)
        self.assertEqual(self.sync_execute(did,proof).status_code,401)

    def test_objective_artifact_scope_missing_resource_and_stop(self):
        key=spki(self.key)
        result=self.post("/api/phone-owner/offers",{"label":"Synthetic","public_key":encode(key),
            "fingerprint":hashlib.sha256(key).hexdigest(),"scopes":["objective.read:"+"0"*32],"confirm":True})
        self.assertEqual(result.status_code,404)
        objective=self.post("/api/objectives",{"prompt":"note: Synthetic cancelled objective"}).json()["id"]
        scope="objective.read:"+objective
        did=self.enrolled([scope])
        proof=self.sync_challenge(did,[{"operation":scope,"cursor":None}]).json()
        self.assertEqual(self.post("/api/stop",{}).status_code,200)
        self.assertEqual(self.sync_execute(did,proof).status_code,409)
        self.assertEqual(self.post("/api/resume",{}).status_code,200)
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        with self.app.state.engine.tx() as c:
            c.execute("DELETE FROM objective_steps WHERE run_id=?",(objective,))
            c.execute("DELETE FROM objective_runs WHERE id=?",(objective,))
        snapshot=self.execute(did,self.challenge(did,scope).json())
        self.assertEqual(snapshot.json()["result"],{"status":"resource_unavailable"})

    def test_sync_exact_grants_cursors_and_route_separation(self):
        a=self.post("/api/sessions",{"title":"Shared exact resource"}).json()["id"]
        b=self.post("/api/sessions",{"title":"Denied resource"}).json()["id"]
        op="session.read:"+a
        allowed=[{"operation":op,"cursor":None}]
        key2=ec.generate_private_key(ec.SECP256R1())
        d1=self.enrolled([op])
        d2=self.enrolled([op],key2)
        r1=self.sync(d1,allowed)[0]
        r2=self.sync(d2,[{"operation":op,"cursor":r1["cursor"]}],key2)[0]
        self.assertTrue(r2["changed"])
        self.assertNotEqual(r1["cursor"],r2["cursor"])
        self.assertEqual(self.sync_challenge(d1,allowed+[{"operation":"session.read:"+b,"cursor":None}]).status_code,403)
        self.assertEqual(self.sync_challenge(d1,allowed+allowed).status_code,400)
        self.assertEqual(self.sync_challenge(d1,[{"operation":op,"cursor":"bad"}]).status_code,400)
        self.assertEqual(self.sync_challenge(d1,[{"operation":"terminal.run","cursor":None}]).status_code,403)
        proof=self.sync_challenge(d1,allowed).json()
        claims=json.loads(decode(proof["message"],1,4096))
        self.assertEqual(claims["kind"],"sync")
        self.assertEqual(claims["reads"],allowed)
        claims["reads"]=[{"operation":op,"cursor":r1["cursor"]}]
        tampered={**proof,"message":encode(json.dumps(claims).encode())}
        self.assertEqual(self.sync_execute(d1,tampered).status_code,401)
        self.assertEqual(self.sync_execute(d2,proof,key2).status_code,401)
        self.assertEqual(self.execute(d1,proof).status_code,403)
        self.assertEqual(self.sync_execute(d1,proof).status_code,200)
        self.assertEqual(self.sync_execute(d1,proof).status_code,401)
        ordinary=self.challenge(d1,op).json()
        self.assertEqual(self.sync_execute(d1,ordinary).status_code,401)
        self.assertEqual(self.execute(d1,ordinary).status_code,200)

    def test_sync_expiry_stop_revocation_and_atomic_replay(self):
        did=self.enrolled()
        reads=[{"operation":"status.read","cursor":None}]
        proof=self.sync_challenge(did,reads).json()
        self.now+=REQUEST_TTL
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        proof=self.sync_challenge(did,reads).json()
        self.post("/api/stop",{})
        self.assertEqual(self.sync_challenge(did,reads).status_code,409)
        self.assertEqual(self.sync_execute(did,proof).status_code,409)
        self.post("/api/resume",{})
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        proof=self.sync_challenge(did,reads).json()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.sync_execute(did,proof).status_code,range(2)))
        self.assertEqual(sorted(results),[200,401])
        proof=self.sync_challenge(did,reads).json()
        self.assertEqual(self.owner.delete("/api/phone-owner/devices/"+did,headers=self.h).status_code,200)
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        self.assertEqual(self.sync_challenge(did,reads).status_code,401)

    def test_sync_real_byte_cap_no_partial_and_nonce_consumed(self):
        # Large but valid-size Unicode messages in synthetic test database.
        # 4 sessions x 20 messages x 2000 4-byte chars exceed 512 KiB.
        import uuid
        ids=[self.post("/api/sessions",{"title":"Synthetic large "+str(i)}).json()["id"] for i in range(4)]
        engine=self.app.state.engine
        with engine.tx() as c:
            for sid in ids:
                for _ in range(20):
                    c.execute("INSERT INTO chat_messages VALUES(?,?,?,?,?,?)",
                              (uuid.uuid4().hex,sid,"assistant",engine.enc(chr(0x1f642)*2000),"2026-12-30T00:00:00Z","completed"))
        scopes=["session.read:"+sid for sid in ids]
        did=self.enrolled(scopes)
        reads=[{"operation":op,"cursor":None} for op in scopes]
        ordinary=self.challenge(did,scopes[0]).json()
        too_large=self.execute(did,ordinary)
        self.assertEqual(too_large.status_code,413)
        self.assertEqual(self.execute(did,ordinary).status_code,401)
        proof=self.sync_challenge(did,reads).json()
        response=self.sync_execute(did,proof)
        self.assertEqual(response.status_code,413)
        self.assertNotIn("results",response.json())
        self.assertEqual(self.sync_execute(did,proof).status_code,401)
        proof=self.sync_challenge(did,reads[:1]).json()
        response=self.sync_execute(did,proof)
        self.assertEqual(response.status_code,200,response.text[:200])
        self.assertGreater(len(response.content),128*1024)
        self.assertLessEqual(len(response.content),512*1024)

    def test_tls_incomplete_body_deadline_and_encoding_denied(self):
        with socket.create_connection(("127.0.0.1",self.bridge.port),timeout=4) as raw:
            with self.ctx.wrap_socket(raw,server_hostname="127.0.0.1") as tls:
                tls.settimeout(5)
                tls.sendall((f"POST /api/phone/sync/challenge HTTP/1.1\r\nHost: 127.0.0.1:{self.bridge.port}\r\n"
                             "Content-Type: application/json\r\nContent-Length: 10\r\n\r\n{").encode())
                response=b""
                while b"\r\n\r\n" not in response:
                    chunk=tls.recv(4096)
                    if not chunk:
                        break
                    response+=chunk
                self.assertIn(b" 408 ",response.split(b"\r\n")[0])
                self.assertIn(b"connection: close",response.lower())
        self.assertEqual(self.mobile.post("/api/phone/sync/challenge",headers={"Content-Encoding":"gzip"},
                         json={"device_id":"a"*32,"reads":[{"operation":"status.read","cursor":None}]}).status_code,415)


    def test_cert_rotation_invalidates_prior_device(self):
        did=self.enrolled()
        proof=self.challenge(did).json()
        original=self.bridge.pin
        next_bridge=PhoneBridge(self.app.state.engine,self.bridge.sessions,test_port=0)
        next_bridge.start()
        try:
            self.assertNotEqual(original,next_bridge.pin)
            with self.assertRaises(ssl.SSLCertVerificationError):
                pinned_context(next_bridge,original)
            new_ctx=pinned_context(next_bridge,next_bridge.pin)
            with httpx.Client(base_url=f"https://127.0.0.1:{next_bridge.port}",verify=new_ctx,trust_env=False) as new:
                denied=new.post("/api/phone/execute",json={"device_id":did,"challenge_id":proof["challenge_id"],"signature":sign(self.key,proof)})
                self.assertEqual(denied.status_code,401)
            self.assertTrue(next_bridge.store.devices()["devices"][0]["revoked"])
        finally:
            next_bridge.stop()


class PhoneDisabledTests(unittest.TestCase):
    def test_disabled_no_phone_server(self):
        with tempfile.TemporaryDirectory() as td:
            app=create_app(Path(td))
            self.assertIsNone(app.state.phone_bridge)
            owner=TestClient(app,base_url="http://127.0.0.1",client=("127.0.0.1",1234))
            h={"Authorization":"Bearer "+app.state.engine.token}
            self.assertEqual(owner.get("/api/phone-owner/status",headers=h).json(),
                             {"enabled":False,"active":False,"endpoint":None,"certificate_sha256":None,
                              "transport":"disabled","requires_fresh_pairing":True})
            self.assertEqual(owner.get("/api/phone-owner/devices",headers=h).status_code,503)
            self.assertNotIn("/api/phone/pair",[getattr(route,"path",None) for route in app.routes])


if __name__=="__main__":
    unittest.main()
