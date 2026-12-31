"""Optional pinned native local semantic workers; no remote inference."""
from __future__ import annotations

import hashlib,json,math,os,re,secrets,socket,stat,subprocess,tempfile,threading,time
from pathlib import Path
from dataclasses import dataclass
from zipfile import ZipFile
import httpx
from .model_budget import embedding_usage

MODEL_NAME="all-MiniLM-L6-v2-Q8_0.gguf"
MODEL_BYTES=25282528
MODEL_SHA="ff33740b2eebbd62607d00b92b5b2d72bcff62cdc742bcd506ca0e574bb8e1c3"
MODEL_URL="https://huggingface.co/Mozilla/all-MiniLM-L6-v2-GGUF/resolve/d5af1fc4fa1fd5d247bde5b55610174c9586e4cd/"+MODEL_NAME
RUNTIME_NAME="llama-b13815-bin-win-cpu-x64.zip"
RUNTIME_BYTES=27823951
RUNTIME_SHA="2c92dcb51639d40a952dacadcb2b14f92a65e2521663626fe9dc83024a391f71"
ALIAS="paos-minilm"
MIN_RAM=1024*1024*1024

@dataclass(frozen=True)
class NativeProfile:
    name: str
    filename: str
    size: int
    digest: str
    url: str
    alias: str
    receipt_model: str
    provider: str
    dimensions: int
    pooling: str
    min_ram: int
    memory_cap: int
    context: int
    batch: int
    deadline: int
    query_instruction: str = ""

MINILM=NativeProfile("minilm",MODEL_NAME,MODEL_BYTES,MODEL_SHA,MODEL_URL,ALIAS,
    "Mozilla/all-MiniLM-L6-v2-GGUF:Q8_0","local_minilm",384,"mean",MIN_RAM,
    256*1024**2,512,4,40)
QWEN3=NativeProfile("qwen3-embedding-0.6b","Qwen3-Embedding-0.6B-Q8_0.gguf",
    639150592,"06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439",
    "https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/resolve/d20cf9c16f82914a21dbd9c645f56895fb1d7750/Qwen3-Embedding-0.6B-Q8_0.gguf",
    "paos-qwen3-embedding","Qwen/Qwen3-Embedding-0.6B-GGUF:Q8_0","local_qwen3_embeddings",
    1024,"last",2560*1024**2,1536*1024**2,1024,1,90,
    "Instruct: Retrieve relevant project document excerpts that answer the query.\nQuery: ")
PROFILES={profile.name:profile for profile in (MINILM,QWEN3)}
_SLOT=threading.BoundedSemaphore(1)

def configured_profile():
    value=os.getenv("PERSONAL_AGENT_NATIVE_EMBED_PROFILE","").strip()
    if value and value not in PROFILES:raise RuntimeError("Unknown fixed native embedding profile")
    return PROFILES[value or MINILM.name]

def _input_batches(profile,query,texts):
    values=[profile.query_instruction+query,*texts]
    # Conservative byte-fallback token bound for the bounded Qwen context.
    # Never quietly truncate multilingual text to fit a smaller context.
    if profile is QWEN3 and any(len(value.encode("utf-8"))>profile.context-64 for value in values):
        raise ValueError("Qwen embedding text exceeds bounded context; use shorter indexed chunks")
    return [values[start:start+profile.batch] for start in range(0,len(values),profile.batch)]

def _regular(path):
    info=path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_nlink==1 and not getattr(info,"st_file_attributes",0)&0x400

def _copy_verified(source,dest,size,digest,check):
    if not _regular(source) or source.stat().st_size!=size:raise ValueError("Pinned local model asset unavailable")
    before=source.stat();hasher=hashlib.sha256();count=0
    flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)
    fd=os.open(source,flags)
    try:
        current=os.fstat(fd)
        if (before.st_dev,before.st_ino)!=(current.st_dev,current.st_ino) or current.st_nlink!=1 or current.st_size!=size:raise ValueError("Pinned asset identity changed")
        with os.fdopen(fd,"rb",closefd=False) as src,dest.open("xb") as out:
            for chunk in iter(lambda:src.read(256*1024),b""):
                check();count+=len(chunk)
                if count>size:raise ValueError("Unexpected asset size")
                hasher.update(chunk);out.write(chunk)
    finally:os.close(fd)
    if count!=size or hasher.hexdigest()!=digest:raise ValueError("Pinned asset digest changed")

