from io import BytesIO
import importlib.util
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET
from zipfile import ZipFile
import uuid

from local_agent.artifacts import create_artifact
from local_agent.office_formats import pdf,xlsx,pptx

S="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
P="{http://schemas.openxmlformats.org/presentationml/2006/main}"
A="{http://schemas.openxmlformats.org/drawingml/2006/main}"
INPUTS={
    "pdf":("Report title","Synthetic (test) & proof\nSecond row",".pdf"),
    "spreadsheet":("Data title","Item,Count\nApples,12\nOranges,=SUM(A1:A2)",".xlsx"),
    "presentation":("Deck title","## Slide one\n- Exact bullet\n## Slide two\n- Next bullet",".pptx"),
}


class OfficeFormatTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()

    def test_pdf_actual_structure_and_deterministic(self):
        title,body,ext=INPUTS["pdf"]
        art=create_artifact(self.root,uuid.uuid4().hex,"pdf",title,body)
        data=art["path"].read_bytes()
        self.assertEqual(data,pdf(title,body))
        self.assertEqual(art["path"].suffix,ext)
        self.assertTrue(data.startswith(b"%PDF-1.4"))
        self.assertIn(br"\(test\)",data)
        self.assertIn(b"/Count 1",data)
        self.assertTrue(data.endswith(b"%%EOF\n"))
        pages=pdf(title,"\n".join("A synthetic line" for _ in range(70)))
        self.assertIn(b"/Count 2",pages)
        with self.assertRaises(ValueError):
            pdf(title,"\u0939\u093f\u0928\u094d\u0926\u0940")

    def test_xlsx_typed_cells_literals_and_structure(self):
        title,body,_=INPUTS["spreadsheet"]
        data=xlsx(title,body)
        with ZipFile(BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            xml=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            cells={c.attrib["r"]:c for c in xml.findall(".//"+S+"c")}
            self.assertEqual(cells["A1"].find(".//"+S+"t").text,title)
            self.assertEqual(cells["B4"].find(S+"v").text,"12")
            self.assertEqual(cells["B5"].attrib["t"],"inlineStr")
            self.assertEqual(cells["B5"].find(".//"+S+"t").text,"=SUM(A1:A2)")
            self.assertEqual(xml.findall(".//"+S+"f"),[])
        with self.assertRaises(ValueError):
            xlsx(title,"A,B\n1")

    def test_pptx_exact_slide_content_and_structure(self):
        title,body,_=INPUTS["presentation"]
        data=pptx(title,body)
        with ZipFile(BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            presentation=ET.fromstring(z.read("ppt/presentation.xml"))
            self.assertEqual(len(presentation.findall(".//"+P+"sldId")),2)
            slide1=ET.fromstring(z.read("ppt/slides/slide1.xml"))
            texts=[node.text for node in slide1.findall(".//"+A+"t")]
            self.assertIn("Slide one",texts);self.assertIn(chr(0x2022)+" Exact bullet",texts)
            self.assertIn("ppt/slideMasters/slideMaster1.xml",z.namelist())
        with self.assertRaises(ValueError):
            pptx(title,"Unstructured text")
        with self.assertRaises(ValueError):
            pptx(title,"## Dense\n"+"\n".join("- "+"W"*140 for _ in range(5)))

    def test_idempotent_new_format_publication_no_overwrite(self):
        import os
        for kind,(title,body,ext) in INPUTS.items():
            ident=uuid.uuid4().hex
            art=create_artifact(self.root,ident,kind,title,body)
            expected=art["path"].read_bytes()
            self.assertEqual(create_artifact(self.root,ident,kind,title,body),art)
            with self.assertRaises(ValueError):
                create_artifact(self.root,ident,kind,title+" modified",body)
            self.assertEqual(art["path"].read_bytes(),expected)
            outside=self.root/(kind+"-alias")
            os.link(art["path"],outside)
            try:
                with self.assertRaises(ValueError):
                    create_artifact(self.root,ident,kind,title,body)
            finally:
                outside.unlink()
        self.assertEqual(list((self.root/"artifacts").glob(".artifact-*")),[])

    @unittest.skipUnless(all(importlib.util.find_spec(n) for n in ("pypdf","openpyxl","pptx")),
                         "Optional independent QA parsers are not installed")
    def test_independent_parsers_reopen_generated_files(self):
        from pypdf import PdfReader
        from openpyxl import load_workbook
        from pptx import Presentation
        artifacts={}
        for kind,(title,body,_) in INPUTS.items():
            artifacts[kind]=create_artifact(self.root,uuid.uuid4().hex,kind,title,body)["path"]
        pdfdoc=PdfReader(str(artifacts["pdf"]))
        self.assertEqual(len(pdfdoc.pages),1)
        self.assertIn("Synthetic (test) & proof",pdfdoc.pages[0].extract_text())
        wb=load_workbook(artifacts["spreadsheet"],data_only=False)
        self.assertEqual(wb.active["B4"].value,12)
        self.assertEqual(wb.active["B5"].data_type,"s")
        self.assertEqual(wb.active["B5"].value,"=SUM(A1:A2)")
        deck=Presentation(str(artifacts["presentation"]))
        self.assertEqual(len(deck.slides),2)
        self.assertIn("Slide one",[s.text for s in deck.slides[0].shapes if s.has_text_frame])
        self.assertIn(chr(0x2022)+" Next bullet",[s.text for s in deck.slides[1].shapes if s.has_text_frame])
