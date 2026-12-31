"""Separate P-256 phone grants. No owner token, arbitrary tool, or file scope."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
from .text_policy import safe_text
from .engine import now
from .mobile_chat import MobileChatJobs,SUBMIT,PROGRESS,text_digest

PROTOCOL = "personal-agent-phone/v1"
ENDPOINT = "https://127.0.0.1:18787"
PAIR_TTL = 120
REQUEST_TTL = 30
MAX_READ_BYTES = 128 * 1024
MAX_SYNC_BYTES = 512 * 1024
SYNC_OPERATION = "__sync_v1__"
TASK_SUBMIT = "__memory_submit_v1__"
TASK_STATUS = "__memory_status_v1__"
CHAT_SUBMIT = "__chat_submit_v1__"
MEMORY_SCOPE = re.compile(r"^memory\.submit:[0-9a-f]{64}$")
MAX_PHONE_SUBMISSIONS = 500
ID = re.compile(r"^[0-9a-f]{32}$")
SCOPE = re.compile(r"^(?:session|job|notification|objective|artifact|chat_progress)\.read:[0-9a-f]{32}$")


def encode(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode(text, minimum, maximum):
    if not isinstance(text, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", text) or len(text) > 2 * maximum:
        raise ValueError("Invalid base64url")
    try:
        raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid base64url") from exc
    if not minimum <= len(raw) <= maximum or encode(raw) != text:
        raise ValueError("Invalid base64url")
    return raw


def public_key(value):
    raw = decode(value, 91, 91)
    key = serialization.load_der_public_key(raw)
    if (not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1)
            or key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != raw):
        raise ValueError("Only canonical P-256 SPKI DER public keys")
    return raw


def verify(raw_key, message, signature):
    try:
        key = serialization.load_der_public_key(raw_key)
        if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
            raise ValueError("Invalid key")
        key.verify(decode(signature, 8, 72), message, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise HTTPException(401, "Invalid phone proof") from exc


def message(kind, **claims):
    return json.dumps({"protocol": PROTOCOL, "kind": kind, **claims}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True).encode("ascii")


def valid_scope(value):
    return value == "status.read" or isinstance(value, str) and bool(SCOPE.fullmatch(value))


def valid_grant(value):
    return valid_scope(value) or isinstance(value,str) and bool(MEMORY_SCOPE.fullmatch(value) or SUBMIT.fullmatch(value))


def memory_scope(text):
    # The approved text is literal data, never parsed as a command/workflow.
    if (type(text) is not str or not 1<=len(text)<=500 or text!=text.strip()
            or any(not ch.isprintable() for ch in text)
            or re.search(r"(?i)(https?://|www\.|mailto:)", text)):
        raise HTTPException(400,"Use exact non-sensitive single-line memory text")
    try:
        if safe_text(text)!=text:
            raise ValueError("Not exact text")
    except ValueError as exc:
        raise HTTPException(400,"Use exact non-sensitive single-line memory text") from exc
    return "memory.submit:"+hashlib.sha256(text.encode("utf-8")).hexdigest()


class PhoneStore:
    def __init__(self, engine, sessions, pin, clock=None):
        self.engine = engine
        self.sessions = sessions
        self.pin = pin
        self.cursor_key = hmac.digest(engine.key_material,b"personal-agent-phone-cursor/v1","sha256")
        self.clock = clock or time.time
        self.monotonic = time.monotonic
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS phone_devices(
                id TEXT PRIMARY KEY,label BLOB NOT NULL,public_key BLOB NOT NULL,scopes TEXT NOT NULL,
                certificate_sha256 TEXT NOT NULL,created_at INTEGER NOT NULL,revoked INTEGER NOT NULL DEFAULT 0)""")
            c.execute("""CREATE TABLE IF NOT EXISTS phone_offers(
                id TEXT PRIMARY KEY,label BLOB NOT NULL,public_key BLOB NOT NULL,scopes TEXT NOT NULL,
                message BLOB NOT NULL,expires INTEGER NOT NULL,deadline REAL NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS phone_challenges(
                id TEXT PRIMARY KEY,device_id TEXT NOT NULL,operation TEXT NOT NULL,
                message BLOB NOT NULL,expires INTEGER NOT NULL,deadline REAL NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS phone_submissions(
                device_id TEXT NOT NULL,scope TEXT NOT NULL,task_id TEXT UNIQUE NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(device_id,scope))""")
            c.execute("""CREATE TRIGGER IF NOT EXISTS phone_stop
                 AFTER UPDATE OF value ON settings WHEN NEW.key='stopped' AND NEW.value=1
                 BEGIN DELETE FROM phone_offers; DELETE FROM phone_challenges; END""")
            c.execute("DELETE FROM phone_offers")
            c.execute("DELETE FROM phone_challenges")
            # A new ephemeral TLS identity always requires fresh owner enrollment.
            c.execute("UPDATE phone_devices SET revoked=1 WHERE certificate_sha256!=?", (pin,))
        self.chat=MobileChatJobs(self)

    def _check_stop(self, c):
        if self.engine._stopped(c):
            raise HTTPException(409, "Emergency stop active")

    def _prune(self, c):
        now, mono = int(self.clock()), self.monotonic()
        for table in ("phone_offers", "phone_challenges"):
            c.execute(f"DELETE FROM {table} WHERE expires<=? OR deadline<=?", (now, mono))

    def _active(self, c, device_id):
        row = c.execute("SELECT * FROM phone_devices WHERE id=? AND revoked=0 AND certificate_sha256=?",
                        (device_id, self.pin)).fetchone()
        if row is None:
            raise HTTPException(401, "Phone authorization unavailable")
        return row

    def metadata(self, row):
        return {"device_id": row["id"], "label": self.engine.dec(row["label"]),
                "fingerprint": hashlib.sha256(row["public_key"]).hexdigest(),
                "scopes": json.loads(row["scopes"]), "created_at": row["created_at"],
                "revoked": bool(row["revoked"])}

    def _exists(self,c,scope):
        if scope=="status.read" or MEMORY_SCOPE.fullmatch(scope):
            return True
        kind,identifier=scope.split(":",1)
        table={"chat.submit":"chat_sessions","chat_progress.read":"chat_sessions","session.read":"chat_sessions","job.read":"tasks","notification.read":"events","objective.read":"objective_runs","artifact.read":"artifacts"}[kind]
        return c.execute(f"SELECT 1 FROM {table} WHERE id=?",(identifier,)).fetchone() is not None

    def _resource(self,c,scope):
        if scope == "status.read":
            return {"status":"ok","transport":"private-loopback-tls"}
        kind, identifier = scope.split(":",1)
        if kind=="chat_progress.read":return self.chat.progress(c,identifier)
        if kind == "session.read":
            try:
                session = {k:v for k,v in self.sessions._session(c,identifier).items() if k in ("id","title","archived","created_at","updated_at")}
            except KeyError:
                return None
            messages = c.execute("SELECT * FROM chat_messages WHERE session_id=? ORDER BY rowid DESC LIMIT 20",
                                 (identifier,)).fetchall()
            # Never include other session IDs or message rows.
            session["messages"] = [self.sessions._message(m) for m in reversed(messages)]
            session["message_limit"] = 20
            return session
        if kind == "job.read":
            row = c.execute("SELECT id,kind,status,created_at,due_at FROM tasks WHERE id=?", (identifier,)).fetchone()
            return dict(row) if row else None
        if kind == "notification.read":
            # Explicit activity-event metadata, not raw personal phone notification text.
            row = c.execute("SELECT id,kind,created_at FROM events WHERE id=?", (identifier,)).fetchone()
            return dict(row) if row else None
        if kind=="objective.read":
            # Aggregate exact reviewed run progress, no project identifiers, plan,
            # prompt, title, stage names, arguments, results or artifact references.
            row=c.execute("""SELECT id,state AS status,updated_at FROM objective_runs WHERE id=?""",(identifier,)).fetchone()
            if row is None:
                return None
            progress=c.execute("""SELECT COUNT(*) AS total,
                COALESCE(SUM(state='completed'),0) AS completed,
                COALESCE(SUM(state='failed'),0) AS failed
                FROM objective_steps WHERE run_id=?""",(identifier,)).fetchone()
            return {**dict(row),"progress":dict(progress)}
        if kind=="artifact.read":
            # Registry metadata only. No path, name, digest, contents, parent
            # task ID or access to the file system. Registration is not download
            # authorization or current file integrity verification.
            row=c.execute("SELECT id,mime_type,size,created_at FROM artifacts WHERE id=?",(identifier,)).fetchone()
            return {**dict(row),"status":"registered"} if row else None
        return None

    def offer(self, label, spki, fingerprint, scopes, confirm, memory_text=None):
        if confirm is not True:
            raise HTTPException(409,"Explicit owner fingerprint and scope confirmation required")
        try:
            key = public_key(spki)
        except (ValueError,TypeError,UnsupportedAlgorithm) as exc:
            raise HTTPException(400,"Invalid phone P-256 public key") from exc
        if not secrets.compare_digest(hashlib.sha256(key).hexdigest(), fingerprint):
            raise HTTPException(400,"Phone public key fingerprint mismatch")
        label = label.strip()
        if not label or len(label)>80 or any(ord(ch)<32 for ch in label):
            raise HTTPException(400,"Invalid phone label")
        if not 1<=len(scopes)<=5 or len(set(scopes))!=len(scopes) or not all(valid_grant(x) for x in scopes):
            raise HTTPException(400,"Only exact phone reads, reviewed session chat and one exact memory grant supported")
        writes=[scope for scope in scopes if MEMORY_SCOPE.fullmatch(scope)]
        if len(writes)>1 or (writes and memory_scope(memory_text)!=writes[0]) or (not writes and memory_text is not None):
            raise HTTPException(400,"Owner must approve the exact memory text matching the one-use scope")
        chats=[scope for scope in scopes if SUBMIT.fullmatch(scope)]
        if len(chats)>1 or any(not all(prefix+scope.split(":",1)[1] in scopes for prefix in ("session.read:","chat_progress.read:")) for scope in chats):
            raise HTTPException(400,"Phone chat requires one exact session submit/read/progress grant")
        scopes = sorted(scopes)
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            # Resource existence check uses the same exact selector as execution.
            for scope in scopes:
                if not self._exists(c,scope):
                    raise HTTPException(404,"Scoped resource unavailable")
            if c.execute("SELECT COUNT(*) FROM phone_devices WHERE revoked=0").fetchone()[0]>=10:
                raise HTTPException(409,"Phone device limit reached")
            if c.execute("SELECT COUNT(*) FROM phone_offers").fetchone()[0]>=5:
                raise HTTPException(429,"Pending phone offer limit")
            if c.execute("SELECT 1 FROM phone_devices WHERE revoked=0 AND public_key=?",(key,)).fetchone() or c.execute(
                "SELECT 1 FROM phone_offers WHERE public_key=?",(key,)).fetchone():
                raise HTTPException(409,"Phone key already enrolled or pending")
            offer_id=secrets.token_hex(16)
            expires=int(self.clock())+PAIR_TTL
            msg=message("pair",offer_id=offer_id,fingerprint=fingerprint,scopes=scopes,
                        expires=expires,nonce=encode(secrets.token_bytes(32)),
                        certificate_sha256=self.pin,endpoint=ENDPOINT)
            c.execute("INSERT INTO phone_offers VALUES(?,?,?,?,?,?,?)",
                      (offer_id,self.engine.enc(label),key,json.dumps(scopes),
                       self.engine.enc(msg.decode("ascii")),expires,self.monotonic()+PAIR_TTL))
            return {"protocol":PROTOCOL,"endpoint":ENDPOINT,"certificate_sha256":self.pin,
                    "offer_id":offer_id,"fingerprint":fingerprint,"scopes":scopes,
                    "expires_at":expires,"message":encode(msg)}

    def pair(self, offer_id, signature):
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            row=c.execute("SELECT * FROM phone_offers WHERE id=?",(offer_id,)).fetchone()
            if row is None:
                raise HTTPException(401,"Phone offer unavailable")
            verify(row["public_key"],self.engine.dec(row["message"]).encode("ascii"),signature)
            if c.execute("SELECT COUNT(*) FROM phone_devices WHERE revoked=0").fetchone()[0]>=10:
                raise HTTPException(409,"Phone device limit reached")
            if c.execute("SELECT 1 FROM phone_devices WHERE revoked=0 AND public_key=?",(row["public_key"],)).fetchone():
                raise HTTPException(409,"Already enrolled")
            while c.execute("SELECT COUNT(*) FROM phone_devices").fetchone()[0]>=50:
                old=c.execute("SELECT id FROM phone_devices WHERE revoked=1 ORDER BY created_at,id LIMIT 1").fetchone()
                if not old:
                    raise HTTPException(409,"Phone registry full")
                c.execute("DELETE FROM phone_devices WHERE id=?",(old["id"],))
            did=secrets.token_hex(16)
            c.execute("INSERT INTO phone_devices VALUES(?,?,?,?,?,?,0)",(did,row["label"],row["public_key"],
                      row["scopes"],self.pin,int(self.clock())))
            c.execute("DELETE FROM phone_offers WHERE id=?",(offer_id,))
            return self.metadata(c.execute("SELECT * FROM phone_devices WHERE id=?",(did,)).fetchone())

    def devices(self):
        with self.engine.tx() as c:
            return {"devices":[self.metadata(r) for r in c.execute("SELECT * FROM phone_devices ORDER BY created_at DESC,id")]}

    def revoke(self,did):
        with self.engine.tx() as c:
            result=c.execute("UPDATE phone_devices SET revoked=1 WHERE id=?",(did,))
            if not result.rowcount:
                raise HTTPException(404,"Phone unavailable")
            c.execute("DELETE FROM phone_challenges WHERE device_id=?",(did,))
            for row in c.execute("SELECT * FROM phone_chat_jobs WHERE device_id=? AND state IN ('queued','running')",(did,)).fetchall():
                self.chat._terminal(c,row,"interrupted")
        return {"revoked":True}

    def cancel_offer(self,offer_id):
        with self.engine.tx() as c:
            c.execute("DELETE FROM phone_offers WHERE id=?",(offer_id,))
        return {"cancelled":True}

    def challenge(self,did,operation):
        if not valid_scope(operation):
            raise HTTPException(403,"Phone operation not permitted")
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            device=self._active(c,did)
            if operation not in json.loads(device["scopes"]):
                raise HTTPException(403,"Phone operation not permitted")
            if c.execute("SELECT COUNT(*) FROM phone_challenges WHERE device_id=?",(did,)).fetchone()[0]>=8:
                raise HTTPException(429,"Pending phone proof limit")
            cid=secrets.token_hex(16)
            expires=int(self.clock())+REQUEST_TTL
            msg=message("request",device_id=did,challenge_id=cid,operation=operation,
                        expires=expires,nonce=encode(secrets.token_bytes(32)),certificate_sha256=self.pin)
            c.execute("INSERT INTO phone_challenges VALUES(?,?,?,?,?,?)",(cid,did,operation,
                      self.engine.enc(msg.decode("ascii")),expires,self.monotonic()+REQUEST_TTL))
            return {"challenge_id":cid,"operation":operation,"message":encode(msg),"expires_at":expires}

    def execute(self,did,cid,signature):
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            device=self._active(c,did)
            row=c.execute("SELECT * FROM phone_challenges WHERE id=? AND device_id=?",(cid,did)).fetchone()
            if row is None:
                raise HTTPException(401,"Phone challenge unavailable")
            verify(device["public_key"],self.engine.dec(row["message"]).encode("ascii"),signature)
            operation=row["operation"]
            if not valid_scope(operation) or operation not in json.loads(device["scopes"]):
                raise HTTPException(403,"Phone operation not permitted")
            # Consume/read in one transaction; revoke/STOP cannot race access.
            c.execute("DELETE FROM phone_challenges WHERE id=?",(cid,))
            result=self._resource(c,operation)
            response={"operation":operation,"result":result if result is not None else {"status":"resource_unavailable"}}
            too_large=not self._response_fits(response,MAX_READ_BYTES)
        if too_large:
            raise HTTPException(413,"Phone read result too large")
        return response

    def _response_fits(self,payload,limit):
        # Match Starlette compact UTF-8 JSONResponse bounds before leaving the
        # read transaction. No partial result or cursor is returned on overflow.
        return len(json.dumps(payload,ensure_ascii=False,allow_nan=False,
                              separators=(",",":")).encode("utf-8"))<=limit

    def _reads(self,reads):
        if type(reads) is not list or not 1<=len(reads)<=5:
            raise HTTPException(400,"Select one to five exact read scopes")
        clean=[]
        for item in reads:
            if type(item) is not dict or set(item)!={"operation","cursor"}:
                raise HTTPException(400,"Invalid sync read")
            op,cursor=item["operation"],item["cursor"]
            if not isinstance(op,str) or not valid_scope(op):
                raise HTTPException(403,"Phone sync scope not permitted")
            if cursor is not None and (not isinstance(cursor,str) or not re.fullmatch(r"[0-9a-f]{64}",cursor)):
                raise HTTPException(400,"Invalid sync cursor")
            clean.append({"operation":op,"cursor":cursor})
        if len({r["operation"] for r in clean})!=len(clean):
            raise HTTPException(400,"Duplicate sync scope")
        return sorted(clean,key=lambda row:row["operation"])

    def sync_challenge(self,did,reads):
        reads=self._reads(reads)
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            device=self._active(c,did)
            grants=set(json.loads(device["scopes"]))
            if any(r["operation"] not in grants for r in reads):
                raise HTTPException(403,"Phone sync scope not permitted")
            if c.execute("SELECT COUNT(*) FROM phone_challenges WHERE device_id=?",(did,)).fetchone()[0]>=8:
                raise HTTPException(429,"Pending phone proof limit")
            cid=secrets.token_hex(16)
            expires=int(self.clock())+REQUEST_TTL
            msg=message("sync",device_id=did,challenge_id=cid,reads=reads,
                        expires=expires,nonce=encode(secrets.token_bytes(32)),certificate_sha256=self.pin)
            c.execute("INSERT INTO phone_challenges VALUES(?,?,?,?,?,?)",(cid,did,SYNC_OPERATION,
                      self.engine.enc(msg.decode("ascii")),expires,self.monotonic()+REQUEST_TTL))
            return {"challenge_id":cid,"reads":reads,"message":encode(msg),"expires_at":expires}

    def _cursor(self,did,operation,result):
        # Opaque stable digest has an independent derived key and is bound to
        # this TLS identity, device and exact resource, not a cross-device hash.
        material=json.dumps({"protocol":PROTOCOL,"device_id":did,"certificate_sha256":self.pin,
                     "operation":operation,"snapshot":result},sort_keys=True,ensure_ascii=False,
                     allow_nan=False,separators=(",",":")).encode("utf-8")
        return hmac.new(self.cursor_key,material,hashlib.sha256).hexdigest()

    def sync_execute(self,did,cid,signature):
        too_large=False
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            device=self._active(c,did)
            row=c.execute("SELECT * FROM phone_challenges WHERE id=? AND device_id=? AND operation=?",
                          (cid,did,SYNC_OPERATION)).fetchone()
            if row is None:
                raise HTTPException(401,"Phone sync challenge unavailable")
            signed=self.engine.dec(row["message"])
            verify(device["public_key"],signed.encode("ascii"),signature)
            claims=json.loads(signed)
            if (claims.get("protocol")!=PROTOCOL or claims.get("kind")!="sync" or
                claims.get("device_id")!=did or claims.get("challenge_id")!=cid or
                claims.get("certificate_sha256")!=self.pin or claims.get("expires")!=row["expires"]):
                raise HTTPException(403,"Phone sync challenge invalid")
            reads=self._reads(claims.get("reads"))
            grants=set(json.loads(device["scopes"]))
            if any(r["operation"] not in grants for r in reads):
                raise HTTPException(403,"Phone sync scope not permitted")
            # Verify all scopes before reading any. Each requested snapshot and
            # the nonce consumption share one transaction with grant checks.
            c.execute("DELETE FROM phone_challenges WHERE id=?",(cid,))
            results=[]
            for read in reads:
                op=read["operation"]
                result=self._resource(c,op)
                if result is None:
                    result={"status":"resource_unavailable"}
                cursor=self._cursor(did,op,result)
                changed=read["cursor"] is None or not secrets.compare_digest(read["cursor"],cursor)
                results.append({"operation":op,"cursor":cursor,"changed":changed,
                                "result":result if changed else None})
            response={"results":results,"sync":True}
            too_large=not self._response_fits(response,MAX_SYNC_BYTES)
        # Commit nonce consumption even when the complete batch is too large;
        # the owner must request a smaller selection, never replay/truncate.
        if too_large:
            raise HTTPException(413,"Sync result too large; select fewer exact scopes")
        return response

    def chat_challenge(self,did,scope,rid,text):
        if not SUBMIT.fullmatch(scope) or not ID.fullmatch(rid):raise HTTPException(403,"Exact phone session chat grant required")
        digest=text_digest(text)
        with self.engine.tx() as c:
            self._check_stop(c);self._prune(c)
            device=self._active(c,did);sid=scope.split(":",1)[1];grants=json.loads(device["scopes"])
            if not all(prefix+sid in grants for prefix in ("chat.submit:","session.read:","chat_progress.read:")):
                raise HTTPException(403,"Phone chat scope not permitted")
            if c.execute("SELECT COUNT(*) FROM phone_challenges WHERE device_id=?",(did,)).fetchone()[0]>=8:raise HTTPException(429,"Pending phone proof limit")
            cid=secrets.token_hex(16);expires=int(self.clock())+REQUEST_TTL
            msg=message("chat-submit",device_id=did,challenge_id=cid,scope=scope,request_id=rid,content_sha256=digest,
                        expires=expires,nonce=encode(secrets.token_bytes(32)),certificate_sha256=self.pin)
            c.execute("INSERT INTO phone_challenges VALUES(?,?,?,?,?,?)",(cid,did,CHAT_SUBMIT,self.engine.enc(msg.decode("ascii")),expires,self.monotonic()+REQUEST_TTL))
            return {"challenge_id":cid,"scope":scope,"request_id":rid,"content_sha256":digest,"message":encode(msg),"expires_at":expires}

    def chat_execute(self,did,cid,signature,text):
        digest=text_digest(text)
        with self.engine.tx() as c:
            self._check_stop(c);self._prune(c);device=self._active(c,did)
            row=c.execute("SELECT * FROM phone_challenges WHERE id=? AND device_id=? AND operation=?",(cid,did,CHAT_SUBMIT)).fetchone()
            if row is None:raise HTTPException(401,"Phone chat challenge unavailable")
            signed=self.engine.dec(row["message"]);verify(device["public_key"],signed.encode("ascii"),signature);claims=json.loads(signed)
            scope=claims.get("scope","");rid=claims.get("request_id","")
            if (claims.get("kind")!="chat-submit" or claims.get("protocol")!=PROTOCOL or claims.get("device_id")!=did
                    or claims.get("challenge_id")!=cid or claims.get("certificate_sha256")!=self.pin or claims.get("expires")!=row["expires"]
                    or not SUBMIT.fullmatch(scope) or not ID.fullmatch(rid) or not secrets.compare_digest(digest,claims.get("content_sha256",""))):
                raise HTTPException(403,"Phone chat proof invalid")
            sid=scope.split(":",1)[1];grants=json.loads(device["scopes"])
            if not all(prefix+sid in grants for prefix in ("chat.submit:","session.read:","chat_progress.read:")):raise HTTPException(403,"Phone chat scope not permitted")
            c.execute("DELETE FROM phone_challenges WHERE id=?",(cid,))
            return self.chat.record(c,did,rid,sid,text,digest)

    def _submission(self,c,did,scope):
        return c.execute("SELECT * FROM phone_submissions WHERE device_id=? AND scope=?",(did,scope)).fetchone()

    def _task_receipt(self,c,did,scope):
        submission=self._submission(c,did,scope)
        if submission is None:
            return {"scope":scope,"submitted":False}
        task=c.execute("SELECT id,kind,status,created_at FROM tasks WHERE id=?",(submission["task_id"],)).fetchone()
        # A previously executed note is never re-created if the owner deletes its task or memory.
        return {"scope":scope,"submitted":True,"task_id":submission["task_id"],"kind":"remember",
                "status":task["status"] if task is not None else "resource_unavailable",
                "created_at":task["created_at"] if task is not None else None,
                "content_sha256":scope.split(":",1)[1],
                "verified_encrypted_readback":bool(task is not None and task["kind"]=="remember" and
                    task["status"]=="completed" and submission["verified"])}

    def task_challenge(self,did,scope,text=None,*,status=False):
        if not isinstance(scope,str) or not MEMORY_SCOPE.fullmatch(scope):
            raise HTTPException(403,"Exact memory grant required")
        if not status and memory_scope(text)!=scope:
            raise HTTPException(403,"Memory text does not match exact grant")
        kind="task-status" if status else "task-submit"
        marker=TASK_STATUS if status else TASK_SUBMIT
        with self.engine.tx() as c:
            self._check_stop(c)
            self._prune(c)
            device=self._active(c,did)
            if scope not in json.loads(device["scopes"]):
                raise HTTPException(403,"Phone memory grant not permitted")
            if not status and self._submission(c,did,scope) is not None:
                raise HTTPException(409,"Memory grant already spent; request its status")
            if c.execute("SELECT COUNT(*) FROM phone_challenges WHERE device_id=?",(did,)).fetchone()[0]>=8:
                raise HTTPException(429,"Pending phone proof limit")
            cid=secrets.token_hex(16)
            expires=int(self.clock())+REQUEST_TTL
            msg=message(kind,device_id=did,challenge_id=cid,scope=scope,
                        expires=expires,nonce=encode(secrets.token_bytes(32)),certificate_sha256=self.pin)
            c.execute("INSERT INTO phone_challenges VALUES(?,?,?,?,?,?)",
                (cid,did,marker,self.engine.enc(msg.decode("ascii")),expires,self.monotonic()+REQUEST_TTL))
            return {"challenge_id":cid,"scope":scope,"message":encode(msg),"expires_at":expires}

    def _task_proof(self,c,did,cid,signature,*,status):
        self._check_stop(c)
        self._prune(c)
        device=self._active(c,did)
        marker=TASK_STATUS if status else TASK_SUBMIT
        row=c.execute("SELECT * FROM phone_challenges WHERE id=? AND device_id=? AND operation=?",
                      (cid,did,marker)).fetchone()
        if row is None:
            raise HTTPException(401,"Phone task challenge unavailable")
        signed=self.engine.dec(row["message"])
        verify(device["public_key"],signed.encode("ascii"),signature)
        claims=json.loads(signed)
        scope=claims.get("scope")
        if (claims.get("kind")!=("task-status" if status else "task-submit") or claims.get("protocol")!=PROTOCOL
                or claims.get("device_id")!=did or claims.get("challenge_id")!=cid
                or claims.get("certificate_sha256")!=self.pin or claims.get("expires")!=row["expires"]
                or not isinstance(scope,str) or not MEMORY_SCOPE.fullmatch(scope)
                or scope not in json.loads(device["scopes"])):
            raise HTTPException(403,"Phone task proof not permitted")
        return scope

    def task_execute(self,did,cid,signature,text):
        exact=memory_scope(text)
        spent=False
        with self.engine.tx() as c:
            scope=self._task_proof(c,did,cid,signature,status=False)
            if not secrets.compare_digest(exact,scope):
                raise HTTPException(403,"Memory text does not match signed grant")
            # Revocation, STOP, proof consumption, one-use grant, engine task,
            # encrypted memory readback and receipt share a single transaction.
            c.execute("DELETE FROM phone_challenges WHERE id=?",(cid,))
            if self._submission(c,did,scope) is not None:
                spent=True
            else:
                if c.execute("SELECT COUNT(*) FROM phone_submissions").fetchone()[0]>=MAX_PHONE_SUBMISSIONS:
                    raise HTTPException(409,"Phone submission history limit")
                task_id=uuid.uuid4().hex
                digest=hmac.new(self.engine.key_material,("remember: "+text).encode("utf-8"),hashlib.sha256).hexdigest()
                c.execute("""INSERT INTO tasks(id,text,payload,kind,status,result,created_at,due_at,idem,request_hash)
                             VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (task_id,self.engine.enc("remember: "+text),self.engine.enc(text),"remember","pending",None,now(),None,None,digest))
                c.execute("INSERT INTO phone_submissions VALUES(?,?,?,0)",(did,scope,task_id))
                self.engine._event(c,"task_created","Authorized phone encrypted memory task created")
                c.execute("SAVEPOINT phone_memory")
                try:
                    self.engine._execute(c,task_id)
                    task=c.execute("SELECT kind,status FROM tasks WHERE id=?",(task_id,)).fetchone()
                    stored=c.execute("SELECT text FROM memory WHERE id=?",(task_id,)).fetchone()
                    if (task is None or task["kind"]!="remember" or task["status"]!="completed"
                            or stored is None or not isinstance(stored["text"],bytes)
                            or stored["text"]==text.encode("utf-8") or self.engine.dec(stored["text"])!=text):
                        raise RuntimeError("Encrypted memory readback failed")
                    c.execute("UPDATE phone_submissions SET verified=1 WHERE device_id=? AND scope=?",(did,scope))
                    c.execute("RELEASE phone_memory")
                except Exception:
                    # Preserve the spent grant and failed job; roll back all partial action changes.
                    c.execute("ROLLBACK TO phone_memory")
                    c.execute("RELEASE phone_memory")
                    self.engine._fail(c,task_id,"Encrypted memory write not verified")
                receipt=self._task_receipt(c,did,scope)
        if spent:
            raise HTTPException(409,"Memory grant already spent; request its status")
        return receipt

    def task_status(self,did,cid,signature):
        with self.engine.tx() as c:
            scope=self._task_proof(c,did,cid,signature,status=True)
            c.execute("DELETE FROM phone_challenges WHERE id=?",(cid,))
            return self._task_receipt(c,did,scope)
