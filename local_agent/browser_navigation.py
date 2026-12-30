"""Approved read-only public HTTPS navigation: inert text, never remote DOM."""
from __future__ import annotations

import re
import secrets
import time
from threading import BoundedSemaphore, Lock
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .research import _ResearchStopped, research_public, validate_public_url

router = APIRouter(prefix="/navigation")
_PENDING: dict[str, tuple[str, float, object]] = {}
_LOCK = Lock()
_SLOT = BoundedSemaphore(1)
_DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")


class ScopeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=512)


class ReadRequest(ScopeRequest):
    approval_token: str = Field(min_length=1, max_length=80)


def _scope(url: str) -> tuple[str, str, str]:
    """Validate syntax without DNS, rejecting rather than normalizing ambiguity."""
    if not url.isascii() or any(ord(c) <= 32 or ord(c) >= 127 for c in url):
        raise ValueError("Use an exact public HTTPS host and simple path.")
    try:
        p = urlsplit(url)
    except ValueError:
        raise ValueError("Invalid public HTTPS URL.") from None
    host, path = p.netloc, p.path or "/"
    if (p.scheme != "https" or not _DOMAIN.fullmatch(host) or not _PATH.fullmatch(path)
            or any(part in {".", ".."} for part in path.split("/"))
            or "//" in path or "?" in url or "#" in url
            or url != "https://" + host + p.path
            or host.endswith((".local", ".localhost", ".internal", ".home.arpa",
                              ".test", ".invalid", ".example", ".onion"))):
        raise ValueError("Only a public HTTPS hostname and simple exact path are supported.")
    canonical = validate_public_url(url)
    if canonical != "https://" + host + path:
        raise ValueError("Ambiguous navigation scope.")
    return canonical, host, path


def _stopped(request: Request) -> bool:
    state = getattr(getattr(request.app.state, "engine", None), "stopped", False)
    return bool(state() if callable(state) else state)


def invalidate_scope(app: object) -> None:
    with _LOCK:
        for token in list(_PENDING):
            if _PENDING[token][2] is app:
                _PENDING.pop(token)


@router.post("/preview")
def preview(payload: ScopeRequest, request: Request):
    if _stopped(request):
        raise HTTPException(423, "Emergency stop is active.")
    try:
        canonical, host, path = _scope(payload.url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    now = time.monotonic()
    token = secrets.token_urlsafe(32)
    with _LOCK:
        if _stopped(request):
            raise HTTPException(423, "Emergency stop is active.")
        for key in list(_PENDING):
            if _PENDING[key][1] <= now:
                _PENDING.pop(key)
        if len(_PENDING) >= 64:
            _PENDING.pop(next(iter(_PENDING)))
        _PENDING[token] = (canonical, now + 120, request.app)
    return {"url": canonical, "host": host, "path": path, "method": "GET",
            "approval_token": token, "expires_seconds": 120,
            "mode": "read_only_text", "network_used": False}


@router.post("/read")
def read(payload: ReadRequest, request: Request):
    if _stopped(request):
        raise HTTPException(423, "Emergency stop is active.")
    if not _SLOT.acquire(blocking=False):
        raise HTTPException(429, "Scoped navigation busy.")
    try:
        with _LOCK:
            scope = _PENDING.get(payload.approval_token)
            if scope is None or scope[1] <= time.monotonic():
                _PENDING.pop(payload.approval_token, None)
                raise HTTPException(403, "Approval expired or was already used.")
            if scope[0] != payload.url or scope[2] is not request.app:
                raise HTTPException(403, "Approval does not match this exact scope.")
            _PENDING.pop(payload.approval_token)
        try:
            result = research_public(payload.url, should_stop=lambda: _stopped(request))
            if _stopped(request):
                raise HTTPException(423, "Emergency stop is active.")
            return {**result, "mode": "read_only_text", "interactive": False,
                    "subresources_loaded": False, "content_trust": "untrusted"}
        except _ResearchStopped:
            raise HTTPException(423, "Emergency stop is active.") from None
        except (ValueError, OSError, RuntimeError):
            raise HTTPException(502, "Approved document could not be fetched safely.") from None
    finally:
        _SLOT.release()
