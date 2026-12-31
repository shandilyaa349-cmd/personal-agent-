"""Live Windows filesystem acceptance using disposable synthetic directories only."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from local_agent.scoped_files import ScopedFiles
from fastapi import FastAPI,Depends,HTTPException,Header
from fastapi.testclient import TestClient
from local_agent.scoped_files_api import install_scoped_files

def enc(raw):return base64.b64encode(raw).decode()

@unittest.skipUnless(os.name=="nt","Native Windows scoped directory handles required")
class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/"owned";self.root.mkdir();(self.root/"folder").mkdir()
        self.outside=Path(self.temp.name)/"outside";self.outside.mkdir();(self.outside/"private.txt").write_bytes(b"outside fixture")
        self.service=ScopedFiles();self.service.grant_directory(str(self.root),["read","write","search","organize"],True)
    def do(self,op,path,**kwargs):
        preview=self.service.preview(op,path,**kwargs)
        return self.service.execute(preview["approval_token"],True)
    def test_live_write_read_search_and_handle_rename(self):
        raw=b"owner scoped sample"
        a=self.do("write","sample.txt",content_base64=enc(raw))
        self.assertEqual(a["sha256"],hashlib.sha256(raw).hexdigest());self.assertEqual((self.root/"sample.txt").read_bytes(),raw)
        self.assertFalse(a["overwritten"]);self.assertEqual(self.do("read","sample.txt")["content_base64"],enc(raw))
        self.assertEqual(self.do("search","",query="sample")["entries"],[{"name":"sample.txt","directory":False}])
        m=self.do("organize","sample.txt",destination="folder/new.txt")
        self.assertEqual(m["sha256"],a["sha256"]);self.assertFalse((self.root/"sample.txt").exists())
        self.assertEqual((self.root/"folder"/"new.txt").read_bytes(),raw);self.assertEqual(self.do("read","folder/new.txt")["content_base64"],enc(raw))
    def test_review_races_replay_no_overwrite(self):
        (self.root/"old.txt").write_bytes(b"before")
        p=self.service.preview("read","old.txt")
        (self.root/"old.txt").write_bytes(b"after!")
        with self.assertRaises(ValueError):self.service.execute(p["approval_token"],True)
        with self.assertRaises(RuntimeError):self.service.execute(p["approval_token"],True)
        p=self.service.preview("write","new.txt",content_base64=enc(b"candidate"))
        (self.root/"new.txt").write_bytes(b"existing")
        with self.assertRaises(OSError):self.service.execute(p["approval_token"],True)
        self.assertEqual((self.root/"new.txt").read_bytes(),b"existing")
        self.assertFalse(list(self.root.glob(".agent-stage-*")))
        p=self.service.preview("organize","old.txt",destination="folder/moved.txt")
        (self.root/"folder"/"moved.txt").write_bytes(b"existing target")
        with self.assertRaises(OSError):self.service.execute(p["approval_token"],True)
        self.assertEqual((self.root/"old.txt").read_bytes(),b"after!")
        self.assertEqual((self.root/"folder"/"moved.txt").read_bytes(),b"existing target")
    def test_traversal_hardlink_junction_and_root_identity(self):
        for path in ("../outside/private.txt","C:/Windows/secret","folder/../x","NUL.txt","sample.txt:stream","folder\\private.txt"):
            with self.subTest(path=path),self.assertRaises(ValueError):self.service.preview("read",path)
        os.link(self.outside/"private.txt",self.root/"hard.txt")
        with self.assertRaises(ValueError):self.service.preview("read","hard.txt")
        self.assertEqual(self.do("search","",query="hard")["entries"],[])
        junction=self.root/"link"
        p=subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(junction),str(self.outside)],capture_output=True)
        self.assertEqual(p.returncode,0) # native junction, not synthetic mock
        try:
            with self.assertRaises(ValueError):self.service.preview("read","link/private.txt")
            with self.assertRaises(ValueError):self.service.grant_directory(str(junction),["read"],True)
            self.assertEqual(self.do("search","",query="link")["entries"],[])
        finally:junction.rmdir()
        (self.root/"safe.txt").write_bytes(b"inside")
        p=self.service.preview("read","safe.txt")
        self.root.rename(self.root.with_name("original"))
        self.root.mkdir();(self.root/"safe.txt").write_bytes(b"inside")
        with self.assertRaises(ValueError):self.service.execute(p["approval_token"],True)
        self.assertEqual((self.outside/"private.txt").read_bytes(),b"outside fixture")
    def test_exact_rights_bound_and_stop(self):
        with self.assertRaises(ValueError):self.service.grant_directory(str(self.root),["read"],False)
        self.service.grant_directory(str(self.root),["read"],True)
        with self.assertRaises(ValueError):self.service.preview("write","x.txt",content_base64=enc(b"x"))
        (self.root/"large.txt").write_bytes(b"X"*262145)
        with self.assertRaises(ValueError):self.service.preview("read","large.txt")
        (self.root/"small.txt").write_bytes(b"x")
        p=self.service.preview("read","small.txt")
        self.service.revoke()
        with self.assertRaises(RuntimeError):self.service.execute(p["approval_token"],True)
        active=[False];s=ScopedFiles(lambda:active[0])
        s.grant_directory(str(self.root),["read"],True);p=s.preview("read","small.txt")
        active[0]=True
        with self.assertRaises(RuntimeError):s.execute(p["approval_token"],True)
        s.revoke();active[0]=False
        with self.assertRaises(RuntimeError):s.execute(p["approval_token"],True)
    def test_private_path_binary_and_sensitive_text_denied(self):
        for path in ("secret.txt","credentials.json","session.txt","private_key.txt","folder/.ssh/config.txt","run.exe","shell.ps1"):
            with self.subTest(path=path),self.assertRaises(ValueError):self.service.preview("write",path,content_base64=enc(b"sample"))
        for raw in (b"password is example",b"token 123456",b"\xff\x00",b"verification code 9876"):
            with self.subTest(raw=raw),self.assertRaises(ValueError):self.service.preview("write","sample.txt",content_base64=enc(raw))
        (self.root/"unsafe.txt").write_bytes(b"password is sample")
        with self.assertRaises(ValueError):self.service.preview("read","unsafe.txt")
        for root in (str(Path.home()),str(Path.home().parent),os.environ.get("SystemRoot",r"C:\Windows")):
            with self.subTest(root=root),self.assertRaises(ValueError):self.service.grant_directory(root,["read"],True)
    def test_actual_owner_api_and_revoke(self):
        app=FastAPI()
        def auth(authorization:str|None=Header(default=None)):
            if authorization!="Bearer synthetic-owner":raise HTTPException(401,"Denied")
        class Engine:
            def stopped(self):return False
        install_scoped_files(app,Engine(),auth)
        c=TestClient(app);h={"Authorization":"Bearer synthetic-owner"}
        payload={"root":str(self.root),"rights":["write","read"],"confirm":True}
        self.assertEqual(c.post("/api/scoped-files/grant",json=payload).status_code,401)
        self.assertEqual(c.post("/api/scoped-files/grant",headers=h,json=payload).status_code,200)
        p=c.post("/api/scoped-files/preview",headers=h,json={"operation":"write","path":"api.txt","content_base64":enc(b"api fixture")}).json()
        self.assertFalse((self.root/"api.txt").exists())
        r=c.post("/api/scoped-files/execute",headers=h,json={"token":p["approval_token"],"confirm":True})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual((self.root/"api.txt").read_bytes(),b"api fixture")
        p=c.post("/api/scoped-files/preview",headers=h,json={"operation":"read","path":"api.txt"}).json()
        self.assertTrue(c.post("/api/scoped-files/revoke",headers=h).json()["revoked"])
        self.assertEqual(c.post("/api/scoped-files/execute",headers=h,json={"token":p["approval_token"],"confirm":True}).status_code,409)
