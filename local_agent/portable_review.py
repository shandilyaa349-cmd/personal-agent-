"""Private owner-reviewed encrypted workspace portability and retention.

Offline only, exact one-use previews in process memory. Retention deletion is
enabled only for separately registered disposable roots with fresh backup.
"""
from __future__ import annotations
import argparse
import contextlib
from datetime import datetime,timedelta,timezone
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time
from . import backup as b, maintenance as m
MAX_RECORDS=100
MAX_SCAN=10000
TTL=300
SCOPES=("disabled_memory","dismissed_notifications")
MODES=("dpapi","passphrase")
def _sha(raw):return hashlib.sha256(raw).hexdigest()
def _canonical_new(path):
    path=Path(path).absolute()
    if path.resolve()!=path or m._exists(path):raise b.BackupError("Use a fresh non-linked destination")
    m._plain(path.parent,True)
    return path
def _source(path):
    path=Path(path).absolute()
    if path.resolve()!=path:raise b.BackupError("Use exact non-linked backup file")
    return path
def _mode(mode,passphrase):
    if mode not in MODES or (mode=="dpapi" and passphrase is not None) or (mode=="passphrase" and not isinstance(passphrase,str)):
        raise b.BackupError("Use the reviewed encryption mode and hidden passphrase when required")
class Review:
    def __init__(self,clock=time.time):
        self.clock=clock;self.pending=None
    def _issue(self,kind,data):
        token=secrets.token_urlsafe(32)
        self.pending=(kind,data,_sha(token.encode()),self.clock()+TTL)
        return token
    def _consume(self,kind,token,confirm):
        if confirm is not True:raise b.BackupError("Explicit exact review confirmation required")
        if not isinstance(token,str) or not token.isascii() or len(token)>80:raise b.BackupError("Invalid review")
        item=self.pending;self.pending=None
        if not item or item[0]!=kind or item[3]<=self.clock() or not hmac.compare_digest(item[2],_sha(token.encode())):
            raise b.BackupError("Review missing, expired, mismatched or used")
        return item[1]
    def cancel(self):self.pending=None

class PortableReview(Review):
    def preview_export(self,root,destination,mode):
        if mode not in MODES:raise b.BackupError("Unsupported encryption mode")
        destination=_canonical_new(destination)
        with m.offline_guard(root) as (root,_,marker):
            if destination==root or root in destination.parents:raise b.BackupError("Export outside workspace")
            payload,fingerprint=b._snapshot(root,marker)
            token=self._issue("export",(root,destination,mode,marker["id"],fingerprint))
            return {"root_id":marker["id"],"destination":str(destination),"mode":mode,"source_fingerprint":fingerprint,
                    "snapshot_bytes":len(payload),"exclusions":["owner access token","credential vault","device authentication","imported mail","active leases"],
                    "challenge":token,"expires_seconds":TTL,"executed":False}
    def confirm_export(self,token,confirm,*,passphrase=None):
        root,destination,mode,root_id,fingerprint=self._consume("export",token,confirm)
        _mode(mode,passphrase);_canonical_new(destination)
        with m.offline_guard(root) as (root,meta,marker):
            if marker["id"]!=root_id:raise b.BackupError("Reviewed workspace identity changed")
            payload,actual=b._snapshot(root,marker)
            if actual!=fingerprint:raise b.BackupError("Workspace changed since export review")
            encrypted=b._seal(payload,passphrase)
            if len(encrypted)>b.MAX_ENVELOPE or b._open(encrypted,passphrase)!=payload:raise b.BackupError("Encrypted export failed verification")
            b._publish(destination,encrypted)
            sha=_sha(encrypted)
            if _sha(b._read(destination,b.MAX_ENVELOPE))!=sha:raise b.BackupError("Encrypted export readback failed")
            m._atomic(meta/"backup.json",{"root_id":root_id,"path":str(destination),"sha256":sha,"fingerprint":fingerprint,
                        "created":int(time.time()),"verified":True})
            return {"backup":str(destination),"sha256":sha,"verified":True,"source_fingerprint":fingerprint,"mode":mode,"root_id":root_id}
    def preview_import(self,source,expected_sha,destination,mode,*,passphrase=None):
        _mode(mode,passphrase);source=_source(source);destination=_canonical_new(destination)
        if source in destination.parents or destination in source.parents:raise b.BackupError("Use separate new disposable destination")
        if not isinstance(expected_sha,str) or not re.fullmatch(r"[a-f0-9]{64}",expected_sha):raise b.BackupError("Exact lowercase backup SHA required")
        raw=b._read(source,b.MAX_ENVELOPE)
        if not hmac.compare_digest(_sha(raw),expected_sha):raise b.BackupError("Backup checksum mismatch")
        db,key,files=b._decode_payload(b._open(raw,passphrase))
        # Decode validates all contents but does not write destination or expose plaintext.
        token=self._issue("import",(source,expected_sha,destination,mode))
        return {"source_sha256":expected_sha,"destination":str(destination),"mode":mode,"database_bytes":len(db),"registered_files":len(files),
                "new_disposable":True,"restored_stopped":True,"owner_token":"will rotate","external_accounts":"not restored",
                "challenge":token,"expires_seconds":TTL,"executed":False}
    def confirm_import(self,token,confirm,*,passphrase=None):
        source,expected_sha,destination,mode=self._consume("import",token,confirm)
        _mode(mode,passphrase);_canonical_new(destination)
        result=b.restore_backup(source,expected_sha,destination,passphrase=passphrase)
        return {**result,"source_sha256":expected_sha,"destination":str(destination),"verified":True}

