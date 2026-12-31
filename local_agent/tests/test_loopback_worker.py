import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from local_agent.loopback_worker import Client, mac, raw


class ActualWorkerProcess(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="paos-loopback-worker-")
        self.addCleanup(self.tmp.cleanup)
        # Linux tempfile roots may have only three path components (/tmp/name).
        # The production worker explicitly refuses broad directories. Exercise a
        # dedicated private child on every platform instead of weakening that guard.
        self.root=Path(self.tmp.name).resolve()/"private"
        self.root.mkdir(mode=0o700)
        self.key=secrets.token_bytes(32)
        self.process=None
        self.addCleanup(self.close)

    def start(self):
        source=str(Path(__file__).resolve().parents[2])
        code="import sys;sys.path.insert(0,"+repr(source)+");from pathlib import Path;from local_agent.loopback_worker import serve;serve(Path(sys.argv[1]),bytes.fromhex(sys.stdin.readline().strip()),0)"
        self.process=subprocess.Popen([sys.executable,"-c",code,str(self.root)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        self.process.stdin.write(self.key.hex()+"\n");self.process.stdin.flush()
        line=self.process.stdout.readline()
        self.assertTrue(line.startswith("READY "),line)
        self.port=int(line.split()[1]);self.client=Client(self.key,self.port)
        self.assertNotEqual(self.process.pid,os.getpid())

    def close(self):
        if self.process:
            if self.process.poll() is None:self.process.terminate()
            self.process.communicate(timeout=4)
            self.process=None

    def request(self,path,payload):
        # Real second terminal process; scoped key never passed in process args.
        source=str(Path(__file__).resolve().parents[2])
        code="import sys,json;sys.path.insert(0,"+repr(source)+");from local_agent.loopback_worker import Client;x=json.load(sys.stdin);print(json.dumps(Client(bytes.fromhex(x['key']),x['port']).request(x['path'],x['body'])))"
        result=subprocess.run([sys.executable,"-c",code],input=json.dumps({"key":self.key.hex(),"port":self.port,"path":path,"body":payload}),text=True,capture_output=True,timeout=6)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_restart_and_actual_work(self):
        self.start()
        p=self.request("/queue",{"kind":"checksum","text":"reviewed mango"})
        self.assertEqual(p["state"],"pending")
        self.close();self.start()
        self.assertEqual(self.request("/inspect",{"id":p["id"]})["state"],"pending")
        self.request("/approve",{"id":p["id"],"digest":p["digest"],"confirm":True})
        deadline=time.monotonic()+5
        while True:
            result=self.request("/inspect",{"id":p["id"]})
            if result["state"]=="completed":break
            self.assertLess(time.monotonic(),deadline)
        self.assertEqual(result["result"],{"sha256":hashlib.sha256(b"reviewed mango").hexdigest(),"bytes":14})
        self.close();self.start()
        self.assertEqual(self.request("/inspect",{"id":p["id"]}),result)
        q=self.request("/queue",{"kind":"checklist","text":"Verify\nReview"})
        self.request("/stop",{"confirm":True})
        self.close();self.start()
        self.assertEqual(self.request("/inspect",{"id":q["id"]})["state"],"cancelled")
        with self.assertRaises(ValueError):self.client.request("/approve",{"id":q["id"],"digest":q["digest"],"confirm":True})
        with self.assertRaises(ValueError):self.client.request("/queue",{"kind":"checksum","text":"new"})
        self.request("/resume",{"confirm":True})
        r=self.request("/queue",{"kind":"checklist","text":"Verify\nReview"})
        self.request("/approve",{"id":r["id"],"digest":r["digest"],"confirm":True})
        deadline=time.monotonic()+5
        while True:
            result=self.request("/inspect",{"id":r["id"]})
            if result["state"]=="completed":break
            self.assertLess(time.monotonic(),deadline)
        self.assertEqual(result["result"],{"items":[{"number":1,"text":"Verify","done":False},{"number":2,"text":"Review","done":False}]})

    def test_auth_replay_expiry_and_scope(self):
        self.start()
        with self.assertRaises(ValueError):Client(secrets.token_bytes(32),self.port).request("/queue",{"kind":"checksum","text":"safe"})
        with self.assertRaises(ValueError):self.client.request("/queue",{"kind":"shell","text":"safe"})
        with self.assertRaises(ValueError):self.client.request("/queue",{"kind":"checksum","text":"password sample"})
        path="/queue";body=raw({"kind":"checksum","text":"sample"})
        def signed(nonce,ts):
            signature=mac(self.key,b"request",path.encode(),ts.encode(),nonce.encode(),body)
            return Request(f"http://127.0.0.1:{self.port}"+path,data=body,method="POST",headers={"X-Nonce":nonce,"X-Time":ts,"X-Signature":signature})
        n=secrets.token_hex(16);t=str(int(time.time()))
        with urlopen(signed(n,t),timeout=4) as r:self.assertEqual(r.status,200)
        self.close();self.start()
        with self.assertRaises(HTTPError) as denial:urlopen(signed(n,t),timeout=4)
        self.assertEqual(denial.exception.code,403)
        with self.assertRaises(HTTPError) as denial:urlopen(signed(secrets.token_hex(16),str(int(time.time())-60)),timeout=4)
        self.assertEqual(denial.exception.code,403)
