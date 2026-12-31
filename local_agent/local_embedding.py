"""Explicit local embedding providers. No automatic downloads, remote URL or heuristic vectors."""
from __future__ import annotations
import json
import math
import os
import re
import time
import httpx
from .model_budget import embedding_usage

ROOT="http://127.0.0.1:11434"
MAX_CHUNKS=64
MAX_RESPONSE=1024*1024
MODEL=re.compile(r"(?:nomic-embed-text|mxbai-embed-large|all-minilm|bge-m3|embeddinggemma|qwen3-embedding)(?::[A-Za-z0-9._-]{1,30})?\Z")


def configured_model():
    name=os.getenv("PERSONAL_AGENT_EMBED_MODEL","").strip()
    if not name:return None
    if os.getenv("PERSONAL_AGENT_NATIVE_EMBED_PROFILE","").strip():raise RuntimeError("Choose either one native embedding profile or an Ollama model")
    if not MODEL.fullmatch(name) or "cloud" in name.casefold():
        raise RuntimeError("Only explicitly installed approved local embedding model names")
    return name if ":" in name else name+":latest"


def _json(client,method,path,deadline,check,payload=None):
    check()
    remaining=deadline-time.monotonic()
    if remaining<=0:raise RuntimeError("Local embedding deadline expired")
    with client.stream(method,ROOT+path,json=payload,timeout=min(8,remaining)) as response:
        if response.status_code!=200:raise RuntimeError("Local embedding provider unavailable")
        raw=bytearray()
        for chunk in response.iter_bytes():
            check()
            if time.monotonic()>deadline or len(raw)+len(chunk)>MAX_RESPONSE:
                raise RuntimeError("Local embedding response exceeded bounds")
            raw.extend(chunk)
    try:obj=json.loads(raw)
    except (ValueError,UnicodeError) as error:raise RuntimeError("Invalid local embedding response") from error
    if type(obj) is not dict:raise RuntimeError("Invalid local embedding response")
    return obj


def _vectors(obj,count,model):
    if obj.get("model")!=model:
        raise RuntimeError("Local embedding model identity mismatch")
    array=obj.get("embeddings")
    if type(array) is not list or len(array)!=count:
        raise RuntimeError("Invalid embedding batch length")
    output=[]
    for vector in array:
        if type(vector) is not list or not 1<=len(vector)<=4096 or any(type(x) not in (float,int) or abs(x)>1e9 or not math.isfinite(x) for x in vector):
            raise RuntimeError("Invalid embedding vector")
        norm=math.sqrt(sum(x*x for x in vector))
        if not math.isfinite(norm) or norm<=0:raise RuntimeError("Invalid embedding norm")
        output.append([x/norm for x in vector])
    if len({len(v) for v in output})!=1:raise RuntimeError("Embedding dimension mismatch")
    return output


def similarity(query,texts,check,*,transport=None,minilm_root=None):
    model=configured_model()
    if model is None:
        if transport is not None or minilm_root is None:raise RuntimeError("Local embedding model not configured")
        from .minilm_embedding import similarity as local_similarity, configured_profile
        return local_similarity(minilm_root,query,texts,check,profile=configured_profile())
    if not 1<=len(texts)<=MAX_CHUNKS:raise RuntimeError("Semantic retrieval requires one to 64 indexed chunks")
    deadline=time.monotonic()+30
    with httpx.Client(trust_env=False,follow_redirects=False,transport=transport) as client:
        listing=_json(client,"GET","/api/tags",deadline,check)
        models=listing.get("models")
        if type(models) is not list:raise RuntimeError("Invalid local model catalog")
        matches=[m for m in models if type(m) is dict and m.get("name")==model and not m.get("remote_model") and not m.get("remote_host")]
        if len(matches)!=1 or not re.fullmatch(r"[a-f0-9]{64}",str(matches[0].get("digest",""))):
            raise RuntimeError("Configured local embedding model is not installed")
        digest=matches[0]["digest"]
        values=[query,*texts]; vectors=[];usage_packets=[]
        for start in range(0,len(values),8):
            batch=values[start:start+8]
            obj=_json(client,"POST","/api/embed",deadline,check,
                      {"model":model,"input":batch,"truncate":False,"keep_alive":0})
            vectors.extend(_vectors(obj,len(batch),model))
            usage_packets.append({key:obj[key] for key in ("prompt_eval_count","usage") if key in obj})
        # Local model must not change during query. No cross-model comparisons.
        listing=_json(client,"GET","/api/tags",deadline,check)
        models=listing.get("models")
        if type(models) is not list or not any(type(m) is dict and m.get("name")==model and m.get("digest")==digest and
                   not m.get("remote_model") and not m.get("remote_host") for m in models):
            raise RuntimeError("Local embedding model changed during retrieval")
    if len({len(v) for v in vectors})!=1:raise RuntimeError("Embedding dimension changed")
    check()
    needle=vectors[0]
    return [sum(a*b for a,b in zip(needle,v)) for v in vectors[1:]],{"model":model,"digest":digest,"dimensions":len(needle),"token_usage":embedding_usage("ollama",usage_packets)}
