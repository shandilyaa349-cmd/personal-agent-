"""Bounded async streaming from fixed, opt-in local model endpoints."""
import json
import os
import httpx
from .engine import safe_text
from .llama import configured_key

async def model_stream(provider, model, prompt, transport=None):
    prompt=safe_text(prompt)
    instruction='Reply with helpful text only. Do not execute or claim actions or use tools.'
    if provider=='llama.cpp':
        port=os.getenv('PERSONAL_AGENT_STREAM_LLAMA_PORT','8081')
        if not port.isascii() or not port.isdecimal() or not 1024<=int(port)<=65535:raise ValueError('Invalid local stream port')
        url=f'http://127.0.0.1:{int(port)}/v1/chat/completions'
        headers={'Authorization':'Bearer '+configured_key()}
        payload={'model':model,'messages':[{'role':'system','content':instruction},{'role':'user','content':prompt}],'stream':True,'max_tokens':128,'temperature':0.2}
    elif provider=='ollama':
        url='http://127.0.0.1:11434/api/generate';headers={}
        payload={'model':model,'prompt':instruction+'\n'+prompt,'stream':True,'options':{'num_predict':128}}
    else: raise ValueError('Unsupported local model provider')
    total=0; buffered=b''; done=False; chars=0
    async with httpx.AsyncClient(timeout=httpx.Timeout(30,connect=3),trust_env=False,follow_redirects=False,transport=transport) as client:
        async with client.stream('POST',url,headers=headers,json=payload) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                total+=len(chunk)
                if total>131072: raise RuntimeError('Local stream too large')
                buffered+=chunk
                while b'\n' in buffered:
                    raw,buffered=buffered.split(b'\n',1);raw=raw.strip()
                    if not raw:continue
                    if provider=='llama.cpp':
                        if not raw.startswith(b'data:'):continue
                        raw=raw[5:].strip()
                        if raw==b'[DONE]':done=True;break
                    packet=json.loads(raw)
                    if not isinstance(packet,dict) or packet.get('error'):raise RuntimeError('Invalid model stream')
                    if provider=='llama.cpp':
                        choices=packet.get('choices')
                        if not isinstance(choices,list):raise RuntimeError('Invalid model stream')
                        if not choices:continue
                        item=choices[0]
                        if not isinstance(item,dict):raise RuntimeError('Invalid model stream')
                        delta=item.get('delta',{})
                        if not isinstance(delta,dict) or delta.get('tool_calls') or delta.get('function_call'):raise RuntimeError('Tool output rejected')
                        part=delta.get('content') or ''
                    else:
                        part=packet.get('response','');done=packet.get('done') is True
                    if not isinstance(part,str) or any(0xD800<=ord(ch)<=0xDFFF for ch in part):raise RuntimeError('Invalid text delta')
                    chars+=len(part)
                    if chars>2000:raise RuntimeError('Local stream text too large')
                    if part:yield part
                    if done:break
                if done:break
                if len(buffered)>32768:raise RuntimeError('Oversized frame')
    if not done:raise RuntimeError('Incomplete local model stream')
