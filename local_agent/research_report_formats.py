"""Generate and independently read back exact local research evidence XLSX/PDF."""
from __future__ import annotations

import csv
import hashlib
from io import BytesIO,StringIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile,BadZipFile
from . import office_formats,document_extract,artifacts

TITLE="Company source evidence report"
HEADERS=["Requested company","Source ID","Exact source URL","Fetch status","Fetched UTC","Page title",
         "Literal evidence","Evidence offsets","Excerpt SHA256","Published generic email",
         "Published labelled phone","Contact offsets and limits"]
_S="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _cell(text):
    # Exact text is used only if valid for both XML and app artifact writer;
    # unsupported controls are explicitly omitted, never silently transformed.
    if not isinstance(text,str):raise ValueError("Invalid evidence cell")
    if len(text)>300:raise ValueError("Evidence cell exceeds reviewed limit")
    if any(ord(x)<32 and x not in "\n\r\t" or 127<=ord(x)<=159 or 0xd800<=ord(x)<=0xdfff or
           ord(x) in (0xfffe,0xffff) for x in text):
        return "[Unsafe control text omitted; exact evidence stored in report record]"
    return text


def _contact(source,kind):
    value=source.get(kind)
    if not value:return "", ""
    return value["value"],f"{kind} excerpt offsets {value['start_offset']}:{value['end_offset']}"


def _validate_sources(scope,sources):
    if len(sources)!=len(scope["sources"]):
        raise ValueError("Source record count mismatch")
    labels=scope.get("company_labels")
    if labels is not None and (not isinstance(labels,list) or len(labels)!=len(sources) or not scope.get("batch_mode")):
        raise ValueError("Batch company mapping mismatch")
    for i,(url,source) in enumerate(zip(scope["sources"],sources),1):
        if labels is not None and source.get("company_label")!=labels[i-1]:
            raise ValueError("Batch company label mismatch")
        if source.get("id")!=f"S{i}" or source.get("url")!=url:
            raise ValueError("Source record URL mismatch")
        status=source.get("status")
        if status not in {"fetched","failed","blocked","not_attempted","discarded"}:
            raise ValueError("Unknown source outcome")
        if status!="fetched":
            if any(source.get(k) for k in ("excerpt","evidence","email","phone","fetched_at_utc")):
                raise ValueError("Unfetched source must not contain claims or contacts")
            continue
        text=source.get("excerpt")
        if not isinstance(text,str) or hashlib.sha256(text.encode()).hexdigest()!=source.get("excerpt_sha256"):
            raise ValueError("Source excerpt digest mismatch")
        raw=source.get("raw_body_sha256")
        size=source.get("raw_body_bytes")
        if raw is not None or size is not None:
            if (not isinstance(raw,str) or len(raw)!=64 or any(ch not in "0123456789abcdef" for ch in raw)
                or type(size) is not int or not 0<=size<=256*1024):
                raise ValueError("Invalid raw HTTP body provenance")
        for kind in ("evidence","email","phone"):
            item=source.get(kind)
            if item is None:continue
            start,end=item["start_offset"],item["end_offset"]
            value=item["text"] if kind=="evidence" else item["value"]
            if not 0<=start<end<=len(text) or text[start:end]!=value:
                raise ValueError("Source evidence offset mismatch")


def render(scope,sources):
    _validate_sources(scope,sources)
    version=scope.get("report_version",1)
    records=[HEADERS.copy()]
    if version>=2:records[0][8]="Raw body / excerpt SHA256"
    pdf_lines=[
        "Requested company label (not independently verified): "+scope["company"],
        "Research question: "+scope["question"],
        "Only owner-approved exact public HTTPS GET sources. TLS fetch is not independent verification.",
        "No contact deliverability, business relationship, buyer demand or purchase intent verified.",
        "Excerpt SHA256 hashes normalized fetched visible text; raw webpage not archived.",
    ]
    if version>=2:pdf_lines.append("Raw body SHA256 hashes actual bounded HTTP response bytes; body not retained.")
    omissions=[]
    for s in sources:
        quote=s.get("evidence") or {}
        email,email_offsets=_contact(s,"email")
        phone,phone_offsets=_contact(s,"phone")
        offset=f"{quote['start_offset']}:{quote['end_offset']}" if quote else ""
        note="; ".join(x for x in (email_offsets,phone_offsets,s.get("note","")) if x)
        digest_cell=s.get("excerpt_sha256","")
        if version>=2:digest_cell="Raw: "+(s.get("raw_body_sha256") or "Unavailable")+"; Excerpt: "+(digest_cell or "Unavailable")
        records.append([_cell(x) for x in [s.get("company_label",scope["company"]),s["id"],s["url"],s["status"],s.get("fetched_at_utc",""),
                        s.get("title",""),quote.get("text",""),offset,digest_cell,email,phone,note]])
        section=[
            "",f"{s['id']} | {s['status']}",
            "Exact URL: "+s["url"],
            "Fetched UTC: "+(s.get("fetched_at_utc") or "Not fetched"),
            "Page title: "+(s.get("title") or "Not available"),
            "Literal evidence: "+(quote.get("text") or "No evidence extracted"),
            "Excerpt offsets: "+(offset or "Not available"),
            "Excerpt SHA256: "+(s.get("excerpt_sha256") or "Not available"),
            "Published generic email: "+(email or "Not found in retained source excerpt"),
            "Published labelled phone: "+(phone or "Not found in retained source excerpt"),
            "Contact evidence: "+(note or "No contact evidence"),
        ]
        if version>=2:section.insert(7,"Raw body SHA256: "+(s.get("raw_body_sha256") or "Not available"))
        pdf_lines.extend(section)
    # The existing local PDF writer is WinAnsi only; preserve unsupported
    # Unicode evidence verbatim in Excel and the encrypted report record.
    safe=[]
    for i,line in enumerate(pdf_lines):
        try:
            line.encode("cp1252")
            if any((ord(ch)<32 and ch not in "\t") or 127<=ord(ch)<=159 or ord(ch) in (0x2028,0x2029) for ch in line):
                raise ValueError("Unsupported control")
            safe.append(line)
        except (UnicodeEncodeError,ValueError):
            label=line.split(":",1)[0] if ":" in line else "Evidence text"
            if len(label)>50 or not label.isascii():label="Evidence text"
            safe.append(label+": [Exact text in XLSX/report record; PDF font cannot render safely]")
            omissions.append({"line":i+1,"field":label})
    buffer=StringIO(newline="")
    csv.writer(buffer,lineterminator="\n").writerows(records)
    body=buffer.getvalue()
    pdf_body="\n".join(safe)
    docx_lines=[];docx_omissions=[]
    for i,line in enumerate(pdf_lines):
        if any((ord(ch)<32 and ch not in "\t\n\r") or 127<=ord(ch)<=159 or 0xd800<=ord(ch)<=0xdfff
               or ord(ch) in (0xfffe,0xffff) for ch in line):
            docx_lines.append("[Unsafe control text omitted; exact evidence retained in report record]")
            docx_omissions.append({"line":i+1,"field":"Unsafe control text"})
        else:docx_lines.append(line)
    return {"title":TITLE,"rows":records,"csv":body,"pdf_body":pdf_body,"pdf_omissions":omissions,
            "docx_body":"\n".join(docx_lines),"docx_omissions":docx_omissions}


