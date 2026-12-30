
"""Authenticated local terminal client for bounded task review. No remote URL or shell."""
from __future__ import annotations
import argparse,json,re,stat,sys
from pathlib import Path
import httpx

ID=re.compile(r"[a-f0-9]{32}\Z")
HASH=re.compile(r"[a-f0-9]{64}\Z")

def _plain(path, directory=False):
    st=path.lstat()
    if path.is_symlink() or getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0):
        raise ValueError("Redirected access-token path refused")
    if directory and not stat.S_ISDIR(st.st_mode) or not directory and (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1):
        raise ValueError("Unexpected token path type")

def token_at(root):
    root=Path(root)
    if not root.is_absolute() or root.resolve()!=root:raise ValueError("Use an exact absolute data directory")
    _plain(root,True);path=root/"access.token";_plain(path)
    with path.open("rb") as handle: raw=handle.read(257)
    try: token=raw.decode("ascii").strip()
    except UnicodeError:raise ValueError("Local token unavailable") from None
    if len(raw)>256 or not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",token):raise ValueError("Local token unavailable")
    return token

class LocalTaskClient:
    def __init__(self,port,token):
        if type(port) is not int or not 1024<=port<=65535:raise ValueError("Invalid loopback port")
        self.base=f"http://127.0.0.1:{port}";self.token=token
    def request(self,path,method="GET",body=None):
        # Paths are fixed by individual command definitions; no arbitrary URL input.
        with httpx.Client(timeout=httpx.Timeout(15,connect=3),trust_env=False,follow_redirects=False) as client:
            with client.stream(method,self.base+path,headers={"Authorization":"Bearer "+self.token,"Accept":"application/json"},json=body) as r:
                if not 200<=r.status_code<300:raise RuntimeError(f"Local API rejected request ({r.status_code})")
                if not r.headers.get("content-type","").startswith("application/json"):raise RuntimeError("Unexpected local API response")
                raw=bytearray()
                for chunk in r.iter_bytes():
                    if len(raw)+len(chunk)>1024*1024:raise RuntimeError("Local response exceeded cap")
                    raw.extend(chunk)
                if self.token.encode() in raw:raise RuntimeError("Unsafe token in response")
                return json.loads(raw)
    def health(self):return self.request("/api/health")
    def list(self):return self.request("/api/autonomous/runs")
    def inspect(self,rid):return self.request("/api/autonomous/runs/"+validated(rid,ID))
    def queue_note(self,title,text):
        return self.request("/api/autonomous/runs","POST",{"title":title,"steps":[{"id":"note","tool":"create_note","args":{"text":text},"depends_on":[]}]})
    def queue_checklist(self,title,items):
        return self.request("/api/autonomous/runs","POST",{"title":title,"steps":[{"id":"checklist","tool":"checklist_builder","args":{"items":items},"depends_on":[]}]})
    def approve(self,rid,digest):return self.request("/api/autonomous/runs/"+validated(rid,ID)+"/approve","POST",{"plan_hash":validated(digest,HASH)})
    def cancel(self,rid):return self.request("/api/autonomous/runs/"+validated(rid,ID)+"/cancel","POST",{})
    def resources(self):return self.request("/api/resources")

def validated(value,pattern):
    if not pattern.fullmatch(value):raise ValueError("Invalid exact identifier")
    return value

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir",required=True,type=Path,help="exact owner-started preview data directory")
    parser.add_argument("--port",type=int,default=8782)
    sub=parser.add_subparsers(dest="action",required=True)
    for name in ("health","list","resources"):sub.add_parser(name)
    for name in ("inspect","cancel"):
        p=sub.add_parser(name);p.add_argument("run_id")
    p=sub.add_parser("queue-note");p.add_argument("--title",required=True);p.add_argument("--text",required=True)
    p=sub.add_parser("queue-checklist");p.add_argument("--title",required=True);p.add_argument("--item",action="append",required=True)
    p=sub.add_parser("approve");p.add_argument("run_id");p.add_argument("plan_hash");p.add_argument("--confirm-exact",action="store_true")
    args=parser.parse_args()
    try:
        # Explicit approval never inferred from queueing or listing.
        if args.action=="approve" and not args.confirm_exact:raise ValueError("Review exact plan and add --confirm-exact")
        client=LocalTaskClient(args.port,token_at(args.data_dir))
        if args.action=="queue-note":result=client.queue_note(args.title,args.text)
        elif args.action=="queue-checklist":result=client.queue_checklist(args.title,args.item)
        elif args.action=="approve":result=client.approve(args.run_id,args.plan_hash)
        elif args.action=="inspect":result=client.inspect(args.run_id)
        elif args.action=="cancel":result=client.cancel(args.run_id)
        else:result=getattr(client,args.action)()
        print(json.dumps(result,ensure_ascii=True,indent=2));return 0
    except (OSError,ValueError,RuntimeError,httpx.HTTPError):
        # Never echo exceptions that may contain credentials or response bodies.
        print("Local task request refused, unavailable or invalid. No credential displayed.",file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
