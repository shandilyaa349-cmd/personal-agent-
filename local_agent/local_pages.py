"""Owner-only versioned local pages with bounded typed blocks.

No executable markup, arbitrary URLs, file paths, remote sharing or automatic
agent execution. Every saved change is an immutable encrypted revision.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from .engine import safe_text, now

MAX_PAGES=40
MAX_REVISIONS=30
MAX_COMMENTS=100
_ID=re.compile(r"[0-9a-f]{32}\Z")


def _plain(value,maximum,*,multiline=False,blank=False):
    if blank and value=="":
        return value
    result=safe_text(value)
    if len(result)>maximum or (not multiline and any(ch in result for ch in "\r\n\t")):
        raise ValueError("Invalid bounded page text")
    return result


class StrictModel(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)


class Heading(StrictModel):
    type: Literal["heading"]
    level: Literal[2,3]=2
    text: str=Field(min_length=1,max_length=120)

    @field_validator("text")
    @classmethod
    def validate_text(cls,value): return _plain(value,120)


class Paragraph(StrictModel):
    type: Literal["paragraph"]
    text: str=Field(min_length=1,max_length=900)

    @field_validator("text")
    @classmethod
    def validate_text(cls,value): return _plain(value,900,multiline=True)


class CheckItem(StrictModel):
    text: str=Field(min_length=1,max_length=160)
    done: StrictBool=False

    @field_validator("text")
    @classmethod
    def validate_text(cls,value): return _plain(value,160)


class Checklist(StrictModel):
    type: Literal["checklist"]
    items: list[CheckItem]=Field(min_length=1,max_length=20)


Column=Annotated[str,Field(min_length=1,max_length=60)]
Cell=Annotated[str,Field(max_length=160)]
Row=Annotated[list[Cell],Field(min_length=1,max_length=8)]


class Table(StrictModel):
    type: Literal["table"]
    columns: list[Column]=Field(min_length=1,max_length=8)
    rows: list[Row]=Field(max_length=30)

    @model_validator(mode="after")
    def shape(self):
        self.columns=[_plain(col,60) for col in self.columns]
        if len({x.casefold() for x in self.columns})!=len(self.columns):
            raise ValueError("Table headers must be unique")
        if any(len(row)!=len(self.columns) for row in self.rows):
            raise ValueError("Table must have a rectangular shape")
        self.rows=[[_plain(cell,160,blank=True) for cell in row] for row in self.rows]
        return self


class Attachment(StrictModel):
    type: Literal["attachment"]
    artifact_id: str=Field(pattern=r"^[0-9a-f]{32}$")
    label: str=Field(min_length=1,max_length=80)

    @field_validator("label")
    @classmethod
    def validate_label(cls,value): return _plain(value,80)


Block=Annotated[Heading|Paragraph|Checklist|Table|Attachment,Field(discriminator="type")]


class PageDocument(StrictModel):
    title: str=Field(min_length=1,max_length=100)
    blocks: list[Block]=Field(min_length=1,max_length=20)

    @field_validator("title")
    @classmethod
    def validate_title(cls,value): return _plain(value,100)

    @model_validator(mode="after")
    def size(self):
        if len(_canonical(self.model_dump()))>16384:
            raise ValueError("Page exceeds local byte limit")
        return self


class Edit(StrictModel):
    expected_revision:int=Field(ge=1,le=MAX_REVISIONS)
    document:PageDocument


class Restore(StrictModel):
    expected_revision:int=Field(ge=1,le=MAX_REVISIONS)
    source_revision:int=Field(ge=1,le=MAX_REVISIONS)
    confirm:StrictBool


class Comment(StrictModel):
    revision:int=Field(ge=1,le=MAX_REVISIONS)
    body:str=Field(min_length=1,max_length=400)

    @field_validator("body")
    @classmethod
    def validate_body(cls,value):return _plain(value,400,multiline=True)


def _canonical(document):
    return json.dumps(document,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()


def _digest(document):return hashlib.sha256(_canonical(document)).hexdigest()


def install_local_pages(app,engine,owner_auth):
    with engine.tx() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS local_pages(
            id TEXT PRIMARY KEY,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,current_revision INTEGER NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS local_page_revisions(
            page_id TEXT NOT NULL,revision INTEGER NOT NULL,document BLOB NOT NULL,
            digest TEXT NOT NULL,created_at TEXT NOT NULL,restored_from INTEGER,
            PRIMARY KEY(page_id,revision))""")
        c.execute("""CREATE TABLE IF NOT EXISTS local_page_comments(
            id TEXT PRIMARY KEY,page_id TEXT NOT NULL,revision INTEGER NOT NULL,
            body BLOB NOT NULL,created_at TEXT NOT NULL)""")
    router=APIRouter(prefix="/api/local-pages",dependencies=[Depends(owner_auth)])

    def header(c,pid):
        if not isinstance(pid,str) or not _ID.fullmatch(pid):
            raise HTTPException(404,"Local page unavailable")
        row=c.execute("SELECT * FROM local_pages WHERE id=?",(pid,)).fetchone()
        if row is None:
            raise HTTPException(404,"Local page unavailable")
        return row

    def revision(c,pid,number):
        row=c.execute("SELECT * FROM local_page_revisions WHERE page_id=? AND revision=?",(pid,number)).fetchone()
        if row is None:
            raise HTTPException(404,"Page revision unavailable")
        try:
            data=json.loads(engine.dec(row["document"]))
            if _digest(data)!=row["digest"]:
                raise ValueError("digest")
            doc=PageDocument.model_validate(data).model_dump()
            if _digest(doc)!=row["digest"]:
                raise ValueError("canonical")
        except Exception:
            raise HTTPException(409,"Local page revision integrity failed") from None
        return {"revision":row["revision"],"document":doc,"digest":row["digest"],
                "created_at":row["created_at"],"restored_from":row["restored_from"]}

    def stop(c):
        if engine._stopped(c):
            raise HTTPException(409,"Emergency stop active")

    def attachments(c,document):
        for block in document["blocks"]:
            if block["type"]=="attachment":
                # Registered metadata only. The existing artifact download route
                # separately verifies hash and owner access before serving bytes.
                if c.execute("SELECT 1 FROM artifacts WHERE id=?",(block["artifact_id"],)).fetchone() is None:
                    raise HTTPException(400,"Page may reference only registered local artifacts")

    def append(c,pid,number,document,restored_from=None):
        if number>MAX_REVISIONS:
            raise HTTPException(409,"Local page revision limit reached")
        attachments(c,document)
        created=now()
        c.execute("INSERT INTO local_page_revisions VALUES(?,?,?,?,?,?)",
                  (pid,number,engine.enc(_canonical(document).decode()),_digest(document),created,restored_from))
        c.execute("UPDATE local_pages SET current_revision=?,updated_at=? WHERE id=?",(number,created,pid))
        return {"id":pid,"current_revision":number,**revision(c,pid,number),"executed":False}

    @router.get("")
    def list_pages():
        with engine.tx() as c:
            result=[]
            for row in c.execute("SELECT * FROM local_pages ORDER BY updated_at DESC,id").fetchall():
                value=revision(c,row["id"],row["current_revision"])
                result.append({"id":row["id"],"title":value["document"]["title"],"current_revision":row["current_revision"],
                               "created_at":row["created_at"],"updated_at":row["updated_at"]})
            return {"pages":result}

    @router.post("")
    def create_page(body:PageDocument):
        document=body.model_dump()
        with engine.tx() as c:
            stop(c)
            if c.execute("SELECT COUNT(*) FROM local_pages").fetchone()[0]>=MAX_PAGES:
                raise HTTPException(409,"Local page count limit reached")
            pid=uuid.uuid4().hex;created=now()
            c.execute("INSERT INTO local_pages VALUES(?,?,?,1)",(pid,created,created))
            return append(c,pid,1,document)

    @router.get("/{pid}")
    def get_page(pid:str):
        with engine.tx() as c:
            page=header(c,pid);value=revision(c,pid,page["current_revision"])
            history=[dict(row) for row in c.execute("SELECT revision,digest,created_at,restored_from FROM local_page_revisions WHERE page_id=? ORDER BY revision DESC",(pid,))]
            comments=[]
            for row in c.execute("SELECT * FROM local_page_comments WHERE page_id=? ORDER BY rowid",(pid,)):
                try: text=_plain(engine.dec(row["body"]),400,multiline=True)
                except Exception: raise HTTPException(409,"Local comment integrity failed") from None
                comments.append({"id":row["id"],"revision":row["revision"],"body":text,"created_at":row["created_at"]})
            return {"id":pid,"current_revision":page["current_revision"],**value,"history":history,"comments":comments}

    @router.get("/{pid}/revisions/{number}")
    def get_revision(pid:str,number:int):
        with engine.tx() as c:
            header(c,pid)
            return {"id":pid,**revision(c,pid,number)}

    @router.put("/{pid}")
    def edit_page(pid:str,body:Edit):
        document=body.document.model_dump()
        with engine.tx() as c:
            stop(c);page=header(c,pid)
            if page["current_revision"]!=body.expected_revision:
                raise HTTPException(409,"Page changed; reload current revision before editing")
            return append(c,pid,body.expected_revision+1,document)

    @router.post("/{pid}/restore")
    def restore_page(pid:str,body:Restore):
        with engine.tx() as c:
            stop(c);page=header(c,pid)
            if body.confirm is not True or page["current_revision"]!=body.expected_revision:
                raise HTTPException(409,"Confirm exact current page and restore source")
            source=revision(c,pid,body.source_revision)
            return append(c,pid,body.expected_revision+1,source["document"],body.source_revision)

    @router.post("/{pid}/comments")
    def comment_page(pid:str,body:Comment):
        with engine.tx() as c:
            stop(c);header(c,pid);revision(c,pid,body.revision)
            if c.execute("SELECT COUNT(*) FROM local_page_comments WHERE page_id=?",(pid,)).fetchone()[0]>=MAX_COMMENTS:
                raise HTTPException(409,"Local page comment limit reached")
            cid=uuid.uuid4().hex;created=now()
            c.execute("INSERT INTO local_page_comments VALUES(?,?,?,?,?)",(cid,pid,body.revision,engine.enc(body.body),created))
            return {"id":cid,"revision":body.revision,"body":body.body,"created_at":created,"external":False}

    app.include_router(router)
