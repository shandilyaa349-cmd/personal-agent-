"""Measured local resource admission; no model spawning, cloud fallback or OS quota claims."""
from __future__ import annotations
import os,threading,time,uuid
from datetime import datetime,timezone
from .model_budget import DEFAULTS,validate_limits

MIB=1024*1024
MODEL_MIN_BYTES=512*MIB
BALANCED_MIN_BYTES=2048*MIB
class ResourceDeferred(RuntimeError):pass

def validate_profile(profile):
    if profile not in ('balanced','full_power'):raise ValueError('Invalid resource profile')
    return profile

def owner_profile(engine):
    # Durable owner setting overrides stale inherited launcher configuration.
    with engine.tx() as c:
        row=c.execute("SELECT value FROM settings WHERE key='resource_full_power'").fetchone()
        if row is not None:return 'full_power' if type(row[0]) is int and row[0]==1 else 'balanced'
        profile=validate_profile(os.getenv('PERSONAL_AGENT_RESOURCE_PROFILE','balanced'))
        c.execute("INSERT INTO settings VALUES ('resource_full_power',?)",(int(profile=='full_power'),))
        return profile

def save_owner_profile(engine,policy,profile):
    profile=validate_profile(profile)
    # The app serializes profile updates; commit durable preference before changing admissions.
    with engine.tx() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES ('resource_full_power',?)",(int(profile=='full_power'),))
    return policy.set_profile(profile)

class ResourcePolicy:
    def __init__(self,sample=None,clock=time.monotonic,*,profile=None,model_limits=None):
        self._profile=validate_profile(profile if profile is not None else os.getenv("PERSONAL_AGENT_RESOURCE_PROFILE","balanced"))
        self._model_limits=validate_limits(model_limits or DEFAULTS)
        self._sample=sample;self._clock=clock;self._lock=threading.Lock();self._last=None;self._sample_monotonic=-1.;self._workers=set();self._models=set()
    def set_profile(self,profile):
        profile=validate_profile(profile)
        with self._lock:
            self._profile=profile;self._last=None
            return self._snapshot_locked()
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
            full_low=self._profile=='full_power' and tier=='low'
            self._last={'available_bytes':available,'source':source,'sampled_at_utc':datetime.now(timezone.utc).isoformat(),'tier':tier,'profile':self._profile,'worker_limit':2 if tier=='balanced' or full_low else 1,'context_limit':2000 if tier=='balanced' else 1200,'model_allowed':tier in ('low','balanced'),'isolated_worker_allowed':tier=='balanced' or full_low,'exclusive_model':tier!='balanced'}
            self._sample_monotonic=current
        result=dict(self._last);result['worker_active']=len(self._workers);result['model_active']=len(self._models)
        if not result['model_allowed']:reason='memory_unknown' if result['available_bytes'] is None else 'critical_memory'
        elif self._models:reason='model_busy'
        elif len(self._workers)>=result['worker_limit'] or (result['exclusive_model'] and self._workers):reason='worker_pressure'
        else:reason='available'
        result['model_admission_reason']=reason
        result['model_limits']=dict(self._model_limits)
        result['context_limit']=min(result['context_limit'],self._model_limits['max_context_chars'])
        return result
    def snapshot(self):
        with self._lock:return self._snapshot_locked()
    def model_limits(self):
        with self._lock:return dict(self._model_limits)
    def set_model_limits(self,values):
        values=validate_limits(values)
        with self._lock:self._model_limits=values
    def context_budget(self):return self.snapshot()['context_limit']
    def try_worker(self):
        with self._lock:
            snapshot=self._snapshot_locked()
            if (snapshot['exclusive_model'] and self._models) or len(self._workers)+len(self._models)>=snapshot['worker_limit']:return None
            token=uuid.uuid4().hex;self._workers.add(token);return token
    def try_model(self):
        with self._lock:
            snap=self._snapshot_locked();reason=snap['model_admission_reason']
            if reason!='available':raise ResourceDeferred('Local model temporarily deferred: '+reason)
            token=uuid.uuid4().hex;self._models.add(token);return token
    def release(self,token):
        with self._lock:self._workers.discard(token);self._models.discard(token)
