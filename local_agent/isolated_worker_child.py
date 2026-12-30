"""Fixed private-pipe worker. No credentials, paths, sockets or model execution."""
from __future__ import annotations
import base64,hashlib,json,os,sys

MAX_ARTIFACT=1024*1024
MAX_INPUT=2*MAX_ARTIFACT

def compute(request):
    if not isinstance(request,dict) or set(request)!={'role','payload','challenge'}:raise ValueError('Invalid request')
    challenge=request['challenge'];role=request['role'];payload=request['payload']
    if not isinstance(challenge,str) or len(challenge)!=32 or any(ch not in '0123456789abcdef' for ch in challenge) or not isinstance(payload,dict):raise ValueError('Invalid request')
    if role=='checklist_builder' and set(payload)=={'items'}:
        items=payload['items']
        if not isinstance(items,list) or not 1<=len(items)<=20 or any(not isinstance(v,str) or not v.strip() or len(v)>2000 for v in items) or sum(map(len,items))>4000:raise ValueError('Invalid checklist')
        result={'checklist':[{'number':i,'item':v,'done':False} for i,v in enumerate(items,1)]}
    elif role=='artifact_verifier' and set(payload)=={'bytes_base64'}:
        data=base64.b64decode(payload['bytes_base64'],validate=True)
        if len(data)>MAX_ARTIFACT:raise ValueError('Artifact exceeds worker limit')
        result={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    else:raise ValueError('Unsupported fixed worker role')
    return {'challenge':challenge,'pid':os.getpid(),'result':result}

def main():
    try:
        data=sys.stdin.buffer.read(MAX_INPUT+1)
        if len(data)>MAX_INPUT:raise ValueError('Input exceeds limit')
        value=compute(json.loads(data));out=json.dumps(value,ensure_ascii=True,separators=(',',':')).encode()
        if len(out)>65536:raise ValueError('Output exceeds limit')
        sys.stdout.buffer.write(out);sys.stdout.buffer.flush();return 0
    except (ValueError,TypeError,KeyError,UnicodeError):return 1
if __name__=='__main__':raise SystemExit(main())
