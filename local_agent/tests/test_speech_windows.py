"""Offline voice accepts only explicit local commands and validated PCM. Native test is opt-in."""
import base64
import hashlib
import io
import os
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

from fastapi.testclient import TestClient
from local_agent.app import create_app
from local_agent.speech_windows import SpeechService,wav_receipt

def pcm():
    b=io.BytesIO()
    with wave.open(b,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b"\x00\x00"*1600)
    return b.getvalue()

class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.app=create_app(self.root);self.h={"Authorization":"Bearer "+self.app.state.engine.token}
        self.c=TestClient(self.app)
    def post(self,url,body):return self.c.post(url,headers=self.h,json=body)
    def test_pcm_validation(self):
        raw=pcm();self.assertEqual(wav_receipt(raw)["duration_seconds"],.1)
        self.assertEqual(wav_receipt(raw)["sha256"],hashlib.sha256(raw).hexdigest())
        for bad in (b"x"*200,b"RIFF"+b"\0"*30,raw[:-1]):
            with self.assertRaises(ValueError):wav_receipt(bad)
    def test_owner_profile_restart_and_no_implicit_speech(self):
        self.assertEqual(self.c.get("/api/profile/appearance").status_code,401)
        self.assertEqual(self.post("/api/profile/appearance",{"avatar":"arbitrary","voice":"","confirm":True}).status_code,400)
        self.assertEqual(self.post("/api/profile/appearance",{"avatar":"leaf","voice":"","confirm":False}).status_code,400)
        result=self.post("/api/profile/appearance",{"avatar":"leaf","voice":"","confirm":True})
        self.assertEqual(result.json(),{"avatar":"leaf","voice":""})
        self.assertEqual(self.post("/api/profile",{"name":"Test","language":"English","timezone":"UTC"}).status_code,200)
        c=TestClient(create_app(self.root))
        self.assertEqual(c.get("/api/profile/appearance",headers=self.h).json()["avatar"],"leaf")
        self.assertEqual(self.post("/api/speech/synthesize",{"text":"Hello","confirm":False}).status_code,400)
        self.assertEqual(self.post("/api/speech/transcribe",{"wav":"AAAA","recognizer":"none","confirm":True,"consent_attested":True}).status_code,400)
        self.assertEqual(self.post("/api/speech/transcribe",{"wav":base64.b64encode(pcm()).decode(),"recognizer":"none","confirm":False,"consent_attested":True}).status_code,400)
        self.assertEqual(self.post("/api/speech/transcribe",{"wav":base64.b64encode(pcm()).decode(),"recognizer":"none","confirm":True,"consent_attested":False}).status_code,400)
    def test_stop_denies_and_stale_generation_is_rejected(self):
        service=SpeechService(self.app.state.engine);stamp=service.stamp()
        service.invalidate()
        if os.name=="nt":
            with self.assertRaises(RuntimeError):service.run({"operation":"inventory"},stamp)
        self.assertEqual(self.post("/api/stop",{}).status_code,200)
        self.assertEqual(self.post("/api/profile/appearance",{"avatar":"ember","voice":"","confirm":True}).status_code,409)
        self.assertEqual(self.post("/api/speech/synthesize",{"text":"Hello","confirm":True}).status_code,409)
    @unittest.skipUnless(os.name=="nt" and os.getenv("PERSONAL_AGENT_WINDOWS_SPEECH_ACCEPTANCE")=="1","Requires actual installed Windows offline speech")
    def test_actual_native_pcm_roundtrip_and_cancel(self):
        v=self.c.get("/api/speech/inventory",headers=self.h).json()
        self.assertTrue(v["available"]);self.assertTrue(v["voices"]);self.assertTrue(v["recognizers"])
        voice=v["voices"][0]["name"];recognizer=v["recognizers"][0]["id"]
        self.assertEqual(self.post("/api/profile/appearance",{"avatar":"ember","voice":voice,"confirm":True}).status_code,200)
        answer=self.post("/api/speech/synthesize",{"text":"This is a local voice test.","confirm":True})
        self.assertEqual(answer.status_code,200,answer.text[:100])
        a=answer.json();raw=base64.b64decode(a["wav"]);self.assertEqual(wav_receipt(raw)["sha256"],a["sha256"]);self.assertFalse(a["played"])
        t=self.post("/api/speech/transcribe",{"wav":a["wav"],"recognizer":recognizer,"confirm":True,"consent_attested":True})
        self.assertEqual(t.status_code,200,t.text[:100])
        self.assertIn("local voice test",t.json()["text"].lower());self.assertFalse(t.json()["stored"])
        self.assertNotIn(b"This is a local voice test",(self.root/"agent.sqlite").read_bytes())
        # Start a real native child process, cancel through the same service, and require no result publication.
        service=SpeechService(self.app.state.engine);result=[]
        def child():
            try:result.append(service.run({"operation":"synthesize","voice":voice,"text":"Please wait. "*18}))
            except RuntimeError:result.append("cancelled")
        th=threading.Thread(target=child);th.start()
        end=time.monotonic()+5
        while service.proc is None and time.monotonic()<end:time.sleep(.02)
        self.assertIsNotNone(service.proc);service.invalidate();th.join(6)
        self.assertEqual(result,["cancelled"]);self.assertFalse(th.is_alive())
