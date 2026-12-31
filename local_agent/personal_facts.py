"""Explicit owner-approved personal facts/preferences; keyed conflict histories."""
from __future__ import annotations
import hashlib,hmac,json,re,uuid
from datetime import datetime
from typing import Literal

from cryptography.fernet import Fernet,InvalidToken
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict,Field,StrictBool
from .engine import now,safe_text

MAX_VERSIONS=240
MAX_LINEAGE=30
_ID=re.compile(r"[0-9a-f]{32}\Z")
_HASH=re.compile(r"[0-9a-f]{64}\Z")
_FIELDS="id,fact_id,key_hash,revision,receipt"

def _key_hash(key_material,kind,key):
    return hmac.new(key_material,("personal-fact/v1:"+kind+":"+" ".join(key.casefold().split())).encode(),hashlib.sha256).hexdigest()

def _table(c):
    return c.execute("SELECT 1 FROM sqlite_master WHERE name='personal_fact_versions' AND type='table'").fetchone() is not None

def _linked(c,sid):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE name='project_sessions' AND type='table'").fetchone() and
                c.execute("SELECT 1 FROM project_sessions WHERE session_id=?",(sid,)).fetchone())

def _decode(row,key):
    ident,fid,digest,revision,encrypted=row[:5]
    if (not isinstance(ident,str) or not _ID.fullmatch(ident) or not isinstance(fid,str) or not _ID.fullmatch(fid) or
        not isinstance(digest,str) or not _HASH.fullmatch(digest) or type(revision) is not int or not 1<=revision<=MAX_LINEAGE or
        not isinstance(encrypted,bytes) or len(encrypted)>16000):raise ValueError("Invalid personal fact metadata")
    value=json.loads(Fernet(key).decrypt(encrypted))
    if not isinstance(value,dict) or set(value)!={"id","fact_id","key_hash","revision","kind","key","value","decision","reason","source","created_at"}:
        raise ValueError("Invalid personal fact receipt")
    if any(value[k]!=v for k,v in (("id",ident),("fact_id",fid),("key_hash",digest),("revision",revision))):
        raise ValueError("Personal fact scope binding mismatch")
    if (value["kind"] not in ("fact","preference") or not isinstance(value["key"],str) or not 1<=len(value["key"])<=80 or
        _key_hash(key,value["kind"],value["key"])!=digest or not isinstance(value["value"],str) or not 1<=len(value["value"])<=600 or
        value["decision"] not in ("asserted","conflict","corrected") or not isinstance(value["reason"],str) or len(value["reason"])>300 or
        (value["decision"]=="corrected" and not value["reason"]) or
        not isinstance(value["created_at"],str) or len(value["created_at"])>60 or datetime.fromisoformat(value["created_at"]).tzinfo is None):
        raise ValueError("Invalid personal fact fields")
    source=value["source"]
    if not isinstance(source,dict) or source.get("kind") not in ("manual","session"):raise ValueError("Invalid personal fact source")
    if source["kind"]=="manual":
        if set(source)!={"kind","owner_assertion"} or source["owner_assertion"] is not True:raise ValueError("Invalid manual provenance")
    else:
        if (set(source)!={"kind","session_id","message_id","message_digest","start_offset","end_offset","quote"} or
            any(not isinstance(source[k],str) or not _ID.fullmatch(source[k]) for k in ("session_id","message_id")) or
            not isinstance(source["message_digest"],str) or not _HASH.fullmatch(source["message_digest"]) or
            type(source["start_offset"]) is not int or type(source["end_offset"]) is not int or
            not 0<=source["start_offset"]<source["end_offset"]<=2000 or source["quote"]!=value["value"] or
            source["end_offset"]-source["start_offset"]!=len(value["value"])):
            raise ValueError("Invalid exact message citation")
    return value

def _state(c,value,key):
    source=value["source"]
    if source["kind"]=="manual":return "owner_assertion"
    if _linked(c,source["session_id"]):return "source_unavailable"
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_messages'").fetchone():return "source_unavailable"
    row=c.execute("SELECT role,text FROM chat_messages WHERE session_id=? AND id=?",(source["session_id"],source["message_id"])).fetchone()
    if not row or row[0]!="user":return "source_unavailable"
    try:text=Fernet(key).decrypt(row[1]).decode()
    except (InvalidToken,UnicodeError,TypeError):return "source_unavailable"
    if (hashlib.sha256(text.encode()).hexdigest()!=source["message_digest"] or
        text[source["start_offset"]:source["end_offset"]]!=source["quote"]):
        return "source_unavailable"
    return "exact_user_message"

