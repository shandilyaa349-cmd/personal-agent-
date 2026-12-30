"""Measured local resource admission; no model spawning, cloud fallback or OS quota claims."""
from __future__ import annotations
import threading,time,uuid
from datetime import datetime,timezone

MIB=1024*1024
MODEL_MIN_BYTES=512*MIB
BALANCED_MIN_BYTES=2048*MIB
class ResourceDeferred(RuntimeError):pass

class ResourcePolicy:
    def __init__(self,sample=None,clock=time.monotonic):
        self._sample=sample;self._clock=clock;self._lock=threading.Lock();self._last=None;self._sample_monotonic=-1.;self._workers=set();self._models=set()
    def _snapshot_locked(self):
        current=self._clock()
        if self._last is None or current-self._sample_monotonic>=1:
            try:
                if self._sample is None:
                    from .resource_report import system_memory
                    memory=system_memory()
                else:memory=self._sample()
                available=memory.get('available_bytes')
                if type(available) is not int or available<0:available=None
                source=str(memory.get('source','unavailable'))[:120]
            except Exception:available=None;source='unavailable'
            tier='unknown' if available is None else 'critical' if available<MODEL_MIN_BYTES else 'low' if available<BALANCED_MIN_BYTES else 'balanced'
            self._last={'available_bytes':available,'source':source,'sampled_at_utc':datetime.now(timezone.utc).isoformat(),'tier':tier,'worker_limit':2 if tier=='balanced' else 1,'context_limit':2000 if tier=='balanced' else 1200,'model_allowed':available is not None and available>=MODEL_MIN_BYTES}
            self._sample_monotonic=current
        result=dict(self._last);result['worker_active']=len(self._workers);result['model_active']=len(self._models)
        if not result['model_allowed']:reason='memory_unknown' if result['available_bytes'] is None else 'critical_memory'
        elif self._models:reason='model_busy'
        elif len(self._workers)>=result['worker_limit']:reason='worker_pressure'
        else:reason='available'
        result['model_admission_reason']=reason
        return result
    def snapshot(self):
        with self._lock:return self._snapshot_locked()
    def context_budget(self):return self.snapshot()['context_limit']
    def try_worker(self):
        with self._lock:
            snapshot=self._snapshot_locked()
            if len(self._workers)+len(self._models)>=snapshot['worker_limit']:return None
            token=uuid.uuid4().hex;self._workers.add(token);return token
    def try_model(self):
        with self._lock:
            snap=self._snapshot_locked();reason=snap['model_admission_reason']
            if reason!='available':raise ResourceDeferred('Local model temporarily deferred: '+reason)
            token=uuid.uuid4().hex;self._models.add(token);return token
    def release(self,token):
        with self._lock:self._workers.discard(token);self._models.discard(token)
