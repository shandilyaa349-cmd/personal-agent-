"""Encrypted, owner-controlled offline backup of a registered local workspace.

No owner bearer token, connector credential vault, device authentication,
imported mail, or external account restoration. The app data DB (sanitized
in memory) and its memory key are sealed together, never separately exported.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import configparser
import datetime as dt
import getpass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import tempfile
import time
import warnings

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.exceptions import InvalidTag
from . import maintenance as m, workspace_files
from .credential_vault import WindowsDPAPI, VaultError

FORMAT = "personal-agent-encrypted-backup/v1"
MAX_FILE = 16 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
MAX_ENVELOPE = 64 * 1024 * 1024
MAX_FILES = 500
RECEIPT_TTL = 900
MAX_DAILY_BACKUPS = 14
MAX_DAILY_DIRECTORY_ENTRIES = 1000
_ID = re.compile(r"[0-9a-f]{32}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_TABLES = {"settings","tasks","memory","events","workflow_steps","artifacts","schedules","workspace_files",
           "goals","goal_runs","chat_sessions","chat_messages","chat_profile","local_review_epoch",
           "chat_session_meta","chat_attachments","chat_message_attachments",
           "specialist_jobs","specialist_runs","custom_skill_manifests","paired_devices","pairing_offers","device_challenges",
           "projects","project_sessions","project_memories","project_templates","project_template_runs","project_board_resources","project_template_versions",
           "workspace_revisions","local_pages","local_page_revisions","local_page_comments","custom_skill_status","project_documents","project_document_chunks","project_fact_versions","project_research_reports","project_source_discoveries","phone_devices","phone_offers","phone_challenges","phone_submissions","autonomous_runs","autonomous_steps","goal_milestones","event_watches","local_suggestions","coding_workbenches","coding_workbench_receipts","coding_intent_workflows","generated_websites","connector_manifests","generated_tools","objective_runs","objective_steps","external_downloads","project_imports"}
_TABLES.update({"public_research_watches","public_research_checks","audit_journal","audit_journal_head"})
_TABLES.update({"notification_state","proactive_deadline_state"})
_TABLES.add("personal_fact_versions")
_TABLES.add("mcp_manifests")
_AUTH_TABLES = {"paired_devices","pairing_offers","device_challenges","phone_devices","phone_offers","phone_challenges","phone_submissions","phone_chat_jobs"}
_RESET_SCOPES = {"memory","conversations"}
_ACTIVE = ("pending","scheduled","approved","awaiting_approval","workflow_waiting","running")


class BackupError(m.MaintenanceError):
    pass


def _dump(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",",":")).encode("utf-8")


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _unb64(value):
    if not isinstance(value,str):
        raise BackupError("Backup is invalid")
    try:
        return base64.b64decode(value,validate=True)
    except (ValueError,TypeError):
        raise BackupError("Backup is invalid") from None


def _read(path,limit=MAX_FILE):
    before=m._plain(path)
    if before.st_size>limit:
        raise BackupError("Backup source exceeds its size limit")
    flags=os.O_RDONLY|getattr(os,"O_BINARY",0)|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
    fd=os.open(path,flags)
    try:
        actual=os.fstat(fd)
        if (before.st_dev,before.st_ino)!=(actual.st_dev,actual.st_ino) or actual.st_nlink!=1 or actual.st_size>limit:
            raise BackupError("Unsafe backup source")
        with os.fdopen(fd,"rb",closefd=False) as f:
            data=f.read(limit+1)
        if len(data)>limit:
            raise BackupError("Backup source exceeds its size limit")
        return data
    finally:
        os.close(fd)


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _file_path(name):
    if not isinstance(name,str) or not name or "\\" in name:
        raise BackupError("Invalid backup path")
    if name.startswith("workspace/"):
        workspace_files.validate_path(name[len("workspace/"):])
    elif name.startswith("coding_workbenches/"):
        from .coding_workbench import _GIT_FILES
        parts=name.split("/",2)
        if len(parts)!=3 or not _ID.fullmatch(parts[1]) or (parts[2] not in _GIT_FILES and not re.fullmatch(r"\.git/objects/[0-9a-f]{2}/(?:[0-9a-f]{38}|[0-9a-f]{62})",parts[2])):
            raise BackupError("Invalid registered coding path")
    elif not re.fullmatch(r"(?:notes/[0-9a-f]{32}\.txt|artifacts/[0-9a-f]{32}\.(?:docx|eml|pdf|xlsx|pptx|png))",name):
        raise BackupError("Invalid backup path")
    return name


def _validate_revision_lineage(db, registered):
    if "workspace_revisions" not in m._table_names(db):
        return
    for original,revision,file_path,restored_from in db.execute("SELECT root_path,revision,file_path,restored_from FROM workspace_revisions"):
        root_name=_file_path("workspace/"+original)
        version_name=_file_path("workspace/"+file_path)
        if root_name not in registered or version_name not in registered or not isinstance(revision,int) or revision<1:
            raise BackupError("Invalid workspace revision lineage")
        if restored_from is not None and (not isinstance(restored_from,int) or restored_from<1 or restored_from>=revision):
            raise BackupError("Invalid workspace revision lineage")


def _coding_registry(db):
    """The immutable workbench manifest can restore only its fixed generated layout."""
    if "coding_workbenches" not in m._table_names(db):return {},set()
    from .coding_workbench import _GIT_DIRS,_generated,Spec
    expected={};directories=set()
    for rid,spec,manifest in db.execute("SELECT id,spec,manifest FROM coding_workbenches"):
        if not _ID.fullmatch(rid):raise BackupError("Invalid coding workspace identity")
        try:
            spec=Spec.model_validate(json.loads(spec)).model_dump()
            tree=json.loads(manifest)
        except Exception:raise BackupError("Invalid registered coding manifest") from None
        if not isinstance(tree,dict) or len(tree)>400:raise BackupError("Invalid registered coding manifest")
        base="coding_workbenches/"+rid
        directories.add(base)
        for rel,meta in tree.items():
            if not isinstance(rel,str) or not isinstance(meta,dict):raise BackupError("Invalid coding entry")
            name=base+"/"+rel
            if meta=={"directory":True}:
                if rel not in _GIT_DIRS and not re.fullmatch(r"\.git/objects/[0-9a-f]{2}",rel):raise BackupError("Invalid coding directory")
                directories.add(name)
            else:
                _file_path(name)
                if set(meta)!={"size","sha256"} or type(meta["size"]) is not int or not 0<=meta["size"]<=262144 or not _HASH.fullmatch(meta["sha256"]):raise BackupError("Invalid coding file metadata")
                expected[name]=(meta["size"],meta["sha256"])
        for rel,body in _generated(spec).items():
            if expected.get(base+"/"+rel)!=(len(body),_hash(body)):raise BackupError("Generated code manifest mismatch")
        if base+"/.git/config" not in expected:raise BackupError("Missing generated Git config")
    return expected,directories

def _coding_config(path,body):
    if not path.endswith("/.git/config"):return
    try:
        config=configparser.ConfigParser(interpolation=None,strict=True)
        config.read_string(body.decode("ascii"))
        allowed={"repositoryformatversion","filemode","bare","logallrefupdates","symlinks","ignorecase","precomposeunicode"}
        if set(config.sections())!={"core"} or config.defaults() or set(config["core"])-allowed:raise ValueError()
        if config["core"].get("repositoryformatversion")!="0" or config["core"].get("bare")!="false":raise ValueError()
        for k,v in config["core"].items():
            if k!="repositoryformatversion" and v not in ("true","false"):raise ValueError()
    except (configparser.Error,ValueError,UnicodeError):
        raise BackupError("Unexpected Git config; coding backup refused") from None


def _registered(root, db):
    tables=m._table_names(db)
    expected={}
    if "workspace_files" in tables:
        for path,size,digest in db.execute("SELECT path,size,digest FROM workspace_files"):
            expected[_file_path("workspace/"+path)]=(size,digest)
    if "artifacts" in tables:
        for name,size,digest in db.execute("SELECT path,size,digest FROM artifacts"):
            expected[_file_path("artifacts/"+name)]=(size,digest)
    _validate_revision_lineage(db,expected)
    coding,dirs=_coding_registry(db)
    expected.update(coding)
    workroot=root/"coding_workbenches"
    if m._exists(workroot):
        m._plain(workroot,True)
        actual_dirs=set()
        actual_files=set()
        for path in sorted(workroot.rglob("*")):
            name=path.relative_to(root).as_posix()
            if path.is_dir() and not path.is_symlink():
                m._plain(path,True);actual_dirs.add(name)
            else:
                if name not in coding:raise BackupError("Unregistered coding workspace content")
                m._plain(path);actual_files.add(name)
        if actual_dirs!=dirs or actual_files!=set(coding):raise BackupError("Coding workspace tree differs from registered manifest")
    elif coding or dirs:raise BackupError("Registered coding workspace missing")
    files={}
    for folder in ("workspace","notes","artifacts","coding_workbenches"):
        directory=root/folder
        if not m._exists(directory):
            continue
        m._plain(directory,True)
        for path in sorted(directory.rglob("*")):
            if path.is_dir() and not path.is_symlink():
                m._plain(path,True)
                continue
            rel=_file_path(path.relative_to(root).as_posix())
            if folder in ("workspace","artifacts","coding_workbenches") and rel not in expected:
                raise BackupError("Unregistered workspace content; review before backing up")
            data=_read(path)
            if folder=="coding_workbenches":_coding_config(rel,data)
            if rel in expected:
                size,digest=expected[rel]
                if len(data)!=size or not hmac.compare_digest(_hash(data),digest):
                    raise BackupError("Workspace file integrity check failed")
            files[rel]=data
            if len(files)>MAX_FILES or sum(map(len,files.values()))>MAX_TOTAL:
                raise BackupError("Backup exceeds the file limit")
    if not expected.keys()<=files.keys():
        raise BackupError("Registered workspace file missing")
    return files


def _fingerprint(root, files):
    # Hash only backed-up source data; never read token or credential vault.
    source={"agent.sqlite":_hash(_read(root/"agent.sqlite")),
            "memory.key":_hash(_read(root/"memory.key"))}
    wal=root/"agent.sqlite-wal"
    if m._exists(wal):
        source["agent.sqlite-wal"]=_hash(_read(wal))
    source.update({name:_hash(data) for name,data in files.items()})
    return _hash(_dump(source))


def _validate_db(db,key=None):
    # Only known app tables; no arbitrary views or triggers may enter restore.
    db.execute("PRAGMA trusted_schema=OFF")
    rows=db.execute("SELECT type,name FROM sqlite_master WHERE type NOT IN ('index')").fetchall()
    if any(kind!="table" or name not in _TABLES for kind,name in rows):
        raise BackupError("Backup database schema is unsupported")
    if db.execute("PRAGMA integrity_check").fetchall()!=[("ok",)]:
        raise BackupError("Backup database integrity check failed")
    if {"audit_journal","audit_journal_head"} & m._table_names(db):
        from .audit_journal import validate,AuditError
        try:validate(db,key)
        except (AuditError,sqlite3.Error,ValueError,TypeError,AttributeError):raise BackupError("Audit journal integrity failed") from None
    if "personal_fact_versions" in m._table_names(db):
        from .personal_facts import validate_registry
        try:validate_registry(db,key)
        except (sqlite3.Error,ValueError,TypeError,KeyError,InvalidToken):
            raise BackupError("Personal fact registry integrity failed") from None
    if "project_imports" in m._table_names(db):
        from .project_imports import validate_registry
        try:validate_registry(db,key)
        except (sqlite3.Error,ValueError,TypeError,KeyError,OSError,InvalidToken):
            raise BackupError("Imported document registry integrity failed") from None
    if "external_downloads" in m._table_names(db):
        from .external_downloads import validate_external_registry
        try:validate_external_registry(db)
        except (sqlite3.Error,ValueError,TypeError,KeyError,OSError):
            raise BackupError("External download registry integrity failed") from None
    if "coding_intent_workflows" in m._table_names(db):
        from .coding_intent import verify_artifact_record
        try:
            previews=db.execute("SELECT id,workspace_id,result,artifact,sha256 FROM coding_intent_workflows LIMIT 101").fetchall()
            if len(previews)>100:raise ValueError("Too many generated previews")
            for row in previews:
                if not db.execute("SELECT 1 FROM coding_workbenches WHERE id=?",(row[1],)).fetchone():
                    raise ValueError("Missing registered coding workspace")
                verify_artifact_record(*row)
        except (sqlite3.Error,ValueError,TypeError,KeyError,OSError):
            raise BackupError("Generated preview backup integrity failed") from None
    if "generated_websites" in m._table_names(db):
        from .website_workbench import verify_record,MAX_WEBSITES
        try:
            rows=db.execute("SELECT * FROM generated_websites ORDER BY site_id,revision LIMIT ?",(MAX_WEBSITES+1,)).fetchall()
            if len(rows)>MAX_WEBSITES or (rows and key is None):raise ValueError("Invalid generated website registry")
            validated={}
            for row in rows:
                verify_record(row,key,validated.get(row[3]));validated[row[0]]=row
        except Exception:raise BackupError("Generated website backup integrity failed") from None


def _disable(db):
    tables=m._table_names(db)
    if "settings" in tables:
        db.execute("INSERT OR REPLACE INTO settings VALUES ('stopped',1)")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('resource_full_power',0)")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('memory_personalization',0)")
        db.execute("INSERT OR REPLACE INTO settings VALUES ('proactive_deadlines',0)")
    if "notification_state" in tables:
        db.execute("UPDATE notification_state SET browser_status='unconfirmed',browser_claim=NULL,browser_claim_until=NULL WHERE browser_status='claimed'")
    if "tasks" in tables:
        params=",".join("?" for _ in _ACTIVE)
        db.execute(f"UPDATE tasks SET status='cancelled' WHERE status IN ({params})",_ACTIVE)
    if "chat_messages" in tables:
        db.execute("UPDATE chat_messages SET status='interrupted' WHERE status='pending'")
    for table in ("schedules","goals","specialist_jobs"):
        if table in tables:
            db.execute(f"UPDATE {table} SET enabled=0")
    if "specialist_runs" in tables:
        db.execute("UPDATE specialist_runs SET state='cancelled' WHERE state='running'")
        db.execute("UPDATE specialist_runs SET lease_token=NULL,lease_until=NULL")
    _cancel_autonomous(db,tables)
    _cancel_objectives(db,tables)
    _disable_research_watches(db,tables)
    if "event_watches" in tables:db.execute("UPDATE event_watches SET state='disabled'")
    if "connector_manifests" in tables:db.execute("UPDATE connector_manifests SET enabled=0,state_revision=state_revision+1")
    if "mcp_manifests" in tables:db.execute("UPDATE mcp_manifests SET enabled=0,state_revision=state_revision+1,tested_revision=NULL")
    if "generated_tools" in tables:db.execute("UPDATE generated_tools SET enabled=0,state_revision=state_revision+1")
    if "local_review_epoch" in tables:
        db.execute("UPDATE local_review_epoch SET epoch=epoch+1")
    for table in _AUTH_TABLES & tables:
        db.execute(f"DROP TABLE {table}")



def _disable_research_watches(db,tables):
    if "public_research_watches" in tables:
        db.execute("UPDATE public_research_watches SET state='disabled',claim_id=NULL,next_due=NULL WHERE state IN ('active','paused','awaiting_approval')")
        db.execute("UPDATE public_research_watches SET claim_id=NULL WHERE claim_id IS NOT NULL")
    if "public_research_checks" in tables:
        db.execute("UPDATE public_research_checks SET state='interrupted',finished_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE state='running'")


def _cancel_autonomous(db,tables):
    if "autonomous_runs" in tables:
        db.execute("UPDATE autonomous_runs SET state='cancelled' WHERE state NOT IN ('completed','failed','cancelled')")
    if "autonomous_steps" in tables:
        db.execute("UPDATE autonomous_steps SET state='cancelled' WHERE state NOT IN ('completed','failed','cancelled')")
        db.execute("UPDATE autonomous_steps SET lease_token=NULL,lease_until=NULL")

def _cancel_objectives(db,tables):
    if "objective_runs" in tables:
        db.execute("UPDATE objective_runs SET state='cancelled' WHERE state NOT IN ('completed','failed','cancelled')")
    if "objective_steps" in tables:
        db.execute("UPDATE objective_steps SET state='cancelled' WHERE state NOT IN ('completed','failed','cancelled','skipped')")
        db.execute("UPDATE objective_steps SET lease_token=NULL,lease_until=NULL")

def _redact_objective_memory(db,tables,root,scope):
    """Remove cached direct memory copies, not independently supplied task history."""
    if "objective_steps" not in tables:return 0
    cipher=Fernet(_read(root/"memory.key",1024));removed=0
    rows=db.execute("SELECT run_id,step_id,state,result FROM objective_steps WHERE tool='memory' AND result IS NOT NULL").fetchall()
    for run_id,step_id,state,encrypted in rows:
        try:
            receipt=json.loads(cipher.decrypt(encrypted))
            if not isinstance(receipt,dict):raise ValueError("receipt")
            if "memory" not in receipt:
                if state=="completed":raise ValueError("missing memory")
                continue
            items=receipt["memory"]
            if not isinstance(items,list) or any(not isinstance(item,dict) or item.get("source") not in ("manual","session") for item in items):raise ValueError("memory lineage")
            retained=[] if scope=="memory" else [item for item in items if item.get("source")=="manual" and not item.get("session_id") and not item.get("message_id")]
            delta=len(items)-len(retained)
            if not delta:continue
            count=receipt.get("redacted_cached_entries",0)
            if type(count) is not int or count<0:raise ValueError("redaction counter")
            receipt["memory"]=retained;receipt["redacted_cached_entries"]=count+delta
            receipt["cached_count"]=len(retained);receipt["last_redaction_scope"]=scope
            receipt["redaction_notice"]="Direct cached memory entries removed by selective reset; matched_count is historical."
            db.execute("UPDATE objective_steps SET result=? WHERE run_id=? AND step_id=?",(cipher.encrypt(json.dumps(receipt,ensure_ascii=False).encode()),run_id,step_id))
            removed+=delta
        except (InvalidToken,ValueError,TypeError,KeyError):
            raise BackupError("Objective cached memory lineage integrity check failed") from None
    return removed


def _snapshot(root, marker):
    with contextlib.closing(m._db_read(root)) as source:
        # Source file bounded before opening/serializing into memory.
        _read(root/"agent.sqlite")
        files=_registered(root,source)
        fingerprint=_fingerprint(root,files)
        memory_key=_read(root/"memory.key",1024)
        fernet=Fernet(memory_key)
        owner_token=_read(root/"access.token",1024).strip()
        if len(owner_token)<20 or any(owner_token in body for body in files.values()):
            raise BackupError("Backup contains forbidden authorization material")
        with contextlib.closing(sqlite3.connect(":memory:")) as copy:
            source.backup(copy)
            # Known owner-auth triggers are recreated by the app; never
            # preserve executable DB triggers in an importable backup.
            for name in ("device_pairing_stop","local_review_stop","phone_stop"):
                copy.execute(f"DROP TRIGGER IF EXISTS {name}")
            _validate_db(copy,memory_key)
            copy.execute("PRAGMA secure_delete=ON")
            with copy: _disable(copy)
            copy.execute("VACUUM")  # discard deleted auth data and old pages
            for table in m._table_names(copy):
                for row in copy.execute(f"SELECT * FROM {table}"):
                    for value in row:
                        if isinstance(value,str) and owner_token in value.encode():
                            raise BackupError("Backup contains forbidden authorization material")
                        if isinstance(value,bytes):
                            if owner_token in value:
                                raise BackupError("Backup contains forbidden authorization material")
                            try:
                                plain=fernet.decrypt(value)
                            except InvalidToken:
                                continue
                            if owner_token in plain:
                                raise BackupError("Backup contains forbidden authorization material")
            database=copy.serialize()
            if owner_token in database:
                raise BackupError("Backup contains forbidden authorization material")
        if len(database)>MAX_FILE:
            raise BackupError("Backup database exceeds size limit")
        if fingerprint!=_fingerprint(root,_registered(root,source)):
            raise BackupError("Workspace changed during backup")
    if len(database)+len(memory_key)+sum(map(len,files.values()))>MAX_TOTAL:
        raise BackupError("Backup exceeds size limit")
    payload={"format":FORMAT,"root_id":marker["id"],"database":_b64(database),"memory_key":_b64(memory_key),
             "files":{name:_b64(value) for name,value in files.items()},
             "excludes":["owner access token","credential vault","device authentication","imported mail","active leases"]}
    return _dump(payload),fingerprint


def _derive(passphrase,salt):
    if not isinstance(passphrase,str) or not 12<=len(passphrase)<=256 or any(0xD800<=ord(ch)<=0xDFFF for ch in passphrase):
        raise BackupError("Use a passphrase of at least 12 characters")
    return Scrypt(salt=salt,length=32,n=2**15,r=8,p=1).derive(passphrase.encode())


def _canonical_day(day):
    if not isinstance(day,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",day):
        raise BackupError("Invalid scheduled backup day")
    try:
        if dt.date.fromisoformat(day).isoformat()!=day:raise ValueError()
    except ValueError:
        raise BackupError("Invalid scheduled backup day") from None
    return day


def _seal(payload, passphrase, *, schedule_day=None):
    nonce=secrets.token_bytes(12)
    if passphrase is None:
        provider=WindowsDPAPI()
        if not provider.available:
            raise BackupError("DPAPI unavailable; use hidden-passphrase mode")
        key=secrets.token_bytes(32)
        header={"format":FORMAT,"mode":"dpapi-current-user","nonce":_b64(nonce),"wrapped":_b64(provider.protect(key))}
    else:
        salt=secrets.token_bytes(16)
        key=_derive(passphrase,salt)
        header={"format":FORMAT,"mode":"scrypt-aesgcm","nonce":_b64(nonce),"salt":_b64(salt)}
    # Optional UTC schedule day is authenticated as AES-GCM associated data.
    # Old manual backup envelopes are byte-format compatible without it.
    if schedule_day is not None:header["schedule_day"]=_canonical_day(schedule_day)
    return _dump({"header":header,"ciphertext":_b64(AESGCM(key).encrypt(nonce,payload,_dump(header)))})


def _open(raw, passphrase):
    try:
        envelope=json.loads(raw)
        if not isinstance(envelope,dict) or set(envelope)!={"header","ciphertext"}:
            raise BackupError("Invalid backup")
        header=envelope["header"]
        if header.get("format")!=FORMAT:
            raise BackupError("Unsupported backup")
        nonce=_unb64(header["nonce"])
        if len(nonce)!=12:
            raise BackupError("Invalid backup")
        extra={"schedule_day"} if "schedule_day" in header else set()
        if extra:_canonical_day(header["schedule_day"])
        if header["mode"]=="dpapi-current-user":
            if set(header)!=({"format","mode","nonce","wrapped"}|extra) or passphrase is not None:
                raise BackupError("Invalid DPAPI backup")
            key=WindowsDPAPI().unprotect(_unb64(header["wrapped"]))
        elif header["mode"]=="scrypt-aesgcm":
            if set(header)!=({"format","mode","nonce","salt"}|extra):
                raise BackupError("Invalid passphrase backup")
            salt=_unb64(header["salt"])
            if len(salt)!=16: raise BackupError("Invalid backup")
            key=_derive(passphrase,salt)
        else: raise BackupError("Unsupported backup")
        return AESGCM(key).decrypt(nonce,_unb64(envelope["ciphertext"]),_dump(header))
    except (ValueError,TypeError,AttributeError,KeyError,InvalidTag,VaultError):
        raise BackupError("Backup authentication failed") from None


def _new_file(path, data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,"O_BINARY",0),0o600)
    with os.fdopen(fd,"wb") as out:
        out.write(data);out.flush();os.fsync(out.fileno())


def _publish(destination,data):
    fd,name=tempfile.mkstemp(prefix=".encrypted-backup-",dir=destination.parent)
    try:
        with os.fdopen(fd,"wb") as out:
            out.write(data);out.flush();os.fsync(out.fileno())
        os.link(name,destination)
    finally:
        Path(name).unlink(missing_ok=True)


def create_backup(root,destination,*,passphrase=None):
    destination=Path(destination).absolute()
    if destination.resolve()!=destination or m._exists(destination):
        raise BackupError("Choose a fresh non-linked backup file")
    m._plain(destination.parent,True)
    with m.offline_guard(root) as (root,meta,marker):
        if destination==root or root in destination.parents:
            raise BackupError("Backup must be outside the workspace")
        payload,fingerprint=_snapshot(root,marker)
        encrypted=_seal(payload,passphrase)
        if len(encrypted)>MAX_ENVELOPE or _open(encrypted,passphrase)!=payload:
            raise BackupError("Backup verification failed")
        _publish(destination,encrypted)
        digest=_hash(encrypted)
        if _hash(_read(destination,MAX_ENVELOPE))!=digest:
            raise BackupError("Backup checksum verification failed")
        receipt={"root_id":marker["id"],"path":str(destination),"sha256":digest,
                 "fingerprint":fingerprint,"created":int(time.time()),"verified":True}
        m._atomic(meta/"backup.json",receipt)
        return {"backup":str(destination),"sha256":digest,"verified":True,
                "root_id":marker["id"],"expires_for_reset_seconds":RECEIPT_TTL}


def _receipt(root,meta,marker,*,fresh=True,expected=None):
    receipt=m._json(meta/"backup.json")
    if set(receipt)!={"root_id","path","sha256","fingerprint","created","verified"} or receipt["root_id"]!=marker["id"] or receipt["verified"] is not True or not isinstance(receipt.get("sha256"),str) or not _HASH.fullmatch(receipt["sha256"]):
        raise BackupError("Verified backup required")
    if expected is not None and receipt["sha256"]!=expected:
        raise BackupError("Backup receipt mismatch")
    path=Path(receipt["path"])
    if not path.is_absolute() or path.resolve()!=path or root in path.parents or _hash(_read(path,MAX_ENVELOPE))!=receipt["sha256"]:
        raise BackupError("Backup checksum verification failed")
    if fresh:
        if not isinstance(receipt["created"],int) or not 0<=time.time()-receipt["created"]<=RECEIPT_TTL:
            raise BackupError("Fresh verified backup required")
        with contextlib.closing(m._db_read(root)) as db:
            if _fingerprint(root,_registered(root,db))!=receipt["fingerprint"]:
                raise BackupError("Workspace changed since backup; make a fresh backup")
    return receipt


def _decode_payload(payload):
    try:
        data=json.loads(payload)
        if set(data)!={"format","root_id","database","memory_key","files","excludes"} or data["format"]!=FORMAT or not _ID.fullmatch(data["root_id"]):
            raise BackupError("Invalid backup contents")
        database=_unb64(data["database"]); key=_unb64(data["memory_key"])
        Fernet(key)
        files={_file_path(name):_unb64(raw) for name,raw in data["files"].items()}
        if len(files)>MAX_FILES or len(database)>MAX_FILE or len(database)+len(key)+sum(map(len,files.values()))>MAX_TOTAL:
            raise BackupError("Backup size limit exceeded")
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(database)
            _validate_db(db,key)
            tables=m._table_names(db)
            if _AUTH_TABLES & tables:
                raise BackupError("Device authentication cannot be restored")
            registered={}
            for table,prefix,column in (("workspace_files","workspace/","path"),("artifacts","artifacts/","path")):
                if table in tables:
                    for path,size,digest in db.execute(f"SELECT {column},size,digest FROM {table}"):
                        registered[_file_path(prefix+path)]=(size,digest)
            _validate_revision_lineage(db,registered)
            coding,_=_coding_registry(db);registered.update(coding)
            for path,body in files.items():
                if len(body)>MAX_FILE or (path.startswith(("workspace/","artifacts/","coding_workbenches/")) and path not in registered):
                    raise BackupError("Invalid restored file")
                if path.startswith("coding_workbenches/"):_coding_config(path,body)
                if path in registered:
                    size,digest=registered[path]
                    if len(body)!=size or _hash(body)!=digest:
                        raise BackupError("Restored file digest mismatch")
            if not registered.keys()<=files.keys():
                raise BackupError("Registered restored file missing")
            with db: _disable(db)
            database=db.serialize()
        return database,key,files
    except (ValueError,TypeError,AttributeError,KeyError,sqlite3.Error):
        raise BackupError("Invalid backup contents") from None


def _verify_daily(raw,day,root_id,passphrase,*,expected_payload=None):
    # Authenticate both content and the date in the envelope before ever
    # treating a previously published file as a successful scheduled run.
    payload=_open(raw,passphrase)
    if expected_payload is not None and payload!=expected_payload:
        raise BackupError("Scheduled backup verification failed")
    try:
        header=json.loads(raw)["header"]
        if header.get("schedule_day")!=day or json.loads(payload).get("root_id")!=root_id:
            raise BackupError("Scheduled backup date or workspace identity mismatch")
    except (ValueError,TypeError,KeyError,AttributeError):
        raise BackupError("Invalid scheduled backup") from None
    _,_,files=_decode_payload(payload)
    return len(files)


def run_daily_backup(root,directory,*,passphrase=None,clock=time.time):
    """One authenticated snapshot per UTC day, invoked by an owner scheduler.

    Uses the existing exclusive offline lock; an active service is never
    stopped. No previous files are overwritten or deleted, no secret is
    persisted, and no reset-approval receipt is issued by a scheduled backup.
    """
    directory=m._canonical(directory)
    m._plain(directory,True)
    with m.offline_guard(root) as (root,meta,marker):
        if directory==root or root in directory.parents:
            raise BackupError("Backup directory must be outside the workspace")
        day=_canonical_day(dt.datetime.fromtimestamp(clock(),dt.timezone.utc).date().isoformat())
        prefix="paos-"+marker["id"]+"-"
        destination=directory/(prefix+day+".paos")
        if m._exists(destination):
            raw=_read(destination,MAX_ENVELOPE)
            count=_verify_daily(raw,day,marker["id"],passphrase)
            if not hmac.compare_digest(_hash(_read(destination,MAX_ENVELOPE)),_hash(raw)):
                raise BackupError("Scheduled backup changed during verification")
            state="already_verified"
        else:
            # Bound this dedicated folder and stop at the retention cap.
            # Existing copies are never automatically removed or replaced.
            owned=0
            for index,path in enumerate(directory.iterdir()):
                if index>=MAX_DAILY_DIRECTORY_ENTRIES:
                    raise BackupError("Choose a dedicated backup directory")
                if re.fullmatch(re.escape(prefix)+r"[0-9]{4}-[0-9]{2}-[0-9]{2}\.paos",path.name):
                    owned+=1
            if owned>=MAX_DAILY_BACKUPS:
                raise BackupError("Scheduled backup retention cap reached; review existing copies")
            payload,_=_snapshot(root,marker)
            raw=_seal(payload,passphrase,schedule_day=day)
            if len(raw)>MAX_ENVELOPE:
                raise BackupError("Scheduled backup exceeds size limit")
            count=_verify_daily(raw,day,marker["id"],passphrase,expected_payload=payload)
            _publish(destination,raw)
            if not hmac.compare_digest(_hash(_read(destination,MAX_ENVELOPE)),_hash(raw)):
                raise BackupError("Scheduled backup checksum verification failed")
            state="created"
        return {"backup":str(destination),"root_id":marker["id"],"scheduled_day":day,
                "sha256":_hash(raw),"verified":True,"files":count,"state":state,
                "retention_cap":MAX_DAILY_BACKUPS,"reset_eligible":False}


def restore_backup(source,expected_sha256,destination,*,passphrase=None):
    source=Path(source).absolute()
    if source.resolve()!=source or not isinstance(expected_sha256,str) or not _HASH.fullmatch(expected_sha256.lower()):
        raise BackupError("Exact backup checksum required")
    raw=_read(source,MAX_ENVELOPE)
    if not hmac.compare_digest(_hash(raw),expected_sha256.lower()):
        raise BackupError("Backup checksum mismatch")
    database,key,files=_decode_payload(_open(raw,passphrase))
    destination=m._canonical(destination)
    if source in destination.parents or destination in source.parents:
        raise BackupError("Use a separate new disposable root")
    m.initialize_disposable(destination)
    root,meta,marker=m._marker(destination)
    with m._lock(meta):
        journal={"id":secrets.token_hex(16),"state":"in_progress","root_id":marker["id"],"operation":"restore","backup_sha256":expected_sha256.lower()}
        m._atomic(meta/"reset.json",journal)
        _new_file(root/"memory.key",key)
        _new_file(root/"agent.sqlite",database)
        for relative,body in files.items():
            path=root/relative
            path.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
            m._plain(path.parent,True)
            _new_file(path,body)
        with contextlib.closing(m._db_read(root)) as db:
            _,directories=_coding_registry(db)
        for rel in sorted(directories,key=lambda n:n.count("/")):
            path=root/rel;path.mkdir(parents=True,mode=0o700,exist_ok=True);m._plain(path,True)
        from .engine import Engine
        restored=Engine(root)
        restored.set_stop(True)
        if not restored.stopped(): raise BackupError("Restored workspace did not enter STOP")
        result={**journal,"state":"complete","stopped":True,"completed_at":int(time.time())}
        m._atomic(meta/"reset.json",result)
        return {"root_id":marker["id"],"files":len(files),"stopped":True,"owner_token":"new","external_accounts":"not restored"}


def preview_selective(root,scope,*,clock=time.time):
    if scope not in _RESET_SCOPES: raise BackupError("Choose memory or conversations")
    with m.offline_guard(root) as (root,meta,marker):
        m._require_disposable(marker)
        m._preflight(root)
        receipt=_receipt(root,meta,marker)
        token=secrets.token_urlsafe(32)
        m._atomic(meta/"selective.json",{"root_id":marker["id"],"scope":scope,"digest":_hash(token.encode()),
                                      "backup_sha256":receipt["sha256"],"expires":clock()+300})
        scope_notice=("Global/project memory, direct objective cached memory results and all personal/project fact versions are removed; documents and other data remain."
                      if scope=="memory" else "Conversation history, session-linked objective cached memory entries and session-linked personal/project fact histories are removed; independent project facts, saved project-memory copies and document indexes remain.")
        return {"root_id":marker["id"],"scope":scope,"challenge":token,"backup_sha256":receipt["sha256"],
                "notice":"Logical selected data deletion only. "+scope_notice+" Task history, generated files, prior backups and unrelated data are retained."}


def confirm_selective(root,root_id,scope,token,*,clock=time.time):
    with m.offline_guard(root) as (root,meta,marker):
        m._require_disposable(marker)
        m._preflight(root)
        request=m._json(meta/"selective.json")
        if not isinstance(token,str) or not token.isascii() or len(token)>80 or scope not in _RESET_SCOPES or root_id!=marker["id"] or request.get("root_id")!=root_id or request.get("scope")!=scope or request.get("expires",0)<=clock() or not hmac.compare_digest(request.get("digest",""),_hash(token.encode())):
            raise BackupError("Selective reset approval invalid or expired")
        _receipt(root,meta,marker,expected=request["backup_sha256"])
        # Consume before mutation; even a no-op or process crash cannot replay.
        (meta/"selective.json").unlink()
        db=root/"agent.sqlite";m._plain(db)
        with contextlib.closing(sqlite3.connect(db,timeout=1)) as c,c:
            c.execute("BEGIN IMMEDIATE")
            tables=m._table_names(c)
            if "tasks" in tables and c.execute("SELECT 1 FROM tasks WHERE status='running' LIMIT 1").fetchone():
                raise BackupError("Recorded in-flight work")
            if "specialist_runs" in tables and c.execute("SELECT 1 FROM specialist_runs WHERE state='running' LIMIT 1").fetchone():
                raise BackupError("Recorded in-flight specialist work")
            if "autonomous_steps" in tables and c.execute("SELECT 1 FROM autonomous_steps WHERE state='running' LIMIT 1").fetchone():
                raise BackupError("Recorded in-flight autonomous work")
            if "objective_steps" in tables and c.execute("SELECT 1 FROM objective_steps WHERE state='running' LIMIT 1").fetchone():
                raise BackupError("Recorded in-flight objective work")
            if "public_research_checks" in tables and c.execute("SELECT 1 FROM public_research_checks WHERE state='running' LIMIT 1").fetchone():
                raise BackupError("Recorded in-flight public research check")
            _cancel_autonomous(c,tables)
            _cancel_objectives(c,tables)
            _disable_research_watches(c,tables)
            redacted_cached_entries=_redact_objective_memory(c,tables,root,scope)
            c.execute("INSERT OR REPLACE INTO settings VALUES ('stopped',1)")
            c.execute("INSERT OR REPLACE INTO settings VALUES ('proactive_deadlines',0)")
            if "notification_state" in tables:c.execute("UPDATE notification_state SET browser_status='unconfirmed',browser_claim=NULL,browser_claim_until=NULL WHERE browser_status='claimed'")
            if scope=="memory":
                c.execute("INSERT OR REPLACE INTO settings VALUES ('memory_personalization',0)")
                count=c.execute("DELETE FROM memory").rowcount
                if "personal_fact_versions" in tables:count+=c.execute("DELETE FROM personal_fact_versions").rowcount
                if "project_memories" in tables: count+=c.execute("DELETE FROM project_memories").rowcount
                if "project_fact_versions" in tables: count+=c.execute("DELETE FROM project_fact_versions").rowcount
                # Exact phone memory submission grants must not silently repopulate
                # erased memory after resume. Keep spent history locally but revoke
                # the originating device and remove outstanding enrollment/challenges.
                if "phone_devices" in tables:
                    for did,scopes in c.execute("SELECT id,scopes FROM phone_devices").fetchall():
                        if any(v.startswith("memory.submit:") for v in json.loads(scopes)):
                            c.execute("UPDATE phone_devices SET revoked=1 WHERE id=?",(did,))
                for table in ("phone_offers","phone_challenges"):
                    if table in tables:c.execute(f"DELETE FROM {table}")
            else:
                count=c.execute("DELETE FROM chat_messages").rowcount if "chat_messages" in tables else 0
                for table in ("chat_session_meta","chat_attachments","chat_message_attachments"):
                    if table in tables:c.execute(f"DELETE FROM {table}")
                if "chat_sessions" in tables: c.execute("DELETE FROM chat_sessions")
                if "project_sessions" in tables: c.execute("DELETE FROM project_sessions")
                if "project_memories" in tables:
                    c.execute("UPDATE project_memories SET session_id=NULL,message_id=NULL")
                if "personal_fact_versions" in tables:
                    from .personal_facts import remove_session_lineages
                    try:count+=remove_session_lineages(c,_read(root/"memory.key",1024))
                    except (ValueError,TypeError,InvalidToken,KeyError):
                        raise BackupError("Personal fact lineage integrity check failed") from None
                if "project_fact_versions" in tables:
                    # Do not leave a session quote or revive a stale prior value.
                    # Each fact lineage containing a session source is removed as
                    # one group; independent manual/document fact histories stay.
                    cipher=Fernet(_read(root/"memory.key",1024))
                    groups=set()
                    for project_id,fact_id,source in c.execute("SELECT project_id,fact_id,source FROM project_fact_versions"):
                        try:
                            lineage=json.loads(cipher.decrypt(source))
                            if not isinstance(lineage,dict) or lineage.get("kind") not in ("session","manual","document"):
                                raise ValueError("lineage")
                        except (InvalidToken,ValueError,TypeError):
                            raise BackupError("Project fact lineage integrity check failed") from None
                        if lineage["kind"]=="session": groups.add((project_id,fact_id))
                    for project_id,fact_id in groups:
                        count+=c.execute("DELETE FROM project_fact_versions WHERE project_id=? AND fact_id=?",(project_id,fact_id)).rowcount
                for device_table in ("paired_devices","phone_devices"):
                    if device_table in tables:
                        for did,scopes in c.execute(f"SELECT id,scopes FROM {device_table}").fetchall():
                            if any(v.startswith("session.read:") for v in json.loads(scopes)):
                                c.execute(f"UPDATE {device_table} SET revoked=1 WHERE id=?",(did,))
                for table in ("pairing_offers","device_challenges","phone_offers","phone_challenges"):
                    if table in tables: c.execute(f"DELETE FROM {table}")
            if "local_review_epoch" in tables: c.execute("UPDATE local_review_epoch SET epoch=epoch+1")
        return {"scope":scope,"deleted":count,"redacted_cached_entries":redacted_cached_entries,"stopped":True,"history_retained":True}


def _hidden(confirm=False):
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise BackupError("Interactive hidden-entry terminal required")
    with warnings.catch_warnings():
        warnings.simplefilter("error",getpass.GetPassWarning)
        value=getpass.getpass("Backup passphrase (hidden): ")
        if confirm and value!=getpass.getpass("Repeat passphrase (hidden): "):
            raise BackupError("Passphrases differ")
    return value


def main(argv=None):
    p=argparse.ArgumentParser(description="Offline Personal Agent encrypted backup")
    p.add_argument("--data-dir",required=True,type=Path)
    sub=p.add_subparsers(dest="command",required=True)
    b=sub.add_parser("create");b.add_argument("destination",type=Path);b.add_argument("--mode",choices=("dpapi","passphrase"),default="dpapi" if os.name=="nt" else "passphrase")
    d=sub.add_parser("daily",help="One verified offline snapshot per UTC day; current-user DPAPI supports unattended Windows execution")
    d.add_argument("directory",type=Path);d.add_argument("--mode",choices=("dpapi","passphrase"),default="dpapi" if os.name=="nt" else "passphrase")
    r=sub.add_parser("restore");r.add_argument("source",type=Path);r.add_argument("sha256");r.add_argument("--mode",choices=("dpapi","passphrase"),default="dpapi" if os.name=="nt" else "passphrase")
    s=sub.add_parser("preview-selective");s.add_argument("scope",choices=sorted(_RESET_SCOPES))
    s=sub.add_parser("confirm-selective");s.add_argument("scope",choices=sorted(_RESET_SCOPES))
    args=p.parse_args(argv)
    try:
        if args.command=="create":
            result=create_backup(args.data_dir,args.destination,passphrase=_hidden(True) if args.mode=="passphrase" else None)
        elif args.command=="daily":
            result=run_daily_backup(args.data_dir,args.directory,passphrase=_hidden(True) if args.mode=="passphrase" else None)
        elif args.command=="restore":
            if not sys.stdin.isatty() or input("Type RESTORE INTO NEW DISPOSABLE ROOT: ")!="RESTORE INTO NEW DISPOSABLE ROOT":
                raise BackupError("Explicit restore approval required")
            result=restore_backup(args.source,args.sha256,args.data_dir,passphrase=_hidden() if args.mode=="passphrase" else None)
        elif args.command=="preview-selective": result=preview_selective(args.data_dir,args.scope)
        else:
            if not sys.stdin.isatty(): raise BackupError("Interactive terminal required")
            rid=input("Exact workspace ID: ").strip();token=input("One-time challenge: ").strip()
            if input("Type DELETE SELECTED DISPOSABLE DATA: ")!="DELETE SELECTED DISPOSABLE DATA":
                raise BackupError("Selective reset cancelled")
            result=confirm_selective(args.data_dir,rid,args.scope,token)
        print(json.dumps(result,ensure_ascii=True))
        return 0
    except (m.MaintenanceError,VaultError,OSError,sqlite3.Error,RuntimeError,ValueError,EOFError,KeyboardInterrupt,getpass.GetPassWarning):
        print("Backup or maintenance operation refused; no credential printed.",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
