"""Exact reviewed stdlib commands for pasted source/JSON, never arbitrary execution."""
from __future__ import annotations
import argparse
import hashlib
import hmac
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import time

MAX_INPUT=32768
MAX_OUTPUT=262144
MAX_EXECUTABLE=64*1024*1024
TTL=120
TIMEOUT=8.0
OPERATIONS={"python.syntax":"python -I -S -B fixed py_compile (compile only, never import or execute submitted source)",
            "json.format":"python -I -S -B -m json.tool input.json (format only)"}
_COMPILE="import py_compile,sys; py_compile.compile('input.py',cfile='compiled.pyc',doraise=True,invalidation_mode=py_compile.PycInvalidationMode.CHECKED_HASH); print('syntax passed; source was not executed')"


def _sha(raw):return hashlib.sha256(raw).hexdigest()
def _json(value):return json.dumps(value,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()
def _plain(path,*,single_link=True):
    st=path.lstat()
    if not stat.S_ISREG(st.st_mode) or (single_link and st.st_nlink!=1) or getattr(st,"st_file_attributes",0)&0x400:
        raise ValueError("Unsafe private command file")
    return st

def _interpreter():
    # Never accept a caller-supplied executable, PATH lookup, launcher, or shell.
    original=Path(sys._base_executable if os.name=="nt" and sys.prefix!=sys.base_prefix else sys.executable)
    path=original.resolve(strict=True)
    st=_plain(path,single_link=False)
    if not 0<st.st_size<=MAX_EXECUTABLE:raise ValueError("Trusted runtime size outside bound")
    digest=hashlib.sha256()
    with path.open("rb") as f:
        actual=os.fstat(f.fileno())
        if (actual.st_dev,actual.st_ino,actual.st_size,actual.st_mtime_ns)!=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns):
            raise ValueError("Trusted runtime identity changed")
        total=0
        for chunk in iter(lambda:f.read(65536),b""):
            total+=len(chunk)
            if total>st.st_size:raise ValueError("Trusted runtime size changed")
            digest.update(chunk)
        if total!=st.st_size:raise ValueError("Trusted runtime size changed")
    after=_plain(path,single_link=False)
    if (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)!=(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns):
        raise ValueError("Trusted runtime identity changed")
    return str(path),digest.hexdigest(),st.st_size

def _request(payload):
    if type(payload) is not dict or set(payload)!={"operation","text"} or type(payload["operation"]) is not str or payload["operation"] not in OPERATIONS or type(payload["text"]) is not str:
        raise ValueError("Expected only an allowlisted operation and pasted text")
    raw=payload["text"].encode("utf-8",errors="strict")
    if not 1<=len(raw)<=MAX_INPUT:raise ValueError("Pasted input outside byte bound")
    return payload["operation"],raw

def _new(path,data):
    with path.open("xb") as f:f.write(data);f.flush();os.fsync(f.fileno())

def _read(path,limit):
    st=_plain(path)
    if st.st_size>limit:raise ValueError("Private command output exceeds bound")
    with path.open("rb") as f:
        actual=os.fstat(f.fileno())
        if (actual.st_dev,actual.st_ino,actual.st_size,actual.st_nlink)!=(st.st_dev,st.st_ino,st.st_size,1):raise ValueError("Private file changed")
        raw=f.read(limit+1)
    if len(raw)!=st.st_size:raise ValueError("Private file changed")
    return raw


