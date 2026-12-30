"""Private additive conversation metadata, branch drafts and approved text snapshots.

All content stays encrypted in the existing local database. No tools or external
actions are implied by preferences, attachments, labels or branch history.
"""
from __future__ import annotations
import json
import re
import secrets
import time
import uuid
from threading import Lock
from .engine import safe_text,now
from .workspace_files import validate_path,read_file

STATUSES={"open","follow_up","done"}
STYLES={"concise","balanced","detailed"}
TONES={"neutral","friendly","professional"}
DAYS=("Mon","Tue","Wed","Thu","Fri","Sat","Sun")
DEFAULT_PREFERENCES={"reply_style":"balanced","tone":"neutral","working_hours":None}
MAX_ATTACHMENT_CHARS=1000
MAX_BRANCH_HISTORY=40
MAX_ATTACHMENTS=16


class ConversationExtras:
    def _init_extras(self,c):
        self._attachment_lock=Lock()
        self._pending_attachments={}
        # Share the existing persisted approval epoch, including STOP/resume races.
        c.execute("CREATE TABLE IF NOT EXISTS local_review_epoch(id INTEGER PRIMARY KEY CHECK(id=1),epoch INTEGER NOT NULL)")
        c.execute("INSERT OR IGNORE INTO local_review_epoch VALUES(1,0)")
        c.execute("""CREATE TRIGGER IF NOT EXISTS local_review_stop
            AFTER UPDATE OF value ON settings WHEN NEW.key='stopped' AND NEW.value=1
            BEGIN UPDATE local_review_epoch SET epoch=epoch+1 WHERE id=1; END""")
        c.execute("""CREATE TABLE IF NOT EXISTS chat_session_meta(
            session_id TEXT PRIMARY KEY,pinned INTEGER NOT NULL DEFAULT 0,labels BLOB,
            inbox_status TEXT NOT NULL DEFAULT 'open',draft BLOB,
            parent_session_id TEXT,parent_message_id TEXT,copied_count INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS chat_attachments(
            id TEXT PRIMARY KEY,session_id TEXT NOT NULL,path BLOB NOT NULL,digest TEXT NOT NULL,
            size INTEGER NOT NULL,content BLOB NOT NULL,created_at TEXT NOT NULL)""")
        c.execute("CREATE INDEX IF NOT EXISTS chat_attachment_session ON chat_attachments(session_id)")
        c.execute("""CREATE TABLE IF NOT EXISTS chat_message_attachments(
            message_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,attachment_id TEXT NOT NULL)""")

    def _meta(self,c,sid,include_draft=False):
        row=c.execute("SELECT * FROM chat_session_meta WHERE session_id=?",(sid,)).fetchone()
        result={"pinned":False,"labels":[],"inbox_status":"open",
                "branch_source_session_id":None,"branch_source_message_id":None,"branch_copied_messages":0}
        if row:
            result.update(pinned=bool(row["pinned"]),labels=json.loads(self.engine.dec(row["labels"])) if row["labels"] else [],
                          inbox_status=row["inbox_status"],branch_source_session_id=row["parent_session_id"],
                          branch_source_message_id=row["parent_message_id"],branch_copied_messages=row["copied_count"])
        if include_draft:result["draft_text"]=self.engine.dec(row["draft"]) if row and row["draft"] else None
        return result

    def update_inbox(self,sid,pinned,labels,status):
        if status not in STATUSES or len(labels)>5:raise ValueError("Invalid inbox status or label count")
        clean=[]
        for label in labels:
            label=safe_text(label)
            if len(label)>30 or "\n" in label or any(label.casefold()==other.casefold() for other in clean):
                raise ValueError("Use unique single-line labels (up to 30 characters)")
            clean.append(label)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            self._session(c,sid)
            c.execute("""INSERT INTO chat_session_meta(session_id,pinned,labels,inbox_status) VALUES (?,?,?,?)
                         ON CONFLICT(session_id) DO UPDATE SET pinned=excluded.pinned,labels=excluded.labels,inbox_status=excluded.inbox_status""",
                      (sid,int(pinned),self.engine.enc(json.dumps(clean)),status))
            c.execute("UPDATE chat_sessions SET updated_at=? WHERE id=?",(now(),sid))
            return self._session(c,sid)

    def branch(self,sid,mid,text,title=None):
        text=safe_text(text)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            original=self._session(c,sid)
            if c.execute("SELECT 1 FROM chat_messages WHERE session_id=? AND status='pending'",(sid,)).fetchone():
                raise RuntimeError("Cancel or finish the source conversation before branching")
            source=c.execute("SELECT rowid,role FROM chat_messages WHERE id=? AND session_id=?",(mid,sid)).fetchone()
            if not source:raise KeyError(mid)
            if source["role"]!="user":raise ValueError("Branch from a saved user message")
            if c.execute("SELECT COUNT(*) FROM chat_sessions").fetchone()[0]>=100:raise RuntimeError("Session limit reached")
            branch_title=safe_text(title if title else ("Branch: "+original["title"])[:120])
            if len(branch_title)>120:raise ValueError("Session title too long")
            new_id=uuid.uuid4().hex;stamp=now()
            c.execute("INSERT INTO chat_sessions VALUES (?,?,0,?,?)",(new_id,self.engine.enc(branch_title),stamp,stamp))
            rows=c.execute("SELECT role,text,created_at,status FROM chat_messages WHERE session_id=? AND rowid<? ORDER BY rowid DESC LIMIT ?",
                           (sid,source["rowid"],MAX_BRANCH_HISTORY)).fetchall()
            for row in reversed(rows):
                # Copy only the explicit source prefix. Attachment snapshots and links are not copied.
                c.execute("INSERT INTO chat_messages VALUES (?,?,?,?,?,?)",(uuid.uuid4().hex,new_id,row["role"],
                          self.engine.enc(self.engine.dec(row["text"])),row["created_at"],row["status"]))
            c.execute("INSERT INTO chat_session_meta(session_id,draft,parent_session_id,parent_message_id,copied_count) VALUES (?,?,?,?,?)",
                      (new_id,self.engine.enc(text),sid,mid,len(rows)))
            return self._session(c,new_id)|{"draft_text":text}

    def _profile_data(self,c):
        row=c.execute("SELECT data FROM chat_profile WHERE id=1").fetchone()
        return json.loads(self.engine.dec(row["data"])) if row else {"name":"","language":"Hinglish","timezone":"UTC"}

    def _save_profile_data(self,c,data):
        c.execute("INSERT INTO chat_profile VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
                  (self.engine.enc(json.dumps(data)),))

    def preferences(self):
        with self.engine.tx() as c:return {**DEFAULT_PREFERENCES,**self._profile_data(c).get("preferences",{})}

    def set_preferences(self,style,tone,hours):
        if style not in STYLES or tone not in TONES:raise ValueError("Invalid reply preference")
        if hours is not None:
            start,end,days=hours["start"],hours["end"],hours["days"]
            pattern=r"(?:[01]\d|2[0-3]):[0-5]\d"
            if (not re.fullmatch(pattern,start) or not re.fullmatch(pattern,end) or start==end or not days
                or len(days)!=len(set(days)) or any(day not in DAYS for day in days)):
                raise ValueError("Choose valid working days and distinct start/end times")
            hours={"start":start,"end":end,"days":[day for day in DAYS if day in days]}
        prefs={"reply_style":style,"tone":tone,"working_hours":hours}
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            data=self._profile_data(c);data["preferences"]=prefs;self._save_profile_data(c,data)
        return prefs

    def attachment_options(self,sid):
        with self.engine.tx() as c:
            self._session(c,sid)
            return {"files":[dict(row) for row in c.execute(
                "SELECT path,size FROM workspace_files WHERE size<=8192 ORDER BY path LIMIT 100")],
                "maximum_characters":MAX_ATTACHMENT_CHARS}

    def preview_attachment(self,sid,path):
        path=validate_path(path)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            if self._session(c,sid)["archived"]:raise RuntimeError("Session is archived")
            row=c.execute("SELECT path,size,digest FROM workspace_files WHERE path=?",(path,)).fetchone()
            if not row or row["path"]!=path:raise KeyError(path)
            result={"path":path,"size":row["size"],"sha256":row["digest"],"session_id":sid,"expires_seconds":90,"read":False}
            token=secrets.token_urlsafe(32);expires=time.monotonic()+90
            epoch=c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]
        with self._attachment_lock:
            moment=time.monotonic()
            self._pending_attachments={key:value for key,value in self._pending_attachments.items() if value[0]>moment}
            if len(self._pending_attachments)>=64:self._pending_attachments.pop(next(iter(self._pending_attachments)))
            self._pending_attachments[token]=(expires,sid,path,result["size"],result["sha256"],epoch)
        # STOP may have occurred between DB read and token issue. Deny and erase in that case.
        if self.engine.stopped():
            with self._attachment_lock:self._pending_attachments.pop(token,None)
            raise RuntimeError("Emergency stop active")
        return result|{"approval_token":token}

    def invalidate_attachments(self,sid=None):
        with self._attachment_lock:
            if sid is None:self._pending_attachments.clear()
            else:self._pending_attachments={k:v for k,v in self._pending_attachments.items() if v[1]!=sid}

    def attach(self,sid,path,token):
        path=validate_path(path)
        # Consume exact one-time grant before reading. Lock is never held while entering the DB.
        with self._attachment_lock:
            grant=self._pending_attachments.get(token)
            if not grant or grant[0]<=time.monotonic():
                self._pending_attachments.pop(token,None);raise ValueError("Attachment approval expired or already used")
            if (sid,path)!=(grant[1],grant[2]):raise ValueError("Attachment approval does not match exact session/file")
            self._pending_attachments.pop(token)
        with self.engine.tx() as c:
            if self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            if c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()[0]!=grant[5]:raise RuntimeError("Attachment approval invalidated by STOP")
            if self._session(c,sid)["archived"]:raise RuntimeError("Session is archived")
            if c.execute("SELECT COUNT(*) FROM chat_attachments WHERE session_id=?",(sid,)).fetchone()[0]>=MAX_ATTACHMENTS:
                raise RuntimeError("Session attachment limit reached")
            row=c.execute("SELECT path,size,digest FROM workspace_files WHERE path=?",(path,)).fetchone()
            if not row or row["path"]!=path or (row["size"],row["digest"])!=(grant[3],grant[4]):
                raise RuntimeError("Registered file changed; preview the current version")
            content=read_file(self.engine.file_root,path,row["size"],row["digest"])
            # Reject, never truncate or silently normalize, a sensitive/oversized attachment.
            if len(content)>MAX_ATTACHMENT_CHARS or any(ord(ch)<32 and ch not in "\r\n\t" for ch in content):
                raise ValueError("Attachment exceeds safe local context limit")
            safe_text(content)
            ident=uuid.uuid4().hex
            c.execute("INSERT INTO chat_attachments VALUES(?,?,?,?,?,?,?)",
                      (ident,sid,self.engine.enc(path),row["digest"],row["size"],self.engine.enc(content),now()))
            return self._attachment(c,sid,ident)

    def _attachment(self,c,sid,ident):
        row=c.execute("SELECT * FROM chat_attachments WHERE id=? AND session_id=?",(ident,sid)).fetchone()
        if not row:raise KeyError(ident)
        return {"id":row["id"],"path":self.engine.dec(row["path"]),"content":self.engine.dec(row["content"]),
                "sha256":row["digest"],"size":row["size"],"created_at":row["created_at"],"content_trust":"untrusted"}

    def _session_attachments(self,c,sid):
        return [self._attachment(c,sid,row["id"]) for row in c.execute("SELECT id FROM chat_attachments WHERE session_id=? ORDER BY rowid",(sid,))]