def _runtime(archive,dest,check):
    dest.mkdir()
    with ZipFile(archive) as z:
        entries=z.infolist()
        if len(entries)!=52 or sum(x.file_size for x in entries)>75*1024*1024:raise ValueError("Unexpected verified runtime archive layout")
        names=set()
        for i in entries:
            name=i.filename
            if (not re.fullmatch(r"[A-Za-z0-9._-]+",name) or name in (".","..") or i.is_dir() or
                stat.S_ISLNK(i.external_attr>>16) or name.casefold() in names or i.flag_bits&1):
                raise ValueError("Unsafe runtime archive member")
            names.add(name.casefold())
            if name!="llama-server.exe" and not name.endswith(".dll"):continue
            check();body=z.read(i)
            if len(body)!=i.file_size or not body.startswith(b"MZ"):raise ValueError("Invalid runtime binary")
            (dest/name).write_bytes(body)
    exe=dest/"llama-server.exe"
    if not _regular(exe) or not (dest/"llama-server-impl.dll").is_file():raise ValueError("Embedding server unavailable")
    return exe

def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0));return s.getsockname()[1]

def _owned(proc,check,deadline):
    check()
    if proc.poll() is not None:raise RuntimeError("Local MiniLM worker exited unexpectedly")
    if time.monotonic()>=deadline:raise RuntimeError("Local MiniLM deadline exceeded")

def _json(client,method,url,proc,check,deadline,payload=None):
    _owned(proc,check,deadline)
    with client.stream(method,url,json=payload,timeout=min(6,max(.1,deadline-time.monotonic()))) as response:
        if response.status_code!=200:raise RuntimeError("Local MiniLM response unsuccessful")
        if response.headers.get("content-encoding","identity").lower()!="identity":raise RuntimeError("Unexpected encoded MiniLM response")
        raw=bytearray()
        for chunk in response.iter_raw(chunk_size=8192):
            _owned(proc,check,deadline)
            if len(raw)+len(chunk)>262144:raise RuntimeError("Embedding response exceeded bound")
            raw.extend(chunk)
    result=json.loads(raw)
    if not isinstance(result,dict):raise ValueError("Invalid MiniLM response")
    return result

def _ready(client,url,proc,check,deadline):
    """A temporary loopback collision must never buffer an unbounded health body."""
    _owned(proc,check,deadline)
    with client.stream("GET",url,timeout=.5) as response:
        if response.status_code!=200:return False
        if response.headers.get("content-encoding","identity").lower()!="identity":raise RuntimeError("Unexpected encoded MiniLM readiness")
        body=bytearray()
        for chunk in response.iter_raw(chunk_size=4096):
            _owned(proc,check,deadline)
            if len(body)+len(chunk)>4096:raise RuntimeError("MiniLM readiness body exceeded bound")
            body.extend(chunk)
    try:parsed=json.loads(body)
    except (ValueError,UnicodeError):return False
    return isinstance(parsed,dict) and parsed.get("status")=="ok"

def _cleanup(proc,close_job):
    # The global worker slot is not released if OS process exit cannot be
    # established. Closing a job with KILL_ON_JOB_CLOSE terminates only its
    # actual owned child; no unrelated server is ever stopped.
    if close_job is not None:close_job()
    if proc is not None and proc.poll() is None:
        try:proc.wait(timeout=.5)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait(timeout=3)
    if proc is not None and proc.poll() is None:raise RuntimeError("Owned MiniLM worker exit not confirmed")

def _vectors(result,count,profile=MINILM):
    if result.get("model")!=profile.alias:raise ValueError("Native embedding model identity mismatch")
    data=result.get("data")
    if not isinstance(data,list) or len(data)!=count:raise ValueError("Unexpected embedding count")
    vectors={}
    for entry in data:
        if not isinstance(entry,dict) or type(entry.get("index")) is not int or not 0<=entry["index"]<count or entry["index"] in vectors:
            raise ValueError("Invalid embedding index")
        v=entry.get("embedding")
        if not isinstance(v,list) or len(v)!=profile.dimensions or any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>1e9 for x in v):
            raise ValueError("Invalid MiniLM vector")
        norm=math.sqrt(sum(x*x for x in v))
        if norm<=0 or not math.isfinite(norm):raise ValueError("Invalid MiniLM norm")
        vectors[entry["index"]]=[x/norm for x in v]
    return [vectors[i] for i in range(count)]

