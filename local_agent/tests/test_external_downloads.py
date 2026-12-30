import hashlib
import ipaddress
import json
import os
import socket
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent import backup,maintenance,research,external_downloads as ext
from local_agent.tests.test_research import FakeSocket

PREFIX="/api/browser-lab/external-file"
URL="https://example.com/test.txt"
TEXT=b"External test document.\n"
PDF=b"%PDF-1.4\nSynthetic format marker only; not rendered.\n%%EOF\n"

def wire(body,mime=b"text/plain",extra=b""):
    return b"HTTP/1.1 200 OK\r\nContent-Type: "+mime+b"\r\nContent-Length: "+str(len(body)).encode()+b"\r\n"+extra+b"\r\n"+body

def app_client(root):
    app=create_app(root);c=TestClient(app)
    c.headers["Authorization"]="Bearer "+app.state.engine.token
    return app,c

def plan(c,url=URL):
    p=c.post(PREFIX+"/preview",json={"url":url})
    assert p.status_code==200,p.text
    assert not p.json()["network_used"]
    return p.json()

def execute(c,p):
    return c.post(PREFIX+"/retrieve",json={"url":p["url"],"approval_token":p["approval_token"]})

class ExternalPolicy(unittest.TestCase):
    def test_strict_content_kind_and_binary_limits(self):
        ext._content_kind("text","text/plain",TEXT)
        ext._content_kind("pdf","application/pdf",PDF)
        for kind,mime,body in (("pdf","application/pdf",TEXT),("pdf","application/pdf",b"%PDF-1.4\nmissing eof"),
            ("text","text/plain",b"x\0y"),("text","text/plain",PDF),("text","text/plain",b"x"*(research.MAX_BYTES+1))):
            with self.assertRaises(ValueError):ext._content_kind(kind,mime,body)

    def test_exact_scope_auth_mixed_dns_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,c=app_client(Path(tmp))
            with patch.object(research.socket,"getaddrinfo") as dns:
                self.assertEqual(TestClient(app).post(PREFIX+"/preview",json={"url":URL}).status_code,401)
                for url in ("http://example.com/x.txt","https://127.0.0.1/x.txt","https://example.com/a.exe","https://example.com/a.pdf?q=1","https://example.com/../a.txt"):
                    self.assertEqual(c.post(PREFIX+"/preview",json={"url":url}).status_code,422)
                p=plan(c)
                self.assertEqual(c.post(PREFIX+"/retrieve",json={"url":"https://example.com/other.txt","approval_token":p["approval_token"]}).status_code,403)
                p=plan(c);self.assertEqual(c.post("/api/stop").status_code,200);self.assertEqual(c.post("/api/resume").status_code,200)
                self.assertEqual(execute(c,p).status_code,403)
                dns.assert_not_called()
            p=plan(c)
            answers=[(socket.AF_INET,socket.SOCK_STREAM,6,"",("93.184.216.34",443)),(socket.AF_INET,socket.SOCK_STREAM,6,"",("127.0.0.1",443))]
            with patch.object(research.socket,"getaddrinfo",return_value=answers),patch.object(research,"_connect") as conn:
                self.assertEqual(execute(c,p).status_code,502)
                conn.assert_not_called()
            self.assertEqual(execute(c,p).status_code,403)

    def test_pinned_response_rejects_redirect_wrong_type_compression_oversized(self):
        for raw in (b"HTTP/1.1 302 Found\r\nLocation: https://other.net/a.txt\r\n\r\n",
            wire(TEXT,b"text/html"),wire(TEXT,extra=b"Content-Encoding: gzip\r\n"),
            b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 9999999\r\n\r\n"):
            with self.subTest(raw=raw[:60]),patch.object(research,"_resolve",return_value=ipaddress.ip_address("93.184.216.34")),patch.object(research,"_connect",return_value=FakeSocket(raw)):
                with self.assertRaises((RuntimeError,ValueError)):research.fetch_public_file(URL,"text/plain")

    def test_pinned_file_readback_attachment_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,c=app_client(Path(tmp));p=plan(c)
            sock=FakeSocket(wire(TEXT,extra=b"Content-Disposition: attachment; filename=evil.exe\r\n"))
            with patch.object(research,"_resolve",return_value=ipaddress.ip_address("93.184.216.34")),patch.object(research,"_connect",return_value=sock):
                r=execute(c,p)
            self.assertEqual(r.status_code,200,r.text)
            value=r.json()
            self.assertTrue(value["untrusted_external"])
            self.assertFalse(value["generated_artifact"])
            self.assertFalse(value["safety_scanned"])
            self.assertTrue(value["filename"].endswith(".txt"))
            self.assertNotIn("evil",value["filename"])
            self.assertIn(b"GET /test.txt HTTP/1.1",sock.request)
            self.assertNotIn(b"Cookie:",sock.request);self.assertNotIn(b"Authorization:",sock.request)
            d=c.get(value["download_url"])
            self.assertEqual(d.content,TEXT)
            self.assertEqual(d.headers["content-type"],"application/octet-stream")
            self.assertTrue(d.headers["content-disposition"].startswith("attachment"))
            self.assertEqual(d.headers["x-external-sha256"],hashlib.sha256(TEXT).hexdigest())
            self.assertEqual(TestClient(app).get(value["download_url"]).status_code,401)
            self.assertEqual(execute(c,p).status_code,403)
            with app.state.engine.tx() as db:
                db.execute("UPDATE external_downloads SET content=? WHERE id=?",(b"tamper",value["artifact_id"]))
            self.assertEqual(c.get(value["download_url"]).status_code,409)
            self.assertEqual(c.get(PREFIX+"/registry").status_code,409)

    def test_stop_during_resolution_prevents_connection_and_registration(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,c=app_client(Path(tmp));p=plan(c);entered=Event()
            def slow_resolve(*args):
                entered.set()
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    with ext._LOCK:run=ext._ACTIVE.get(app)
                    if run and run.stop.wait(.05):return ipaddress.ip_address("93.184.216.34")
                raise RuntimeError("test timeout")
            with patch.object(research,"_resolve",side_effect=slow_resolve),patch.object(research,"_connect") as conn:
                with ThreadPoolExecutor(max_workers=1) as pool:
                    future=pool.submit(execute,c,p)
                    self.assertTrue(entered.wait(4))
                    stop=c.post("/api/stop")
                    self.assertEqual(stop.status_code,200,stop.text)
                    self.assertEqual(future.result(timeout=10).status_code,423)
                conn.assert_not_called()
            self.assertEqual(c.get(PREFIX+"/registry").json()["external_downloads"],[])
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(execute(c,p).status_code,403)

    def test_actual_owned_multipart_upload_and_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            app,c=app_client(Path(tmp))
            self.assertEqual(c.post(PREFIX+"/upload-preview",json={"file":"user.txt"}).status_code,400)
            p=c.post(PREFIX+"/upload-preview",json={}).json()
            self.assertFalse(p["executed"])
            wrong=plan(c)
            self.assertEqual(c.post(PREFIX+"/upload-approve",json={"approval_token":wrong["approval_token"]}).status_code,403)
            r=c.post(PREFIX+"/upload-approve",json={"approval_token":p["approval_token"]})
            self.assertEqual(r.status_code,200,r.text)
            value=r.json()
            self.assertEqual(value["sha256"],p["sha256"])
            self.assertEqual(value["size_bytes"],p["size_bytes"])
            self.assertTrue(value["actual_http_post"])
            self.assertTrue(value["receiver_closed"])
            self.assertFalse(value["user_files_accessed"])
            self.assertFalse(value["external_file_uploaded"])
            self.assertFalse(value["external_network_used"])
            self.assertEqual(c.post(PREFIX+"/upload-approve",json={"approval_token":p["approval_token"]}).status_code,403)
            p=c.post(PREFIX+"/upload-preview",json={}).json()
            self.assertEqual(c.post("/api/stop").status_code,200)
            self.assertEqual(c.post("/api/resume").status_code,200)
            self.assertEqual(c.post(PREFIX+"/upload-approve",json={"approval_token":p["approval_token"]}).status_code,403)
            if os.getenv("PERSONAL_AGENT_EXTERNAL_FILE_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"external-file";out.mkdir(parents=True,exist_ok=True)
                (out/"synthetic-upload.json").write_bytes((json.dumps({"status":200,"result":value},indent=2)+"\n").encode())

    @unittest.skipUnless(os.getenv("PERSONAL_AGENT_EXTERNAL_FILE_LIVE")=="1","Explicit public acceptance not enabled")
    def test_actual_public_pdf_text_and_encrypted_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent=Path(tmp).resolve();root=parent/"source";maintenance.initialize_disposable(root)
            app,c=app_client(root);results=[];original={}
            for url,kind in (("https://www.rfc-editor.org/rfc/rfc2606.txt","text"),("https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf","pdf")):
                r=execute(c,plan(c,url))
                self.assertEqual(r.status_code,200,r.text)
                result=r.json()
                self.assertEqual(result["kind"],kind)
                self.assertTrue(result["hash_readback_verified"])
                downloaded=c.get(result["download_url"])
                self.assertEqual(downloaded.status_code,200)
                self.assertEqual(downloaded.headers["content-type"],"application/octet-stream")
                self.assertEqual(hashlib.sha256(downloaded.content).hexdigest(),result["sha256"])
                self.assertTrue(result["download_only"])
                self.assertFalse(result["rendered"])
                self.assertFalse(result["safety_scanned"])
                original[result["artifact_id"]]=downloaded.content
                results.append(result)
            path=parent/"external-backup.paos";phrase="synthetic-external-backup-passphrase"
            created=backup.create_backup(root,path,passphrase=phrase)
            restored_path=parent/"restored"
            backup.restore_backup(path,created["sha256"],restored_path,passphrase=phrase)
            restored,rc=app_client(restored_path)
            self.assertTrue(restored.state.engine.stopped())
            self.assertNotEqual(restored.state.engine.token,app.state.engine.token)
            self.assertEqual(len(rc.get(PREFIX+"/registry").json()["external_downloads"]),2)
            for r in results:
                d=rc.get(r["download_url"])
                self.assertEqual(d.status_code,200)
                self.assertEqual(d.content,original[r["artifact_id"]])
            with restored.state.engine.tx() as db:
                db.execute("UPDATE external_downloads SET sha256=? WHERE id=?",("0"*64,results[0]["artifact_id"]))
            self.assertEqual(rc.get(results[0]["download_url"]).status_code,409)
            if os.getenv("PERSONAL_AGENT_EXTERNAL_FILE_EVIDENCE")=="1":
                out=Path(__file__).resolve().parents[2]/"qa-evidence"/"external-file";out.mkdir(parents=True,exist_ok=True)
                (out/"live-and-restore.json").write_bytes((json.dumps({"actual_public_downloads":results,"encrypted_backup_restore":"passed",
                    "restored_exact_bytes":2,"stopped_after_restore":True,"owner_token_rotated":True,"tampered_hash_rejected":True},indent=2)+"\n").encode())