def _timestamp(value):
    if not isinstance(value,str) or len(value)>40:raise b.BackupError("Invalid retention timestamp")
    try:parsed=datetime.fromisoformat(value)
    except ValueError:raise b.BackupError("Invalid retention timestamp") from None
    if parsed.tzinfo is None:raise b.BackupError("Retention requires timezone-aware timestamp")
    return parsed.astimezone(timezone.utc)
def _row_digest(row):
    values=[{"ciphertext_sha256":_sha(v)} if isinstance(v,bytes) else v for v in row]
    return _sha(json.dumps(values,ensure_ascii=True,separators=(",",":"),sort_keys=True).encode())
def _candidates(c,scope,cutoff):
    tables=m._table_names(c);items=[]
    if scope=="disabled_memory":
        if "memory" not in tables:return []
        rows=c.execute("SELECT id,text,created_at,enabled,revision,updated_at FROM memory WHERE enabled=0 ORDER BY id LIMIT ?",(MAX_SCAN+1,)).fetchall()
        if len(rows)>MAX_SCAN:raise b.BackupError("Retention candidate scan exceeds bound")
        for row in rows:
            ident,_,created,enabled,revision,updated=row
            stamp=_timestamp(updated or created)
            if not re.fullmatch(r"[a-f0-9]{32}",ident) or type(revision) is not int or revision<1 or enabled!=0:raise b.BackupError("Invalid disabled memory record")
            if stamp<cutoff:items.append({"id":ident,"revision":revision,"updated_at":stamp.isoformat(),"row_sha256":_row_digest(row)})
    elif scope=="dismissed_notifications":
        if "local_suggestions" not in tables:return []
        rows=c.execute("SELECT id,source_kind,source_id,event_id,text,created_at,dismissed FROM local_suggestions WHERE dismissed=1 ORDER BY id LIMIT ?",(MAX_SCAN+1,)).fetchall()
        if len(rows)>MAX_SCAN:raise b.BackupError("Retention candidate scan exceeds bound")
        for row in rows:
            ident,*_,created,dismissed=row
            if not re.fullmatch(r"[a-f0-9]{32}",ident) or dismissed!=1:raise b.BackupError("Invalid dismissed notification")
            stamp=_timestamp(created)
            state=None
            if "notification_state" in tables:
                state=c.execute("SELECT suggestion_id,read_at,browser_claim,browser_claim_until,browser_status,browser_shown_at FROM notification_state WHERE suggestion_id=?",(ident,)).fetchone()
                if state and state[4]=="claimed":continue
            if stamp<cutoff:items.append({"id":ident,"created_at":stamp.isoformat(),"row_sha256":_row_digest(row),"notification_state_sha256":_row_digest(state) if state else None})
    else:raise b.BackupError("Unknown retention scope")
    if len(items)>MAX_RECORDS:raise b.BackupError("More than one hundred eligible records; choose a longer retention period")
    return items

def _inflight(c):
    tables=m._table_names(c)
    for table,column,states in (("tasks","status",("running",)),("specialist_runs","state",("running",)),
                                ("autonomous_steps","state",("running",)),("objective_steps","state",("running",)),
                                ("public_research_checks","state",("running",)),("chat_messages","status",("pending",))):
        if table in tables and c.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1",states).fetchone():
            raise b.BackupError("Recorded in-flight work; retention refused")