def similarity(root,query,texts,check,*,profile=MINILM):
    if not isinstance(profile,NativeProfile) or profile is not PROFILES.get(profile.name):raise ValueError("Unknown fixed native embedding profile")
    if os.name!="nt":raise RuntimeError("Pinned portable native embedding worker supports Windows x64 only")
    from .resource_report import system_memory
    available=system_memory().get("available_bytes")
    if type(available) is not int or available<profile.min_ram:raise RuntimeError("Local native embedding deferred by physical RAM guard")
    if not 1<=len(texts)<=64 or not isinstance(query,str) or len(query)>200 or any(not isinstance(t,str) or not 1<=len(t)<=600 for t in texts):
        raise ValueError("Native embedding query/chunk scope invalid")
    batches=_input_batches(profile,query,texts)
    root=Path(root).absolute()
    if not root.is_dir() or root.resolve()!=root or getattr(root.lstat(),"st_file_attributes",0)&0x400:
        raise RuntimeError("Pinned MiniLM model not installed in local app scope")
    if not _SLOT.acquire(blocking=False):raise RuntimeError("Another MiniLM worker is active or cleanup unconfirmed")
    release_slot=True
    try:
        with tempfile.TemporaryDirectory(prefix="minilm-worker-") as temp:
            folder=Path(temp)
            model=folder/profile.filename;archive=folder/RUNTIME_NAME
            _copy_verified(root/profile.filename,model,profile.size,profile.digest,check)
            _copy_verified(root/RUNTIME_NAME,archive,RUNTIME_BYTES,RUNTIME_SHA,check)
            exe=_runtime(archive,folder/"bin",check)
            check()
            measured=system_memory().get("available_bytes")
            if type(measured) is not int or measured<profile.min_ram:raise RuntimeError("Local native embedding deferred by physical RAM guard")
            port=_port();base=f"http://127.0.0.1:{port}"
            key=secrets.token_urlsafe(32);key_file=folder/"model.access"
            fd=os.open(key_file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w",encoding="ascii") as f:f.write(key+"\n")
            env={k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
            arguments=[str(exe),"--host","127.0.0.1","--port",str(port),"--model",str(model),"--alias",profile.alias,
                       "--embedding","--pooling",profile.pooling,"--ctx-size",str(profile.context),
                       "--batch-size",str(profile.context),"--ubatch-size",str(profile.context),
                       "--threads","1","--parallel","1","--n-gpu-layers","0","--api-key-file",str(key_file)]
            proc=None;close_job=None
            try:
                proc=subprocess.Popen(arguments,cwd=exe.parent,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                from .windows_ocr import _limit_child
                close_job=_limit_child(proc,memory_limit=profile.memory_cap)
                deadline=time.monotonic()+profile.deadline
                with httpx.Client(trust_env=False,follow_redirects=False,headers={"Authorization":"Bearer "+key,"Accept-Encoding":"identity"}) as client:
                    while True:
                        _owned(proc,check,deadline)
                        try:
                            if _ready(client,base+"/health",proc,check,deadline):break
                        except httpx.HTTPError:pass
                        time.sleep(.15)
                    catalog=_json(client,"GET",base+"/v1/models",proc,check,deadline)
                    if not any(isinstance(m,dict) and m.get("id")==profile.alias for m in catalog.get("data",[])):
                        raise ValueError("Owned MiniLM model alias unavailable")
                    # The per-query worker receives only the selected project's verified
                    # chunks, via private authenticated loopback. No document text is
                    # placed in command arguments, file logs, or persisted model state.
                    vectors=[];usage_packets=[]
                    for batch in batches:
                        result=_json(client,"POST",base+"/v1/embeddings",proc,check,deadline,{"model":profile.alias,"input":batch,"encoding_format":"float"})
                        vectors.extend(_vectors(result,len(batch),profile))
                        usage_packets.append({"usage":result.get("usage")})
                    check()
                with model.open("rb") as f:
                    if hashlib.file_digest(f,"sha256").hexdigest()!=profile.digest:raise ValueError("Local native embedding asset changed")
                needle=vectors[0];scores=[sum(a*b for a,b in zip(needle,v)) for v in vectors[1:]]
                receipt={"model":profile.receipt_model,"profile":profile.name,"digest":profile.digest,"runtime_digest":RUNTIME_SHA,
                         "dimensions":profile.dimensions,"provider":profile.provider,"source_chunks":len(texts),"worker_pid":proc.pid,
                         "offline_inference":True,"token_usage":embedding_usage("llama.cpp",usage_packets)}
            finally:
                try:_cleanup(proc,close_job)
                except Exception:
                    # Refuse further workers until app restart / verified cleanup.
                    release_slot=False
                    raise RuntimeError("Owned MiniLM worker cleanup unconfirmed") from None
            check();return scores,{**receipt,"worker_exit_verified":True}
    finally:
        if release_slot:_SLOT.release()
