"""Bounded async streaming from fixed, opt-in local model endpoints."""
import json
import time
import httpx
from .engine import safe_text
from .llama import configured_key, configured_port
from .model_boundary import instruction,reject_secret,reject_tool_output,SecretStreamGuard
from .model_budget import effective_budget,reject_excess_tokens,bounded_await

async def model_stream(provider, model, prompt, transport=None):
    prompt=safe_text(prompt)
    policy=instruction()
    budget=effective_budget(provider,streaming=True,prompt=prompt)
    deadline=time.monotonic()+budget.seconds
    guard=SecretStreamGuard(None)
    if provider=='llama.cpp':
        url=f'http://127.0.0.1:{configured_port()}/v1/chat/completions'
        key=configured_key();reject_secret(prompt,key);guard=SecretStreamGuard(key)
        headers={'Authorization':'Bearer '+key}
        payload={'model':model,'messages':[{'role':'system','content':policy},{'role':'user','content':prompt}],'stream':True,'stream_options':{'include_usage':True},'max_tokens':budget.tokens,'temperature':0.2}
    elif provider=='ollama':
        url='http://127.0.0.1:11434/api/generate';headers={}
        payload={'model':model,'system':policy,'prompt':prompt,'stream':True,'options':{'num_predict':budget.tokens}}
    else: raise ValueError('Unsupported local model provider')
    total=0; buffered=b''; done=False; chars=0
    async with httpx.AsyncClient(timeout=httpx.Timeout(budget.seconds,connect=min(3,budget.seconds)),trust_env=False,follow_redirects=False,transport=transport) as client:
        response=await bounded_await(client.send(client.build_request('POST',url,headers=headers,json=payload),stream=True),budget,deadline)
        try:
            response.raise_for_status()
            budget.check(deadline)
            iterator=response.aiter_bytes()
            while True:
                budget.check(deadline)
                try:chunk=await bounded_await(anext(iterator),budget,deadline)
                except StopAsyncIteration:break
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
                    budget.check(deadline)
                    reject_excess_tokens(packet,provider,budget)
                    reject_tool_output(packet)
                    if provider=='llama.cpp':
                        choices=packet.get('choices')
                        if not isinstance(choices,list):raise RuntimeError('Invalid model stream')
                        if not choices:continue
                        item=choices[0]
                        if not isinstance(item,dict):raise RuntimeError('Invalid model stream')
                        reject_tool_output(item)
                        delta=item.get('delta',{})
                        if not isinstance(delta,dict) or delta.get('tool_calls') or delta.get('function_call'):raise RuntimeError('Tool output rejected')
                        part=delta.get('content') or ''
                    else:
                        part=packet.get('response','');done=packet.get('done') is True
                    if not isinstance(part,str) or any(0xD800<=ord(ch)<=0xDFFF for ch in part):raise RuntimeError('Invalid text delta')
                    chars+=len(part)
                    if chars>2000:raise RuntimeError('Local stream text too large')
                    safe_part=guard.feed(part)
                    if safe_part:yield safe_part
                    if done:break
                if done:break
                if len(buffered)>32768:raise RuntimeError('Oversized frame')
        finally:await response.aclose()
    if not done:raise RuntimeError('Incomplete local model stream')
    remainder=guard.finish()
    if remainder:yield remainder
