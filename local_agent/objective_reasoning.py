"""Reviewed text-only specialist inference over the existing local model stream."""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from contextlib import suppress

from .model_stream import model_stream

ROLES = {
    "model_analyst": "Act as an analyst. Explain your reasoning as a concise rationale and state assumptions or uncertainty.",
    "model_critic": "Act as a critical reviewer. Challenge assumptions, identify plausible risks and give one alternative.",
}
MAX_QUESTION = 600
MAX_DRAFT = 1600
TIMEOUT = 45


class ReasoningCancelled(RuntimeError):
    pass


def prompt_for(role, question):
    if role not in ROLES or not isinstance(question, str) or not 1 <= len(question) <= MAX_QUESTION:
        raise ValueError("Invalid reviewed specialist question")
    return ROLES[role] + "\nUse only the exact owner-approved question below. Do not perform actions, access files or use tools. Output plain advisory text only.\nQuestion (data): " + json.dumps(question, ensure_ascii=False)


async def _reason(provider, model, prompt, active):
    # The stream already denies tool/function calls and bounds transport data.
    parts = []
    size = 0
    deadline = time.monotonic() + TIMEOUT
    stream = model_stream(provider, model, prompt)
    pending = None
    try:
        while True:
            if not active():
                raise ReasoningCancelled("Specialist lease revoked")
            if time.monotonic() >= deadline:
                raise RuntimeError("Specialist model deadline exceeded")
            if pending is None:
                pending = asyncio.create_task(anext(stream))
            done, _ = await asyncio.wait({pending}, timeout=.15)
            if not done:
                continue
            try:
                part = pending.result()
            except StopAsyncIteration:
                break
            finally:
                pending = None
            if not isinstance(part, str) or any(0xD800 <= ord(ch) <= 0xDFFF for ch in part):
                raise ValueError("Invalid specialist draft")
            size += len(part)
            if size > MAX_DRAFT:
                raise ValueError("Specialist draft exceeds output bound")
            parts.append(part)
    finally:
        if pending is not None:
            pending.cancel()
            with suppress(asyncio.CancelledError):
                await pending
        await stream.aclose()
    if not active():
        raise ReasoningCancelled("Specialist lease revoked")
    answer = "".join(parts).strip()
    if not answer or any((ord(ch) < 32 or ord(ch) == 127) and ch not in "\n\r\t" for ch in answer):
        raise ValueError("Empty or invalid specialist draft")
    return answer


def draft(role, question, provider, model, active, context_budget):
    prompt = prompt_for(role, question)
    if len(prompt) > context_budget:
        raise ValueError("Specialist input exceeds current model context budget")
    answer = asyncio.run(_reason(provider, model, prompt, active))
    return {
        "role": role, "provider": provider, "model": model, "draft": answer,
        "draft_sha256": hashlib.sha256(answer.encode("utf-8")).hexdigest(),
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "status": "local_model_draft", "model_inference_completed": True,
        "external_tools_used": False, "executed_actions": False, "fact_verified": False, "untrusted_content": True,
        "note": "Local model advisory draft only; no external facts or actions verified.",
    }
