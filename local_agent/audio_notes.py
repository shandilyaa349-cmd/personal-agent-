"""Owner-reviewed notes from bounded, consent-attested WAV excerpts. Never records."""
import base64
import hashlib
import hmac
import math
import threading
import time
import uuid

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field

from . import artifacts
from .engine import now
from .speech_windows import wav_receipt
from .text_policy import exact_text, safe_text


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(min_length=1, max_length=120)
    wav: str = Field(max_length=2_666_668)
    recognizer: str = Field(min_length=1, max_length=160)
    consent_attested: bool


class Recognize(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    wav: str = Field(max_length=2_666_668)
    confirm: bool
    consent_attested: bool


class Save(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm: bool


def receipt(encoded):
    try:
        return wav_receipt(base64.b64decode(encoded, validate=True))
    except ValueError as exc:
        raise ValueError("Use a valid bounded PCM WAV") from exc


class AudioNotes:
    def __init__(self, engine, speech):
        self.engine, self.speech = engine, speech
        self.lock = threading.RLock()
        self.pending = {}

    def stop(self):
        with self.lock:
            self.pending.clear()

    def _clean(self):
        for key, item in list(self.pending.items()):
            if item["expires"] <= time.monotonic() or item["generation"] != self.speech.generation:
                self.pending.pop(key, None)

    def _put(self, item):
        self._clean()
        if len(self.pending) >= 4:
            raise RuntimeError("Cancel unused audio reviews first")
        key = uuid.uuid4().hex
        self.pending[key] = {**item, "expires": time.monotonic() + 120}
        return key

    def _get(self, key, phase):
        self._clean()
        item = self.pending.get(key)
        if not item or item["phase"] != phase:
            raise RuntimeError("Audio review missing, expired or cancelled")
        if self.speech.stamp() != item["generation"]:
            raise RuntimeError("Audio review cancelled")
        return item

    def preview(self, req):
        if not req.consent_attested:
            raise ValueError("Attest consent of every person recorded before processing")
        title = exact_text(req.title)
        r = receipt(req.wav)
        generation = self.speech.stamp()
        with self.lock:
            key = self._put(dict(phase="audio", generation=generation, title=title,
                                 recognizer=req.recognizer, receipt=r))
        return {"review_id": key, "receipt": r, "title": title, "consent_attested": True,
                "consent_verified": False, "recognized": False, "expires_in": 120}

    def transcribe(self, key, req):
        if not req.confirm or not req.consent_attested:
            raise ValueError("Approve this exact WAV and attest consent")
        r = receipt(req.wav)
        with self.lock:
            item = self._get(key, "audio")
            if not hmac.compare_digest(r["sha256"], item["receipt"]["sha256"]):
                raise ValueError("WAV does not match review")
            self.pending.pop(key)
        g = item["generation"]
        rec = item["recognizer"]
        if rec not in {x["id"] for x in self.speech.inventory(g)["recognizers"]}:
            raise ValueError("Choose an installed recognizer")
        native = self.speech.run({"operation": "transcribe_segments", "recognizer": rec, "wav": req.wav}, g)
        segments = native.get("segments")
        if not isinstance(segments, list) or len(segments) > 1:
            raise RuntimeError("Invalid native speech segments")
        if not segments:
            return {"recognized": False, "receipt": r, "stored": False}
        segment = segments[0]
        try:
            text = safe_text(segment["text"])
            start, duration = segment["start_ms"], segment["duration_ms"]
            confidence = float(segment["confidence"])
            if (type(start) is not int or type(duration) is not int or start < 0 or duration <= 0
                    or start + duration > round(r["duration_seconds"] * 1000) + 50
                    or not math.isfinite(confidence) or not 0 <= confidence <= 1):
                raise ValueError()
        except (TypeError, KeyError, ValueError):
            raise RuntimeError("Unsafe or invalid native transcript; not retained") from None
        body = (f"Source WAV SHA-256: {r['sha256']}\nDuration: {r['duration_seconds']} seconds\n"
                "Consent attested by owner, not independently verified.\n"
                "Recognized excerpt (extractive, incomplete):\n" + text + "\n"
                f"Native timestamp {start}â€“{start + duration} ms; confidence {confidence:.3f}\n"
                "Review against audio. One phrase only; no full transcript, speaker attribution or inferred decisions.")
        digest = hashlib.sha256((item["title"] + "\0" + body).encode()).hexdigest()
        with self.lock:
            if self.speech.stamp() != g:
                raise RuntimeError("Audio review cancelled")
            note = self._put(dict(phase="notes", generation=g, title=item["title"], body=body, digest=digest))
        return {"recognized": True, "receipt": r, "title": item["title"], "body": body,
                "segment": {"text": text, "start_ms": start, "duration_ms": duration,
                            "confidence": confidence}, "document_digest": digest,
                "note_id": note, "stored": False, "complete_transcript": False}

    def save(self, key, req):
        if not req.confirm:
            raise ValueError("Approve exact note artifact")
        with self.lock, self.speech.lock:
            item = self._get(key, "notes")
            if not hmac.compare_digest(item["digest"], req.document_digest):
                raise ValueError("Note digest does not match review")
            aid = uuid.uuid4().hex
            body, title = item["body"], item["title"]
            with self.engine.tx() as c:
                if self.engine._stopped(c):
                    raise RuntimeError("Emergency stop active")
                a = artifacts.create_artifact(self.engine.root, aid, "document", title, body)
                actual = a["path"].read_bytes()
                if actual != artifacts._docx(title, body):
                    raise RuntimeError("Exact document verification failed")
                label = self.engine.enc("Owner approved local WAV note")
                c.execute("INSERT INTO tasks VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (aid, label, label, "document", "completed", label, now(), None, None, req.document_digest))
                self.engine._store_artifact(c, aid, a["path"], a["name"], a["mime_type"])
                self.engine._event(c, "audio_note_saved", "Owner approved local WAV note artifact")
            self.pending.pop(key)
            return {"artifact_id": aid, "sha256": hashlib.sha256(actual).hexdigest(), "size": len(actual),
                    "stored": True, "audio_stored": False}


def install_audio_notes(app, service, auth, call):
    @app.post("/api/audio-notes/preview", dependencies=[Depends(auth)])
    def preview(req: Preview):
        return call(service.preview, req)

    @app.post("/api/audio-notes/reviews/{key}/transcribe", dependencies=[Depends(auth)])
    def transcribe(key: str, req: Recognize):
        return call(service.transcribe, key, req)

    @app.post("/api/audio-notes/notes/{key}/save", dependencies=[Depends(auth)])
    def save(key: str, req: Save):
        return call(service.save, key, req)

    @app.post("/api/audio-notes/cancel", dependencies=[Depends(auth)])
    def cancel():
        service.speech.invalidate()
        service.stop()
        return {"cancelled": True}
