"""Explicit owner-file ingestion; no arbitrary host-path traversal or execution."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile, BadZipFile

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError
from . import document_extract as dx
from .engine import now

MAX_BYTES=256*1024
MAX_RECORDS=16
MAX_TOTAL=3*1024*1024
MAX_B64=4*((MAX_BYTES+2)//3)
MAX_BODY=MAX_B64+4096
FORMATS={"txt","md","csv","json","docx","pdf","png","jpg","jpeg"}
_SCOPE="project:approved-document-import"
_ID=re.compile(r"[0-9a-f]{32}\Z")
_HASH=re.compile(r"[0-9a-f]{64}\Z")
_WORD="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_BASIS={"utf8_decoded_codepoint_v1","import_docx_paragraph_text_v1","import_pdf_page_text_v1","import_windows_ocr_en_us_v1"}
_PAGED={"import_pdf_page_text_v1","import_windows_ocr_en_us_v1"}
_FIELDS="id,project_id,name,format,size,digest,source,extracted,created_at"

class Input(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    name:str=Field(min_length=1,max_length=100)
    content_base64:str=Field(min_length=4,max_length=MAX_B64)

class Approve(Input):
    expected_digest:str=Field(pattern=r"^[a-f0-9]{64}$")
    approval_id:str=Field(min_length=43,max_length=43)
    confirm:StrictBool

async def parse_request(request:Request,model):
    # Authenticate before reading a capped request stream; no eager FastAPI JSON body.
    if request.headers.get("content-type","").split(";",1)[0].lower()!="application/json":
        raise HTTPException(415,"Expected JSON upload")
    raw=bytearray()
    async for chunk in request.stream():
        if len(raw)+len(chunk)>MAX_BODY:
            raise HTTPException(413,"Document upload exceeds limit")
        raw.extend(chunk)
    try:return model.model_validate_json(raw)
    except (ValueError,ValidationError):raise HTTPException(400,"Invalid document upload fields") from None

def _format(name):
    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,99}",name) or name.endswith((" ",".")):
        raise ValueError("Choose one plain file name; paths not allowed")
    stem,sep,fmt=name.rpartition(".");fmt=fmt.lower()
    if not stem or not sep or fmt not in FORMATS:
        raise ValueError("Unsupported selected file type")
    return fmt

def _payload(name,encoded):
    fmt=_format(name)
    data=base64.b64decode(encoded,validate=True)
    if not 1<=len(data)<=MAX_BYTES or base64.b64encode(data).decode("ascii")!=encoded:
        raise ValueError("Invalid document byte length or encoding")
    return fmt,data

def _plain_text(text):
    if (not isinstance(text,str) or not text.strip() or len(text)>dx.MAX_TEXT or
        any(0xD800<=ord(x)<=0xDFFF or (ord(x)<32 and x not in "\r\n\t") for x in text)):
        raise ValueError("Empty, oversized or unsafe extracted text")

def _docx(data):
    # No extraction to disk, external requests, macros, embedded packages,
    # DTDs/entities or external relationships. Inspect bounded OOXML members.
    try:
        with ZipFile(BytesIO(data)) as z:
            entries=z.infolist();names=[i.filename for i in entries]
            if (not 3<=len(entries)<=100 or len(names)!=len(set(names)) or
                "[Content_Types].xml" not in names or "_rels/.rels" not in names or "word/document.xml" not in names or
                sum(i.file_size for i in entries)>1024*1024):
                raise ValueError("Unsupported DOCX package")
            document=None
            for i in entries:
                name=i.filename;parts=name.split("/")
                if (not name or "\\" in name or name.startswith("/") or any(p in ("",".","..") for p in parts) or
                    i.flag_bits&1 or i.file_size>dx.MAX_XML or i.compress_type not in (0,8) or
                    (not name.endswith((".xml",".rels"))) or "vbaproject" in name.lower() or
                    any(part.lower() in {"embeddings","activex","customxml"} for part in parts)):
                    raise ValueError("Unsafe DOCX member")
                # Zip member's declared size is checked; read at most one extra byte.
                with z.open(i) as f:raw=f.read(dx.MAX_XML+1)
                if len(raw)!=i.file_size:raise ValueError("Invalid DOCX member")
                root=dx._xml(raw)
                if any(el.get("TargetMode","").casefold()=="external" for el in root.iter()):
                    raise ValueError("External DOCX relationship rejected")
                if name=="[Content_Types].xml" and any("macroenabled" in el.get("ContentType","").casefold() for el in root.iter()):
                    raise ValueError("Macro-enabled DOCX rejected")
                if name=="word/document.xml":document=root
            if document is None or document.tag!=f"{{{_WORD}}}document":raise ValueError("Invalid DOCX document")
            text="\n".join("".join(node.text or "" for node in p.iter(f"{{{_WORD}}}t")) for p in document.iter(f"{{{_WORD}}}p"))
    except (BadZipFile,RuntimeError,KeyError,OSError) as error:
        raise ValueError("Malformed DOCX package") from error
    return text,"import_docx_paragraph_text_v1",[(None,0,len(text))]

def extraction_record(text,basis,ranges):
    _plain_text(text)
    if basis not in _BASIS or not isinstance(ranges,(list,tuple)) or not 1<=len(ranges)<=12:
        raise ValueError("Invalid extraction receipt")
    checked=[]
    previous=-1
    for number,item in enumerate(ranges,1):
        if not isinstance(item,(list,tuple)) or len(item)!=3:raise ValueError("Invalid extraction range")
        page,start,end=item
        if (type(start) is not int or type(end) is not int or not 0<=start<=end<=len(text) or start<previous or
            (basis in _PAGED and (type(page) is not int or page!=number)) or
            (basis=="import_windows_ocr_en_us_v1" and len(ranges)!=1) or
            (basis not in _PAGED and (page is not None or len(ranges)!=1 or start!=0 or end!=len(text)))):
            raise ValueError("Invalid extraction ranges")
        checked.append((page,start,end));previous=end
    if checked[0][1]!=0 or checked[-1][2]!=len(text):
        raise ValueError("Incomplete extraction coverage")
    dx.chunks(text,checked)
    return text,basis,checked

def extract_uploaded(fmt,data,check):
    if fmt in {"txt","md","csv","json"}:
        if data.startswith((b"%PDF-",b"MZ",b"PK\x03\x04",b"\x7fELF")):raise ValueError("Unexpected binary signature")
        text=data.decode("utf-8")
        if fmt=="json":
            # Parse syntax solely to verify the claimed format. No values are executed.
            try:json.loads(text)
            except (ValueError,RecursionError) as error:raise ValueError("Malformed JSON") from error
        result=text,"utf8_decoded_codepoint_v1",[(None,0,len(text))]
    elif fmt=="docx":result=_docx(data)
    elif fmt=="pdf":
        from .pdf_import_worker import extract_pdf
        result=extract_pdf(data,check)
    elif fmt in {"png","jpg","jpeg"}:
        from .windows_ocr import extract_image
        result=extract_image(fmt,data,check)
    else:raise ValueError("Unsupported file format")
    check()
    return extraction_record(*result)

def _meta(ident,pid,name,fmt,size,digest,created):
    return {"import_id":ident,"project_id":pid,"name":name,"format":fmt,"size":size,
            "digest":digest,"created_at":created,"untrusted_content":True,
            "scope":"owner-selected bytes; project-exclusive; no execution or external upload"}

def _verify(row,key):
    ident,pid,name,fmt,size,digest,source,extracted,created=row
    if (not isinstance(ident,str) or not _ID.fullmatch(ident) or not isinstance(pid,str) or not _ID.fullmatch(pid) or
        _format(name)!=fmt or type(size) is not int or not 1<=size<=MAX_BYTES or not isinstance(digest,str) or not _HASH.fullmatch(digest) or
        not isinstance(created,str) or len(created)>50 or datetime.fromisoformat(created).tzinfo is None):
        raise ValueError("Invalid imported document metadata")
    cipher=Fernet(key)
    if not isinstance(source,bytes) or len(source)>MAX_BYTES*2 or not isinstance(extracted,bytes) or len(extracted)>dx.MAX_TEXT*12:
        raise ValueError("Imported document receipt exceeded limit")
    data=cipher.decrypt(source)
    if len(data)!=size or hashlib.sha256(data).hexdigest()!=digest:
        raise ValueError("Imported source bytes do not match receipt")
    receipt=json.loads(cipher.decrypt(extracted))
    meta=_meta(ident,pid,name,fmt,size,digest,created)
    if type(receipt) is not dict or set(receipt)!={"metadata","text","basis","ranges"} or receipt["metadata"]!=meta:
        raise ValueError("Invalid imported extraction receipt or scope binding")
    expected_basis={"docx":"import_docx_paragraph_text_v1","pdf":"import_pdf_page_text_v1",
                    "png":"import_windows_ocr_en_us_v1","jpg":"import_windows_ocr_en_us_v1","jpeg":"import_windows_ocr_en_us_v1"}.get(fmt,"utf8_decoded_codepoint_v1")
    if receipt["basis"]!=expected_basis:raise ValueError("Imported extraction basis mismatch")
    return meta,extraction_record(receipt["text"],receipt["basis"],receipt["ranges"])

def validate_registry(c,key):
    rows=c.execute("SELECT "+_FIELDS+" FROM project_imports LIMIT ?",(MAX_RECORDS+1,)).fetchall()
    if len(rows)>MAX_RECORDS or (rows and key is None):raise ValueError("Imported registry limit")
    total=0
    for row in rows:
        meta,_=_verify(row,key);total+=meta["size"]
        if not c.execute("SELECT 1 FROM projects WHERE id=?",(meta["project_id"],)).fetchone():
            raise ValueError("Import association unavailable")
    if total>MAX_TOTAL:raise ValueError("Imported registry exceeds storage limit")

class Imports:
    def __init__(self,engine,review,retrieval):
        self.engine=engine;self.review=review;self.retrieval=retrieval
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS project_imports(
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL,name TEXT NOT NULL,format TEXT NOT NULL,
                size INTEGER NOT NULL,digest TEXT NOT NULL,source BLOB NOT NULL,extracted BLOB NOT NULL,
                created_at TEXT NOT NULL, UNIQUE(project_id,name,digest))""")

    def _input(self,pid,body):
        try:fmt,data=_payload(body.name,body.content_base64)
        except (ValueError,TypeError):raise HTTPException(400,"Invalid selected file name or encoded bytes") from None
        if self.engine.token.encode() in data:
            raise HTTPException(400,"Authorization material cannot be imported")
        digest=hashlib.sha256(data).hexdigest()
        meta={"project_id":pid,"name":body.name,"format":fmt,"size":len(data),"digest":digest}
        return meta,data

    def preview(self,pid,body):
        meta,_=self._input(pid,body)
        epoch=self.review.epoch()
        with self.engine.tx() as c:
            self.retrieval.project(c,pid);self.retrieval._epoch(c,epoch)
        return {**meta,"executed":False,"approval_required":True,
                "scope":"Register these exact owner-selected bytes only; no arbitrary file reads, no execution",
                **self.review.issue(_SCOPE,meta)}

    def approve(self,pid,body):
        meta,data=self._input(pid,body)
        if meta["digest"]!=body.expected_digest:raise HTTPException(409,"Selected bytes changed; review again")
        with self.engine.tx() as c:self.retrieval.project(c,pid)
        epoch=self.review.consume(body.approval_id,_SCOPE,meta,body.confirm)
        def check():
            if not self.review.valid(epoch):raise HTTPException(409,"Import cancelled")
        check()
        reservation=None;policy=self.retrieval.policy
        try:
            if policy is not None and meta["format"] in {"pdf","png","jpg","jpeg"}:
                reservation=policy.try_worker()
                if reservation is None:raise HTTPException(503,"Local document extraction temporarily deferred by resource policy")
            text,basis,ranges=extract_uploaded(meta["format"],data,check)
        except (ValueError,RuntimeError,UnicodeError,OSError,RecursionError):
            raise HTTPException(400,"Document could not be safely extracted; unsupported, encrypted, malformed, or parser/OCR unavailable") from None
        finally:
            if reservation is not None:policy.release(reservation)
        if self.engine.token in text:
            raise HTTPException(400,"Authorization material cannot be imported")
        with self.engine.tx() as c:
            self.retrieval._epoch(c,epoch);self.retrieval.project(c,pid)
            existing=c.execute("SELECT "+_FIELDS+" FROM project_imports WHERE project_id=? AND name=? AND digest=?",(pid,meta["name"],meta["digest"])).fetchone()
            if existing:
                return {**self.read(c,pid,existing[0])[0],"registered":True,"already_registered":True}
            count,total=c.execute("SELECT COUNT(*),COALESCE(SUM(size),0) FROM project_imports").fetchone()
            if count>=MAX_RECORDS or total+len(data)>MAX_TOTAL:raise HTTPException(409,"Imported document storage limit reached")
            import uuid
            ident=uuid.uuid4().hex;created=now()
            scoped=_meta(ident,pid,meta["name"],meta["format"],len(data),meta["digest"],created)
            body_bytes=json.dumps({"metadata":scoped,"text":text,"basis":basis,"ranges":ranges},ensure_ascii=False,separators=(",",":")).encode()
            c.execute("INSERT INTO project_imports VALUES(?,?,?,?,?,?,?,?,?)",
                      (ident,pid,meta["name"],meta["format"],len(data),meta["digest"],self.engine.crypto.encrypt(data),
                       self.engine.crypto.encrypt(body_bytes),created))
            saved,_=self.read(c,pid,ident)
            self.engine._event(c,"document_import","Owner-approved document bytes registered to a project")
            return {**saved,"registered":True,"already_registered":False,"hash_readback_verified":True,
                    "extraction_basis":basis}

    def read(self,c,pid,ident):
        self.retrieval.project(c,pid)
        if not isinstance(ident,str) or not _ID.fullmatch(ident):raise HTTPException(404,"Imported document unavailable")
        row=c.execute("SELECT "+_FIELDS+" FROM project_imports WHERE project_id=? AND id=?",(pid,ident)).fetchone()
        if row is None:raise HTTPException(404,"Imported document unavailable")
        try:return _verify(row,self.engine.key_material)
        except (ValueError,TypeError,InvalidToken):raise HTTPException(409,"Imported document integrity failed") from None

    def download(self,pid,ident):
        with self.engine.tx() as c:
            meta,_=self.read(c,pid,ident)
            row=c.execute("SELECT source FROM project_imports WHERE project_id=? AND id=?",(pid,ident)).fetchone()
            return meta,self.engine.crypto.decrypt(row[0])

    def listing(self,pid):
        with self.engine.tx() as c:
            self.retrieval.project(c,pid);items=[];unavailable=0
            for (ident,) in c.execute("SELECT id FROM project_imports WHERE project_id=? ORDER BY created_at,id LIMIT ?",(pid,MAX_RECORDS)):
                try:items.append(self.read(c,pid,ident)[0])
                except HTTPException:unavailable+=1
            return {"imports":items,"unavailable_imports":unavailable,"max_bytes":MAX_BYTES}

    def delete(self,pid,ident,confirm):
        if confirm is not True:raise HTTPException(409,"Explicit imported document deletion confirmation required")
        with self.engine.tx() as c:
            self.retrieval.project(c,pid)
            if c.execute("SELECT 1 FROM project_documents WHERE project_id=? AND kind='import' AND reference=?",(pid,ident)).fetchone():
                raise HTTPException(409,"Remove document index first")
            if not c.execute("DELETE FROM project_imports WHERE project_id=? AND id=?",(pid,ident)).rowcount:
                raise HTTPException(404,"Imported document unavailable")
            self.engine._event(c,"document_import_removed","Owner removed imported project document")
        return {"deleted":True,"original_owner_file_untouched":True}
