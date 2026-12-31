"""Phone-origin background drafts: durable queue, scope-bound authorization and no tools."""
import hashlib,json,re,time,uuid
import threading
from fastapi import HTTPException
from .engine import now,safe_text

SUBMIT=re.compile(r"chat\.submit:[0-9a-f]{32}\Z")
PROGRESS=re.compile(r"chat_progress\.read:[0-9a-f]{32}\Z")
MAX_JOBS=500
MAX_AGE=900
TERMINAL={"completed","model_unavailable","resource_deferred","cancelled","interrupted","invalid_response","resource_unavailable"}

def text_digest(text):
    try:
        if type(text) is not str or not 1<=len(text)<=500 or safe_text(text)!=text or any(not ch.isprintable() for ch in text):
            raise ValueError()
    except ValueError:raise HTTPException(400,"Use a non-sensitive single-line phone message of up to 500 characters") from None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

class MobileChatJobs:
    def __init__(self,store):
        self.store=store;self.engine=store.engine;self.sessions=store.sessions
        self.lock=threading.Lock()
        with self.engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS phone_chat_jobs(
                device_id TEXT NOT NULL,request_id TEXT NOT NULL,session_id TEXT NOT NULL,
                message_id TEXT UNIQUE NOT NULL,digest TEXT NOT NULL,prompt BLOB,
                state TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,
                next_try REAL NOT NULL, PRIMARY KEY(device_id,request_id))""")
            # The bridge rotates its TLS identity at restart. Do not continue work
            # under a revoked grant; preserve the interrupted user turn only.
            c.execute("""UPDATE chat_messages SET status='interrupted' WHERE id IN
                (SELECT message_id FROM phone_chat_jobs WHERE state IN ('queued','running')) AND status='pending'""")
            c.execute("UPDATE phone_chat_jobs SET state='interrupted',prompt=NULL,updated_at=? WHERE state IN ('queued','running')",(time.time(),))
    def record(self,c,did,rid,sid,text,digest):
        old=c.execute("SELECT * FROM phone_chat_jobs WHERE device_id=? AND request_id=?",(did,rid)).fetchone()
        if old:
            if old["session_id"]!=sid or old["digest"]!=digest:raise HTTPException(409,"Phone request ID already bound to a different message")
            return self.receipt(old)
        if c.execute("SELECT COUNT(*) FROM phone_chat_jobs").fetchone()[0]>=MAX_JOBS:raise HTTPException(409,"Phone chat history limit reached")
        try:mid,prompt=self.sessions._begin(c,sid,text,phone=True)
        except KeyError:raise HTTPException(404,"Scoped session unavailable") from None
        except (ValueError,RuntimeError):raise HTTPException(409,"Session unavailable or another message is active") from None
        now_t=time.time()
        c.execute("INSERT INTO phone_chat_jobs VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (did,rid,sid,mid,digest,self.engine.enc(prompt),"queued",now_t,now_t,now_t))
        self.engine._event(c,"phone_chat_queued","Approved private phone background message queued")
        return self.receipt(c.execute("SELECT * FROM phone_chat_jobs WHERE device_id=? AND request_id=?",(did,rid)).fetchone())
    def receipt(self,row):
        return {k:row[k] for k in ("request_id","session_id","message_id","state","created_at","updated_at")}
    def progress(self,c,sid):
        if not c.execute("SELECT 1 FROM chat_sessions WHERE id=?",(sid,)).fetchone():return None
        rows=c.execute("SELECT * FROM phone_chat_jobs WHERE session_id=? ORDER BY created_at DESC LIMIT 20",(sid,)).fetchall()
        return {"id":sid,"jobs":[self.receipt(row) for row in reversed(rows)],"job_limit":20}
    def _valid(self,c,row):
        device=c.execute("SELECT scopes FROM phone_devices WHERE id=? AND revoked=0 AND certificate_sha256=?",(row["device_id"],self.store.pin)).fetchone()
        if device is None or self.engine._stopped(c):return False
        grants=json.loads(device["scopes"])
        sid=row["session_id"]
        if not all(k+sid in grants for k in ("chat.submit:","session.read:","chat_progress.read:")):return False
        turn=c.execute("SELECT m.status,s.archived FROM chat_messages m JOIN chat_sessions s ON s.id=m.session_id WHERE m.id=? AND m.session_id=?",(row["message_id"],sid)).fetchone()
        return bool(turn and turn["status"]=="pending" and not turn["archived"])
    def active(self,row):
        with self.engine.tx() as c:
            current=c.execute("SELECT * FROM phone_chat_jobs WHERE device_id=? AND request_id=?",(row["device_id"],row["request_id"])).fetchone()
            return bool(current and current["state"]=="running" and self._valid(c,current))
    def _terminal(self,c,row,state,answer=None):
        if not self._valid(c,row):state="interrupted";answer=None
        try:
            result=self.sessions._finish(c,row["session_id"],row["message_id"],answer,state)
            state=result["model_status"]
        except KeyError:state="resource_unavailable"
        c.execute("UPDATE phone_chat_jobs SET state=?,prompt=NULL,updated_at=? WHERE device_id=? AND request_id=?",
                  (state,time.time(),row["device_id"],row["request_id"]))
        self.engine._event(c,"phone_chat_terminal","Private phone background message finished: "+state)
    def stop(self):
        with self.engine.tx() as c:
            for row in c.execute("SELECT * FROM phone_chat_jobs WHERE state IN ('queued','running')").fetchall():
                self._terminal(c,row,"interrupted")
    def tick(self,choose_model):
        if not self.lock.acquire(False):return
        try:
            self._tick(choose_model)
        finally:self.lock.release()
    def _tick(self,choose_model):
        from .resource_policy import ResourceDeferred
        from .model_budget import budget_scope
        import httpx
        with self.engine.tx() as c:
            for row in c.execute("SELECT * FROM phone_chat_jobs WHERE state='queued' ORDER BY created_at LIMIT 20").fetchall():
                if not self._valid(c,row):self._terminal(c,row,"interrupted")
                elif time.time()-row["created_at"]>MAX_AGE:self._terminal(c,row,"resource_deferred")
            row=c.execute("SELECT * FROM phone_chat_jobs WHERE state='queued' AND next_try<=? ORDER BY created_at LIMIT 1",(time.time(),)).fetchone()
            if row is None:return
            c.execute("UPDATE phone_chat_jobs SET state='running',updated_at=? WHERE device_id=? AND request_id=?",(time.time(),row["device_id"],row["request_id"]))
            row=dict(row);prompt=self.engine.dec(row["prompt"])
        answer=None;state="model_unavailable"
        try:
            choice=choose_model("draft")
            if choice and self.active(row):
                _,model,draft=choice
                values=self.sessions.policy.model_limits() if self.sessions.policy else {"max_output_tokens":256,"max_seconds":45,"max_context_chars":2000}
                with budget_scope(values,cancelled=lambda:not self.active(row)):
                    answer=draft(prompt,model)
                state="completed" if isinstance(answer,str) and answer.strip() else "invalid_response"
                if state!="completed":answer=None
        except ResourceDeferred as error:
            retry_after=getattr(error,"retry_after_seconds",3)
            with self.engine.tx() as c:
                if self._valid(c,row):
                    c.execute("UPDATE phone_chat_jobs SET state='queued',next_try=?,updated_at=? WHERE device_id=? AND request_id=? AND state='running'",(time.time()+retry_after,time.time(),row["device_id"],row["request_id"]))
                else:self._terminal(c,row,"interrupted")
            return
        except (ValueError,RuntimeError,TypeError,OSError,httpx.HTTPError,TimeoutError):pass
        with self.engine.tx() as c:
            current=c.execute("SELECT * FROM phone_chat_jobs WHERE device_id=? AND request_id=? AND state='running'",(row["device_id"],row["request_id"])).fetchone()
            if current:self._terminal(c,current,state,answer)
