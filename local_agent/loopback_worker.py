"""Standalone scoped loopback worker for an owner-established private SSH tunnel."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import getpass
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import threading
import time
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError
from .text_policy import safe_text


MAX_BODY=4096
ROUTES={"/queue","/approve","/inspect","/stop","/resume"}
ID=re.compile(r"[a-f0-9]{32}\Z")
HEX=re.compile(r"[a-f0-9]{64}\Z")


def raw(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def mac(key,*parts):
    return hmac.new(key,b"\0".join(parts),hashlib.sha256).hexdigest()


def key_value(text):
    if not HEX.fullmatch(text):raise ValueError("Use a generated 256-bit hex scoped worker key")
    return bytes.fromhex(text)


def plan(payload):
    if type(payload) is not dict or set(payload)!={"kind","text"} or payload["kind"] not in ("checksum","checklist") or type(payload["text"]) is not str:
        raise ValueError("Use exact bounded task schema")
    text=safe_text(payload["text"])
    if len(text)>500 or len(text.splitlines())>16:raise ValueError("Input exceeds task cap")
    return {"kind":payload["kind"],"text":text}


def execute(payload):
    payload=plan(payload)
    if payload["kind"]=="checksum":
        data=payload["text"].encode()
        return {"sha256":sha(data),"bytes":len(data)}
    return {"items":[{"number":i,"text":v,"done":False} for i,v in enumerate(payload["text"].splitlines(),1) if v.strip()]}


def secure_dir(path):
    path=Path(path)
    if not path.is_absolute() or path.resolve()!=path:raise ValueError("Use exact absolute dedicated worker directory")
    for parent in [path,*path.parents]:
        if not parent.exists():continue
        st=parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
            raise ValueError("Redirected directory refused")
    if not path.is_dir():raise ValueError("Create a dedicated private worker directory first")
    if path==Path.home() or len(path.parts)<4:raise ValueError("Broad data directory refused")
    marker=path/"worker.sqlite"
    # Permit SQLite's own plain rollover journal for interrupted transactions.
    for member in path.iterdir():
        if member.name not in {"worker.sqlite","worker.sqlite-journal"}:
            raise ValueError("Use only the dedicated worker directory")
        s=member.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or getattr(s,"st_file_attributes",0)&0x400:
            raise ValueError("Redirected database refused")
    return marker


class Store:
    def __init__(self,directory):
        self.path=secure_dir(directory)
        existing=self.path.exists()
        self.lock=threading.RLock()
        with self.tx() as c:
            marker=c.execute("PRAGMA application_id").fetchone()[0]
            if existing and marker!=0x5041574b:raise ValueError("Unrecognized existing database")
            if not existing:c.execute("PRAGMA application_id=1346459467")
            c.execute("CREATE TABLE IF NOT EXISTS state(id INTEGER PRIMARY KEY CHECK(id=1), stopped INTEGER NOT NULL)")
            c.execute("INSERT OR IGNORE INTO state VALUES(1,0)")
            c.execute("CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,body TEXT NOT NULL,digest TEXT NOT NULL,state TEXT NOT NULL,result TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS nonces(nonce TEXT PRIMARY KEY,expires INTEGER NOT NULL)")
    @contextmanager
    def tx(self):
        # Short locked transactions; sqlite default journal, no network filesystem.
        connection=sqlite3.connect(self.path,timeout=2)
        try:
            with connection:yield connection
        finally:connection.close()
    def nonce(self,n,expires):
        with self.lock,self.tx() as c:
            c.execute("DELETE FROM nonces WHERE expires<?",(int(time.time()),))
            if c.execute("SELECT count(*) FROM nonces").fetchone()[0]>=1000:raise ValueError("Nonce limit")
            try:c.execute("INSERT INTO nonces VALUES(?,?)",(n,expires))
            except sqlite3.IntegrityError:raise ValueError("Replay refused") from None
    def action(self,path,payload):
        with self.lock,self.tx() as c:
            stopped=c.execute("SELECT stopped FROM state WHERE id=1").fetchone()[0]
            if path in ("/stop","/resume"):
                if type(payload) is not dict or set(payload)!={"confirm"} or payload["confirm"] is not True:raise ValueError("Explicit confirmation required")
                c.execute("UPDATE state SET stopped=? WHERE id=1",(int(path=="/stop"),))
                if path=="/stop":c.execute("UPDATE tasks SET state='cancelled' WHERE state IN ('pending','approved')")
                return {"stopped":path=="/stop"}
            if path=="/queue":
                if stopped:raise ValueError("STOP active")
                p=plan(payload)
                if c.execute("SELECT count(*) FROM tasks").fetchone()[0]>=200:raise ValueError("Task history cap")
                ident=secrets.token_hex(16);d=sha(raw(p))
                c.execute("INSERT INTO tasks VALUES(?,?,?,'pending',NULL)",(ident,raw(p).decode(),d))
                return {"id":ident,"plan":p,"digest":d,"state":"pending"}
            required={"id","digest","confirm"} if path=="/approve" else {"id"}
            if type(payload) is not dict or set(payload)!=required or type(payload["id"]) is not str or not ID.fullmatch(payload["id"]):
                raise ValueError("Exact task required")
            row=c.execute("SELECT id,body,digest,state,result FROM tasks WHERE id=?",(payload["id"],)).fetchone()
            if not row:raise ValueError("Unknown task")
            if path=="/approve":
                if stopped or payload["confirm"] is not True or payload["digest"]!=row[2] or row[3]!="pending":
                    raise ValueError("Exact pending approval required")
                c.execute("UPDATE tasks SET state='approved' WHERE id=?",(row[0],))
                return {"id":row[0],"digest":row[2],"state":"approved"}
            return {"id":row[0],"plan":json.loads(row[1]),"digest":row[2],"state":row[3],"result":json.loads(row[4]) if row[4] else None}
    def tick(self):
        with self.lock,self.tx() as c:
            if c.execute("SELECT stopped FROM state WHERE id=1").fetchone()[0]:return
            row=c.execute("SELECT id,body,digest FROM tasks WHERE state='approved' ORDER BY rowid LIMIT 1").fetchone()
            if not row:return
            try:
                p=plan(json.loads(row[1]))
                if sha(raw(p))!=row[2]:raise ValueError("Stored approval changed")
                result=execute(p)
                c.execute("UPDATE tasks SET state='completed',result=? WHERE id=?",(raw(result).decode(),row[0]))
            except (ValueError,TypeError):
                c.execute("UPDATE tasks SET state='failed' WHERE id=?",(row[0],))


def make_server(store,key,port):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            nonce=self.headers.get("X-Nonce","")
            timestamp=self.headers.get("X-Time","")
            signature=self.headers.get("X-Signature","")
            authenticated=False
            try:
                self.connection.settimeout(3)
                size=int(self.headers.get("Content-Length","-1"))
                if self.path not in ROUTES or self.headers.get("Host")!=f"127.0.0.1:{self.server.server_port}" or not 1<=size<=MAX_BODY or self.headers.get("Transfer-Encoding"):
                    raise ValueError("Invalid request")
                body=self.rfile.read(size)
                t=int(timestamp)
                if len(timestamp)>12 or abs(time.time()-t)>30 or not ID.fullmatch(nonce) or not HEX.fullmatch(signature):
                    raise ValueError("Expired authentication")
                expected=mac(key,b"request",self.path.encode(),timestamp.encode(),nonce.encode(),body)
                if not hmac.compare_digest(expected,signature):raise ValueError("Authentication refused")
                store.nonce(nonce,t+31);authenticated=True
                response=store.action(self.path,json.loads(body));status=200
            except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):
                response={"error":"Request refused"};status=409 if authenticated else 403
            data=raw(response)
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(data)))
            if authenticated:self.send_header("X-Reply",mac(key,b"reply",nonce.encode(),str(status).encode(),data))
            self.end_headers();self.wfile.write(data)
    return HTTPServer(("127.0.0.1",port),Handler)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None


class Client:
    def __init__(self,key,port):
        if type(port) is not int or not 1024<=port<=65535:raise ValueError("Invalid forwarded local port")
        self.key=key;self.port=port
    def request(self,path,payload):
        if path not in ROUTES:raise ValueError("Unregistered command")
        body=raw(payload);nonce=secrets.token_hex(16);timestamp=str(int(time.time()))
        if len(body)>MAX_BODY:raise ValueError("Request cap")
        sig=mac(self.key,b"request",path.encode(),timestamp.encode(),nonce.encode(),body)
        req=Request(f"http://127.0.0.1:{self.port}"+path,data=body,method="POST",
                    headers={"X-Nonce":nonce,"X-Time":timestamp,"X-Signature":sig,"Content-Type":"application/json"})
        opener=build_opener(ProxyHandler({}),NoRedirect())
        try:r=opener.open(req,timeout=4)
        except HTTPError as e:r=e
        with r:
            value=r.read(MAX_BODY+1)
            expected=mac(self.key,b"reply",nonce.encode(),str(r.status).encode(),value)
            if len(value)>MAX_BODY or not hmac.compare_digest(expected,r.headers.get("X-Reply","")):raise ValueError("Unverified reply")
            if r.status!=200:raise ValueError("Worker refused request")
            return json.loads(value)


def serve(directory,key,port):
    store=Store(directory);server=make_server(store,key,port)
    stop=threading.Event()
    def worker():
        while not stop.wait(.2):
            store.tick()
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    print(f"READY {server.server_port}",flush=True)
    try:server.serve_forever(poll_interval=.2)
    finally:
        stop.set();thread.join(3);server.server_close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8798)
    sub=p.add_subparsers(dest="action",required=True)
    s=sub.add_parser("serve");s.add_argument("--directory",required=True,type=Path)
    sub.add_parser("keygen")
    q=sub.add_parser("queue");q.add_argument("kind",choices=("checksum","checklist"))
    for action in ("inspect","approve"):
        x=sub.add_parser(action);x.add_argument("id")
        if action=="approve":x.add_argument("digest");x.add_argument("--confirm-exact",action="store_true")
    for action in ("stop","resume"):
        x=sub.add_parser(action);x.add_argument("--confirm-exact",action="store_true")
    a=p.parse_args()
    if a.action=="keygen":
        print(secrets.token_hex(32));return 0
    try:
        key=key_value(getpass.getpass("Scoped worker key: "))
        if a.action=="serve":
            if not 1024<=a.port<=65535:raise ValueError("Invalid port")
            serve(a.directory,key,a.port);return 0
        client=Client(key,a.port)
        if a.action=="queue":payload={"kind":a.kind,"text":input("Non-sensitive task text: ")}
        elif a.action=="inspect":payload={"id":a.id}
        elif a.action=="approve":payload={"id":a.id,"digest":a.digest,"confirm":a.confirm_exact}
        else:payload={"confirm":a.confirm_exact}
        print(json.dumps(client.request("/"+a.action,payload),indent=2));return 0
    except KeyboardInterrupt:return 0
    except (ValueError,OSError,sqlite3.Error):
        print("Scoped worker request refused or unavailable.");return 1


if __name__=="__main__":
    raise SystemExit(main())
