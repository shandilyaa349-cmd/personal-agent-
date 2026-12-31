"""Bounded owner-approved local DAG execution. Model suggestions never dispatch tools."""
from __future__ import annotations
import hashlib
import hmac
import json
import re
import threading
import time
import uuid
from .engine import safe_text
from .workspace_files import create_file,read_file

MAX_ATTEMPTS=2
TERMINAL={'completed','failed','cancelled'}

def validate_steps(steps):
    if not isinstance(steps,list) or not 1<=len(steps)<=8:raise ValueError('Plan needs one to eight steps')
    normalized=[];ids=set()
    for item in steps:
        if not isinstance(item,dict) or set(item)!={'id','tool','args','depends_on'}:raise ValueError('Invalid typed step')
        step_id,tool,args,deps=(item[k] for k in ('id','tool','args','depends_on'))
        if not isinstance(step_id,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,31}',step_id) or step_id in ids:raise ValueError('Invalid or duplicate step ID')
        ids.add(step_id)
        if not isinstance(deps,list) or len(deps)>7 or not all(isinstance(v,str) for v in deps) or len(set(deps))!=len(deps) or step_id in deps:raise ValueError('Invalid dependencies')
        if not isinstance(args,dict):raise ValueError('Invalid tool arguments')
        if tool=='create_note' and set(args)=={'text'} and isinstance(args['text'],str):
            args={'text':safe_text(args['text'])}
        elif tool=='checklist_builder' and set(args)=={'items'} and isinstance(args['items'],list) and 1<=len(args['items'])<=20 and all(isinstance(v,str) for v in args['items']):
            items=[safe_text(v) for v in args['items']]
            if sum(map(len,items))>4000:raise ValueError('Checklist too long')
            args={'items':items}
        elif tool=='artifact_verifier' and set(args)=={'artifact_id'} and isinstance(args['artifact_id'],str) and re.fullmatch('[a-f0-9]{32}',args['artifact_id']):
            args={'artifact_id':args['artifact_id']}
        else:raise ValueError('Unsupported tool or arguments')
        normalized.append({'id':step_id,'tool':tool,'args':args,'depends_on':deps})
    if any(dep not in ids for step in normalized for dep in step['depends_on']):raise ValueError('Unknown dependency')
    done=set()
    while len(done)<len(ids):
        more={s['id'] for s in normalized if set(s['depends_on'])<=done}
        if more<=done:raise ValueError('Dependency cycle')
        done|=more
    return normalized

def commands_to_steps(commands):
    if not isinstance(commands,list) or not 1<=len(commands)<=8:raise ValueError('Invalid command proposal')
    steps=[]
    for i,command in enumerate(commands):
        if not isinstance(command,str):raise ValueError('Invalid command proposal')
        if command.lower().startswith('note:'):
            tool='create_note';args={'text':command[5:].strip()}
        elif command.lower().startswith('checklist:'):
            tool='checklist_builder';args={'items':[v.strip() for v in command[10:].split('|')]}
        else:raise ValueError('Unsupported model proposal')
        steps.append({'id':f'step_{i+1}','tool':tool,'args':args,'depends_on':[f'step_{i}'] if i else []})
    return validate_steps(steps)

