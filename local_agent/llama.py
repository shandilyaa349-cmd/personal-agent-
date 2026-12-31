"""Optional local llama.cpp draft endpoint. Never dispatch model output as tools."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

import httpx

from .engine import safe_text, PLAN_SCHEMA
from .model_boundary import instruction,reject_secret,reject_tool_output

def configured_model() -> str | None:
    model = os.getenv("PERSONAL_AGENT_LLAMA_MODEL", "").strip()
    if not model:
        return None
    if not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", model) or "://" in model or "cloud" in model.casefold():
        raise ValueError("Invalid installed llama.cpp model name")
    configured_key()
    return model

def configured_port() -> int:
    port=os.getenv("PERSONAL_AGENT_STREAM_LLAMA_PORT","8081")
    if not port.isascii() or not port.isdecimal() or not 1024<=int(port)<=65535:
        raise ValueError("Invalid local model port")
    return int(port)

def configured_key() -> str:
    path = os.getenv("PERSONAL_AGENT_LLAMA_API_KEY_FILE", "").strip()
    try:
        if not path or not Path(path).is_file():
            raise ValueError
        with open(path, "rb") as handle:
            value = handle.read(1025)
        if len(value) > 1024:
            raise ValueError
        key = value.decode("ascii").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", key):
            raise ValueError
        return key
    except (OSError, UnicodeError, ValueError):
        raise ValueError("Missing or invalid local llama.cpp API key file") from None

def draft(text: str, model: str, transport=None, *, planning: bool=False) -> str:
    text = safe_text(text)
    system_instruction=instruction(planning)
    key = configured_key()
    reject_secret(text,key)
    deadline = time.monotonic() + 45
    payload={
            "model": model,
            "messages": [
                {"role": "system", "content": system_instruction},
                {"role": "user", "content": text},
            ],
            "stream": False,
            "max_tokens": 128,
            "temperature": 0.0 if planning else 0.2,
        }
    if planning:
        # llama.cpp server documentation: response_format json_object with schema
        # permits grammar-constrained values, including a top-level array.
        payload["response_format"]={"type":"json_object","schema":PLAN_SCHEMA}
    with httpx.Client(timeout=httpx.Timeout(30, connect=3), trust_env=False, follow_redirects=False, transport=transport) as client:
        with client.stream("POST", f"http://127.0.0.1:{configured_port()}/v1/chat/completions", headers={"Authorization": "Bearer " + key}, json=payload) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes():
                if time.monotonic() > deadline:
                    raise RuntimeError("Local model response deadline exceeded")
                body.extend(chunk)
                if len(body) > 131072:
                    raise RuntimeError("Local model response too large")
    try:
        parsed = json.loads(body)
        choices = parsed.get("choices") if isinstance(parsed, dict) else None
        if isinstance(choices,list) and choices and isinstance(choices[0],dict):reject_tool_output(choices[0])
        message = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        content = message.get("content") if isinstance(message, dict) and not message.get("tool_calls") else None
    except (ValueError, UnicodeError) as error:
        raise RuntimeError("Invalid llama.cpp response") from error
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("llama.cpp returned no plain draft")
    reject_secret(content,key)
    return content.strip()[:4000]
