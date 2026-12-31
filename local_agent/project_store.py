"""Owner-authenticated project scope; no cross-project memory or automatic actions."""
import hashlib
import hmac
import json
import re
import uuid
from .engine import safe_text, now
from . import project_template_history as history

ALLOWED_TEMPLATES={'note','document','email_draft','reminder'}
class ProjectStore:
    def __init__(self,engine):
        self.engine=engine
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,title BLOB NOT NULL,description BLOB NOT NULL,created_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS project_sessions(project_id TEXT NOT NULL,session_id TEXT PRIMARY KEY,linked_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS project_memories(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,text BLOB NOT NULL,source TEXT NOT NULL,session_id TEXT,message_id TEXT,created_at TEXT NOT NULL,UNIQUE(project_id,message_id))''')
            c.execute('''CREATE TABLE IF NOT EXISTS project_templates(id TEXT PRIMARY KEY,project_id TEXT NOT NULL,title BLOB NOT NULL,steps BLOB NOT NULL,revision INTEGER NOT NULL,enabled INTEGER NOT NULL,updated_at TEXT NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS project_template_runs(task_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,template_id TEXT NOT NULL,revision INTEGER NOT NULL,created_at TEXT NOT NULL)''')
            history.initialize(c,engine)
    def _project(self,c,pid):
        row=c.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
        if not row:raise KeyError(pid)
        d=dict(row);d['title']=self.engine.dec(d['title']);d['description']=self.engine.dec(d['description'])
        d['memory_count']=c.execute('SELECT COUNT(*) FROM project_memories WHERE project_id=?',(pid,)).fetchone()[0]
        d['sessions']=[r['session_id'] for r in c.execute('SELECT ps.session_id FROM project_sessions ps JOIN chat_sessions cs ON ps.session_id=cs.id WHERE ps.project_id=? ORDER BY ps.rowid',(pid,))]
        d['templates']=[self._template(r) for r in c.execute('SELECT * FROM project_templates WHERE project_id=? ORDER BY rowid DESC',(pid,))]
        return d
    def create(self,title,description=''):
        title=safe_text(title);description=safe_text(description) if description.strip() else ''
        if len(title)>120 or len(description)>1000:raise ValueError('Project text too long')
        with self.engine.tx() as c:
            if c.execute('SELECT COUNT(*) FROM projects').fetchone()[0]>=50:raise RuntimeError('Project limit reached')
            pid=uuid.uuid4().hex;c.execute('INSERT INTO projects VALUES(?,?,?,?)',(pid,self.engine.enc(title),self.engine.enc(description),now()));return self._project(c,pid)
    def list(self):
        with self.engine.tx() as c:return {'projects':[self._project(c,r['id']) for r in c.execute('SELECT id FROM projects ORDER BY rowid DESC')]}
    def get(self,pid):
        with self.engine.tx() as c:return self._project(c,pid)
    def link_session(self,pid,sid):
        with self.engine.tx() as c:
            self._project(c,pid)
            if not c.execute('SELECT 1 FROM chat_sessions WHERE id=?',(sid,)).fetchone():raise KeyError(sid)
            old=c.execute('SELECT project_id FROM project_sessions WHERE session_id=?',(sid,)).fetchone()
            if old and old['project_id']!=pid:raise RuntimeError('Session already belongs to another project')
            c.execute('INSERT OR IGNORE INTO project_sessions VALUES(?,?,?)',(pid,sid,now()))
            return {'linked':True,'session_id':sid}
    def _memory(self,row):
        d=dict(row);d['text']=self.engine.dec(d['text']);return d
    def add_memory(self,pid,text,source,sid,mid):
        with self.engine.tx() as c:
            self._project(c,pid)
            if source=='session':
                if not sid or not mid or not c.execute('SELECT 1 FROM project_sessions WHERE project_id=? AND session_id=?',(pid,sid)).fetchone():raise ValueError('Source session is not linked to this project')
                msg=c.execute('SELECT text FROM chat_messages WHERE id=? AND session_id=?',(mid,sid)).fetchone()
                if not msg:raise KeyError(mid)
                exact=self.engine.dec(msg['text'])
                if text is not None and text!=exact:raise ValueError('Source text must match the linked message exactly')
                text=exact
                old=c.execute('SELECT * FROM project_memories WHERE project_id=? AND message_id=?',(pid,mid)).fetchone()
                if old:return self._memory(old)
            elif source=='manual':
                if sid is not None or mid is not None or text is None:raise ValueError('Manual memory needs text and no session identifiers')
            else:raise ValueError('Unknown memory source')
            text=safe_text(text)
            if c.execute('SELECT COUNT(*) FROM project_memories WHERE project_id=?',(pid,)).fetchone()[0]>=200:raise RuntimeError('Project memory limit reached')
            ident=uuid.uuid4().hex;c.execute('INSERT INTO project_memories VALUES(?,?,?,?,?,?,?)',(ident,pid,self.engine.enc(text),source,sid,mid,now()))
            return self._memory(c.execute('SELECT * FROM project_memories WHERE id=?',(ident,)).fetchone())
    def memory(self,pid,q=''):
        q=q.strip().casefold()
        if len(q)>200:raise ValueError('Search too long')
        with self.engine.tx() as c:
            self._project(c,pid)
            rows=[self._memory(r) for r in c.execute('SELECT * FROM project_memories WHERE project_id=? ORDER BY rowid DESC',(pid,))]
            return {'memory':[r for r in rows if not q or q in r['text'].casefold()]}
    def delete_memory(self,pid,mid):
        with self.engine.tx() as c:
            self._project(c,pid)
            if not c.execute('DELETE FROM project_memories WHERE project_id=? AND id=?',(pid,mid)).rowcount:raise KeyError(mid)
            return {'deleted':True}
    def _prepare(self,steps):
        prepared=self.engine.validate_workflow(steps)
        if any(p[1] not in ALLOWED_TEMPLATES for p in prepared):raise ValueError('Project templates accept generated notes, documents, email drafts and reminders only')
        return prepared
    def _template(self,row):
        d=dict(row);d['title']=self.engine.dec(d['title']);d['steps']=[{'text':s} for s in json.loads(self.engine.dec(d['steps']))];d['enabled']=bool(d['enabled']);return d
    def _find_template(self,c,pid,tid):
        row=c.execute('SELECT * FROM project_templates WHERE project_id=? AND id=?',(pid,tid)).fetchone()
        if not row:raise KeyError(tid)
        return row
    def templates(self,pid):
        with self.engine.tx() as c:return {'templates':self._project(c,pid)['templates']}
    def create_template(self,pid,title,steps):
        title=safe_text(title)
        if len(title)>120:raise ValueError('Template title too long')
        prepared=self._prepare(steps)
        with self.engine.tx() as c:
            self._project(c,pid)
            if c.execute('SELECT COUNT(*) FROM project_templates WHERE project_id=?',(pid,)).fetchone()[0]>=50:raise RuntimeError('Template cap reached')
            tid=uuid.uuid4().hex;c.execute('INSERT INTO project_templates VALUES(?,?,?,?,1,1,?)',(tid,pid,self.engine.enc(title),self.engine.enc(json.dumps([p[0] for p in prepared])),now()))
            row=self._find_template(c,pid,tid);history.save(c,self.engine,row,"created");return self._template(row)
    def revise(self,pid,tid,revision,title,steps):
        title=safe_text(title)
        if len(title)>120:raise ValueError('Template title too long')
        prepared=self._prepare(steps)
        with self.engine.tx() as c:
            row=self._find_template(c,pid,tid)
            history.assert_current(c,self.engine,row)
            if row['revision']!=revision or not row['enabled']:raise RuntimeError('Template revision changed or disabled')
            c.execute('UPDATE project_templates SET title=?,steps=?,revision=revision+1,updated_at=? WHERE project_id=? AND id=?',(self.engine.enc(title),self.engine.enc(json.dumps([p[0] for p in prepared])),now(),pid,tid))
            updated=self._find_template(c,pid,tid);history.save(c,self.engine,updated,"revised");return self._template(updated)
    def disable(self,pid,tid,revision):
        with self.engine.tx() as c:
            row=self._find_template(c,pid,tid)
            history.assert_current(c,self.engine,row)
            if row['revision']!=revision or not row['enabled']:raise RuntimeError('Template revision changed or disabled')
            c.execute('UPDATE project_templates SET enabled=0,revision=revision+1,updated_at=? WHERE project_id=? AND id=?',(now(),pid,tid))
            updated=self._find_template(c,pid,tid);history.save(c,self.engine,updated,"disabled");return self._template(updated)
    def template_history(self,pid,tid):
        with self.engine.tx() as c:return history.listing(c,self.engine,self._find_template(c,pid,tid))
    def run(self,pid,tid,revision,idem):
        if idem is not None and not re.fullmatch('[A-Za-z0-9_-]{1,100}',idem):raise ValueError('Invalid idempotency key')
        with self.engine.tx() as c:
            row=self._find_template(c,pid,tid)
            history.assert_current(c,self.engine,row)
            if row['revision']!=revision or not row['enabled']:raise RuntimeError('Template revision changed or disabled')
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            texts=json.loads(self.engine.dec(row['steps']));prepared=self._prepare(texts)
            digest=hmac.new(self.engine.key_material,json.dumps([pid,tid,revision,texts],ensure_ascii=False).encode(),hashlib.sha256).hexdigest()
            prior=self.engine._check_idem(c,idem,digest)
            if prior:return prior
            if c.execute('SELECT COUNT(*) FROM project_template_runs WHERE project_id=?',(pid,)).fetchone()[0]>=200:raise RuntimeError('Project run limit reached')
            task=self.engine._insert_workflow(c,prepared,idem,digest,label='Project workflow revision '+str(revision))
            c.execute('INSERT INTO project_template_runs VALUES(?,?,?,?,?)',(task,pid,tid,revision,now()))
            self.engine._event(c,'task_created','Project workflow awaiting approval')
            return self.engine._task(c.execute('SELECT * FROM tasks WHERE id=?',(task,)).fetchone(),c)
    def notifications(self,pid):
        with self.engine.tx() as c:
            self._project(c,pid)
            rows=[]
            for r in c.execute('SELECT p.task_id,p.template_id,p.revision,p.created_at,t.status,t.result FROM project_template_runs p JOIN tasks t ON p.task_id=t.id WHERE p.project_id=? ORDER BY p.rowid DESC',(pid,)):
                d=dict(r);d['result']=self.engine.dec(d['result']) if d['result'] else None;rows.append(d)
            return {'notifications':rows}
from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

class ProjectInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    description:str=Field(default='',max_length=1000)
class LinkInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    session_id:str=Field(min_length=1,max_length=32)
class MemoryInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    text:str|None=Field(default=None,max_length=2000)
    source:str=Field(default='manual',max_length=20)
    session_id:str|None=Field(default=None,max_length=32)
    message_id:str|None=Field(default=None,max_length=32)
class ProjectStep(BaseModel):
    model_config=ConfigDict(extra='forbid')
    text:str=Field(min_length=1,max_length=2000)
class TemplateInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    steps:list[ProjectStep]=Field(min_length=1,max_length=8)
class RevisionInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_revision:int=Field(ge=1)
class ReviseInput(TemplateInput,RevisionInput):pass
class RunInput(RevisionInput):
    idempotency_key:str|None=Field(default=None,max_length=100)

def install_projects(app,engine,auth,call):
    store=ProjectStore(engine)
    from .project_board import install_project_board
    install_project_board(app,engine,auth)
    guard=[Depends(auth)]
    @app.get('/api/projects',dependencies=guard)
    def projects():return call(store.list)
    @app.post('/api/projects',dependencies=guard)
    def create_project(req:ProjectInput):return call(store.create,req.title,req.description)
    @app.get('/api/projects/{pid}',dependencies=guard)
    def get_project(pid:str):return call(store.get,pid)
    @app.post('/api/projects/{pid}/sessions',dependencies=guard)
    def link(pid:str,req:LinkInput):return call(store.link_session,pid,req.session_id)
    @app.get('/api/projects/{pid}/memory',dependencies=guard)
    def memories(pid:str,q:str=''):return call(store.memory,pid,q)
    @app.post('/api/projects/{pid}/memory',dependencies=guard)
    def add_memory(pid:str,req:MemoryInput):return call(store.add_memory,pid,req.text,req.source,req.session_id,req.message_id)
    @app.delete('/api/projects/{pid}/memory/{mid}',dependencies=guard)
    def delete(pid:str,mid:str,confirm:bool=False):
        if not confirm:raise HTTPException(409,'Explicit deletion confirmation required')
        return call(store.delete_memory,pid,mid)
    @app.get('/api/projects/{pid}/templates',dependencies=guard)
    def templates(pid:str):return call(store.templates,pid)
    @app.post('/api/projects/{pid}/templates',dependencies=guard)
    def template(pid:str,req:TemplateInput):return call(store.create_template,pid,req.title,[s.text for s in req.steps])
    @app.post('/api/projects/{pid}/templates/{tid}/revise',dependencies=guard)
    def revise(pid:str,tid:str,req:ReviseInput):return call(store.revise,pid,tid,req.expected_revision,req.title,[s.text for s in req.steps])
    @app.post('/api/projects/{pid}/templates/{tid}/disable',dependencies=guard)
    def disable(pid:str,tid:str,req:RevisionInput):return call(store.disable,pid,tid,req.expected_revision)
    @app.get('/api/projects/{pid}/templates/{tid}/versions',dependencies=guard)
    def versions(pid:str,tid:str):return call(store.template_history,pid,tid)
    @app.post('/api/projects/{pid}/templates/{tid}/run',dependencies=guard)
    def run(pid:str,tid:str,req:RunInput):return call(store.run,pid,tid,req.expected_revision,req.idempotency_key)
    @app.get('/api/projects/{pid}/notifications',dependencies=guard)
    def notifications(pid:str):return call(store.notifications,pid)