def xlsx_read(data,expected):
    # Verify the workbook's actual cell values and lack of executable formulas.
    try:
        with ZipFile(BytesIO(data)) as z:
            if len(z.infolist())>12 or any(i.file_size>512*1024 for i in z.infolist()):
                raise ValueError("Unexpected workbook structure")
            if z.testzip() is not None:
                raise ValueError("Workbook CRC failed")
            for i in z.infolist():
                name=i.filename
                if name.endswith((".xml",".rels")):
                    root=ET.fromstring(z.read(i))
                    if any(el.get("TargetMode","").casefold()=="external" for el in root.iter()):
                        raise ValueError("External workbook relation rejected")
            sheet=ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    except (BadZipFile,KeyError,ET.ParseError) as error:
        raise ValueError("Workbook read-back failed") from error
    if sheet.findall(".//"+_S+"f"):raise ValueError("Workbook formula rejected")
    rows=sheet.findall(".//"+_S+"row")
    if len(rows)!=len(expected["rows"])+1:raise ValueError("Workbook row count mismatch")
    def values(row):
        out=[]
        for cell in row.findall(_S+"c"):
            if cell.get("t")=="inlineStr":
                node=cell.find(".//"+_S+"t")
            elif cell.get("t")=="n":node=cell.find(_S+"v")
            else:raise ValueError("Unexpected workbook cell type")
            if node is None:raise ValueError("Missing workbook cell")
            out.append(node.text or "")
        return out
    if values(rows[0])!=[expected["title"]]:raise ValueError("Workbook title mismatch")
    actual=[values(row) for row in rows[1:]]
    if actual!=expected["rows"]:raise ValueError("Workbook evidence cell values mismatch")
    return {"title":expected["title"],"headers":actual[0],"rows":actual[1:],
            "row_count":len(actual)-1,"formula_cells":0,"content_verified":True,
            "sha256":hashlib.sha256(data).hexdigest()}


def pdf_read(data,expected):
    text,basis,ranges=document_extract.extract("pdf",data)
    title_lines,pages=office_formats._pdf_lines(expected["title"],expected["pdf_body"])
    expected_text="\n\n".join("\n".join([*title_lines,*lines,f"Page {i} / {len(pages)}"])
                              for i,lines in enumerate(pages,1))
    if text!=expected_text:raise ValueError("PDF literal text read-back mismatch")
    return {"title":expected["title"],"text":text,"page_count":len(ranges),
            "offset_basis":basis,"pages":[{"page":page,"start_offset":start,"end_offset":end}
                                        for page,start,end in ranges],
            "omissions":expected["pdf_omissions"],"content_verified":True,
            "sha256":hashlib.sha256(data).hexdigest(),
            "verification_mode":"generated_literal_text_not_visual_render"}


def docx_read(data,expected):
    text,basis,_=document_extract.extract("docx",data)
    expected_text="\n".join([expected["title"],*expected["docx_body"].splitlines()])
    if text!=expected_text:raise ValueError("DOCX paragraph text read-back mismatch")
    return {"title":expected["title"],"text":text,"offset_basis":basis,
            "paragraph_count":len(text.split("\n")),"omissions":expected["docx_omissions"],
            "content_verified":True,"sha256":hashlib.sha256(data).hexdigest(),
            "verification_mode":"generated_docx_paragraph_text_not_visual_render"}


def generate(expected,selected=("xlsx","pdf")):
    output={}
    for kind in selected:
        if kind=="xlsx":
            raw=office_formats.xlsx(expected["title"],expected["csv"]);verification=xlsx_read(raw,expected)
        elif kind=="pdf":
            raw=office_formats.pdf(expected["title"],expected["pdf_body"]);verification=pdf_read(raw,expected)
        elif kind=="docx":
            raw=artifacts._docx(expected["title"],expected["docx_body"]);verification=docx_read(raw,expected)
        else:raise ValueError("Unknown selected report format")
        output[kind]=(raw,verification)
    return output
