"""Encrypted, bounded session history. Model output is never a tool command."""
from __future__ import annotations
import json
import uuid
import re
from .engine import safe_text, now

MAX_SESSIONS=100
MAX_MESSAGES=1000

class SessionStore:
    def __init__(self,engine):
        self.engine=engine
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS chat_sessions(id TEXT PRIMARY KEY,title BLOB NOT NULL,
                archived INTEGER NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS chat_messages(id TEXT PRIMARY KEY,session_id TEXT NOT NULL,
                role TEXT NOT NULL,text BLOB NOT NULL,created_at TEXT NOT NULL,status TEXT NOT NULL)""")
            c.execute("CREATE INDEX IF NOT EXISTS chat_messages_session ON chat_messages(session_id)")
            c.execute("CREATE TABLE IF NOT EXISTS chat_profile(id INTEGER PRIMARY KEY CHECK(id=1),data BLOB NOT NULL)")
            c.execute("UPDATE chat_messages SET status='interrupted' WHERE status='pending'")
    def _session(self,c,sid):
        row=c.execute("SELECT * FROM chat_sessions WHERE id=?",(sid,)).fetchone()
        if not row: raise KeyError(sid)
        d=dict(row);d["title"]=self.engine.dec(d["title"]);d["archived"]=bool(d["archived"])
        return d
    def _message(self,row):
        d=dict(row);d["text"]=self.engine.dec(d["text"]);d.pop("session_id",None);return d
    def create(self,title="New conversation"):
        title=safe_text(title)
        if len(title)>120:raise ValueError("Session title too long")
        with self.engine.tx() as c:
            if c.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0]>=MAX_SESSIONS:
                raise RuntimeError("Session limit reached; delete a session first")
            sid=uuid.uuid4().hex
            c.execute("INSERT INTO chat_sessions VALUES (?,?,0,?,?)",(sid,self.engine.enc(title),now(),now()))
            return self._session(c,sid)
    def list(self,q="",include_archived=False):
        q=q.strip().casefold()
        if len(q)>200:raise ValueError("Search query too long")
        with self.engine.tx() as c:
            result=[]
            for row in c.execute("SELECT id FROM chat_sessions ORDER BY updated_at DESC,rowid DESC").fetchall():
                s=self._session(c,row["id"])
                if s["archived"] and not include_archived:continue
                if q and q not in s["title"].casefold():
                    if not any(q in self.engine.dec(m["text"]).casefold() for m in c.execute("SELECT text FROM chat_messages WHERE session_id=?",(s["id"],))):
                        continue
                result.append(s)
            return {"sessions":result}
    def get(self,sid):
        with self.engine.tx() as c:
            s=self._session(c,sid)
            s["messages"]=[self._message(r) for r in c.execute("SELECT * FROM chat_messages WHERE session_id=? ORDER BY rowid",(sid,))]
            return s
    def rename(self,sid,title):
        title=safe_text(title)
        if len(title)>120:raise ValueError("Session title too long")
        with self.engine.tx() as c:
            self._session(c,sid)
            c.execute("UPDATE chat_sessions SET title=?,updated_at=? WHERE id=?",(self.engine.enc(title),now(),sid))
            return self._session(c,sid)
    def archive(self,sid,archived):
        with self.engine.tx() as c:
            self._session(c,sid)
            c.execute("UPDATE chat_sessions SET archived=?,updated_at=? WHERE id=?",(int(archived),now(),sid))
            return self._session(c,sid)
    def delete(self,sid):
        with self.engine.tx() as c:
            self._session(c,sid)
            c.execute("DELETE FROM chat_messages WHERE session_id=?",(sid,))
            c.execute("DELETE FROM chat_sessions WHERE id=?",(sid,))
            return {"deleted":True}
    def profile(self):
        with self.engine.tx() as c:
            r=c.execute("SELECT data FROM chat_profile WHERE id=1").fetchone()
            return json.loads(self.engine.dec(r["data"])) if r else {"name":"", "language":"Hinglish","timezone":"UTC"}
    def set_profile(self,name,language,timezone):
        name=safe_text(name) if name.strip() else ""
        if len(name)>80 or language not in ("English","Hindi","Hinglish"):raise ValueError("Invalid profile values")
        if not re.fullmatch(r"(?:UTC|[A-Za-z_+-]{1,40}(?:/[A-Za-z0-9_+-]{1,40}){1,3})",timezone):
            raise ValueError("Use UTC or an IANA timezone identifier")
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try: ZoneInfo(timezone)
        except ZoneInfoNotFoundError:
            # No tzdata on some portable Windows installations; preference only.
            if timezone not in ("UTC","Asia/Kolkata"):raise ValueError("Timezone unavailable on this system; use UTC")
        data={"name":name,"language":language,"timezone":timezone}
        with self.engine.tx() as c:
            c.execute("INSERT INTO chat_profile VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(self.engine.enc(json.dumps(data)),))
        return data
    def begin(self,sid,text):
        text=safe_text(text)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            s=self._session(c,sid)
            if s["archived"]:raise RuntimeError("Session is archived")
            if c.execute("SELECT 1 FROM chat_messages WHERE session_id=? AND status='pending'",(sid,)).fetchone():
                raise RuntimeError("Conversation already has an active request")
            if c.execute("SELECT COUNT(*) FROM chat_messages WHERE session_id=?",(sid,)).fetchone()[0]>=MAX_MESSAGES-1:
                raise RuntimeError("Message limit reached")
            rows=c.execute("SELECT role,text FROM chat_messages WHERE session_id=? ORDER BY rowid DESC LIMIT 8",(sid,)).fetchall()
            # Context scoped to this session; never include workspace, tools, profile or other memories.
            pieces=[];remaining=1850-len(text)
            for r in rows:
                line=r["role"]+": "+self.engine.dec(r["text"])
                if len(line)+1>remaining:break
                pieces.insert(0,line);remaining-=len(line)+1
            prompt=("Earlier conversation (context only):\n"+"\n".join(pieces)+"\nCurrent user: "+text) if pieces else text
            profile=c.execute("SELECT data FROM chat_profile WHERE id=1").fetchone()
            language=json.loads(self.engine.dec(profile["data"]))["language"] if profile else "Hinglish"
            preference="Preferred reply language: "+language+".\n"
            if len(preference)+len(prompt)<=2000:prompt=preference+prompt
            mid=uuid.uuid4().hex
            c.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?)",(mid,sid,"user",self.engine.enc(text),now(),"pending"))
            c.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?",(now(),sid))
            return mid,prompt
    def cancel(self,sid):
        with self.engine.tx() as c:
            self._session(c,sid)
            n=c.execute("UPDATE chat_messages SET status='cancelled' WHERE session_id=? AND status='pending'",(sid,)).rowcount
            return {"cancelled":bool(n)}
    def cancel_all(self):
        with self.engine.tx() as c:
            c.execute("UPDATE chat_messages SET status='interrupted' WHERE status='pending'")
    def active(self,sid,mid):
        with self.engine.tx() as c:
            row=c.execute("SELECT m.status,s.archived FROM chat_messages m JOIN chat_sessions s ON s.id=m.session_id WHERE m.id=? AND m.session_id=?",(mid,sid)).fetchone()
            return bool(row and row['status']=='pending' and not row['archived'] and not self.engine._stopped(c))
    def finish(self,sid,mid,reply,status):
        with self.engine.tx() as c:
            s=self._session(c,sid)
            row=c.execute("SELECT * FROM chat_messages WHERE id=? AND session_id=?",(mid,sid)).fetchone()
            if not row:raise KeyError(mid)
            if row["status"]!="pending":
                reply=None;status=row["status"]
            elif self.engine._stopped(c) or s["archived"]:
                reply=None;status="interrupted"
            if reply is not None:
                try:reply=safe_text(reply[:2000])
                except ValueError:reply=None;status="invalid_response"
            c.execute("UPDATE chat_messages SET status=? WHERE id=?",(status,mid))
            user=self._message(c.execute("SELECT * FROM chat_messages WHERE id=?",(mid,)).fetchone())
            assistant=None
            if reply is not None:
                aid=uuid.uuid4().hex
                c.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?)",(aid,sid,"assistant",self.engine.enc(reply),now(),"completed"))
                assistant=self._message(c.execute("SELECT * FROM chat_messages WHERE id=?",(aid,)).fetchone())
            c.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?",(now(),sid))
            return {"session_id":sid,"user":user,"assistant":assistant,"model_status":status}
