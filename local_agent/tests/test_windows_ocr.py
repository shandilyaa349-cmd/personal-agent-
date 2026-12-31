"""Synthetic, no-private-data Windows OCR boundaries and opt-in native acceptance."""
from pathlib import Path
import hashlib
import os
import struct
import unittest
from unittest.mock import patch
import zlib

from local_agent import windows_ocr
from local_agent.tests import test_project_imports as project_fixture

FIXTURES=Path(__file__).with_name("fixtures")
NATIVE=os.name=="nt" and os.environ.get("PERSONAL_AGENT_NATIVE_OCR_TEST")=="1"

class WindowsOcrBoundaryTests(unittest.TestCase):
    def test_valid_image_dimensions_and_wrong_format(self):
        png=(FIXTURES/"synthetic-ocr.png").read_bytes()
        jpg=(FIXTURES/"synthetic-ocr.jpg").read_bytes()
        self.assertEqual(windows_ocr.validate_image("png",png),(1200,350))
        self.assertEqual(windows_ocr.validate_image("jpg",jpg),(1200,350))
        self.assertEqual(windows_ocr.validate_image("jpeg",jpg),(1200,350))
        for fmt,data in (("jpg",png),("png",jpg),("png",png[:-1]),("png",png[:32]+b"bad"),("jpg",jpg[:-2])):
            with self.subTest(fmt=fmt,size=len(data)):
                with self.assertRaises(ValueError):windows_ocr.validate_image(fmt,data)

    def test_png_oversized_and_bad_crc_rejected(self):
        source=(FIXTURES/"synthetic-ocr.png").read_bytes()
        content=struct.pack(">II",30000,350)+source[24:29]
        bad=source[:16]+content+struct.pack(">I",zlib.crc32(b"IHDR"+content)&0xffffffff)+source[33:]
        with self.assertRaises(ValueError):windows_ocr.validate_image("png",bad)
        corrupt=bytearray(source);corrupt[20]^=1
        with self.assertRaises(ValueError):windows_ocr.validate_image("png",bytes(corrupt))

    def test_unsupported_operating_system_does_not_spawn_or_fake(self):
        data=(FIXTURES/"synthetic-ocr.png").read_bytes()
        with patch.object(windows_ocr.os,"name","posix"),patch.object(windows_ocr.subprocess,"Popen") as spawn:
            with self.assertRaisesRegex(RuntimeError,"unavailable on this OS"):windows_ocr.extract_image("png",data,lambda:None)
            spawn.assert_not_called()

    def test_low_memory_refuses_before_spawning(self):
        data=(FIXTURES/"synthetic-ocr.png").read_bytes()
        with patch.object(windows_ocr.os,"name","nt"),patch("local_agent.resource_report.system_memory",return_value={"available_bytes":1}),patch.object(windows_ocr.subprocess,"Popen") as spawn:
            with self.assertRaisesRegex(RuntimeError,"memory policy"):windows_ocr.extract_image("png",data,lambda:None)
            spawn.assert_not_called()

    @unittest.skipUnless(NATIVE,"Actual native en-US OCR acceptance requires explicit Windows device test flag")
    def test_owned_child_cancel_reaps_real_native_process(self):
        data=(FIXTURES/"synthetic-ocr.png").read_bytes()
        created=[];checks=0;original=windows_ocr.subprocess.Popen
        def tracker(*args,**kwargs):
            proc=original(*args,**kwargs);created.append(proc);return proc
        def check():
            nonlocal checks
            checks+=1
            if checks==2:raise RuntimeError("synthetic STOP before handing image bytes")
        with patch.object(windows_ocr.subprocess,"Popen",side_effect=tracker):
            with self.assertRaisesRegex(RuntimeError,"synthetic STOP"):windows_ocr.extract_image("png",data,check)
        self.assertEqual(len(created),1)
        self.assertIsNotNone(created[0].poll())
        self.assertTrue(created[0].stdin.closed);self.assertTrue(created[0].stdout.closed)


class WindowsOcrProjectAcceptance(unittest.TestCase):
    # Reuse exact existing API fixture methods without inheriting unrelated tests.
    setUp=project_fixture.ImportedDocumentTests.setUp
    path=project_fixture.ImportedDocumentTests.path
    post=project_fixture.ImportedDocumentTests.post
    get=project_fixture.ImportedDocumentTests.get
    plan=project_fixture.ImportedDocumentTests.plan
    upload=project_fixture.ImportedDocumentTests.upload
    index=project_fixture.ImportedDocumentTests.index
    search=project_fixture.ImportedDocumentTests.search

    @unittest.skipUnless(NATIVE,"Actual native en-US OCR acceptance requires explicit Windows device test flag")
    def test_real_selected_png_jpeg_index_and_source_receipts(self):
        records=[]
        for suffix in ("png","jpg"):
            image=(FIXTURES/("synthetic-ocr."+suffix)).read_bytes()
            record=self.upload("Synthetic orchard."+suffix,image)
            self.assertEqual(record["extraction_basis"],"import_windows_ocr_en_us_v1")
            self.assertEqual(record["digest"],hashlib.sha256(image).hexdigest())
            indexed=self.index(record);records.append((record,indexed))
            self.assertEqual(self.get(self.path()+"/imports/"+record["import_id"]+"/download").content,image)
        hits=self.search("ORCHARD")["matches"]
        self.assertEqual(len(hits),2)
        for record,indexed in records:
            match=next(h for h in hits if h["citation"]["document_id"]==indexed["id"])
            cite=match["citation"]
            self.assertEqual(cite["digest"],record["digest"]);self.assertEqual(cite["page"],1)
            self.assertEqual(cite["offset_basis"],"import_windows_ocr_en_us_v1")
            self.assertEqual(match["text"],"MANGO ORCHARD SYNTHETIC 123")
            self.assertEqual((cite["start_offset"],cite["end_offset"]),(0,len(match["text"])))
        self.assertEqual(self.search("ORCHARD",self.b)["matches"],[])

    def test_api_does_not_register_if_native_ocr_unavailable(self):
        data=(FIXTURES/"synthetic-ocr.png").read_bytes()
        plan=self.plan("Unavailable.png",data)
        # Explicit provider-unavailable simulation tests the route's fail-closed
        # behavior only; it is not a successful native integration test.
        with patch.object(windows_ocr,"extract_image",side_effect=RuntimeError("Native OCR unavailable")):
            result=self.post(self.path()+"/imports/approve",plan)
        self.assertEqual(result.status_code,400,result.text)
        self.assertEqual(self.get(self.path()+"/imports").json()["imports"],[])

if __name__=="__main__":unittest.main()
