"""Read-only official public Mastodon account metadata; no auth or social action."""
from __future__ import annotations
import json,re,time,httpx
URL="https://mastodon.social/api/v1/accounts/lookup"
def handle(value):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_]{1,30}",value):raise ValueError("Use one local mastodon.social username")
    return value

def read_public_account(account,should_abort,transport=None):
    account=handle(account)
    if should_abort():raise RuntimeError("Public profile read cancelled")
    raw=bytearray();deadline=time.monotonic()+12
    with httpx.Client(timeout=httpx.Timeout(8,connect=4),trust_env=False,follow_redirects=False,transport=transport) as client:
        with client.stream("GET",URL,params={"acct":account},headers={"Accept":"application/json","Accept-Encoding":"identity"}) as r:
            if r.status_code!=200 or r.headers.get("Content-Encoding","identity").lower()!="identity" or r.headers.get("Content-Type","").split(";",1)[0].lower()!="application/json":raise RuntimeError("Public profile API unavailable")
            for chunk in r.iter_bytes():
                if should_abort() or time.monotonic()>deadline or len(raw)+len(chunk)>65536:raise RuntimeError("Public profile response refused")
                raw.extend(chunk)
    result=json.loads(raw)
    if not isinstance(result,dict) or not isinstance(result.get("acct"),str) or result["acct"].casefold()!=account.casefold() or result.get("url")!="https://mastodon.social/@"+result["acct"] or type(result.get("locked")) is not bool or type(result.get("bot")) is not bool or should_abort():raise RuntimeError("Public profile identity mismatch")
    return {"provider":"mastodon","source":URL,"account":result["acct"],"profile_url":result["url"],"locked":result["locked"],"bot":result["bot"],"status":"fetched","network_used":True,"authenticated":False,"write_performed":False}
