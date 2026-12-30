"""Real Windows/local TLS tests with synthetic data and separate P-256 device key."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import socket
import ssl
import tempfile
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
