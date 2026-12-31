"""Explicit, bounded Windows offline speech. No microphone or network access by the backend."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import wave

from fastapi import Depends
from pydantic import BaseModel, ConfigDict, Field
from .text_policy import safe_text

MAX_WAV = 2_000_000
AVATARS = ("orbit", "leaf", "ember")
# This static native code never evaluates owner input as a command.
SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$r=[Console]::In.ReadToEnd() | ConvertFrom-Json
if($r.operation -eq 'inventory'){
 $s=New-Object System.Speech.Synthesis.SpeechSynthesizer
 try{
  $v=@($s.GetInstalledVoices() | Where-Object Enabled | ForEach-Object { @{name=$_.VoiceInfo.Name;language=$_.VoiceInfo.Culture.Name} })
  $rec=@([System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | ForEach-Object { @{id=$_.Id;language=$_.Culture.Name} })
  @{voices=$v;recognizers=$rec} | ConvertTo-Json -Compress -Depth 4
 }finally{$s.Dispose()}
}elseif($r.operation -eq 'synthesize'){
 $s=New-Object System.Speech.Synthesis.SpeechSynthesizer
 $stream=New-Object System.IO.MemoryStream
 try {
  $s.SelectVoice([string]$r.voice)
  $s.SetOutputToWaveStream($stream)
  $s.Speak([string]$r.text)
  $s.SetOutputToNull()
  @{wav=[Convert]::ToBase64String($stream.ToArray())} | ConvertTo-Json -Compress
 }finally{$s.Dispose();$stream.Dispose()}
}elseif($r.operation -eq 'transcribe'){
 $rec=New-Object System.Speech.Recognition.SpeechRecognitionEngine([string]$r.recognizer)
 $stream=New-Object System.IO.MemoryStream(,[Convert]::FromBase64String([string]$r.wav))
 try {
  $rec.SetInputToWaveStream($stream)
  $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $rec.InitialSilenceTimeout=[TimeSpan]::FromSeconds(3)
  $result=$rec.Recognize([TimeSpan]::FromSeconds(5))
  if($null -eq $result){@{text='';confidence=0} | ConvertTo-Json -Compress}
  else{@{text=$result.Text;confidence=$result.Confidence} | ConvertTo-Json -Compress}
 }finally{$rec.Dispose();$stream.Dispose()}
 }elseif($r.operation -eq 'transcribe_segments'){
 $rec=New-Object System.Speech.Recognition.SpeechRecognitionEngine([string]$r.recognizer)
 $stream=New-Object System.IO.MemoryStream(,[Convert]::FromBase64String([string]$r.wav))
 try {
  $rec.SetInputToWaveStream($stream)
  $rec.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
  $rec.InitialSilenceTimeout=[TimeSpan]::FromSeconds(3)
  $segments=@()
  $result=$rec.Recognize([TimeSpan]::FromSeconds(5))
  if($null -ne $result){
   if($null -eq $result.Audio){throw 'Recognition segment timing unavailable'}
   $start=[int][Math]::Round($result.Audio.AudioPosition.TotalMilliseconds)
   $duration=[int][Math]::Round($result.Audio.Duration.TotalMilliseconds)
   $segments+=@{text=[string]$result.Text;confidence=[double]$result.Confidence;start_ms=$start;duration_ms=$duration}
  }
  @{segments=$segments;segment_limit=$true} | ConvertTo-Json -Compress -Depth 4
 }finally{$rec.Dispose();$stream.Dispose()}
}else{throw 'Unsupported local speech operation'}
"""

