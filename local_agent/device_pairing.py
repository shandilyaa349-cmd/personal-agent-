"""Loopback-only pairing protocol with per-request Ed25519 proof of possession.

No device is given the owner API token. No remote transport is started.
Do not expose these routes through a public proxy or bind the API to a LAN.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

PAIR_TTL = 120
REQUEST_TTL = 30
MAX_ACTIVE_DEVICES = 10
MAX_DEVICE_ROWS = 50
MAX_PENDING_PAIRS = 5
MAX_DEVICE_CHALLENGES = 8
_ID = re.compile(r"[0-9a-f]{32}\Z")


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode(value: str, size: int) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid encoding")
    try:
        raw = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("Invalid encoding") from error
    if len(raw) != size or _encode(raw) != value:
        raise ValueError("Invalid encoding")
    return raw


def _identifier(value: str) -> bool:
    return bool(_ID.fullmatch(value))


def _valid_scope(value: str) -> bool:
    return value == "status.read" or (
        value.startswith("session.read:") and _identifier(value[len("session.read:"):])
    )


def _challenge_message(kind: str, **claims) -> bytes:
    return json.dumps({"protocol": "personal-agent-device/v1", "kind": kind, **claims},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _verify(key: bytes, message: bytes, signature: str) -> None:
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(_decode(signature, 64), message)
    except (InvalidSignature, ValueError) as error:
        raise HTTPException(401, "Invalid device proof") from error


class DeviceStore:
    def __init__(self, engine, sessions, *, clock=None):
        self.engine = engine
        self.sessions = sessions
        self.clock = clock or time.time
        with engine.tx() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS paired_devices(
                id TEXT PRIMARY KEY, label BLOB NOT NULL, public_key BLOB NOT NULL,
                scopes TEXT NOT NULL, created_at INTEGER NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)""")
            c.execute("""CREATE TABLE IF NOT EXISTS pairing_offers(
                id TEXT PRIMARY KEY, label BLOB NOT NULL, public_key BLOB NOT NULL,
                scopes TEXT NOT NULL, message BLOB NOT NULL, expires INTEGER NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS device_challenges(
                id TEXT PRIMARY KEY, device_id TEXT NOT NULL, operation TEXT NOT NULL,
                message BLOB NOT NULL, expires INTEGER NOT NULL)""")
            # STOP clears pending proofs and offers in the very same transaction
            # as the engine stop flag. Resuming cannot revive an old challenge.
            c.execute("""CREATE TRIGGER IF NOT EXISTS device_pairing_stop
                AFTER UPDATE OF value ON settings WHEN NEW.key='stopped' AND NEW.value=1
                BEGIN DELETE FROM pairing_offers; DELETE FROM device_challenges; END""")
            # A restart invalidates in-flight offers/proofs; established grants persist.
            c.execute("DELETE FROM pairing_offers")
            c.execute("DELETE FROM device_challenges")

    def _prune(self, c, now):
        c.execute("DELETE FROM pairing_offers WHERE expires<=?", (now,))
        c.execute("DELETE FROM device_challenges WHERE expires<=?", (now,))

    def _active(self, c, device_id):
        row = c.execute("SELECT * FROM paired_devices WHERE id=? AND revoked=0", (device_id,)).fetchone()
        if row is None:
            raise HTTPException(401, "Device authorization unavailable")
        return row

    def _metadata(self, row):
        return {
            "device_id": row["id"],
            "label": self.engine.dec(row["label"]),
            "fingerprint": hashlib.sha256(row["public_key"]).hexdigest(),
            "scopes": json.loads(row["scopes"]),
            "created_at": row["created_at"],
            "revoked": bool(row["revoked"]),
        }

    def offer(self, label, public_key, scopes):
        try:
            key = _decode(public_key, 32)
        except ValueError as error:
            raise HTTPException(400, "Invalid device public key") from error
        label = label.strip()
        if not label or any(ord(ch) < 32 for ch in label):
            raise HTTPException(400, "Invalid device label")
        if not scopes or len(set(scopes)) != len(scopes) or not all(_valid_scope(s) for s in scopes):
            raise HTTPException(400, "Only explicit read-only device grants are supported")
        scopes = sorted(scopes)
        now = int(self.clock())
        with self.engine.tx() as c:
            self._prune(c, now)
            if self.engine._stopped(c):
                raise HTTPException(409, "Emergency stop active")
            for scope in scopes:
                if scope.startswith("session.read:"):
                    sid = scope.split(":", 1)[1]
                    try:
                        self.sessions._session(c, sid)
                    except KeyError as error:
                        raise HTTPException(404, "Session unavailable") from error
            active = c.execute("SELECT COUNT(*) FROM paired_devices WHERE revoked=0").fetchone()[0]
            if active >= MAX_ACTIVE_DEVICES:
                raise HTTPException(409, "Active device limit reached")
            if c.execute("SELECT COUNT(*) FROM pairing_offers").fetchone()[0] >= MAX_PENDING_PAIRS:
                raise HTTPException(429, "Pending pairing limit reached")
            if c.execute("SELECT 1 FROM paired_devices WHERE revoked=0 AND public_key=?", (key,)).fetchone():
                raise HTTPException(409, "Device key already enrolled; revoke it first")
            # A key can only have one pending owner-approved offer at a time.
            if c.execute("SELECT 1 FROM pairing_offers WHERE public_key=?", (key,)).fetchone():
                raise HTTPException(409, "Device key already has a pending offer")
            offer_id = secrets.token_hex(16)
            fingerprint = hashlib.sha256(key).hexdigest()
            expires = now + PAIR_TTL
            msg = _challenge_message("pair", offer_id=offer_id, fingerprint=fingerprint, scopes=scopes,
                                     label=label, nonce=_encode(secrets.token_bytes(32)), expires=expires)
            c.execute("INSERT INTO pairing_offers VALUES(?,?,?,?,?,?)",
                      (offer_id, self.engine.enc(label), key, json.dumps(scopes), self.engine.enc(msg.decode("ascii")), expires))
            return {"offer_id": offer_id, "fingerprint": fingerprint, "scopes": scopes,
                    "expires_at": expires, "message": _encode(msg)}

    def cancel_offer(self, offer_id):
        with self.engine.tx() as c:
            c.execute("DELETE FROM pairing_offers WHERE id=?", (offer_id,))
        return {"cancelled": True}

    def complete(self, offer_id, signature):
        now = int(self.clock())
        with self.engine.tx() as c:
            self._prune(c, now)
            if self.engine._stopped(c):
                raise HTTPException(409, "Emergency stop active")
            row = c.execute("SELECT * FROM pairing_offers WHERE id=?", (offer_id,)).fetchone()
            if row is None:
                raise HTTPException(401, "Pairing offer unavailable")
            _verify(row["public_key"], self.engine.dec(row["message"]).encode("ascii"), signature)
            if c.execute("SELECT COUNT(*) FROM paired_devices WHERE revoked=0").fetchone()[0] >= MAX_ACTIVE_DEVICES:
                raise HTTPException(409, "Active device limit reached")
            if c.execute("SELECT 1 FROM paired_devices WHERE revoked=0 AND public_key=?", (row["public_key"],)).fetchone():
                raise HTTPException(409, "Device key already enrolled")
            # Retain bounded revoked history, never prune an active device.
            while c.execute("SELECT COUNT(*) FROM paired_devices").fetchone()[0] >= MAX_DEVICE_ROWS:
                old = c.execute("SELECT id FROM paired_devices WHERE revoked=1 ORDER BY created_at,id LIMIT 1").fetchone()
                if old is None:
                    raise HTTPException(409, "Device registry full")
                c.execute("DELETE FROM paired_devices WHERE id=?", (old["id"],))
            # Completion is one-use, and consumes the offer atomically with enrollment.
            device_id = secrets.token_hex(16)
            c.execute("INSERT INTO paired_devices VALUES(?,?,?,?,?,0)",
                      (device_id, row["label"], row["public_key"], row["scopes"], now))
            c.execute("DELETE FROM pairing_offers WHERE id=?", (offer_id,))
            return self._metadata(c.execute("SELECT * FROM paired_devices WHERE id=?", (device_id,)).fetchone())

    def list(self):
        with self.engine.tx() as c:
            return {"devices": [self._metadata(row) for row in c.execute(
                "SELECT * FROM paired_devices ORDER BY created_at DESC,id").fetchall()]}

    def revoke(self, device_id):
        with self.engine.tx() as c:
            result = c.execute("UPDATE paired_devices SET revoked=1 WHERE id=?", (device_id,))
            if not result.rowcount:
                raise HTTPException(404, "Device unavailable")
            c.execute("DELETE FROM device_challenges WHERE device_id=?", (device_id,))
        return {"revoked": True}

    def issue(self, device_id, operation):
        now = int(self.clock())
        if not _valid_scope(operation):
            raise HTTPException(403, "Device operation not permitted")
        with self.engine.tx() as c:
            self._prune(c, now)
            if self.engine._stopped(c):
                raise HTTPException(409, "Emergency stop active")
            device = self._active(c, device_id)
            if operation not in json.loads(device["scopes"]):
                raise HTTPException(403, "Device operation not permitted")
            if c.execute("SELECT COUNT(*) FROM device_challenges WHERE device_id=?", (device_id,)).fetchone()[0] >= MAX_DEVICE_CHALLENGES:
                raise HTTPException(429, "Pending device proof limit reached")
            nonce_id = secrets.token_hex(16)
            expires = now + REQUEST_TTL
            msg = _challenge_message("request", device_id=device_id, challenge_id=nonce_id,
                                     operation=operation, expires=expires, nonce=_encode(secrets.token_bytes(32)))
            c.execute("INSERT INTO device_challenges VALUES(?,?,?,?,?)",
                      (nonce_id, device_id, operation, self.engine.enc(msg.decode("ascii")), expires))
            return {"challenge_id": nonce_id, "operation": operation, "message": _encode(msg), "expires_at": expires}

    def execute(self, device_id, challenge_id, signature):
        now = int(self.clock())
        with self.engine.tx() as c:
            self._prune(c, now)
            if self.engine._stopped(c):
                raise HTTPException(409, "Emergency stop active")
            device = self._active(c, device_id)
            row = c.execute("SELECT * FROM device_challenges WHERE id=? AND device_id=?", (challenge_id, device_id)).fetchone()
            if row is None:
                raise HTTPException(401, "Device challenge unavailable")
            _verify(device["public_key"], self.engine.dec(row["message"]).encode("ascii"), signature)
            operation = row["operation"]
            if operation not in json.loads(device["scopes"]) or not _valid_scope(operation):
                raise HTTPException(403, "Device operation not permitted")
            # Check the live grant, consume the nonce, and read the exact resource
            # in a single transaction. Revocation cannot race this authorization.
            c.execute("DELETE FROM device_challenges WHERE id=?", (challenge_id,))
            if operation == "status.read":
                return {"operation": operation, "result": {"status": "ok", "transport": "loopback-only"}}
            sid = operation.split(":", 1)[1]
            try:
                session = self.sessions._session(c, sid)
            except KeyError:
                return {"operation": operation, "result": {"status": "session_unavailable"}}
            messages = c.execute("SELECT * FROM chat_messages WHERE session_id=? ORDER BY rowid DESC LIMIT 20",
                                 (sid,)).fetchall()
            session["messages"] = [self.sessions._message(m) for m in reversed(messages)]
            session["message_limit"] = 20
            return {"operation": operation, "result": session}


