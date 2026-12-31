from datetime import datetime,timezone
import base64
import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient
from local_agent import external_file_scan as scanner,external_downloads as ext
from local_agent.app import create_app

PREFIX="/api/browser-lab/external-file"
RAW=b"Personal agent approved benign fixture.\n"
SHA=hashlib.sha256(RAW).hexdigest()
class NativeScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=create_app(Path(self.tmp.name).resolve());self.c=TestClient(self.app)
        self.c.headers["Authorization"]="Bearer "+self.app.state.engine.token
        self.ident="0123456789abcdef"*2
        with self.app.state.engine.tx() as db:
            ext._ensure(db);db.execute("INSERT INTO external_downloads VALUES (?,?,?,?,?,?,?,?)",(self.ident,"https://example.com/fixture.txt","text","text/plain",len(RAW),SHA,RAW,datetime.now(timezone.utc).isoformat()))
    def post(self,path,data):return self.c.post(PREFIX+path,json=data)
    def plan(self):return self.post("/scan-preview",{"artifact_id":self.ident}).json()
    def test_unavailable_scan_fails_closed_and_stop(self):
        p=self.plan()
        self.assertEqual(TestClient(self.app).post(PREFIX+"/scan-preview",json={"artifact_id":self.ident}).status_code,401)
        with patch.object(scanner,"scanner_path",side_effect=RuntimeError("scanner unavailable")):
            r=self.post("/scan-approve",{"artifact_id":self.ident,"approval_token":p["approval_token"]})
        self.assertEqual(r.status_code,503,r.text)
        self.assertNotIn("download_token",r.json())
        self.assertEqual(self.post("/scan-approve",{"artifact_id":self.ident,"approval_token":p["approval_token"]}).status_code,403)
        p=self.plan()
        self.assertEqual(self.c.post("/api/stop").status_code,200)
        self.assertEqual(self.c.post("/api/resume").status_code,200)
        self.assertEqual(self.post("/scan-approve",{"artifact_id":self.ident,"approval_token":p["approval_token"]}).status_code,403)
    def test_upload_rejects_sensitive_mismatch_and_arbitrary_destinations(self):
        b64=base64.b64encode(RAW).decode();p={"filename":"owned.txt","content_base64":b64}
        self.assertEqual(self.post("/owned-upload-preview",{**p,"destination":"https://example.com"}).status_code,400)
        for name,raw in ("a.exe",RAW),("../a.txt",RAW),("secret.txt",RAW),("a.txt",b"password sample"):
            self.assertEqual(self.post("/owned-upload-preview",{"filename":name,"content_base64":base64.b64encode(raw).decode()}).status_code,422)
        review=self.post("/owned-upload-preview",p)
        self.assertEqual(review.status_code,200,review.text)
        with patch.object(scanner,"scan_exact") as scan:
            r=self.post("/owned-upload-approve",{**p,"filename":"different.txt","approval_token":review.json()["approval_token"]})
            self.assertEqual(r.status_code,403)
            scan.assert_not_called()
    @unittest.skipUnless(os.name=="nt" and os.getenv("PERSONAL_AGENT_NATIVE_SCAN_ACCEPTANCE")=="1","Explicit native Defender acceptance only")
    def test_actual_native_scan_download_exact_receipt_and_replay(self):
        p=self.plan();self.assertFalse(p["executed"])
        r=self.post("/scan-approve",{"artifact_id":self.ident,"approval_token":p["approval_token"]})
        self.assertEqual(r.status_code,200,r.text);s=r.json()
        self.assertTrue(s["actual_scan"]);self.assertEqual(s["status"],"no_threats_reported");self.assertEqual(s["sha256"],SHA)
        self.assertEqual(s["scanner_exit_code"],0);self.assertGreater(s["scanner_pid"],0)
        payload={"artifact_id":self.ident,"approval_token":s["download_token"]}
        d=self.post("/scanned-download",payload);self.assertEqual(d.status_code,200,d.text)
        self.assertEqual(d.content,RAW);self.assertEqual(d.headers["x-native-scan"],"no-threats-reported")
        self.assertEqual(self.post("/scanned-download",payload).status_code,403)
        p=self.plan();r=self.post("/scan-approve",{"artifact_id":self.ident,"approval_token":p["approval_token"]})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.c.post("/api/stop").status_code,200);self.assertEqual(self.c.post("/api/resume").status_code,200)
        self.assertEqual(self.post("/scanned-download",{"artifact_id":self.ident,"approval_token":r.json()["download_token"]}).status_code,403)
    @unittest.skipUnless(os.name=="nt" and os.getenv("PERSONAL_AGENT_NATIVE_SCAN_ACCEPTANCE")=="1","Explicit native Defender acceptance only")
    def test_actual_selected_file_scan_and_loopback_transfer(self):
        p=Path(self.tmp.name)/"selected.txt";p.write_bytes(RAW)
        payload={"filename":p.name,"content_base64":base64.b64encode(p.read_bytes()).decode()}
        review=self.post("/owned-upload-preview",payload)
        self.assertEqual(review.status_code,200,review.text);self.assertEqual(review.json()["sha256"],SHA)
        r=self.post("/owned-upload-approve",{**payload,"approval_token":review.json()["approval_token"]})
        self.assertEqual(r.status_code,200,r.text);value=r.json()
        self.assertTrue(value["scan"]["actual_scan"]);self.assertEqual(value["scan"]["sha256"],SHA)
        self.assertTrue(value["actual_http_post"]);self.assertEqual(value["destination"],"owned_ephemeral_loopback")
        self.assertEqual(value["sha256"],SHA);self.assertTrue(value["receiver_closed"]);self.assertFalse(value["external_upload"])
        self.assertEqual(self.post("/owned-upload-approve",{**payload,"approval_token":review.json()["approval_token"]}).status_code,403)

    @unittest.skipUnless(os.name=="nt" and os.getenv("PERSONAL_AGENT_NATIVE_SCAN_ACCEPTANCE")=="1" and os.getenv("PERSONAL_AGENT_EXTERNAL_FILE_LIVE")=="1","Explicit public HTTPS and native scan acceptance only")
    def test_actual_public_pdf_and_text_scan_then_download(self):
        for url in ("https://www.rfc-editor.org/rfc/rfc2606.txt","https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf"):
            with self.subTest(url=url):
                plan=self.post("/preview",{"url":url})
                self.assertEqual(plan.status_code,200,plan.text)
                received=self.post("/retrieve",{"url":url,"approval_token":plan.json()["approval_token"]})
                self.assertEqual(received.status_code,200,received.text)
                item=received.json()
                review=self.post("/scan-preview",{"artifact_id":item["artifact_id"]})
                self.assertEqual(review.status_code,200,review.text)
                scanned=self.post("/scan-approve",{"artifact_id":item["artifact_id"],"approval_token":review.json()["approval_token"]})
                self.assertEqual(scanned.status_code,200,scanned.text)
                scan=scanned.json()
                self.assertEqual(scan["sha256"],item["sha256"])
                result=self.post("/scanned-download",{"artifact_id":item["artifact_id"],"approval_token":scan["download_token"]})
                self.assertEqual(result.status_code,200,result.text[:100])
                self.assertEqual(hashlib.sha256(result.content).hexdigest(),scan["sha256"])
                print("LIVE PUBLIC",item["kind"],item["size_bytes"],item["sha256"],scan["status"],"scanner PID",scan["scanner_pid"])
