"""Owner-pinned, credential-backed exact REST reads over private loopback TLS.

No proxy, DNS, redirect, arbitrary URLs, writes, credential export or model access.
The owner must independently provision the exact endpoint/pin/auth account in
Windows DPAPI. Certificate bytes are verified before the credential is sent.
"""
from __future__ import annotations
import hashlib,hmac,http.client,json,re,ssl,time
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from .credential_vault import VaultError

MAX_BODY=16384
MAX_FIELDS=12
RESERVED_PORTS={8765,8779,8780,8781,8782,8783,8784,18083,18084,18085,18086,18087,18787,11434}
SECRET_NAMES=re.compile(r'(?i)(secret|password|credential|token|authorization|api.?key|cookie|session|private.?key)')

class LocalRestError(RuntimeError):pass
class RestScope(BaseModel):
    model_config=ConfigDict(extra='forbid')
    grant_id:str=Field(pattern=r'^[0-9a-f]{32}$')
    port:int=Field(strict=True,ge=1024,le=65535)
    path:str=Field(min_length=6,max_length=96)
    certificate_sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
    auth_header:Literal['bearer','api_key']='api_key'
    fields:dict[str,Literal['string','integer','boolean','null']]=Field(min_length=1,max_length=MAX_FIELDS)
class RestApproved(RestScope):
    approval_token:str=Field(min_length=32,max_length=80)

def bound_scope(req):
    if req.port in RESERVED_PORTS or not re.fullmatch(r'/api/[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+){0,4}',req.path):
        raise LocalRestError('Only an exact private HTTPS API route on a non-reserved port is supported')
    if not 1<=len(req.fields)<=MAX_FIELDS or any(not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,31}',k) or SECRET_NAMES.search(k) for k in req.fields):
        raise LocalRestError('Invalid reviewed response fields')
    target=f'https://127.0.0.1:{req.port}{req.path}'
    account=f'{target}#sha256={req.certificate_sha256};auth={req.auth_header}'
    return (req.grant_id,req.port,req.path,req.certificate_sha256,req.auth_header,tuple(sorted(req.fields.items())),account)

def read(vault,scope,should_abort):
    gid,port,path,pin,auth,fields,account=scope
    secret=vault._read_for_adapter(gid,'rest',account,'rest.read')
    if not re.fullmatch(r'[A-Za-z0-9._~+/-]{16,256}={0,2}',secret):
        raise LocalRestError('Credential type unsupported')
    if should_abort():raise LocalRestError('Read cancelled')
    deadline=time.monotonic()+8
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);context.check_hostname=False;context.verify_mode=ssl.CERT_NONE
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    conn=http.client.HTTPSConnection('127.0.0.1',port,timeout=3,context=context)
    resp=None
    try:
        conn.connect()
        got=hashlib.sha256(conn.sock.getpeercert(binary_form=True)).hexdigest()
        if not hmac.compare_digest(got,pin):raise LocalRestError('Exact certificate pin mismatch; no credential dispatched')
        if should_abort():raise LocalRestError('Read cancelled')
        # No user-controlled header names or Host, and no credentials in URL.
        headers={'Accept':'application/json','Accept-Encoding':'identity','Connection':'close'}
        headers['Authorization' if auth=='bearer' else 'X-API-Key']='Bearer '+secret if auth=='bearer' else secret
        conn.request('GET',path,headers=headers)
        resp=conn.getresponse()
        if resp.status!=200 or resp.getheader('Content-Type','').split(';',1)[0].strip().lower()!='application/json' or resp.getheader('Content-Encoding','identity').lower()!='identity':
            raise LocalRestError('REST response denied or invalid')
        length=resp.getheader('Content-Length')
        # Do not accept chunked/unbounded streams; known-length responses only.
        if length is None or not length.isdecimal() or not 1<=int(length)<=MAX_BODY or resp.getheader('Transfer-Encoding'):
            raise LocalRestError('REST response size not accepted')
        body=bytearray()
        while len(body)<int(length):
            if should_abort() or time.monotonic()>=deadline:raise LocalRestError('Read cancelled or timed out')
            chunk=resp.read1(min(1024,int(length)-len(body)))
            if not chunk:raise LocalRestError('Truncated response')
            body.extend(chunk)
        if should_abort():raise LocalRestError('Read cancelled')
        if secret.encode() in body:raise LocalRestError('Credential-like response rejected')
        def unique(pairs):
            obj={}
            for key,val in pairs:
                if key in obj:raise LocalRestError('Duplicate JSON field')
                obj[key]=val
            return obj
        value=json.loads(body.decode('utf-8'),object_pairs_hook=unique)
        if not isinstance(value,dict) or set(value)!=set(dict(fields)):raise LocalRestError('REST response schema mismatch')
        for name,kind in fields:
            v=value[name]
            if kind=='string':
                if not isinstance(v,str) or len(v)>256 or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in v) or secret in v:
                    raise LocalRestError('REST response string invalid')
            elif kind=='integer':
                if type(v) is not int or abs(v)>10**12:raise LocalRestError('REST response integer invalid')
            elif kind=='boolean':
                if type(v) is not bool:raise LocalRestError('REST response boolean invalid')
            elif v is not None:raise LocalRestError('REST response null invalid')
        if should_abort() or not hmac.compare_digest(vault._read_for_adapter(gid,'rest',account,'rest.read'),secret):
            raise LocalRestError('Read revoked or cancelled')
        return {'provider':'rest','status':'fetched','operation':'GET exact structured JSON','source':f'https://127.0.0.1:{port}{path}','data':value,'certificate_verified':True,'schema_verified':True,'credential_exposed':False,'read_only':True,'untrusted_content':True,'network_used':True}
    except (OSError,http.client.HTTPException,ValueError,UnicodeError,RecursionError):
        raise LocalRestError('Pinned local REST unavailable or invalid') from None
    finally:
        if resp is not None:resp.close()
        conn.close()
