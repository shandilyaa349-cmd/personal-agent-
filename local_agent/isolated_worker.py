"""Parent-side exact isolated child execution, with owned-process cancellation."""
from __future__ import annotations
import base64, hashlib, json, os, secrets, subprocess, sys, threading, time
from pathlib import Path

from .isolated_worker_child import MAX_ARTIFACT,static_result

class IsolationError(RuntimeError):pass
class IsolationDeferred(IsolationError):pass

class IsolatedWorker:
    def __init__(self,engine,policy=None):
        self.policy=policy
        self.engine=engine;self.lock=threading.RLock();self.children={};self.closed=False;self.slot=threading.BoundedSemaphore(1)
    def _valid(self,rid,token):
        with self.engine.tx() as c:
            return not self.engine._stopped(c) and c.execute("SELECT 1 FROM specialist_runs WHERE id=? AND state='running' AND lease_token=? AND lease_until>?",(rid,token,time.time())).fetchone() is not None
    @staticmethod
    def _environment():
        # No bearer, connector credential, PYTHONPATH, model env or arbitrary PATH.
        return {k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','LANG','LC_ALL'}}
    def _start(self,rid,jid,token):
        with self.lock:
            if self.closed or self.children or not self._valid(rid,token):raise IsolationError('Worker lease unavailable')
            if self.policy is not None:
                resource=self.policy.snapshot()
                available=resource.get('available_bytes')
                default_allowed=type(available) is int and available>=2*1024**3 and resource.get('tier') not in ('low','unknown','critical')
                if resource.get('isolated_worker_allowed',default_allowed) is not True:
                    raise IsolationDeferred('Isolated worker temporarily deferred')
            script=Path(__file__).with_name('isolated_worker_child.py').resolve(strict=True)
            proc=subprocess.Popen([(sys._base_executable if os.name=='nt' and sys.prefix!=sys.base_prefix else sys.executable),'-I','-B',str(script)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,cwd=script.parent,env=self._environment(),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) if os.name=='nt' else 0)
            self.children[rid]=(jid,proc)
            return proc
    @staticmethod
    def _terminate(proc):
        if proc.poll() is None:
            try:proc.terminate();proc.wait(timeout=2)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=2)
            except OSError:
                if proc.poll() is None:raise
        if proc.poll() is None:raise IsolationError('Owned child exit not verified')
    def cancel(self,jid=None,close=False):
        with self.lock:
            if close:self.closed=True
            procs=[proc for owner,proc in self.children.values() if jid is None or owner==jid]
            for proc in procs:self._terminate(proc)
    def compute(self,rid,jid,token,role,payload):
        # A second queued specialist can hold its ordinary resource reservation,
        # but only one owned child exists at a time. Cancellation/expiry is
        # checked before claiming the child slot, even while waiting.
        while not self.slot.acquire(timeout=.1):
            if self.closed or not self._valid(rid,token):raise IsolationError('Worker lease revoked while queued')
        try:return self._compute(rid,jid,token,role,payload)
        finally:self.slot.release()
    def _compute(self,rid,jid,token,role,payload):
        if role=='checklist_builder':
            child_payload={'items':payload['items']};expected={'checklist':[{'number':i,'item':v,'done':False} for i,v in enumerate(payload['items'],1)]};base={**expected,'note':'Deterministic checklist; tasks not executed'}
        elif role=='artifact_verifier':
            data,name,mime=self.engine.artifact_download(payload['artifact_id'])
            if len(data)>MAX_ARTIFACT:raise IsolationError('Artifact exceeds 1 MiB isolated-worker limit')
            expected={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()};child_payload={'bytes_base64':base64.b64encode(data).decode('ascii')}
            base={'artifact_id':payload['artifact_id'],'name':name,'mime_type':mime,**expected,'note':'Generated artifact integrity independently verified; claims not verified'}
        elif role in ('software_development','testing','security'):
            child_payload={'source':payload['source']};expected=static_result(role,payload['source']);base=dict(expected)
        else:raise IsolationError('Unsupported isolated role')
        # A transient child crash may be retried once within the same lease.
        # No external or mutating side effects exist in the selected roles.
        for attempt in (1,2):
            challenge=secrets.token_hex(16);raw=json.dumps({'role':role,'payload':child_payload,'challenge':challenge},ensure_ascii=True).encode()
            proc=None
            try:
                proc=self._start(rid,jid,token)
                out,_=proc.communicate(raw,timeout=8)
                if proc.returncode!=0 or len(out)>65536:raise IsolationError('Child did not return a bounded verified receipt')
                receipt=json.loads(out)
                if receipt!={'challenge':challenge,'pid':proc.pid,'result':expected} or proc.pid==os.getpid():raise IsolationError('Independent child receipt mismatch')
                if not self._valid(rid,token):raise IsolationError('Worker lease revoked')
                return {**base,'execution_mode':'isolated_process','worker_receipt':{'pid':proc.pid,'independent_process':True,'exact_readback':True,'exit_code':proc.returncode,'attempts_this_lease':attempt,'receipt_scope':'local_child_only'}}
            except IsolationDeferred:raise
            except (OSError,subprocess.TimeoutExpired,ValueError,IsolationError):
                if attempt==2 or not self._valid(rid,token):raise IsolationError('Independent worker failed or was cancelled') from None
            finally:
                if proc is not None:
                    with self.lock:
                        self._terminate(proc)
                        if self.children.get(rid)==(jid,proc):self.children.pop(rid,None)
        raise IsolationError('Independent worker failed')

class ObjectiveIsolatedWorker(IsolatedWorker):
    """Same fixed private-pipe worker, using an approved objective stage lease."""
    def _valid(self,receipt,token):
        with self.engine.tx() as c:
            return not self.engine._stopped(c) and c.execute(
                """SELECT 1 FROM objective_steps s JOIN objective_runs r ON r.id=s.run_id
                WHERE s.receipt_id=? AND s.state='running' AND s.lease_token=? AND s.lease_until>?
                AND r.state IN ('approved','running')""",(receipt,token,time.time())).fetchone() is not None