class Offer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=80)
    public_key: str = Field(min_length=43, max_length=43)
    scopes: list[str] = Field(min_length=1, max_length=5)


class PairProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    signature: str = Field(min_length=86, max_length=86)


class RequestChallenge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    operation: str = Field(min_length=1, max_length=50)


class RequestProof(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    challenge_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    signature: str = Field(min_length=86, max_length=86)


def install_pairing(app, engine, sessions, owner_auth):
    store = DeviceStore(engine, sessions)
    app.state.device_store = store

    def local_only(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
        # No forwarded client identity is trusted. This foundation requires
        # direct loopback; externally reachable or LAN proxies are unsupported.
        host = request.headers.get("host", "")
        if (request.client is None or request.client.host not in {"127.0.0.1", "::1"}
                or not re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host)
                or any(h in request.headers for h in ("forwarded", "x-forwarded-for",
                                                      "x-forwarded-host", "x-forwarded-proto"))):
            raise HTTPException(403, "Pairing is restricted to direct loopback")
        origin = request.headers.get("origin")
        if origin is not None and origin != "http://" + host:
            raise HTTPException(403, "Untrusted pairing origin")

    owner = APIRouter(prefix="/api/pairing", dependencies=[Depends(local_only), Depends(owner_auth)])
    device = APIRouter(prefix="/api/device", dependencies=[Depends(local_only)])

    @owner.post("/offers")
    def make_offer(body: Offer):
        return store.offer(body.label, body.public_key, body.scopes)

    @owner.delete("/offers/{offer_id}")
    def cancel_offer(offer_id: str):
        return store.cancel_offer(offer_id)

    @owner.get("/devices")
    def devices():
        return store.list()

    @owner.delete("/devices/{device_id}")
    def revoke(device_id: str):
        return store.revoke(device_id)

    @device.post("/pair")
    def pair(body: PairProof):
        return store.complete(body.offer_id, body.signature)

    @device.post("/challenge")
    def issue(body: RequestChallenge):
        return store.issue(body.device_id, body.operation)

    @device.post("/execute")
    def execute(body: RequestProof):
        return store.execute(body.device_id, body.challenge_id, body.signature)

    app.include_router(owner)
    app.include_router(device)
