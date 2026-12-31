import base64
import hashlib
import io
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.tests.test_speech_windows import pcm


class AudioNotesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = create_app(self.root)
        self.h = {"Authorization": "Bearer " + self.app.state.engine.token}
        self.c = TestClient(self.app)

    def post(self, url, body):
        return self.c.post(url, headers=self.h, json=body)

    def test_consent_owner_and_cancel(self):
        url = "/api/audio-notes/preview"
        b = {"title": "Synthetic note", "wav": base64.b64encode(pcm()).decode(),
             "recognizer": "unused", "consent_attested": False}
        self.assertEqual(self.c.post(url, json=b).status_code, 401)
        self.assertEqual(self.post(url, b).status_code, 400)
        b["consent_attested"] = True
        valid = self.post(url, b)
        self.assertEqual(valid.status_code, 200)
        transcribe = "/api/audio-notes/reviews/" + valid.json()["review_id"] + "/transcribe"
        self.assertEqual(self.post(transcribe, {"wav": b["wav"], "confirm": False, "consent_attested": True}).status_code, 400)
        self.assertEqual(self.post("/api/audio-notes/cancel", {}).status_code, 200)
        self.assertEqual(self.post(transcribe, {"wav": b["wav"], "confirm": True, "consent_attested": True}).status_code, 409)
        valid = self.post(url, b).json()
        self.assertEqual(self.post("/api/stop", {}).status_code, 200)
        self.assertEqual(self.post("/api/audio-notes/reviews/" + valid["review_id"] + "/transcribe",
                                   {"wav": b["wav"], "confirm": True, "consent_attested": True}).status_code, 409)

    @unittest.skipUnless(os.name == "nt" and os.getenv("PERSONAL_AGENT_WINDOWS_SPEECH_ACCEPTANCE") == "1",
                         "Requires installed Windows native speech")
    def test_actual_synthetic_wav_note_and_artifact(self):
        inventory = self.c.get("/api/speech/inventory", headers=self.h).json()
        self.assertEqual(self.post("/api/profile/appearance",
                                 {"avatar": "orbit", "voice": inventory["voices"][0]["name"], "confirm": True}).status_code, 200)
        audio = self.post("/api/speech/synthesize", {"text": "This is a local voice test.", "confirm": True}).json()
        raw = base64.b64decode(audio["wav"])
        payload = {"title": "Synthetic consented note", "wav": audio["wav"], "consent_attested": True,
                   "recognizer": inventory["recognizers"][0]["id"]}
        preview = self.post("/api/audio-notes/preview", payload)
        self.assertEqual(preview.status_code, 200, preview.text[:100])
        self.assertEqual(preview.json()["receipt"]["sha256"], hashlib.sha256(raw).hexdigest())
        url = "/api/audio-notes/reviews/" + preview.json()["review_id"] + "/transcribe"
        self.assertEqual(self.post(url, {"wav": base64.b64encode(pcm()).decode(), "confirm": True,
                                         "consent_attested": True}).status_code, 400)
        body = {"wav": audio["wav"], "confirm": True, "consent_attested": True}
        reply = self.post(url, body)
        self.assertEqual(reply.status_code, 200, reply.text[:150])
        note = reply.json()
        self.assertIn("local voice test", note["segment"]["text"].lower())
        self.assertGreater(note["segment"]["duration_ms"], 0)
        self.assertFalse(note["complete_transcript"])
        self.assertEqual(self.post(url, body).status_code, 409)
        save_url = "/api/audio-notes/notes/" + note["note_id"] + "/save"
        self.assertEqual(self.post(save_url, {"document_digest": "0"*64, "confirm": True}).status_code, 400)
        approve = {"document_digest": note["document_digest"], "confirm": True}
        saved = self.post(save_url, approve)
        self.assertEqual(saved.status_code, 200, saved.text[:150])
        saved = saved.json()
        self.assertEqual(self.post(save_url, approve).status_code, 409)
        download = self.c.get("/api/artifacts/" + saved["artifact_id"] + "/download", headers=self.h)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(hashlib.sha256(download.content).hexdigest(), saved["sha256"])
        with zipfile.ZipFile(io.BytesIO(download.content)) as z:
            doc = z.read("word/document.xml")
            self.assertIn(audio["sha256"].encode(), doc)
            self.assertIn(note["segment"]["text"].encode(), doc)
        self.assertFalse(list(self.root.rglob("*.wav")))
        self.assertNotIn(note["segment"]["text"].encode(), (self.root/"agent.sqlite").read_bytes())
        print("Native audio note evidence:", note["segment"], "source", audio["sha256"], "artifact", saved["sha256"])