def _group(c,rows,key):
    history=[_decode(row,key) for row in rows]
    if not history or any(v["revision"]!=n for n,v in enumerate(history,1)) or history[0]["decision"]!="asserted" or any(
        v["fact_id"]!=history[0]["fact_id"] or v["key_hash"]!=history[0]["key_hash"] or v["kind"]!=history[0]["kind"] or v["key"]!=history[0]["key"] or
        (n>0 and v["decision"]=="asserted") for n,v in enumerate(history)):
        raise ValueError("Personal fact history integrity unavailable")
    for v in history:v["source_state"]=_state(c,v,key)
    active=next(v for v in reversed(history) if v["decision"] in ("asserted","corrected"))
    conflicts=[v for v in history if v["decision"]=="conflict" and v["revision"]>active["revision"]]
    return {"fact_id":history[0]["fact_id"],"kind":history[0]["kind"],"key":history[0]["key"],"revision":history[-1]["revision"],
            "active":active,"conflicts":conflicts,"history":history,"status":"conflict_unresolved" if conflicts else "recorded",
            "verified_truth":False,"scope":"personal_owner_assertion"}

def _groups(c,key):
    if not _table(c):return []
    rows=c.execute("SELECT "+_FIELDS+" FROM personal_fact_versions ORDER BY fact_id,revision LIMIT ?",(MAX_VERSIONS+1,)).fetchall()
    if len(rows)>MAX_VERSIONS:raise ValueError("Personal fact limit exceeded")
    grouped={}
    for r in rows:grouped.setdefault(r[1],[]).append(r)
    groups=[_group(c,g,key) for g in grouped.values()]
    if len({(g["kind"]," ".join(g["key"].casefold().split())) for g in groups})!=len(groups):raise ValueError("Duplicate personal fact lineage")
    return groups

def validate_registry(c,key):
    if key is None and c.execute("SELECT 1 FROM personal_fact_versions LIMIT 1").fetchone():raise ValueError("Personal fact key unavailable")
    if key is not None:_groups(c,key)

def remove_session_lineages(c,key):
    groups=_groups(c,key)
    return sum(c.execute("DELETE FROM personal_fact_versions WHERE fact_id=?",(g["fact_id"],)).rowcount
               for g in groups if any(v["source"]["kind"]=="session" for v in g["history"]))

def context_rows(c,key):
    """Read only active, compatible, provenance-available records; caller gates opt-in."""
    try:groups=_groups(c,key)
    except (ValueError,TypeError,InvalidToken,KeyError):return None,None
    # Even conflicting keyed records block old matching unstructured memory guesses.
    keys=[g["key"] for g in groups]
    active=[(g["key"],g["active"]["value"]) for g in groups
            if not g["conflicts"] and g["active"]["source_state"] in ("owner_assertion","exact_user_message")]
    return active,keys

class FactInput(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)
    key:str=Field(min_length=1,max_length=80)
    value:str=Field(min_length=1,max_length=600)
    kind:Literal["fact","preference"]="fact"
    mode:Literal["assert","correct"]="assert"
    expected_revision:int|None=Field(default=None,ge=1,le=MAX_LINEAGE)
    reason:str=Field(default="",max_length=300)
    source:Literal["manual","session"]="manual"
    session_id:str|None=Field(default=None,pattern=r"^[a-f0-9]{32}$")
    message_id:str|None=Field(default=None,pattern=r"^[a-f0-9]{32}$")
    confirm:StrictBool

