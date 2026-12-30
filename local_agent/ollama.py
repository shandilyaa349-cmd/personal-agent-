"""Opt-in loopback model draft; no model output executes an action."""
from __future__ import annotations
import os
import re
import time
import httpx
from .engine import safe_text, PLAN_SCHEMA

def configured_model() -> str | None:
    model = os.getenv("PERSONAL_AGENT_OLLAMA_MODEL","").strip()
    if not model: return None
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}",model):
        raise ValueError("Invalid local model name")
    # Explicitly reject destination syntax pretending to be a model.
    if "://" in model or "cloud" in model.casefold(): raise ValueError("Only installed local model names; cloud tags and URLs are disabled")
    return model

def draft(text: str,model: str,transport=None,*,planning: bool=False) -> str:
    text=safe_text(text)
    system_instruction=("Return only a JSON array of proposed command strings. This is a preview; no actions execute."
                        if planning else "Draft a helpful text reply only. Do not propose actions or claim execution.")
    # The caller supplies bounded, owner-authorized context. No adapter-side retrieval.
    # Fixed loopback address, never environment proxies or redirects.
    payload={
            "model":model,"prompt":system_instruction+"\nUser text:\n"+text,
            "stream":False,"options":{"num_predict":256}
        }
    if planning:
        payload["format"]=PLAN_SCHEMA
        payload["options"]["temperature"]=0.0
    with httpx.Client(timeout=15.0,trust_env=False,follow_redirects=False,transport=transport) as client:
        with client.stream("POST","http://127.0.0.1:11434/api/generate",json=payload) as response:
            response.raise_for_status()
            data=bytearray()
            deadline=time.monotonic()+15
            for chunk in response.iter_bytes():
                if time.monotonic()>deadline: raise RuntimeError("Local model response deadline exceeded")
                data.extend(chunk)
                if len(data)>131072: raise RuntimeError("Local model response too large")
    import json
    parsed=json.loads(data)
    if not isinstance(parsed,dict): raise RuntimeError("Invalid local model response")
    answer=parsed.get("response")
    if not isinstance(answer,str) or not answer.strip(): raise RuntimeError("Local model returned no draft")
    # No executing, saving or external sending of content.
    return answer.strip()[:4000]
