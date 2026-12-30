"""Bounded extraction of registered app-owned document formats only."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

from . import workspace_files as wf

MAX_ARTIFACT=512*1024
MAX_TEXT=60000
MAX_XML=256*1024
CHUNK=600
STRIDE=480
_WORD="http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def artifact_bytes(engine,row):
    """Read only an already-registered exact generated path, revalidate identity/digest."""
    artifact_id=row["id"]
    name=row["name"]
    ext=Path(name).suffix.lower()
    if (ext not in {".docx",".pdf"} or name!=artifact_id+ext or row["path"]!=name
        or not 0<row["size"]<=MAX_ARTIFACT):
        raise ValueError("Unsupported registered artifact or size")
    root=engine.artifact_root
    if not wf._directory(root.lstat()) or root.resolve()!=root:
        raise RuntimeError("Unsafe artifact directory")
    target=root/name
    before=target.lstat()
    if not wf._regular(before) or before.st_size!=row["size"]:
        raise RuntimeError("Unsafe artifact file")
    flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
    fd=os.open(target,flags)
    try:
        current=os.fstat(fd)
        if (not wf._regular(current) or current.st_size!=row["size"] or
            (current.st_dev,current.st_ino)!=(before.st_dev,before.st_ino)):
            raise RuntimeError("Artifact identity changed")
        with os.fdopen(fd,"rb",closefd=False) as handle:
            data=handle.read(row["size"]+1)
        if len(data)!=row["size"] or hashlib.sha256(data).hexdigest()!=row["digest"]:
            raise RuntimeError("Artifact integrity failed")
        after=target.lstat()
        if (after.st_dev,after.st_ino)!=(current.st_dev,current.st_ino) or not wf._regular(after):
            raise RuntimeError("Artifact identity changed")
        return data
    finally:os.close(fd)


def _xml(raw):
    if len(raw)>MAX_XML or b"\x00" in raw or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b",raw,re.I):
        raise ValueError("Unsafe or oversized document XML")
    try:return ET.fromstring(raw)
    except ET.ParseError as error:raise ValueError("Malformed document XML") from error


def docx(data):
    # Only app-generated DOCX package with exactly the reviewed parts.
    try:
        with ZipFile(BytesIO(data)) as z:
            entries=z.infolist()
            if (len(entries)!=3 or set(i.filename for i in entries)!={"[Content_Types].xml","_rels/.rels","word/document.xml"}
                or any(i.flag_bits&1 or i.file_size>MAX_XML for i in entries)
                or sum(i.file_size for i in entries)>MAX_XML):
                raise ValueError("Unsupported or unsafe DOCX package")
            roots={i.filename:_xml(z.read(i)) for i in entries}
    except (BadZipFile,KeyError,RuntimeError,OSError) as error:
        raise ValueError("Malformed DOCX package") from error
    if any(el.get("TargetMode","").casefold()=="external" for root in roots.values() for el in root.iter()):
        raise ValueError("External document relationship rejected")
    root=roots["word/document.xml"]
    if root.tag!=f"{{{_WORD}}}document":
        raise ValueError("Unexpected document body")
    text="\n".join("".join(node.text or "" for node in p.iter(f"{{{_WORD}}}t"))
                   for p in root.iter(f"{{{_WORD}}}p"))
    return text,"generated_docx_paragraph_text_v1",[(None,0,len(text))]


def _literal(line):
    if not line.startswith(b"(") or not line.endswith(b") Tj"):
        raise ValueError("Unexpected generated PDF text command")
    inner=line[1:-4]; out=bytearray(); i=0
    while i<len(inner):
        b=inner[i]
        if b==92:  # only escapes emitted by our own generated PDF writer
            i+=1
            if i>=len(inner) or inner[i] not in (40,41,92):
                raise ValueError("Unsupported generated PDF escape")
            out.append(inner[i])
        elif b in (40,41):
            raise ValueError("Invalid generated PDF text")
        else:out.append(b)
        i+=1
    return out.decode("cp1252")


def generated_pdf(data):
    # This is deliberately NOT a general PDF parser or OCR. It reads only
    # our own registered immutable office_formats.pdf literal stream layout.
    if not data.startswith(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n") or not data.endswith(b"%%EOF\n"):
        raise ValueError("Unsupported generated PDF layout")
    xref=re.search(rb"startxref\n([0-9]+)\n%%EOF\n$",data)
    if not xref or int(xref.group(1))>=len(data) or not data[int(xref.group(1)):].startswith(b"xref\n"):
        raise ValueError("Generated PDF reference invalid")
    streams=list(re.finditer(rb"(?m)^[0-9]+ 0 obj\n<< /Length ([0-9]+) >>\nstream\n",data))
    if not 1<=len(streams)<=12:
        raise ValueError("Unsupported generated PDF pages")
    pages=[]
    for page_number,match in enumerate(streams,1):
        length=int(match.group(1)); start=match.end()
        if not 1<=length<=MAX_XML or data[start+length:start+length+17]!=b"endstream\nendobj\n":
            raise ValueError("Generated PDF stream invalid")
        stream=data[start:start+length]
        lines=stream.splitlines()
        values=[]
        for line in lines:
            if line.endswith(b" Tj ET"):
                footer=re.fullmatch(rb"ET BT /F2 9 Tf 0\.35 0\.43 0\.5 rg 1 0 0 1 48 32 Tm \(Page ([0-9]+) / ([0-9]+)\) Tj ET",line)
                if footer is None or int(footer.group(1))!=page_number or int(footer.group(2))!=len(streams):
                    raise ValueError("Unexpected generated PDF footer")
                values.append("Page "+footer.group(1).decode()+" / "+footer.group(2).decode())
                continue
            if not line.endswith(b" Tj"):
                continue
            # The app writer places a fixed text matrix and the literal Tj
            # on the same line; no arbitrary PDF operators are interpreted.
            command=re.fullmatch(rb"1 0 0 1 48 [0-9]+ Tm (\(.*\) Tj)",line)
            if command is None:
                raise ValueError("Unsupported generated PDF text operator")
            values.append(_literal(command.group(1)))
        if not values or not values[-1].startswith("Page "):
            raise ValueError("Unexpected generated PDF page text")
        pages.append("\n".join(values))
    pieces=[]; ranges=[]; offset=0
    for page,value in enumerate(pages,1):
        if pieces:offset+=2
        pieces.append(value);ranges.append((page,offset,offset+len(value)));offset+=len(value)
    return "\n\n".join(pieces),"generated_pdf_literal_page_text_v1",ranges


def extract(format_name,data):
    if format_name in {"txt","csv","md","json"}:
        if not isinstance(data,str):raise ValueError("Expected registered text")
        text,basis,ranges=data,"utf8_decoded_codepoint_v1",[(None,0,len(data))]
    elif format_name=="docx":
        text,basis,ranges=docx(data)
    elif format_name=="pdf":
        text,basis,ranges=generated_pdf(data)
    else:raise ValueError("Unsupported registered document format")
    if not text.strip() or len(text)>MAX_TEXT or any(0xD800<=ord(x)<=0xDFFF or (ord(x)<32 and x not in "\r\n\t") for x in text):
        raise ValueError("Empty, oversized or unsafe extracted text")
    return text,basis,ranges


def chunks(text,ranges):
    result=[]
    for page,start,end in ranges:
        pos=start
        while pos<end:
            stop=min(pos+CHUNK,end)
            value=text[pos:stop]
            if value.strip():result.append({"start_offset":pos,"end_offset":stop,"page":page,"text":value})
            if stop==end:break
            pos+=STRIDE
    if not result:raise ValueError("No searchable document text")
    return result
