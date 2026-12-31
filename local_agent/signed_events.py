"""Bounded, owner-approved signed loopback event intake.

Only exact typed metadata is accepted; no third-party text, files, URL, command,
or model input. A successful event creates one encrypted local notification.
Signing keys, grants and review challenges exist only in this service process.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .engine import now, safe_text

EVENT_TYPES = ("job_ready", "file_ready", "status_changed")
MAX_BODY = 384
MAX_GRANTS = 16
MAX_DELIVERIES = 16
MIN_INTERVAL = 10
CLOCK_SKEW = 60
MAX_REVIEWS = 16
REVIEW_TTL = 90
HEX_ID = re.compile(r"^[0-9a-f]{32}$")
HEX_MAC = re.compile(r"^[0-9a-f]{64}$")


def signature_bytes(grant_id: str, raw: bytes) -> bytes:
    """Bind the exact signed bytes to a specific fixed POST destination."""
    return b"personal-agent-signed-event/v1\nPOST\n/api/signed-events/intake/" + grant_id.encode("ascii") + b"\n" + raw


def sign_event(key_hex: str, grant_id: str, raw: bytes) -> str:
    """Local trusted sender helper; no network or credential persistence."""
    if not HEX_MAC.fullmatch(key_hex) or not HEX_ID.fullmatch(grant_id) or not 1 <= len(raw) <= MAX_BODY:
        raise ValueError("Invalid event signing input")
    return hmac.new(bytes.fromhex(key_hex), signature_bytes(grant_id, raw), hashlib.sha256).hexdigest()


def _parse_payload(raw: bytes):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate event field")
            result[key] = value
        return result
    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid typed event") from exc
    if not isinstance(obj, dict) or set(obj) != {"event", "timestamp", "nonce"}:
        raise ValueError("Expected exactly event, timestamp, nonce")
    if obj["event"] not in EVENT_TYPES or type(obj["timestamp"]) is not int or not isinstance(obj["nonce"], str) or not HEX_ID.fullmatch(obj["nonce"]):
        raise ValueError("Invalid typed event")
    return obj


@dataclass(frozen=True)
class Review:
    review_id: str
    title: str
    event: str
    suggestion: str
    ttl: int
    epoch: int
    expires: float


@dataclass
class Grant:
    grant_id: str
    title: str
    event: str
    suggestion: str
    key: bytes
    epoch: int
    expires: float
    nonces: set[str] = field(default_factory=set)
    last: float | None = None


class SignedEvents:
    def __init__(self, engine):
        self.engine = engine
        self.lock = threading.RLock()
        self.reviews: dict[str, Review] = {}
        self.grants: dict[str, Grant] = {}

    def _epoch(self, c):
        # Shared persistent review epoch changes within the same STOP transaction.
        row = c.execute("SELECT epoch FROM local_review_epoch WHERE id=1").fetchone()
        if row is None:
            raise RuntimeError("Local STOP epoch unavailable")
        return row[0]

    def _prune(self, epoch):
        stamp = time.monotonic()
        self.reviews = {rid: v for rid, v in self.reviews.items() if v.expires > stamp and v.epoch == epoch}
        self.grants = {gid: v for gid, v in self.grants.items() if v.expires > stamp and v.epoch == epoch}

    def preview(self, title, event, suggestion, ttl):
        title, suggestion = safe_text(title), safe_text(suggestion)
        if len(title) > 120 or len(suggestion) > 400 or event not in EVENT_TYPES or not 60 <= ttl <= 3600:
            raise ValueError("Invalid notification scope")
        with self.lock, self.engine.tx() as c:
            if self.engine._stopped(c):
                raise RuntimeError("Emergency STOP active")
            epoch = self._epoch(c)
            self._prune(epoch)
            if len(self.reviews) >= MAX_REVIEWS:
                raise RuntimeError("Pending event reviews limit reached")
            rid = secrets.token_hex(16)
            self.reviews[rid] = Review(rid, title, event, suggestion, ttl, epoch, time.monotonic() + REVIEW_TTL)
            return {"review_id": rid, "title": title, "event": event, "suggestion": suggestion, "ttl_seconds": ttl,
                    "delivery_limit": MAX_DELIVERIES, "min_interval_seconds": MIN_INTERVAL, "approved": False,
                    "review_expires_in": REVIEW_TTL, "scope": "loopback_local_notification_only"}

    def approve(self, rid, confirm):
        if confirm is not True:
            raise ValueError("Explicit exact review approval required")
        with self.lock:
            with self.engine.tx() as c:
                if self.engine._stopped(c):
                    raise RuntimeError("Emergency STOP active")
                epoch = self._epoch(c)
                self._prune(epoch)
                review = self.reviews.pop(rid, None)
                if review is None:
                    raise RuntimeError("Review unavailable, expired, or consumed")
                if len(self.grants) >= MAX_GRANTS:
                    raise RuntimeError("Active event grant limit reached")
                gid = secrets.token_hex(16)
                key = secrets.token_bytes(32)
                self.engine._event(c, "signed_event_grant", "Approved a bounded notification trigger: " + review.title)
                grant = Grant(gid, review.title, review.event, review.suggestion, key, epoch, time.monotonic() + review.ttl)
            self.grants[gid] = grant
            return {"grant_id": gid, "event": review.event, "signing_key_once": key.hex(),
                    "endpoint": "/api/signed-events/intake/" + gid, "expires_in": review.ttl,
                    "delivery_limit": MAX_DELIVERIES, "clock_skew_seconds": CLOCK_SKEW,
                    "min_interval_seconds": MIN_INTERVAL, "scope": "loopback_local_notification_only"}

    def inventory(self):
        with self.lock, self.engine.tx() as c:
            self._prune(self._epoch(c))
            if self.engine._stopped(c):
                self.grants.clear(); self.reviews.clear()
            return {"grants": [{"grant_id": g.grant_id, "title": g.title, "event": g.event,
                                 "expires_in": max(0, int(g.expires - time.monotonic())),
                                 "delivered": len(g.nonces), "limit": MAX_DELIVERIES}
                                for g in self.grants.values()],
                    "scope": "ephemeral_loopback_only"}

    def revoke(self, grant_id):
        with self.lock, self.engine.tx() as c:
            grant = self.grants.pop(grant_id, None)
            if grant is None:
                raise KeyError(grant_id)
            self.engine._event(c, "signed_event_revoke", "Revoked a local notification trigger: " + grant.title)
        return {"revoked": True}

    def stop(self):
        with self.lock:
            self.grants.clear()
            self.reviews.clear()

    def receive(self, grant_id, raw, provided):
        # All auth failures have a generic response, and are never durably logged with input data.
        if not HEX_ID.fullmatch(grant_id) or not isinstance(provided, str) or not HEX_MAC.fullmatch(provided):
            raise HTTPException(401, "Signed event denied")
        with self.lock:
            with self.engine.tx() as c:
                epoch = self._epoch(c)
                self._prune(epoch)
                if self.engine._stopped(c):
                    raise HTTPException(423, "Emergency STOP active")
                grant = self.grants.get(grant_id)
                if grant is None:
                    raise HTTPException(401, "Signed event denied")
                expected = hmac.new(grant.key, signature_bytes(grant_id, raw), hashlib.sha256).hexdigest()
                if not hmac.compare_digest(expected, provided):
                    raise HTTPException(401, "Signed event denied")
                try:
                    payload = _parse_payload(raw)
                except ValueError:
                    raise HTTPException(422, "Invalid typed event") from None
                if payload["event"] != grant.event or abs(time.time() - payload["timestamp"]) > CLOCK_SKEW:
                    raise HTTPException(403, "Event scope or freshness denied")
                if payload["nonce"] in grant.nonces:
                    raise HTTPException(409, "Replayed event rejected")
                if len(grant.nonces) >= MAX_DELIVERIES:
                    raise HTTPException(429, "Event grant delivery limit reached")
                stamp = time.monotonic()
                if grant.last is not None and stamp - grant.last < MIN_INTERVAL:
                    raise HTTPException(429, "Event grant rate limited")
                # No arbitrary input reaches audit or notification; only approved local text.
                if c.execute("SELECT COUNT(*) FROM local_suggestions").fetchone()[0] >= 500:
                    raise HTTPException(409, "Local notification capacity reached")
                receipt, suggestion_id = uuid.uuid4().hex, uuid.uuid4().hex
                c.execute("INSERT INTO events VALUES(?,?,?,?)", (receipt, "signed_local_event",
                                                                  self.engine.enc("Signed local notification: " + grant.title), now()))
                c.execute("INSERT INTO local_suggestions VALUES(?,?,?,?,?,?,0)",
                          (suggestion_id, "signed_local_event", grant.grant_id, receipt,
                           self.engine.enc(grant.suggestion), now()))
            grant.nonces.add(payload["nonce"])
            grant.last = stamp
        return {"accepted": True, "receipt_id": receipt, "suggestion_id": suggestion_id,
                "effect": "local_notification_only"}


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    event: Literal["job_ready", "file_ready", "status_changed"]
    suggestion: str = Field(min_length=1, max_length=400)
    ttl_seconds: int = Field(default=300, ge=60, le=3600, strict=True)


class ApprovalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: bool = Field(strict=True)


def install_signed_events(app, engine, auth):
    """Mount owner controls and the separate signed no-owner-token ingress."""
    service = SignedEvents(engine)
    guard = [Depends(auth)]

    def call(fn, *args):
        try:
            return fn(*args)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "Event grant unavailable") from None
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from None

    @app.post("/api/signed-events/preview", dependencies=guard)
    def preview(req: PreviewRequest):
        return call(service.preview, req.title, req.event, req.suggestion, req.ttl_seconds)

    @app.post("/api/signed-events/reviews/{review_id}/approve", dependencies=guard)
    def approve(review_id: str, req: ApprovalRequest):
        return call(service.approve, review_id, req.confirm)

    @app.get("/api/signed-events/grants", dependencies=guard)
    def grants():
        return call(service.inventory)

    @app.delete("/api/signed-events/grants/{grant_id}", dependencies=guard)
    def revoke(grant_id: str, confirm: bool = False):
        if not confirm:
            raise HTTPException(409, "Explicit revocation required")
        return call(service.revoke, grant_id)

    @app.post("/api/signed-events/intake/{grant_id}")
    async def intake(grant_id: str, request: Request):
        # The app listener remains loopback. Never expose this endpoint through a proxy.
        if request.client is None or request.client.host not in {"127.0.0.1", "::1"} or any(
            h in request.headers for h in ("origin", "forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto")
        ):
            raise HTTPException(403, "Direct loopback sender required")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json" or "content-encoding" in request.headers:
            raise HTTPException(415, "Uncompressed JSON required")
        try:
            if int(request.headers.get("content-length", "0")) > MAX_BODY:
                raise HTTPException(413, "Event size limit")
        except ValueError:
            raise HTTPException(400, "Invalid event size") from None
        raw = bytearray()
        async for part in request.stream():
            if len(raw) + len(part) > MAX_BODY:
                raise HTTPException(413, "Event size limit")
            raw.extend(part)
        return await asyncio.to_thread(service.receive, grant_id, bytes(raw), request.headers.get("x-personal-agent-signature"))

    return service