class ReviewedCommand:
    """One isolated terminal review session, no persistent grants or arbitrary paths."""
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.lock=threading.RLock();self.pending=None;self.stopped=threading.Event();self.active=None;self.running=False
    @property
    def active_pid(self):
        with self.lock:return self.active.pid if self.active is not None else None
    def preview(self,payload):
        with self.lock:
            self.pending=None
            if self.stopped.is_set() or self.running:raise ValueError("Command session stopped or busy")
            operation,raw=_request(payload);runtime=_interpreter()
            review={"operation":operation,"input":raw.decode(),"input_bytes":len(raw),"input_sha256":_sha(raw),
                    "command":OPERATIONS[operation],"executable_path":runtime[0],"executable_sha256":runtime[1],"executable_bytes":runtime[2],
                    "timeout_seconds":TIMEOUT,"output_limit_bytes_per_stream":MAX_OUTPUT,"expires_seconds":TTL,
                    "scratch":"new private temporary folder only","network_operation_allowed":False,"user_file_paths":False,"source_execution":False,
                    "general_os_sandbox":False,"challenge":secrets.token_hex(16),"executed":False}
            review["review_sha256"]=_sha(_json(review))
            self.pending=(review,self.clock()+TTL,operation,raw,runtime)
            return json.loads(_json(review))
    def cancel(self):
        with self.lock:
            self.pending=None;self.stopped.set()
    def run(self,review_sha256,confirm):
        with self.lock:
            pending,self.pending=self.pending,None
            if self.running or self.stopped.is_set() or not pending or self.clock()>=pending[1] or confirm is not True or not isinstance(review_sha256,str) or not re.fullmatch(r"[a-f0-9]{64}",review_sha256) or not hmac.compare_digest(pending[0]["review_sha256"],review_sha256):
                raise ValueError("Exact unexpired one-use review confirmation required")
            _,_,operation,raw,runtime=pending
            if _interpreter()!=runtime:raise ValueError("Reviewed runtime changed")
            self.running=True
        try:return self._run(operation,raw,runtime,review_sha256)
        finally:
            with self.lock:self.running=False;self.active=None
    def _run(self,operation,raw,runtime,review_sha256):
        state="completed";process=None;output=[bytearray(),bytearray()];overflow=threading.Event();threads=[]
        with tempfile.TemporaryDirectory(prefix="paos-reviewed-command-") as folder:
            root=Path(folder).resolve(strict=True)
            input_file=root/("input.py" if operation=="python.syntax" else "input.json")
            _new(input_file,raw)
            args=[runtime[0],"-I","-S","-B"]+(["-c",_COMPILE] if operation=="python.syntax" else ["-m","json.tool","input.json"])
            env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","LANG","LC_ALL"}}
            env.update({"TEMP":str(root),"TMP":str(root),"TMPDIR":str(root),"PYTHONUTF8":"1"})
            def drain(index,pipe):
                try:
                    while True:
                        chunk=pipe.read(4096)
                        if not chunk:return
                        if len(output[index])+len(chunk)>MAX_OUTPUT:overflow.set();return
                        output[index].extend(chunk)
                except OSError:overflow.set()
            try:
                with self.lock:
                    if self.stopped.is_set():raise ValueError("Session stopped before launch")
                    if _interpreter()!=runtime:raise ValueError("Reviewed runtime changed before launch")
                    process=subprocess.Popen(args,executable=runtime[0],cwd=root,env=env,stdin=subprocess.DEVNULL,
                                             stdout=subprocess.PIPE,stderr=subprocess.PIPE,shell=False,close_fds=True,
                                             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                    self.active=process
                threads=[threading.Thread(target=drain,args=(i,p),daemon=True) for i,p in enumerate((process.stdout,process.stderr))]
                for reader in threads:reader.start()
                deadline=time.monotonic()+TIMEOUT
                while process.poll() is None:
                    if self.stopped.is_set():state="cancelled";break
                    if overflow.is_set():state="output_limit";break
                    if time.monotonic()>=deadline:state="timeout";break
                    time.sleep(.02)
            except KeyboardInterrupt:
                self.cancel();state="cancelled"
            finally:
                if process is not None:
                    if process.poll() is None:
                        try:process.terminate()
                        except OSError:
                            if process.poll() is None:raise
                        try:process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            try:process.kill()
                            except OSError:
                                if process.poll() is None:raise
                            process.wait(timeout=2)
                    for reader in threads:reader.join(timeout=2)
                    for pipe in (process.stdout,process.stderr):pipe.close()
                    with self.lock:self.active=None
            if process is None or process.poll() is None or any(reader.is_alive() for reader in threads):
                raise RuntimeError("Owned child exit/output not verified")
            if self.stopped.is_set():state="cancelled"
            elif overflow.is_set():state="output_limit"
            stdout,stderr=map(bytes,output)
            if _read(input_file,MAX_INPUT)!=raw:raise RuntimeError("Reviewed input changed during command")
            artifact=None;success=False
            if state=="completed":
                if process.returncode==0:
                    if operation=="python.syntax":
                        bytecode=_read(root/"compiled.pyc",MAX_OUTPUT)
                        # Actual checked-hash pyc header must match exact source;
                        # never deserialize/import/execute the compiled output.
                        if len(bytecode)<16 or bytecode[:4]!=importlib.util.MAGIC_NUMBER or bytecode[4:8]!=b"\x03\x00\x00\x00" or bytecode[8:16]!=importlib.util.source_hash(raw):
                            raise RuntimeError("Compiler output does not match reviewed source")
                        if stdout.strip()!=b"syntax passed; source was not executed" or stderr:
                            raise RuntimeError("Compiler success receipt mismatch")
                        artifact={"sha256":_sha(bytecode),"bytes":len(bytecode),"checked_hash_matches_input":True,"retained":False}
                    else:
                        expected=json.dumps(json.loads(raw),ensure_ascii=True,indent=4)+"\n"
                        if stdout.decode("utf-8").replace("\r\n","\n")!=expected or stderr:
                            raise RuntimeError("JSON format output differs from independent parser")
                    success=True
                elif process.returncode==1 and stderr:state="failed"
                else:state="unexpected_exit"
            result={"operation":operation,"review_sha256":review_sha256,"input_sha256":_sha(raw),"executable_sha256":runtime[1],
                    "pid":process.pid,"independent_process":process.pid!=os.getpid(),"process_exited":True,"exit_code":process.returncode,
                    "state":state,"passed":success,"stdout":stdout.decode("utf-8",errors="replace"),"stderr":stderr.decode("utf-8",errors="replace"),
                    "stdout_sha256":_sha(stdout),"stderr_sha256":_sha(stderr),"output_complete":state in {"completed","failed"},
                    "compiled_temporary":artifact,"source_executed":False,"general_os_sandbox":False,"external_effects_requested":False}
        return {**result,"scratch_removed":not root.exists()}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.parse_args(argv)
    session=ReviewedCommand()
    try:
        print("Paste one JSON request (operation/text only), or stop:",flush=True)
        line=sys.stdin.readline(6*MAX_INPUT+200)
        if not line or line.strip()=="stop":session.cancel();return 0
        review=session.preview(json.loads(line));print(json.dumps(review,ensure_ascii=True),flush=True)
        print("Enter exact review SHA256 to execute the fixed command:",flush=True)
        receipt=session.run(sys.stdin.readline(80).strip(),True)
        print(json.dumps(receipt,ensure_ascii=True),flush=True)
        return 0 if receipt["passed"] else 2
    except (ValueError,RuntimeError,OSError,KeyboardInterrupt,RecursionError):
        session.cancel();print("Reviewed command refused or incomplete; no active process retained.",file=sys.stderr,flush=True);return 1
if __name__=="__main__":raise SystemExit(main())
