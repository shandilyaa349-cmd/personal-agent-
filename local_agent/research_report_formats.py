"""Generate and independently read back exact local research evidence XLSX/PDF."""
from __future__ import annotations

import csv
import hashlib
from io import BytesIO,StringIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile,BadZipFile
from . import office_formats,document_extract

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
    for i,(url,source) in enumerate(zip(scope["sources"],sources),1):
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
        for kind in ("evidence","email","phone"):
            item=source.get(kind)
            if item is None:continue
            start,end=item["start_offset"],item["end_offset"]
            value=item["text"] if kind=="evidence" else item["value"]
            if not 0<=start<end<=len(text) or text[start:end]!=value:
                raise ValueError("Source evidence offset mismatch")


def render(scope,sources):
    _validate_sources(scope,sources)
    records=[HEADERS.copy()]
    pdf_lines=[
        "Requested company label (not independently verified): "+scope["company"],
        "Research question: "+scope["question"],
        "Only owner-approved exact public HTTPS GET sources. TLS fetch is not independent verification.",
        "No contact deliverability, business relationship, buyer demand or purchase intent verified.",
        "Excerpt SHA256 hashes normalized fetched visible text; raw webpage not archived.",
    ]
    omissions=[]
    for s in sources:
        quote=s.get("evidence") or {}
        email,email_offsets=_contact(s,"email")
        phone,phone_offsets=_contact(s,"phone")
        offset=f"{quote['start_offset']}:{quote['end_offset']}" if quote else ""
        note="; ".join(x for x in (email_offsets,phone_offsets,s.get("note","")) if x)
        records.append([_cell(x) for x in [scope["company"],s["id"],s["url"],s["status"],s.get("fetched_at_utc",""),
                        s.get("title",""),quote.get("text",""),offset,s.get("excerpt_sha256",""),email,phone,note]])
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
    return {"title":TITLE,"rows":records,"csv":body,"pdf_body":pdf_body,"pdf_omissions":omissions}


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


def generate(expected):
    xlsx=office_formats.xlsx(expected["title"],expected["csv"])
    pdf=office_formats.pdf(expected["title"],expected["pdf_body"])
    return {"xlsx":(xlsx,xlsx_read(xlsx,expected)),"pdf":(pdf,pdf_read(pdf,expected))}
