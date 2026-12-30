"""Actual loopback HTTP fixture, not a live image-model acceptance."""
import hashlib,json,os,struct,tempfile,threading,unittest,zlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.local_image import LoopbackComfy,sanitize_png,_chunk,_SIGNATURE
from local_agent import backup,maintenance

def fixture_png():
    header=struct.pack(">IIBBBBB",512,512,8,2,0,0,0)
    rows=(b"\0"+b"\x23\x6f\xad"*512)*512
    return _SIGNATURE+_chunk(b"IHDR",header)+_chunk(b"tEXt",b"metadata\0fixture-only")+_chunk(b"IDAT",zlib.compress(rows))+_chunk(b"IEND",b"")

class ImageTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()/"disposable";maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root);self.c=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token};self.s=self.app.state.local_image
        env=patch.dict(os.environ,{"PERSONAL_AGENT_IMAGE_ENABLED":"1","PERSONAL_AGENT_IMAGE_LICENSE_ACK":"1","PERSONAL_AGENT_IMAGE_CHECKPOINT":"fixture.safetensors"})
        env.start();self.addCleanup(env.stop)
        self.s.memory=lambda:{"available_bytes":5*1024**3}
        from local_agent.resource_policy import ResourcePolicy
        self.s.policy=ResourcePolicy(lambda: {"available_bytes":5*1024**3,"source":"synthetic admission fixture"})
        self.received=[];self.png=fixture_png();test=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def send(self,value,typ="application/json"):
                body=json.dumps(value).encode() if typ=="application/json" else value
                self.send_response(200);self.send_header("Content-Type",typ);self.end_headers();self.wfile.write(body)
            def do_POST(self):
                msg=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.received.append((self.path,msg))
                self.send({"prompt_id":"abcdef12-3456-4444-9999-abcdef123456"})
            def do_GET(self):
                test.received.append((self.path,None))
                if self.path=="/object_info/CheckpointLoaderSimple":
                    self.send({"CheckpointLoaderSimple":{"input":{"required":{"ckpt_name":[["fixture.safetensors"]]}}}})
                elif self.path.startswith("/history/"):
                    prefix=test.received[1][1]["prompt"]["7"]["inputs"]["filename_prefix"]
                    self.send({"abcdef12-3456-4444-9999-abcdef123456":{"status":{"status_str":"success"},"outputs":{"7":{"images":[{"filename":prefix+"_00001_.png","subfolder":"","type":"output"}]}}}})
                elif self.path.startswith("/view?"):
                    self.send(test.png,"image/png")
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.s.provider=LoopbackComfy(self.server.server_port)
        self.body={"prompt":"An abstract blue geometric landscape","seed":14}
    def post(self,path,body):return self.c.post("/api/local-image/"+path,headers=self.h,json=body)
    def test_actual_loopback_fixture_exact_approval_download_and_backup(self):
        self.assertEqual(self.c.get("/api/local-image/status").status_code,401)
        p=self.post("preview",self.body);self.assertEqual(p.status_code,200,p.text)
        self.assertEqual(self.received,[])
        bad=self.post("run",{**self.body,"seed":15,"approval_token":p.json()["approval_token"]})
        self.assertEqual(bad.status_code,403);self.assertEqual(self.received,[])
        req={**self.body,"approval_token":p.json()["approval_token"]}
        r=self.post("run",req);self.assertEqual(r.status_code,200,r.text);j=r.json()
        self.assertEqual(len(self.received),4)
        self.assertEqual(self.received[1][1]["prompt"]["5"]["inputs"]["steps"],12)
        self.assertEqual(self.received[1][1]["prompt"]["1"]["inputs"]["ckpt_name"],"fixture.safetensors")
        self.assertEqual(self.post("run",req).status_code,403)
        a=self.c.get("/api/artifacts/"+j["artifact_id"]+"/download",headers=self.h)
        self.assertEqual(a.status_code,200);self.assertEqual(a.content,sanitize_png(self.png))
        self.assertNotIn(b"metadata",a.content);self.assertEqual(hashlib.sha256(a.content).hexdigest(),j["sha256"])
        self.assertEqual(self.c.get("/api/artifacts/"+j["artifact_id"]+"/preview",headers=self.h).status_code,200)
        # App backup registry accepts verified .png only at the exact artifact ID.
        self.assertEqual(backup._file_path("artifacts/"+j["artifact_id"]+".png"),"artifacts/"+j["artifact_id"]+".png")
        out=self.root.parent/"image-backup.paos"
        receipt=backup.create_backup(self.root,out,passphrase="synthetic image backup phrase")
        dest=self.root.parent/"restored"
        backup.restore_backup(out,receipt["sha256"],dest,passphrase="synthetic image backup phrase")
        from local_agent.engine import Engine
        restored=Engine(dest)
        self.assertTrue(restored.stopped())
        self.assertEqual(restored.artifact_download(j["artifact_id"])[0],a.content)
    def test_ram_config_stop_and_bad_png(self):
        self.s.memory=lambda:{"available_bytes":1024}
        self.assertEqual(self.post("preview",self.body).status_code,503)
        self.s.memory=lambda:{"available_bytes":5*1024**3}
        p=self.post("preview",self.body).json()
        self.assertEqual(self.c.post("/api/stop",headers=self.h).status_code,200)
        self.assertEqual(self.post("run",{**self.body,"approval_token":p["approval_token"]}).status_code,409)
        self.assertEqual(self.received,[])
        self.assertEqual(self.c.post("/api/resume",headers=self.h).status_code,200)
        self.assertEqual(self.post("run",{**self.body,"approval_token":p["approval_token"]}).status_code,403)
        self.png=b"not an image";p=self.post("preview",self.body).json()
        self.assertEqual(self.post("run",{**self.body,"approval_token":p["approval_token"]}).status_code,503)
        self.assertEqual(self.c.get("/api/artifacts",headers=self.h).json()["artifacts"],[])
    def test_png_metadata_and_crc(self):
        d=fixture_png();self.assertNotIn(b"fixture-only",sanitize_png(d))
        with self.assertRaises(ValueError):sanitize_png(d[:-1]+b"\x00")
        with self.assertRaises(ValueError):sanitize_png(d+b"extra")
