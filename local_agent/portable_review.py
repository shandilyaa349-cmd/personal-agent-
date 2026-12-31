"""Private owner-reviewed encrypted workspace portability and retention.

Offline only, exact one-use previews in process memory. Ordinary-root retention
requires its explicit registered ID, STOP, a recoverable fresh encrypted backup,
and an atomic authenticated receipt for only the reviewed eligible records.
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
from . import backup as b, maintenance as m, audit_journal as audit
from cryptography.fernet import Fernet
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
                                ("public_research_checks","state",("running",)),("chat_messages","status",("pending",)),
                                ("phone_chat_jobs","state",("queued","running"))):
        marks=",".join("?" for _ in states)
        if table in tables and c.execute(f"SELECT 1 FROM {table} WHERE {column} IN ({marks}) LIMIT 1",states).fetchone():
            raise b.BackupError("Recorded in-flight work; retention refused")
def _ordinary_stopped(c):
    if c.execute("SELECT value FROM settings WHERE key='stopped'").fetchone() != (1,):
        raise b.BackupError("Enable emergency STOP and close the local service before ordinary-root retention")


def _ordinary_backup(root,marker,receipt,scope,cutoff,items,passphrase):
    """Authenticate and decode the exact current backup; prove selected rows recoverable."""
    encrypted=b._read(Path(receipt["path"]),b.MAX_ENVELOPE)
    if not hmac.compare_digest(_sha(encrypted),receipt["sha256"]):
        raise b.BackupError("Backup checksum mismatch")
    payload=b._open(encrypted,passphrase)
    database,key,_=b._decode_payload(payload)
    if json.loads(payload).get("root_id")!=marker["id"]:
        raise b.BackupError("Recovered backup belongs to another workspace")
    if not hmac.compare_digest(key,b._read(root/"memory.key",1024)):
        raise b.BackupError("Recovered encryption key does not match current workspace")
    with contextlib.closing(sqlite3.connect(":memory:")) as c:
        c.deserialize(database)
        restored={item["id"]:item for item in _candidates(c,scope,cutoff)}
        if any(restored.get(item["id"])!=item for item in items):
            raise b.BackupError("Exact reviewed retention records are not recoverable from backup")
    return key


def _ordinary_files(root):
    # SQLite may open adjacent sidecars automatically. Refuse linked or non-file
    # sidecars just as we refuse linked database and key paths.
    for name in ("agent.sqlite","agent.sqlite-wal","agent.sqlite-shm","agent.sqlite-journal","memory.key"):
        path=root/name
        if m._exists(path):m._plain(path)
    if m._exists(root/"credential_vault"/".write-lock"):
        raise b.BackupError("A vault write may be active; ordinary-root retention refused")


def _ordinary_guard(c):
    _ordinary_stopped(c)
    # Never allow a live trigger to broaden reviewed row deletion or receipt writes.
    protected=("memory","local_suggestions","notification_state","events","audit_journal","audit_journal_head")
    marks=",".join("?" for _ in protected)
    if c.execute(f"SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name IN ({marks}) LIMIT 1",protected).fetchone():
        raise b.BackupError("Unexpected trigger on retention or receipt table")
    # Current app schema has no foreign-key references to these tables. Fail
    # closed if a future schema could cascade into a non-reviewed row.
    for table in m._table_names(c):
        links=c.execute("SELECT [table] FROM pragma_foreign_key_list(?)",(table,)).fetchall()
        if any(row[0] in protected for row in links):
            raise b.BackupError("Unexpected foreign-key dependency on retention or receipt table")


def _ordinary_event(c,key,receipt):
    # In the same SQLite transaction as the exact delete. No plaintext records,
    # credentials, backup paths, or passphrase appear in the receipt.
    event_id=receipt["receipt_id"]
    stamp=receipt["completed_at"]
    kind="retention_completed"
    cipher=Fernet(key).encrypt(json.dumps(receipt,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode())
    c.execute("INSERT INTO events VALUES(?,?,?,?)",(event_id,kind,cipher,stamp))
    audit._append(c,key,"event",kind,None,event_id,audit._event_digest(event_id,kind,cipher,stamp),stamp)
    audit.validate(c,key)


class RetentionReview(Review):
    def preview(self,root,scope,days,opt_in,*,ordinary_root_id=None,backup_passphrase=None):
        self.cancel() # A rejected or read-only preview invalidates any older challenge.
        if opt_in is not True or scope not in SCOPES or type(days) is not int or not 1<=days<=3650:raise b.BackupError("Exact retention scope, age and explicit opt-in required")
        cutoff=datetime.fromtimestamp(self.clock(),timezone.utc)-timedelta(days=days)
        with m.offline_guard(root) as (root,meta,marker):
            ordinary_authorized=not marker["disposable"] and ordinary_root_id is not None
            if ordinary_root_id is not None and (marker["disposable"] or ordinary_root_id!=marker["id"]):
                raise b.BackupError("Exact registered ordinary-root ID required")
            if ordinary_authorized:_ordinary_files(root)
            with contextlib.closing(m._db_read(root)) as c:
                _inflight(c);items=_candidates(c,scope,cutoff)
                if ordinary_authorized:_ordinary_guard(c)
            if marker["disposable"] or ordinary_authorized:
                receipt=b._receipt(root,meta,marker)
                if ordinary_authorized:
                    _ordinary_backup(root,marker,receipt,scope,cutoff,items,backup_passphrase)
                token=self._issue("retention",(root,marker["id"],scope,days,cutoff,items,receipt["sha256"],ordinary_authorized))
                backup_sha=receipt["sha256"]
            else:
                # Ordinary root preview without explicit ID remains read-only.
                token=None;backup_sha=None
            return {"root_id":marker["id"],"scope":scope,"older_than_days":days,"cutoff_utc":cutoff.isoformat(),
                    "records":items,"eligible_count":len(items),"apply_available":bool(marker["disposable"] or ordinary_authorized),"challenge":token,
                    "ordinary_root":not marker["disposable"],"ordinary_root_authorized":ordinary_authorized,
                    "backup_recovery_verified":ordinary_authorized,"backup_sha256":backup_sha,"expires_seconds":TTL if token else None,"executed":False,
                    "notice":"Logical deletion only. Existing task/event history, other scopes, cached copies and prior backups remain. Ordinary-root apply requires explicit ID, STOP and recoverable fresh backup."}
    def apply(self,token,confirm,*,backup_passphrase=None):
        root,root_id,scope,days,cutoff,items,backup_sha,ordinary_authorized=self._consume("retention",token,confirm)
        with m.offline_guard(root) as (root,meta,marker):
            if not ordinary_authorized:m._require_disposable(marker);m._preflight(root)
            elif marker["disposable"]:raise b.BackupError("Reviewed ordinary-root type changed")
            if marker["id"]!=root_id:raise b.BackupError("Reviewed workspace identity changed")
            if ordinary_authorized:_ordinary_files(root)
            receipt=b._receipt(root,meta,marker,expected=backup_sha)
            key=None
            if ordinary_authorized:
                # The backup is re-authenticated with the operator's hidden phrase
                # (or current-user DPAPI); no phrase stored in the challenge.
                key=_ordinary_backup(root,marker,receipt,scope,cutoff,items,backup_passphrase)
            db=root/"agent.sqlite";m._plain(db)
            result=None
            with contextlib.closing(sqlite3.connect(db,timeout=1)) as c,c:
                c.execute("PRAGMA trusted_schema=OFF")
                c.execute("BEGIN IMMEDIATE");_inflight(c)
                if ordinary_authorized:
                    _ordinary_guard(c);audit.validate(c,key)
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
                if _candidates(c,scope,cutoff):raise b.BackupError("Reviewed eligible records remain after delete")
                result={"scope":scope,"deleted":removed,"cutoff_utc":cutoff.isoformat(),"backup_sha256":backup_sha,"stopped":True,
                        "logical_deletion_only":True,"other_scopes_retained":True,"verified":True}
                if ordinary_authorized:
                    # STOP was already explicitly set before backup; do not touch
                    # unrelated settings, grants or authorization epochs.
                    result.update({"ordinary_root":True,"backup_recovery_verified":True,"receipt_id":secrets.token_hex(16),
                                   "root_id":root_id,"reviewed_records_sha256":_sha(json.dumps(items,sort_keys=True,separators=(",",":")).encode()),
                                   "completed_at":datetime.now(timezone.utc).isoformat()})
                    _ordinary_event(c,key,result)
                else:
                    c.execute("INSERT OR REPLACE INTO settings VALUES ('stopped',1)")
                    if "local_review_epoch" in tables:c.execute("UPDATE local_review_epoch SET epoch=epoch+1")
            return result


def main(argv=None):
    p=argparse.ArgumentParser(description="Private offline reviewed workspace portability and retention")
    p.add_argument("--data-dir",required=True,type=Path)
    sub=p.add_subparsers(dest="command",required=True)
    export=sub.add_parser("export");export.add_argument("destination",type=Path);export.add_argument("--mode",choices=MODES,default="passphrase")
    imp=sub.add_parser("import");imp.add_argument("source",type=Path);imp.add_argument("sha256");imp.add_argument("--mode",choices=MODES,default="passphrase")
    ret=sub.add_parser("retention");ret.add_argument("scope",choices=SCOPES);ret.add_argument("days",type=int);ret.add_argument("--ordinary-root-id");ret.add_argument("--backup-mode",choices=MODES,default="passphrase")
    args=p.parse_args(argv)
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():raise b.BackupError("Interactive owner terminal required")
        if args.command=="retention":
            review=RetentionReview()
            if input("Type REVIEW RETENTION for an age-based dry run: ")!="REVIEW RETENTION":return 1
            phrase=b._hidden() if args.ordinary_root_id and args.backup_mode=="passphrase" else None
            plan=review.preview(args.data_dir,args.scope,args.days,True,ordinary_root_id=args.ordinary_root_id,backup_passphrase=phrase)
            del phrase
            print(json.dumps({k:v for k,v in plan.items() if k!="challenge"},ensure_ascii=True,indent=2))
            if not plan["apply_available"]:return 0
            confirmation=("DELETE EXACT REVIEWED ORDINARY RECORDS "+plan["root_id"] if plan["ordinary_root_authorized"] else "DELETE EXACT REVIEWED DISPOSABLE RECORDS")
            if input("Type "+confirmation+": ")!=confirmation:review.cancel();return 1
            phrase=b._hidden() if plan["ordinary_root_authorized"] and args.backup_mode=="passphrase" else None
            result=review.apply(plan["challenge"],True,backup_passphrase=phrase)
            del phrase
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
    except (m.MaintenanceError,OSError,sqlite3.Error,RuntimeError,ValueError,EOFError,KeyboardInterrupt,audit.AuditError):
        print("Reviewed offline operation refused. No private contents or credential printed.",file=sys.stderr);return 1
if __name__=="__main__":raise SystemExit(main())
