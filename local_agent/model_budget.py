"""Owner-confirmed bounded per-request model limits (not process/financial quotas)."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import asyncio
import time
import httpx

DEFAULTS = {"max_output_tokens": 256, "max_seconds": 45, "max_context_chars": 2000}
MINIMUMS = {"max_output_tokens": 16, "max_seconds": 1, "max_context_chars": 256}
_current = ContextVar("model_budget", default=None)
_usage = ContextVar("model_usage", default=None)

def validate_limits(values):
    if set(values) != set(DEFAULTS):
        raise ValueError("All three model limits are required")
    for key, value in values.items():
        if type(value) is not int or not MINIMUMS[key] <= value <= DEFAULTS[key]:
            raise ValueError("Model limits must stay within application bounds")
    return dict(values)

def owner_limits(engine):
    with engine.tx() as c:
        values = dict(DEFAULTS)
        for key in values:
            row = c.execute("SELECT value FROM settings WHERE key=?", ("model_budget_" + key,)).fetchone()
            if row is not None:
                values[key] = row[0]
        return validate_limits(values)

def save_owner_limits(engine, policy, values):
    values = validate_limits(values)
    with engine.tx() as c:
        if engine._stopped(c):
            raise RuntimeError("Emergency stop active")
        for key, value in values.items():
            c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", ("model_budget_" + key, value))
    policy.set_model_limits(values)
    return values

@dataclass(frozen=True)
class Budget:
    tokens: int
    seconds: int
    context_chars: int
    cancelled: object = None

    def check(self, deadline):
        if self.cancelled is not None and self.cancelled():
            raise RuntimeError("Model request cancelled")
        if time.monotonic() >= deadline:
            raise RuntimeError("Local model response deadline exceeded")

@contextmanager
def budget_scope(values, cancelled=None):
    values = validate_limits(values)
    previous = _current.get()
    if previous is not None:
        parent, prior_cancelled = previous
        values = {key:min(value,parent[key]) for key,value in values.items()}
        current_cancelled = cancelled
        cancelled = lambda: bool((prior_cancelled and prior_cancelled()) or (current_cancelled and current_cancelled()))
    mark = _current.set((values, cancelled))
    try:
        yield
    finally:
        _current.reset(mark)

def effective_budget(provider, *, streaming=False, prompt=None):
    values, cancelled = _current.get() or (DEFAULTS, None)
    tokens = min(values["max_output_tokens"], 128 if streaming or provider == "llama.cpp" else 256)
    seconds = min(values["max_seconds"], 15 if provider == "ollama" and not streaming else 45)
    chars = values["max_context_chars"]
    if prompt is not None and len(prompt) > chars:
        raise ValueError("Model prompt exceeds the owner context limit; shorten the request or reference")
    return Budget(tokens, seconds, chars, cancelled)

async def _read_response(url, payload, headers, budget, deadline):
    async with httpx.AsyncClient(timeout=httpx.Timeout(budget.seconds, connect=min(3, budget.seconds)),
                                 trust_env=False, follow_redirects=False) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                budget.check(deadline)
                data.extend(chunk)
                if len(data) > 131072:
                    raise RuntimeError("Local model response too large")
            return bytes(data)

async def bounded_await(awaitable, budget, deadline):
    task = asyncio.ensure_future(awaitable)
    try:
        while True:
            budget.check(deadline)
            done, _ = await asyncio.wait({task}, timeout=max(0, min(.1, deadline-time.monotonic())))
            if done:
                budget.check(deadline)
                return task.result()
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

async def _supervised_read(url, payload, headers, budget, deadline):
    return await bounded_await(_read_response(url, payload, headers, budget, deadline),budget,deadline)

def read_response(url, payload, headers, budget, transport=None):
    deadline = time.monotonic() + budget.seconds
    budget.check(deadline)
    # Production uses asynchronous I/O under an absolute deadline, so even a trickle
    # response cannot extend the request. Explicit synchronous injected test transport
    # retains its existing contract without affecting the real network path.
    if transport is None:
        return asyncio.run(_supervised_read(url, payload, headers, budget, deadline))
    with httpx.Client(timeout=httpx.Timeout(budget.seconds, connect=min(3,budget.seconds)),
                      trust_env=False, follow_redirects=False, transport=transport) as client:
        with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            data = bytearray()
            for chunk in response.iter_bytes():
                budget.check(deadline)
                data.extend(chunk)
                if len(data) > 131072:
                    raise RuntimeError("Local model response too large")
            budget.check(deadline)
            return bytes(data)

@contextmanager
def usage_scope():
    existing = _usage.get()
    if existing is not None:
        yield existing
        return
    receipt={"source":"not_reported","prompt_tokens":None,"output_tokens":None,"total_tokens":None}
    mark=_usage.set(receipt)
    try:yield receipt
    finally:_usage.reset(mark)

def reject_excess_tokens(packet, provider, budget):
    """Reject an explicitly over-budget response, independently of request options."""
    usage = packet.get("usage")
    count = packet.get("eval_count") if provider == "ollama" else usage.get("completion_tokens") if isinstance(usage, dict) else None
    if count is not None and (type(count) is not int or not 0 <= count <= budget.tokens):
        raise RuntimeError("Local model reported an invalid or excessive output token count")
    prompt_count=packet.get("prompt_eval_count") if provider=="ollama" else usage.get("prompt_tokens") if isinstance(usage,dict) else None
    total=usage.get("total_tokens") if provider=="llama.cpp" and isinstance(usage,dict) else None
    for value in (prompt_count,total):
        if value is not None and (type(value) is not int or not 0<=value<=1000000):
            raise RuntimeError("Invalid provider token accounting")
    if total is not None and prompt_count is not None and count is not None and total!=prompt_count+count:
        raise RuntimeError("Inconsistent provider token accounting")
    receipt=_usage.get()
    if receipt is not None and count is not None:
        receipt.update(source="provider_reported",prompt_tokens=prompt_count,output_tokens=count,total_tokens=total if total is not None else prompt_count+count if prompt_count is not None else None)

def embedding_usage(provider, packets):
    """Only sum counts when every embedding batch supplies a valid count."""
    counts=[]
    for packet in packets:
        usage=packet.get("usage")
        count=packet.get("prompt_eval_count") if provider=="ollama" else usage.get("prompt_tokens") if isinstance(usage,dict) else None
        total=usage.get("total_tokens") if isinstance(usage,dict) else None
        if count is not None and (type(count) is not int or not 0<=count<=1000000):raise RuntimeError("Invalid embedding token count")
        if provider!="ollama" and total is not None and (type(total) is not int or not 0<=total<=1000000 or count is not None and total!=count):raise RuntimeError("Invalid embedding total tokens")
        counts.append(count)
    count=sum(counts) if counts and all(value is not None for value in counts) else None
    return {"source":"provider_reported" if count is not None else "not_reported","input_tokens":count,"batches":len(counts)}
