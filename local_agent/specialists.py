"""Durable, bounded deterministic local specialist jobs. No network or tool execution."""
from __future__ import annotations
import concurrent.futures
import hashlib
import hmac
import json
import re
import threading
import time
import uuid
from .engine import safe_text

class Specialists:
    def __init__(self,engine,policy=None):
        self.engine=engine;self.pool=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='local-specialist')
        self.lock=threading.Lock();self.futures=set();self.closed=False
        self.policy=policy
        from .isolated_worker import IsolatedWorker
        self.isolated_worker=IsolatedWorker(engine,policy)
        with engine.tx() as c:
            c.execute('''CREATE TABLE IF NOT EXISTS specialist_jobs(id TEXT PRIMARY KEY,role TEXT NOT NULL,payload BLOB NOT NULL,
                enabled INTEGER NOT NULL,next_due REAL NOT NULL,interval_seconds INTEGER,max_runs INTEGER NOT NULL,
                idem TEXT UNIQUE,digest TEXT NOT NULL,created_at REAL NOT NULL)''')
            c.execute('''CREATE TABLE IF NOT EXISTS specialist_runs(id TEXT PRIMARY KEY,job_id TEXT NOT NULL,occurrence INTEGER NOT NULL,
                state TEXT NOT NULL,scheduled_at REAL NOT NULL,lease_until REAL,lease_token TEXT,result BLOB,finished_at REAL,
                UNIQUE(job_id,occurrence))''')
    def create(self,role,items,artifact_id,delay_seconds,interval_seconds,max_runs,idem,execution_mode="in_process"):
        if execution_mode not in ("in_process","isolated_process"):raise ValueError("Invalid specialist execution mode")
        if role=='checklist_builder':
            if artifact_id is not None or not isinstance(items,list) or not 1<=len(items)<=20:raise ValueError('Checklist needs 1â€“20 explicit items')
            payload={'items':[safe_text(item) for item in items]}
            if sum(map(len,payload['items']))>4000:raise ValueError('Checklist content too long')
        elif role=='artifact_verifier':
            if items is not None or not artifact_id or not re.fullmatch('[a-f0-9]{32}',artifact_id):raise ValueError('Provide exact generated artifact ID')
            payload={'artifact_id':artifact_id}
        else:raise ValueError('Unknown specialist role')
        # Preserve existing request hashes for the default mode.
        if execution_mode=='isolated_process':payload['execution_mode']=execution_mode
        if not 0<=delay_seconds<=86400 or not 1<=max_runs<=10:raise ValueError('Schedule bounds exceeded')
        if interval_seconds is None and max_runs!=1:raise ValueError('One-off job has exactly one run')
        if interval_seconds is not None and not 60<=interval_seconds<=86400:raise ValueError('Repeat interval must be 60â€“86400 seconds')
        if idem is not None and not re.fullmatch('[A-Za-z0-9_-]{1,100}',idem):raise ValueError('Invalid idempotency key')
        digest=hmac.new(self.engine.key_material,json.dumps([role,payload,delay_seconds,interval_seconds,max_runs],sort_keys=True).encode(),hashlib.sha256).hexdigest()
        with self.engine.tx() as c:
            if idem is not None:
                row=c.execute('SELECT * FROM specialist_jobs WHERE idem=?',(idem,)).fetchone()
                if row:
                    if row['digest']!=digest:raise ValueError('Idempotency conflict')
                    return self._job(c,row)
            if self.engine._stopped(c):raise RuntimeError('Emergency stop active')
            if c.execute('SELECT COUNT(*) FROM specialist_jobs').fetchone()[0]>=100:raise RuntimeError('Specialist job cap reached')
            jid=uuid.uuid4().hex;now=time.time()
            c.execute('INSERT INTO specialist_jobs VALUES(?,?,?,?,?,?,?,?,?,?)',(jid,role,self.engine.enc(json.dumps(payload)),1,now+delay_seconds,interval_seconds,max_runs,idem,digest,now))
            return self._job(c,c.execute('SELECT * FROM specialist_jobs WHERE id=?',(jid,)).fetchone())
    def _job(self,c,row):
        d={k:row[k] for k in ('id','role','enabled','next_due','interval_seconds','max_runs','created_at')};d['enabled']=bool(d['enabled']);d['payload']=json.loads(self.engine.dec(row['payload']))
        d['runs']=[]
        for run in c.execute('SELECT * FROM specialist_runs WHERE job_id=? ORDER BY occurrence',(row['id'],)):
            item={k:run[k] for k in ('id','occurrence','state','scheduled_at','finished_at')};item['lease_expired']=run['state']=='running' and (run['lease_until'] is None or run['lease_until']<=time.time());item['result']=json.loads(self.engine.dec(run['result'])) if run['result'] else None;d['runs'].append(item)
        return d
    def list(self):
        with self.engine.tx() as c:return {'jobs':[self._job(c,row) for row in c.execute('SELECT * FROM specialist_jobs ORDER BY rowid DESC')]}
    def get(self,jid):
        with self.engine.tx() as c:
            row=c.execute('SELECT * FROM specialist_jobs WHERE id=?',(jid,)).fetchone()
            if not row:raise KeyError(jid)
            return self._job(c,row)
    def cancel(self,jid):
        with self.engine.tx() as c:
            if not c.execute('UPDATE specialist_jobs SET enabled=0 WHERE id=?',(jid,)).rowcount:raise KeyError(jid)
            c.execute("UPDATE specialist_runs SET state='cancelled',lease_token=NULL,lease_until=NULL,finished_at=? WHERE job_id=? AND state='running'",(time.time(),jid))
        self.isolated_worker.cancel(jid)
        return {'cancelled':True}
    def stop_running(self):
        with self.engine.tx() as c:
            # STOP invalidates leases; resumed schedules won't duplicate an interrupted occurrence.
            rows=c.execute("SELECT job_id,occurrence FROM specialist_runs WHERE state='running'").fetchall()
            c.execute("UPDATE specialist_runs SET state='cancelled',lease_token=NULL,lease_until=NULL,finished_at=? WHERE state='running'",(time.time(),))
            for row in rows:self._advance(c,row['job_id'],row['occurrence'])
        self.isolated_worker.cancel()
    def _advance(self,c,jid,occurrence):
        job=c.execute('SELECT * FROM specialist_jobs WHERE id=?',(jid,)).fetchone()
        if not job or not job['enabled']:return
        if occurrence>=job['max_runs'] or job['interval_seconds'] is None:c.execute('UPDATE specialist_jobs SET enabled=0 WHERE id=?',(jid,))
        else:c.execute('UPDATE specialist_jobs SET next_due=? WHERE id=?',(time.time()+job['interval_seconds'],jid))
    def _claim(self):
        with self.engine.tx() as c:
            if self.engine._stopped(c):return None
            now=time.time()
            allow_isolated=True
            if self.policy is not None:
                resource=self.policy.snapshot()
                available=resource.get('available_bytes')
                default_allowed=type(available) is int and available>=2*1024**3 and resource.get('tier') not in ('low','unknown','critical')
                allow_isolated=resource.get('isolated_worker_allowed',default_allowed) is True
            def eligible(row):
                return allow_isolated or json.loads(self.engine.dec(row['payload'])).get('execution_mode')!='isolated_process'
            rows=c.execute("SELECT r.*,j.role,j.payload FROM specialist_runs r JOIN specialist_jobs j ON j.id=r.job_id WHERE j.enabled=1 AND r.state='running' AND r.lease_until<=? ORDER BY r.scheduled_at LIMIT 100",(now,)).fetchall()
            row=next((r for r in rows if eligible(r)),None)
            token=uuid.uuid4().hex
            if row:
                c.execute('UPDATE specialist_runs SET lease_until=?,lease_token=? WHERE id=?',(now+30,token,row['id']))
                return row['id'],row['job_id'],row['occurrence'],token,row['role'],json.loads(self.engine.dec(row['payload']))
            jobs=c.execute("SELECT * FROM specialist_jobs j WHERE enabled=1 AND next_due<=? AND NOT EXISTS(SELECT 1 FROM specialist_runs r WHERE r.job_id=j.id AND state='running') ORDER BY next_due,rowid LIMIT 100",(now,)).fetchall()
            job=next((r for r in jobs if eligible(r)),None)
            if not job:return None
            n=c.execute('SELECT COUNT(*) FROM specialist_runs WHERE job_id=?',(job['id'],)).fetchone()[0]+1
            if n>job['max_runs']:
                c.execute('UPDATE specialist_jobs SET enabled=0 WHERE id=?',(job['id'],));return None
            rid=uuid.uuid4().hex
            c.execute('INSERT INTO specialist_runs VALUES(?,?,?,?,?,?,?,?,?)',(rid,job['id'],n,'running',job['next_due'],now+30,token,None,None))
            return rid,job['id'],n,token,job['role'],json.loads(self.engine.dec(job['payload']))
    def _compute(self,role,payload):
        if role=='checklist_builder':return {'checklist':[{'number':i,'item':v,'done':False} for i,v in enumerate(payload['items'],1)],'note':'Deterministic checklist; tasks not executed'}
        if role=='artifact_verifier':
            data,name,mime=self.engine.artifact_download(payload['artifact_id'])
            return {'artifact_id':payload['artifact_id'],'name':name,'mime_type':mime,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),'note':'Generated artifact integrity verified; claims inside were not verified'}
        raise ValueError('Unsupported local specialist')
    def _perform(self,rid,jid,occurrence,token,role,payload):
        from .isolated_worker import IsolationDeferred
        try:
            result=self.isolated_worker.compute(rid,jid,token,role,payload) if payload.get('execution_mode')=='isolated_process' else self._compute(role,payload)
            state='completed'
        except IsolationDeferred:
            # Keep the same idempotent occurrence; leave no success receipt or active lease.
            with self.engine.tx() as c:
                c.execute("UPDATE specialist_runs SET lease_until=?,lease_token=NULL WHERE id=? AND state='running' AND lease_token=?",(time.time(),rid,token))
            return
        except Exception:result={'error':'Specialist could not verify or build the local result'};state='failed'
        with self.engine.tx() as c:
            if self.engine._stopped(c):state='cancelled';result=None
            sql="UPDATE specialist_runs SET state=?,result=?,finished_at=?,lease_until=NULL,lease_token=NULL WHERE id=? AND state='running' AND lease_token=?"
            values=(state,self.engine.enc(json.dumps(result)) if result is not None else None,time.time(),rid,token)
            if payload.get('execution_mode')=='isolated_process':sql+=" AND lease_until>?";values+=(time.time(),)
            changed=c.execute(sql,values).rowcount
            if changed:self._advance(c,jid,occurrence)
    def _reserved_perform(self,token,*claim):
        try:self._perform(*claim)
        finally:
            if self.policy is not None:self.policy.release(token)
    def tick(self):
        with self.lock:
            if self.closed:return
            self.futures={f for f in self.futures if not f.done()}
            while len(self.futures)<2:
                token=self.policy.try_worker() if self.policy is not None else "legacy"
                if token is None:break
                try:
                    claim=self._claim()
                    if claim is None:
                        if self.policy is not None:self.policy.release(token)
                        break
                    future=self.pool.submit(self._reserved_perform,token,*claim)
                    if self.policy is not None:future.add_done_callback(lambda f,t=token:self.policy.release(t) if f.cancelled() else None)
                    self.futures.add(future)
                except BaseException:
                    if self.policy is not None:self.policy.release(token)
                    raise
    def close(self):
        with self.lock:self.closed=True
        self.isolated_worker.cancel(close=True)
        self.pool.shutdown(wait=False,cancel_futures=True)