class AutonomousRuns:
    def __init__(self,engine,policy=None):
        self.engine=engine;self.policy=policy;self.tick_lock=threading.Lock()
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS autonomous_runs(id TEXT PRIMARY KEY,title BLOB NOT NULL,plan_hash TEXT NOT NULL,state TEXT NOT NULL,created_at REAL NOT NULL,updated_at REAL NOT NULL,idem TEXT UNIQUE)''')
            c.execute('''CREATE TABLE IF NOT EXISTS autonomous_steps(run_id TEXT NOT NULL,step_id TEXT NOT NULL,ordinal INTEGER NOT NULL,receipt_id TEXT UNIQUE NOT NULL,tool TEXT NOT NULL,args BLOB NOT NULL,deps BLOB NOT NULL,state TEXT NOT NULL,attempts INTEGER NOT NULL,next_try REAL NOT NULL,lease_until REAL,lease_token TEXT,result BLOB,PRIMARY KEY(run_id,step_id))''')
    def _row(self,c,rid):
        row=c.execute('SELECT * FROM autonomous_runs WHERE id=?',(rid,)).fetchone()
        if not row:raise KeyError(rid)
        return row
    def _view(self,c,row):
        d={k:row[k] for k in ('id','plan_hash','state','created_at','updated_at')};d['status']=d['state'];d['title']=self.engine.dec(row['title']);d['steps']=[]
        for step in c.execute('SELECT * FROM autonomous_steps WHERE run_id=? ORDER BY ordinal',(row['id'],)):
            d['steps'].append({'id':step['step_id'],'tool':step['tool'],'args':json.loads(self.engine.dec(step['args'])),'depends_on':json.loads(self.engine.dec(step['deps'])),'state':step['state'],'attempts':step['attempts'],'result':json.loads(self.engine.dec(step['result'])) if step['result'] else None})
        return d
    def create(self,title,steps,idem=None):
        title=safe_text(title)
        if len(title)>120:raise ValueError('Plan title too long')
        steps=validate_steps(steps)
        if idem is not None and not re.fullmatch('[A-Za-z0-9_-]{1,100}',idem):raise ValueError('Invalid idempotency key')
        digest=hmac.new(self.engine.key_material,json.dumps([title,steps],sort_keys=True,ensure_ascii=False).encode(),hashlib.sha256).hexdigest()
        with self.engine.tx() as c:
            if idem is not None:
                old=c.execute('SELECT * FROM autonomous_runs WHERE idem=?',(idem,)).fetchone()
                if old:
                    if old['plan_hash']!=digest:raise ValueError('Idempotency conflict')
                    return self._view(c,old)
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if c.execute('SELECT COUNT(*) FROM autonomous_runs').fetchone()[0]>=100:raise RuntimeError('Execution run limit reached')
            rid=uuid.uuid4().hex;now=time.time()
            c.execute('INSERT INTO autonomous_runs VALUES(?,?,?,?,?,?,?)',(rid,self.engine.enc(title),digest,'awaiting_approval',now,now,idem))
            for i,s in enumerate(steps):
                c.execute('INSERT INTO autonomous_steps VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(rid,s['id'],i,uuid.uuid4().hex,s['tool'],self.engine.enc(json.dumps(s['args'])),self.engine.enc(json.dumps(s['depends_on'])),'waiting',0,now,None,None,None))
            return self._view(c,self._row(c,rid))
    def list(self):
        with self.engine.tx() as c:return {'runs':[self._view(c,row) for row in c.execute('SELECT * FROM autonomous_runs ORDER BY rowid DESC')]}
    def get(self,rid):
        with self.engine.tx() as c:return self._view(c,self._row(c,rid))
    def metrics(self):
        with self.engine.tx() as c:
            return {'run_states':{r['state']:r['n'] for r in c.execute('SELECT state,COUNT(*) n FROM autonomous_runs GROUP BY state')},'step_states':{r['state']:r['n'] for r in c.execute('SELECT state,COUNT(*) n FROM autonomous_steps GROUP BY state')},'total_attempts':c.execute('SELECT COALESCE(SUM(attempts),0) FROM autonomous_steps').fetchone()[0]}
    def approve(self,rid,digest):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if not hmac.compare_digest(row['plan_hash'],digest):raise ValueError('Approval does not match exact plan')
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if row['state']=='awaiting_approval':c.execute("UPDATE autonomous_runs SET state='approved',updated_at=? WHERE id=?",(time.time(),rid))
            elif row['state']=='cancelled':raise RuntimeError('Execution cancelled')
            return self._view(c,self._row(c,rid))
    def _cancel(self,c,rid):
        c.execute("UPDATE autonomous_runs SET state='cancelled',updated_at=? WHERE id=? AND state NOT IN ('completed','failed','cancelled')",(time.time(),rid))
        c.execute("UPDATE autonomous_steps SET state='cancelled',lease_token=NULL,lease_until=NULL WHERE run_id=? AND state NOT IN ('completed','failed','cancelled')",(rid,))
    def cancel(self,rid):
        with self.engine.tx() as c:self._row(c,rid);self._cancel(c,rid);return self._view(c,self._row(c,rid))
    def pause(self,rid):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if row['state'] not in ('approved','running'):raise RuntimeError('Only approved or running execution can be paused')
            # The executor holds engine.lock through each local effect and receipt.
            # A claim not yet executed can be invalidated; retain its attempt count.
            c.execute("UPDATE autonomous_steps SET state='retry',lease_until=NULL,lease_token=NULL,next_try=? WHERE run_id=? AND state='running'",(time.time(),rid))
            c.execute("UPDATE autonomous_runs SET state='paused',updated_at=? WHERE id=?",(time.time(),rid))
            return self._view(c,self._row(c,rid))
    def resume(self,rid):
        with self.engine.tx() as c:
            row=self._row(c,rid)
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if row['state']!='paused':raise RuntimeError('Only paused execution can resume')
            c.execute("UPDATE autonomous_runs SET state='approved',updated_at=? WHERE id=?",(time.time(),rid))
            return self._view(c,self._row(c,rid))
    def stop(self):
        with self.engine.tx() as c:
            for row in c.execute("SELECT id FROM autonomous_runs WHERE state NOT IN ('completed','failed','cancelled')").fetchall():self._cancel(c,row['id'])
    def _refresh(self,c,rid):
        states=[r['state'] for r in c.execute('SELECT state FROM autonomous_steps WHERE run_id=?',(rid,))]
        if states and all(s=='completed' for s in states):state='completed'
        elif any(s=='failed' for s in states):
            state='failed';c.execute("UPDATE autonomous_steps SET state='cancelled',lease_until=NULL,lease_token=NULL WHERE run_id=? AND state IN ('waiting','retry')",(rid,))
        else:state='running'
        c.execute("UPDATE autonomous_runs SET state=?,updated_at=? WHERE id=? AND state IN ('approved','running')",(state,time.time(),rid))
    def _claim(self):
        with self.engine.tx() as c:
            if self.engine._stopped(c):return None
            now=time.time()
            for run in c.execute("SELECT id FROM autonomous_runs WHERE state IN ('approved','running') ORDER BY rowid").fetchall():
                rid=run['id'];rows=c.execute('SELECT * FROM autonomous_steps WHERE run_id=? ORDER BY ordinal',(rid,)).fetchall();states={r['step_id']:r['state'] for r in rows}
                for r in rows:
                    if r['state']=='running' and r['lease_until']>now:continue
                    if r['state'] not in ('waiting','retry','running') or r['next_try']>now:continue
                    if not all(states[d]=='completed' for d in json.loads(self.engine.dec(r['deps']))):continue
                    if r['attempts']>=MAX_ATTEMPTS:
                        c.execute("UPDATE autonomous_steps SET state='failed',lease_until=NULL,lease_token=NULL,result=? WHERE run_id=? AND step_id=?",(self.engine.enc(json.dumps({'error':'Retry budget exhausted; no completion claimed'})),rid,r['step_id']));self._refresh(c,rid);break
                    token=uuid.uuid4().hex
                    c.execute("UPDATE autonomous_steps SET state='running',attempts=attempts+1,lease_until=?,lease_token=? WHERE run_id=? AND step_id=?",(now+30,token,rid,r['step_id']))
                    c.execute("UPDATE autonomous_runs SET state='running',updated_at=? WHERE id=?",(now,rid))
                    return rid,r['step_id'],token,r['receipt_id'],r['tool'],json.loads(self.engine.dec(r['args']))
            return None
    def _compute(self,tool,args,receipt):
        if tool=='checklist_builder':return {'checklist':[{'number':n,'item':v,'done':False} for n,v in enumerate(args['items'],1)],'note':'Checklist was built; items not executed'}
        if tool=='artifact_verifier':
            data,name,mime=self.engine.artifact_download(args['artifact_id'])
            return {'artifact_id':args['artifact_id'],'name':name,'mime_type':mime,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'note':'Integrity verified, contents not independently fact checked'}
        if tool=='create_note':
            text=args['text'];data=text.encode();relative=receipt+'.txt';digest=hashlib.sha256(data).hexdigest()
            try:create_file(self.engine.workspace,relative,text)
            except FileExistsError:pass # crash recovery: exact generated path, never overwrite
            if read_file(self.engine.workspace,relative,len(data),digest)!=text:raise RuntimeError('Note verification failed')
            return {'path':'notes/'+relative,'bytes':len(data),'sha256':digest,'note':'Exact local file readback verified'}
        raise ValueError('Unsupported tool')
    def _perform(self,rid,sid,token,receipt,tool,args):
        # Lock local note write + receipt commit together vs STOP/cancel; no long external call.
        with self.engine.lock:
            with self.engine.tx() as c:
                step=c.execute('SELECT * FROM autonomous_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()
                if not step or step['state']!='running' or step['lease_token']!=token:return
                if self.engine._stopped(c):self._cancel(c,rid);return
            try:result=self._compute(tool,args,receipt);state='completed'
            except Exception:result={'error':'Local tool did not produce a verified result'};state='failed'
            with self.engine.tx() as c:
                step=c.execute('SELECT * FROM autonomous_steps WHERE run_id=? AND step_id=?',(rid,sid)).fetchone()
                if not step or step['state']!='running' or step['lease_token']!=token:return
                if state=='failed' and tool in ('artifact_verifier','checklist_builder') and step['attempts']<MAX_ATTEMPTS:state='retry'
                c.execute('UPDATE autonomous_steps SET state=?,next_try=?,lease_until=NULL,lease_token=NULL,result=? WHERE run_id=? AND step_id=?',(state,time.time()+1,self.engine.enc(json.dumps(result)),rid,sid))
                self._refresh(c,rid)
    def tick(self):
        if not self.tick_lock.acquire(blocking=False):return
        token=None
        try:
            token=self.policy.try_worker() if self.policy is not None else "legacy"
            if token is None:return
            claim=self._claim()
            if claim:self._perform(*claim)
        finally:
            if self.policy is not None and token:self.policy.release(token)
            self.tick_lock.release()
from fastapi import Depends, HTTPException
from pydantic import BaseModel,ConfigDict,Field
import httpx
from .resource_policy import ResourceDeferred
class PlanRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    text:str=Field(min_length=1,max_length=1500)
class StepInput(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id:str=Field(min_length=1,max_length=32)
    tool:str=Field(min_length=1,max_length=32)
    args:dict
    depends_on:list[str]=Field(default_factory=list,max_length=7)
class RunRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    title:str=Field(min_length=1,max_length=120)
    steps:list[StepInput]=Field(min_length=1,max_length=8)
    idempotency_key:str|None=Field(default=None,max_length=100)
class ApprovalRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    plan_hash:str=Field(pattern='^[a-f0-9]{64}$')

def install_autonomous(app,store,auth,call,choose_model):
    guard=[Depends(auth)]
    @app.post('/api/autonomous/plan',dependencies=guard)
    def plan(req:PlanRequest):
        if store.engine.stopped():raise HTTPException(409,'Emergency stop active')
        text=call(safe_text,req.text);source='deterministic'
        try:
            if text.lower().startswith('workflow:'):steps=commands_to_steps([v.strip() for v in text[9:].split(';')])
            elif text.lower().startswith(('note:','checklist:')):steps=commands_to_steps([text])
            else:raise ValueError('Natural language needs local model')
        except ValueError:
            if text.lower().startswith(('workflow:','note:','checklist:')):raise HTTPException(400,'Invalid explicit plan')
            try:
                choice=choose_model("planning")
                if not choice:raise HTTPException(503,'Use explicit local commands or configure a local model')
                provider,model,draft=choice
                answer=draft('Return a JSON array of local commands. Allowed: note: TEXT; checklist: ITEM|ITEM. Example: ["note: Prepare report","checklist: Read|Review"]. No external action. Request: '+text,model,planning=True)
                steps=commands_to_steps(json.loads(answer));source=provider
            except ResourceDeferred as error:raise HTTPException(503,str(error))
            except (ValueError,RuntimeError,httpx.HTTPError):raise HTTPException(422,'Local model did not produce a valid supported plan')
        if store.engine.stopped():raise HTTPException(409,'Emergency stop active')
        return {'steps':steps,'source':source,'executed':False}
    @app.get('/api/autonomous/metrics',dependencies=guard)
    def metrics():return call(store.metrics)
    @app.get('/api/autonomous/runs',dependencies=guard)
    def list_runs():return call(store.list)
    @app.post('/api/autonomous/runs',dependencies=guard)
    def create(req:RunRequest):return call(store.create,req.title,[s.model_dump() for s in req.steps],req.idempotency_key)
    @app.get('/api/autonomous/runs/{rid}',dependencies=guard)
    def get(rid:str):return call(store.get,rid)
    @app.post('/api/autonomous/runs/{rid}/approve',dependencies=guard)
    def approve(rid:str,req:ApprovalRequest):return call(store.approve,rid,req.plan_hash)
    @app.post('/api/autonomous/runs/{rid}/pause',dependencies=guard)
    def pause(rid:str):return call(store.pause,rid)
    @app.post('/api/autonomous/runs/{rid}/resume',dependencies=guard)
    def resume(rid:str):return call(store.resume,rid)
    @app.post('/api/autonomous/runs/{rid}/cancel',dependencies=guard)
    def cancel(rid:str):return call(store.cancel,rid)