def wav_receipt(raw:bytes):
    if not isinstance(raw,bytes) or len(raw)>MAX_WAV or len(raw)<44:
        raise ValueError("Use a bounded PCM WAV file")
    try:
        with wave.open(io.BytesIO(raw),"rb") as f:
            rate=f.getframerate();frames=f.getnframes();channels=f.getnchannels();width=f.getsampwidth()
            if not 8000<=rate<=48000 or channels not in (1,2) or width!=2 or not 0<frames/rate<=20:
                raise ValueError("Use a 16-bit PCM WAV up to 20 seconds")
            pcm=f.readframes(frames)
            if len(pcm)!=frames*channels*width:raise ValueError("Truncated PCM WAV")
    except (wave.Error,EOFError,ZeroDivisionError) as exc:
        raise ValueError("Invalid PCM WAV") from exc
    return {"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest(),"duration_seconds":round(frames/rate,3),"sample_rate":rate,"channels":channels}

class SpeechService:
    def __init__(self,engine):
        self.engine=engine;self.lock=threading.RLock();self.proc=None;self.generation=0
    def invalidate(self):
        with self.lock:
            self.generation+=1
            if self.proc is not None and self.proc.poll() is None:
                self.proc.kill();self.proc.wait(timeout=3)
    def stamp(self):
        with self.lock:
            if self.engine.stopped():raise RuntimeError("Emergency stop active")
            return self.generation
    def run(self,data,expected=None):
        if os.name!="nt":raise RuntimeError("Windows offline speech is unavailable on this OS")
        exe=Path(os.environ.get("SystemRoot",r"C:\Windows"))/"System32"/"WindowsPowerShell"/"v1.0"/"powershell.exe"
        if not exe.is_file():raise RuntimeError("Windows speech provider is not installed")
        with self.lock:
            if self.engine.stopped() or (expected is not None and expected!=self.generation):raise RuntimeError("Local speech cancelled or stopped")
            if self.proc is not None:raise RuntimeError("Local speech operation already running")
            stamp=self.generation
            env={"SystemRoot":str(exe.parents[3]),"WINDIR":str(exe.parents[3]),"TEMP":os.environ.get("TEMP",str(self.engine.root)), "TMP":os.environ.get("TMP",os.environ.get("TEMP",str(self.engine.root)))}
            # Fixed executable and source. Text/WAV goes only over bounded stdin.
            self.proc=subprocess.Popen([str(exe),"-NoLogo","-NoProfile","-NonInteractive","-Command",SCRIPT],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            proc=self.proc
        try:
            try: out,_=proc.communicate(json.dumps(data,ensure_ascii=False).encode("utf-8"),timeout=18)
            except subprocess.TimeoutExpired:
                proc.kill();proc.communicate();raise RuntimeError("Local speech time limit reached")
            with self.lock:
                if stamp!=self.generation or self.engine.stopped():raise RuntimeError("Local speech cancelled")
                if proc.returncode or len(out)>3_000_000:raise RuntimeError("Windows offline speech failed")
                try:return json.loads(out.decode("utf-8-sig"))
                except (ValueError,UnicodeError) as exc:raise RuntimeError("Invalid native speech response") from exc
        finally:
            with self.lock:
                if self.proc is proc:self.proc=None
    def inventory(self,expected=None):
        if os.name!="nt":return {"available":False,"voices":[],"recognizers":[]}
        result=self.run({"operation":"inventory"},expected)
        return {"available":True,"voices":result.get("voices",[]),"recognizers":result.get("recognizers",[])}
    def appearance(self):
        with self.engine.tx() as c:
            row=c.execute("SELECT data FROM chat_profile WHERE id=1").fetchone()
            profile=json.loads(self.engine.dec(row["data"])) if row else {}
            a=profile.get("appearance",{})
            return {"avatar":a.get("avatar","orbit"),"voice":a.get("voice","")}
    def set_appearance(self,avatar,voice,confirm):
        if not confirm or avatar not in AVATARS:raise ValueError("Confirm exact appearance settings")
        stamp=self.stamp()
        if voice and voice not in {x["name"] for x in self.inventory(stamp)["voices"]}:raise ValueError("Choose an installed offline voice")
        with self.lock, self.engine.tx() as c:
            if stamp!=self.generation or self.engine._stopped(c):raise RuntimeError("Emergency stop active")
            row=c.execute("SELECT data FROM chat_profile WHERE id=1").fetchone()
            data=json.loads(self.engine.dec(row["data"])) if row else {"name":"","language":"Hinglish","timezone":"UTC"}
            data["appearance"]={"avatar":avatar,"voice":voice}
            c.execute("INSERT INTO chat_profile VALUES(1,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",(self.engine.enc(json.dumps(data)),))
            self.engine._event(c,"appearance_updated","Local avatar and offline voice preference saved.")
        return {"avatar":avatar,"voice":voice}
    def synthesize(self,text,confirm):
        if not confirm:raise ValueError("Explicitly approve local speech generation")
        text=safe_text(text)
        if len(text)>250:raise ValueError("Speech text limited to 250 characters")
        stamp=self.stamp()
        v=self.appearance()["voice"]
        if not v:raise ValueError("Choose an installed offline voice first")
        result=self.run({"operation":"synthesize","voice":v,"text":text},stamp)
        try: raw=base64.b64decode(result["wav"],validate=True)
        except (ValueError,KeyError) as exc:raise RuntimeError("Invalid native audio response") from exc
        receipt=wav_receipt(raw)
        return {**receipt,"wav":base64.b64encode(raw).decode("ascii"),"provider":"windows_offline","played":False}
    def transcribe(self,encoded,recognizer,confirm,consent_attested):
        if not confirm or not consent_attested:raise ValueError("Confirm local WAV transcription and attest consent of everyone recorded")
        if len(encoded)>2_666_668:raise ValueError("Audio too large")
        try: raw=base64.b64decode(encoded,validate=True)
        except ValueError as exc:raise ValueError("Invalid base64 WAV") from exc
        receipt=wav_receipt(raw)
        stamp=self.stamp()
        if recognizer not in {x["id"] for x in self.inventory(stamp)["recognizers"]}:raise ValueError("Choose an installed offline recognizer")
        result=self.run({"operation":"transcribe","recognizer":recognizer,"wav":encoded},stamp)
        text=result.get("text","")
        # Never return a potential secret to the browser or store transcripts.
        if text:
            try:text=safe_text(text)
            except ValueError:raise RuntimeError("Transcript may contain sensitive information; not retained")
        confidence=float(result.get("confidence",0))
        if not 0<=confidence<=1:raise RuntimeError("Invalid recognition confidence")
        return {**receipt,"text":text,"confidence":confidence,"recognized":bool(text),"provider":"windows_offline","stored":False}

class AppearanceRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    avatar:str=Field(max_length=20)
    voice:str=Field(max_length=120)
    confirm:bool=Field(strict=True)
class SpeakRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    text:str=Field(min_length=1,max_length=250)
    confirm:bool=Field(strict=True)
class TranscribeRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    wav:str=Field(max_length=2_666_668)
    recognizer:str=Field(max_length=160)
    confirm:bool=Field(strict=True)
    consent_attested:bool=Field(default=False,strict=True)
def install_speech(app,service,auth,call):
    @app.get("/api/speech/inventory",dependencies=[Depends(auth)])
    def inventory():return call(service.inventory)
    @app.get("/api/profile/appearance",dependencies=[Depends(auth)])
    def appearance():return call(service.appearance)
    @app.post("/api/profile/appearance",dependencies=[Depends(auth)])
    def update(req:AppearanceRequest):return call(service.set_appearance,req.avatar,req.voice,req.confirm)
    @app.post("/api/speech/synthesize",dependencies=[Depends(auth)])
    def speak(req:SpeakRequest):return call(service.synthesize,req.text,req.confirm)
    @app.post("/api/speech/transcribe",dependencies=[Depends(auth)])
    def transcribe(req:TranscribeRequest):return call(service.transcribe,req.wav,req.recognizer,req.confirm,req.consent_attested)
    @app.post("/api/speech/cancel",dependencies=[Depends(auth)])
    def cancel():
        service.invalidate()
        return {"cancelled":True}
