"""Aggregate-only daily local generation allowance and observed token accounting.

No prompt, response, credential, model identifier or request record is retained.
Reservations are deliberately conservative: never refund a dispatched or
uncertain provider allowance, even on failure, cancellation or missing usage.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
import threading
import time

from .resource_policy import ResourceDeferred

ROLES = ("draft", "planning", "stream", "model_analyst", "model_critic")
DEFAULT_ALLOWANCE = 65_536
MIN_ALLOWANCE = 16
MAX_ALLOWANCE = 1_000_000
_MAX_COUNTER = 2**53-1
_PREFIX = "model_daily_v1_"
_METRICS = ("reserved_output_tokens", "reservations", "completed", "failed", "cancelled",
            "resource_deferred", "budget_deferred", "reported_output_tokens", "reported_output_count",
            "reported_prompt_tokens", "reported_prompt_count", "reported_total_tokens", "reported_total_count",
            "latency_ms_total", "latency_ms_max")


class DailyGenerationDeferred(ResourceDeferred):
    """A local requested-output allowance, not a provider billing limit."""
    retry_after_seconds = 60


@dataclass(frozen=True)
class Reservation:
    day: int
    role: str
    output_ceiling: int
    started: float


def _key(role,metric):
    if role not in ROLES or metric not in _METRICS:
        raise ValueError("Unsupported local generation accounting field")
    return _PREFIX+role+"_"+metric


def _get(c,key,default=0):
    row=c.execute("SELECT value FROM settings WHERE key=?",(key,)).fetchone()
    value=default if row is None else row[0]
    if type(value) is not int or not 0<=value<=_MAX_COUNTER:
        raise ValueError("Invalid local generation accounting state")
    return value


def _set(c,key,value):
    c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",(key,value))


def _allowance(c):
    value=_get(c,_PREFIX+"allowance",DEFAULT_ALLOWANCE)
    if not MIN_ALLOWANCE<=value<=MAX_ALLOWANCE:
        raise ValueError("Invalid stored daily local generation allowance")
    return value


def _bump(c,role,metric,amount=1):
    key=_key(role,metric)
    _set(c,key,min(_MAX_COUNTER,_get(c,key)+amount))


class DailyModelUsage:
    def __init__(self,engine,*,utc_clock=lambda:datetime.now(timezone.utc),monotonic=time.monotonic):
        self.engine=engine
        self.utc_clock=utc_clock
        self.monotonic=monotonic
        self._errors=0
        self._errors_lock=threading.Lock()

    def _current_day(self,c,rotate):
        observed=self.utc_clock().date().toordinal()
        previous=_get(c,_PREFIX+"day",0)
        if previous and previous>datetime.max.toordinal():
            raise ValueError("Invalid stored local generation date")
        # A backwards wall clock must not open a fresh allowance.
        day=max(observed,previous)
        if rotate and previous<day:
            for role in ROLES:
                for metric in _METRICS:
                    c.execute("DELETE FROM settings WHERE key=?",(_key(role,metric),))
            _set(c,_PREFIX+"day",day)
        return day,previous,observed<previous

    def set_allowance(self,value):
        if type(value) is not int or not MIN_ALLOWANCE<=value<=MAX_ALLOWANCE:
            raise ValueError("Daily local generation allowance is outside supported bounds")
        with self.engine.tx() as c:
            if self.engine._stopped(c):
                raise RuntimeError("Emergency stop active")
            _set(c,_PREFIX+"allowance",value)

    def reserve(self,role,output_ceiling):
        if role not in ROLES or type(output_ceiling) is not int or not 1<=output_ceiling<=256:
            raise ValueError("Invalid local generation reservation")
        # Engine.tx uses SQLite BEGIN IMMEDIATE, including across local process
        # connections. Commit the full requested ceiling before any inference.
        denied=False
        with self.engine.tx() as c:
            if self.engine._stopped(c):
                raise RuntimeError("Emergency stop active")
            day,_,_=self._current_day(c,True)
            used=sum(_get(c,_key(name,"reserved_output_tokens")) for name in ROLES)
            if used+output_ceiling>_allowance(c):
                _bump(c,role,"budget_deferred")
                denied=True
            else:
                _bump(c,role,"reserved_output_tokens",output_ceiling)
                _bump(c,role,"reservations")
        if denied:
            raise DailyGenerationDeferred("Local daily requested-output allowance exhausted")
        return Reservation(day,role,output_ceiling,self.monotonic())

    def pressure_deferred(self,role):
        # Resource deferrals use no allowance. Failure to observe a deferral
        # must not change the resource guard's original decision.
        try:
            with self.engine.tx() as c:
                self._current_day(c,True)
                _bump(c,role,"resource_deferred")
        except (sqlite3.Error,ValueError,RuntimeError):
            self._accounting_error()

    def _accounting_error(self):
        with self._errors_lock:
            self._errors=min(_MAX_COUNTER,self._errors+1)

    def finish(self,reservation,outcome,usage):
        if outcome not in ("completed","failed","cancelled"):
            raise ValueError("Invalid local generation outcome")
        if not isinstance(reservation,Reservation):
            raise ValueError("Invalid local generation receipt")
        # Keep provider-reported counters separate. Missing, malformed and
        # over-ceiling counts are unknown, not zero. The request's conservative
        # allowance remains charged regardless of the provider's statement.
        actual={}
        if isinstance(usage,dict) and usage.get("source")=="provider_reported":
            for name,limit in (("output",reservation.output_ceiling),("prompt",1_000_000),("total",1_000_000)):
                value=usage.get(name+"_tokens")
                if type(value) is int and 0<=value<=limit:
                    actual[name]=value
            if len(actual)==3 and actual["total"]!=actual["output"]+actual["prompt"]:
                actual={}
            if "output" not in actual:
                # No validated output count: keep the entire token receipt unknown.
                actual={}
        elapsed=max(0,min(_MAX_COUNTER,int((self.monotonic()-reservation.started)*1000)))
        try:
            with self.engine.tx() as c:
                day,_,_=self._current_day(c,True)
                # A request settled after UTC rollover is not part of the new
                # day's accounting. Old-day aggregate rows have been retired.
                if day!=reservation.day:
                    return
                _bump(c,reservation.role,outcome)
                for name,value in actual.items():
                    _bump(c,reservation.role,"reported_"+name+"_tokens",value)
                    _bump(c,reservation.role,"reported_"+name+"_count")
                _bump(c,reservation.role,"latency_ms_total",elapsed)
                key=_key(reservation.role,"latency_ms_max")
                _set(c,key,max(_get(c,key),elapsed))
        except (sqlite3.Error,ValueError,RuntimeError):
            # The reservation persists. Do not mask the provider's outcome or
            # release extra allowance due to a metrics write failure.
            self._accounting_error()

    def report(self):
        with self.engine.tx() as c:
            day,previous,rollback=self._current_day(c,False)
            cap=_allowance(c)
            roles={}
            for role in ROLES:
                raw={metric:_get(c,_key(role,metric)) if previous==day else 0 for metric in _METRICS}
                settled=sum(raw[name] for name in ("completed","failed","cancelled"))
                raw["unsettled_reservations"]=max(0,raw["reservations"]-settled)
                raw["settled_without_reported_output"]=max(0,settled-raw["reported_output_count"])
                raw["mean_settled_latency_ms"]=round(raw["latency_ms_total"]/settled,2) if settled else None
                roles[role]=raw
        used=sum(row["reserved_output_tokens"] for row in roles.values())
        with self._errors_lock:
            errors=self._errors
        return {"scope":"owner local generative routes only; no embeddings, image generation, external provider or direct model-server traffic",
                "utc_day":datetime.fromordinal(day).date().isoformat(),
                "utc_clock_rollback_guard":rollback,
                "requested_output_allowance":cap,"requested_output_reserved":used,
                "requested_output_remaining":max(0,cap-used),
                "roles":roles,"accounting_write_errors_process":errors,"paid_ceiling_minor_units":0,
                "pricing_scope":"no paid model API route; local device energy is not measured",
                "counter_policy":"Full request output ceiling reserved before invocation; no refunds; only validated provider-reported actual tokens are counted separately. Current UTC day only. Owner recovery/reset may restore an older aggregate; not a tamper-proof billing quota.",
                "contains_prompt_or_response":False,"external_telemetry":False}