class RetentionReview(Review):
    def preview(self,root,scope,days,opt_in):
        if opt_in is not True or scope not in SCOPES or type(days) is not int or not 1<=days<=3650:raise b.BackupError("Exact retention scope, age and explicit opt-in required")
        cutoff=datetime.fromtimestamp(self.clock(),timezone.utc)-timedelta(days=days)
        with m.offline_guard(root) as (root,meta,marker):
            with contextlib.closing(m._db_read(root)) as c:
                _inflight(c);items=_candidates(c,scope,cutoff)
            if marker["disposable"]:
                receipt=b._receipt(root,meta,marker)
                token=self._issue("retention",(root,marker["id"],scope,days,cutoff,items,receipt["sha256"]))
                backup_sha=receipt["sha256"]
            else:
                # Ordinary root preview is read-only and never receives a deletion challenge.
                token=None;backup_sha=None;self.cancel()
            return {"root_id":marker["id"],"scope":scope,"older_than_days":days,"cutoff_utc":cutoff.isoformat(),
                    "records":items,"eligible_count":len(items),"apply_available":marker["disposable"],"challenge":token,
                    "backup_sha256":backup_sha,"expires_seconds":TTL if token else None,"executed":False,
                    "notice":"Logical deletion only. Existing task/event history, other scopes, cached copies and prior backups remain."}
    def apply(self,token,confirm):
        root,root_id,scope,days,cutoff,items,backup_sha=self._consume("retention",token,confirm)
        with m.offline_guard(root) as (root,meta,marker):
            m._require_disposable(marker);m._preflight(root)
            if marker["id"]!=root_id:raise b.BackupError("Reviewed workspace identity changed")
            b._receipt(root,meta,marker,expected=backup_sha)
            db=root/"agent.sqlite";m._plain(db)
            with contextlib.closing(sqlite3.connect(db,timeout=1)) as c,c:
                c.execute("BEGIN IMMEDIATE");_inflight(c)
                if _candidates(c,scope,cutoff)!=items:raise b.BackupError("Exact reviewed records changed")
                removed=0
                tables=m._table_names(c)
                for item in items:
                    if scope=="disabled_memory":
                        removed+=c.execute("DELETE FROM memory WHERE id=? AND enabled=0 AND revision=?",(item["id"],item["revision"])).rowcount
                    else:
                        if "notification_state" in tables:c.execute("DELETE FROM notification_state WHERE suggestion_id=?",(item["id"],))
                        removed+=c.execute("DELETE FROM local_suggestions WHERE id=? AND dismissed=1",(item["id"],)).rowcount
                if removed!=len(items):raise b.BackupError("Exact deletion count mismatch")
                c.execute("INSERT OR REPLACE INTO settings VALUES ('stopped',1)")
                if "local_review_epoch" in tables:c.execute("UPDATE local_review_epoch SET epoch=epoch+1")
            return {"scope":scope,"deleted":removed,"cutoff_utc":cutoff.isoformat(),"backup_sha256":backup_sha,"stopped":True,
                    "logical_deletion_only":True,"other_scopes_retained":True,"verified":True}

def main(argv=None):
    p=argparse.ArgumentParser(description="Private offline reviewed workspace portability and retention")
    p.add_argument("--data-dir",required=True,type=Path)
    sub=p.add_subparsers(dest="command",required=True)
    export=sub.add_parser("export");export.add_argument("destination",type=Path);export.add_argument("--mode",choices=MODES,default="passphrase")
    imp=sub.add_parser("import");imp.add_argument("source",type=Path);imp.add_argument("sha256");imp.add_argument("--mode",choices=MODES,default="passphrase")
    ret=sub.add_parser("retention");ret.add_argument("scope",choices=SCOPES);ret.add_argument("days",type=int)
    args=p.parse_args(argv)
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():raise b.BackupError("Interactive owner terminal required")
        if args.command=="retention":
            review=RetentionReview()
            if input("Type REVIEW RETENTION for an age-based dry run: ")!="REVIEW RETENTION":return 1
            plan=review.preview(args.data_dir,args.scope,args.days,True)
            print(json.dumps({k:v for k,v in plan.items() if k!="challenge"},ensure_ascii=True,indent=2))
            if not plan["apply_available"]:return 0
            if input("Type DELETE EXACT REVIEWED DISPOSABLE RECORDS: ")!="DELETE EXACT REVIEWED DISPOSABLE RECORDS":review.cancel();return 1
            result=review.apply(plan["challenge"],True)
        elif args.command=="export":
            review=PortableReview();plan=review.preview_export(args.data_dir,args.destination,args.mode)
            print(json.dumps({k:v for k,v in plan.items() if k!="challenge"},ensure_ascii=True,indent=2))
            if input("Type EXPORT EXACT ENCRYPTED WORKSPACE: ")!="EXPORT EXACT ENCRYPTED WORKSPACE":review.cancel();return 1
            result=review.confirm_export(plan["challenge"],True,passphrase=b._hidden(True) if args.mode=="passphrase" else None)
        else:
            review=PortableReview();phrase=b._hidden() if args.mode=="passphrase" else None
            plan=review.preview_import(args.source,args.sha256,args.data_dir,args.mode,passphrase=phrase)
            print(json.dumps({k:v for k,v in plan.items() if k!="challenge"},ensure_ascii=True,indent=2))
            if input("Type IMPORT INTO NEW DISPOSABLE ROOT: ")!="IMPORT INTO NEW DISPOSABLE ROOT":review.cancel();return 1
            result=review.confirm_import(plan["challenge"],True,passphrase=phrase)
        print(json.dumps(result,ensure_ascii=True));return 0
    except (m.MaintenanceError,OSError,sqlite3.Error,RuntimeError,ValueError,EOFError,KeyboardInterrupt):
        print("Reviewed offline operation refused. No private contents or credential printed.",file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
