"""Bounded local-owner authentication monitoring; no credential or request logging.

The master owner bearer retains compatibility; optional browser credentials
have bounded lifetimes and individual revocation. Invalid attempts share one
process-local budget. A correct credential and trusted origin never suffer an
invalid-attempt lockout.
"""
from __future__ import annotations

import hashlib
import math
import secrets
import threading
import time
import uuid
from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from .engine import now

WINDOW_SECONDS = 60
FAILURE_LIMIT = 10
MAX_OWNER_SESSIONS = 16
_EVENT_MESSAGES = {
    "security_auth_rejected": "A local owner API authentication attempt was rejected. No credential or request content was retained.",
    "security_auth_throttled": "Repeated rejected local owner authentication attempts triggered the rate boundary. Valid owner access remains available.",
    "security_owner_session_created": "An approved ephemeral owner browser session was issued.",
    "security_owner_session_revoked": "An ephemeral owner browser session was explicitly revoked.",
}
_TRUSTED_ORIGINS = frozenset({"http://127.0.0.1:3000", "http://localhost:3000", "http://tauri.localhost", "https://tauri.localhost"})


class OwnerAuthMonitor:
    """Bounded counters and at most two failure alerts per window per process."""

    def __init__(self, engine, *, clock=time.monotonic):
        self.engine = engine
        self.clock = clock
        self.lock = threading.RLock()
        self.window_start = self.clock()
        self.rejected = self.throttled = self.accepted = self.persist_errors = 0
        self.invalid_token = self.invalid_origin = 0
        self.last_success_at = None
        # Separate ephemeral browser credentials are not persisted. Only their
        # SHA-256 digests, opaque IDs and expiration metadata are retained.
        self.sessions = {}

    def _roll_locked(self, observed):
        if observed < self.window_start or observed - self.window_start >= WINDOW_SECONDS:
            self.window_start = observed
            self.rejected = self.throttled = 0
            self.invalid_token = self.invalid_origin = 0

    def _persist_alert(self, kind):
        # Only static text and the normal encrypted event record. Never raw
        # paths, origins, caller addresses, forwarded headers or bearer values.
        try:
            with self.engine.tx() as connection:
                self.engine._event(connection, kind, _EVENT_MESSAGES[kind])
        except Exception:
            # Logging failures must not change an authentication decision.
            with self.lock:
                self.persist_errors += 1

    def _is_master(self, authorization):
        return bool(authorization) and secrets.compare_digest(authorization.encode("utf-8"), ("Bearer " + self.engine.token).encode("utf-8"))

    @staticmethod
    def _session_digest(authorization):
        if not authorization or not authorization.startswith("Bearer ps1_") or len(authorization) != 54:
            return None
        return hashlib.sha256(authorization.encode("utf-8")).hexdigest()

    def _prune_sessions_locked(self, observed):
        self.sessions = {digest: row for digest, row in self.sessions.items() if row["expires"] > observed}

    def _is_authorized(self, authorization):
        if self._is_master(authorization):
            return True
        digest = self._session_digest(authorization)
        if digest is None:
            return False
        with self.lock:
            self._prune_sessions_locked(self.clock())
            return digest in self.sessions

    def create_session(self, authorization, ttl_seconds):
        # Session credentials may use normal owner routes, but not mint more
        # credentials. Only the existing master token can issue a new one.
        if not self._is_master(authorization):
            raise HTTPException(403, "Master owner credential required to issue a browser session")
        with self.lock:
            observed = self.clock()
            self._prune_sessions_locked(observed)
            if len(self.sessions) >= MAX_OWNER_SESSIONS:
                raise HTTPException(429, "Too many owner browser sessions; revoke one first")
            credential = "ps1_" + secrets.token_urlsafe(32)
            digest = self._session_digest("Bearer " + credential)
            assert digest is not None
            row = {"session_id": uuid.uuid4().hex, "created_at": now(), "expires": observed + ttl_seconds}
            self.sessions[digest] = row
        self._persist_alert("security_owner_session_created")
        return {"session_id": row["session_id"], "session_credential": credential,
                "expires_seconds": ttl_seconds, "scope": "local_owner_routes_except_session_issuance"}

    def revoke_session(self, authorization, session_id):
        with self.lock:
            self._prune_sessions_locked(self.clock())
            caller = self._session_digest(authorization)
            for digest, row in tuple(self.sessions.items()):
                if row["session_id"] == session_id:
                    if not self._is_master(authorization) and caller != digest:
                        raise HTTPException(403, "Master owner credential or exact session required")
                    del self.sessions[digest]
                    break
            else:
                raise HTTPException(404, "Owner browser session unavailable")
        self._persist_alert("security_owner_session_revoked")
        return {"revoked": True, "session_id": session_id}

    def require(self, authorization, origin, host):
        reason = None
        if origin is not None and origin not in _TRUSTED_ORIGINS and origin != "http://" + host:
            reason = "origin"
        elif not self._is_authorized(authorization):
            reason = "token"
        if reason is None:
            with self.lock:
                self.accepted += 1
                self.last_success_at = now()
            return
        alert = None
        with self.lock:
            observed = self.clock()
            self._roll_locked(observed)
            self.rejected += 1
            if reason == "token":
                self.invalid_token += 1
            else:
                self.invalid_origin += 1
            if self.rejected == 1:
                alert = "security_auth_rejected"
            throttled = self.rejected > FAILURE_LIMIT
            retry = max(1, math.ceil(WINDOW_SECONDS - (observed - self.window_start)))
            if throttled:
                self.throttled += 1
                if self.throttled == 1:
                    alert = "security_auth_throttled"
        if alert is not None:
            self._persist_alert(alert)
        if throttled:
            raise HTTPException(429, "Too many rejected local authentication attempts", headers={"Retry-After": str(retry)})
        if reason == "origin":
            raise HTTPException(403, "Untrusted origin")
        raise HTTPException(401, "Invalid local access token")

    def status(self):
        with self.lock:
            observed = self.clock()
            self._roll_locked(observed)
            self._prune_sessions_locked(observed)
            session_inventory = [{"session_id": row["session_id"], "created_at": row["created_at"],
                                  "expires_in_seconds": math.ceil(row["expires"]-observed)} for row in self.sessions.values()]
            counters = {"failed_attempts_current_window": self.rejected,
                        "invalid_token_current_window": self.invalid_token,
                        "invalid_origin_current_window": self.invalid_origin,
                        "throttled_current_window": self.throttled,
                        "successful_requests_this_process": self.accepted,
                        "last_success_at": self.last_success_at,
                        "alert_persistence_errors_this_process": self.persist_errors,
                        "seconds_remaining": max(1, math.ceil(WINDOW_SECONDS - (observed - self.window_start)))}
        with self.engine.tx() as connection:
            rows = connection.execute("SELECT id,kind,created_at FROM events WHERE kind IN (?,?,?,?) ORDER BY rowid DESC LIMIT 20", tuple(_EVENT_MESSAGES)).fetchall()
        return {"owner_auth": {"mode": "master_local_bearer_with_optional_ephemeral_sessions", "separate_browser_sessions": True,
                               "session_limit": MAX_OWNER_SESSIONS, "browser_sessions": session_inventory,
                               "window_seconds": WINDOW_SECONDS, "rejected_request_limit": FAILURE_LIMIT,
                               "valid_owner_blocked_by_invalid_attempts": False,
                               "rate_limit_scope": "rejected_owner_requests_in_current_process",
                               **counters},
                "recent_alerts": [{"id": row["id"], "kind": row["kind"], "created_at": row["created_at"],
                                   "message": _EVENT_MESSAGES[row["kind"]]} for row in rows]}


class OwnerSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ttl_seconds: int = Field(default=3600, ge=60, le=28800, strict=True)
    confirm: bool = Field(strict=True)


def install_security_monitor(app, monitor, auth, connector_access, phone_bridge):
    @app.post("/api/security/sessions", dependencies=[Depends(auth)])
    def create_browser_session(req: OwnerSessionRequest, authorization: str | None = Header(default=None)):
        if req.confirm is not True:
            raise HTTPException(400, "Explicit owner confirmation required")
        return monitor.create_session(authorization, req.ttl_seconds)

    @app.delete("/api/security/sessions/{session_id}", dependencies=[Depends(auth)])
    def revoke_browser_session(session_id: str, authorization: str | None = Header(default=None)):
        return monitor.revoke_session(authorization, session_id)

    @app.get("/api/security/status", dependencies=[Depends(auth)])
    def security_status():
        result = monitor.status()
        # Explicit owner inventory of permissions only. Do not include device
        # labels, public keys, fingerprints, credentials or pending approvals.
        def redact_devices(rows):
            return [{"device_id": row["device_id"], "scopes": row["scopes"],
                     "created_at": row["created_at"], "revoked": row["revoked"]} for row in rows]
        result["loopback_devices"] = redact_devices(app.state.device_store.list()["devices"])
        phone_active = phone_bridge is not None and phone_bridge.active()
        result["private_phone"] = {"active": phone_active, "inventory_available": phone_active,
                                   "devices": redact_devices(phone_bridge.store.devices()["devices"]) if phone_active else []}
        try:
            metadata = connector_access.metadata()
            result["connector_grants"] = {"available": metadata["available"], "grants": metadata["grants"]}
        except HTTPException:
            result["connector_grants"] = {"available": False, "grants": [], "inventory_error": "Local credential vault unavailable"}
        result["scope_note"] = "Master bearer requests and optional in-memory browser sessions. Device grant inventory is not an active client list. Credential or device revocations use their existing dedicated owner controls."
        return result
