"""Opt-in loopback model draft; no model output executes an action."""
from __future__ import annotations
import os
import re
from .engine import safe_text, PLAN_SCHEMA
from .model_boundary import instruction,reject_tool_output
from .model_budget import effective_budget,read_response,reject_excess_tokens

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
    system_instruction=instruction(planning)
    budget=effective_budget("ollama",prompt=text)
    # The caller supplies bounded, owner-authorized context. No adapter-side retrieval.
    # Fixed loopback address, never environment proxies or redirects.
    payload={
            "model":model,"system":system_instruction,"prompt":text,
            "stream":False,"options":{"num_predict":budget.tokens}
        }
    if planning:
        payload["format"]=PLAN_SCHEMA
        payload["options"]["temperature"]=0.0
    data=read_response("http://127.0.0.1:11434/api/generate",payload,{},budget,transport)
    import json
    parsed=json.loads(data)
    if not isinstance(parsed,dict): raise RuntimeError("Invalid local model response")
    reject_tool_output(parsed)
    reject_excess_tokens(parsed,"ollama",budget)
    answer=parsed.get("response")
    if not isinstance(answer,str) or not answer.strip(): raise RuntimeError("Local model returned no draft")
    # No executing, saving or external sending of content.
    return answer.strip()[:4000]