class PersonalFacts:
    def __init__(self,engine):
        self.engine=engine
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS personal_fact_versions(
                      id TEXT PRIMARY KEY,fact_id TEXT NOT NULL,key_hash TEXT NOT NULL,revision INTEGER NOT NULL,receipt BLOB NOT NULL,
                      UNIQUE(key_hash,revision))""")

    def _source(self,c,body,value):
        if body.source=="manual":
            if body.session_id is not None or body.message_id is not None:raise HTTPException(400,"Manual source cannot select conversation")
            return {"kind":"manual","owner_assertion":True}
        if not body.session_id or not body.message_id or _linked(c,body.session_id):raise HTTPException(403,"Only an explicit non-project user conversation may support personal memory")
        row=c.execute("SELECT role,text FROM chat_messages WHERE session_id=? AND id=?",(body.session_id,body.message_id)).fetchone()
        if not row or row["role"]!="user":raise HTTPException(400,"Exact user-authored message is required")
        text=self.engine.dec(row["text"]);at=text.find(value)
        if at<0 or at+len(value)>2000:raise HTTPException(400,"Value must occur verbatim in the chosen user message")
        return {"kind":"session","session_id":body.session_id,"message_id":body.message_id,
                "message_digest":hashlib.sha256(text.encode()).hexdigest(),"start_offset":at,"end_offset":at+len(value),"quote":value}

    def add(self,body):
        if body.confirm is not True:raise HTTPException(409,"Explicit owner confirmation required")
        try:
            k=safe_text(body.key);v=safe_text(body.value);reason=safe_text(body.reason) if body.reason.strip() else ""
        except ValueError:raise HTTPException(400,"Use non-sensitive personal fact wording") from None
        if any(c in k for c in "\r\n\t") or not k.strip():raise HTTPException(400,"Use a short single-line subject")
        if body.mode=="correct" and (body.expected_revision is None or not reason):raise HTTPException(409,"Select the exact latest revision and provide a correction reason")
        digest=_key_hash(self.engine.key_material,body.kind,k)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise HTTPException(409,"Emergency STOP active")
            source=self._source(c,body,v)
            rows=c.execute("SELECT "+_FIELDS+" FROM personal_fact_versions WHERE key_hash=? ORDER BY revision",(digest,)).fetchall()
            current=rows[-1][3] if rows else 0
            if body.expected_revision is not None and body.expected_revision!=current:raise HTTPException(409,"Personal fact revision changed")
            if not rows and body.mode=="correct":raise HTTPException(409,"No existing personal fact to correct")
            try:group=_group(c,rows,self.engine.key_material) if rows else None
            except (ValueError,InvalidToken,TypeError,KeyError):raise HTTPException(409,"Personal fact history integrity failed") from None
            if group and body.mode=="assert" and (group["active"]["value"]==v or any(x["value"]==v for x in group["conflicts"])):
                return {**group,"duplicate":True}
            if current>=MAX_LINEAGE or c.execute("SELECT COUNT(*) FROM personal_fact_versions").fetchone()[0]>=MAX_VERSIONS:
                raise HTTPException(409,"Personal fact history limit reached")
            ident=uuid.uuid4().hex;fid=group["fact_id"] if group else uuid.uuid4().hex
            value={"id":ident,"fact_id":fid,"key_hash":digest,"revision":current+1,"kind":body.kind,
                   "key":group["key"] if group else k,"value":v,"decision":"corrected" if body.mode=="correct" else "conflict" if group else "asserted",
                   "reason":reason,"source":source,"created_at":now()}
            c.execute("INSERT INTO personal_fact_versions VALUES(?,?,?,?,?)",(ident,fid,digest,current+1,self.engine.enc(json.dumps(value,ensure_ascii=False))))
            self.engine._event(c,"personal_fact_"+value["decision"],"Owner-reviewed personal fact history changed")
            rows=c.execute("SELECT "+_FIELDS+" FROM personal_fact_versions WHERE key_hash=? ORDER BY revision",(digest,)).fetchall()
            return {**_group(c,rows,self.engine.key_material),"duplicate":False}

    def list(self):
        with self.engine.tx() as c:
            try:return {"facts":_groups(c,self.engine.key_material),"scope":"personal_owner_assertions","untrusted_content":True}
            except (ValueError,InvalidToken,TypeError,KeyError):raise HTTPException(409,"Personal fact history integrity failed") from None

    def delete(self,fid,revision,confirm):
        if confirm is not True:raise HTTPException(409,"Explicit history deletion required")
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise HTTPException(409,"Emergency STOP active")
            rows=c.execute("SELECT "+_FIELDS+" FROM personal_fact_versions WHERE fact_id=? ORDER BY revision",(fid,)).fetchall()
            if not rows:raise HTTPException(404,"Personal fact unavailable")
            if rows[-1][3]!=revision:raise HTTPException(409,"Personal fact revision changed")
            count=c.execute("DELETE FROM personal_fact_versions WHERE fact_id=?",(fid,)).rowcount
            self.engine._event(c,"personal_fact_removed","Owner-confirmed personal fact history deletion")
            return {"deleted":True,"versions_removed":count,"source_preserved":True}

def install_personal_facts(app,engine,auth):
    store=PersonalFacts(engine)
    router=APIRouter(prefix="/api/personal-facts",dependencies=[Depends(auth)])
    @router.get("")
    def listing():return store.list()
    @router.post("")
    def add(body:FactInput):return store.add(body)
    @router.delete("/{fid}")
    def delete(fid:str,expected_revision:int,confirm:bool=False):return store.delete(fid,expected_revision,confirm)
    app.include_router(router)
