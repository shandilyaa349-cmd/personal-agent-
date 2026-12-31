"""Genuine bounded imported document API, extraction, citation and recovery checks."""
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter

from local_agent.app import create_app
from local_agent import artifacts, backup, maintenance, office_formats, project_imports


def docx_fixture(extra_name="word/styles.xml",extra=b'<styles xmlns="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'):
    source=artifacts._docx("Imported vendor document","Synthetic lychee orchard")
    out=BytesIO()
    with ZipFile(BytesIO(source)) as existing,ZipFile(out,"w",ZIP_DEFLATED) as z:
        for name in existing.namelist():z.writestr(name,existing.read(name))
        z.writestr(extra_name,extra)
    return out.getvalue()


def pdf_fixture(encrypt=False):
    # An independent PDF parser/writer rewrites the page tree and compresses
    # the streams; the old app-generated literal-layout parser cannot read it.
    original=office_formats.pdf("Imported vendor document","\n".join(["Synthetic mango orchard "+str(i) for i in range(65)])+"\nSynthetic uniquelypomegranate")
    writer=PdfWriter()
    for page in PdfReader(BytesIO(original)).pages:
        imported=writer.add_page(page);imported.compress_content_streams()
    if encrypt:writer.encrypt("synthetic-fixture")
    output=BytesIO();writer.write(output);return output.getvalue()


class ImportedDocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.parent=Path(self.temp.name).resolve();self.root=self.parent/"disposable"
        maintenance.initialize_disposable(self.root)
        self.app=create_app(self.root);self.client=TestClient(self.app)
        self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.a=self.post("/api/projects",{"title":"Synthetic project A"}).json()["id"]
        self.b=self.post("/api/projects",{"title":"Synthetic project B"}).json()["id"]

    def path(self,pid=None):return "/api/projects/"+(pid or self.a)
    def post(self,path,data):return self.client.post(path,json=data,headers=self.h)
    def get(self,path):return self.client.get(path,headers=self.h)
    def delete(self,path):return self.client.delete(path,headers=self.h)
    def plan(self,name,data,pid=None):
        body={"name":name,"content_base64":base64.b64encode(data).decode()}
        response=self.post(self.path(pid)+"/imports/preview",body)
        self.assertEqual(response.status_code,200,response.text)
        review=response.json()
        self.assertEqual(review["digest"],hashlib.sha256(data).hexdigest());self.assertFalse(review["executed"])
        return {**body,"approval_id":review["approval_id"],"expected_digest":review["digest"],"confirm":True}
    def upload(self,name,data,pid=None):
        r=self.post(self.path(pid)+"/imports/approve",self.plan(name,data,pid))
        self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()["hash_readback_verified"])
        return r.json()
    def index(self,record,pid=None):
        selector={"kind":"import","import_id":record["import_id"]}
        p=self.post(self.path(pid)+"/documents/preview",selector)
        self.assertEqual(p.status_code,200,p.text)
        p=p.json()
        r=self.post(self.path(pid)+"/documents/index",{**selector,"expected_digest":p["source"]["digest"],"approval_id":p["approval_id"],"confirm":True})
        self.assertEqual(r.status_code,200,r.text);return r.json()["document"]
    def search(self,query,pid=None):
        r=self.post(self.path(pid)+"/retrieve",{"query":query});self.assertEqual(r.status_code,200,r.text)
        return r.json()

    def test_real_owner_bytes_hash_citation_scope_restart_and_delete(self):
        data="Synthetic café orchard\r\nMango offer with =SUM(A1:A2) inert data".encode()
        plan=self.plan("Supplier notes.txt",data)
        self.assertEqual(self.get(self.path()+"/imports").json()["imports"],[])
        self.assertEqual(self.client.post(self.path()+"/imports/approve",json=plan).status_code,401)
        self.assertEqual(self.post(self.path(self.b)+"/imports/approve",plan).status_code,403)
        self.assertEqual(self.post(self.path()+"/imports/approve",{**plan,"expected_digest":"0"*64}).status_code,409)
        record=self.upload("Supplier notes.txt",data)
        ident=record["import_id"]
        self.assertEqual(self.get(self.path()+"/imports/"+ident+"/download").content,data)
        self.assertEqual(self.get(self.path(self.b)+"/imports/"+ident+"/download").status_code,404)
        self.assertEqual(self.post(self.path(self.b)+"/documents/preview",{"kind":"import","import_id":ident}).status_code,404)
        indexed=self.index(record);hit=self.search("Mango")["matches"][0];cite=hit["citation"]
        self.assertEqual(cite["document_id"],indexed["id"]);self.assertEqual(cite["digest"],hashlib.sha256(data).hexdigest())
        self.assertEqual(data.decode()[cite["start_offset"]:cite["end_offset"]],hit["text"])
        self.assertEqual(self.search("Mango",self.b)["matches"],[])
        self.assertNotIn(data,(self.root/"agent.sqlite").read_bytes())
        self.client=TestClient(create_app(self.root))
        self.assertEqual(self.search("Mango")["matches"][0]["citation"],cite)
        self.assertEqual(self.delete(self.path()+"/imports/"+ident+"?confirm=true").status_code,409)
        self.assertEqual(self.delete(self.path()+"/documents/"+indexed["id"]+"?confirm=true").status_code,200)
        self.assertEqual(self.delete(self.path()+"/imports/"+ident+"?confirm=true").status_code,200)
        self.assertEqual(self.get(self.path()+"/imports/"+ident+"/download").status_code,404)

    def test_real_ordinary_docx_and_compressed_pdf_page_citations(self):
        doc=docx_fixture()
        pdf=pdf_fixture()
        with self.assertRaises(ValueError):
            from local_agent.document_extract import generated_pdf
            generated_pdf(pdf)
        dr=self.upload("Ordinary.docx",doc);pr=self.upload("Compressed.pdf",pdf)
        d=self.index(dr);p=self.index(pr)
        hit=self.search("lychee")["matches"][0]
        self.assertEqual(hit["citation"]["document_id"],d["id"])
        self.assertEqual(hit["citation"]["offset_basis"],"import_docx_paragraph_text_v1")
        hit=self.search("uniquelypomegranate")["matches"][0]
        self.assertEqual(hit["citation"]["document_id"],p["id"])
        self.assertEqual(hit["citation"]["page"],2)
        self.assertEqual(hit["citation"]["digest"],hashlib.sha256(pdf).hexdigest())
        self.assertIn("Synthetic uniquelypomegranate",hit["text"])
        self.assertEqual(self.get(self.path()+"/imports/"+pr["import_id"]+"/download").content,pdf)

    def test_reject_binary_unsafe_ooxml_encrypted_pdf_and_oversize(self):
        for name,data in [
            ("Disguised.txt",b"MZ not text"),
            ("Escapes.docx",docx_fixture("../escaped.xml",b"<ok/>")),
            ("External.docx",docx_fixture("word/external.rels",b'<Relationships><Relationship TargetMode="External" Target="https://example.invalid"/></Relationships>')),
            ("Malformed.json",b"{bad"),
            ("Encrypted.pdf",pdf_fixture(encrypt=True)),
            ("Broken.pdf",b"%PDF-1.4\ninvalid\n%%EOF"),
        ]:
            with self.subTest(name=name):
                response=self.post(self.path()+"/imports/approve",self.plan(name,data))
                self.assertEqual(response.status_code,400,response.text)
        self.assertEqual(self.post(self.path()+"/imports/preview",{"name":"../secret.txt","content_base64":"YQ=="}).status_code,400)
        too_big=base64.b64encode(b"a"*(project_imports.MAX_BYTES+1)).decode()
        self.assertEqual(self.post(self.path()+"/imports/preview",{"name":"Too-big.txt","content_base64":too_big}).status_code,400)
        huge="a"*(project_imports.MAX_BODY+1)
        self.assertEqual(self.client.post(self.path()+"/imports/preview",content=huge,headers={**self.h,"Content-Type":"application/json"}).status_code,413)
        self.assertEqual(self.get(self.path()+"/imports").json()["imports"],[])

    def test_replay_stop_and_tampered_scope_binding(self):
        plan=self.plan("One.txt",b"Only synthetic banana note")
        r=self.post(self.path()+"/imports/approve",plan);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.post(self.path()+"/imports/approve",plan).status_code,403)
        record=r.json();self.index(record)
        pending=self.plan("Two.txt",b"Never registered")
        self.post("/api/stop",{}).raise_for_status();self.post("/api/resume",{}).raise_for_status()
        self.assertEqual(self.post(self.path()+"/imports/approve",pending).status_code,403)
        with self.app.state.engine.tx() as c:
            c.execute("UPDATE project_imports SET project_id=? WHERE id=?",(self.b,record["import_id"]))
        self.assertEqual(self.get(self.path(self.b)+"/imports/"+record["import_id"]+"/download").status_code,409)
        self.assertEqual(self.search("banana")["matches"],[])
        self.assertEqual(self.search("banana")["unavailable_documents"],1)
        with self.assertRaises(maintenance.MaintenanceError):
            backup.create_backup(self.root,self.parent/"tamper.paos",passphrase="synthetic-test-only")

    def test_encrypted_backup_restore_preserves_exact_project_import(self):
        data=b"Synthetic apricot import exact bytes"
        record=self.upload("Restore.txt",data);indexed=self.index(record)
        dest=self.parent/"sealed.paos";phrase="synthetic-test-only"
        receipt=backup.create_backup(self.root,dest,passphrase=phrase)
        self.assertNotIn(data,dest.read_bytes())
        restored=self.parent/"restored"
        backup.restore_backup(dest,receipt["sha256"],restored,passphrase=phrase)
        fresh=create_app(restored);self.client=TestClient(fresh)
        self.assertNotEqual(fresh.state.engine.token,self.app.state.engine.token)
        self.h={"Authorization":"Bearer "+fresh.state.engine.token}
        self.post("/api/resume",{}).raise_for_status()
        self.assertEqual(self.get(self.path()+"/imports/"+record["import_id"]+"/download").content,data)
        self.assertEqual(self.search("apricot")["matches"][0]["citation"]["document_id"],indexed["id"])

if __name__=="__main__":unittest.main()
